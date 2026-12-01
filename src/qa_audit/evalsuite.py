"""Evaluation sets: measure each LLM agent on cases whose right answer is known.

An agent is only "precise" if someone measured it. Each agent has a file in evals/ with
cases and a threshold. `python -m qa_audit eval` runs every case through the same path a run
uses (the agent's skills, its routed model, output validation, retries, metering) and compares
the result with the expected one. Use it before changing a skill, a lesson or a model tier.
"""
import dataclasses
import json
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from .audit import AuditLog
from .browser import elements
from .config import Settings
from .context import Context, StageBlocked
from .gherkin import GherkinError, lint, parse
from .llm import ChatFn
from .routing import Routing
from .skills import SkillSet
from .spec import load_spec
from .stages import automation, bugs, check, design, manual
from .stages.verify import static_findings

EVALS_DIR = Path(__file__).resolve().parents[2] / "evals"


def _checker(ctx: Context, case: dict, suite: dict) -> tuple[bool, str]:
    reply = ctx.ask("execution-checker", {"step": case["step"], "evidence": case["evidence"]}, check._parse)
    return reply["passed"] == case["expected"]["passed"], f'passed={reply["passed"]}: {reply["reason"]}'


def _executor(ctx: Context, case: dict, suite: dict) -> tuple[bool, str]:
    pages = {name: f"/{name}.html" for name in suite["pages"]}
    kind = "then" if case["step"].split(" ", 1)[0] == "Then" else "when"
    payload = {"scenario": case["id"], "step": case["step"], "pages": sorted(pages), "page": case["page"]}
    reply = ctx.ask("manual-executor", payload, manual._parser(kind, pages))
    got = {key: value for key, value in reply.items() if key not in ("ref", "observed", "reason")}
    if "ref" in reply:  # compare the element the action lands on, not the number it happens to have
        got["target"] = elements(case["page"]).get(reply["ref"])
    return got == case["expected"], json.dumps(got, ensure_ascii=False)


def _analyst(ctx: Context, case: dict, suite: dict) -> tuple[bool, str]:
    reply = ctx.ask("bug-analyst", case["payload"], bugs._parse)
    expected = case["expected"]
    ok = reply["classification"] in expected["classification_in"] and reply["confidence"] != expected.get("confidence_not")
    return ok, f'{reply["classification"]} ({reply["confidence"]} confidence)'


def _designer(ctx: Context, case: dict, suite: dict) -> tuple[bool, str]:
    spec = load_spec((EVALS_DIR / case["spec"]).resolve())
    text = ctx.ask("test-designer", design.build_payload(spec, {}, []), design._feature_text)
    try:
        findings = lint(parse(text), spec, ctx.skills.vocabulary)
    except GherkinError as exc:
        return False, f"not valid Gherkin: {exc}"
    return not findings, "no findings" if not findings else f'{len(findings)} findings: {sorted({f["rule"] for f in findings})}'


def _engineer(ctx: Context, case: dict, suite: dict) -> tuple[bool, str]:
    source = ctx.ask("automation-engineer", {"scenarios": case["scenarios"], "feedback": []}, automation._python_source)
    findings = static_findings(source, [scenario["tc"] for scenario in case["scenarios"]], suite.get("secrets", []))
    return not findings, "no findings" if not findings else f'{len(findings)} findings: {sorted({f["rule"] for f in findings})}'


GRADERS = {"execution-checker": _checker, "manual-executor": _executor, "bug-analyst": _analyst,
           "test-designer": _designer, "automation-engineer": _engineer}


def run_evals(chat: ChatFn, routing: Routing, skills: SkillSet, settings: Settings, agents: list[str] | None = None,
              tier: str | None = None, evals_dir: Path = EVALS_DIR) -> dict:
    """Run the evaluation sets. `tier` runs the selected agents on another tier, to trial a cheaper model."""
    agents = agents or list(GRADERS)
    if tier:
        if tier not in routing.tiers:
            raise ValueError(f"unknown tier {tier!r}; the routing file has {list(routing.tiers)}")
        routes = routing.routes | {agent: {"tier": tier, "why": "evaluation trial"} for agent in agents}
        routing = dataclasses.replace(routing, routes=routes)
    with tempfile.TemporaryDirectory() as scratch:
        ctx = Context(None, settings, routing, skills, chat, AuditLog(Path(scratch) / "audit.jsonl", "eval"), None, "", "qaeval")
        results = {}
        for agent in agents:
            suite = yaml.safe_load((Path(evals_dir) / f"{agent}.yaml").read_text(encoding="utf-8"))
            outcomes = []
            for case in suite["cases"]:
                try:
                    passed, got = GRADERS[agent](ctx, case, suite)
                except StageBlocked as exc:
                    passed, got = False, f"no valid output: {exc.reason}"
                outcomes.append({"id": case["id"], "passed": passed, "got": got})
            calls = [call for call in ctx.usage if call["agent"] == agent]
            accuracy = sum(outcome["passed"] for outcome in outcomes) / len(outcomes)
            results[agent] = {
                "tier": routing.tier_for(agent).name, "model": routing.tier_for(agent).model,
                "cases": len(outcomes), "passed": sum(outcome["passed"] for outcome in outcomes),
                "accuracy": round(accuracy, 3), "threshold": suite["threshold"], "ok": accuracy >= suite["threshold"],
                "calls": len(calls), "rejected_replies": sum(not call["valid"] for call in calls),
                "cost_usd": round(sum(call["cost_usd"] for call in calls), 6),
                "failures": [outcome for outcome in outcomes if not outcome["passed"]],
            }
    return {"when": datetime.now().isoformat(timespec="seconds"), "skills": skills.record(), "results": results,
            "ok": all(result["ok"] for result in results.values())}


def save(report: dict, mode: str, evals_dir: Path = EVALS_DIR) -> Path:
    target = Path(evals_dir) / "results" / f'{report["when"].replace(":", "")}-{mode}.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target
