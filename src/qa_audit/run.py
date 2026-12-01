"""Start a run, and record the human decision that ends it."""
import hashlib
import importlib.util
import json
import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .agents import AGENTS
from .audit import AUDIT_FILE, ArtifactStore, AuditLog, sha256_file, verify_run
from .browser import serve
from .config import Settings
from .context import Context
from .database import snapshot
from .graph import AWAITING_REVIEW, build_graph
from .llm import ChatFn
from .routing import load_routing
from .spec import Spec, load_spec

DECISIONS = ("APPROVED", "CHANGES_REQUESTED")
DECISION_FILE = "11-review/decision.json"
PR_FILE = "10-pr/PR.md"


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
                 database: Path | None = None) -> tuple[Path, dict]:
    """Run every stage up to the pull request package. Returns the run directory and its summary."""
    spec = load_spec(spec_path, database)
    routing = load_routing(routing_path)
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
                 call_timeout=settings.call_timeout)
    store.write("pipeline", "00-intake/spec.yaml", spec.path.read_text(encoding="utf-8"))
    store.write("pipeline", "00-intake/model-routing.yaml", routing.path.read_text(encoding="utf-8"))
    with _serve(spec) as base_url:
        if spec.database is not None:  # what the database held before the run touched it
            store.write_json("pipeline", "00-intake/db-baseline.json", snapshot(spec.database))
        ctx = Context(spec, settings, routing, chat, audit, store, base_url, tag)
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


def run_status(run_dir: Path) -> str:
    run_dir = Path(run_dir)
    if (run_dir / DECISION_FILE).exists():
        return json.loads((run_dir / DECISION_FILE).read_text(encoding="utf-8"))["decision"]
    return json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))["status"]
