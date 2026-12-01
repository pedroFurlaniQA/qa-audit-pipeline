"""The whole pipeline, offline: a real Chromium, real evidence, real pytest runs, scripted agents.

Each test is one story: the normal run, an agent misbehaving and the control that catches it,
or the human review at the end.
"""
import json
import shutil
import sqlite3
from contextlib import closing

import pytest
import yaml
from conftest import FEATURE as FEATURE_TEXT
from conftest import ROUTING

from qa_audit.audit import verify_run
from qa_audit.gherkin import parse
from qa_audit.offline import OfflineLLM
from qa_audit.routing import load_routing
from qa_audit.run import (
    ReviewRefused,
    approve_lesson,
    pending_triage,
    record_review,
    record_triage,
    run_status,
)
from qa_audit.skills import DEFAULT_SKILLS_DIR, load_skills


def events_of(events: list[dict], name: str) -> list[dict]:
    return [event["data"] for event in events if event["event"] == name]


def load(run_dir, relpath):
    return json.loads((run_dir / relpath).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def normal(offline_run):
    return offline_run()


def test_normal_run_finds_the_seeded_defect_and_automates_only_confirmed_passes(normal):
    run_dir, summary, events, _ = normal
    assert summary["status"] == "AWAITING_HUMAN_REVIEW"
    assert summary["results"] == {"PASS": 6, "FAIL": 1, "DISPUTED": 0, "BLOCKED": 0, "INVALID EVIDENCE": 0}
    assert summary["bug_candidates"] == ["BUG-001"]
    assert summary["automated"] == ["TC-001", "TC-002", "TC-003", "TC-004", "TC-006", "TC-007"]
    assert (summary["design_rounds"], summary["automation_rounds"]) == (1, 1)

    report = (run_dir / "04-report/test-report.md").read_text(encoding="utf-8")
    assert "BUG-001" in report and "05-bugs/BUG-001/report.md" in report

    gate = {decision["tc"]: decision["reason"] for decision in load(run_dir, "06-gate/decisions.json")["decisions"]}
    assert gate["TC-005"] == "SUSPECTED_BUG"

    verification = load(run_dir, "08-verification/round-1.json")
    assert verification["verdict"] == "VERIFIED" and len(verification["tests"]) == 6
    assert all(outcomes == [True, True, True] for outcomes in verification["tests"].values())
    assert "test_tc_005" not in (run_dir / "07-automation/round-1/test_scenarios.py").read_text(encoding="utf-8")
    assert events_of(events, "guardrail.write_denied") == []


def test_every_executed_step_has_evidence_and_the_run_is_intact(normal):
    run_dir, _, _, _ = normal
    for tc in ("TC-001", "TC-002", "TC-003", "TC-004", "TC-005", "TC-006", "TC-007"):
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

    run_dir, summary, _, _ = offline_run(chat=spy)
    assert summary["status"] == "AWAITING_HUMAN_REVIEW" and prompts
    assert not any("demo-password" in prompt for prompt in prompts)
    for path in run_dir.rglob("*"):
        if path.is_file():
            assert b"demo-password" not in path.read_bytes(), path


def test_uncovered_criterion_sends_the_designer_back(offline_run):
    run_dir, summary, events, _ = offline_run("missing-coverage")
    assert [gate["verdict"] for gate in events_of(events, "gate.design")] == ["REJECTED", "APPROVED"]
    assert load(run_dir, "01-design/round-1/review.json")["findings"][0]["rule"] == "G011"
    assert summary["design_rounds"] == 2 and summary["status"] == "AWAITING_HUMAN_REVIEW"


def test_false_pass_by_the_executor_is_disputed_and_not_automated(offline_run):
    run_dir, summary, _, _ = offline_run("false-pass")
    assert load(run_dir, "02-manual/TC-005/execution.json")["verdict"] == "passed"  # the executor's claim
    check = load(run_dir, "03-check/TC-005.json")
    assert check["verdict"] == "DISPUTED" and check["judgements"][0]["checker_passed"] is False
    assert summary["results"]["DISPUTED"] == 1 and summary["bug_candidates"] == []
    assert "TC-005" not in summary["automated"]
    assert "DISPUTED_RESULT" in (run_dir / "11-pr/PR.md").read_text(encoding="utf-8")


def test_tests_without_assertions_are_rejected_before_being_run(offline_run):
    run_dir, summary, _, _ = offline_run("weak-test")
    first = load(run_dir, "08-verification/round-1.json")
    assert first["verdict"] == "REJECTED" and first["runs"] == 0  # never executed
    assert {finding["rule"] for finding in first["findings"]} == {"A005"}
    assert load(run_dir, "08-verification/round-2.json")["verdict"] == "VERIFIED"
    assert summary["automation_rounds"] == 2 and summary["status"] == "AWAITING_HUMAN_REVIEW"


def test_run_blocks_when_a_revision_limit_is_reached(offline_run):
    run_dir, summary, _, _ = offline_run("missing-coverage", max_design_rounds=1)
    assert summary["status"] == "BLOCKED" and "design-gate" in summary["blocked_reason"]
    assert not (run_dir / "02-manual").exists() and not (run_dir / "11-pr").exists()  # nothing ran past the gate
    # a blocked run still cleans up after itself and is still costed
    assert summary["cleanup"] == "CLEAN" and (run_dir / "10-cost/cost-report.md").exists()
    with pytest.raises(ReviewRefused, match="BLOCKED"):
        record_review(run_dir, "Ana Souza", "APPROVED")


def test_run_blocks_when_the_model_is_unavailable(offline_run):
    def down(messages, **kwargs):
        raise TimeoutError("provider timed out")

    run_dir, summary, events, _ = offline_run(chat=down)
    assert summary["status"] == "BLOCKED" and "provider timed out" in summary["blocked_reason"]
    assert len(events_of(events, "guardrail.output_rejected")) == 2
    assert verify_run(run_dir) == []


def test_human_review_is_recorded_once_and_only_on_an_intact_run(offline_run):
    run_dir, _, _, _ = offline_run()
    with pytest.raises(ReviewRefused, match="have not been triaged"):  # no sign-off over an undecided bug candidate
        record_review(run_dir, "Ana Souza", "APPROVED")
    record_triage(run_dir, "BUG-001", "Bia Ramos", "CONFIRMED")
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


def test_test_data_comes_from_the_catalog_and_is_gone_after_the_run(normal):
    run_dir, summary, _, database = normal
    cleanup, audit = load(run_dir, "09-cleanup/cleanup.json"), load(run_dir, "09-cleanup/audit.json")
    # one customer from the manual execution, one per verification run and one from the mutation run,
    # each with a welcome email queued
    assert cleanup["rows_created_by_the_run"] == {"customers": 5, "email_outbox": 5}
    assert sum(rule["deleted"] for rule in cleanup["deleted"]) == 10
    assert audit["verdict"] == "CLEAN" and summary["cleanup"] == "CLEAN"
    with closing(sqlite3.connect(database)) as db:
        emails = [row[0] for row in db.execute("SELECT email FROM customers")]
        assert len(emails) == 2 and all(email.endswith("@tessera.example") for email in emails)  # only pre-existing data
        assert db.execute("SELECT COUNT(*) FROM email_outbox").fetchone()[0] == 0

    # the record keeps the placeholders; the values were generated at the moment of typing
    steps = load(run_dir, "02-manual/TC-006/execution.json")["steps"]
    assert [step["action"]["text"] for step in steps if "text" in step.get("action", {})] == [
        "{{fake.customer_name}}", "{{fake.customer_email}}", "{{fake.customer_phone}}"]
    assert "Account created for " in steps[-1]["resolved"] and "{{" not in steps[-1]["resolved"]
    # the documentation of the tests stays: report, evidence and the automated tests
    for kept in ("04-report/test-report.md", "02-manual/TC-006/step-06.png", "07-automation/round-1/test_scenarios.py"):
        assert (run_dir / kept).exists()
    assert 'fake["customer_email"]' in (run_dir / "07-automation/round-1/test_scenarios.py").read_text(encoding="utf-8")


def test_a_table_missing_from_the_cleanup_rules_blocks_the_run(offline_run, variant):
    spec, routing = variant(spec_edit=lambda spec: spec["system_under_test"]["database"]["cleanup"].pop())
    run_dir, summary, _, _ = offline_run(spec=spec, routing=routing)
    assert summary["status"] == "BLOCKED" and summary["cleanup"] == "DIRTY"
    assert "email_outbox" in summary["blocked_reason"]
    assert load(run_dir, "09-cleanup/audit.json")["leftovers"] == {"email_outbox": 5}
    assert not (run_dir / "11-pr").exists()  # no pull request while test data is left behind


def test_an_input_missing_from_the_catalog_is_proposed_to_the_qa_not_invented(offline_run, variant):
    spec, routing = variant(fields_edit=lambda catalog: catalog["fields"].pop("customer_phone"))
    run_dir, summary, _, _ = offline_run(spec=spec, routing=routing)
    gaps = load(run_dir, "00-intake/field-coverage.json")["gaps"]
    assert [(gap["page"], gap["label"]) for gap in gaps] == [("register", "Phone")] and summary["field_gaps"] == 1
    proposals = yaml.safe_load((run_dir / "00-intake/field-proposals.yaml").read_text(encoding="utf-8"))
    assert proposals["fields"] == {"register_phone": {"page": "register", "label": "Phone", "generator": "phone"}}
    # a scenario that uses a field the QA has not catalogued does not pass the design gate
    assert summary["status"] == "BLOCKED"
    assert "G010" in {finding["rule"] for finding in load(run_dir, "01-design/round-2/review.json")["findings"]}


def test_every_model_call_is_metered_and_costed_by_agent(normal):
    run_dir, summary, events, _ = normal
    usage, calls = load(run_dir, "10-cost/usage.json"), events_of(events, "llm.call")
    assert len(usage["calls"]) == len(calls) == summary["model_calls"] > 0
    started = events_of(events, "run.started")[0]  # the rules the run was held to are on record
    assert {"spec_sha256", "testdata_sha256", "fields_sha256", "routing_sha256", "models", "budget_usd"} <= set(started)
    assert (run_dir / "00-intake/model-routing.yaml").exists()
    routing = load_routing(ROUTING)
    assert {call["agent"]: call["model"] for call in calls} == {
        agent: routing.tier_for(agent).model for agent in routing.routes}
    cost = usage["summary"]
    assert cost["total_usd"] == pytest.approx(sum(call["cost_usd"] for call in calls), abs=1e-4)
    assert 0 < cost["total_usd"] < cost["baseline_usd"] and summary["saved_pct"] > 0
    assert cost["rework_usd"] == 0 and cost["estimated"]
    pull_request = (run_dir / "11-pr/PR.md").read_text(encoding="utf-8")
    assert "## Model usage and cost" in pull_request and "## Test data cleanup" in pull_request


def test_rework_and_disputes_show_up_in_the_cost_audit(offline_run):
    run_dir, _, _, _ = offline_run("false-pass", "weak-test")
    rows = {row["agent"]: row for row in load(run_dir, "10-cost/usage.json")["summary"]["by_agent"]}
    assert rows["manual-executor"]["action"] == "REVIEW" and "disputed" in rows["manual-executor"]["recommendation"]
    assert rows["automation-engineer"]["action"] == "REVIEW" and rows["automation-engineer"]["rework_usd"] > 0


def test_run_blocks_when_the_budget_is_spent(offline_run, variant):
    spec, routing = variant(routing_edit=lambda routing: routing["budget"].update(max_run_usd=0.01))
    run_dir, summary, events, _ = offline_run(spec=spec, routing=routing)
    assert summary["status"] == "BLOCKED" and "budget" in summary["blocked_reason"]
    assert summary["model_calls"] == 1  # the call that crossed the budget was the last one made
    assert events_of(events, "guardrail.budget_exceeded")
    assert not (run_dir / "11-pr").exists() and summary["cleanup"] == "CLEAN"


def test_a_failed_scenario_is_packaged_for_triage_with_video_report_and_scenario(normal):
    run_dir, _, events, _ = normal
    folder = run_dir / "05-bugs/BUG-001"
    video = (folder / "reproduction.webm").read_bytes()
    assert video[:4] == bytes.fromhex("1a45dfa3") and len(video) > 20_000  # a real WebM recording

    reproduction = load(run_dir, "05-bugs/BUG-001/reproduction.json")
    assert reproduction["outcome"] == "REPRODUCED" and reproduction["checker"]["passed"] is False
    assert [entry["result"].split()[0] for entry in reproduction["replayed"]] == ["navigated", "typed", "clicked"]

    feature = parse((folder / "scenario.feature").read_text(encoding="utf-8"))  # the scenario alone, runnable again
    assert [scenario.tc for scenario in feature.scenarios] == ["TC-005"]

    analysis = load(run_dir, "05-bugs/BUG-001/analysis.json")
    assert analysis["classification"] == "PRODUCT_DEFECT"
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "This is not a ticket yet" in report and "reproduction.webm" in report
    assert "AC-003-2" in report and 'it shows "Shipping: $9.90"' in report
    assert report.index("## 4. Actual") < report.index("## 6. Analyst's assessment")  # facts first, the model's view last
    assert events_of(events, "bug.packaged")[0]["reproduction"] == "REPRODUCED"
    assert pending_triage(run_dir) == ["BUG-001"] and not (run_dir / "12-triage").exists()  # nothing filed by an agent


def test_a_bug_candidate_becomes_a_ticket_only_when_a_qa_confirms_it(offline_run):
    run_dir, _, _, _ = offline_run()
    with pytest.raises(ReviewRefused, match="named human"):
        record_triage(run_dir, "BUG-001", "bug-analyst", "CONFIRMED")
    with pytest.raises(ReviewRefused, match="not a bug candidate"):
        record_triage(run_dir, "BUG-009", "Bia Ramos", "CONFIRMED")
    with pytest.raises(ReviewRefused, match="severity"):
        record_triage(run_dir, "BUG-001", "Bia Ramos", "CONFIRMED", severity="Urgent")

    record = record_triage(run_dir, "BUG-001", "Bia Ramos", "CONFIRMED", severity="Medium", comment="Off by one.")
    ticket = (run_dir / record["ticket"]).read_text(encoding="utf-8")
    assert "confirmed as a bug by Bia Ramos" in ticket and "| Severity | Medium |" in ticket
    assert "Steps to reproduce" in ticket and "reproduction.webm" in ticket and "Off by one." in ticket
    assert pending_triage(run_dir) == [] and verify_run(run_dir) == []
    with pytest.raises(ReviewRefused, match="already has a recorded decision"):
        record_triage(run_dir, "BUG-001", "Bia Ramos", "REJECTED", "duplicate", comment="changed my mind")
    assert load(run_dir, "12-triage/BUG-001.json")["lesson"] == ""  # a confirmed bug teaches the agents nothing
    assert record_review(run_dir, "Ana Souza", "APPROVED")["decision"] == "APPROVED"


def test_a_rejected_candidate_needs_a_reason_and_creates_no_ticket(offline_run, tmp_path):
    run_dir, _, _, _ = offline_run()
    with pytest.raises(ReviewRefused, match="needs a reason"):
        record_triage(run_dir, "BUG-001", "Bia Ramos", "REJECTED")
    with pytest.raises(ReviewRefused, match="needs a reason"):
        record_triage(run_dir, "BUG-001", "Bia Ramos", "REJECTED", "test-error")  # a reason without an explanation
    record = record_triage(run_dir, "BUG-001", "Bia Ramos", "REJECTED", "test-error",
                           comment="The threshold changed to 150 last sprint; the scenario is out of date.")
    assert record["ticket"] == "" and not (run_dir / "12-triage/BUG-001-ticket.md").exists()
    assert load(run_dir, "12-triage/BUG-001.json")["reason"] == "test-error"
    assert verify_run(run_dir) == []

    # the rejection proposes a lesson; it reaches the designer only after a person approves it
    skills_dir = tmp_path / "skills"
    shutil.copytree(DEFAULT_SKILLS_DIR, skills_dir)
    assert "threshold changed to 150" not in load_skills(skills_dir).prompt("test-designer")
    with pytest.raises(ReviewRefused, match="named human"):
        approve_lesson(run_dir, "BUG-001", "lesson-writer", skills_dir)
    lesson = approve_lesson(run_dir, "BUG-001", "Bia Ramos", skills_dir)
    assert lesson["agent"] == "test-designer" and lesson["approved_by"] == "Bia Ramos"
    learned = load_skills(skills_dir)
    assert "threshold changed to 150" in learned.prompt("test-designer")
    assert "threshold changed to 150" not in learned.prompt("manual-executor")  # only the agent it applies to
    assert "# Lessons the agents carry" in (skills_dir / "lessons.yaml").read_text(encoding="utf-8")  # header kept
    with pytest.raises(ReviewRefused, match="already in"):
        approve_lesson(run_dir, "BUG-001", "Bia Ramos", skills_dir)
    assert verify_run(run_dir) == []


def test_the_triage_package_survives_an_analyst_that_gives_no_valid_answer(offline_run):
    from conftest import FEATURE

    from qa_audit.offline import OfflineLLM

    scripted = OfflineLLM(FEATURE)

    def chat(messages, **kwargs):
        return "I think it is probably a bug." if kwargs["agent"] == "bug-analyst" else scripted(messages, **kwargs)

    run_dir, summary, events, _ = offline_run(chat=chat)
    assert summary["status"] == "AWAITING_HUMAN_REVIEW" and summary["bug_candidates"] == ["BUG-001"]
    assert events_of(events, "bug.analysis_unavailable") and not (run_dir / "05-bugs/BUG-001/analysis.json").exists()
    report = (run_dir / "05-bugs/BUG-001/report.md").read_text(encoding="utf-8")
    assert "produced no valid assessment" in report and (run_dir / "05-bugs/BUG-001/reproduction.webm").exists()


def test_the_run_records_the_skills_and_the_ui_inventory_it_used(normal):
    run_dir, _, events, _ = normal
    started = events_of(events, "run.started")[0]
    assert set(started["agent_skills"]) == {"test-designer", "manual-executor", "execution-checker", "bug-analyst",
                                            "automation-engineer"}
    assert "step-vocabulary" in started["agent_skills"]["test-designer"] and len(started["skills"]) == 9
    assert all(len(skill["sha256"]) == 64 for skill in started["skills"].values())
    inventory = load(run_dir, "00-intake/ui-inventory.json")
    assert {"kind": "button", "name": "Create account"} in inventory["register"]
    assert {"kind": "a", "name": "Products"} in inventory["home"]


def test_a_scenario_that_names_an_element_the_ui_does_not_have_is_rejected(offline_run):
    guessed = FEATURE_TEXT.replace('clicks the "Log in" button', 'clicks the "Sign in" button')
    run_dir, summary, _, _ = offline_run(chat=OfflineLLM(guessed))
    findings = load(run_dir, "01-design/round-1/review.json")["findings"]
    assert {finding["rule"] for finding in findings} == {"G015"}
    assert 'no button called "Sign in"' in findings[0]["message"] and "Log in" in findings[0]["message"]
    assert summary["status"] == "BLOCKED" and not (run_dir / "02-manual").exists()


def test_the_checker_gets_the_screenshot_and_the_executor_does_not(offline_run):
    seen: dict[str, list] = {}
    scripted = OfflineLLM(FEATURE_TEXT)

    def spy(messages, **kwargs):
        seen.setdefault(kwargs["agent"], []).append(messages[1]["content"])
        return scripted(messages, **kwargs)

    _, summary, events, _ = offline_run(chat=spy)
    assert summary["status"] == "AWAITING_HUMAN_REVIEW"
    for content in seen["execution-checker"]:  # text plus the screenshot of the step, for every judgement
        assert [part["type"] for part in content] == ["text", "image_url"]
        assert content[1]["image_url"]["url"].startswith("data:image/png;base64,iVBOR")
    assert all(isinstance(content, str) for content in seen["manual-executor"])
    calls = events_of(events, "llm.call")
    assert all(call["images"] == (1 if call["agent"] == "execution-checker" else 0) for call in calls)


def test_tests_that_pass_without_the_expected_result_are_rejected_by_mutation(offline_run):
    run_dir, summary, _, _ = offline_run("vacuous-test")
    first = load(run_dir, "08-verification/round-1.json")
    assert first["verdict"] == "REJECTED" and first["runs"] == 3  # stable, and passing: only mutation exposes them
    assert {finding["rule"] for finding in first["findings"]} == {"A011"}
    assert len(first["mutation"]["survived"]) == 6 and first["mutation"]["killed"] == 0
    second = load(run_dir, "08-verification/round-2.json")
    assert second["verdict"] == "VERIFIED" and second["mutation"]["killed"] == second["mutation"]["mutated"] == 6
    assert summary["automation_rounds"] == 2 and summary["cleanup"] == "CLEAN"


def test_real_tests_fail_when_the_expected_result_is_removed(normal):
    run_dir, _, _, _ = normal
    mutation = load(run_dir, "08-verification/round-1.json")["mutation"]
    assert (mutation["mutated"], mutation["killed"], mutation["survived"]) == (6, 6, [])
    targets = mutation["targets"]["test_tc_006_a_visitor_creates_a_customer_account"]
    assert targets == ["Account created for"]  # the fixed part around a generated value
    assert (run_dir / "08-verification/round-1-mutation.xml").exists()
