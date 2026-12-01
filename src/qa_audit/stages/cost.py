"""Stage 9: the cost auditor. Where the tokens went, what the routing saved, what to try next.

Computed from the metered calls, not estimated after the fact: every model call was recorded
with its agent, model, tokens and cost when it happened. The recommendations are rules, so
the same run always gives the same advice, and each one says which quality signal it rests on.
"""
from ..context import Context, block
from ..routing import Routing, Tier
from .check import BLOCKED, DISPUTED
from .report import table

ACTOR = "cost-auditor"
REJECTION_THRESHOLD = 0.2  # share of calls rejected by output validation that triggers a review


def money(value: float) -> str:
    return f"${value:,.4f}"


def quality_signal(agent: str, state: dict) -> str:
    """What downstream controls said about this agent's work in this run. Empty means nothing bad."""
    checks = state.get("checks", [])
    if agent == "test-designer" and state.get("design_round", 1) > 1:
        return f'the design gate sent the scenarios back {state["design_round"] - 1} time(s)'
    if agent == "automation-engineer" and state.get("automation_round", 1) > 1:
        return f'the verifier sent the tests back {state["automation_round"] - 1} time(s)'
    if agent == "manual-executor":
        disputed = sum(check["verdict"] == DISPUTED for check in checks)
        blocked = sum(check["verdict"] == BLOCKED for check in checks)
        if disputed or blocked:
            return f"{disputed} result(s) disputed by the checker and {blocked} execution(s) blocked"
    return ""


def recommend(routing: Routing, tier: Tier, row: dict, signal: str) -> tuple[str, str]:
    if row["calls"] == 0:
        return "NOT USED", "no calls in this run"
    rejection_rate = row["rejected"] / row["calls"]
    if signal or rejection_rate >= REJECTION_THRESHOLD:
        why = signal or f'{row["rejected"]} of {row["calls"]} replies were rejected by output validation'
        stronger = routing.next_stronger(tier)
        advice = (f"tighten the prompt first; if it repeats, trial the {stronger.name} tier" if stronger
                  else "it is already on the strongest tier, so the prompt or the size of the task is the problem")
        return "REVIEW", f"{why}. Rework is paid for twice: {advice}."
    cheaper = routing.next_cheaper(tier)
    if cheaper:
        saving = row["cost_usd"] - cheaper.cost(row["input_tokens"], row["output_tokens"])
        return "DOWNGRADE CANDIDATE", (f"no rejected output and no rework on {tier.name}. Trial the {cheaper.name} tier "
                                       f"({cheaper.model}): {money(saving)} less per run at these token counts. "
                                       f"Measure it before changing the routing: `python -m qa_audit eval --agent "
                                       f'{row["agent"]} --tier {cheaper.name}`. Keep the change only if the evaluation '
                                       "still passes and the gates do not get worse.")
    return "KEEP", "cheapest tier, no rejected output, no rework"


def audit_cost(routing: Routing, usage: list[dict], state: dict) -> dict:
    baseline = routing.tiers[routing.baseline]
    rows = []
    for agent in routing.routes:
        calls = [call for call in usage if call["agent"] == agent]
        tier = routing.tier_for(agent)
        valid = [call for call in calls if call["valid"]]
        # everything except the first accepted call of a produce-once agent is rework; so is every rejected reply
        repeats = valid[1:] if agent in ("test-designer", "automation-engineer") else []
        row = {
            "agent": agent, "tier": tier.name, "model": tier.model, "why": routing.routes[agent]["why"],
            "calls": len(calls), "rejected": len(calls) - len(valid),
            "input_tokens": sum(call["input_tokens"] for call in calls),
            "output_tokens": sum(call["output_tokens"] for call in calls),
            "cost_usd": sum(call["cost_usd"] for call in calls),
            "rework_usd": sum(call["cost_usd"] for call in calls if not call["valid"])
                          + sum(call["cost_usd"] for call in repeats),
        }
        row["baseline_usd"] = baseline.cost(row["input_tokens"], row["output_tokens"])
        row["action"], row["recommendation"] = recommend(routing, tier, row, quality_signal(agent, state))
        rows.append(row)
    total = sum(row["cost_usd"] for row in rows)
    baseline_total = sum(row["baseline_usd"] for row in rows)
    notes = []
    if any(call["estimated"] for call in usage):
        notes.append("Token counts are estimates (4 characters per token): the offline stand-in reports no usage. "
                     "With a real model the provider's own counts are used.")
    if routing.tier_for("execution-checker").model == routing.tier_for("manual-executor").model:
        notes.append("The execution checker uses the same model as the executor. A different model makes the "
                     "independent check less likely to repeat the executor's mistakes.")
    return {
        "routing_file": routing.path.name, "budget_usd": routing.max_run_usd, "total_usd": total,
        "budget_used_pct": 100 * total / routing.max_run_usd,
        "baseline_tier": baseline.name, "baseline_usd": baseline_total, "saved_usd": baseline_total - total,
        "saved_pct": 100 * (baseline_total - total) / baseline_total if baseline_total else 0.0,
        "rework_usd": sum(row["rework_usd"] for row in rows), "calls": len(usage),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "estimated": any(call["estimated"] for call in usage), "by_agent": rows, "notes": notes,
    }


def make_cost_auditor(ctx: Context):
    def cost_auditor(state: dict) -> dict:
        usage = list(ctx.usage)
        cost = audit_cost(ctx.routing, usage, state)
        share = lambda row: f'{100 * row["cost_usd"] / cost["total_usd"]:.0f}%' if cost["total_usd"] else "-"  # noqa: E731
        sections = [
            f"# Model usage and cost: run {ctx.audit.run_id}",
            f'Routing from `{cost["routing_file"]}`. Prices are the ones in that file.',
            "## Summary",
            table(["Model calls", "Input tokens", "Output tokens", "Cost", "Budget", "Budget used",
                   f'Same calls, all on {cost["baseline_tier"]}', "Saved by routing", "Spent on rework"],
                  [[cost["calls"], f'{cost["input_tokens"]:,}', f'{cost["output_tokens"]:,}', money(cost["total_usd"]),
                    money(cost["budget_usd"]), f'{cost["budget_used_pct"]:.1f}%', money(cost["baseline_usd"]),
                    f'{money(cost["saved_usd"])} ({cost["saved_pct"]:.0f}%)', money(cost["rework_usd"])]]),
            "## By agent",
            table(["Agent", "Tier", "Model", "Calls", "Rejected", "Input tokens", "Output tokens", "Cost", "Share", "Rework"],
                  [[row["agent"], row["tier"], f'`{row["model"]}`', row["calls"], row["rejected"],
                    f'{row["input_tokens"]:,}', f'{row["output_tokens"]:,}', money(row["cost_usd"]), share(row),
                    money(row["rework_usd"])] for row in cost["by_agent"]]),
            "## Why each agent is on its tier",
            table(["Agent", "Tier", "Reason given by the QA"],
                  [[row["agent"], row["tier"], row["why"]] for row in cost["by_agent"]]),
            "## Recommendations",
            table(["Agent", "Action", "Basis"],
                  [[row["agent"], f'**{row["action"]}**', row["recommendation"]] for row in cost["by_agent"]]),
            "A recommendation is a prompt for a trial, not a change. The routing file is a rule file: only a "
            "person edits it, and one clean run is not enough evidence to move a tier.",
            "## Notes",
            "\n".join(f"- {note}" for note in cost["notes"]) or "None.",
        ]
        ctx.store.write(ACTOR, "10-cost/cost-report.md", "\n\n".join(sections) + "\n")
        ctx.store.write_json(ACTOR, "10-cost/usage.json", {"summary": cost, "calls": usage})
        ctx.audit.record(ACTOR, "cost.audited", total_usd=round(cost["total_usd"], 6),
                         saved_pct=round(cost["saved_pct"], 1), rework_usd=round(cost["rework_usd"], 6),
                         actions={row["agent"]: row["action"] for row in cost["by_agent"]})
        if cost["total_usd"] >= ctx.routing.max_run_usd:
            # the per-call guard already refused further calls; make sure the run cannot look complete
            reason = f"the run reached its model budget of {money(ctx.routing.max_run_usd)}; later stages are incomplete"
            return {"cost": cost} | block(ctx, state, ACTOR, reason)
        return {"cost": cost}

    return cost_auditor
