"""Stage 5: the automation gate decides, per scenario, whether automation may start.

It is a written policy, not a model's opinion: the same results always give the same decision,
and every refusal carries a reason code a human can act on.
"""
from ..context import Context

ACTOR = "automation-gate"

# reason code -> what it means and what unblocks it
REASONS = {
    "ELIGIBLE": "passed manually and the pass was confirmed by the independent check",
    "SUSPECTED_BUG": "the scenario fails against the current build and is a bug candidate awaiting triage; automate once it is settled",
    "DISPUTED_RESULT": "executor and checker disagree; a human must settle the result first",
    "EXECUTION_BLOCKED": "the manual execution did not complete; there is no checked behaviour to automate",
    "INVALID_EVIDENCE": "evidence is missing; the manual result cannot be trusted",
    "MANUAL_ONLY": "tagged @manual: needs human judgement and stays a manual test",
}
_BY_RESULT = {"PASS": "ELIGIBLE", "FAIL": "SUSPECTED_BUG", "DISPUTED": "DISPUTED_RESULT",
              "BLOCKED": "EXECUTION_BLOCKED", "INVALID EVIDENCE": "INVALID_EVIDENCE"}


def decide(result: dict) -> dict:
    code = "MANUAL_ONLY" if "@manual" in result["tags"] else _BY_RESULT[result["result"]]
    return {"tc": result["tc"], "automate": code == "ELIGIBLE", "reason": code, "detail": REASONS[code]}


def make_gate(ctx: Context):
    def automation_gate(state: dict) -> dict:
        decisions = [decide(result) for result in state["report"]["results"]]
        ctx.store.write_json(ACTOR, "06-gate/decisions.json", {"policy": REASONS, "decisions": decisions})
        for decision in decisions:
            ctx.audit.record(ACTOR, "gate.automation", tc=decision["tc"], automate=decision["automate"],
                             reason=decision["reason"])
        return {"decisions": decisions}

    return automation_gate
