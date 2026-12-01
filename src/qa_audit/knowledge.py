"""The knowledge base: testing standards as rule cards, retrieved for each agent's task.

Skills tell an agent how to do its job in this pipeline. The knowledge base tells it what the
profession says about the case in front of it: which technique fits this requirement, what a
defect report must contain, what makes test code maintainable. It is retrieval-augmented
generation with three deliberate choices:

- The corpus is rule cards (knowledge/rules/*.yaml), each a short rule in this project's words
  that cites its source and section and names the gate rules that enforce it. Cards are
  reviewed by a person; the standards themselves are copyrighted and are not copied here.
- Retrieval is lexical (BM25), with no model and no network: the same task always retrieves the
  same cards, and the audit trail records which ones each agent was given.
- A card that matters is not left to the agent's goodwill: `enforced_by` links it to a rule
  of a gate, and a run fails when that rule is broken.

The QA's own licensed documents can be added as plain passages (knowledge/local/, never
committed) and are retrieved next to the cards.
"""
import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .agents import AGENTS
from .rules import ALL_RULES

DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
_TOKEN = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset("a an and are as at be by for from has have in is it its of on or that the this to was "
                       "what when where which who will with must not do does can may each every any".split())
PASSAGE_CHARS = 900


class KnowledgeError(ValueError):
    pass


def tokens(text: str) -> list[str]:
    """Lower-case words without stopwords, with plurals folded so "boundaries" finds "boundary"."""
    found = []
    for word in _TOKEN.findall(text.lower()):
        if word in _STOPWORDS:
            continue
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
        found.append(word)
    return found


@dataclass(frozen=True)
class Card:
    id: str
    source: str  # an id in sources.yaml, or the file name of a local document
    section: str
    topic: str
    agents: tuple[str, ...]
    when: str
    rule: str
    how: str
    enforced_by: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    reviewed_by: str = ""
    passage: bool = False  # a chunk of a local document, not a reviewed card

    def index_text(self) -> str:
        # the topic and the keywords say what a card is about, so they weigh three times the body
        head = " ".join([self.topic, *self.keywords])
        return " ".join([head, head, head, self.when, self.rule, self.how])

    def for_agent(self) -> dict:
        """What an agent is shown."""
        if self.passage:
            return {"id": self.id, "source": self.source, "section": self.section, "text": self.rule}
        return {"id": self.id, "source": self.source, "section": self.section, "topic": self.topic,
                "when": self.when, "rule": self.rule, "how": self.how}


class KnowledgeBase:
    def __init__(self, directory: Path, sources: dict[str, dict], cards: list[Card], sha256: str):
        self.directory, self.sources, self.sha256 = directory, sources, sha256
        self.cards = {card.id: card for card in cards}
        self._terms = {card.id: Counter(tokens(card.index_text())) for card in cards}
        self._length = {card_id: sum(terms.values()) for card_id, terms in self._terms.items()}
        self._average = sum(self._length.values()) / max(len(cards), 1)
        frequency = Counter(term for terms in self._terms.values() for term in terms)
        self._idf = {term: math.log(1 + (len(cards) - count + 0.5) / (count + 0.5)) for term, count in frequency.items()}

    def _score(self, card_id: str, query: list[str]) -> float:
        terms, length = self._terms[card_id], self._length[card_id]
        score = 0.0
        for term in set(query):
            occurrences = terms.get(term, 0)
            if occurrences:
                norm = occurrences + 1.5 * (0.25 + 0.75 * length / self._average)
                score += self._idf[term] * occurrences * 2.5 / norm
        return score

    def retrieve(self, agent: str, query: str, k: int = 4, passages: int = 2) -> list[tuple[Card, float]]:
        """The `k` cards written for `agent` that best match the task, best first, plus up to
        `passages` chunks of the QA's local documents. A card that shares no word with the task
        is never returned: no match is better than a wrong rule."""
        words = tokens(query)
        scored = sorted(((self._score(card.id, words), card) for card in self.cards.values()
                         if card.passage or agent in card.agents), key=lambda pair: (-pair[0], pair[1].id))
        hits = [(card, round(score, 3)) for score, card in scored if score > 0]
        return ([hit for hit in hits if not hit[0].passage][:k]
                + [hit for hit in hits if hit[0].passage][:passages])

    def record(self) -> dict:
        """What goes into the audit trail: the exact knowledge base a run used."""
        cards = [card for card in self.cards.values() if not card.passage]
        return {"knowledge_cards": len(cards), "knowledge_passages": len(self.cards) - len(cards),
                "knowledge_unreviewed": sum(not card.reviewed_by for card in cards), "knowledge_sha256": self.sha256}

    def enforcement(self) -> dict[str, list[str]]:
        """Gate rule id -> the cards it enforces."""
        mapping: dict[str, list[str]] = {}
        for card in self.cards.values():
            for rule in card.enforced_by:
                mapping.setdefault(rule, []).append(card.id)
        return dict(sorted(mapping.items()))


def _text_of(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise KnowledgeError(f"{path.name} is a PDF: install pypdf (pip install pypdf) or save it as .txt") from exc
        return "\n\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8", errors="replace")


def _passages(path: Path) -> list[Card]:
    """A local document cut into passages at paragraph ends, each remembering the heading above it."""
    cards, heading, chunk = [], "", ""

    def close() -> None:
        nonlocal chunk
        if len(chunk.strip()) >= 80:  # shorter than that is a title or a page number
            number = len(cards) + 1
            cards.append(Card(f"DOC-{path.stem}-{number:03d}", path.name, heading or f"passage {number}",
                              heading or path.stem, (), "", " ".join(chunk.split()), "", passage=True))
        chunk = ""

    for paragraph in re.split(r"\n\s*\n", _text_of(path)):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if paragraph.startswith("#") or (len(paragraph) < 80 and re.match(r"^\d+(\.\d+)*\s+\S", paragraph)):
            close()
            heading = paragraph.lstrip("# ").splitlines()[0][:120]
            continue
        if len(chunk) + len(paragraph) > PASSAGE_CHARS:
            close()
        chunk += paragraph + "\n\n"
    close()
    return cards


def load_knowledge(directory: Path = DEFAULT_KNOWLEDGE_DIR) -> KnowledgeBase:
    directory = Path(directory).resolve()
    digest = hashlib.sha256()
    sources_path = directory / "sources.yaml"
    if not sources_path.exists():
        raise KnowledgeError(f"{sources_path} is missing")
    digest.update(sources_path.read_bytes())
    sources = (yaml.safe_load(sources_path.read_text(encoding="utf-8")) or {}).get("sources") or {}
    for source_id, source in sources.items():
        if not source.get("title") or not source.get("edition"):
            raise KnowledgeError(f"sources.yaml: {source_id} needs a title and an edition")

    llm_agents = {agent.id for agent in AGENTS.values() if agent.kind == "llm"}
    cards: list[Card] = []
    seen: set[str] = set()
    for path in sorted((directory / "rules").glob("*.yaml")):
        digest.update(path.read_bytes())
        for raw in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules") or []:
            where = f'{path.name}: {raw.get("id", "a card without id")}'
            missing = [key for key in ("id", "source", "section", "topic", "when", "rule", "how")
                       if not str(raw.get(key, "")).strip()]
            if missing:
                raise KnowledgeError(f"{where} is missing {missing}")
            if "agents" not in raw or not isinstance(raw["agents"], list):
                raise KnowledgeError(f"{where} needs agents: a list of the agents that receive it ([] for none)")
            if raw["id"] in seen:
                raise KnowledgeError(f"{where} is defined twice")
            seen.add(raw["id"])
            if raw["source"] not in sources:
                raise KnowledgeError(f'{where} cites {raw["source"]!r}, which is not in sources.yaml')
            if not set(raw["agents"]) <= llm_agents:
                raise KnowledgeError(f'{where} is addressed to {raw["agents"]}; the LLM agents are {sorted(llm_agents)}')
            unknown = [rule for rule in raw.get("enforced_by") or [] if rule not in ALL_RULES]
            if unknown:
                raise KnowledgeError(f"{where} says it is enforced by {unknown}, which are not rules of any gate")
            cards.append(Card(raw["id"], raw["source"], str(raw["section"]), raw["topic"], tuple(raw["agents"]),
                              " ".join(raw["when"].split()), " ".join(raw["rule"].split()), " ".join(raw["how"].split()),
                              tuple(raw.get("enforced_by") or ()), tuple(raw.get("keywords") or ()),
                              str(raw.get("reviewed_by") or "")))
    if not cards:
        raise KnowledgeError(f"{directory / 'rules'} has no rule cards")
    local = directory / "local"
    for path in sorted(local.glob("*")) if local.is_dir() else []:
        if path.suffix.lower() in (".md", ".txt", ".pdf"):
            digest.update(path.read_bytes())
            cards += _passages(path)
    return KnowledgeBase(directory, sources, cards, digest.hexdigest())


def evaluate(knowledge: KnowledgeBase, path: Path) -> dict:
    """Retrieval quality on tasks whose right cards are known: the share of expected cards found."""
    suite = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    k, outcomes = suite.get("k", 4), []
    for case in suite["cases"]:
        got = [card.id for card, _ in knowledge.retrieve(case["agent"], case["query"], k, passages=0)]
        missing = [card_id for card_id in case["expect"] if card_id not in got]
        outcomes.append({"id": case["id"], "expected": case["expect"], "got": got, "missing": missing})
    wanted = sum(len(outcome["expected"]) for outcome in outcomes)
    recall = 1 - sum(len(outcome["missing"]) for outcome in outcomes) / max(wanted, 1)
    return {"k": k, "cases": len(outcomes), "recall": round(recall, 3), "threshold": suite["threshold"],
            "ok": recall >= suite["threshold"], "failures": [outcome for outcome in outcomes if outcome["missing"]]}

