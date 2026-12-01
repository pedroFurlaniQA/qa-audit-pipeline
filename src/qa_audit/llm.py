"""Provider-agnostic chat call. Everything else depends on the ChatFn signature, not on LiteLLM."""
import json
import re
from collections.abc import Callable

ChatFn = Callable[..., str]  # chat(messages, *, model, agent, timeout=None) -> str


class Reply(str):
    """A model reply that also carries the token counts the provider billed for it."""

    input_tokens: int = 0
    output_tokens: int = 0


def chat(messages: list[dict], *, model: str, agent: str, timeout: float | None = None) -> Reply:
    from litellm import completion  # imported lazily: offline runs never need it

    response = completion(model=model, messages=messages, timeout=timeout)
    reply = Reply(response.choices[0].message.content or "")
    reply.input_tokens = response.usage.prompt_tokens
    reply.output_tokens = response.usage.completion_tokens
    return reply


def estimate_tokens(text: str) -> int:
    """Rough token count for replies that carry no usage (the offline stand-in): 4 characters per token."""
    return max(1, len(text) // 4)


_FENCE = re.compile(r"^```[\w-]*\n(.*?)\n```\s*$", re.DOTALL)


def strip_fences(raw: str) -> str:
    """Models like to wrap files in a code fence. Return what is inside it."""
    text = raw.strip()
    match = _FENCE.match(text)
    return (match.group(1) if match else text).strip()


def extract_json(raw: str) -> dict:
    """The JSON object in a model reply. Fences and prose around it are tolerated."""
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"reply is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("reply must be a JSON object")
    return data
