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
import json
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


# Mutation check. The verifier sets QA_MUTANTS to {test name: [expected texts of its scenario]}.
# For those tests the texts are removed from every page as soon as they appear, so the expected
# result is no longer there. A test that still passes does not really check it.
MUTATION_SCRIPT = """(targets) => {
  const scrub = () => {
    if (!document.body) return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      if (node.parentElement && ["SCRIPT", "STYLE"].includes(node.parentElement.tagName)) continue;
      for (const target of targets) {
        if (node.nodeValue.includes(target)) {
          node.nodeValue = node.nodeValue.split(target).join("[removed by mutation check]");
        }
      }
    }
  };
  new MutationObserver(scrub).observe(document, { childList: true, subtree: true, characterData: true });
  document.addEventListener("DOMContentLoaded", scrub);
}"""


@pytest.fixture
def page(browser, request):
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(5000)
    targets = json.loads(os.environ.get("QA_MUTANTS", "{}")).get(request.node.name)
    if targets:
        page.add_init_script(f"({MUTATION_SCRIPT})({json.dumps(targets)})")
    yield page
    context.close()
'''

PYTEST_INI = """[pytest]
addopts = --strict-markers -p no:cacheprovider
markers =
    tc(id): the test case this test automates
    req(id): the requirement this test verifies
"""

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
        source = ctx.ask(ACTOR, payload, _python_source)
        folder = f"07-automation/round-{round_}"
        ctx.store.write("pipeline", f"{folder}/conftest.py", CONFTEST)
        ctx.store.write("pipeline", f"{folder}/pytest.ini", PYTEST_INI)
        ctx.store.write(ACTOR, f"{folder}/{TEST_FILE}", source + "\n")
        ctx.audit.record(ACTOR, "automation.written", round=round_, scenarios=sorted(approved))
        return {"automation_round": round_, "test_source": source}

    return automation_engineer
