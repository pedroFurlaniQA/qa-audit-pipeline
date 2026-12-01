"""A scripted stand-in for the model, so the whole pipeline runs without an API key.

It plays the four LLM agents with fixed rules: the designer returns a prepared feature file,
the executor and the checker understand the step phrasing the designer is asked to use, and
the engineer turns recorded actions into Playwright code. Everything around it (gates, browser,
evidence, audit trail, pytest runs) is the real thing. It proves the process works, not that a
model does the job well.

`inject` makes one agent misbehave once, to show the control that catches it:
- missing-coverage: the designer leaves an acceptance criterion without a scenario
- false-pass: the executor reports every expected result as passed
- weak-test: the engineer writes tests without assertions
"""
import json
import re

INJECTIONS = ("missing-coverage", "false-pass", "weak-test")

_ON_PAGE = re.compile(r'the user is on the "(.+?)" page')
_TYPE = re.compile(r'the user types "(.*?)" into the "(.+?)" field')
_CLICK = re.compile(r'the user clicks (?:on )?the "(.+?)"')
_NOT_SEE = re.compile(r'the user should not see "(.+?)"')
_SEE = re.compile(r'the user should see "(.+?)"')
_URL = re.compile(r'the URL should contain "(.+?)"')
_ELEMENT = re.compile(r'^\[(\d+)\] \S+ "(.*?)"', re.MULTILINE)
_PLACEHOLDER = re.compile(r"\{\{([\w.]+)\}\}")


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


def _judge(step: str, url: str, text: str) -> tuple[bool, str] | None:
    """Evaluate a Then step against a URL and the visible text. None if the phrasing is unknown."""
    if match := _NOT_SEE.search(step):
        absent = match.group(1) not in text
        return absent, f'"{match.group(1)}" is {"not " if absent else ""}on the page'
    if match := _SEE.search(step):
        expected = match.group(1)
        if expected in text:
            return True, f'"{expected}" is on the page'
        label = expected.split(":")[0] + ":"  # report what the page shows for the same label, if anything
        shown = next((line.strip() for line in text.splitlines() if line.strip().startswith(label)), None)
        return False, f'"{expected}" is not on the page' + (f'; it shows "{shown}"' if shown else "")
    if match := _URL.search(step):
        present = match.group(1) in url
        return present, f'the URL is {url}'
    return None


def _split_page(page: str) -> tuple[str, str]:
    url = page.splitlines()[0].removeprefix("URL: ") if page else ""
    return url, page.split("Page text:", 1)[-1]


class OfflineLLM:
    def __init__(self, feature_text: str, inject: tuple[str, ...] = ()):
        unknown = set(inject) - set(INJECTIONS)
        if unknown:
            raise ValueError(f"unknown injection {sorted(unknown)}; choose from {INJECTIONS}")
        self.feature_text = feature_text
        self.inject = set(inject)

    def __call__(self, messages: list[dict], *, model: str, agent: str, timeout: float | None = None) -> str:
        payload = json.loads(messages[1]["content"])
        return {"test-designer": self._design, "manual-executor": self._execute,
                "execution-checker": self._check, "automation-engineer": self._automate,
                "bug-analyst": self._analyse}[agent](payload)

    def _design(self, payload: dict) -> str:
        if "missing-coverage" in self.inject and not payload["feedback"]:
            return self.feature_text[: self.feature_text.rfind("\n  @TC-")]  # drop the last scenario
        return self.feature_text

    def _execute(self, payload: dict) -> str:
        step, page = payload["step"], payload["page"]
        if match := _ON_PAGE.search(step):
            return json.dumps({"action": "navigate", "page": match.group(1)})
        if match := _TYPE.search(step):
            return json.dumps({"action": "type", "ref": self._ref(page, match.group(2)), "text": match.group(1)})
        if match := _CLICK.search(step):
            return json.dumps({"action": "click", "ref": self._ref(page, match.group(1))})
        judged = _judge(step, *_split_page(page))
        if judged is None:
            return f"I do not know how to perform this step: {step}"
        passed, observed = judged
        if "false-pass" in self.inject:
            passed, observed = True, "the page shows the expected result"
        return json.dumps({"action": "verdict", "passed": passed, "observed": observed})

    @staticmethod
    def _ref(page: str, name: str) -> int | None:
        listed = [(int(ref), label.lower()) for ref, label in _ELEMENT.findall(page)]
        exact = [ref for ref, label in listed if label == name.lower()]
        partial = [ref for ref, label in listed if name.lower() in label]
        return (exact or partial or [None])[0]

    def _check(self, payload: dict) -> str:
        judged = _judge(payload["step"], *_split_page(payload["evidence"]))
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
        lines = ['"""Generated by automation-engineer from the checked manual execution."""', "import re", "",
                 "import pytest", "from playwright.sync_api import expect"]
        for scenario in payload["scenarios"]:
            number = scenario["tc"].split("-")[1]
            slug = re.sub(r"[^a-z0-9]+", "_", scenario["name"].lower()).strip("_")
            lines += ["", "", f'@pytest.mark.tc("{scenario["tc"]}")', f'@pytest.mark.req("{scenario["requirement"]}")',
                      f"def test_tc_{number}_{slug}(page, base_url, data, fake):"]
            for step in scenario["steps"]:
                code = self._assertion(step["text"]) if step["kind"] == "then" else self._action(step["action"])
                if step["kind"] == "then" and weak:
                    continue
                lines += [f'    # {step["keyword"]} {step["text"]}', f"    {code}"]
        return "\n".join(lines)

    @staticmethod
    def _action(action: dict) -> str:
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

    @staticmethod
    def _assertion(step: str) -> str:
        if match := _NOT_SEE.search(step):
            return f"expect(page.get_by_text({_expression(match.group(1))}).first).not_to_be_visible()"
        if match := _SEE.search(step):
            return f"expect(page.get_by_text({_expression(match.group(1))}).first).to_be_visible()"
        match = _URL.search(step)
        return f"expect(page).to_have_url(re.compile({json.dumps(re.escape(match.group(1)))}))"
