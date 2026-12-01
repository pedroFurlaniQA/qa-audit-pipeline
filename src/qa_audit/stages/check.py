"""Stage 3: the execution checker re-judges every expected result from the evidence alone.

The review is blind: the checker gets the Then step and the page snapshot, not the executor's
verdict. Agreement confirms a result; disagreement makes it DISPUTED and keeps it out of automation.
"""
from ..context import Context, StageBlocked
from ..llm import extract_json

ACTOR = "execution-checker"

CONFIRMED_PASS, CONFIRMED_FAIL = "CONFIRMED_PASS", "CONFIRMED_FAIL"
DISPUTED, BLOCKED, INVALID_EVIDENCE = "DISPUTED", "BLOCKED", "INVALID_EVIDENCE"


def _parse(raw: str) -> dict:
    data = extract_json(raw)
    if not isinstance(data.get("passed"), bool):
        raise ValueError('expected {"passed": true|false, "reason": "..."}')
    return {"passed": data["passed"], "reason": str(data.get("reason", ""))[:300]}


def check_execution(ctx: Context, execution: dict) -> dict:
    tc = execution["tc"]
    executed = [step for step in execution["steps"] if step["status"] != "skipped"]
    wanted = ("snapshot", "screenshot") if execution.get("level", "ui") == "ui" else ("snapshot",)
    missing = [step.get(kind) for step in executed for kind in wanted
               if not step.get(kind) or not ctx.store.path(step[kind]).exists()]
    judgements: list[dict] = []
    for step in executed:
        if step["kind"] != "then" or step["status"] not in ("passed", "failed") or step.get("snapshot") in missing:
            continue
        payload = {"step": f'{step["keyword"]} {step.get("resolved", step["text"])}',
                   "evidence": ctx.store.read(step["snapshot"])}
        try:
            images = [ctx.store.path(step["screenshot"])] if step.get("screenshot") else []
            judgement = ctx.ask(ACTOR, payload, _parse, images=images)
        except StageBlocked as exc:
            judgement = {"passed": None, "reason": exc.reason}
        executor_passed = step["status"] == "passed"
        judgements.append({"index": step["index"], "step": payload["step"], "executor_passed": executor_passed,
                           "checker_passed": judgement["passed"], "agree": judgement["passed"] == executor_passed,
                           "reason": judgement["reason"], "evidence": step["snapshot"]})

    if execution["verdict"] == "blocked":
        verdict, note = BLOCKED, execution["error"] or "a step could not be executed"
    elif missing or not executed:
        verdict, note = INVALID_EVIDENCE, "evidence is missing for at least one executed step"
    elif not all(judgement["agree"] for judgement in judgements):
        verdict, note = DISPUTED, "the checker's judgement differs from the executor's verdict"
    elif execution["verdict"] == "passed":
        verdict, note = CONFIRMED_PASS, "every expected result was confirmed from the evidence"
    else:
        verdict, note = CONFIRMED_FAIL, "the failure was confirmed from the evidence"
    check = {"tc": tc, "verdict": verdict, "note": note, "executor_verdict": execution["verdict"],
             "judgements": judgements}
    ctx.store.write_json(ACTOR, f"03-check/{tc}.json", check)
    ctx.audit.record(ACTOR, "check.finished", tc=tc, verdict=verdict)
    return check


def make_checker(ctx: Context):
    def execution_checker(state: dict) -> dict:
        executions = sorted(state["executions"], key=lambda execution: execution["tc"])
        return {"checks": [check_execution(ctx, execution) for execution in executions]}

    return execution_checker
