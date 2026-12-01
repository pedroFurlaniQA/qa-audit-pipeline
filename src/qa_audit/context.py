"""What every stage needs: the spec, the settings, the model, the audit trail and the store."""
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from .agents import AGENTS
from .audit import ArtifactStore, AuditLog
from .config import Settings
from .llm import ChatFn
from .spec import Spec

T = TypeVar("T")


class StageBlocked(Exception):
    """A stage could not produce a result that passes its controls. The pipeline fails closed:
    it stops moving forward and reports the reason instead of continuing with unchecked work."""

    def __init__(self, actor: str, reason: str):
        super().__init__(f"{actor}: {reason}")
        self.actor = actor
        self.reason = reason


@dataclass
class Context:
    spec: Spec
    settings: Settings
    chat: ChatFn
    audit: AuditLog
    store: ArtifactStore
    base_url: str

    def ask(self, agent: str, system: str, payload: dict, parse: Callable[[str], T]) -> T:
        """Call the model as `agent` and validate the reply with `parse` (which raises ValueError).

        An invalid reply is retried with the validation error, up to max_output_attempts.
        Provider errors count as failed attempts too. Nothing unvalidated leaves this method.
        """
        model = self.settings.model_for(reviewer=AGENTS[agent].reviews is not None)
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=1)}]
        error = ""
        for attempt in range(1, self.settings.max_output_attempts + 1):
            raw = ""
            try:
                raw = self.chat(messages, model=model, agent=agent, timeout=self.settings.call_timeout)
                return parse(raw)
            except ValueError as exc:
                error = f"invalid output: {exc}"
                messages = messages[:2] + [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": f"That reply was rejected: {exc}. Reply again, following the format exactly."},
                ]
            except Exception as exc:  # provider or network failure
                error = f"model call failed: {type(exc).__name__}: {str(exc)[:200]}"
            self.audit.record(agent, "guardrail.output_rejected", attempt=attempt, error=error)
        raise StageBlocked(agent, f"no valid output after {self.settings.max_output_attempts} attempts ({error})")
