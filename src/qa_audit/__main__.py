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
    approve_lesson,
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
    "knowledge.retrieved": ("agent", "cards"),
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
    if record["lesson"]:
        print(f"Proposed lesson for the agents: {Path(args.run) / record['lesson']}")
        print(f'To make later runs follow it: python -m qa_audit lesson "{args.run}" {record["bug"]} --approve --qa "{record["qa"]}"')
    return 0


def _lesson(args) -> int:
    try:
        lesson = approve_lesson(Path(args.run), args.bug, args.qa)
    except ReviewRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(f"Lesson {lesson['id']} approved by {lesson['approved_by']} for {lesson['agent']}; added to skills/lessons.yaml.")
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


def _eval(args) -> int:
    from .evalsuite import run_evals, save
    from .routing import load_routing
    from .skills import load_skills

    if args.offline:
        feature = Path("specs/tessera-store.offline.feature")
        chat, mode = OfflineLLM(feature.read_text(encoding="utf-8")), "offline"
    else:
        from .llm import chat
        mode = "llm"
    report = run_evals(chat, load_routing(Path(args.routing)), load_skills(), Settings.from_env(), args.agent or None, args.tier)
    print(f"{'agent':<22}{'tier':<10}{'cases':>6}{'passed':>8}{'accuracy':>10}{'threshold':>11}{'cost':>10}  result")
    for agent, result in report["results"].items():
        print(f"{agent:<22}{result['tier']:<10}{result['cases']:>6}{result['passed']:>8}{result['accuracy']:>10.0%}"
              f"{result['threshold']:>11.0%}{result['cost_usd']:>10.4f}  {'ok' if result['ok'] else 'BELOW THRESHOLD'}")
        for failure in result["failures"]:
            print(f"    failed {failure['id']}: got {failure['got']}")
    print(f"\nSaved to {save(report, mode)}")
    return 0 if report["ok"] else 1


def _knowledge(args) -> int:
    from .knowledge import KnowledgeError, evaluate, load_knowledge

    try:
        knowledge = load_knowledge(Path(args.dir))
    except KnowledgeError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1
    if args.action == "index":
        if hasattr(knowledge.embedder, "save"):
            knowledge.embedder.save([card.index_text() for card in knowledge.cards.values()])
        print(f"Embedded {len(knowledge.cards)} items with {knowledge.embedder.name}.")
        return 0
    if args.action == "search":
        if not args.query:
            print("search needs a query", file=sys.stderr)
            return 2
        for card, score in knowledge.retrieve(args.agent, args.query, args.k):
            source = knowledge.sources.get(card.source, {}).get("title", card.source)
            print(f"{score:>7.3f}  {card.id}  [{source}, {card.section}]")
            print(f"         {card.rule}")
            if card.enforced_by:
                print(f"         enforced by {', '.join(card.enforced_by)}")
        return 0
    if args.action == "eval":
        report = evaluate(knowledge, Path(args.evals))
        print(f"recall@{report['k']}: {report['recall']:.0%} on {report['cases']} tasks (threshold {report['threshold']:.0%})")
        for failure in report["failures"]:
            print(f"    {failure['id']}: missing {failure['missing']}, got {failure['got']}")
        return 0 if report["ok"] else 1
    record = knowledge.record()
    print(f"VALID: {record['knowledge_cards']} rule cards from {len(knowledge.sources)} sources, "
          f"{record['knowledge_passages']} passages from the QA's documents, {record['knowledge_examples']} approved "
          f"examples, {record['knowledge_pitfalls']} known pitfalls, {record['knowledge_guardrails']} guardrails. "
          f"Embedder: {record['knowledge_embedder']}.")
    print(f"Not reviewed by a person yet: {record['knowledge_unreviewed']} cards.")
    print("Gate rules that enforce a card:")
    for rule, cards in knowledge.enforcement().items():
        print(f"  {rule}  {', '.join(cards)}")
    guidance = sorted(card.id for card in knowledge.cards.values() if card.kind == "card" and not card.enforced_by)
    print(f"Guidance only (no gate rule): {', '.join(guidance)}")
    return 0


def _learn(args) -> int:
    from .knowledge import KnowledgeError
    from .learning import LearningRefused, add_guardrail, collect, decide, pending, status

    directory = Path(args.dir)
    try:
        if args.action == "collect":
            if not args.target:
                print("collect needs a run directory", file=sys.stderr)
                return 2
            written = collect(Path(args.target), directory)
            for proposal in written:
                print(f"{proposal['id']}  {proposal['kind']:<9} {proposal['why']}")
            print(f"{len(written)} new proposals in {directory / 'proposals'}. Nothing changes until you decide each one.")
        elif args.action == "list":
            for proposal in pending(directory):
                item = proposal["item"]
                summary = item.get("mistake") or item.get("requirement") or f"{len(item.get('deltas', {}))} items re-weighted"
                print(f"{proposal['id']}  {proposal['kind']:<9} {summary[:110]}")
            print(f"{len(pending(directory))} proposals waiting for a decision.")
        elif args.action in ("approve", "reject"):
            entry = decide(args.target or "", args.qa or "", args.action == "approve", args.comment, directory, Path(args.evals))
            print(f"{entry['proposal']} {entry['action']} by {entry['qa']}"
                  + (f": {entry['item']} is in the knowledge base (retrieval recall {entry['recall']:.0%})."
                     if entry["action"] == "approved" and entry.get("recall") is not None else "."))
        elif args.action == "guardrail":
            known_good = tuple(sorted(Path("specs").glob("*.offline.feature")))
            entry = add_guardrail(args.qa or "", args.kind, args.pattern or "", args.message or "", tuple(args.requirement),
                                  args.origin, known_good, directory, Path(args.evals))
            print(f"{entry['item']} added to the design gate by {entry['qa']}. "
                  f"Checked against {len(entry['checked_against'])} known-good scenario sets without a false alarm.")
        else:
            report = status(directory)
            print(f"Knowledge base: {report['knowledge_cards']} cards, {report['knowledge_passages']} passages, "
                  f"{report['knowledge_examples']} examples, {report['knowledge_pitfalls']} pitfalls, "
                  f"{report['knowledge_guardrails']} guardrails. Embedder: {report['knowledge_embedder']}.")
            print(f"Decisions recorded: {report['decisions']}. Ledger: "
                  + ("intact" if not report["ledger_problems"] else "; ".join(report["ledger_problems"])))
            for proposal_id, kind, why in report["pending"]:
                print(f"  pending {proposal_id}  {kind:<9} {why}")
            for card, counts in sorted(report["feedback"].items()):
                print(f"  {card}: helped {counts.get('helped', 0)}, failed {counts.get('failed', 0)}, weight x{counts['boost']}")
            return 1 if report["ledger_problems"] else 0
    except (LearningRefused, KnowledgeError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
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

    lesson = commands.add_parser("lesson", help="approve a lesson proposed by a rejected bug candidate into skills/lessons.yaml")
    lesson.add_argument("run")
    lesson.add_argument("bug")
    lesson.add_argument("--approve", action="store_true", required=True)
    lesson.add_argument("--qa", required=True, help="your name")
    lesson.set_defaults(handler=_lesson)

    evaluate = commands.add_parser("eval", help="measure the LLM agents on the evaluation sets in evals/")
    evaluate.add_argument("--offline", action="store_true", help="use the scripted stand-in instead of a model")
    evaluate.add_argument("--agent", action="append", help="only this agent (repeatable); default is all five")
    evaluate.add_argument("--tier", help="run the selected agents on this tier instead of their routed one")
    evaluate.add_argument("--routing", default="config/model-routing.yaml")
    evaluate.set_defaults(handler=_eval)

    knowledge = commands.add_parser("knowledge", help="check the knowledge base, search it as an agent would, or measure retrieval")
    knowledge.add_argument("action", choices=("check", "search", "eval", "index"))
    knowledge.add_argument("query", nargs="?", help="search: the task, in words")
    knowledge.add_argument("--agent", default="test-designer", help="search: the agent the cards are retrieved for")
    knowledge.add_argument("-k", type=int, default=3, help="search: how many cards")
    knowledge.add_argument("--dir", default="knowledge")
    knowledge.add_argument("--evals", default="evals/knowledge.yaml")
    knowledge.set_defaults(handler=_knowledge)

    learn = commands.add_parser("learn", help="turn the outcome of a run into proposals for the knowledge base, and decide them")
    learn.add_argument("action", choices=("collect", "list", "approve", "reject", "guardrail", "status"))
    learn.add_argument("target", nargs="?", help="collect: the run directory; approve / reject: the proposal id")
    learn.add_argument("--qa", help="your name; required to approve, reject or add a guardrail")
    learn.add_argument("--comment", default="", help="required with reject")
    learn.add_argument("--kind", choices=("forbid", "require"), default="forbid", help="guardrail: what the pattern means")
    learn.add_argument("--pattern", help="guardrail: a regular expression matched against the text of the steps")
    learn.add_argument("--message", help="guardrail: what the designer is told when it fires")
    learn.add_argument("--requirement", action="append", default=[], help="guardrail: limit it to this requirement (repeatable)")
    learn.add_argument("--origin", default="", help="guardrail: the pitfall it comes from, for example PF-001")
    learn.add_argument("--dir", default="knowledge")
    learn.add_argument("--evals", default="evals/knowledge.yaml")
    learn.set_defaults(handler=_learn)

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
