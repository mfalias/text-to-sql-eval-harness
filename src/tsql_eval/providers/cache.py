"""The replay cache — the piece that makes re-runs free and deterministic.

Every model call is content-addressed: the key is a SHA-256 over the canonical
request (``model``, ``system``, ``tools``, ``messages``, params). Because the
key is the *entire* prefix, replay is step-exact — the same prefix yields the
same recorded assistant turn, hence the same tool call, hence the same next
prefix. The whole trajectory replays without calling the inner provider.

This is why we replay recorded *outputs* rather than re-sampling: even at
temperature 0 the model is not deterministic, so the only way a re-run is
reproducible is to return what was recorded. A task re-run with an identical
prompt is a pure cache hit ($0, no inner call).

``CachingProvider`` wraps *any* ``Provider``. It does not know or care whether
the inner provider is the real Anthropic client or the fixture mock — that is
the whole point. In mock mode it is effectively pass-through, but it produces
byte-identical trace structure to a real run, so swapping in a live key later
changes nothing downstream.

Only *successful* responses are cached. A transport error (429, 5xx) is not a
function of the request, so caching it would be wrong; retries are the inner
provider's concern and are recorded per-call as ``attempts`` on the response
that eventually succeeds.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .base import LLMRequest, LLMResponse, Provider


def request_key(req: LLMRequest) -> str:
    """Stable content hash of a request. ``sort_keys`` + compact separators so
    dict ordering and whitespace never change the key; any real change to what
    the model sees does."""
    blob = json.dumps(req.canonical(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


class CachingProvider:
    """A ``Provider`` that serves recorded responses on a hit, and records on a
    miss. Wraps the real or mock provider transparently."""

    def __init__(self, inner: Provider, cache_dir: str | Path) -> None:
        self.inner = inner
        # Entries are namespaced by the *inner provider's* name, because the
        # request key deliberately hashes only what the model sees — model,
        # system, tools, messages, params — and a mock and a live client asked
        # the same question produce byte-identical keys.
        #
        # Without this split, a live run on a model the mock had already been
        # run against would hit fixture entries, replay authored responses, and
        # record them with `usage_source: live-api` and `quotable: true`. That
        # is a fabricated measurement wearing a real run's provenance, which is
        # the one failure this harness exists to make impossible. Found
        # 2026-07-28 while wiring the live path, before any live call.
        #
        # A directory split rather than a key change, so which entries are
        # fixtures is visible on disk rather than implied by a hash.
        self.inner_name = str(getattr(inner, "name", "unknown"))
        self.cache_dir = Path(cache_dir) / self.inner_name
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        # Per-instance counters so a run can report its own hit/miss split
        # without walking the cache directory.
        self.hits = 0
        self.misses = 0

    # The wrapper is itself a Provider; expose a name that reflects the inner.
    @property
    def name(self) -> str:
        return f"cached:{getattr(self.inner, 'name', 'unknown')}"

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def complete(self, req: LLMRequest) -> LLMResponse:
        key = request_key(req)
        path = self._path(key)
        if path.exists():
            self.hits += 1
            with open(path) as fh:
                entry = json.load(fh)
            return LLMResponse.from_dict(entry["response"])

        self.misses += 1
        resp = self.inner.complete(req)
        # Store request alongside response so a cache entry is self-describing
        # and auditable — you can see what prompt produced this recorded turn.
        entry = {
            "key": key,
            # Recorded so an entry is self-describing even if it is moved out
            # of its directory — provenance should not depend on file location
            # alone.
            "provider": self.inner_name,
            "request": req.canonical(),
            "response": resp.to_dict(),
        }
        tmp = path.with_suffix(".json.tmp")
        with open(tmp, "w") as fh:
            json.dump(entry, fh, indent=2)
            fh.write("\n")
        tmp.replace(path)  # atomic — a crash mid-write never leaves a half file
        return resp
