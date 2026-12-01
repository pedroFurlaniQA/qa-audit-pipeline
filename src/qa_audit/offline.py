"""A scripted stand-in for the model, so the whole pipeline runs without an API key.

It plays the five LLM agents with fixed rules: the designer returns a prepared feature file,
the executor and the checker read steps through the same step vocabulary the agents are given,
the analyst classifies by whether the failure reproduced, and the engineer turns recorded
actions into Playwright code. Everything around it (gates, browser, evidence, audit trail,
pytest runs) is the real thing. It proves the process works, not that a model does the job well.

`inject` makes one agent misbehave once, to show the control that catches it:
- missing-coverage: the designer leaves an acceptance criterion without a scenario
- false-pass: the executor reports every expected result as passed
- weak-test: the engineer writes tests without assertions
- vacuous-test: the engineer writes assertions that pass whatever the page shows
- unclean-test: the engineer writes a test with a branch, a CSS selector, a print and unused fixtures
"""
import json
import re

from .skills import DEFAULT_SKILLS_DIR, Vocabulary, load_vocabulary

INJECTIONS = ("missing-coverage", "false-pass", "weak-test", "vacuous-test", "unclean-test")

_ELEMENT = re.compile(r'^\[(\d+)\] (\S+) "(.*?)"', re.MULTILINE)
_PLACEHOLDER = re.compile(r"\{\{([\w.]+)\}\}")
_KEYWORDS = ("Given", "When", "Then", "And", "But")


def _reference(name: str, quote: str = '"') -> str:
    """The code that reads a placeholder: fake["x"] for {{fake.x}}, data["x"] for {{x}}."""
    source, key = ("fake", name[5:]) if name.startswith("fake.") else ("data", name)
    return f"{source}[{quote}{key}{quote}]"


def _expression(text: str) -> str:
    """A step's quoted text as Python: a fixture lookup, an f-string, or a plain literal."""
    whole = _PLACEHOLDER.fullmatch(text)
    if whole:
        return _reference(whole.group(1))
    literal = json.dumps(text)
    if not _PLACEHOLDER.search(text):
        return literal
    return "f" + _PLACEHOLDER.sub(lambda match: "{" + _reference(match.group(1), "'") + "}", literal)


def _split_page(page: str) -> tuple[str, str]:
    url = page.splitlines()[0].removeprefix("URL: ") if page else ""
    return url, page.split("Page text:", 1)[-1]


def _text_of(content) -> str:
    """The text of a message, whether it is plain or a list of parts (text plus a screenshot)."""
    if isinstance(content, str):
        return content
    return "".join(part["text"] for part in content if part.get("type") == "text")


class OfflineLLM:
    def __init__(self, feature_text: str, inject: tuple[str, ...] = (), vocabulary: Vocabulary | None = None):
        unknown = set(inject) - set(INJECTIONS)
        if unknown:
            raise ValueError(f"unknown injection {sorted(unknown)}; choose from {INJECTIONS}")
        self.feature_text = feature_text
        self.inject = set(inject)
        self.vocabulary = vocabulary or load_vocabulary(DEFAULT_SKILLS_DIR / "step-vocabulary" / "vocabulary.yaml")

    def __call__(self, messages: list[dict], *, model: str, agent: str, timeout: float | None = None) -> str:
        payload = json.loads(_text_of(messages[1]["content"]))
        return {"test-designer": self._design, "manual-executor": self._execute,
                "execution-checker": self._check, "automation-engineer": self._automate,
                "bug-analyst": self._analyse}[agent](payload)

    def _step(self, text: str) -> tuple[str, dict[str, str]]:
        """A step, with or without its keyword, read through the vocabulary: (sentence id, quoted values)."""
        first, _, rest = text.partition(" ")
        matched = self.vocabulary.match(rest if first in _KEYWORDS else text)
        return (matched[0].id, matched[1]) if matched else ("", {})

    def _judge(self, step: str, url: str, text: str) -> tuple[bool, str] | None:
        """Evaluate a Then step against a URL and the visible text. None if it is not in the vocabulary."""
        kind, values = self._step(step)
        expected = values.get("expected", "")
        if kind == "not_see":
            absent = expected not in text
            return absent, f'"{expected}" is {"not " if absent else ""}on the page'
        if kind == "see":
            if expected in text:
                return True, f'"{expected}" is on the page'
            label = expected.split(":")[0] + ":"  # report what the page shows for the same label, if anything
            shown = next((line.strip() for line in text.splitlines() if line.strip().startswith(label)), None)
            return False, f'"{expected}" is not on the page' + (f'; it shows "{shown}"' if shown else "")
        if kind == "url_contains":
            return expected in url, f"the URL is {url}"
        # below the UI the evidence is an HTTP exchange or a database query, read from `text`
        if kind == "api_status":
            status = re.search(r"^RESPONSE (\d+)", text, re.MULTILINE)
            return bool(status) and status.group(1) == expected, f'the response status is {status.group(1) if status else "missing"}'
        if kind == "api_body":
            try:
                body = json.loads(text.split("RESPONSE", 1)[1].split("\n", 1)[1])
            except (IndexError, ValueError):
                body = None
            actual = body.get(values["field"]) if isinstance(body, dict) else None
            return (actual is not None and str(actual) == expected,
                    f'the response field "{values["field"]}" is ' + ("absent" if actual is None else f'"{actual}"'))
        if kind == "db_rows":
            rows = re.search(r"^ROWS (-?\d+)", text, re.MULTILINE)
            return bool(rows) and rows.group(1) == expected, f'the query returned {rows.group(1) if rows else "no"} rows'
        return None

    def _design(self, payload: dict) -> str:
        if "missing-coverage" in self.inject and not payload["feedback"]:
            return self.feature_text[: self.feature_text.rfind("\n  @TC-")]  # drop the last scenario
        return self.feature_text

    def _execute(self, payload: dict) -> str:
        step, page = payload["step"], payload["page"]
        kind, values = self._step(step)
        if kind == "open_page":
            return json.dumps({"action": "navigate", "page": values["page"]})
        if kind in ("type", "click_button", "click_link"):
            wanted = {"type": "input", "click_button": "button", "click_link": "a"}[kind]
            name = values["label"] if kind == "type" else values["name"]
            ref = self._ref(page, wanted, name)
            if ref is None:
                return json.dumps({"action": "cannot", "reason": f'no {wanted} called "{name}" on the page'})
            if kind == "type":
                return json.dumps({"action": "type", "ref": ref, "text": values["text"]})
            return json.dumps({"action": "click", "ref": ref})
        judged = self._judge(step, *_split_page(page))
        if judged is None:
            return f"I do not know how to perform this step: {step}"
        passed, observed = judged
        if "false-pass" in self.inject:
            passed, observed = True, "the page shows the expected result"
        return json.dumps({"action": "verdict", "passed": passed, "observed": observed})

    @staticmethod
    def _ref(page: str, kind: str, name: str) -> int | None:
        listed = [(int(ref), label.lower()) for ref, element, label in _ELEMENT.findall(page)
                  if element.startswith(kind)]
        exact = [ref for ref, label in listed if label == name.lower()]
        partial = [ref for ref, label in listed if name.lower() in label]
        return (exact or partial or [None])[0]

    def _check(self, payload: dict) -> str:
        judged = self._judge(payload["step"], *_split_page(payload["evidence"]))
        if judged is None:
            return "I cannot judge this step"
        return json.dumps({"passed": judged[0], "reason": judged[1]})

    @staticmethod
    def _analyse(payload: dict) -> str:
        reproduced = payload["reproduction"]["outcome"] == "REPRODUCED"
        observed = payload["reproduction"]["checker"] or payload["original_execution"]["checker"]
        criterion = payload["acceptance_criteria"][0]
        return json.dumps({
            "title": f'{payload["requirement"]["title"]}: {observed}',
            "summary": (f'Following the scenario for {criterion["id"]}, the expected result did not appear: {observed}. '
                        + ("The same happened again in a clean session with new data." if reproduced
                           else "It did not happen again in a clean session.")),
            "classification": "PRODUCT_DEFECT" if reproduced else "ENVIRONMENT_OR_DATA",
            "confidence": "medium" if reproduced else "low",
            "reasoning": (f'The criterion says: "{criterion["text"]}" The scenario follows it and the page shows something '
                          "else." if reproduced else "A failure that does not reproduce points at timing, data or the "
                          "environment rather than at the product."),
            "questions": ["Does the scenario expect exactly what the acceptance criterion says?",
                          "Is this already a known issue or an intended change?"],
        })

    def _automate(self, payload: dict) -> str:
        weak = "weak-test" in self.inject and not payload["feedback"]
        vacuous = "vacuous-test" in self.inject and not payload["feedback"]
        unclean = "unclean-test" in self.inject and not payload["feedback"]
        tests: list[str] = []
        for scenario in payload["scenarios"]:
            number = scenario["tc"].split("-")[1]
            slug = re.sub(r"[^a-z0-9]+", "_", scenario["name"].lower()).strip("_")
            service = scenario.get("level", "ui") != "ui"
            body: list[str] = []
            for step in scenario["steps"]:
                if step["kind"] == "then" and weak:
                    continue
                if step["kind"] != "then":
                    code = self._action(step["action"])
                elif vacuous:  # true whatever the page shows or the service answers
                    code = "assert api.status is not None" if service else 'expect(page).to_have_url(re.compile(".*"))'
                else:
                    code = self._assertion(step["text"])
                body += [f'    # {step["keyword"]} {step["text"]}', f"    {code}"]
            # a test asks only for the fixtures it uses: an unused one is a clean code finding (C004)
            fixtures = [name for name in ("page", "base_url", "api", "db", "data", "fake")
                        if re.search(rf"\b{name}\b", "\n".join(line for line in body if not line.lstrip().startswith("#")))]
            if unclean and not service and not tests:  # what a hurried author leaves behind, in the first test
                fixtures = ["page", "base_url", "api", "db", "data", "fake"]
                body += ['    if page.locator("#debug").count():', "        print(page.url)"]
            tests += ["", "", f'@pytest.mark.tc("{scenario["tc"]}")', f'@pytest.mark.req("{scenario["requirement"]}")',
                      f'def test_tc_{number}_{slug}({", ".join(fixtures)}):', *(body or ["    pass"])]
        code = "\n".join(line for line in tests if not line.lstrip().startswith("#"))
        lines = ['"""Generated by automation-engineer from the checked manual execution."""']
        lines += ["import re", ""] if "re.compile(" in code else []
        lines += ["import pytest"]
        lines += ["from playwright.sync_api import expect"] if "expect(" in code else []
        return "\n".join(lines + tests)

    @staticmethod
    def _action(action: dict) -> str:
        if action["action"] == "set_field":
            return f'api.set_field({json.dumps(action["field"])}, {_expression(action["text"])})'
        if action["action"] == "request":
            return f'api.send({json.dumps(action["method"])}, {json.dumps(action["path"])})'
        if action["action"] == "navigate":
            return f'page.goto(f"{{base_url}}{action["path"]}")'
        kind, name = action["target"]["kind"], json.dumps(action["target"]["name"])
        if kind.startswith("input") or kind in ("textarea", "select"):
            locator = f"page.get_by_label({name}, exact=True)"
        else:
            locator = f'page.get_by_role("{"link" if kind == "a" else "button"}", name={name}, exact=True)'
        if action["action"] == "click":
            return f"{locator}.click()"
        return f"{locator}.fill({_expression(action['text'])})"

    def _assertion(self, step: str) -> str:
        kind, values = self._step(step)
        number = values.get("expected", "")
        number = number if number.isdigit() else json.dumps(number)
        if kind == "api_status":
            return f"assert api.status == {number}"
        if kind == "api_body":
            return f'assert api.field({json.dumps(values["field"])}) == {_expression(values["expected"])}'
        if kind == "db_rows":
            return (f'assert db.count({json.dumps(values["table"])}, {json.dumps(values["column"])}, '
                    f'{_expression(values["value"])}) == {number}')
        if kind == "not_see":
            return f"expect(page.get_by_text({_expression(values['expected'])}).first).not_to_be_visible()"
        if kind == "see":
            return f"expect(page.get_by_text({_expression(values['expected'])}).first).to_be_visible()"
        return f"expect(page).to_have_url(re.compile({json.dumps(re.escape(values['expected']))}))"
