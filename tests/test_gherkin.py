"""The Gherkin parser and every rule of the design gate."""
import pytest
from conftest import FEATURE

from qa_audit.gherkin import GherkinError, lint, parse


def rules(text: str, spec, skills, inventory=None) -> set[str]:
    return {finding["rule"] for finding in lint(parse(text), spec, skills.vocabulary, inventory)}


def test_bundled_feature_parses_and_passes_the_gate(spec, skills):
    feature = parse(FEATURE)
    assert [scenario.tc for scenario in feature.scenarios] == [f"TC-{n:03d}" for n in range(1, 11)]
    assert [scenario.level for scenario in feature.scenarios][6:] == ["ui", "api", "api", "integration"]
    first = feature.scenarios[0].as_dict()
    assert (first["requirements"], first["criteria"]) == (["REQ-001"], ["AC-001-1"])
    assert [step["kind"] for step in first["steps"]] == ["given", "when", "when", "when", "then", "then"]
    assert lint(feature, spec, skills.vocabulary) == []


@pytest.mark.parametrize("rule, old, new", [
    ("G002", "@TC-002 ", ""),  # no test case id
    ("G002", "@TC-002", "@TC-001"),  # duplicate id
    ("G003", "Login is rejected for a wrong password", "Registered user logs in with valid credentials"),
    ("G004", "@TC-003 @REQ-002", "@TC-003 @REQ-999"),  # unknown requirement
    ("G004", " @REQ-002 @AC-002-1", ""),  # no traceability tags
    ("G005", "@AC-002-1", "@AC-003-1"),  # criterion of another requirement
    ("G006", 'Then the user should see "Cart: 1 item"', 'And the user clicks the "Home" link'),  # no Then
    ("G008", 'Then the user should see "Cart: 1 item"', "Then the cart is updated"),  # nothing checkable
    ("G009", "{{standard_password}}", "demo-password"),  # raw secret
    ("G010", "{{standard_username}}", "{{admin_username}}"),  # undefined placeholder
    ("G010", "{{fake.customer_phone}}", "{{fake.customer_cpf}}"),  # a generated field that is not in the catalog
    ("G011", "@AC-003-2", "@AC-003-1"),  # a criterion left uncovered
    ("G013", 'When the user clicks the "Add Mechanical keyboard to cart" button',
     'When I click the "Add Mechanical keyboard to cart" button'),  # first person
    ("G013", 'Then the user should see "Cart: 1 item"', 'Then my cart should show "Cart: 1 item"'),
    ("G014", 'And the user clicks the "Log in" button', 'And the user presses the "Log in" button'),  # not in the vocabulary
    ("G014", 'When the user clicks the "Add Mechanical keyboard to cart" button',
     'When the user adds the keyboard and opens the cart'),  # two actions, free text
    ("G014", 'And the URL should contain "login.html"', 'And the user clicks the "Home" link'),  # an action in a Then
    ("G015", 'Given the user is on the "products" page', 'Given the user is on the "catalogue" page'),  # no such page
    ("G016", '"100.01"', '"250.00"'),  # the value just above the limit is not tested
    ("G016", "@TC-005 @REQ-003 @AC-003-2 @boundary", "@TC-005 @REQ-003 @AC-003-2"),  # typed, but not as a boundary test
    ("G017", " @negative", ""),  # the requirement demands a negative scenario
    ("G018", "@AC-005-1 @api", "@AC-005-1 @api @integration"),  # two test levels on one scenario
    ("G018", "@AC-005-1 @api", "@AC-005-1"),  # API steps in a scenario that is at the UI level
    ("G018", "@AC-005-2 @api @negative", "@AC-005-2 @api @negative\n  Scenario: Mixed\n    Given the user is on the \"login\" page"),
    ("G019", " @integration", ""),  # the requirement must be tested at the integration level, and no scenario is
    ("G020", 'request to "/api/customers"', 'request to "/api/clients"'),  # an endpoint that is not in the contract
    ("G020", 'the request field "phone" to ""', 'the request field "mobile" to ""'),  # a request field nobody declared
    ("G012", 'the request field "email" to "{{fake.customer_email}}"', 'the request field "email" to "ana@gmail.com"'),
    ("G021", "@AC-005-2 @api @negative", "@AC-005-2 @api"),  # a high-risk requirement left with its happy path only
    ("G012", 'the user types "{{fake.customer_email}}"', 'the user types "maria.silva@gmail.com"'),  # hand-written personal data
    ("G012", 'the user types "{{fake.customer_name}}" into', 'the user types "{{fake.customer_email}}" into'),  # the wrong field's value
])
def test_each_rule_catches_its_violation(spec, skills, rule, old, new):
    assert old in FEATURE
    assert rule in rules(FEATURE.replace(old, new), spec, skills)


def test_steps_may_only_name_elements_that_exist_in_the_ui(spec, skills):
    inventory = {"login": [{"kind": "input:text", "name": "Username"}, {"kind": "input:password", "name": "Password"},
                           {"kind": "button", "name": "Sign in"}, {"kind": "a", "name": "Home"}]}
    findings = [f for f in lint(parse(FEATURE), spec, skills.vocabulary, inventory) if f["rule"] == "G015"]
    messages = " ".join(finding["message"] for finding in findings)
    assert 'no button called "Log in"' in messages  # the designer guessed a name the UI does not have
    assert 'no field called "Order subtotal"' in messages and 'no field called "Username"' not in messages


def test_steps_out_of_order_and_too_long_scenarios_are_rejected(spec, skills):
    backwards = FEATURE.replace('    Then the user should see "Cart: 1 item"',
                                '    Then the user should see "Cart: 1 item"\n    When the user clicks the "Home" link')
    assert "G006" in rules(backwards, spec, skills)
    long = FEATURE.replace('    Then the user should see "Cart: 1 item"',
                           "\n".join(['    And the user clicks the "Add Wrist rest to cart" button'] * 12)
                           + '\n    Then the user should see "Cart: 13 items"')
    assert "G007" in rules(long, spec, skills)


def test_first_person_words_inside_a_quoted_value_are_allowed(spec, skills):
    quoted = FEATURE.replace('Then the user should see "Cart: 1 item"', 'Then the user should see "I love my cart"')
    assert "G013" not in rules(quoted, spec, skills)


def test_empty_feature_is_rejected(spec, skills):
    assert rules("Feature: Nothing here\n", spec, skills) >= {"G001", "G011", "G016", "G017"}


@pytest.mark.parametrize("text", [
    "Scenario: no feature\n  Given the user is on the \"login\" page\n",
    "Feature: X\n  Scenario Outline: tables are not supported\n",
    "Feature: X\n  Scenario: a\n    And starts with And\n",
    "Feature: X\n  Scenario: a\n    Given a step\n      | with | a table |\n",
])
def test_unsupported_gherkin_is_an_error_not_silently_ignored(text):
    with pytest.raises(GherkinError):
        parse(text)


def test_database_steps_may_only_name_tables_and_columns_that_exist(spec, skills):
    def findings(tables):
        return [f for f in lint(parse(FEATURE), spec, skills.vocabulary, tables=tables) if f["rule"] == "G020"]

    assert findings({"customers": ["id", "email"], "email_outbox": ["id", "recipient"]}) == []
    assert 'no table "email_outbox"' in findings({"customers": ["id", "email"]})[0]["message"]
    assert 'no column "recipient"' in findings({"customers": ["id", "email"], "email_outbox": ["id", "to"]})[0]["message"]


def test_only_a_negative_scenario_may_send_an_invalid_value_to_a_generated_field(spec, skills):
    assert "G012" not in rules(FEATURE, spec, skills)  # TC-009 sends an empty phone and is tagged @negative
    untagged = FEATURE.replace("@AC-005-2 @api @negative", "@AC-005-2 @api")
    assert "G012" in rules(untagged, spec, skills)
