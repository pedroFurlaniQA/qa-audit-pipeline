"""The pipeline as a LangGraph state graph: stages, gates, bounded revision loops and fan-out."""
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .context import Context, StageBlocked
from .stages.automation import make_engineer
from .stages.check import make_checker
from .stages.design import make_design_gate, make_designer
from .stages.gate import make_gate
from .stages.manual import make_executor
from .stages.pr import make_pr_builder
from .stages.report import make_reporter
from .stages.verify import make_verifier

AWAITING_REVIEW, BLOCKED = "AWAITING_HUMAN_REVIEW", "BLOCKED"


class State(TypedDict, total=False):
    feature_text: str
    design_round: int
    design_findings: list[dict]
    scenarios: list[dict]
    scenario: dict  # input of one manual-executor instance
    executions: Annotated[list[dict], operator.add]  # parallel executors append here
    checks: list[dict]
    report: dict
    decisions: list[dict]
    automation_round: int
    test_source: str
    verification: dict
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
                return {"blocked": str(exc)}
        return node

    def finalize(state: State) -> dict:
        status = BLOCKED if state.get("blocked") else AWAITING_REVIEW
        report = state.get("report", {})
        summary = {
            "run_id": ctx.audit.run_id, "status": status, "blocked_reason": state.get("blocked", ""),
            "spec": ctx.spec.path.name, "design_rounds": state.get("design_round", 0),
            "results": report.get("counts", {}), "defects": [defect["id"] for defect in report.get("defects", [])],
            "automated": sorted(d["tc"] for d in state.get("decisions", []) if d["automate"]) if status != BLOCKED else [],
            "automation_rounds": state.get("automation_round", 0), "pull_request": state.get("pr", ""),
        }
        ctx.store.write_json("pipeline", "summary.json", summary)
        ctx.audit.record("pipeline", "run.finished", status=status)
        return {"status": status}

    def after_designer(state: State):
        return "finalize" if state.get("blocked") else "design_gate"

    def after_design_gate(state: State):
        if state.get("blocked"):
            return "finalize"
        if state["design_findings"]:
            return "test_designer"  # revise, with the gate's findings as feedback
        return [Send("manual_executor", {"scenario": scenario}) for scenario in state["scenarios"]]

    def after_automation_gate(state: State):
        return "automation_engineer" if any(d["automate"] for d in state["decisions"]) else "pr_builder"

    def after_engineer(state: State):
        return "finalize" if state.get("blocked") else "automation_verifier"

    def after_verifier(state: State):
        if state.get("blocked"):
            return "finalize"
        return "automation_engineer" if state["verification"]["verdict"] == "REJECTED" else "pr_builder"

    graph = StateGraph(State)
    for name, stage in [
        ("test_designer", make_designer(ctx)), ("design_gate", make_design_gate(ctx)),
        ("manual_executor", make_executor(ctx)), ("execution_checker", make_checker(ctx)),
        ("test_reporter", make_reporter(ctx)), ("automation_gate", make_gate(ctx)),
        ("automation_engineer", make_engineer(ctx)), ("automation_verifier", make_verifier(ctx)),
        ("pr_builder", make_pr_builder(ctx)),
    ]:
        graph.add_node(name, guarded(stage))
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "test_designer")
    graph.add_conditional_edges("test_designer", after_designer, ["design_gate", "finalize"])
    graph.add_conditional_edges("design_gate", after_design_gate, ["test_designer", "manual_executor", "finalize"])
    graph.add_edge("manual_executor", "execution_checker")
    graph.add_edge("execution_checker", "test_reporter")
    graph.add_edge("test_reporter", "automation_gate")
    graph.add_conditional_edges("automation_gate", after_automation_gate, ["automation_engineer", "pr_builder"])
    graph.add_conditional_edges("automation_engineer", after_engineer, ["automation_verifier", "finalize"])
    graph.add_conditional_edges("automation_verifier", after_verifier, ["automation_engineer", "pr_builder", "finalize"])
    graph.add_edge("pr_builder", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()
