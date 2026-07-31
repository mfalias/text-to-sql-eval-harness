"""Trace records — the durable artifact scoring and taxonomy consume.

Two things live here:

* ``Step`` — one model call: the request hash (its key into the replay cache),
  the transport ``attempts``, and the assistant response. Retries show up as
  multiple attempts on one step; usage is billed only from ``ok`` attempts.
* ``TaskTrace`` — one task's whole run: identity, the frozen config that
  produced it (model, prompt version, thinking mode), the full transcript, the
  per-step records, and the derived fields the taxonomy reads (final SQL, the
  tool-call sequence, which tables were requested, how the run stopped).

The trace is self-contained on purpose. Once it exists, *scoring* needs only
``final_sql`` + the gold query + the db, and *taxonomy* needs only the tool
sequence + final SQL + the execution outcome — neither calls a model. That is
what makes re-scoring and taxonomy iteration free: they re-read these files.

Scoring results are attached later by the runner (``scoring`` block) rather than
computed here, so re-scoring is a matter of rewriting that block against the
same immutable transcript.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..providers.base import Attempt, LLMResponse, Usage

#: Provenance ABSENT — the trace predates the `harness_sha` field, so no commit was
#: ever recorded for it. Deliberately distinct from `"unknown"`, which is provenance
#: AMBIGUOUS: the field was written and git could not answer (no repo, no git, a
#: tarball). Merging them would let a trace nobody ever asked about read as one that
#: was asked and came back empty. Neither is quotable, and the difference still
#: matters: `"unknown"` is a fact about a run, this is a fact about a file format.
#: Only `TaskTrace.read` may produce it; nothing writes it into a new trace.
NO_SHA_RECORDED = "no_sha_recorded"


@dataclass
class Step:
    request_sha256: str
    response: dict[str, Any]  # {content, stop_reason, model, usage, attempts}
    attempts: list[dict[str, Any]]

    @classmethod
    def from_response(cls, key: str, resp: LLMResponse) -> Step:
        return cls(
            request_sha256=key,
            response=resp.to_dict(),
            attempts=[a.to_dict() for a in resp.attempts],
        )

    def ok_usage(self) -> Usage:
        """Usage summed across the step's successful attempts (normally one)."""
        total = Usage()
        for a in self.attempts:
            att = Attempt.from_dict(a)
            if att.outcome == "ok" and att.usage is not None:
                total = _add(total, att.usage)
        return total


# Append-only schema. A written trace is immutable: never mutate an existing
# trace's transcript, steps, or config, and never repurpose a field's meaning.
# Re-scoring rewrites ONLY the `scoring` block against the same transcript;
# taxonomy re-reads these files and writes nothing here. Evolve the format by
# adding new optional fields (as `scoring` was), never by rewriting old ones.
@dataclass
class TaskTrace:
    # identity
    suite_id: str
    row_index: int
    question_id: int
    db_id: str
    difficulty: str
    # inputs
    question: str
    evidence: str
    # config that produced this trace
    provider: str
    model: str
    thinking: str
    prompt_version: str
    agent_version: str
    harness_sha: str
    turn_cap: int
    # what happened
    transcript: list[dict[str, Any]]  # full message list (system stored separately)
    system: str
    steps: list[Step]
    # derived for taxonomy
    final_sql: str | None
    tool_call_sequence: list[str]
    tables_requested: list[str]
    stop_condition: str  # "submitted" | "turn_cap" | "ended_no_sql"
    n_rounds: int
    # attached later by the runner
    scoring: dict[str, Any] | None = None

    @property
    def key(self) -> str:
        return f"{self.suite_id}:{self.row_index}"

    def total_usage(self) -> Usage:
        total = Usage()
        for s in self.steps:
            total = _add(total, s.ok_usage())
        return total

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    def write(self, out_dir: str | Path) -> Path:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{self.suite_id}_{self.row_index}.json"
        with open(path, "w") as fh:
            json.dump(self.to_dict(), fh, indent=2)
            fh.write("\n")
        return path

    @classmethod
    def read(cls, path: str | Path) -> TaskTrace:
        with open(path) as fh:
            d = json.load(fh)
        steps = [Step(**s) for s in d.pop("steps")]
        # A trace written before `harness_sha` existed has no provenance field at
        # all. That is NOT the same as `"unknown"`, which means the field was
        # written and git could not answer; this means nobody ever asked. Reusing
        # `"unknown"` would merge the two and quietly assert that a pre-field trace
        # was checked. See NO_SHA_RECORDED.
        #
        # Defaulted on READ only, never on the dataclass: constructing a TaskTrace
        # still requires `harness_sha`, so a writer cannot silently omit it and land
        # the sentinel on a new trace. Reading is widened; writing is not.
        d.setdefault("harness_sha", NO_SHA_RECORDED)
        return cls(steps=steps, **d)


def _add(a: Usage, b: Usage) -> Usage:
    return Usage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cache_creation_input_tokens=a.cache_creation_input_tokens
        + b.cache_creation_input_tokens,
        cache_read_input_tokens=a.cache_read_input_tokens + b.cache_read_input_tokens,
    )


def harness_sha(root: str | Path | None = None) -> str:
    """The harness commit the run was produced by, plus a dirty marker.

    The last of Now #2's carried-forward criteria (2026-07-24): a trace has to
    name the code that produced it, or a metric re-derived from it months later
    cannot be attributed to a version. Returns e.g. ``a1b2c3d`` or
    ``a1b2c3d-dirty``.

    ``-dirty`` matters more than the SHA. A clean SHA is reproducible; a dirty
    one says *this run cannot be reproduced from any commit*, which is exactly
    what a reader needs to know before quoting a number off it. Silently
    reporting the parent commit for a modified tree would be the actively
    misleading option.

    Never raises: a missing git, a tarball with no ``.git``, or a detached state
    all yield ``"unknown"``. A trace that cannot be written is worse than a trace
    whose provenance is honestly unknown.
    """
    cwd = str(root) if root else str(Path(__file__).resolve().parents[3])
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=cwd, capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
        if not sha:
            return "unknown"
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd, capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
        return f"{sha}-dirty" if dirty else sha
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        # Narrowed from a bare `except Exception` (2026-07-31, ruff BLE001). The
        # set is complete for this call: FileNotFoundError and PermissionError are
        # OSError; CalledProcessError and TimeoutExpired are SubprocessError; and
        # text=True can raise UnicodeDecodeError on unexpected bytes. Narrowed
        # rather than silenced with a noqa, but note the docstring's never-raises
        # contract is the load-bearing part — it is pinned by
        # test_harness_sha_never_raises_outside_a_repo, not by this tuple.
        return "unknown"
