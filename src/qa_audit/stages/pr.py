"""Stage 8: the pull request package. The last thing an agent does; the decision is a human's.

No agent opens, approves or merges anything. This stage writes the description a reviewer
needs to decide: what is being added, what was checked and how, what is still open, and how
to verify that nothing was changed after the fact.
"""
from ..context import Context
from .cost import money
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
            change = (f"Adds {len(verification['tests'])} automated tests for `{ctx.spec.feature}`, "
                      f"generated from scenarios that passed manual execution and an independent check.")
            files = table(["File", "Written by", "Purpose"], [
                [f'`{folder}/{verification["file"]}`', "automation-engineer", "The tests under review"],
                [f"`{folder}/conftest.py`", "pipeline (fixed harness)", "Fixtures: page, api, db, base_url, data, fake"],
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

        bugs = state.get("bugs", [])

        cleanup, cleanup_audit = state.get("cleanup"), state.get("cleanup_audit")
        if cleanup_audit:
            created = cleanup["rows_created_by_the_run"]
            deleted = {rule["table"]: rule["deleted"] for rule in cleanup["deleted"]}
            before, after = cleanup_audit["rows_before_the_run"], cleanup_audit["rows_after_cleanup"]
            cleanup_text = table(
                ["Table", "Rows created by the run", "Deleted", "Rows before the run", "Rows after cleanup"],
                [[name, created.get(name, 0), deleted.get(name, 0), before.get(name, 0), after.get(name, 0)]
                 for name in sorted(after)]
            ) + (f'\n\nVerified by `cleanup-auditor` through a read-only connection: no row carrying the run tag '
                 f'`{cleanup_audit["run_tag"]}` is left in any table, and every table is back to its size before the run. '
                 "The scenarios, evidence, report and automated tests stay in the run directory; the database keeps "
                 "nothing from this run.")
        else:
            cleanup_text = "The spec declares no database, so there was nothing to clean."

        cost = state["cost"]
        cost_text = (
            f'{cost["calls"]} model calls, {money(cost["total_usd"])} of a {money(cost["budget_usd"])} budget. '
            f'The same calls with every agent on the {cost["baseline_tier"]} tier would have cost '
            f'{money(cost["baseline_usd"])}: routing saved {cost["saved_pct"]:.0f}%. '
            f'Spent on rework: {money(cost["rework_usd"])}.'
            + (" Token counts are estimates in offline mode." if cost["estimated"] else "") + "\n\n"
            + table(["Agent", "Tier", "Calls", "Rejected", "Cost", "Recommendation"],
                    [[row["agent"], row["tier"], row["calls"], row["rejected"], money(row["cost_usd"]), row["action"]]
                     for row in cost["by_agent"]])
            + "\n\nFull breakdown and the basis of each recommendation: `10-cost/cost-report.md`."
        )

        gaps, stale = state.get("field_gaps", []), state.get("stale_fields", [])
        gap_parts = []
        if gaps:
            gap_parts.append("Inputs found in the system that the field catalog does not mention. Proposed entries are in "
                             "`00-intake/field-proposals.yaml`; add them to the catalog or list them as not generated.\n\n"
                             + table(["Page", "Input", "Type"], [[gap["page"], gap["label"], gap["kind"]] for gap in gaps]))
        if stale:
            gap_parts.append("Catalog entries whose input was not found on its page: " + ", ".join(f"`{name}`" for name in stale) + ".")
        gaps_text = "\n\n".join(gap_parts) or ("None. Every input of the system is in the field catalog or explicitly "
                                               "listed as not generated.")
        given: dict[str, set[str]] = {}
        for entry in ctx.retrieved:
            for card_id in entry["cards"]:
                given.setdefault(card_id, set()).add(entry["agent"])
        if given:
            cards = ctx.knowledge.cards
            unreviewed = sorted(card_id for card_id in given if cards[card_id].kind == "card" and not cards[card_id].reviewed_by)
            standards_text = (
                "The rules of the knowledge base that were retrieved for the agents in this run, where each one comes "
                "from, and the gate rule that fails a run when it is ignored. A card without a gate rule is guidance "
                "only.\n\n"
                + table(["Card", "Source", "Section", "Given to", "Enforced by"],
                        [[card_id, cards[card_id].source, cards[card_id].section or cards[card_id].kind, ", ".join(sorted(given[card_id])),
                          ", ".join(cards[card_id].enforced_by) or "guidance only"] for card_id in sorted(given)])
                + (f"\n\n{len(unreviewed)} of these cards have not been signed off by a person (`reviewed_by` is empty): "
                   "compare them with the section they cite. The knowledge base as used is in `00-intake/knowledge.json`."
                   if unreviewed else "\n\nEvery card was signed off by a person. The knowledge base as used is in "
                                      "`00-intake/knowledge.json`."))
        else:
            standards_text = "No rule card was retrieved in this run."
        levels = sorted({result["level"] for result in results})
        sections = [
            f"# test: automated regression tests for {ctx.spec.feature}",
            "## Summary",
            change + f" Run `{ctx.audit.run_id}`.",
            "## Files in this change",
            files,
            "## Manual test results",
            table(["Test case", "Level", "Scenario", "Result", "Automation"],
                  [[r["tc"], r["level"], r["name"], f'**{r["result"]}**', automation[r["tc"]]] for r in results])
            + "\n\nFull report: `04-report/test-report.md`.",
            "## Automation verification",
            verified,
            "## Not automated, and why",
            table(["Test case", "Scenario", "Reason", "What unblocks it"],
                  [[d["tc"], name_of[d["tc"]], d["reason"], d["detail"]] for d in held]) if held else "Nothing was held back.",
            "## Bug candidates awaiting QA triage",
            ("Not tickets yet. Each failed scenario was reproduced on video and packaged with a report and the scenario. "
             "A QA engineer confirms or rejects each one with `python -m qa_audit triage`; a confirmed candidate becomes "
             "a ticket. This pull request cannot be approved while a candidate is untriaged.\n\n"
             + table(["Candidate", "Scenario", "Reproduction", "Analyst's classification", "Suggested severity", "Package"],
                     [[bug["id"], bug["tc"], bug["reproduction"], bug["classification"], bug["severity"],
                       f'`{bug["package"]}`'] for bug in bugs])) if bugs else "None.",
            "## Standards applied",
            standards_text,
            "## Test data cleanup",
            cleanup_text,
            "## Model usage and cost",
            cost_text,
            "## Setup gaps for the QA engineer",
            gaps_text,
            "## Traceability",
            table(["Requirement", "Risk", "Criterion", "Test cases", "Manual result", "Automation"],
                  coverage_rows(ctx, results, automation)),
            "## Controls passed to get here",
            "\n".join([
                f'- Design gate approved the Gherkin in round {state["design_round"]}: lint clean, every acceptance criterion covered.',
                f'- Test levels covered: {", ".join(levels)}. Every level a requirement declares has a scenario.',
                "- Every executed step has its evidence (page snapshot and screenshot, or the HTTP exchange or database "
                "query), hashed into the audit trail.",
                "- Every expected result was re-judged blind by a second agent; only confirmed passes were automated.",
                "- The generated tests passed the static review, clean code rules included, before any of them was executed.",
                f"- The suite passed {verification['runs']} consecutive runs." if verification else "- No automation in this run.",
                (f"- Mutation check: with each scenario's expected result removed from the page, "
                 f"{verification['mutation']['killed']} of {verification['mutation']['mutated']} tests failed, as they must "
                 "(below the UI, the response itself is withheld)."
                 if verification and verification.get("mutation") else "- No mutation check in this run."),
                "- Every scenario step is a sentence of the step vocabulary and names elements that exist in the UI inventory.",
                f"- The design gate applied {len(ctx.knowledge.guardrails)} guardrails added by the QA from earlier mistakes."
                if ctx.knowledge else "- No knowledge base in this run.",
                "- No agent wrote outside its own area, and no artifact was overwritten.",
                "- Generated field values came from the QA's field catalog, not from a model or a database.",
                ("- The test data created by the run was deleted and the database was verified clean."
                 if cleanup_audit else "- No database in this run."),
                f'- Every model call was metered against a budget of {money(cost["budget_usd"])}.',
            ]),
            "## Integrity",
            f"Audit trail head when this package was built: `{ctx.audit.head}`.\n\n"
            f"Verify that nothing changed since:\n\n```\npython -m qa_audit verify runs/{ctx.audit.run_id}\n```",
            "## Reviewer checklist",
            "\n".join([
                "- [ ] The scenarios test the requirements, not just the current behaviour.",
                "- [ ] Each automated test asserts the expected result of its scenario, nothing weaker.",
                "- [ ] Every bug candidate has been triaged, and the confirmed ones have a ticket.",
                "- [ ] The scenarios held back from automation have an owner.",
                "- [ ] The setup gaps, if any, have been added to the field catalog or declared as not generated.",
                "- [ ] The cost recommendations have an owner, or a reason to keep the current routing.",
                "- [ ] The rule cards applied in this run have been compared with the documents they cite.",
                "- [ ] `verify` reports the run as intact.",
            ]),
            "## Decision",
            f"Recorded by a human, never by an agent:\n\n```\npython -m qa_audit review runs/{ctx.audit.run_id} "
            '--approve --reviewer "Your Name"\n'
            f'python -m qa_audit review runs/{ctx.audit.run_id} --request-changes --reviewer "Your Name" --comment "..."\n```',
        ]
        ctx.store.write(ACTOR, "11-pr/PR.md", "\n\n".join(sections) + "\n")
        ctx.audit.record(ACTOR, "pr.prepared", automated=approved, held=[decision["tc"] for decision in held])
        return {"pr": "11-pr/PR.md"}

    return pr_builder
