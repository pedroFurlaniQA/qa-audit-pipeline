"""The knowledge base: rule cards with sources, deterministic retrieval, and its own evaluation."""
import shutil

import pytest
import yaml
from conftest import FEATURE, ROOT

from qa_audit.gherkin import lint, parse
from qa_audit.knowledge import (
    DEFAULT_KNOWLEDGE_DIR,
    HashingEmbedder,
    KnowledgeError,
    evaluate,
    load_knowledge,
    parse_guardrail,
    tokens,
)
from qa_audit.learning import LearningRefused, decide, pending, verify_ledger
from qa_audit.rules import ALL_RULES, CODE_RULES, DESIGN_RULES


@pytest.fixture(scope="module")
def knowledge():
    return load_knowledge()


def ids(knowledge, agent, query, k=3):
    return [card.id for card, _ in knowledge.retrieve(agent, query, k)]


def test_bundled_cards_cite_a_source_and_only_real_gate_rules(knowledge):
    cards = knowledge.of_kind("card")
    assert len(cards) >= 35
    assert {card.source for card in cards} <= set(knowledge.sources)
    # the three families the QA asked for are all there: ISTQB, ISO and clean code
    assert {"ISTQB-CTFL", "ISTQB-TAE", "ISO-29119-3", "ISO-29119-4", "ISO-25010", "CLEAN-CODE"} <= {card.source for card in cards}
    assert all(card.section and card.when and card.rule and card.how for card in cards)
    assert {rule for card in cards for rule in card.enforced_by} <= set(ALL_RULES)
    # every clean code rule of the verifier and every rule about test levels is backed by a card
    assert {"C001", "C002", "C003", "C004", "C005", "C006", "G016", "G018", "G019", "G021"} <= set(knowledge.enforcement())
    record = knowledge.record()
    assert record["knowledge_cards"] == len(cards) and len(record["knowledge_sha256"]) == 64
    assert record["knowledge_unreviewed"] == len(cards)  # nobody has signed the bundled cards: the record says so


def test_the_rule_catalog_has_one_description_per_rule():
    assert not set(DESIGN_RULES) & set(CODE_RULES)
    assert [rule for rule in DESIGN_RULES if not rule.startswith("G")] == []
    assert all(description for description in ALL_RULES.values())


def test_retrieval_gives_each_agent_the_cards_that_fit_its_task(knowledge):
    assert ids(knowledge, "test-designer", "free shipping threshold, boundary technique")[0] == "KB-CTFL-BOUNDARY"
    assert "KB-CTFL-DEFECT-REPORT" in ids(knowledge, "bug-analyst", "defect report expected actual steps to reproduce")
    assert "KB-TAE-API" in ids(knowledge, "automation-engineer", "automated api test, response status")
    # a card is only given to the agents it was written for
    assert "KB-CTFL-BOUNDARY" not in ids(knowledge, "automation-engineer", "boundary limit threshold", k=10)
    assert ids(knowledge, "manual-executor", "boundary limit threshold defect report clean code", k=10) == []
    # nothing in common with any card: no rule is better than a wrong rule
    assert ids(knowledge, "test-designer", "zzz qqq xyzzy") == []
    # the same task always retrieves the same cards, in the same order
    query = "Client systems can register a customer through the API, api test level, risk high"
    assert ids(knowledge, "test-designer", query) == ids(knowledge, "test-designer", query)


def test_tokens_fold_plurals_and_drop_stopwords():
    assert tokens("The boundaries of the fields") == ["boundary", "field"]


def test_retrieval_quality_is_measured_and_meets_its_threshold(knowledge):
    report = evaluate(knowledge, ROOT / "evals" / "knowledge.yaml")
    assert report["ok"] and report["cases"] >= 15, report["failures"]


def knowledge_copy(tmp_path):
    target = tmp_path / "knowledge"
    shutil.copytree(DEFAULT_KNOWLEDGE_DIR, target, ignore=shutil.ignore_patterns("local"))
    return target


def edit_first_card(directory, **changes):
    path = directory / "rules" / "clean-code.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["rules"][0].update(changes)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.mark.parametrize("changes, message", [
    ({"source": "WIKIPEDIA"}, "not in sources.yaml"),
    ({"enforced_by": ["Z999"]}, "not rules of any gate"),
    ({"agents": ["pr-builder"]}, "the LLM agents are"),
    ({"section": ""}, "is missing"),
    ({"id": "KB-CC-SMALL"}, "defined twice"),
])
def test_a_card_without_a_real_source_or_a_real_rule_is_rejected(tmp_path, changes, message):
    directory = knowledge_copy(tmp_path)
    edit_first_card(directory, **changes)
    with pytest.raises(KnowledgeError, match=message):
        load_knowledge(directory)


def test_the_qa_can_add_licensed_documents_as_local_passages(tmp_path):
    directory = knowledge_copy(tmp_path)
    (directory / "local").mkdir()
    (directory / "local" / "team-test-policy.md").write_text(
        "# Test policy\n\n## Payment flows\n\n"
        "Every payment flow is tested with a declined card and with an expired card before release, "
        "and the refund path is tested at the API level because the screen hides the ledger entries.\n\n"
        "## Naming\n\nShort.\n", encoding="utf-8")
    knowledge = load_knowledge(directory)
    bundled = load_knowledge().record()["knowledge_passages"]  # the product documentation that ships with the repo
    assert knowledge.record()["knowledge_passages"] == bundled + 1  # the two-word paragraph is not a passage
    hits = knowledge.retrieve("test-designer", "refund of a payment with a declined card", k=2)
    passage = next(card for card, _ in hits if card.passage and card.source == "team-test-policy.md")
    assert (passage.id, passage.source, passage.section) == ("DOC-team-test-policy-001", "team-test-policy.md", "Payment flows")
    assert passage.for_agent()["text"].startswith("Every payment flow") and "rule" not in passage.for_agent()
    assert knowledge.sha256 != load_knowledge().sha256  # a different knowledge base is a different record


# --- embeddings and hybrid retrieval ---

def cosine(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_the_built_in_embedder_is_deterministic_and_brings_forms_of_a_word_together():
    embedder = HashingEmbedder()
    refund, refunded, login = embedder.embed(["refund of a payment", "refunded payments", "login with a password"])
    assert embedder.embed(["refund of a payment"])[0] == refund  # no model, no randomness
    assert abs(cosine(refund, refund) - 1) < 1e-9
    assert cosine(refund, refunded) > 0.5 > cosine(refund, login)


def test_an_item_is_found_by_similarity_when_it_shares_no_exact_word_with_the_task(tmp_path):
    directory = knowledge_copy(tmp_path)
    (directory / "product").mkdir(exist_ok=True)
    (directory / "product" / "refunds.md").write_text(
        "## Refunding\n\nA refunded payment goes back to the original card within five days, and a partial refunding "
        "is allowed only once per order.\n", encoding="utf-8")
    knowledge = load_knowledge(directory)
    hits = {card.id: score for card, score in knowledge.retrieve("test-designer", "refunds", k=0)}
    assert "DOC-refunds-001" in hits  # the task says "refunds"; the document only says "refunding" and "refunded"
    (directory / "config.yaml").write_text("retrieval: {semantic_weight: 0.0, lexical_weight: 1.0, min_similarity: 2}\n",
                                           encoding="utf-8")
    lexical_only = [card.id for card, _ in load_knowledge(directory).retrieve("test-designer", "refunds", k=0)]
    assert "DOC-refunds-001" not in lexical_only  # without the embedding the document is not found


def test_the_product_documentation_is_retrieved_for_the_designer_and_not_for_the_engineer(knowledge):
    query = "Client systems can register a customer through the API"
    found = [card for card, _ in knowledge.retrieve("test-designer", query)]
    assert any(card.passage and card.section == "Customer registration and the welcome email" for card in found)
    assert not any(card.passage for card, _ in knowledge.retrieve("automation-engineer", query))


@pytest.mark.parametrize("text, message", [
    ("retrieval: {embedder: magic}\n", "unknown embedder"),
    ("retrieval: {embedder: provider}\n", "needs a model"),
    ("retrieval: {top_secret: 1}\n", "unknown retrieval settings"),
])
def test_a_wrong_retrieval_configuration_is_rejected(tmp_path, text, message):
    directory = knowledge_copy(tmp_path)
    (directory / "config.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(KnowledgeError, match=message):
        load_knowledge(directory)


# --- what earlier runs taught: examples, pitfalls, feedback and guardrails ---

EXAMPLE = {"id": "EX-001", "requirement": "Refunds are limited to the amount paid", "level": "api", "techniques": ["boundary"],
           "criteria": "A refund above the amount paid is refused with status 422.",
           "scenario": '  @TC-031 @REQ-012 @AC-012-2 @api @boundary\n  Scenario: A refund above the amount paid is refused\n'
                       '    When the client sends a "POST" request to "/api/refunds"\n    Then the response status should be "422"',
           "source": "20261201-000000-abcd, TC-031", "approved_by": "Bia Ramos"}
PITFALL = {"id": "PF-001", "when": 'Designing scenarios for a requirement like "Refunds are limited to the amount paid".',
           "mistake": "The scenario expected the refund above the amount to be accepted.",
           "instead": "A refund above the amount paid is refused: expect 422.", "keywords": ["refund", "amount"],
           "sample": '  Scenario: x\n    When the client sends a "POST" request to "/api/refunds"\n    Then the response status should be "200"',
           "source": "20261201-000000-abcd, BUG-002", "approved_by": "Bia Ramos"}


def learned(tmp_path, **files):
    directory = knowledge_copy(tmp_path)
    for name, data in files.items():
        (directory / f"{name}.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return directory


def test_approved_examples_and_pitfalls_are_given_to_the_designer_for_a_similar_requirement(tmp_path):
    knowledge = load_knowledge(learned(tmp_path, examples={"examples": [EXAMPLE]}, pitfalls={"pitfalls": [PITFALL]}))
    record = knowledge.record()
    assert (record["knowledge_examples"], record["knowledge_pitfalls"]) == (1, 1)
    shown = {card.id: card.for_agent() for card, _ in knowledge.retrieve("test-designer", "a refund cannot exceed the amount paid, api test level")}
    assert shown["EX-001"]["kind"] == "example" and "response status should be" in shown["EX-001"]["scenario"]
    assert shown["PF-001"] == {"id": "PF-001", "kind": "pitfall", "when": PITFALL["when"], "mistake": PITFALL["mistake"],
                               "instead": PITFALL["instead"], "caught_by": []}
    # they are the designer's, and they are not shown for a requirement they have nothing to do with
    assert not {"EX-001", "PF-001"} & set(ids(knowledge, "automation-engineer", "refund amount paid api", k=10))
    assert not {"EX-001", "PF-001"} & set(ids(knowledge, "test-designer", "the cart counter shows the number of items"))


@pytest.mark.parametrize("files, message", [
    ({"examples": {"examples": [EXAMPLE | {"approved_by": ""}]}}, "approved_by"),
    ({"pitfalls": {"pitfalls": [PITFALL | {"approved_by": ""}]}}, "approved_by"),
    ({"pitfalls": {"pitfalls": [PITFALL | {"rule": "Q009"}]}}, "which no gate has"),
    ({"guardrails": {"guardrails": [{"id": "Q001", "kind": "forbid", "pattern": "(", "message": "m", "approved_by": "Bia"}]}},
     "not a valid regular expression"),
    ({"guardrails": {"guardrails": [{"id": "Q001", "kind": "forbid", "pattern": "x", "message": "m"}]}}, "no approved_by"),
    ({"guardrails": {"guardrails": [{"id": "Q001", "kind": "require", "pattern": "x", "message": "m", "approved_by": "Bia"}]}},
     "must list the requirements"),
])
def test_nothing_unapproved_or_malformed_enters_the_knowledge_base(tmp_path, files, message):
    with pytest.raises(KnowledgeError, match=message):
        load_knowledge(learned(tmp_path, **files))


def test_feedback_from_earlier_runs_moves_an_item_up_or_down_within_bounds(tmp_path):
    query = "the requirement is high risk, how thoroughly must it be tested"
    before = dict(load_knowledge().retrieve("test-designer", query))
    directory = learned(tmp_path, feedback={"feedback": {"KB-CTFL-RISK": {"helped": 0, "failed": 40},
                                                         "KB-CTFL-EXHAUSTIVE": {"helped": 40, "failed": 0}}})
    knowledge = load_knowledge(directory)
    after = {card.id: score for card, score in knowledge.retrieve("test-designer", query)}
    risk = next(card for card in before if card.id == "KB-CTFL-RISK")
    assert after["KB-CTFL-RISK"] == pytest.approx(before[risk] * 0.8, abs=0.002)  # never more than 20% down
    assert knowledge.boost("KB-CTFL-EXHAUSTIVE") == pytest.approx(1.2, abs=0.001) and knowledge.boost("KB-CTFL-LEVELS") == 1


def test_a_guardrail_of_the_qa_is_a_rule_of_the_design_gate(spec, skills):
    forbid = parse_guardrail({"id": "Q001", "kind": "forbid", "pattern": r'types "100\.00"', "approved_by": "Bia Ramos",
                              "message": "Do not test exactly 100.00 until the threshold rule is settled"})
    require = parse_guardrail({"id": "Q002", "kind": "require", "pattern": "should not see", "requirements": ["REQ-001"],
                               "message": "a login scenario must assert that something is absent", "approved_by": "Bia Ramos"})
    findings = [f for f in lint(parse(FEATURE), spec, skills.vocabulary, guardrails=[forbid, require])]
    assert [(f["rule"], f["scenario"]) for f in findings] == [("Q001", "TC-005"), ("Q002", "-")]
    assert "REQ-001" in findings[1]["message"] and 'types "100.00"' in findings[0]["message"]
    scoped = parse_guardrail({"id": "Q003", "kind": "forbid", "pattern": r'types "100\.00"', "requirements": ["REQ-001"],
                              "message": "m", "approved_by": "Bia Ramos"})
    assert lint(parse(FEATURE), spec, skills.vocabulary, guardrails=[scoped]) == []  # limited to another requirement


def test_an_approval_that_breaks_the_knowledge_base_is_refused_and_changes_nothing(tmp_path):
    directory = knowledge_copy(tmp_path)
    (directory / "proposals").mkdir()
    proposal = {"id": "P-00000001", "kind": "pitfall", "run": "20261201-000000-abcd", "why": "edited by hand",
                "item": {k: v for k, v in PITFALL.items() if k not in ("id", "approved_by")} | {"rule": "Z999"}}
    (directory / "proposals" / "P-00000001.yaml").write_text(yaml.safe_dump(proposal), encoding="utf-8")
    with pytest.raises(LearningRefused, match="no longer loads"):
        decide("P-00000001", "Bia Ramos", True, knowledge_dir=directory, evals=ROOT / "evals" / "knowledge.yaml")
    assert load_knowledge(directory).record()["knowledge_pitfalls"] == 0 and len(pending(directory)) == 1
    with pytest.raises(LearningRefused, match="named human"):
        decide("P-00000001", "test-designer", False, "no", knowledge_dir=directory)
    with pytest.raises(LearningRefused, match="needs a comment"):
        decide("P-00000001", "Bia Ramos", False, knowledge_dir=directory)
    entry = decide("P-00000001", "Bia Ramos", False, "The rule it names does not exist.", knowledge_dir=directory)
    assert entry["action"] == "rejected" and pending(directory) == [] and verify_ledger(directory) == []
