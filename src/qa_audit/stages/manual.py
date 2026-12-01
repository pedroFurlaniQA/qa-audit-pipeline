"""Stage 2: the manual executor runs one scenario, step by step, in a real browser.

One instance runs per scenario, in parallel. For every step it saves a screenshot and a text
snapshot of the page: the evidence the checker later judges without seeing this agent's verdict.
"""
from ..browser import Browser, elements
from ..context import Context, StageBlocked
from ..llm import extract_json

ACTOR = "manual-executor"

def _parser(kind: str, pages: dict[str, str]):
    def parse(raw: str) -> dict:
        data = extract_json(raw)
        action = data.get("action")
        if kind == "then":
            if action != "verdict" or not isinstance(data.get("passed"), bool):
                raise ValueError('a Then step needs {"action": "verdict", "passed": true|false, "observed": "..."}')
            return {"action": "verdict", "passed": data["passed"], "observed": str(data.get("observed", ""))[:300]}
        if action == "cannot" and isinstance(data.get("reason"), str) and data["reason"].strip():
            return {"action": "cannot", "reason": data["reason"].strip()[:300]}
        if action == "navigate" and data.get("page") in pages:
            return {"action": "navigate", "page": data["page"]}
        if action == "click" and type(data.get("ref")) is int:
            return {"action": "click", "ref": data["ref"]}
        if action == "type" and type(data.get("ref")) is int and isinstance(data.get("text"), str):
            return {"action": "type", "ref": data["ref"], "text": data["text"]}
        raise ValueError(f"a {kind.capitalize()} step needs navigate (to one of {sorted(pages)}), click, type, "
                         'or {"action": "cannot", "reason": "..."} when the element is not on the page')

    return parse


def _perform(ctx: Context, browser: Browser, observation: str, action: dict, fake) -> tuple[dict, str]:
    """Execute a validated action. Returns what goes on record (never a resolved secret) and the result."""
    if action["action"] == "navigate":
        path = ctx.spec.pages[action["page"]]
        return {**action, "path": path}, browser.execute({"action": "navigate", "url": ctx.base_url + path})
    target = elements(observation).get(action["ref"])
    if target is None:
        return action, f"error: no element with ref {action['ref']} on the current page"
    recorded = {key: value for key, value in action.items() if key != "ref"} | {"target": target}
    resolved = dict(action)
    if "text" in action:
        resolved["text"] = ctx.spec.resolve(action["text"], fake)
    return recorded, browser.execute(resolved)


def execute_scenario(ctx: Context, scenario: dict) -> dict:
    tc = scenario["tc"]
    steps: list[dict] = []
    verdict, error = "passed", ""
    fake = ctx.fake(tc)  # this scenario's generated values: the same placeholder gives the same value
    ctx.audit.record(ACTOR, "execution.started", tc=tc)
    try:
        with Browser(("127.0.0.1", "localhost"), headless=ctx.settings.headless) as browser:
            browser.goto(ctx.base_url + next(iter(ctx.spec.pages.values())))
            for step in scenario["steps"]:
                record = {**step, "status": "skipped"}
                steps.append(record)
                if verdict != "passed":
                    continue  # the scenario already failed or got blocked; the rest is not executed
                observation = browser.observe()
                text = step["text"]
                if step["kind"] == "then":  # an expected result is judged against the generated value itself
                    text = record["resolved"] = ctx.spec.resolve(text, fake, test_data=False)
                payload = {"scenario": scenario["name"], "step": f'{step["keyword"]} {text}',
                           "pages": sorted(ctx.spec.pages), "page": ctx.spec.redact(observation)}
                try:
                    action = ctx.ask(ACTOR, payload, _parser(step["kind"], ctx.spec.pages))
                except StageBlocked as exc:
                    record.update(status="error", detail=exc.reason)
                    verdict = "blocked"
                else:
                    if action["action"] == "cannot":  # the executor says the element is not there: no guessing
                        record.update(status="error", detail=f'cannot perform: {action["reason"]}')
                        verdict = "blocked"
                    elif action["action"] == "verdict":
                        record.update(status="passed" if action["passed"] else "failed", detail=action["observed"])
                        if not action["passed"]:
                            verdict = "failed"
                    else:
                        recorded, result = _perform(ctx, browser, observation, action, fake)
                        ok = not result.startswith(("error", "blocked"))
                        record.update(status="done" if ok else "error", action=recorded, detail=result)
                        if not ok:
                            verdict = "blocked"
                stem = f"02-manual/{tc}/step-{step['index']:02d}"
                record["snapshot"] = ctx.store.write(ACTOR, f"{stem}.txt", browser.evidence())
                browser.screenshot(ctx.store.reserve(ACTOR, f"{stem}.png"))
                record["screenshot"] = ctx.store.register(ACTOR, f"{stem}.png")
    except Exception as exc:  # browser or infrastructure failure: the scenario is blocked, the run goes on
        verdict, error = "blocked", f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"
    execution = {"tc": tc, "name": scenario["name"], "level": "ui", "executed_by": ACTOR, "verdict": verdict,
                 "error": error, "steps": steps}
    ctx.store.write_json(ACTOR, f"02-manual/{tc}/execution.json", execution)
    ctx.audit.record(ACTOR, "execution.finished", tc=tc, verdict=verdict)
    return execution


def make_executor(ctx: Context):
    def manual_executor(state: dict) -> dict:
        return {"executions": [execute_scenario(ctx, state["scenario"])]}

    return manual_executor
