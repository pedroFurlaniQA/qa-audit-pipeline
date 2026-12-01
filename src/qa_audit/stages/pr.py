"""Stage 8: the pull request package. The last thing an agent does; the decision is a human's.

No agent opens, approves or merges anything. This stage writes the description a reviewer
needs to decide: what is being added, what was checked and how, what is still open, and how
to verify that nothing was changed after the fact.
"""
from ..context import Context
from .report import coverage_rows, table

ACTOR = "pr-builder"


def make_pr_builder(ctx: Context):
    def pr_builder(state: dict) -> dict:
        report, decisions = state["report"], state["decisions"]
        verification = state.get("verification")
        results = report["results"]
        approved = [decision["tc"] for decision in decisions if decision["automate"]]
        held = [decision for decision in decisions if not decision["automate"]]
        automation = {decision["tc"]: "automated" if decision["automate"] else f'not automated ({decision["reason"]})'
                      for decision in decisions}
        name_of = {result["tc"]: result["name"] for result in results}

        if verification:
            folder = verification["folder"]
            change = (f"Adds {len(verification['tests'])} automated end-to-end tests for `{ctx.spec.feature}`, "
                      f"generated from scenarios that passed manual execution and an independent check.")
            files = table(["File", "Written by", "Purpose"], [
                [f'`{folder}/{verification["file"]}`', "automation-engineer", "The tests under review"],
                [f"`{folder}/conftest.py`", "pipeline (fixed harness)", "Fixtures: page, base_url, data"],
                [f"`{folder}/pytest.ini`", "pipeline (fixed harness)", "Strict markers"],
            ])
            runs = table(["Test", *[f"Run {n}" for n in range(1, verification["runs"] + 1)]],
                         [[f"`{name}`", *["pass" if ok else "FAIL" for ok in outcomes]]
                          for name, outcomes in sorted(verification["tests"].items())])
            verified = (f'Static review: {verification["static_review"]}. Suite executed {verification["runs"]} times '
                        f'in a row (round {verification["round"]} of the engineer\'s work).\n\n{runs}')
        else:
            change = "No scenario was eligible for automation in this run. This package carries the test report only."
            files, verified = "No files to add.", "Not applicable."

        defects = report["defects"]
        sections = [
            f"# test(e2e): automated regression tests for {ctx.spec.feature}",
            "## Summary",
            change + f" Run `{ctx.audit.run_id}`.",
            "## Files in this change",
            files,
            "## Manual test results",
            table(["Test case", "Scenario", "Result", "Automation"],
                  [[r["tc"], r["name"], f'**{r["result"]}**', automation[r["tc"]]] for r in results])
            + "\n\nFull report: `04-report/test-report.md`.",
            "## Automation verification",
            verified,
            "## Not automated, and why",
            table(["Test case", "Scenario", "Reason", "What unblocks it"],
                  [[d["tc"], name_of[d["tc"]], d["reason"], d["detail"]] for d in held]) if held else "Nothing was held back.",
            "## Open defects",
            table(["Defect", "Severity", "Requirement", "Title"],
                  [[f'`04-report/defects/{d["id"]}.md`', d["severity"], d["requirement"], d["title"]] for d in defects])
            if defects else "None.",
            "## Traceability",
            table(["Requirement", "Risk", "Criterion", "Test cases", "Manual result", "Automation"],
                  coverage_rows(ctx, results, automation)),
            "## Controls passed to get here",
            "\n".join([
                f'- Design gate approved the Gherkin in round {state["design_round"]}: lint clean, every acceptance criterion covered.',
                "- Every executed step has a screenshot and a page snapshot, hashed into the audit trail.",
                "- Every expected result was re-judged blind by a second agent; only confirmed passes were automated.",
                "- The generated tests passed the static review before any of them was executed.",
                f"- The suite passed {verification['runs']} consecutive runs." if verification else "- No automation in this run.",
                "- No agent wrote outside its own area, and no artifact was overwritten.",
            ]),
            "## Integrity",
            f"Audit trail head when this package was built: `{ctx.audit.head}`.\n\n"
            f"Verify that nothing changed since:\n\n```\npython -m qa_audit verify runs/{ctx.audit.run_id}\n```",
            "## Reviewer checklist",
            "\n".join([
                "- [ ] The scenarios test the requirements, not just the current behaviour.",
                "- [ ] Each automated test asserts the expected result of its scenario, nothing weaker.",
                "- [ ] The open defects are real and correctly prioritised.",
                "- [ ] The scenarios held back from automation have an owner.",
                "- [ ] `verify` reports the run as intact.",
            ]),
            "## Decision",
            f"Recorded by a human, never by an agent:\n\n```\npython -m qa_audit review runs/{ctx.audit.run_id} "
            '--approve --reviewer "Your Name"\n'
            f'python -m qa_audit review runs/{ctx.audit.run_id} --request-changes --reviewer "Your Name" --comment "..."\n```',
        ]
        ctx.store.write(ACTOR, "08-pr/PR.md", "\n\n".join(sections) + "\n")
        ctx.audit.record(ACTOR, "pr.prepared", automated=approved, held=[decision["tc"] for decision in held])
        return {"pr": "08-pr/PR.md"}

    return pr_builder
