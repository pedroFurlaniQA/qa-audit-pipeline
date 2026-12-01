"""CLI: run the pipeline, verify a run's integrity, record the human review."""
import argparse
import sys
from pathlib import Path

from .audit import verify_run
from .config import Settings
from .offline import INJECTIONS, OfflineLLM
from .run import (
    REJECTION_REASONS,
    SEVERITIES,
    ReviewRefused,
    pending_triage,
    record_review,
    record_triage,
    run_pipeline,
    run_status,
)

# audit events worth a line on the console, and the fields to show for each
TRACE = {
    "run.started": ("mode", "spec", "run_tag", "budget_usd"),
    "fields.checked": ("covered", "not_generated", "gaps", "stale"),
    "gate.design": ("round", "verdict", "rules"),
    "execution.finished": ("tc", "verdict"),
    "check.finished": ("tc", "verdict"),
    "report.published": ("PASS", "FAIL", "DISPUTED", "BLOCKED", "candidates"),
    "bug.packaged": ("bug", "tc", "reproduction", "video", "classification"),
    "gate.automation": ("tc", "automate", "reason"),
    "automation.written": ("round", "scenarios"),
    "gate.verification": ("round", "verdict", "rules"),
    "guardrail.output_rejected": ("attempt", "error"),
    "guardrail.write_denied": ("path",),
    "guardrail.budget_exceeded": ("budget_usd",),
    "cleanup.done": ("created", "deleted"),
    "gate.cleanup": ("verdict", "leftovers"),
    "cost.audited": ("total_usd", "saved_pct", "rework_usd", "actions"),
    "pr.prepared": ("automated", "held"),
    "run.blocked": ("reason",),
    "run.finished": ("status",),
}


def _print_event(event: dict) -> None:
    fields = TRACE.get(event["event"])
    if fields is None:
        return
    details = "  ".join(f"{name}={event['data'][name]}" for name in fields if name in event["data"])
    print(f"{event['seq']:>4}  {event['actor']:<20} {event['event']:<26} {details}", flush=True)


def _run(args) -> int:
    settings = Settings.from_env()
    if args.headed:
        settings = Settings(**{**settings.__dict__, "headless": False})
    spec = Path(args.spec)
    if args.offline:
        feature = spec.with_name(spec.stem + ".offline.feature")
        if not feature.exists():
            print(f"offline mode needs {feature}", file=sys.stderr)
            return 2
        chat, mode = OfflineLLM(feature.read_text(encoding="utf-8"), tuple(args.inject)), "offline"
    else:
        from .llm import chat
        mode = "llm"
    run_dir, summary = run_pipeline(spec, Path(args.runs), chat, settings, Path(args.routing),
                                    on_event=_print_event, mode=mode)
    print(f"\nStatus: {summary['status']}" + (f" ({summary['blocked_reason']})" if summary["blocked_reason"] else ""))
    print(f"Cost:   ${summary['cost_usd']:.4f} ({summary['saved_pct']:.0f}% less than every agent on the "
          f"{summary['baseline_tier']} tier)")
    print(f"Data:   {summary['cleanup']}")
    for bug in pending_triage(run_dir):
        print(f"Triage: {bug} needs a QA decision -> {run_dir / '05-bugs' / bug / 'report.md'}")
    print(f"Run:    {run_dir}")
    if summary["pull_request"]:
        print(f"Review: {run_dir / summary['pull_request']}")
    return 0 if summary["status"] != "BLOCKED" else 1


def _verify(args) -> int:
    problems = verify_run(Path(args.run))
    if problems:
        print(f"TAMPERED OR INCOMPLETE: {len(problems)} problem(s)")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"INTACT: the audit chain is valid and every artifact matches its recorded hash. Status: {run_status(Path(args.run))}")
    if pending_triage(Path(args.run)):
        print(f"Awaiting QA triage: {', '.join(pending_triage(Path(args.run)))}")
    return 0


def _triage(args) -> int:
    decision = "CONFIRMED" if args.confirm else "REJECTED"
    try:
        record = record_triage(Path(args.run), args.bug, args.qa, decision, args.reason or "", args.severity or "",
                               args.comment)
    except ReviewRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(f"{record['bug']} {record['decision']} by {record['qa']}, recorded in the audit trail of {record['run_id']}.")
    if record["ticket"]:
        ticket = Path(args.run) / record["ticket"]
        print(f"Ticket: {ticket}")
        print(f'File it in your tracker, for example: gh issue create --title "{record["bug"]}" --body-file "{ticket}"')
    else:
        print(f"No ticket. Reason: {record['reason']}. The scenario stays out of automation until it is corrected.")
    return 0


def _review(args) -> int:
    decision = "APPROVED" if args.approve else "CHANGES_REQUESTED"
    try:
        record = record_review(Path(args.run), args.reviewer, decision, args.comment)
    except ReviewRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(f"{record['decision']} by {record['reviewer']}, recorded in the audit trail of {record['run_id']}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="qa_audit", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the pipeline for a spec, up to the pull request package")
    run.add_argument("spec")
    run.add_argument("--offline", action="store_true", help="use the scripted stand-in instead of a model")
    run.add_argument("--inject", action="append", default=[], choices=INJECTIONS,
                     help="offline only: make one agent misbehave to show the control that catches it")
    run.add_argument("--headed", action="store_true", help="show the browser")
    run.add_argument("--runs", default="runs", help="directory where runs are stored")
    run.add_argument("--routing", default="config/model-routing.yaml", help="which model each agent uses")
    run.set_defaults(handler=_run)

    verify = commands.add_parser("verify", help="check the audit chain and every artifact hash of a run")
    verify.add_argument("run")
    verify.set_defaults(handler=_verify)

    triage = commands.add_parser("triage", help="record the QA decision on a bug candidate; a confirmed one gets a ticket")
    triage.add_argument("run")
    triage.add_argument("bug", help="the candidate id, for example BUG-001")
    verdict = triage.add_mutually_exclusive_group(required=True)
    verdict.add_argument("--confirm", action="store_true", help="it is a bug: create the ticket")
    verdict.add_argument("--reject", action="store_true", help="it is not a bug to be filed")
    triage.add_argument("--qa", required=True, help="your name")
    triage.add_argument("--reason", choices=REJECTION_REASONS, help="required with --reject")
    triage.add_argument("--severity", choices=SEVERITIES, help="with --confirm; defaults to the suggested severity")
    triage.add_argument("--comment", default="")
    triage.set_defaults(handler=_triage)

    review = commands.add_parser("review", help="record the human decision on a run's pull request")
    review.add_argument("run")
    decision = review.add_mutually_exclusive_group(required=True)
    decision.add_argument("--approve", action="store_true")
    decision.add_argument("--request-changes", action="store_true")
    review.add_argument("--reviewer", required=True, help="your name")
    review.add_argument("--comment", default="")
    review.set_defaults(handler=_review)

    args = parser.parse_args()
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
