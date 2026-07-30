"""The real Anthropic provider — written, but unexercised in this milestone.

Selected with ``--provider anthropic`` on the runner; the mock stands in behind
the identical ``Provider`` interface otherwise. Every trace, scorer, and
taxonomy rule works untouched either way — that seam held exactly as designed.

.. note::
   This docstring previously said the swap was "flipping ``provider: mock ->
   anthropic`` in config". There was no such config: ``agent/run.py`` hardcoded
   the mock, and its per-task ``provider.bind(scenario)`` was mock-only and
   unguarded. Corrected 2026-07-28 when the live path was actually wired up.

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
from .budget import RequestBudget

# NOTE: a `_MODEL_MIN_CACHEABLE` table used to live here. It was removed on
# 2026-07-28 because two of its three values were wrong (it claimed 2048 for
# Sonnet 5 and 4096 for Opus 4.8; both are 1024) and nothing referenced it.
# Deleted rather than corrected: an unreferenced constant that looks
# authoritative is what someone wires up later without re-checking, and the
# minimums move with model releases. The verified table lives in the vault plan
# with its source URL and the date it was checked. Whether *this* run's prefix
# actually cached is read from `usage.cache_read_input_tokens`, which is a
# measurement rather than a recollection.


class AnthropicClient:
    """Maps the normalised request/response to the Anthropic Messages API.

    Retries (429 / 5xx) are surfaced as ``Attempt`` records on the returned
    response, mirroring the mock's format so the trace shape is identical
    regardless of provider.
    """

    name = "anthropic"

    def __init__(
        self,
        *,
        max_retries: int = 4,
        client: Any | None = None,
        budget: RequestBudget | None = None,
    ) -> None:
        self.max_retries = max_retries
        self._client = client  # injectable for testing; else built lazily
        # The request ceiling. Charged once per HTTP attempt below — including
        # retries, which a per-`complete()` counter would miss entirely.
        self.budget = budget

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
        elif req.thinking == "omit":
            # Send no thinking field at all. Required for models with no
            # adaptive mode (Haiku 4.5), where an omitted field is itself the
            # no-thinking default and `{"type": "disabled"}` is a 4.6+ concept
            # the model may reject. Kept as an explicit run option rather than a
            # hardcoded model-capability table, because such a table is another
            # external fact that decays — see the deleted _MODEL_MIN_CACHEABLE.
            pass
        else:
            # Explicit disable: on Sonnet 5 an omitted thinking field runs
            # adaptive, so we must set it to hold the no-thinking floor.
            kwargs["thinking"] = {"type": "disabled"}
        kwargs.update(req.extra_params)
        return kwargs

    def count_tokens(self, req: LLMRequest) -> int:
        """Real token count for a request, via ``POST /v1/messages/count_tokens``.

        **Free — consumes no credits and no output tokens.** That is why the
        pre-run estimate is a mandatory pre-flight for a live run rather than an
        option: it costs nothing and it is the only input to the 1.2x spend
        ceiling that is measured rather than assumed.

        Deliberately does **not** pass through ``RequestBudget``. That ceiling
        bounds *billable* requests; charging a free call against it would spend
        the run's budget on its own pre-flight.
        """
        client = self._get_client()
        kwargs = self._build_kwargs(req)
        # count_tokens rejects generation-only params.
        for k in ("max_tokens", "stream", "thinking"):
            kwargs.pop(k, None)
        return int(client.messages.count_tokens(**kwargs).input_tokens)

    def complete(self, req: LLMRequest) -> LLMResponse:
        client = self._get_client()
        kwargs = self._build_kwargs(req)

        attempts: list[Attempt] = []
        last_exc: Exception | None = None
        for n in range(self.max_retries + 1):
            # Charge BEFORE issuing. The ceiling bounds requests attempted, not
            # requests already paid for, and it raises out of the retry loop so
            # a misclassified-retryable error cannot spin against it.
            if self.budget is not None:
                self.budget.charge(f"{req.model} attempt={n}")
            started = time.monotonic()
            try:
                msg = client.messages.create(**kwargs)
            except Exception as exc:  # normalise transport errors
                if self.budget is not None:
                    self.budget.record_failure()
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
