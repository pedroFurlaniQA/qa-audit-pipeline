"""The knowledge base: rule cards with sources, deterministic retrieval, and its own evaluation."""
import shutil

import pytest
import yaml
from conftest import ROOT

from qa_audit.knowledge import DEFAULT_KNOWLEDGE_DIR, KnowledgeError, evaluate, load_knowledge, tokens
from qa_audit.rules import ALL_RULES, CODE_RULES, DESIGN_RULES


@pytest.fixture(scope="module")
def knowledge():
    return load_knowledge()


def ids(knowledge, agent, query, k=3):
    return [card.id for card, _ in knowledge.retrieve(agent, query, k)]


def test_bundled_cards_cite_a_source_and_only_real_gate_rules(knowledge):
    cards = list(knowledge.cards.values())
    assert len(cards) >= 35 and not any(card.passage for card in cards)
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
    assert knowledge.record()["knowledge_passages"] == 1  # the two-word paragraph is not a passage
    hits = knowledge.retrieve("test-designer", "refund of a payment with a declined card", k=2)
    passage = next(card for card, _ in hits if card.passage)
    assert (passage.id, passage.source, passage.section) == ("DOC-team-test-policy-001", "team-test-policy.md", "Payment flows")
    assert passage.for_agent()["text"].startswith("Every payment flow") and "rule" not in passage.for_agent()
    assert knowledge.sha256 != load_knowledge().sha256  # a different knowledge base is a different record
