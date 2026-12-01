"""The pipeline as a LangGraph state graph: stages, gates, bounded revision loops and fan-out."""
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .context import Context, StageBlocked
from .stages.automation import make_engineer
from .stages.bugs import make_bug_investigator
from .stages.check import make_checker
from .stages.cleanup import make_cleanup_auditor, make_janitor
from .stages.cost import make_cost_auditor
from .stages.design import make_design_gate, make_designer
from .stages.gate import make_gate
from .stages.intake import make_field_scout
from .stages.manual import make_executor
from .stages.pr import make_pr_builder
from .stages.report import make_reporter
from .stages.service import make_service_executor
from .stages.verify import make_verifier

AWAITING_REVIEW, BLOCKED = "AWAITING_HUMAN_REVIEW", "BLOCKED"
CLOSING = "test_data_janitor"  # where every path ends up: clean the data, audit the cost, then PR or stop


class State(TypedDict, total=False):
    field_gaps: list[dict]
    stale_fields: list[str]
    ui_inventory: dict[str, list[dict]]
    db_schema: dict[str, list[str]] | None
    feature_text: str
    design_round: int
    design_findings: list[dict]
    scenarios: list[dict]
    scenario: dict  # input of one manual-executor instance
    executions: Annotated[list[dict], operator.add]  # parallel executors append here
    checks: list[dict]
    report: dict
    bugs: list[dict]
    decisions: list[dict]
    automation_round: int
    test_source: str
    verification: dict
    cleanup: dict
    cleanup_audit: dict
    cost: dict
    pr: str
    blocked: str
    status: str


def build_graph(ctx: Context):
    def guarded(stage):
        """Fail closed: a stage that cannot pass its controls stops the run instead of crashing it
        or letting unchecked work through."""
        def node(state: State) -> dict:
            try:
                return stage(state)
            except StageBlocked as exc:
                ctx.audit.record(exc.actor, "run.blocked", reason=exc.reason)
                earlier = state.get("blocked")
                return {"blocked": f"{earlier}; {exc}" if earlier else str(exc)}
        return node

    def finalize(state: State) -> dict:
        status = BLOCKED if state.get("blocked") else AWAITING_REVIEW
        report, cost = state.get("report", {}), state.get("cost", {})
        database = ("no database" if ctx.spec.database is None
                    else state.get("cleanup_audit", {}).get("verdict", "NOT VERIFIED"))
        summary = {
            "run_id": ctx.audit.run_id, "run_tag": ctx.tag, "status": status, "blocked_reason": state.get("blocked", ""),
            "spec": ctx.spec.path.name, "design_rounds": state.get("design_round", 0),
            "results": report.get("counts", {}), "bug_candidates": [bug["id"] for bug in state.get("bugs", [])],
            "automated": sorted(d["tc"] for d in state.get("decisions", []) if d["automate"]) if status != BLOCKED else [],
            "automation_rounds": state.get("automation_round", 0),
            "cleanup": database, "field_gaps": len(state.get("field_gaps", [])),
            "cost_usd": round(cost.get("total_usd", 0.0), 6), "saved_pct": round(cost.get("saved_pct", 0.0), 1),
            "baseline_tier": cost.get("baseline_tier", ""), "model_calls": cost.get("calls", 0),
            "pull_request": state.get("pr", ""),
        }
        ctx.store.write_json("pipeline", "summary.json", summary)
        ctx.audit.record("pipeline", "run.finished", status=status)
        return {"status": status}

    def unless_blocked(target: str):
        return lambda state: CLOSING if state.get("blocked") else target

    def after_design_gate(state: State):
        if state.get("blocked"):
            return CLOSING
        if state["design_findings"]:
            return "test_designer"  # revise, with the gate's findings as feedback
        # one executor per scenario, chosen by its test level: a model in a browser for the UI, code below it
        return [Send("manual_executor" if scenario["level"] == "ui" else "service_executor", {"scenario": scenario})
                for scenario in state["scenarios"]]

    def after_automation_gate(state: State):
        return "automation_engineer" if any(d["automate"] for d in state["decisions"]) else CLOSING

    def after_verifier(state: State):
        if state.get("blocked"):
            return CLOSING
        return "automation_engineer" if state["verification"]["verdict"] == "REJECTED" else CLOSING

    def after_cost_auditor(state: State):
        return "finalize" if state.get("blocked") else "pr_builder"

    graph = StateGraph(State)
    for name, stage in [
        ("field_scout", make_field_scout(ctx)),
        ("test_designer", make_designer(ctx)), ("design_gate", make_design_gate(ctx)),
        ("manual_executor", make_executor(ctx)), ("service_executor", make_service_executor(ctx)),
        ("execution_checker", make_checker(ctx)),
        ("test_reporter", make_reporter(ctx)), ("bug_investigation", make_bug_investigator(ctx)),
        ("automation_gate", make_gate(ctx)),
        ("automation_engineer", make_engineer(ctx)), ("automation_verifier", make_verifier(ctx)),
        ("test_data_janitor", make_janitor(ctx)), ("cleanup_auditor", make_cleanup_auditor(ctx)),
        ("cost_auditor", make_cost_auditor(ctx)), ("pr_builder", make_pr_builder(ctx)),
    ]:
        graph.add_node(name, guarded(stage))
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "field_scout")
    graph.add_conditional_edges("field_scout", unless_blocked("test_designer"), ["test_designer", CLOSING])
    graph.add_conditional_edges("test_designer", unless_blocked("design_gate"), ["design_gate", CLOSING])
    graph.add_conditional_edges("design_gate", after_design_gate, ["test_designer", "manual_executor", "service_executor", CLOSING])
    graph.add_edge("manual_executor", "execution_checker")
    graph.add_edge("service_executor", "execution_checker")
    graph.add_edge("execution_checker", "test_reporter")
    graph.add_edge("test_reporter", "bug_investigation")
    graph.add_edge("bug_investigation", "automation_gate")
    graph.add_conditional_edges("automation_gate", after_automation_gate, ["automation_engineer", CLOSING])
    graph.add_conditional_edges("automation_engineer", unless_blocked("automation_verifier"),
                                ["automation_verifier", CLOSING])
    graph.add_conditional_edges("automation_verifier", after_verifier, ["automation_engineer", CLOSING])
    # The closing sequence runs on every path, blocked or not: a failed run still cleans up and is still costed.
    graph.add_edge("test_data_janitor", "cleanup_auditor")
    graph.add_edge("cleanup_auditor", "cost_auditor")
    graph.add_conditional_edges("cost_auditor", after_cost_auditor, ["pr_builder", "finalize"])
    graph.add_edge("pr_builder", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()
