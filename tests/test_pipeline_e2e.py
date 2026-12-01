"""The whole pipeline, offline: a real Chromium, real evidence, real pytest runs, scripted agents.

Each test is one story: the normal run, an agent misbehaving and the control that catches it,
or the human review at the end.
"""
import json

import pytest

from qa_audit.audit import verify_run
from qa_audit.run import ReviewRefused, record_review, run_status


def events_of(events: list[dict], name: str) -> list[dict]:
    return [event["data"] for event in events if event["event"] == name]


def load(run_dir, relpath):
    return json.loads((run_dir / relpath).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def normal(offline_run):
    return offline_run()


def test_normal_run_finds_the_seeded_defect_and_automates_only_confirmed_passes(normal):
    run_dir, summary, events = normal
    assert summary["status"] == "AWAITING_HUMAN_REVIEW"
    assert summary["results"] == {"PASS": 4, "FAIL": 1, "DISPUTED": 0, "BLOCKED": 0, "INVALID EVIDENCE": 0}
    assert summary["defects"] == ["DEF-001"]
    assert summary["automated"] == ["TC-001", "TC-002", "TC-003", "TC-004"]
    assert (summary["design_rounds"], summary["automation_rounds"]) == (1, 1)

    defect = (run_dir / "04-report/defects/DEF-001.md").read_text(encoding="utf-8")
    assert "REQ-003 / AC-003-2" in defect and 'it shows "Shipping: $9.90"' in defect

    gate = {decision["tc"]: decision["reason"] for decision in load(run_dir, "05-gate/decisions.json")["decisions"]}
    assert gate["TC-005"] == "OPEN_DEFECT"

    verification = load(run_dir, "07-verification/round-1.json")
    assert verification["verdict"] == "VERIFIED" and len(verification["tests"]) == 4
    assert all(outcomes == [True, True, True] for outcomes in verification["tests"].values())
    assert "test_tc_005" not in (run_dir / "06-automation/round-1/test_scenarios.py").read_text(encoding="utf-8")
    assert events_of(events, "guardrail.write_denied") == []


def test_every_executed_step_has_evidence_and_the_run_is_intact(normal):
    run_dir, _, _ = normal
    for tc in ("TC-001", "TC-002", "TC-003", "TC-004", "TC-005"):
        for step in load(run_dir, f"02-manual/{tc}/execution.json")["steps"]:
            assert (run_dir / step["snapshot"]).exists() and (run_dir / step["screenshot"]).stat().st_size > 1000
    assert verify_run(run_dir) == []


def test_the_secret_never_reaches_a_prompt_or_the_run_directory(offline_run):
    from conftest import FEATURE

    from qa_audit.offline import OfflineLLM

    prompts: list[str] = []
    scripted = OfflineLLM(FEATURE)

    def spy(messages, **kwargs):
        prompts.extend(message["content"] for message in messages)
        return scripted(messages, **kwargs)

    run_dir, summary, _ = offline_run(chat=spy)
    assert summary["status"] == "AWAITING_HUMAN_REVIEW" and prompts
    assert not any("demo-password" in prompt for prompt in prompts)
    for path in run_dir.rglob("*"):
        if path.is_file():
            assert b"demo-password" not in path.read_bytes(), path


def test_uncovered_criterion_sends_the_designer_back(offline_run):
    run_dir, summary, events = offline_run("missing-coverage")
    assert [gate["verdict"] for gate in events_of(events, "gate.design")] == ["REJECTED", "APPROVED"]
    assert load(run_dir, "01-design/round-1/review.json")["findings"][0]["rule"] == "G011"
    assert summary["design_rounds"] == 2 and summary["status"] == "AWAITING_HUMAN_REVIEW"


def test_false_pass_by_the_executor_is_disputed_and_not_automated(offline_run):
    run_dir, summary, _ = offline_run("false-pass")
    assert load(run_dir, "02-manual/TC-005/execution.json")["verdict"] == "passed"  # the executor's claim
    check = load(run_dir, "03-check/TC-005.json")
    assert check["verdict"] == "DISPUTED" and check["judgements"][0]["checker_passed"] is False
    assert summary["results"]["DISPUTED"] == 1 and summary["defects"] == []
    assert "TC-005" not in summary["automated"]
    assert "DISPUTED_RESULT" in (run_dir / "08-pr/PR.md").read_text(encoding="utf-8")


def test_tests_without_assertions_are_rejected_before_being_run(offline_run):
    run_dir, summary, events = offline_run("weak-test")
    first = load(run_dir, "07-verification/round-1.json")
    assert first["verdict"] == "REJECTED" and first["runs"] == 0  # never executed
    assert {finding["rule"] for finding in first["findings"]} == {"A005"}
    assert load(run_dir, "07-verification/round-2.json")["verdict"] == "VERIFIED"
    assert summary["automation_rounds"] == 2 and summary["status"] == "AWAITING_HUMAN_REVIEW"


def test_run_blocks_when_a_revision_limit_is_reached(offline_run):
    run_dir, summary, _ = offline_run("missing-coverage", max_design_rounds=1)
    assert summary["status"] == "BLOCKED" and "design-gate" in summary["blocked_reason"]
    assert not (run_dir / "02-manual").exists() and not (run_dir / "08-pr").exists()  # nothing ran past the gate
    with pytest.raises(ReviewRefused, match="BLOCKED"):
        record_review(run_dir, "Ana Souza", "APPROVED")


def test_run_blocks_when_the_model_is_unavailable(offline_run):
    def down(messages, **kwargs):
        raise TimeoutError("provider timed out")

    run_dir, summary, events = offline_run(chat=down)
    assert summary["status"] == "BLOCKED" and "provider timed out" in summary["blocked_reason"]
    assert len(events_of(events, "guardrail.output_rejected")) == 2
    assert verify_run(run_dir) == []


def test_human_review_is_recorded_once_and_only_on_an_intact_run(offline_run):
    run_dir, _, _ = offline_run()
    with pytest.raises(ReviewRefused, match="named human"):
        record_review(run_dir, "pr-builder", "APPROVED")
    with pytest.raises(ReviewRefused, match="comment"):
        record_review(run_dir, "Ana Souza", "CHANGES_REQUESTED")

    report = run_dir / "04-report/test-report.md"
    original = report.read_text(encoding="utf-8")
    report.write_text(original.replace("**FAIL**", "**PASS**"), encoding="utf-8", newline="\n")
    with pytest.raises(ReviewRefused, match="content changed after it was recorded"):
        record_review(run_dir, "Ana Souza", "APPROVED")
    report.write_text(original, encoding="utf-8", newline="\n")

    record = record_review(run_dir, "Ana Souza", "APPROVED")
    assert record["decision"] == "APPROVED" and run_status(run_dir) == "APPROVED"
    assert verify_run(run_dir) == []
    with pytest.raises(ReviewRefused, match="already has a recorded decision"):
        record_review(run_dir, "Ana Souza", "CHANGES_REQUESTED", "second thoughts")
