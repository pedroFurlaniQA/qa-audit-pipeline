"""Stage 6: the automation engineer writes pytest + Playwright tests for the approved scenarios.

It works from the checked manual execution (the actions that were really performed and the
elements they touched), not from a guess about the page. The harness around the tests
(conftest.py, pytest.ini) belongs to the pipeline and cannot be written by the agent.
"""
import ast

from ..context import Context
from ..llm import strip_fences

ACTOR = "automation-engineer"
TEST_FILE = "test_scenarios.py"

CONFTEST = '''"""Test harness owned by the pipeline. Agents cannot write this file."""
import os
import uuid

import pytest
import yaml
from playwright.sync_api import sync_playwright

from qa_audit.fakedata import FieldGenerator, load_catalog


@pytest.fixture(scope="session")
def base_url() -> str:
    return os.environ["SUT_BASE_URL"].rstrip("/")


@pytest.fixture(scope="session")
def data() -> dict:
    with open(os.environ["QA_TESTDATA"], encoding="utf-8") as handle:
        return yaml.safe_load(handle)["data"]


@pytest.fixture
def fake(request):
    """Generated field values, unique per test and per run, tagged so they can be cleaned up."""
    catalog = load_catalog(os.environ["QA_FIELDS"])
    return FieldGenerator(catalog, os.environ["QA_RUN_TAG"], f"{request.node.name}:{uuid.uuid4().hex}")


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=os.environ.get("HEADED") != "1")
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(5000)
    yield page
    context.close()
'''

PYTEST_INI = """[pytest]
addopts = --strict-markers -p no:cacheprovider
markers =
    tc(id): the test case this test automates
    req(id): the requirement this test verifies
"""

SYSTEM = """You are a test automation engineer. Write ONE Python file with pytest + Playwright (sync API) tests
for the scenarios you are given. Each scenario comes with the actions a tester really performed and the
elements they touched ("kind" and accessible "name"); build your locators from those.

Conventions, all of them enforced by an automatic verifier before and after the tests are run:
- Imports: only `re`, `pytest` and `from playwright.sync_api import expect`.
- One test per scenario, named test_tc_NNN_<short_snake_case_name>, decorated with @pytest.mark.tc("TC-NNN")
  and @pytest.mark.req("REQ-NNN"). Do not write tests for anything else. No skip or xfail.
- Fixtures: `page` (a fresh Playwright page), `base_url` (no trailing slash), `data` (test data) and
  `fake` (generated field values).
  Navigate with page.goto(f"{base_url}/path"). Never hardcode a host.
- Placeholders: {{name}} in a step means data["name"] in the code, and {{fake.name}} means fake["name"].
  Never write a value in their place; inside a longer text use an f-string.
- Locators by role or label: page.get_by_role("button", name="...", exact=True), page.get_by_label("...", exact=True).
- Every Then step becomes a web-first assertion with expect(...), for example
  expect(page.get_by_text("...").first).to_be_visible() or expect(page).to_have_url(re.compile(...)).
- No sleeps or fixed waits (time.sleep, wait_for_timeout). expect() already waits.
- Keep each Gherkin step as a comment above the code that implements it.

If "feedback" is not empty, it lists the verifier's findings on your previous version: fix every one.
Reply with the Python file only."""


def _python_source(raw: str) -> str:
    source = strip_fences(raw)
    try:
        ast.parse(source)
    except SyntaxError as exc:
        raise ValueError(f"the reply is not valid Python: {exc.msg} (line {exc.lineno})") from exc
    return source


def make_engineer(ctx: Context):
    def automation_engineer(state: dict) -> dict:
        round_ = state.get("automation_round", 0) + 1
        approved = {decision["tc"] for decision in state["decisions"] if decision["automate"]}
        executions = {execution["tc"]: execution for execution in state["executions"]}
        scenarios = [
            {"tc": scenario["tc"], "name": scenario["name"], "requirement": scenario["requirements"][0],
             "steps": [{"keyword": step["keyword"], "kind": step["kind"], "text": step["text"],
                        "action": step.get("action")} for step in executions[scenario["tc"]]["steps"]]}
            for scenario in sorted(state["scenarios"], key=lambda scenario: scenario["tc"])
            if scenario["tc"] in approved
        ]
        payload = {"scenarios": scenarios, "feedback": state.get("verification", {}).get("findings", [])}
        source = ctx.ask(ACTOR, SYSTEM, payload, _python_source)
        folder = f"06-automation/round-{round_}"
        ctx.store.write("pipeline", f"{folder}/conftest.py", CONFTEST)
        ctx.store.write("pipeline", f"{folder}/pytest.ini", PYTEST_INI)
        ctx.store.write(ACTOR, f"{folder}/{TEST_FILE}", source + "\n")
        ctx.audit.record(ACTOR, "automation.written", round=round_, scenarios=sorted(approved))
        return {"automation_round": round_, "test_source": source}

    return automation_engineer
