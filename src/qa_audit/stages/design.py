"""Stage 1: the test designer writes Gherkin; the design gate lints it and checks coverage."""
from ..context import Context, StageBlocked
from ..gherkin import GherkinError, lint, parse
from ..llm import strip_fences
from ..spec import Spec


def _feature_text(raw: str) -> str:
    text = strip_fences(raw)
    if "Feature:" not in text:
        raise ValueError("the reply has no Feature: line")
    return text


def requirement_query(requirement: dict) -> str:
    """What a requirement is about, in the words the knowledge base is searched with."""
    parts = [requirement["title"], *(ac["text"] for ac in requirement["acceptance_criteria"]),
             f'risk {requirement["risk"]}', *(f"{technique} technique" for technique in requirement.get("techniques", [])),
             *(f"{level} test level" for level in requirement.get("levels", ["ui"]))]
    if requirement.get("boundaries"):
        parts.append("boundary limit threshold")
    return " ".join(parts)


def build_payload(spec: Spec, inventory: dict, feedback: list[dict], standards: list[dict] | None = None) -> dict:
    """Everything the designer is given: what to test, what exists in the system, which rules of the
    knowledge base apply, and what the gate said last time."""
    return {
        "standards": standards or [],
        "api_contract": list(spec.endpoints),
        "feature": spec.feature,
        "pages": sorted(spec.pages),
        "requirements": list(spec.requirements),
        "test_data_placeholders": ["{{" + name + "}}" for name in sorted(spec.testdata)],
        "generated_fields": [{"placeholder": "{{fake." + name + "}}", "page": rule["page"], "label": rule["label"]}
                             for name, rule in spec.catalog.fields.items()],
        "ui_inventory": inventory,
        "feedback": feedback,
    }


def make_designer(ctx: Context):
    def test_designer(state: dict) -> dict:
        round_ = state.get("design_round", 0) + 1
        found: dict[str, dict] = {}
        for requirement in ctx.spec.requirements:  # retrieved per requirement, so each one gets what fits it
            for item in ctx.standards("test-designer", requirement_query(requirement)):
                found.setdefault(item["id"], item | {"retrieved_for": requirement["id"]})
        learned = {kind: [item for item in found.values() if item.get("kind") == kind] for kind in ("example", "pitfall")}
        payload = build_payload(ctx.spec, state.get("ui_inventory", {}), state.get("design_findings", []),
                                [item for item in found.values() if "kind" not in item])
        # what earlier runs taught, approved by the QA: patterns to follow and mistakes not to repeat
        payload["approved_examples"], payload["known_pitfalls"] = learned["example"], learned["pitfall"]
        payload["database_tables"] = state.get("db_schema") or {}
        text = ctx.ask("test-designer", payload, _feature_text)
        ctx.store.write("test-designer", f"01-design/round-{round_}/feature.feature", text + "\n")
        return {"feature_text": text, "design_round": round_}

    return test_designer


def make_design_gate(ctx: Context):
    def design_gate(state: dict) -> dict:
        round_ = state["design_round"]
        scenarios: list[dict] = []
        try:
            feature = parse(state["feature_text"])
            findings = lint(feature, ctx.spec, ctx.skills.vocabulary, state.get("ui_inventory"),
                            state.get("db_schema"), ctx.knowledge.guardrails if ctx.knowledge else ())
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
