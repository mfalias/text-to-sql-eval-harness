"""The real Anthropic provider — written, but unexercised in this milestone.

There is no API key funded yet, so this class is never constructed in a run;
the mock stands in behind the identical ``Provider`` interface. When a key
exists, flipping ``provider: mock -> anthropic`` in config swaps this in and
every trace, scorer, and taxonomy rule keeps working untouched. The point of
writing it now is that the mapping — our normalised ``LLMRequest`` /
``LLMResponse`` to and from the SDK — is real, reviewed, and version-controlled,
not something to invent under time pressure the day a key lands.

Design choices baked in here (see docs/agent.md):

* **Thinking disabled** by default — a predictable cost/behaviour floor. Any
  accuracy it would produce is a no-thinking floor, and adaptive thinking is a
  later variant, not the baseline.
* **Prompt caching on the stable prefix** — a ``cache_control`` breakpoint on
  the last of ``tools`` + ``system`` (they render before ``messages``), so the
  system prompt and tool schemas are written once and read cheaply on every
  subsequent call and task. Whether the prefix clears the model's minimum
  cacheable size is verified from ``usage.cache_read_input_tokens`` on the run,
  not assumed.
* **Usage mapped 1:1** — all four token fields, so cost accounting reads the
  same shape whether the numbers came from here or from the mock.

The SDK is imported lazily inside ``complete`` so that importing this module
(for type-checking, tests, or the runner's provider registry) never requires
``anthropic`` to be installed.
"""

from __future__ import annotations

import time
from typing import Any

from .base import Attempt, LLMRequest, LLMResponse, Usage

_MODEL_MIN_CACHEABLE = {
    # Minimum prefix tokens for a cache write to happen at all (from the
    # prompt-caching reference). If our tools+system prefix is below this, the
    # breakpoint silently does nothing — hence we verify against real usage.
    "claude-sonnet-5": 2048,
    "claude-opus-4-8": 4096,
    "claude-haiku-4-5": 4096,
}


class AnthropicClient:
    """Maps the normalised request/response to the Anthropic Messages API.

    Retries (429 / 5xx) are surfaced as ``Attempt`` records on the returned
    response, mirroring the mock's format so the trace shape is identical
    regardless of provider.
    """

    name = "anthropic"

    def __init__(self, *, max_retries: int = 4, client: Any | None = None) -> None:
        self.max_retries = max_retries
        self._client = client  # injectable for testing; else built lazily

    def _get_client(self) -> Any:
        if self._client is None:
            import anthropic  # lazy: only needed when actually calling out

            self._client = anthropic.Anthropic()
        return self._client

    def _build_kwargs(self, req: LLMRequest) -> dict[str, Any]:
        # A cache_control breakpoint on the last system block caches tools +
        # system together (render order is tools -> system -> messages).
        system_blocks = [
            {
                "type": "text",
                "text": req.system,
                "cache_control": {"type": "ephemeral"},
            }
        ]
        kwargs: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "system": system_blocks,
            "tools": req.tools,
            "messages": req.messages,
        }
        if req.thinking == "adaptive":
            kwargs["thinking"] = {"type": "adaptive"}
        else:
            # Explicit disable: on Sonnet 5 an omitted thinking field runs
            # adaptive, so we must set it to hold the no-thinking floor.
            kwargs["thinking"] = {"type": "disabled"}
        kwargs.update(req.extra_params)
        return kwargs

    def complete(self, req: LLMRequest) -> LLMResponse:
        client = self._get_client()
        kwargs = self._build_kwargs(req)

        attempts: list[Attempt] = []
        last_exc: Exception | None = None
        for n in range(self.max_retries + 1):
            started = time.monotonic()
            try:
                msg = client.messages.create(**kwargs)
            except Exception as exc:  # normalise transport errors
                latency_ms = (time.monotonic() - started) * 1000
                status = getattr(exc, "status_code", None)
                retryable = status in (408, 409, 429) or (
                    status is not None and status >= 500
                )
                attempts.append(
                    Attempt(
                        outcome="error",
                        latency_ms=latency_ms,
                        error_type=type(exc).__name__,
                        http_status=status,
                        retry_after_s=_retry_after(exc),
                    )
                )
                last_exc = exc
                if not retryable or n == self.max_retries:
                    raise
                time.sleep(min(2**n, 30))
                continue

            latency_ms = (time.monotonic() - started) * 1000
            usage = _map_usage(msg.usage)
            attempts.append(Attempt(outcome="ok", latency_ms=latency_ms, usage=usage))
            content = [_block_to_dict(b) for b in msg.content]
            return LLMResponse(
                content=content,
                stop_reason=msg.stop_reason,
                model=msg.model,
                usage=usage,
                attempts=attempts,
            )

        # Unreachable: the loop either returns or raises.
        raise last_exc if last_exc else RuntimeError("no attempt made")


def _map_usage(u: Any) -> Usage:
    return Usage(
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
    )


def _block_to_dict(b: Any) -> dict[str, Any]:
    """Normalise an SDK content block to our JSON-able dict form."""
    t = getattr(b, "type", None)
    if t == "text":
        return {"type": "text", "text": b.text}
    if t == "tool_use":
        return {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
    # Fall back to the SDK's own dict conversion for anything else.
    if hasattr(b, "to_dict"):
        return b.to_dict()
    return {"type": t}


def _retry_after(exc: Exception) -> float | None:
    resp = getattr(exc, "response", None)
    if resp is None:
        return None
    try:
        return float(resp.headers.get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        return None
