"""A small Gherkin parser and the lint rules of the design gate.

Only the subset the pipeline can execute is accepted: Feature, tagged Scenarios and
Given/When/Then/And/But steps. Anything else is rejected instead of silently ignored.
"""
import re
from dataclasses import asdict, dataclass, field

from .skills import Vocabulary
from .spec import LEVELS, TECHNIQUES, Spec

KEYWORDS = ("Given", "When", "Then", "And", "But")
UNSUPPORTED = ("Background:", "Scenario Outline:", "Scenario Template:", "Examples:", "Rule:", "|", '"""', "```")
ORDER = {"given": 0, "when": 1, "then": 2}
MAX_STEPS = 12
TC_TAG = re.compile(r"^@(TC-\d{3})$")
QUOTED = re.compile(r'"([^"]+)"')
FIRST_PERSON = re.compile(r"\b(I|[Mm]y|[Mm]e|[Ww]e|[Oo]ur)\b")


class GherkinError(ValueError):
    pass


@dataclass
class Step:
    keyword: str  # as written: Given, When, Then, And, But
    kind: str  # given, when or then: And/But inherit from the step before
    text: str


@dataclass
class Scenario:
    name: str
    tags: list[str]
    steps: list[Step] = field(default_factory=list)

    def tagged(self, prefix: str) -> list[str]:
        return [tag[1:] for tag in self.tags if tag.startswith("@" + prefix)]

    @property
    def level(self) -> str:
        """The test level of the scenario: @api or @integration, otherwise ui."""
        return next((tag[1:] for tag in self.tags if tag[1:] in LEVELS), "ui")

    @property
    def tc(self) -> str:
        ids = self.tagged("TC-")
        return ids[0] if ids else ""

    def as_dict(self) -> dict:
        steps = [{"index": i, **asdict(step)} for i, step in enumerate(self.steps, 1)]
        return {"tc": self.tc, "name": self.name, "level": self.level, "tags": self.tags,
                "requirements": self.tagged("REQ-"),
                "criteria": self.tagged("AC-"), "steps": steps}


@dataclass
class Feature:
    name: str
    scenarios: list[Scenario]


def parse(text: str) -> Feature:
    name, scenarios, tags = "", [], []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        word = line.split(" ", 1)[0]
        if line.startswith(UNSUPPORTED):
            raise GherkinError(f"line {number}: unsupported Gherkin: {line[:60]!r}")
        elif line.startswith("@"):
            tags += line.split()
        elif line.startswith("Feature:"):
            name, tags = line[len("Feature:"):].strip(), []
        elif line.startswith("Scenario:"):
            scenarios.append(Scenario(line[len("Scenario:"):].strip(), tags))
            tags = []
        elif word in KEYWORDS:
            if not scenarios:
                raise GherkinError(f"line {number}: step outside a scenario")
            steps = scenarios[-1].steps
            if word in ("And", "But"):
                if not steps:
                    raise GherkinError(f"line {number}: {word} cannot be the first step")
                kind = steps[-1].kind
            else:
                kind = word.lower()
            steps.append(Step(word, kind, line[len(word):].strip()))
        elif name and not scenarios:
            continue  # free-text description under Feature:
        else:
            raise GherkinError(f"line {number}: unsupported Gherkin: {line[:60]!r}")
    if not name:
        raise GherkinError("no Feature: line")
    return Feature(name, scenarios)


def _inventory_names(inventory: dict[str, list[dict]]) -> dict[str, set[str]]:
    """What exists in the user interface, by the kind of thing a step can name."""
    names: dict[str, set[str]] = {"field": set(), "button": set(), "link": set()}
    for elements in inventory.values():
        for element in elements:
            kind = element["kind"]
            if kind == "a":
                names["link"].add(element["name"])
            elif kind == "button" or kind in ("input:submit", "input:button"):
                names["button"].add(element["name"])
            elif kind.startswith("input:") or kind in ("textarea", "select"):
                names["field"].add(element["name"])
    return names


def guardrail_findings(feature: Feature, guardrails) -> list[dict]:
    """Findings of the checks the QA added to the gate after a mistake it did not catch
    (knowledge/guardrails.yaml). The rule of each finding is the id of the guardrail."""
    findings = []
    for guardrail in guardrails:
        scope = set(guardrail.requirements)
        if guardrail.kind == "forbid":
            for scenario in feature.scenarios:
                if scope and not scope & set(scenario.tagged("REQ-")):
                    continue
                step = next((step for step in scenario.steps if guardrail.pattern.search(step.text)), None)
                if step:
                    findings.append({"rule": guardrail.id, "scenario": scenario.tc or scenario.name,
                                     "message": f'{guardrail.message} (step: "{step.text}")'})
        else:  # require: each requirement in scope needs a scenario with a step that matches
            for req_id in guardrail.requirements:
                scenarios = [scenario for scenario in feature.scenarios if req_id in scenario.tagged("REQ-")]
                if scenarios and not any(guardrail.pattern.search(step.text) for s in scenarios for step in s.steps):
                    findings.append({"rule": guardrail.id, "scenario": "-", "message": f"{req_id}: {guardrail.message}"})
    return findings


def lint(feature: Feature, spec: Spec, vocabulary: Vocabulary, inventory: dict[str, list[dict]] | None = None,
         tables: dict[str, list[str]] | None = None, guardrails=()) -> list[dict]:
    """Findings of the design gate. Each one is {rule, scenario, message}; none means approved.

    `inventory` is what the field scout found on each page ({page: [{kind, name}]}). When it is
    given, a step that names a field, button or link that exists nowhere is rejected.
    `tables` is the database schema it read ({table: [columns]}), used the same way for the
    database steps of integration scenarios.
    `guardrails` are the checks the QA approved into knowledge/guardrails.yaml.
    """
    findings: list[dict] = []

    def add(rule: str, scenario: str, message: str) -> None:
        findings.append({"rule": rule, "scenario": scenario, "message": message})

    if not feature.scenarios:
        add("G001", "-", "the feature has no scenarios")
    criteria = spec.criteria
    existing = _inventory_names(inventory) if inventory else None
    fields_by_label = spec.catalog.by_label()
    seen_tc: set[str] = set()
    seen_names: set[str] = set()
    covered: set[str] = set()
    typed: dict[str, list[tuple[str, str, bool]]] = {}  # requirement -> (field label, value, tagged @boundary)
    techniques_used: dict[str, set[str]] = {}  # requirement -> technique tags on its scenarios
    levels_used: dict[str, set[str]] = {}  # requirement -> test levels of its scenarios
    request_fields = spec.request_fields()
    for scenario in feature.scenarios:
        label = scenario.tc or scenario.name
        tcs = [tag for tag in scenario.tags if TC_TAG.match(tag)]
        if len(tcs) != 1 or len(scenario.tagged("TC-")) != 1:
            add("G002", label, "needs exactly one test case tag of the form @TC-001")
        elif scenario.tc in seen_tc:
            add("G002", label, f"test case id {scenario.tc} is used more than once")
        seen_tc.add(scenario.tc)
        if not scenario.name or scenario.name in seen_names:
            add("G003", label, "needs a name that is unique in the feature")
        seen_names.add(scenario.name)

        requirements = scenario.tagged("REQ-")
        for req_id in requirements:
            if spec.requirement(req_id) is None:
                add("G004", label, f"@{req_id} is not a requirement in the spec")
            techniques_used.setdefault(req_id, set()).update(tag[1:] for tag in scenario.tags if tag[1:] in TECHNIQUES)
            levels_used.setdefault(req_id, set()).add(scenario.level)
        if sum(tag[1:] in LEVELS for tag in scenario.tags) > 1:
            add("G018", label, f"has more than one test level tag; choose one of {['@' + level for level in LEVELS]}")
        acs = scenario.tagged("AC-")
        if not requirements or not acs:
            add("G004", label, "needs a @REQ- tag and at least one @AC- tag for traceability")
        for ac in acs:
            if ac not in criteria:
                add("G005", label, f"@{ac} is not an acceptance criterion in the spec")
            elif criteria[ac]["id"] not in requirements:
                add("G005", label, f"@{ac} belongs to {criteria[ac]['id']}, which is not tagged on the scenario")
            else:
                covered.add(ac)

        kinds = [step.kind for step in scenario.steps]
        if "when" not in kinds or "then" not in kinds:
            add("G006", label, "needs at least one When step and one Then step")
        if any(ORDER[a] > ORDER[b] for a, b in zip(kinds, kinds[1:], strict=False)):
            add("G006", label, "steps must go Given, then When, then Then, without going back")
        if len(scenario.steps) > MAX_STEPS:
            add("G007", label, f"has {len(scenario.steps)} steps; the limit is {MAX_STEPS}, split the scenario")
        for step in scenario.steps:
            if step.kind == "then" and not QUOTED.search(step.text):
                add("G008", label, f'Then step has no quoted expected value, so it cannot be checked: "{step.text}"')
            if FIRST_PERSON.search(QUOTED.sub('""', step.text)):
                add("G013", label, f'write steps in the third person, about the user ("the user ..."), never "I ...": '
                                   f'"{step.text}"')
            for name in spec.leaked_secrets(step.text):
                add("G009", label, "a step contains a secret value; use the {{" + name + "}} placeholder instead")
            for name in spec.placeholders(step.text):
                if not spec.known(name):
                    add("G010", label, "placeholder {{" + name + "}} is not defined in the test data or the field catalog")

            matched = vocabulary.match(step.text)
            wanted = "assertion" if step.kind == "then" else "action"
            if matched is None or matched[0].role != wanted:
                allowed = "; ".join(p.sentence for p in vocabulary.patterns if p.role == wanted)
                add("G014", label, f'"{step.text}" is not a sentence of the step vocabulary for a '
                                   f'{step.kind.capitalize()} step. Use one of: {allowed}')
                continue
            pattern, values = matched
            if scenario.level not in pattern.levels:
                allowed = "; ".join(p.sentence for p in vocabulary.patterns if p.role == wanted and scenario.level in p.levels)
                add("G018", label, f'"{step.text}" is a step of the {" / ".join(pattern.levels)} level, and this is a '
                                   f"{scenario.level} scenario. At this level use: {allowed}")
                continue
            if pattern.id == "api_send":
                if spec.endpoint(values["method"], values["endpoint"]) is None:
                    known = sorted(f'{e["method"]} {e["path"]}' for e in spec.endpoints)
                    add("G020", label, f'{values["method"]} {values["endpoint"]} is not in the API contract of the spec; '
                                       f"the endpoints are {known}")
            if pattern.id == "api_field":
                if values["field"] not in request_fields:
                    add("G020", label, f'no endpoint of the API contract has a request field "{values["field"]}"; '
                                       f"the fields are {sorted(request_fields)}")
                generated = request_fields.get(values["field"])
                if generated and "@negative" not in scenario.tags and values["text"] != "{{fake." + generated + "}}":
                    add("G012", label, f'"{values["field"]}" is a generated field: send ' + "{{fake." + generated + "}}"
                        + " instead of a value written by hand (only a @negative scenario may send an invalid one)")
                for req_id in requirements:
                    typed.setdefault(req_id, []).append((values["field"], values["text"], "@boundary" in scenario.tags))
            if pattern.id == "db_rows" and tables is not None:
                if values["table"] not in tables:
                    add("G020", label, f'there is no table "{values["table"]}" in the database; the tables are {sorted(tables)}')
                elif values["column"] not in tables[values["table"]]:
                    add("G020", label, f'table "{values["table"]}" has no column "{values["column"]}"; '
                                       f'its columns are {tables[values["table"]]}')
            if pattern.id == "type":
                fields = fields_by_label.get(values["label"].lower(), [])
                if fields and values["text"] not in ["{{fake." + name + "}}" for name in fields]:
                    add("G012", label, f'"{values["label"]}" is a generated field: type ' + "{{fake." + fields[0] + "}}"
                        + " instead of a value written by hand")
                for req_id in requirements:
                    typed.setdefault(req_id, []).append((values["label"], values["text"], "@boundary" in scenario.tags))
            if pattern.id == "open_page" and values["page"] not in spec.pages:
                add("G015", label, f'there is no page called "{values["page"]}"; the pages are {sorted(spec.pages)}')
            thing = {"type": ("field", "label"), "click_button": ("button", "name"), "click_link": ("link", "name")}
            if existing is not None and pattern.id in thing:
                kind, slot = thing[pattern.id]
                if values[slot] not in existing[kind]:
                    add("G015", label, f'no {kind} called "{values[slot]}" exists on any page; '
                                       f"the {kind}s are {sorted(existing[kind])}")

    for ac in sorted(set(criteria) - covered):
        add("G011", "-", f"acceptance criterion {ac} of {criteria[ac]['id']} is not covered by any scenario")
    for requirement in spec.requirements:
        req_id = requirement["id"]
        for boundary in requirement.get("boundaries", []):
            at_limit = {value for field, value, tagged in typed.get(req_id, [])
                        if tagged and field.lower() == boundary["field"].lower()}
            for position in ("below", "value", "above"):
                if str(boundary[position]) not in at_limit:
                    add("G016", "-", f'{req_id} declares a boundary at {boundary["value"]} on "{boundary["field"]}": no '
                                     f'@boundary scenario types {boundary[position]} ({position.replace("value", "at")} the limit)')
        for technique in requirement.get("techniques", []):
            if technique not in techniques_used.get(req_id, set()):
                add("G017", "-", f"{req_id} requires the {technique} technique: no scenario for it is tagged @{technique}")
        for level in requirement.get("levels", ["ui"]):
            if level not in levels_used.get(req_id, set()):
                tag = "no level tag" if level == "ui" else f"@{level}"
                add("G019", "-", f"{req_id} must be tested at the {level} level: none of its scenarios is one ({tag})")
        if requirement["risk"] == "high" and req_id in levels_used and not techniques_used.get(req_id):
            add("G021", "-", f"{req_id} is high risk and only its happy path is tested: add a scenario tagged with "
                             f"a technique ({', '.join('@' + technique for technique in TECHNIQUES)})")
    return findings + guardrail_findings(feature, guardrails)
