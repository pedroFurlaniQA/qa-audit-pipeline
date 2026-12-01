"""Start a run, and record the human decision that ends it."""
import hashlib
import importlib.util
import json
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import yaml

from .agents import AGENTS
from .audit import AUDIT_FILE, ArtifactStore, AuditLog, sha256_file, verify_run
from .browser import serve
from .config import Settings
from .context import Context
from .database import snapshot
from .graph import AWAITING_REVIEW, build_graph
from .knowledge import DEFAULT_KNOWLEDGE_DIR, load_knowledge
from .llm import ChatFn
from .routing import load_routing
from .skills import DEFAULT_SKILLS_DIR, load_skills
from .spec import Spec, load_spec

DECISIONS = ("APPROVED", "CHANGES_REQUESTED")
DECISION_FILE = "13-review/decision.json"
PR_FILE = "11-pr/PR.md"


def _serve(spec: Spec):
    """The system under test for this run: the spec's own server if it has one, else static pages."""
    if spec.server is None:
        return serve(spec.site)
    module_spec = importlib.util.spec_from_file_location("sut_server", spec.server)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.serve(spec.site, spec.database)


def run_pipeline(spec_path: Path, runs_dir: Path, chat: ChatFn, settings: Settings, routing_path: Path,
                 on_event: Callable[[dict], None] | None = None, mode: str = "llm",
                 database: Path | None = None, skills_dir: Path = DEFAULT_SKILLS_DIR,
                 knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> tuple[Path, dict]:
    """Run every stage up to the pull request package. Returns the run directory and its summary."""
    spec = load_spec(spec_path, database)
    routing = load_routing(routing_path)
    skills = load_skills(skills_dir)
    knowledge = load_knowledge(knowledge_dir)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    tag = "qa" + hashlib.sha256(run_id.encode()).hexdigest()[:8]  # embedded in every generated value
    run_dir = Path(runs_dir).resolve() / run_id
    run_dir.mkdir(parents=True)
    audit = AuditLog(run_dir / AUDIT_FILE, run_id, redact=spec.redact, on_event=on_event)
    store = ArtifactStore(run_dir, audit, redact=spec.redact)
    audit.record("pipeline", "run.started", mode=mode, run_tag=tag, spec=spec.path.name,
                 spec_sha256=sha256_file(spec.path), testdata_sha256=sha256_file(spec.testdata_path),
                 fields_sha256=sha256_file(spec.catalog.path), routing_sha256=sha256_file(routing.path),
                 models={agent: routing.tier_for(agent).model for agent in routing.routes},
                 budget_usd=routing.max_run_usd, max_design_rounds=settings.max_design_rounds,
                 max_automation_rounds=settings.max_automation_rounds, flake_runs=settings.flake_runs,
                 max_output_attempts=settings.max_output_attempts, max_parallel=settings.max_parallel,
                 call_timeout=settings.call_timeout, knowledge_top_k=settings.knowledge_top_k,
                 **skills.record(), **knowledge.record())
    store.write("pipeline", "00-intake/spec.yaml", spec.path.read_text(encoding="utf-8"))
    store.write("pipeline", "00-intake/model-routing.yaml", routing.path.read_text(encoding="utf-8"))
    # the knowledge base exactly as this run used it: every card, where it comes from and who reviewed it
    store.write_json("standards-librarian", "00-intake/knowledge.json", {
        **knowledge.record(), "sources": knowledge.sources,
        "guardrails": [{"id": g.id, "kind": g.kind, "pattern": g.pattern.pattern, "message": g.message,
                        "requirements": list(g.requirements), "origin": g.origin, "approved_by": g.approved_by}
                       for g in knowledge.guardrails],
        "cards": [{"id": card.id, "kind": card.kind, "source": card.source, "section": card.section, "topic": card.topic,
                   "agents": list(card.agents), "enforced_by": list(card.enforced_by), "reviewed_by": card.reviewed_by}
                  for card in knowledge.cards.values()]})
    with _serve(spec) as base_url:
        if spec.database is not None:  # what the database held before the run touched it
            store.write_json("pipeline", "00-intake/db-baseline.json", snapshot(spec.database))
        ctx = Context(spec, settings, routing, skills, chat, audit, store, base_url, tag, knowledge)
        build_graph(ctx).invoke({}, config={"max_concurrency": settings.max_parallel, "recursion_limit": 50})
    return run_dir, json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))


class ReviewRefused(Exception):
    pass


def record_review(run_dir: Path, reviewer: str, decision: str, comment: str = "") -> dict:
    """Record the human decision on the pull request. Refused unless the run is intact and waiting for it."""
    run_dir = Path(run_dir)
    problems = verify_run(run_dir)
    if problems:
        raise ReviewRefused("the run failed the integrity check and cannot be reviewed:\n  " + "\n  ".join(problems))
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    if summary["status"] != AWAITING_REVIEW:
        raise ReviewRefused(f"the run is {summary['status']}, not {AWAITING_REVIEW}: {summary['blocked_reason']}")
    if (run_dir / DECISION_FILE).exists():
        raise ReviewRefused("this run already has a recorded decision; decisions are not rewritten")
    if pending_triage(run_dir):
        raise ReviewRefused(f"bug candidates {pending_triage(run_dir)} have not been triaged; "
                            "confirm or reject each one with `python -m qa_audit triage` first")
    reviewer = reviewer.strip()
    if not reviewer or reviewer.lower() in AGENTS:
        raise ReviewRefused("the reviewer must be a named human, not an agent")
    if decision not in DECISIONS:
        raise ReviewRefused(f"the decision must be one of {DECISIONS}")
    if decision == "CHANGES_REQUESTED" and not comment.strip():
        raise ReviewRefused("requesting changes needs a comment saying what to change")
    audit = AuditLog(run_dir / AUDIT_FILE)
    record = {"run_id": audit.run_id, "decision": decision, "reviewer": reviewer, "comment": comment.strip(),
              "reviewed": PR_FILE, "reviewed_sha256": sha256_file(run_dir / PR_FILE), "audit_head": audit.head}
    ArtifactStore(run_dir, audit).write_json("human-reviewer", DECISION_FILE, record)
    audit.record("human-reviewer", "review.recorded", decision=decision, reviewer=reviewer)
    return record


TRIAGE_DECISIONS = ("CONFIRMED", "REJECTED")
REJECTION_REASONS = ("not-a-bug", "test-error", "requirement-unclear", "environment", "duplicate")
SEVERITIES = ("High", "Medium", "Low")


def bug_candidates(run_dir: Path) -> list[str]:
    return sorted(path.name for path in (Path(run_dir) / "05-bugs").glob("BUG-*") if (path / "candidate.json").exists())


def pending_triage(run_dir: Path) -> list[str]:
    """Bug candidates a QA engineer has not confirmed or rejected yet."""
    return [bug for bug in bug_candidates(run_dir) if not (Path(run_dir) / f"12-triage/{bug}.json").exists()]


def _ticket(candidate: dict, record: dict, run_id: str) -> str:
    analysis = candidate.get("analysis") or {}
    folder = f'05-bugs/{candidate["id"]}'
    steps = "\n".join(f"{number}. {step}" for number, step in enumerate(candidate["steps"], 1))
    if candidate.get("level", "ui") == "ui":
        evidence_lines = (f'- Video: `runs/{run_id}/{candidate["video"] or folder}`\n'
                          f"- Screenshot: `runs/{run_id}/{folder}/evidence.png`")
    else:  # below the UI the evidence is the exchange with the service
        evidence_lines = f"- Request and response of the reproduction: `runs/{run_id}/{folder}/evidence.txt`"
    return f"""# {analysis.get("title") or candidate["title"]}

| | |
|---|---|
| Ticket for | {candidate["id"]}, confirmed as a bug by {record["qa"]} |
| Type | Bug |
| Severity | {record["severity"]} |
| Requirement | {candidate["requirement"]} / {", ".join(candidate["criteria"])} |
| Found by | {candidate["tc"]}: {candidate["scenario"]} |
| Reproduction | {candidate["reproduction"]} |
| Labels | bug, severity-{record["severity"].lower()}, {candidate["requirement"]} |

## Summary

{analysis.get("summary") or candidate["title"]}

## Steps to reproduce

{steps}

## Expected

{candidate["expected"]}

## Actual

{candidate["actual_checker"]}

## Evidence

{evidence_lines}
- Scenario, runnable on its own: `runs/{run_id}/{folder}/scenario.feature`
- Full triage package: `runs/{run_id}/{folder}/report.md`

## Triage note

{record["comment"] or "No comment."}
"""


def record_triage(run_dir: Path, bug: str, qa: str, decision: str, reason: str = "", severity: str = "",
                  comment: str = "") -> dict:
    """Record a QA engineer's decision on a bug candidate. A confirmed candidate gets a ticket."""
    run_dir = Path(run_dir)
    problems = verify_run(run_dir)
    if problems:
        raise ReviewRefused("the run failed the integrity check and cannot be triaged:\n  " + "\n  ".join(problems))
    if bug not in bug_candidates(run_dir):
        raise ReviewRefused(f"{bug} is not a bug candidate of this run; candidates: {bug_candidates(run_dir) or 'none'}")
    if bug not in pending_triage(run_dir):
        raise ReviewRefused(f"{bug} already has a recorded decision; decisions are not rewritten")
    qa = qa.strip()
    if not qa or qa.lower() in AGENTS:
        raise ReviewRefused("triage must be done by a named human, not an agent")
    if decision not in TRIAGE_DECISIONS:
        raise ReviewRefused(f"the decision must be one of {TRIAGE_DECISIONS}")
    candidate = json.loads((run_dir / f"05-bugs/{bug}/candidate.json").read_text(encoding="utf-8"))
    if decision == "REJECTED":
        if reason not in REJECTION_REASONS or not comment.strip():
            raise ReviewRefused(f"rejecting needs a reason, one of {REJECTION_REASONS}, and a comment explaining it")
    else:
        reason, severity = "", severity or candidate["severity"]
        if severity not in SEVERITIES:
            raise ReviewRefused(f"the severity must be one of {SEVERITIES}")
    audit = AuditLog(run_dir / AUDIT_FILE)
    store = ArtifactStore(run_dir, audit)
    record = {"run_id": audit.run_id, "bug": bug, "decision": decision, "qa": qa, "reason": reason,
              "severity": severity if decision == "CONFIRMED" else "", "comment": comment.strip(),
              "reviewed": f"05-bugs/{bug}/report.md", "reviewed_sha256": sha256_file(run_dir / f"05-bugs/{bug}/report.md"),
              "ticket": f"12-triage/{bug}-ticket.md" if decision == "CONFIRMED" else "",
              "lesson": f"12-triage/{bug}-lesson.yaml" if reason in LESSON_REASONS else ""}
    store.write_json("qa-triage", f"12-triage/{bug}.json", record)
    audit.record("qa-triage", "triage.recorded", bug=bug, decision=decision, qa=qa, reason=reason)
    if decision == "CONFIRMED":
        store.write("ticket-writer", record["ticket"], _ticket(candidate, record, audit.run_id))
        audit.record("ticket-writer", "ticket.created", bug=bug, ticket=record["ticket"], severity=severity)
    if record["lesson"]:  # the mistake was in the scenario or the requirement: propose what the agents should learn
        store.write("lesson-writer", record["lesson"], _lesson_proposal(candidate, record, audit.run_id))
        audit.record("lesson-writer", "lesson.proposed", bug=bug, agent=LESSON_REASONS[reason])
    return record


LESSON_REASONS = {"test-error": "test-designer", "requirement-unclear": "test-designer"}  # rejection reason -> who learns


def _lesson_proposal(candidate: dict, record: dict, run_id: str) -> str:
    entry = {
        "id": f'{run_id}-{candidate["id"]}',
        "agent": LESSON_REASONS[record["reason"]],
        "lesson": f'{record["comment"]} (Learned from scenario "{candidate["scenario"]}" for '
                  f'{candidate["requirement"]}, rejected in triage as {record["reason"]}.)',
        "source": {"run": run_id, "bug": candidate["id"], "tc": candidate["tc"], "reason": record["reason"]},
    }
    header = ("# Proposed lesson. It has no effect until a person approves it into skills/lessons.yaml:\n"
              f'#   python -m qa_audit lesson runs/{run_id} {candidate["id"]} --approve --qa "Your Name"\n'
              "# Edit the text first if the comment was written for a person rather than as an instruction.\n")
    return header + yaml.safe_dump(entry, sort_keys=False, allow_unicode=True)


def approve_lesson(run_dir: Path, bug: str, qa: str, skills_dir: Path = DEFAULT_SKILLS_DIR) -> dict:
    """Copy a proposed lesson into skills/lessons.yaml, where every later run loads it. A person's decision."""
    run_dir = Path(run_dir)
    proposal = run_dir / f"12-triage/{bug}-lesson.yaml"
    if not proposal.exists():
        raise ReviewRefused(f"{bug} has no proposed lesson; one is written when a candidate is rejected as "
                            f"{' or '.join(LESSON_REASONS)}")
    problems = verify_run(run_dir)
    if problems:
        raise ReviewRefused("the run failed the integrity check; the proposal may have been changed:\n  " + "\n  ".join(problems))
    qa = qa.strip()
    if not qa or qa.lower() in AGENTS:
        raise ReviewRefused("a lesson must be approved by a named human, not an agent")
    lesson = yaml.safe_load(proposal.read_text(encoding="utf-8"))
    target = Path(skills_dir) / "lessons.yaml"
    text = target.read_text(encoding="utf-8") if target.exists() else "lessons: []\n"
    if any(existing.get("id") == lesson["id"] for existing in (yaml.safe_load(text) or {}).get("lessons") or []):
        raise ReviewRefused(f'lesson {lesson["id"]} is already in {target.name}')
    lesson |= {"approved_by": qa, "approved_on": datetime.now().strftime("%Y-%m-%d")}
    entry = yaml.safe_dump([lesson], sort_keys=False, allow_unicode=True)
    text = re.sub(r"^lessons:\s*\[\]\s*$", "lessons:", text.rstrip(), flags=re.MULTILINE)
    target.write_text(text + "\n" + "".join(f"  {line}\n" for line in entry.splitlines()), encoding="utf-8", newline="\n")
    load_skills(skills_dir)  # refuse to leave the skills in a state the next run cannot load
    AuditLog(run_dir / AUDIT_FILE).record("qa-triage", "lesson.approved", lesson=lesson["id"], agent=lesson["agent"], qa=qa)
    return lesson


def run_status(run_dir: Path) -> str:
    run_dir = Path(run_dir)
    if (run_dir / DECISION_FILE).exists():
        return json.loads((run_dir / DECISION_FILE).read_text(encoding="utf-8"))["decision"]
    return json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))["status"]
