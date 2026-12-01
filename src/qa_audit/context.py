"""What every stage needs: the spec, the settings, the model routing, the audit trail and the store."""
import base64
import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from .audit import ArtifactStore, AuditLog
from .config import Settings
from .fakedata import FieldGenerator
from .knowledge import KnowledgeBase
from .llm import ChatFn, Reply, estimate_tokens
from .routing import Routing
from .skills import SkillSet
from .spec import Spec

T = TypeVar("T")


class StageBlocked(Exception):
    """A stage could not produce a result that passes its controls. The pipeline fails closed:
    it stops moving forward and reports the reason instead of continuing with unchecked work."""

    def __init__(self, actor: str, reason: str):
        super().__init__(f"{actor}: {reason}")
        self.actor = actor
        self.reason = reason


def block(ctx: "Context", state: dict, actor: str, reason: str) -> dict:
    """State update for a stage that blocks the run but still has a result worth keeping
    (a cleanup audit, a cost report). Stages with nothing to keep raise StageBlocked instead."""
    ctx.audit.record(actor, "run.blocked", reason=reason)
    earlier = state.get("blocked")
    return {"blocked": f"{earlier}; {actor}: {reason}" if earlier else f"{actor}: {reason}"}


@dataclass
class Context:
    spec: Spec
    settings: Settings
    routing: Routing
    skills: SkillSet
    chat: ChatFn
    audit: AuditLog
    store: ArtifactStore
    base_url: str
    tag: str  # embedded in every generated value, so the run's test data can be found and deleted
    knowledge: KnowledgeBase | None = None  # the standards the agents are given; None in an evaluation
    retrieved: list[dict] = field(default_factory=list)  # which cards each agent was given, for the pull request
    usage: list[dict] = field(default_factory=list)  # one entry per model call, read by the cost-auditor
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _fakes: dict[str, FieldGenerator] = field(default_factory=dict)

    def fake(self, salt: str) -> FieldGenerator:
        """The generated field values of one scenario: stable within it, different across scenarios."""
        with self._lock:
            if salt not in self._fakes:
                self._fakes[salt] = FieldGenerator(self.spec.catalog, self.tag, salt)
            return self._fakes[salt]

    def standards(self, agent: str, query: str) -> list[dict]:
        """The rule cards of the knowledge base that apply to a task, as the agent will see them.
        Which cards were retrieved for which agent goes into the audit trail: what an agent was
        told is on record, the same way its skills are."""
        if self.knowledge is None:
            return []
        hits = self.knowledge.retrieve(agent, query, self.settings.knowledge_top_k)
        cards = [card.id for card, _ in hits]
        self.audit.record("standards-librarian", "knowledge.retrieved", agent=agent, cards=cards,
                          scores=[score for _, score in hits], query=query[:300])
        with self._lock:
            self.retrieved.append({"agent": agent, "cards": cards})
        return [card.for_agent() for card, _ in hits]

    def spent(self) -> float:
        with self._lock:
            return sum(call["cost_usd"] for call in self.usage)

    def ask(self, agent: str, payload: dict, parse: Callable[[str], T], images: Sequence[Path] = ()) -> T:
        """Call the model as `agent` and validate the reply with `parse` (which raises ValueError).

        The instructions are the agent's skills; the model is the one the routing file assigns to it.
        `images` (screenshots) are sent only when that model's tier is declared as able to see them.
        Every call is metered.
        An invalid reply is retried with the validation error, up to max_output_attempts.
        Provider errors count as failed attempts too. Nothing unvalidated leaves this method.
        """
        tier = self.routing.tier_for(agent)
        text = json.dumps(payload, ensure_ascii=False, indent=1)
        seen = [image for image in images if tier.vision and Path(image).exists()]
        content = text if not seen else [{"type": "text", "text": text}] + [
            {"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(Path(image).read_bytes()).decode("ascii")}}
            for image in seen]
        system = self.skills.prompt(agent)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        error = ""
        for attempt in range(1, self.settings.max_output_attempts + 1):
            if self.spent() >= self.routing.max_run_usd:
                self.audit.record(agent, "guardrail.budget_exceeded", budget_usd=self.routing.max_run_usd)
                raise StageBlocked(agent, f"the run budget of ${self.routing.max_run_usd:.2f} is spent")
            raw = ""
            prompt = system + text + "".join(m["content"] for m in messages[2:])  # images are billed by the provider
            result, valid = None, False
            try:
                raw = self.chat(messages, model=tier.model, agent=agent, timeout=self.settings.call_timeout)
                result, valid = parse(raw), True
            except ValueError as exc:
                error = f"invalid output: {exc}"
                messages = messages[:2] + [
                    {"role": "assistant", "content": str(raw)},
                    {"role": "user", "content": f"That reply was rejected: {exc}. Reply again, following the format exactly."},
                ]
            except Exception as exc:  # provider or network failure
                error = f"model call failed: {type(exc).__name__}: {str(exc)[:200]}"
            self._meter(agent, tier, prompt, raw, attempt, valid, len(seen))
            if valid:
                return result
            self.audit.record(agent, "guardrail.output_rejected", attempt=attempt, error=error)
        raise StageBlocked(agent, f"no valid output after {self.settings.max_output_attempts} attempts ({error})")

    def _meter(self, agent: str, tier, prompt: str, raw: str, attempt: int, valid: bool, images: int = 0) -> None:
        measured = isinstance(raw, Reply)
        input_tokens = raw.input_tokens if measured else estimate_tokens(prompt)
        output_tokens = raw.output_tokens if measured else (estimate_tokens(raw) if raw else 0)
        call = {"agent": agent, "tier": tier.name, "model": tier.model, "attempt": attempt, "valid": valid,
                "input_tokens": input_tokens, "output_tokens": output_tokens, "estimated": not measured, "images": images,
                "cost_usd": round(tier.cost(input_tokens, output_tokens), 6)}
        with self._lock:
            self.usage.append(call)
        self.audit.record(agent, "llm.call", **call)
