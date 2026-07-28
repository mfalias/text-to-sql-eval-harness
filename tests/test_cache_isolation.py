"""Mock and live cache entries must never be reachable from each other.

The request key hashes only what the model sees, so a mock and a real client
asked the same question produce identical keys. If they shared a cache
namespace, a live run on a previously-mocked model would replay fixture
responses and record them as measured — a fabricated number carrying a real
run's provenance. These tests pin the isolation that prevents it.
"""

from __future__ import annotations

from pathlib import Path

from tsql_eval.providers.base import LLMRequest, LLMResponse, Usage
from tsql_eval.providers.cache import CachingProvider, request_key


def _req() -> LLMRequest:
    return LLMRequest(
        model="claude-sonnet-5",
        system="you are a sql agent",
        tools=[],
        messages=[{"role": "user", "content": "how many singers?"}],
        max_tokens=64,
    )


class _StubProvider:
    """Returns a marker so a test can tell which provider served a response."""

    def __init__(self, name: str, marker: str) -> None:
        self.name = name
        self.marker = marker
        self.calls = 0

    def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            content=[{"type": "text", "text": self.marker}],
            stop_reason="end_turn",
            model=req.model,
            usage=Usage(input_tokens=1, output_tokens=1),
            attempts=[],
        )


def test_identical_requests_hash_identically_across_providers(tmp_path: Path) -> None:
    """The premise: the key alone does NOT separate mock from live."""
    assert request_key(_req()) == request_key(_req())


def test_live_run_does_not_read_mock_entries(tmp_path: Path) -> None:
    """The failure this guards: fixture data surfacing inside a live run."""
    mock = _StubProvider("mock", "FIXTURE")
    live = _StubProvider("anthropic", "REAL")

    cached_mock = CachingProvider(mock, tmp_path)
    first = cached_mock.complete(_req())
    assert first.content[0]["text"] == "FIXTURE"
    assert cached_mock.misses == 1

    # Same request, same model, different provider. Must NOT hit the mock entry.
    cached_live = CachingProvider(live, tmp_path)
    second = cached_live.complete(_req())

    assert second.content[0]["text"] == "REAL", "live run replayed a fixture"
    assert cached_live.hits == 0, "live run read the mock's cache namespace"
    assert cached_live.misses == 1
    assert live.calls == 1, "the live provider was never actually called"


def test_each_provider_keeps_its_own_replay(tmp_path: Path) -> None:
    """Isolation must not cost determinism: replay still works per provider."""
    live = _StubProvider("anthropic", "REAL")
    c1 = CachingProvider(live, tmp_path)
    c1.complete(_req())
    assert live.calls == 1

    c2 = CachingProvider(_StubProvider("anthropic", "SHOULD-NOT-BE-CALLED"), tmp_path)
    resp = c2.complete(_req())
    assert c2.hits == 1
    assert resp.content[0]["text"] == "REAL"


def test_entries_are_namespaced_on_disk(tmp_path: Path) -> None:
    """Which entries are fixtures should be visible, not inferred from a hash."""
    CachingProvider(_StubProvider("mock", "FIXTURE"), tmp_path).complete(_req())
    CachingProvider(_StubProvider("anthropic", "REAL"), tmp_path).complete(_req())

    assert (tmp_path / "mock").is_dir()
    assert (tmp_path / "anthropic").is_dir()
    key = request_key(_req())
    assert (tmp_path / "mock" / f"{key}.json").exists()
    assert (tmp_path / "anthropic" / f"{key}.json").exists()
