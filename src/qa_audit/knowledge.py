"""The knowledge base: what the agents are given about testing, the product and their own past.

Skills tell an agent how to do its job in this pipeline. The knowledge base gives it what
applies to the case in front of it, retrieved for each task (retrieval-augmented generation):

- rule cards (knowledge/rules/*.yaml): short rules based on the testing standards, each citing
  its source and naming the gate rules that enforce it;
- passages of the QA's documents: the product's documentation and business rules
  (knowledge/product/, versioned) and licensed standards (knowledge/local/, never committed);
- approved examples (knowledge/examples.yaml): scenarios that went all the way to an approved
  pull request, kept as the pattern to follow for a similar requirement;
- known pitfalls (knowledge/pitfalls.yaml): mistakes made in earlier runs, kept so they are
  not made again;
- guardrails (knowledge/guardrails.yaml): checks the QA added to the design gate after a
  mistake the gate did not catch.

The last three grow from the outcome of runs, and only through a person: see learning.py.

Retrieval is hybrid. A lexical score (BM25) and the similarity of embeddings are combined, and
an item that matches the task by neither is not returned: no rule is better than a wrong rule.
The embedder is pluggable. The built-in one needs no model and no network, so retrieval is
deterministic and a run records exactly what each agent was given.
"""
import hashlib
import json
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
KINDS = ("card", "passage", "example", "pitfall")
GUARDRAIL_ID = re.compile(r"^Q\d{3}$")
GUARDRAIL_KINDS = ("forbid", "require")
DEFAULTS = {"embedder": "hashing", "model": "", "lexical_weight": 0.6, "semantic_weight": 0.4, "min_similarity": 0.25, "learned_min_similarity": 0.4,
            "passages": 2, "examples": 2, "pitfalls": 2, "passages_for": ["test-designer", "bug-analyst"]}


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


# ---------------- embeddings ----------------

class HashingEmbedder:
    """Embeddings without a model: every word and every three-letter piece of it is hashed into one
    of 512 dimensions. Texts that share words, or forms of the same word ("refund", "refunded",
    "refunds"), end up close. It does not know that "limit" and "threshold" mean the same; a
    provider model does, at the price of a network call and a result that can change."""
    name, dimensions = "hashing-v1", 512

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    def _one(self, text: str) -> list[float]:
        counts: Counter[str] = Counter()
        for word in tokens(text):
            counts[word] += 2  # the whole word weighs more than its pieces
            padded = f"^{word}$"
            counts.update(padded[i:i + 3] for i in range(len(padded) - 2))
        vector = [0.0] * self.dimensions
        for feature, count in counts.items():
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=5).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            vector[index] += math.sqrt(count) * (1 if digest[4] % 2 else -1)
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class ProviderEmbedder:
    """Embeddings from a model, through litellm. Vectors are cached by text in knowledge/index.json
    so the corpus is embedded once; only the task of each retrieval is a new call."""

    def __init__(self, model: str, cache_path: Path):
        if not model:
            raise KnowledgeError("config.yaml: embedder: provider needs a model, for example openai/text-embedding-3-small")
        self.name, self._path = model, cache_path
        cached = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        self._cache: dict[str, list[float]] = cached.get("vectors", {}) if cached.get("model") == model else {}

    def embed(self, texts: list[str]) -> list[list[float]]:
        keys = [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts]
        missing = [(key, text) for key, text in dict(zip(keys, texts, strict=True)).items() if key not in self._cache]
        if missing:
            import litellm
            response = litellm.embedding(model=self.name, input=[text for _, text in missing])
            for (key, _), row in zip(missing, response.data, strict=True):
                vector = row["embedding"]
                norm = math.sqrt(sum(value * value for value in vector)) or 1.0
                self._cache[key] = [value / norm for value in vector]
        return [self._cache[key] for key in keys]

    def save(self, keep: list[str]) -> None:
        """Write the cache, holding only the vectors of the texts still in the knowledge base."""
        wanted = {hashlib.sha256(text.encode("utf-8")).hexdigest() for text in keep}
        vectors = {key: vector for key, vector in self._cache.items() if key in wanted}
        self._path.write_text(json.dumps({"model": self.name, "vectors": vectors}), encoding="utf-8")


# ---------------- items ----------------

@dataclass(frozen=True)
class Card:
    id: str
    source: str  # an id in sources.yaml, the file name of a document, or the run an item was learned from
    section: str
    topic: str
    agents: tuple[str, ...]
    when: str
    rule: str
    how: str
    enforced_by: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    reviewed_by: str = ""
    passage: bool = False  # a chunk of a document, not a reviewed card
    kind: str = "card"
    body: str = ""  # an example's scenario; a pitfall's offending sample

    def index_text(self) -> str:
        # the topic and the keywords say what an item is about, so they weigh three times the body
        head = " ".join([self.topic, *self.keywords])
        return " ".join([head, head, head, self.when, self.rule, self.how])

    def for_agent(self) -> dict:
        """What an agent is shown."""
        if self.kind == "passage":
            return {"id": self.id, "source": self.source, "section": self.section, "text": self.rule}
        if self.kind == "example":
            return {"id": self.id, "kind": "example", "requirement": self.topic, "acceptance_criteria": self.when,
                    "scenario": self.body}
        if self.kind == "pitfall":
            return {"id": self.id, "kind": "pitfall", "when": self.when, "mistake": self.rule, "instead": self.how,
                    "caught_by": list(self.enforced_by)}
        return {"id": self.id, "source": self.source, "section": self.section, "topic": self.topic,
                "when": self.when, "rule": self.rule, "how": self.how}


@dataclass(frozen=True)
class Guardrail:
    """A check the QA added to the design gate. `forbid`: no step may match the pattern.
    `require`: each requirement in scope needs a scenario with a step that matches it."""
    id: str
    kind: str
    pattern: re.Pattern
    message: str
    requirements: tuple[str, ...] = ()  # empty = every requirement
    origin: str = ""  # the pitfall it came from
    approved_by: str = ""


def parse_guardrail(raw: dict, where: str = "guardrails.yaml") -> Guardrail:
    if not GUARDRAIL_ID.match(str(raw.get("id", ""))):
        raise KnowledgeError(f"{where}: a guardrail id looks like Q001, got {raw.get('id')!r}")
    if raw.get("kind") not in GUARDRAIL_KINDS:
        raise KnowledgeError(f'{where}: {raw["id"]} needs kind: one of {GUARDRAIL_KINDS}')
    if not str(raw.get("message", "")).strip() or not str(raw.get("pattern", "")).strip():
        raise KnowledgeError(f'{where}: {raw["id"]} needs a pattern and a message')
    if not str(raw.get("approved_by", "")).strip():
        raise KnowledgeError(f'{where}: {raw["id"]} has no approved_by; only approved guardrails are loaded')
    if raw["kind"] == "require" and not raw.get("requirements"):
        raise KnowledgeError(f'{where}: {raw["id"]} is a require guardrail, so it must list the requirements it applies to')
    try:
        pattern = re.compile(str(raw["pattern"]), re.IGNORECASE)
    except re.error as exc:
        raise KnowledgeError(f'{where}: the pattern of {raw["id"]} is not a valid regular expression: {exc}') from exc
    return Guardrail(raw["id"], raw["kind"], pattern, " ".join(str(raw["message"]).split()),
                     tuple(raw.get("requirements") or ()), str(raw.get("origin") or ""), str(raw["approved_by"]))


# ---------------- the base ----------------

class KnowledgeBase:
    def __init__(self, directory: Path, sources: dict[str, dict], cards: list[Card], sha256: str,
                 guardrails: tuple[Guardrail, ...] = (), config: dict | None = None, feedback: dict | None = None):
        self.directory, self.sources, self.sha256 = directory, sources, sha256
        self.guardrails, self.config, self.feedback = guardrails, DEFAULTS | (config or {}), feedback or {}
        self.cards = {card.id: card for card in cards}
        self._terms = {card.id: Counter(tokens(card.index_text())) for card in cards}
        self._length = {card_id: sum(terms.values()) for card_id, terms in self._terms.items()}
        # Word statistics are kept per kind of item: adding a long document must not change how the
        # rule cards rank against each other.
        self._average, self._idf = {}, {}
        for kind in KINDS:
            members = [card.id for card in cards if card.kind == kind]
            self._average[kind] = sum(self._length[card_id] for card_id in members) / max(len(members), 1)
            frequency = Counter(term for card_id in members for term in self._terms[card_id])
            self._idf[kind] = {term: math.log(1 + (len(members) - count + 0.5) / (count + 0.5))
                               for term, count in frequency.items()}
        if self.config["embedder"] == "provider":
            self.embedder = ProviderEmbedder(self.config["model"], directory / "index.json")
        elif self.config["embedder"] == "hashing":
            self.embedder = HashingEmbedder()
        else:
            raise KnowledgeError(f'config.yaml: unknown embedder {self.config["embedder"]!r}; use hashing or provider')
        texts = [card.index_text() for card in cards]
        self._vectors = dict(zip(self.cards, self.embedder.embed(texts), strict=True)) if cards else {}

    def _lexical(self, card_id: str, query: list[str]) -> float:
        terms, length, kind = self._terms[card_id], self._length[card_id], self.cards[card_id].kind
        score = 0.0
        for term in set(query):
            occurrences = terms.get(term, 0)
            if occurrences:
                norm = occurrences + 1.5 * (0.25 + 0.75 * length / self._average[kind])
                score += self._idf[kind][term] * occurrences * 2.5 / norm
        return score

    def boost(self, card_id: str) -> float:
        """How the outcome of earlier runs moves an item up or down, between 0.8 and 1.2. It comes from
        knowledge/feedback.yaml, which changes only when a person approves a feedback proposal."""
        seen = self.feedback.get(card_id) or {}
        return 1 + 0.2 * math.tanh((seen.get("helped", 0) - 2 * seen.get("failed", 0)) / 4)

    def retrieve(self, agent: str, query: str, k: int = 4, passages: int | None = None) -> list[tuple[Card, float]]:
        """What `agent` is given for a task, best first within each kind: `k` rule cards, then the
        passages, approved examples and known pitfalls that match."""
        eligible = [card for card in self.cards.values()
                    if agent in card.agents or (card.kind == "passage" and agent in self.config["passages_for"])]
        if not eligible:
            return []
        words = tokens(query)
        vector = self.embedder.embed([query])[0]
        lexical = {card.id: self._lexical(card.id, words) for card in eligible}
        similar = {card.id: sum(a * b for a, b in zip(vector, self._vectors[card.id], strict=True)) for card in eligible}
        top = {kind: max([lexical[card.id] for card in eligible if card.kind == kind] or [0]) or 1.0 for kind in KINDS}
        scored = []
        for card in eligible:
            if lexical[card.id] <= 0 and similar[card.id] < self.config["min_similarity"]:
                continue  # matches the task neither by its words nor by its meaning
            if card.kind in ("example", "pitfall") and similar[card.id] < self.config["learned_min_similarity"]:
                continue  # what was learned on one requirement is shown only for a requirement that resembles it
            score = (self.config["lexical_weight"] * lexical[card.id] / top[card.kind]
                     + self.config["semantic_weight"] * max(similar[card.id], 0.0)) * self.boost(card.id)
            scored.append((card, round(score, 3)))
        scored.sort(key=lambda pair: (-pair[1], pair[0].id))
        limits = {"card": k, "passage": self.config["passages"] if passages is None else passages,
                  "example": self.config["examples"], "pitfall": self.config["pitfalls"]}
        return [hit for kind in KINDS for hit in [pair for pair in scored if pair[0].kind == kind][:limits[kind]]]

    def of_kind(self, kind: str) -> list[Card]:
        return [card for card in self.cards.values() if card.kind == kind]

    def record(self) -> dict:
        """What goes into the audit trail: the exact knowledge base a run used."""
        cards = self.of_kind("card")
        return {"knowledge_cards": len(cards), "knowledge_passages": len(self.of_kind("passage")),
                "knowledge_examples": len(self.of_kind("example")), "knowledge_pitfalls": len(self.of_kind("pitfall")),
                "knowledge_guardrails": len(self.guardrails), "knowledge_embedder": self.embedder.name,
                "knowledge_unreviewed": sum(not card.reviewed_by for card in cards), "knowledge_sha256": self.sha256}

    def enforcement(self) -> dict[str, list[str]]:
        """Gate rule id -> the cards and pitfalls it enforces."""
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
    """A document cut into passages at paragraph ends, each remembering the heading above it."""
    cards, heading, chunk = [], "", ""

    def close() -> None:
        nonlocal chunk
        if len(chunk.strip()) >= 80:  # shorter than that is a title or a page number
            number = len(cards) + 1
            cards.append(Card(f"DOC-{path.stem}-{number:03d}", path.name, heading or f"passage {number}",
                              heading or path.stem, (), "", " ".join(chunk.split()), "", passage=True, kind="passage"))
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


def _listed(path: Path, key: str, digest) -> list[dict]:
    if not path.exists():
        return []
    digest.update(path.read_bytes())
    return list((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(key) or [])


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

    guardrails = tuple(parse_guardrail(raw) for raw in _listed(directory / "guardrails.yaml", "guardrails", digest))
    if len({guardrail.id for guardrail in guardrails}) != len(guardrails):
        raise KnowledgeError("guardrails.yaml: a guardrail id is used twice")
    enforceable = set(ALL_RULES) | {guardrail.id for guardrail in guardrails}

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
            unknown = [rule for rule in raw.get("enforced_by") or [] if rule not in enforceable]
            if unknown:
                raise KnowledgeError(f"{where} says it is enforced by {unknown}, which are not rules of any gate")
            cards.append(Card(raw["id"], raw["source"], str(raw["section"]), raw["topic"], tuple(raw["agents"]),
                              " ".join(raw["when"].split()), " ".join(raw["rule"].split()), " ".join(raw["how"].split()),
                              tuple(raw.get("enforced_by") or ()), tuple(raw.get("keywords") or ()),
                              str(raw.get("reviewed_by") or "")))
    if not cards:
        raise KnowledgeError(f"{directory / 'rules'} has no rule cards")

    for folder in ("product", "local"):  # the QA's own documents: the product's rules, and licensed standards
        for path in sorted((directory / folder).glob("*")) if (directory / folder).is_dir() else []:
            if path.suffix.lower() in (".md", ".txt", ".pdf"):
                digest.update(path.read_bytes())
                cards += _passages(path)

    # What the pipeline learned from earlier runs. Only entries a person approved are in these files.
    for raw in _listed(directory / "examples.yaml", "examples", digest):
        if not all(str(raw.get(key, "")).strip() for key in ("id", "requirement", "criteria", "scenario", "approved_by")):
            raise KnowledgeError(f"examples.yaml: every example needs id, requirement, criteria, scenario and approved_by ({raw.get('id')})")
        words = [raw.get("level", "ui") + " test level", *(f"{technique} technique" for technique in raw.get("techniques") or [])]
        cards.append(Card(raw["id"], str(raw.get("source", "")), raw.get("level", "ui"), raw["requirement"], ("test-designer",),
                          " ".join(str(raw["criteria"]).split()), "", "", (), tuple(words), str(raw["approved_by"]),
                          kind="example", body=str(raw["scenario"]).rstrip()))
    for raw in _listed(directory / "pitfalls.yaml", "pitfalls", digest):
        if not all(str(raw.get(key, "")).strip() for key in ("id", "when", "mistake", "instead", "approved_by")):
            raise KnowledgeError(f"pitfalls.yaml: every pitfall needs id, when, mistake, instead and approved_by ({raw.get('id')})")
        rules = [raw["rule"]] if raw.get("rule") else []
        if any(rule not in enforceable for rule in rules):
            raise KnowledgeError(f'pitfalls.yaml: {raw["id"]} names the rule {raw["rule"]!r}, which no gate has')
        cards.append(Card(raw["id"], str(raw.get("source", "")), "", str(raw.get("topic") or raw["when"])[:80],
                          ("test-designer",), " ".join(str(raw["when"]).split()), " ".join(str(raw["mistake"]).split()),
                          " ".join(str(raw["instead"]).split()), tuple(rules), tuple(raw.get("keywords") or ()),
                          str(raw["approved_by"]), kind="pitfall", body=str(raw.get("sample") or "")))
    ids = [card.id for card in cards]
    if len(set(ids)) != len(ids):
        raise KnowledgeError(f"an id is used twice in the knowledge base: {sorted({i for i in ids if ids.count(i) > 1})}")

    config = {}
    if (directory / "config.yaml").exists():
        digest.update((directory / "config.yaml").read_bytes())
        config = (yaml.safe_load((directory / "config.yaml").read_text(encoding="utf-8")) or {}).get("retrieval") or {}
        unknown = set(config) - set(DEFAULTS)
        if unknown:
            raise KnowledgeError(f"config.yaml: unknown retrieval settings {sorted(unknown)}; the settings are {sorted(DEFAULTS)}")
    feedback = {}
    if (directory / "feedback.yaml").exists():
        digest.update((directory / "feedback.yaml").read_bytes())
        feedback = (yaml.safe_load((directory / "feedback.yaml").read_text(encoding="utf-8")) or {}).get("feedback") or {}
    return KnowledgeBase(directory, sources, cards, digest.hexdigest(), guardrails, config, feedback)


def evaluate(knowledge: KnowledgeBase, path: Path) -> dict:
    """Retrieval quality on tasks whose right items are known: the share of expected items found."""
    suite = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    k, outcomes = suite.get("k", 4), []
    for case in suite["cases"]:
        got = [card.id for card, _ in knowledge.retrieve(case["agent"], case["query"], k)]
        missing = [card_id for card_id in case["expect"] if card_id not in got]
        outcomes.append({"id": case["id"], "expected": case["expect"], "got": got, "missing": missing})
    wanted = sum(len(outcome["expected"]) for outcome in outcomes)
    recall = 1 - sum(len(outcome["missing"]) for outcome in outcomes) / max(wanted, 1)
    return {"k": k, "cases": len(outcomes), "recall": round(recall, 3), "threshold": suite["threshold"],
            "ok": recall >= suite["threshold"], "failures": [outcome for outcome in outcomes if outcome["missing"]]}
