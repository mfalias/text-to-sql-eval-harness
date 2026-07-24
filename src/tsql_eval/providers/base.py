"""The provider boundary.

Every model call in the harness goes through this one interface, in a
**normalised** shape we own — not the Anthropic SDK's types. That matters for
three reasons:

* the replay cache can hash a stable canonical form (SDK objects are not
  guaranteed stable across versions);
* the mock provider needs no SDK installed and no API key;
* traces store this provider-agnostic shape, so a second provider slots in
  later without rewriting a single scorer or taxonomy rule.

A ``Provider`` exposes exactly one method — ``complete(req) -> LLMResponse`` —
where one call is one model turn. The agent loop calls it repeatedly. Real
(``AnthropicClient``) and fixture-backed (``MockProvider``) implementations sit
behind it interchangeably; the replay cache wraps whichever is active.

Messages use the Anthropic content-block convention (``role`` + a list of
``text`` / ``tool_use`` / ``tool_result`` blocks) because that is what both a
real client and the mock naturally produce, and it is what the cache hashes.
Blocks are plain dicts here rather than dataclasses: they are serialised into
traces and hashed verbatim, so a dict is the honest representation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

# A content block is a plain JSON-able dict, e.g.
#   {"type": "text", "text": "..."}
#   {"type": "tool_use", "id": "tu_1", "name": "describe_tables", "input": {...}}
#   {"type": "tool_result", "tool_use_id": "tu_1", "content": "...", "is_error": false}
Block = dict[str, Any]
Message = dict[str, Any]  # {"role": "user"|"assistant", "content": [Block, ...]}


@dataclass(frozen=True)
class Usage:
    """Token usage for one *successful* model call.

    Field names mirror the Anthropic ``usage`` object exactly, so the real
    client maps them 1:1 and the mock's synthetic numbers are drop-in
    comparable. ``input_tokens`` is the uncached remainder only — the full
    prompt size is ``input + cache_creation + cache_read`` (see the cost
    accounting note in ``pricing.py``).
    """

    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
        }

    @classmethod
    def from_dict(cls, d: dict[str, int]) -> Usage:
        return cls(
            input_tokens=d.get("input_tokens", 0),
            output_tokens=d.get("output_tokens", 0),
            cache_creation_input_tokens=d.get("cache_creation_input_tokens", 0),
            cache_read_input_tokens=d.get("cache_read_input_tokens", 0),
        )


@dataclass(frozen=True)
class Attempt:
    """One transport-level attempt at a single model call.

    A model call can take more than one attempt — a 429 or 5xx is retried. We
    record every attempt so the trace answers "did this run hit rate limits?"
    without a separate log. Only the terminal ``ok`` attempt carries ``usage``;
    a failed attempt bills nothing (we are non-streaming, so there is no
    partial to reconcile). This is a deliberate, up-front format decision:
    cheap to include now, expensive to retrofit into every stored trace later.

    On *replay* the attempts list collapses to a single ``ok`` — the cache
    stores only the successful response (a 429 is not a function of the
    request), so replay reproduces the outcome, not the transient failures the
    recording run happened to see.
    """

    outcome: str  # "ok" | "error"
    latency_ms: float = 0.0
    error_type: str | None = None  # e.g. "rate_limit", "overloaded", "api_error"
    http_status: int | None = None
    retry_after_s: float | None = None
    usage: Usage | None = None  # populated only when outcome == "ok"

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"outcome": self.outcome, "latency_ms": self.latency_ms}
        if self.error_type is not None:
            d["error_type"] = self.error_type
        if self.http_status is not None:
            d["http_status"] = self.http_status
        if self.retry_after_s is not None:
            d["retry_after_s"] = self.retry_after_s
        if self.usage is not None:
            d["usage"] = self.usage.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Attempt:
        return cls(
            outcome=d["outcome"],
            latency_ms=d.get("latency_ms", 0.0),
            error_type=d.get("error_type"),
            http_status=d.get("http_status"),
            retry_after_s=d.get("retry_after_s"),
            usage=Usage.from_dict(d["usage"]) if d.get("usage") else None,
        )


@dataclass(frozen=True)
class LLMRequest:
    """A single model turn's request, in canonical form.

    ``tools`` and ``system`` are the stable prefix (cached); ``messages`` is the
    growing conversation. The cache key is a hash over this whole object, so any
    field that changes the model's output must live here and nothing that does
    not should (no timestamps, no request IDs).
    """

    model: str
    system: str
    tools: list[dict[str, Any]]
    messages: list[Message]
    max_tokens: int = 2048
    thinking: str = "disabled"  # "disabled" | "adaptive" — recorded on the trace
    extra_params: dict[str, Any] = field(default_factory=dict)

    def canonical(self) -> dict[str, Any]:
        """The exact object the cache key is computed over. Deterministic:
        no wall-clock, no IDs, and ``extra_params`` is included so a parameter
        change (e.g. turning thinking on) is a cache miss, not a silent reuse.
        """
        return {
            "model": self.model,
            "system": self.system,
            "tools": self.tools,
            "messages": self.messages,
            "max_tokens": self.max_tokens,
            "thinking": self.thinking,
            "extra_params": self.extra_params,
        }


@dataclass(frozen=True)
class LLMResponse:
    """One model turn's result.

    ``content`` is the assistant turn's blocks (text and/or tool_use).
    ``usage`` is the terminal successful attempt's usage (also present as that
    attempt's ``usage`` in ``attempts``). ``attempts`` records the full
    transport story for this call.
    """

    content: list[Block]
    stop_reason: str  # "end_turn" | "tool_use" | "max_tokens" | ...
    model: str
    usage: Usage
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def tool_uses(self) -> list[Block]:
        return [b for b in self.content if b.get("type") == "tool_use"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "stop_reason": self.stop_reason,
            "model": self.model,
            "usage": self.usage.to_dict(),
            "attempts": [a.to_dict() for a in self.attempts],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> LLMResponse:
        return cls(
            content=d["content"],
            stop_reason=d["stop_reason"],
            model=d["model"],
            usage=Usage.from_dict(d["usage"]),
            attempts=[Attempt.from_dict(a) for a in d.get("attempts", [])],
        )


class Provider(Protocol):
    """The one boundary the agent loop and the replay cache speak to."""

    @property
    def name(self) -> str: ...

    def complete(self, req: LLMRequest) -> LLMResponse: ...
