"""Stage 5: a failed scenario becomes a bug candidate, packaged for the QA to judge.

A failure confirmed by the checker is still only a suspicion: the product may be wrong, or the
scenario, or the requirement, or the environment. Nobody files a ticket on a suspicion, and no
agent decides it is a bug. This stage builds what a person needs to decide quickly:

- a video of the failure being reproduced from scratch in a clean browser session;
- the scenario on its own, as a feature file that can be run again;
- a report with the facts (expected, actual, evidence) and, clearly separated, a model's
  assessment of what kind of problem this is.

The reproduction is deterministic (it replays the actions that were recorded) and its result is
judged by the execution checker, so "reproduced" is not the analyst's opinion. The decision is
recorded with `python -m qa_audit triage`; only a confirmed candidate becomes a ticket.
"""
import shutil
import tempfile
from pathlib import Path

from ..browser import Browser, elements
from ..context import Context, StageBlocked
from ..llm import extract_json
from . import check, service
from .report import excerpt

REPRODUCER, ANALYST = "bug-reproducer", "bug-analyst"
REPRODUCED, NOT_REPRODUCED, REPLAY_FAILED = "REPRODUCED", "NOT_REPRODUCED", "REPLAY_FAILED"
CLASSIFICATIONS = ("PRODUCT_DEFECT", "TEST_OR_SCENARIO_ERROR", "REQUIREMENT_AMBIGUITY", "ENVIRONMENT_OR_DATA")
CONFIDENCES = ("low", "medium", "high")

def _parse(raw: str) -> dict:
    data = extract_json(raw)
    for key in ("title", "summary", "reasoning"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f'"{key}" must be a non-empty string')
    if data.get("classification") not in CLASSIFICATIONS:
        raise ValueError(f'"classification" must be one of {CLASSIFICATIONS}')
    if data.get("confidence") not in CONFIDENCES:
        raise ValueError(f'"confidence" must be one of {CONFIDENCES}')
    questions = data.get("questions") or []
    if not isinstance(questions, list):
        raise ValueError('"questions" must be a list')
    return {"title": data["title"].strip()[:160], "summary": data["summary"].strip()[:600],
            "classification": data["classification"], "confidence": data["confidence"],
            "reasoning": data["reasoning"].strip()[:800], "questions": [str(q)[:200] for q in questions][:5]}


def _replay(ctx: Context, browser: Browser, action: dict, fake) -> str:
    """Repeat one recorded action. The element is found again by kind and name, not by its old ref."""
    if action["action"] == "navigate":
        return browser.execute({"action": "navigate", "url": ctx.base_url + action["path"]})
    listed = elements(browser.observe())
    ref = next((ref for ref, element in listed.items() if element == action["target"]), None)
    if ref is None:
        return f'error: no {action["target"]["kind"]} called "{action["target"]["name"]}" on the page'
    replayed = {"action": action["action"], "ref": ref}
    if "text" in action:
        replayed["text"] = ctx.spec.resolve(action["text"], fake)
    return browser.execute(replayed)


def reproduce_service(ctx: Context, candidate: dict, execution: dict, folder: str) -> dict:
    """Repeat an API or integration scenario from scratch, with new data. There is no screen to film:
    the evidence is the HTTP exchange (or the database query) the failing expectation is judged on."""
    failed = next(step for step in execution["steps"] if step["status"] == "failed")
    fake = ctx.fake(f'{candidate["tc"]}:reproduction')
    expected = f'{failed["keyword"]} {ctx.spec.resolve(failed["text"], fake, test_data=False)}'
    session = service.ServiceSession(ctx, fake, execution["level"])
    log, outcome, judgement, replayed_all = [], REPLAY_FAILED, {"passed": None, "reason": ""}, True
    for step in execution["steps"]:
        if step["index"] >= failed["index"]:
            break
        result = session.perform(step)
        log.append({"step": f'{step["keyword"]} {step["text"]}', "result": result["detail"]})
        if result["status"] == "error":
            replayed_all = False
            break
    evidence = session.perform(failed)["evidence"] if replayed_all else session.exchange
    ctx.store.write(REPRODUCER, f"{folder}/evidence.txt", evidence + "\n")
    if replayed_all:
        try:  # "reproduced" is decided by the independent checker on the new evidence, not by this agent
            judgement = ctx.ask(check.ACTOR, {"step": expected, "evidence": ctx.store.read(f"{folder}/evidence.txt")},
                                check._parse)
            outcome = NOT_REPRODUCED if judgement["passed"] else REPRODUCED
        except StageBlocked as exc:
            judgement = {"passed": None, "reason": exc.reason}
    reproduction = {"outcome": outcome, "expected": expected, "checker": judgement, "replayed": log, "video": "",
                    "evidence": f"{folder}/evidence.txt", "screenshot": ""}
    ctx.store.write_json(REPRODUCER, f"{folder}/reproduction.json", reproduction)
    return reproduction


def reproduce(ctx: Context, candidate: dict, execution: dict, folder: str) -> dict:
    """Replay the scenario up to the failing step in a new browser session, recording a video."""
    if execution.get("level", "ui") != "ui":
        return reproduce_service(ctx, candidate, execution, folder)
    failed = next(step for step in execution["steps"] if step["status"] == "failed")
    fake = ctx.fake(f'{candidate["tc"]}:reproduction')  # fresh values, as a second tester would use
    expected = f'{failed["keyword"]} {ctx.spec.resolve(failed["text"], fake, test_data=False)}'
    log, outcome, judgement = [], REPLAY_FAILED, {"passed": None, "reason": ""}
    video_dir = Path(tempfile.mkdtemp(prefix="qa-audit-video-"))
    try:
        with Browser(("127.0.0.1", "localhost"), headless=ctx.settings.headless, video_dir=video_dir,
                     slow_mo=350) as browser:
            browser.goto(ctx.base_url + next(iter(ctx.spec.pages.values())))
            replayed_all = True
            for step in execution["steps"]:
                if step["index"] >= failed["index"]:
                    break
                if "action" not in step:
                    continue  # an earlier expected result: nothing to perform
                result = _replay(ctx, browser, step["action"], fake)
                log.append({"step": f'{step["keyword"]} {step["text"]}', "result": result})
                if result.startswith(("error", "blocked")):
                    replayed_all = False
                    break
            browser.page.wait_for_timeout(1500)  # hold the final state so it is visible in the video
            ctx.store.write(REPRODUCER, f"{folder}/evidence.txt", browser.evidence())
            browser.screenshot(ctx.store.reserve(REPRODUCER, f"{folder}/evidence.png"))
            ctx.store.register(REPRODUCER, f"{folder}/evidence.png")
        if browser.video_path and browser.video_path.exists():
            shutil.move(str(browser.video_path), ctx.store.reserve(REPRODUCER, f"{folder}/reproduction.webm"))
            ctx.store.register(REPRODUCER, f"{folder}/reproduction.webm")
        if replayed_all:
            # "reproduced" is decided by the independent checker on the new evidence, not by this agent
            payload = {"step": expected, "evidence": ctx.store.read(f"{folder}/evidence.txt")}
            try:
                judgement = ctx.ask(check.ACTOR, payload, check._parse,
                                    images=[ctx.store.path(f"{folder}/evidence.png")])
                outcome = NOT_REPRODUCED if judgement["passed"] else REPRODUCED
            except StageBlocked as exc:
                judgement = {"passed": None, "reason": exc.reason}
    except Exception as exc:  # browser failure: the candidate still goes to triage, marked as not replayed
        log.append({"step": "(browser)", "result": f"error: {type(exc).__name__}: {str(exc).splitlines()[0][:200]}"})
    finally:
        shutil.rmtree(video_dir, ignore_errors=True)
    video = f"{folder}/reproduction.webm" if ctx.store.path(f"{folder}/reproduction.webm").exists() else ""
    evidence = f"{folder}/evidence.txt" if ctx.store.path(f"{folder}/evidence.txt").exists() else ""
    reproduction = {"outcome": outcome, "expected": expected, "checker": judgement, "replayed": log, "video": video,
                    "evidence": evidence, "screenshot": f"{folder}/evidence.png" if evidence else ""}
    ctx.store.write_json(REPRODUCER, f"{folder}/reproduction.json", reproduction)
    return reproduction


def scenario_feature(ctx: Context, scenario: dict) -> str:
    """The failing scenario alone, as a feature file a person or the pipeline can run again."""
    lines = [f"Feature: {ctx.spec.feature}", "", "  " + " ".join(scenario["tags"]), f'  Scenario: {scenario["name"]}']
    lines += [f'    {step["keyword"]} {step["text"]}' for step in scenario["steps"]]
    return "\n".join(lines) + "\n"


def analyse(ctx: Context, candidate: dict, reproduction: dict, scenario: dict) -> dict | None:
    requirement = ctx.spec.requirement(candidate["requirement"])
    criteria = [ac for ac in requirement["acceptance_criteria"] if ac["id"] in candidate["criteria"]]
    payload = {
        "standards": ctx.standards(ANALYST, f'defect report for a failed {candidate.get("level", "ui")} test: expected '
                                            "and actual result, steps to reproduce, evidence, severity, classification"),
        "level": candidate.get("level", "ui"),
        "requirement": {"id": requirement["id"], "title": requirement["title"], "risk": requirement["risk"]},
        "acceptance_criteria": criteria,
        "scenario": [f'{step["keyword"]} {step["text"]}' for step in scenario["steps"]],
        "expected": candidate["expected"],
        "original_execution": {"executor": candidate["actual_executor"], "checker": candidate["actual_checker"]},
        "reproduction": {"outcome": reproduction["outcome"], "checker": reproduction["checker"]["reason"]},
        "evidence": ctx.store.read(reproduction["evidence"] or candidate["snapshot"]),
    }
    try:
        analysis = ctx.ask(ANALYST, payload, _parse)
    except StageBlocked as exc:
        ctx.audit.record(ANALYST, "bug.analysis_unavailable", bug=candidate["id"], reason=exc.reason)
        return None
    ctx.store.write_json(ANALYST, f'05-bugs/{candidate["id"]}/analysis.json', analysis)
    return analysis


def _report(ctx: Context, candidate: dict, reproduction: dict, analysis: dict | None, scenario: dict) -> str:
    folder = f'05-bugs/{candidate["id"]}'
    requirement = ctx.spec.requirement(candidate["requirement"])
    criteria = "\n".join(f'- **{ac["id"]}**: {ac["text"]}' for ac in requirement["acceptance_criteria"]
                         if ac["id"] in candidate["criteria"])
    replayed = "\n".join(f'{number}. {entry["step"]}  \n   `{entry["result"]}`'
                         for number, entry in enumerate(reproduction["replayed"], 1)) or "Nothing was replayed."
    outcome = {
        REPRODUCED: "**Reproduced** from scratch with new test data.",
        NOT_REPRODUCED: "**Not reproduced**: the same steps from scratch gave the expected result. Treat as intermittent.",
        REPLAY_FAILED: "**Could not be replayed**: the steps did not complete when repeated from scratch. See the log below.",
    }[reproduction["outcome"]]
    if analysis:
        questions = "\n".join(f"- {question}" for question in analysis["questions"]) or "- None."
        assessment = (f'| | |\n|---|---|\n| Suggested title | {analysis["title"]} |\n'
                      f'| Classification | `{analysis["classification"]}` |\n| Confidence | {analysis["confidence"]} |\n\n'
                      f'{analysis["summary"]}\n\n**Why:** {analysis["reasoning"]}\n\n**To check before confirming:**\n{questions}')
    else:
        assessment = "The analyst produced no valid assessment. The facts above are complete without it."
    steps = "\n".join(f"{number}. {step}" for number, step in enumerate(candidate["steps"], 1))
    video = f'`{reproduction["video"]}`' if reproduction["video"] else "not recorded"
    if candidate.get("level", "ui") == "ui":
        watch = (f'- Video of the reproduction: {video}\n'
                 f'- Final screen of the reproduction: `{reproduction["screenshot"] or "not captured"}`\n'
                 f'- Screen from the original execution: `{candidate["screenshot"]}`')
        shown = "What the page showed in the reproduction"
    else:
        watch = (f'This is a {candidate["level"]} scenario: there is no screen, so there is no video. The reproduction is the '
                 f'exchange with the service, repeated from scratch with new data.\n\n'
                 f'- Exchange of the reproduction: `{reproduction["evidence"]}`\n'
                 f'- Exchange of the original execution: `{candidate["snapshot"]}`')
        shown = "What the service answered in the reproduction"
    return f"""# {candidate["id"]}: bug candidate, awaiting QA triage

**This is not a ticket yet.** A scenario failed and the failure was confirmed from the evidence. Whether it is
a bug is your decision. Look at the reproduction, compare expected and actual, then confirm or reject below.

| | |
|---|---|
| Scenario | {candidate["tc"]}: {scenario["name"]} |
| Test level | {candidate.get("level", "ui")} |
| Requirement | {requirement["id"]}: {requirement["title"]} (risk {requirement["risk"]}) |
| Suggested severity | {candidate["severity"]}, from the risk of the requirement |
| Reproduction | {reproduction["outcome"]} |
| Run | {ctx.audit.run_id} |

## 1. Watch

{watch}

## 2. The scenario

Also in `{folder}/scenario.feature`, ready to run on its own.

```gherkin
{scenario_feature(ctx, scenario).rstrip()}
```

## 3. Expected

{criteria}

The step that failed: `{candidate["expected"]}`

## 4. Actual

- Original execution, executor: {candidate["actual_executor"]}
- Original execution, independent checker: {candidate["actual_checker"]}
- Reproduction, independent checker: {reproduction["checker"]["reason"] or "not judged"}

{shown}:

```
{excerpt(ctx.store.read(reproduction["evidence"] or candidate["snapshot"]))}
```

## 5. Reproduction

{outcome}

{replayed}

## 6. Analyst's assessment

Written by a model. It is a hypothesis to help you decide, not a finding. Everything above this section is
computed from the execution and the evidence.

{assessment}

## 7. Steps to reproduce by hand

{steps}

## 8. Decide

Confirm it is a bug (this creates the ticket):

```
python -m qa_audit triage runs/{ctx.audit.run_id} {candidate["id"]} --confirm --qa "Your Name"
```

Reject it, saying why (`not-a-bug`, `test-error`, `requirement-unclear`, `environment` or `duplicate`):

```
python -m qa_audit triage runs/{ctx.audit.run_id} {candidate["id"]} --reject --reason test-error --qa "Your Name" --comment "..."
```
"""


def make_bug_investigator(ctx: Context):
    def bug_investigation(state: dict) -> dict:
        scenarios = {scenario["tc"]: scenario for scenario in state["scenarios"]}
        executions = {execution["tc"]: execution for execution in state["executions"]}
        bugs = []
        for candidate in state["report"]["candidates"]:
            folder, scenario = f'05-bugs/{candidate["id"]}', scenarios[candidate["tc"]]
            reproduction = reproduce(ctx, candidate, executions[candidate["tc"]], folder)
            analysis = analyse(ctx, candidate, reproduction, scenario)
            ctx.store.write(REPRODUCER, f"{folder}/scenario.feature", scenario_feature(ctx, scenario))
            ctx.store.write_json(REPRODUCER, f"{folder}/candidate.json",
                                 candidate | {"scenario": scenario["name"], "reproduction": reproduction["outcome"],
                                              "video": reproduction["video"], "analysis": analysis})
            ctx.store.write(REPRODUCER, f"{folder}/report.md", _report(ctx, candidate, reproduction, analysis, scenario))
            ctx.audit.record(REPRODUCER, "bug.packaged", bug=candidate["id"], tc=candidate["tc"],
                             reproduction=reproduction["outcome"], video=bool(reproduction["video"]),
                             classification=analysis["classification"] if analysis else "")
            bugs.append({"id": candidate["id"], "tc": candidate["tc"], "title": candidate["title"],
                         "severity": candidate["severity"], "requirement": candidate["requirement"],
                         "reproduction": reproduction["outcome"], "package": f"{folder}/report.md",
                         "classification": analysis["classification"] if analysis else "no assessment"})
        return {"bugs": bugs}

    return bug_investigation
