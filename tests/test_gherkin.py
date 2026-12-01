"""The Gherkin parser and every rule of the design gate."""
import pytest
from conftest import FEATURE

from qa_audit.gherkin import GherkinError, lint, parse


def rules(text: str, spec) -> set[str]:
    return {finding["rule"] for finding in lint(parse(text), spec)}


def test_bundled_feature_parses_and_passes_the_gate(spec):
    feature = parse(FEATURE)
    assert [scenario.tc for scenario in feature.scenarios] == ["TC-001", "TC-002", "TC-003", "TC-004", "TC-005", "TC-006"]
    first = feature.scenarios[0].as_dict()
    assert (first["requirements"], first["criteria"]) == (["REQ-001"], ["AC-001-1"])
    assert [step["kind"] for step in first["steps"]] == ["given", "when", "when", "when", "then", "then"]
    assert lint(feature, spec) == []


@pytest.mark.parametrize("rule, old, new", [
    ("G002", "@TC-002 ", ""),  # no test case id
    ("G002", "@TC-002", "@TC-001"),  # duplicate id
    ("G003", "Login is rejected for a wrong password", "Registered user logs in with valid credentials"),
    ("G004", "@TC-003 @REQ-002", "@TC-003 @REQ-999"),  # unknown requirement
    ("G004", " @REQ-002 @AC-002-1", ""),  # no traceability tags
    ("G005", "@AC-002-1", "@AC-003-1"),  # criterion of another requirement
    ("G006", 'Then I should see "Cart: 1 item"', 'And I click the "Home" link'),  # no Then
    ("G008", 'Then I should see "Cart: 1 item"', "Then the cart is updated"),  # nothing checkable
    ("G009", "{{standard_password}}", "demo-password"),  # raw secret
    ("G010", "{{standard_username}}", "{{admin_username}}"),  # undefined placeholder
    ("G010", "{{fake.customer_phone}}", "{{fake.customer_cpf}}"),  # a generated field that is not in the catalog
    ("G011", "@AC-003-2", "@AC-003-1"),  # a criterion left uncovered
    ("G012", 'I type "{{fake.customer_email}}"', 'I type "maria.silva@gmail.com"'),  # hand-written personal data
    ("G012", 'I type "{{fake.customer_name}}" into', 'I type "{{fake.customer_email}}" into'),  # the wrong field's value
])
def test_each_rule_catches_its_violation(spec, rule, old, new):
    assert old in FEATURE
    assert rule in rules(FEATURE.replace(old, new), spec)


def test_steps_out_of_order_and_too_long_scenarios_are_rejected(spec):
    backwards = FEATURE.replace('    Then I should see "Cart: 1 item"',
                                '    Then I should see "Cart: 1 item"\n    When I click the "Home" link')
    assert "G006" in rules(backwards, spec)
    long = FEATURE.replace('    Then I should see "Cart: 1 item"',
                           "\n".join(['    And I click the "Add Wrist rest to cart" button'] * 12)
                           + '\n    Then I should see "Cart: 13 items"')
    assert "G007" in rules(long, spec)


def test_empty_feature_is_rejected(spec):
    assert rules("Feature: Nothing here\n", spec) >= {"G001", "G011"}


@pytest.mark.parametrize("text", [
    "Scenario: no feature\n  Given I am on the \"login\" page\n",
    "Feature: X\n  Scenario Outline: tables are not supported\n",
    "Feature: X\n  Scenario: a\n    And starts with And\n",
    "Feature: X\n  Scenario: a\n    Given a step\n      | with | a table |\n",
])
def test_unsupported_gherkin_is_an_error_not_silently_ignored(text):
    with pytest.raises(GherkinError):
        parse(text)
