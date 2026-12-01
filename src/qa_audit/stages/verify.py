"""The automation verifier. Generated code is checked before it is run, run repeatedly, then mutated.

Static analysis comes first because the tests were written by a model: nothing is executed
unless it only imports what a test needs, asserts something, and cannot silence itself.
Then the suite must pass several times in a row, so a flaky test is rejected, not merged.
Last, the expected result of each scenario is removed from the page on purpose: a test that
still passes was never checking it.
"""
import ast
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ElementTree

from ..context import Context, StageBlocked
from ..spec import PLACEHOLDER
from .automation import TEST_FILE

ACTOR = "automation-verifier"
ALLOWED_IMPORTS = {"re", "pytest", "playwright.sync_api"}
FORBIDDEN_CALLS = {"eval", "exec", "open", "__import__", "getattr", "sleep", "wait_for_timeout", "pause",
                   "skip", "xfail", "skipif", "importorskip"}
TEST_NAME = re.compile(r"^test_tc_(\d{3})_\w+$")
# Clean code review of the generated tests (rules C001 to C006)
MAX_TEST_STATEMENTS = 30
BRANCHING = (ast.If, ast.For, ast.While, ast.Try, ast.IfExp, ast.Match)
DEBUG_LEFTOVERS = {"print", "breakpoint", "pdb", "set_trace", "pprint"}
STRUCTURAL_LOCATORS = {"locator", "query_selector", "query_selector_all", "wait_for_selector", "eval_on_selector"}


def _call_name(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _marks(function: ast.FunctionDef, name: str) -> list[str]:
    """Arguments of @pytest.mark.<name>("...") decorators on a test."""
    found = []
    for decorator in function.decorator_list:
        if (isinstance(decorator, ast.Call) and _call_name(decorator) == name and decorator.args
                and isinstance(decorator.args[0], ast.Constant)):
            found.append(str(decorator.args[0].value))
    return found


def static_findings(source: str, approved: list[str], secret_values: list[str]) -> list[dict]:
    """Findings of the static review. Each one is {rule, test, message}; none means safe to run."""
    findings: list[dict] = []

    def add(rule: str, test: str, message: str) -> None:
        findings.append({"rule": rule, "test": test, "message": message})

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [{"rule": "A001", "test": "-", "message": f"not valid Python: {exc.msg} (line {exc.lineno})"}]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
        else:
            modules = []
        for module in modules:
            if module not in ALLOWED_IMPORTS:
                add("A002", "-", f"import of {module!r} is not allowed; tests may import {sorted(ALLOWED_IMPORTS)}")
        if isinstance(node, (ast.Call, ast.Attribute, ast.Name)):
            name = _call_name(node) if isinstance(node, ast.Call) else getattr(node, "attr", getattr(node, "id", ""))
            if name in FORBIDDEN_CALLS:
                add("A003", "-", f"use of {name!r} is not allowed (no sleeps, no skipping, no dynamic code or file access)")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if re.search(r"https?://", node.value):
                add("A007", "-", "hardcoded URL; navigate with the base_url fixture")
            if any(secret and secret in node.value for secret in secret_values):
                add("A008", "-", "a secret test-data value is written in the code; read it from the data fixture")

    tests = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("test")]
    automated: list[str] = []
    for function in tests:
        match = TEST_NAME.match(function.name)
        tc = f"TC-{match.group(1)}" if match else ""
        if not match or _marks(function, "tc") != [tc]:
            add("A004", function.name, 'must be named test_tc_NNN_<name> and carry the matching @pytest.mark.tc("TC-NNN")')
        else:
            automated.append(tc)
        if not _marks(function, "req"):
            add("A004", function.name, 'must carry @pytest.mark.req("REQ-NNN") for traceability')
        calls = [_call_name(node) for node in ast.walk(function) if isinstance(node, ast.Call)]
        if "expect" not in calls and not any(isinstance(node, ast.Assert) for node in ast.walk(function)):
            add("A005", function.name, "has no expect(...) or assert, so it can never fail")
    _clean_code(tree, tests, add)
    for tc in sorted(set(approved) - set(automated)):
        add("A006", "-", f"{tc} was approved for automation but has no test")
    for tc in sorted(tc for tc in set(automated) if tc not in approved or automated.count(tc) > 1):
        add("A006", "-", f"{tc} must have exactly one test and be approved for automation")
    unique: list[dict] = []
    for finding in findings:
        if finding not in unique:
            unique.append(finding)
    return unique


def _clean_code(tree: ast.Module, tests: list[ast.FunctionDef], add) -> None:
    """Rules C001 to C006: generated test code is held to the standard a reviewer would hold a person to.
    A test must read as its scenario does: short, linear, without leftovers, duplication or page structure."""
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound not in used:
                    add("C004", "-", f"{bound!r} is imported and never used; remove the import")
        name = _call_name(node) if isinstance(node, ast.Call) else getattr(node, "id", "")
        if name in DEBUG_LEFTOVERS:
            add("C003", "-", f"{name!r} is a debugging leftover; a test reports through its assertions")
        if isinstance(node, ast.Call) and name in STRUCTURAL_LOCATORS:
            add("C006", "-", f"{name}(...) finds an element by the structure of the page; use get_by_role, "
                             "get_by_label or get_by_text, which find it the way a user does")
    bodies: dict[str, str] = {}
    for function in tests:
        statements = sum(isinstance(node, ast.stmt) for node in ast.walk(function)) - 1
        if statements > MAX_TEST_STATEMENTS:
            add("C001", function.name, f"has {statements} statements; the limit is {MAX_TEST_STATEMENTS}. "
                                       "A test that long is doing the work of more than one scenario")
        if any(isinstance(node, BRANCHING) for node in ast.walk(function)):
            add("C002", function.name, "has a branch, a loop or exception handling; a test follows its scenario "
                                       "step by step, and a test that decides at run time can hide a failure")
        names = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
        for argument in function.args.args:
            if argument.arg not in names:
                add("C004", function.name, f"asks for the fixture {argument.arg!r} and never uses it")
        body = "\n".join(ast.dump(statement) for statement in function.body)
        if body in bodies:
            add("C005", function.name, f"has exactly the same body as {bodies[body]}; two tests must not check the same thing")
        bodies.setdefault(body, function.name)


def junit_outcomes(xml_text: str) -> dict[str, bool]:
    """Test function name -> passed. A skipped test does not count as passed."""
    outcomes = {}
    for case in ElementTree.fromstring(xml_text).iter("testcase"):
        outcomes[case.get("name", "")] = not any(child.tag in ("failure", "error", "skipped") for child in case)
    return outcomes


def mutation_targets(vocabulary, scenario: dict) -> list[str]:
    """The texts a scenario expects to see, as fixed strings that can be removed from the page.
    For an expectation with a generated value, the fixed part around the placeholder is used.
    Below the UI there is no page: the response (or the row count) itself is withheld, so every
    expected result of an API or integration scenario is a target."""
    targets = []
    for step in scenario["steps"]:
        matched = vocabulary.match(step["text"])
        if step["kind"] == "then" and matched and matched[0].id in ("api_status", "api_body", "db_rows"):
            targets.append({"api_status": "the response status", "api_body": f'the response field {matched[1].get("field")}',
                            "db_rows": f'the rows of {matched[1].get("table")}'}[matched[0].id])
        if step["kind"] == "then" and matched and matched[0].id == "see":
            fixed = max((part.strip() for part in PLACEHOLDER.sub("\n", matched[1]["expected"]).split("\n")), key=len)
            if len(fixed) >= 3:
                targets.append(fixed)
    return targets


def _mutation_check(ctx: Context, state: dict, folder: str, round_: int, approved: list[str], tests: list[str]) -> dict:
    """Run the suite once with every scenario's expected texts removed from the page. Each test must fail."""
    scenarios = {scenario["tc"]: scenario for scenario in state["scenarios"]}
    mutants, not_mutated = {}, []
    for tc in approved:
        name = next((test for test in tests if test.startswith(f'test_tc_{tc.split("-")[1]}_')), None)
        targets = mutation_targets(ctx.skills.vocabulary, scenarios[tc])
        if name and targets:
            mutants[name] = targets
        elif name:
            not_mutated.append(name)  # only URL or "should not see" expectations: nothing to remove
    findings, survived = [], []
    if mutants:
        outcomes, error = _run_suite(ctx, folder, f"08-verification/round-{round_}-mutation.xml",
                                     {"QA_MUTANTS": json.dumps(mutants)})
        if error:
            findings.append({"rule": "A009", "test": "-", "message": f"the mutation run did not complete: {error}"})
        for name, targets in mutants.items():
            if outcomes.get(name, False):
                survived.append(name)
                findings.append({"rule": "A011", "test": name,
                                 "message": f"still passes when the expected result {targets} is taken away: "
                                            "its assertions do not check what the scenario expects"})
    return {"mutated": len(mutants), "killed": len(mutants) - len(survived), "survived": survived,
            "not_mutated": not_mutated, "targets": mutants, "findings": findings}


def _run_suite(ctx: Context, folder: str, report: str, extra_env: dict[str, str] | None = None) -> tuple[dict[str, bool], str]:
    """Run the suite once. Returns the outcome per test and, if it could not run, why."""
    target = ctx.store.reserve(ACTOR, report)
    env = os.environ | (extra_env or {}) | {"SUT_BASE_URL": ctx.base_url, "QA_TESTDATA": str(ctx.spec.testdata_path),
                        "QA_FIELDS": str(ctx.spec.catalog.path), "QA_RUN_TAG": ctx.tag,
                        "QA_DATABASE": str(ctx.spec.database or ""),
                        "PYTHONDONTWRITEBYTECODE": "1", "HEADED": "0" if ctx.settings.headless else "1"}
    directory = ctx.store.path(folder)
    command = [sys.executable, "-m", "pytest", str(directory), "-c", str(directory / "pytest.ini"),
               "--rootdir", str(directory), "-q", "--tb=short", f"--junitxml={target}", "-o", "junit_family=xunit2"]
    try:
        done = subprocess.run(command, cwd=directory, env=env, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {}, "pytest timed out"
    if not target.exists():
        return {}, (done.stdout + done.stderr).strip()[-300:]
    # A failing test's report can quote fixture values. Short tracebacks leave them out, and the file is
    # redacted before it is recorded, so test data secrets never reach the run directory.
    target.write_text(ctx.spec.redact(target.read_text(encoding="utf-8")), encoding="utf-8", newline=chr(10))
    ctx.store.register(ACTOR, report)
    outcomes = junit_outcomes(target.read_text(encoding="utf-8"))
    return outcomes, "" if outcomes else (done.stdout + done.stderr).strip()[-300:]


def make_verifier(ctx: Context):
    def automation_verifier(state: dict) -> dict:
        round_ = state["automation_round"]
        folder = f"07-automation/round-{round_}"
        approved = sorted(decision["tc"] for decision in state["decisions"] if decision["automate"])
        secret_values = [ctx.spec.testdata[name] for name in ctx.spec.secrets]
        findings = static_findings(state["test_source"], approved, secret_values)
        runs: list[dict[str, bool]] = []
        if not findings:  # generated code is only executed after it passes the static review
            errors = []
            for run in range(1, ctx.settings.flake_runs + 1):
                outcomes, error = _run_suite(ctx, folder, f"08-verification/round-{round_}-run-{run}.xml")
                runs.append(outcomes)
                errors.append(error)
            names = sorted({name for outcomes in runs for name in outcomes})
            if any(errors):
                findings.append({"rule": "A009", "test": "-",
                                 "message": f"the suite could not be run to completion: {next(e for e in errors if e)}"})
            for name in names:
                passed = [outcomes.get(name, False) for outcomes in runs]
                if not all(passed):
                    kind = "is flaky" if any(passed) else "fails"
                    findings.append({"rule": "A010", "test": name,
                                     "message": f"{kind}: passed {sum(passed)} of {len(passed)} runs against the build "
                                                "where the manual execution passed"})
        mutation = None
        if runs and not findings:  # only a suite that is stable is worth mutating
            mutation = _mutation_check(ctx, state, folder, round_, approved, sorted(runs[0]))
            findings += mutation.pop("findings")
        verdict = "REJECTED" if findings else "VERIFIED"
        tests = {name: [outcomes.get(name, False) for outcomes in runs] for outcomes in runs[:1] for name in outcomes}
        verification = {"round": round_, "verdict": verdict, "static_review": "clean" if runs else "findings",
                        "runs": len(runs), "tests": tests, "mutation": mutation, "findings": findings, "folder": folder, "file": TEST_FILE}
        ctx.store.write_json(ACTOR, f"08-verification/round-{round_}.json", verification)
        ctx.audit.record(ACTOR, "gate.verification", round=round_, verdict=verdict,
                         rules=sorted({finding["rule"] for finding in findings}))
        if findings and round_ >= ctx.settings.max_automation_rounds:
            raise StageBlocked(ACTOR, f"the automated tests still have {len(findings)} findings after {round_} rounds")
        return {"verification": verification}

    return automation_verifier
