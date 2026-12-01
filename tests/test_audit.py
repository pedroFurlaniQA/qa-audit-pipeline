"""The audit trail, the artifact store and the agent registry: the controls everything else rests on."""
import json

import pytest

from qa_audit.agents import AGENTS
from qa_audit.audit import AUDIT_FILE, ArtifactStore, AuditLog, PermissionDenied, verify_run


@pytest.fixture
def run(tmp_path):
    audit = AuditLog(tmp_path / AUDIT_FILE, "run-1", redact=lambda text: text.replace("hunter2", "{{password}}"))
    store = ArtifactStore(tmp_path, audit, redact=lambda text: text.replace("hunter2", "{{password}}"))
    store.write("test-reporter", "04-report/test-report.md", "# report\n")
    store.write("manual-executor", "02-manual/TC-001/step-01.txt", "page text\n")
    return tmp_path, audit, store


def edit_event(run_dir, index, **changes):
    path = run_dir / AUDIT_FILE
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[index] = json.dumps(json.loads(lines[index]) | changes)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_untouched_run_is_intact(run):
    assert verify_run(run[0]) == []


def test_editing_an_event_breaks_the_chain(run):
    edit_event(run[0], 0, actor="pr-builder")
    assert any("does not match its hash" in problem for problem in verify_run(run[0]))


def test_removing_an_event_breaks_the_chain(run):
    path = run[0] / AUDIT_FILE
    path.write_text("\n".join(path.read_text(encoding="utf-8").splitlines()[1:]) + "\n", encoding="utf-8")
    assert any("does not link to the previous event" in problem for problem in verify_run(run[0]))


def test_changing_an_artifact_after_the_fact_is_detected(run):
    (run[0] / "04-report/test-report.md").write_text("# everything passed\n", encoding="utf-8")
    assert verify_run(run[0]) == ["04-report/test-report.md: content changed after it was recorded"]


def test_deleted_and_unrecorded_files_are_detected(run):
    (run[0] / "02-manual/TC-001/step-01.txt").unlink()
    (run[0] / "04-report/extra.md").write_text("slipped in\n", encoding="utf-8")
    problems = verify_run(run[0])
    assert "02-manual/TC-001/step-01.txt: recorded in the audit trail but missing" in problems
    assert "04-report/extra.md: not recorded in the audit trail" in problems


@pytest.mark.parametrize("actor, path", [
    ("execution-checker", "02-manual/TC-001/step-02.txt"),  # the reviewer cannot touch the evidence
    ("manual-executor", "03-check/TC-001.json"),  # the executor cannot write its own review
    ("automation-engineer", "07-automation/round-1/conftest.py"),  # the engineer cannot change the harness
    ("automation-engineer", "08-verification/round-1.json"),  # nor its own verification
    ("test-designer", "13-review/decision.json"),  # no agent can record the human decision
    ("test-data-janitor", "09-cleanup/audit.json"),  # the janitor cannot write its own audit
    ("field-scout", "00-intake/spec.yaml"),  # the scout proposes fields; it cannot touch the rules
    ("automation-engineer", "10-cost/usage.json"),  # nobody but the cost auditor reports cost
    ("bug-analyst", "05-bugs/BUG-001/report.md"),  # the model writes its assessment, not the facts of the report
    ("bug-analyst", "12-triage/BUG-001.json"),  # no agent can decide that a candidate is a bug
    ("bug-reproducer", "12-triage/BUG-001-ticket.md"),  # a ticket only exists after a human confirmed
    ("test-reporter", "../outside.md"),
    ("test-reporter", "C:/outside.md"),
])
def test_an_agent_cannot_write_outside_its_area(run, actor, path):
    _, _, store = run
    with pytest.raises(PermissionDenied):
        store.write(actor, path, "x")


def test_artifacts_are_write_once(run):
    _, _, store = run
    with pytest.raises(PermissionDenied, match="write-once"):
        store.write("test-reporter", "04-report/test-report.md", "# rewritten\n")
    assert store.read("04-report/test-report.md") == "# report\n"


def test_secrets_are_redacted_from_the_trail_and_the_artifacts(run):
    run_dir, audit, store = run
    audit.record("manual-executor", "step.done", typed="hunter2")
    store.write("manual-executor", "02-manual/TC-001/step-02.txt", "password is hunter2\n")
    assert "hunter2" not in (run_dir / AUDIT_FILE).read_text(encoding="utf-8")
    assert store.read("02-manual/TC-001/step-02.txt") == "password is {{password}}\n"
    assert verify_run(run_dir) == []


def test_reopened_log_continues_the_chain(run):
    run_dir, audit, _ = run
    reopened = AuditLog(run_dir / AUDIT_FILE)
    assert (reopened.run_id, reopened.head) == ("run-1", audit.head)
    reopened.record("human-reviewer", "review.recorded", decision="APPROVED")
    assert verify_run(run_dir) == []


def test_unknown_actors_cannot_log(run):
    with pytest.raises(ValueError):
        run[1].record("intruder", "anything")


def test_separation_of_duties_in_the_registry():
    reviewers = {agent.id: agent.reviews for agent in AGENTS.values() if agent.reviews}
    assert reviewers == {"design-gate": "test-designer", "execution-checker": "manual-executor",
                         "automation-verifier": "automation-engineer", "cleanup-auditor": "test-data-janitor", "qa-triage": "bug-analyst",
                         "human-reviewer": "pr-builder"}
    assert all(reviewer != reviewed for reviewer, reviewed in reviewers.items())
    # every LLM agent that produces work has a different actor reviewing it
    producers = {agent.id for agent in AGENTS.values() if agent.kind == "llm" and not agent.reviews}
    assert producers <= set(reviewers.values())
    # only the human can write the final decision
    assert [agent.id for agent in AGENTS.values() if any(p.startswith("13-review") for p in agent.writes)] == ["human-reviewer"]
