"""Stage 4: the test report, the defect reports and requirement coverage.

Nothing here is written by a model. Every number and every statement is computed from the
checked results, so the report cannot say something the evidence does not support.
"""
from ..context import Context
from .check import BLOCKED, CONFIRMED_FAIL, CONFIRMED_PASS, DISPUTED, INVALID_EVIDENCE

ACTOR = "test-reporter"
RESULT = {CONFIRMED_PASS: "PASS", CONFIRMED_FAIL: "FAIL", DISPUTED: "DISPUTED", BLOCKED: "BLOCKED",
          INVALID_EVIDENCE: "INVALID EVIDENCE"}
SEVERITY = {"high": "High", "medium": "Medium", "low": "Low"}


def table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _excerpt(text: str, lines: int = 12) -> str:
    return "\n".join(text.strip().splitlines()[:lines])


def build_results(scenarios: list[dict], executions: list[dict], checks: list[dict]) -> list[dict]:
    by_tc = {execution["tc"]: execution for execution in executions}
    checked = {check["tc"]: check for check in checks}
    results = []
    for scenario in sorted(scenarios, key=lambda scenario: scenario["tc"]):
        tc = scenario["tc"]
        results.append({
            "tc": tc, "name": scenario["name"], "requirements": scenario["requirements"],
            "criteria": scenario["criteria"], "tags": scenario["tags"],
            "executor": by_tc[tc]["verdict"], "check": checked[tc]["verdict"],
            "result": RESULT[checked[tc]["verdict"]], "note": checked[tc]["note"],
        })
    return results


def build_defects(ctx: Context, results: list[dict], executions: list[dict], checks: list[dict]) -> list[dict]:
    by_tc = {execution["tc"]: execution for execution in executions}
    checked = {check["tc"]: check for check in checks}
    defects = []
    for result in results:
        if result["result"] != "FAIL":
            continue
        execution = by_tc[result["tc"]]
        failed = next(step for step in execution["steps"] if step["status"] == "failed")
        judgement = next(j for j in checked[result["tc"]]["judgements"] if j["index"] == failed["index"])
        requirement = ctx.spec.requirement(result["requirements"][0])
        defects.append({
            "id": f"DEF-{len(defects) + 1:03d}", "tc": result["tc"], "requirement": requirement["id"],
            "criteria": result["criteria"], "severity": SEVERITY[requirement["risk"]],
            "title": f'{requirement["title"]}: "{result["name"]}" fails',
            "steps": [f'{step["keyword"]} {step["text"]}' for step in execution["steps"]],
            "expected": f'{failed["keyword"]} {failed["text"]}',
            "actual_executor": failed["detail"], "actual_checker": judgement["reason"],
            "snapshot": failed["snapshot"], "screenshot": failed["screenshot"],
        })
    return defects


def _defect_markdown(ctx: Context, defect: dict) -> str:
    steps = "\n".join(f"{number}. {step}" for number, step in enumerate(defect["steps"], 1))
    return f"""# {defect["id"]}: {defect["title"]}

| Field | Value |
|---|---|
| Severity | {defect["severity"]} (from the risk of {defect["requirement"]}) |
| Requirement | {defect["requirement"]} / {", ".join(defect["criteria"])} |
| Found by | {defect["tc"]}, manual execution, confirmed by independent check |
| Run | {ctx.audit.run_id} |
| Status | Open, awaiting triage by a human |

## Steps to reproduce

{steps}

## Expected

{defect["expected"]}

## Actual

- Executor: {defect["actual_executor"]}
- Checker (blind, from the evidence): {defect["actual_checker"]}

## Evidence

- Screenshot: `{defect["screenshot"]}`
- Page snapshot: `{defect["snapshot"]}`

```
{_excerpt(ctx.store.read(defect["snapshot"]))}
```
"""


def coverage_rows(ctx: Context, results: list[dict], automation: dict[str, str] | None = None) -> list[list]:
    """Requirement -> criterion -> test cases -> result (-> automation status, once it exists)."""
    rows = []
    for ac, requirement in ctx.spec.criteria.items():
        covering = [result for result in results if ac in result["criteria"]]
        cases = ", ".join(result["tc"] for result in covering) or "none"
        outcome = ", ".join(sorted({result["result"] for result in covering})) or "NOT COVERED"
        row = [requirement["id"], requirement["risk"], ac, cases, outcome]
        if automation is not None:
            row.append(", ".join(automation.get(result["tc"], "-") for result in covering) or "-")
        rows.append(row)
    return rows


def make_reporter(ctx: Context):
    def test_reporter(state: dict) -> dict:
        executions, checks = state["executions"], state["checks"]
        results = build_results(state["scenarios"], executions, checks)
        defects = build_defects(ctx, results, executions, checks)
        counts = {label: sum(result["result"] == label for result in results) for label in RESULT.values()}
        attention = [result for result in results if result["result"] not in ("PASS", "FAIL")]

        for defect in defects:
            ctx.store.write(ACTOR, f'04-report/defects/{defect["id"]}.md', _defect_markdown(ctx, defect))
        defect_of = {defect["tc"]: defect["id"] for defect in defects}
        sections = [
            f"# Test report: {ctx.spec.feature}",
            f"Run `{ctx.audit.run_id}`. Spec `{ctx.spec.path.name}`. Scenarios designed in round "
            f'{state["design_round"]}, executed manually in a real browser, each expected result re-judged '
            "blind by an independent checker.",
            "## Summary",
            table(["Scenarios", *RESULT.values(), "Defects opened"],
                  [[len(results), *counts.values(), len(defects)]]),
            "## Results",
            table(["Test case", "Scenario", "Requirement", "Criteria", "Executor", "Independent check", "Result", "Defect"],
                  [[r["tc"], r["name"], ", ".join(r["requirements"]), ", ".join(r["criteria"]), r["executor"],
                    r["check"], f'**{r["result"]}**', defect_of.get(r["tc"], "")] for r in results]),
            "## Defects",
            table(["Defect", "Severity", "Requirement", "Title", "Report"],
                  [[d["id"], d["severity"], d["requirement"], d["title"], f'`04-report/defects/{d["id"]}.md`']
                   for d in defects]) if defects else "None.",
            "## Needs human attention",
            table(["Test case", "Result", "Why"], [[r["tc"], r["result"], r["note"]] for r in attention])
            if attention else "Nothing disputed, blocked or missing evidence.",
            "## Requirement coverage",
            table(["Requirement", "Risk", "Criterion", "Test cases", "Result"], coverage_rows(ctx, results)),
            "## Evidence",
            "Per step, under `02-manual/<test case>/`: `step-NN.png` (screenshot) and `step-NN.txt` (page snapshot). "
            "Independent judgements are in `03-check/<test case>.json`. Every file's SHA-256 is in `audit.jsonl`.",
        ]
        ctx.store.write(ACTOR, "04-report/test-report.md", "\n\n".join(sections) + "\n")
        report = {"results": results, "defects": defects, "counts": counts}
        ctx.store.write_json(ACTOR, "04-report/test-report.json", report)
        ctx.audit.record(ACTOR, "report.published", **counts, defects=len(defects))
        return {"report": report}

    return test_reporter
