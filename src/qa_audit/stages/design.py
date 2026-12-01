"""Stage 1: the test designer writes Gherkin; the design gate lints it and checks coverage."""
from ..context import Context, StageBlocked
from ..gherkin import GherkinError, lint, parse
from ..llm import strip_fences

SYSTEM = """You are a senior QA analyst. Write one Gherkin feature file that tests the requirements you are given.

Rules, all of them enforced by an automatic gate:
- Use only: Feature, Scenario, Given, When, Then, And, But. No Background, Scenario Outline, tables or doc strings.
- Before each Scenario put one tag line: a unique test case id (@TC-001, @TC-002, ...), the requirement (@REQ-...)
  and every acceptance criterion the scenario verifies (@AC-...). Every acceptance criterion must be covered.
- Write every step in the third person, describing what the user does and sees: "the user ...". Never "I", "my" or "we".
- One behaviour per scenario. Steps go Given, When, Then, without going back. At most 12 steps.
- Every Given and When step is exactly one user action, in one of these forms:
    the user is on the "<page name>" page
    the user types "<text>" into the "<field label>" field
    the user clicks the "<visible name>" button        (or link)
- Every Then step is one observable result with the expected value in double quotes, in one of these forms:
    the user should see "<text>"        the user should not see "<text>"        the URL should contain "<text>"
- Never write a test-data value. Use its placeholder, such as {{standard_password}}, exactly as listed.
- Never invent personal data (names, emails, phones, documents) and never use real data. When a step types into
  a field listed under "generated_fields", type its placeholder, such as {{fake.customer_email}}. To assert a
  generated value later, repeat the same placeholder inside the quoted text of the Then step.
- Design from the requirements, not from the implementation: include boundary values the criteria imply.

If "feedback" is not empty, it lists the gate's findings on your previous version: fix every one.
Reply with the feature file only."""


def _feature_text(raw: str) -> str:
    text = strip_fences(raw)
    if "Feature:" not in text:
        raise ValueError("the reply has no Feature: line")
    return text


def make_designer(ctx: Context):
    def test_designer(state: dict) -> dict:
        round_ = state.get("design_round", 0) + 1
        payload = {
            "feature": ctx.spec.feature,
            "pages": sorted(ctx.spec.pages),
            "requirements": list(ctx.spec.requirements),
            "test_data_placeholders": ["{{" + name + "}}" for name in sorted(ctx.spec.testdata)],
            "generated_fields": [{"placeholder": "{{fake." + name + "}}", "page": rule["page"], "label": rule["label"]}
                                 for name, rule in ctx.spec.catalog.fields.items()],
            "feedback": state.get("design_findings", []),
        }
        text = ctx.ask("test-designer", SYSTEM, payload, _feature_text)
        ctx.store.write("test-designer", f"01-design/round-{round_}/feature.feature", text + "\n")
        return {"feature_text": text, "design_round": round_}

    return test_designer


def make_design_gate(ctx: Context):
    def design_gate(state: dict) -> dict:
        round_ = state["design_round"]
        scenarios: list[dict] = []
        try:
            feature = parse(state["feature_text"])
            findings = lint(feature, ctx.spec)
            scenarios = [scenario.as_dict() for scenario in feature.scenarios]
        except GherkinError as exc:
            findings = [{"rule": "G000", "scenario": "-", "message": str(exc)}]
        verdict = "REJECTED" if findings else "APPROVED"
        ctx.store.write_json("design-gate", f"01-design/round-{round_}/review.json",
                             {"round": round_, "verdict": verdict, "scenarios": len(scenarios), "findings": findings})
        ctx.audit.record("design-gate", "gate.design", round=round_, verdict=verdict,
                         rules=sorted({finding["rule"] for finding in findings}))
        if findings and round_ >= ctx.settings.max_design_rounds:
            raise StageBlocked("design-gate", f"the Gherkin still has {len(findings)} findings after {round_} rounds")
        return {"design_findings": findings, "scenarios": [] if findings else scenarios}

    return design_gate
