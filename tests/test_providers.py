"""Provider boundary: cache round-trip, key stability, mock sequencing."""

from __future__ import annotations

from tsql_eval.providers.base import Attempt, LLMRequest, LLMResponse, Usage
from tsql_eval.providers.cache import CachingProvider, request_key
from tsql_eval.providers.mock import MockProvider, Scenario


class _StubProvider:
    """Records how many times it was actually called."""

    name = "stub"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            content=[{"type": "text", "text": "hi"}],
            stop_reason="end_turn",
            model=req.model,
            usage=Usage(input_tokens=10, output_tokens=2),
            attempts=[Attempt(outcome="ok", usage=Usage(input_tokens=10, output_tokens=2))],
        )


def _req(**over) -> LLMRequest:
    base = {
        "model": "claude-sonnet-5",
        "system": "sys",
        "tools": [{"name": "t", "input_schema": {}}],
        "messages": [{"role": "user", "content": [{"type": "text", "text": "q"}]}],
    }
    base.update(over)
    return LLMRequest(**base)


def test_cache_hit_avoids_second_inner_call(tmp_path):
    stub = _StubProvider()
    cached = CachingProvider(stub, tmp_path / "replay")
    r = _req()
    a = cached.complete(r)
    b = cached.complete(r)  # identical request → served from disk
    assert stub.calls == 1
    assert cached.hits == 1 and cached.misses == 1
    assert a.content == b.content and a.usage.input_tokens == b.usage.input_tokens


def test_request_key_is_stable_and_sensitive():
    assert request_key(_req()) == request_key(_req())
    # Any change the model would see must change the key.
    assert request_key(_req()) != request_key(_req(system="other"))
    assert request_key(_req()) != request_key(_req(thinking="adaptive"))
    assert request_key(_req()) != request_key(
        _req(messages=[{"role": "user", "content": [{"type": "text", "text": "z"}]}])
    )


def test_cache_key_independent_of_dict_order():
    # Same content, different key insertion order in the tool dict.
    r1 = _req(tools=[{"name": "t", "input_schema": {"a": 1, "b": 2}}])
    r2 = _req(tools=[{"name": "t", "input_schema": {"b": 2, "a": 1}}])
    assert request_key(r1) == request_key(r2)


def test_mock_returns_turns_by_assistant_count():
    scen = Scenario(
        name="s",
        task_key="smoke:1",
        turns=[
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "0", "name": "list_tables", "input": {}}], "usage": {"input_tokens": 5, "output_tokens": 1}},
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}], "usage": {"input_tokens": 6, "output_tokens": 1}},
        ],
    )
    mock = MockProvider(scen)
    # 0 assistant turns so far → turn 0
    r0 = mock.complete(_req())
    assert r0.tool_uses and r0.tool_uses[0]["name"] == "list_tables"
    # 1 assistant turn present → turn 1
    r1 = mock.complete(_req(messages=[
        {"role": "user", "content": []},
        {"role": "assistant", "content": []},
    ]))
    assert r1.stop_reason == "end_turn"
    # Past the end → benign end_turn with no tools
    r2 = mock.complete(_req(messages=[
        {"role": "assistant", "content": []},
        {"role": "assistant", "content": []},
    ]))
    assert r2.stop_reason == "end_turn" and not r2.tool_uses


def test_mock_parses_retry_attempts():
    scen = Scenario(
        name="s",
        task_key="smoke:1",
        turns=[{
            "stop_reason": "tool_use",
            "content": [{"type": "tool_use", "id": "0", "name": "list_tables", "input": {}}],
            "usage": {"input_tokens": 5, "output_tokens": 1},
            "attempts": [
                {"outcome": "error", "error_type": "RateLimitError", "http_status": 429, "retry_after_s": 1.0},
                {"outcome": "ok"},
            ],
        }],
    )
    resp = MockProvider(scen).complete(_req())
    assert [a.outcome for a in resp.attempts] == ["error", "ok"]
    # Only the ok attempt carries usage; a failed call bills nothing.
    assert resp.attempts[0].usage is None
    assert resp.attempts[1].usage is not None and resp.attempts[1].usage.input_tokens == 5
