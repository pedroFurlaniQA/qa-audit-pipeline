"""The static review of generated tests, the JUnit reader and the automation gate policy."""
import pytest

from qa_audit.stages.gate import decide
from qa_audit.stages.verify import junit_outcomes, mutation_targets, static_findings

GOOD = '''import re

import pytest
from playwright.sync_api import expect


@pytest.mark.tc("TC-001")
@pytest.mark.req("REQ-001")
def test_tc_001_login(page, base_url, data):
    page.goto(f"{base_url}/login.html")
    page.get_by_label("Password", exact=True).fill(data["standard_password"])
    expect(page).to_have_url(re.compile("account"))
'''


def rules(source: str, approved=("TC-001",)) -> set[str]:
    return {finding["rule"] for finding in static_findings(source, list(approved), ["demo-password"])}


def test_a_well_formed_test_has_no_findings():
    assert static_findings(GOOD, ["TC-001"], ["demo-password"]) == []


@pytest.mark.parametrize("rule, old, new", [
    ("A001", "def test_tc_001_login(page, base_url, data):", "def test_tc_001_login(page, base_url, data"),
    ("A002", "import re\n", "import re\nimport os\n"),
    ("A002", "import re\n", "import re\nfrom subprocess import run\n"),
    ("A003", "    expect(page)", "    page.wait_for_timeout(3000)\n    expect(page)"),
    ("A003", "    expect(page)", '    eval("1")\n    expect(page)'),
    ("A003", '@pytest.mark.req("REQ-001")', '@pytest.mark.req("REQ-001")\n@pytest.mark.skip'),
    ("A003", '@pytest.mark.req("REQ-001")', '@pytest.mark.req("REQ-001")\n@pytest.mark.xfail(reason="x")'),
    ("A004", "test_tc_001_login", "test_login"),
    ("A004", '@pytest.mark.tc("TC-001")', '@pytest.mark.tc("TC-002")'),
    ("A004", '@pytest.mark.req("REQ-001")\n', ""),
    ("A005", '    expect(page).to_have_url(re.compile("account"))\n', ""),
    ("A007", 'f"{base_url}/login.html"', '"http://localhost:8000/login.html"'),
    ("A008", 'data["standard_password"]', '"demo-password"'),
])
def test_each_rule_catches_its_violation(rule, old, new):
    assert old in GOOD
    assert rule in rules(GOOD.replace(old, new))


def test_tests_must_match_the_approved_scenarios_exactly():
    assert "A006" in rules(GOOD, approved=("TC-001", "TC-002"))  # an approved scenario has no test
    assert "A006" in rules(GOOD, approved=())  # a test for a scenario the gate did not approve
    twice = GOOD + GOOD.split("\n\n\n", 1)[1].replace("test_tc_001_login", "test_tc_001_again")
    assert "A006" in rules(twice)


def test_junit_outcomes_treat_skipped_as_not_passed():
    xml = """<testsuites><testsuite>
      <testcase name="test_a"/>
      <testcase name="test_b"><failure message="boom"/></testcase>
      <testcase name="test_c"><skipped/></testcase>
      <testcase name="test_d"><error message="setup"/></testcase>
    </testsuite></testsuites>"""
    assert junit_outcomes(xml) == {"test_a": True, "test_b": False, "test_c": False, "test_d": False}


@pytest.mark.parametrize("result, tags, reason", [
    ("PASS", [], "ELIGIBLE"),
    ("FAIL", [], "SUSPECTED_BUG"),
    ("DISPUTED", [], "DISPUTED_RESULT"),
    ("BLOCKED", [], "EXECUTION_BLOCKED"),
    ("INVALID EVIDENCE", [], "INVALID_EVIDENCE"),
    ("PASS", ["@manual"], "MANUAL_ONLY"),
])
def test_automation_gate_policy(result, tags, reason):
    decision = decide({"tc": "TC-001", "result": result, "tags": tags})
    assert (decision["reason"], decision["automate"]) == (reason, reason == "ELIGIBLE")


def test_mutation_targets_are_the_fixed_texts_a_scenario_expects_to_see(skills):
    scenario = {"steps": [
        {"kind": "when", "text": 'the user clicks the "Create account" button'},
        {"kind": "then", "text": 'the URL should contain "account.html"'},  # a URL cannot be removed from a page
        {"kind": "then", "text": 'the user should not see "Error"'},  # absence is not mutated
        {"kind": "then", "text": 'the user should see "Account created for {{fake.customer_name}}"'},
        {"kind": "then", "text": 'the user should see "Cart: 1 item"'},
        {"kind": "then", "text": 'the user should see "{{fake.customer_name}}"'},  # nothing fixed to remove
    ]}
    assert mutation_targets(skills.vocabulary, scenario) == ["Account created for", "Cart: 1 item"]
