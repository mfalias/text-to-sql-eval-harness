"""The fixture-backed mock provider.

Stands in for the real Anthropic client behind the identical ``Provider``
interface, so a run produces genuine traces with no key and no network. The
mock's blast radius is deliberately tiny: it fabricates **only the model's
decisions** — the assistant content blocks and their synthetic token usage.
Everything downstream stays real:

* ``describe_tables`` runs against the real SQLite database, so real DDL and
  real BIRD descriptions land in the trace;
* a hallucinated table name is rejected by the *real* tool, so the recovery is
  genuine, not scripted;
* ``submit_sql`` output is scored by the real ``execute.py`` against the real
  gold database, so malformed / hallucinated-column errors are produced by the
  real scorer — fixtures never fabricate error strings.

A **scenario** is an ordered list of canned assistant turns for one task. The
mock returns the next turn by counting how many assistant turns are already in
``messages`` — turn *n* is served on the *n*-th call. The runner binds the
scenario for the current task before running the agent; that binding is the
only per-task state.

Synthetic usage is set by the fixture generator. It is
``usage_source: synthetic-mock`` in the run record and is never a measured
claim about any model.

  Corrected 2026-07-29: this previously said the synthetic usage was derived
  "from the real measured schema token sizes". Those sizes are not measured —
  the number audit found no artifact, script or method behind them anywhere in
  the repo, and deleted them from the plan. Nothing about the mock changes; the
  sentence was asserting a provenance the fixtures never had, which is the same
  class of error as quoting a mock figure as real.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .base import Attempt, LLMRequest, LLMResponse, Usage


@dataclass
class Scenario:
    """One task's scripted trajectory."""

    name: str
    task_key: str
    turns: list[dict[str, Any]]  # each: {stop_reason, content, usage, attempts?}

    @classmethod
    def load(cls, path: str | Path) -> Scenario:
        with open(path) as fh:
            doc = json.load(fh)
        return cls(name=doc["scenario"], task_key=doc["task_key"], turns=doc["turns"])


class MockProvider:
    """Returns canned assistant turns from the bound scenario, in order."""

    name = "mock"

    def __init__(self, scenario: Scenario | None = None) -> None:
        self.scenario = scenario

    def bind(self, scenario: Scenario) -> None:
        """Point the mock at the scenario for the task about to run."""
        self.scenario = scenario

    def complete(self, req: LLMRequest) -> LLMResponse:
        if self.scenario is None:
            raise RuntimeError("MockProvider.complete called with no scenario bound")

        idx = _assistant_turn_count(req.messages)
        turns = self.scenario.turns
        if idx >= len(turns):
            # The scenario ran out of scripted turns before the agent stopped.
            # Return a benign end-of-turn with no tool call so the loop ends
            # cleanly (this is how a turn-cap scenario that under-runs the cap
            # would still terminate — though our turn-cap fixtures over-run it).
            return LLMResponse(
                content=[{"type": "text", "text": ""}],
                stop_reason="end_turn",
                model=req.model,
                usage=Usage(),
                attempts=[Attempt(outcome="ok", usage=Usage())],
            )

        turn = turns[idx]
        usage = Usage.from_dict(turn.get("usage", {}))
        attempts = _attempts_for(turn, usage)
        return LLMResponse(
            content=turn["content"],
            stop_reason=turn.get("stop_reason", "tool_use"),
            model=req.model,
            usage=usage,
            attempts=attempts,
        )


def _assistant_turn_count(messages: list[dict[str, Any]]) -> int:
    return sum(1 for m in messages if m.get("role") == "assistant")


def _attempts_for(turn: dict[str, Any], usage: Usage) -> list[Attempt]:
    """Most turns are a single successful attempt. A fixture may declare an
    explicit ``attempts`` list to exercise the retry format — e.g. a transient
    429 followed by success. The terminal ``ok`` attempt's usage is the turn's
    usage; failed attempts carry none (nothing is billed on a failed call)."""
    if "attempts" in turn:
        out: list[Attempt] = []
        for a in turn["attempts"]:
            if a.get("outcome") == "ok":
                out.append(
                    Attempt(
                        outcome="ok",
                        latency_ms=a.get("latency_ms", 0.0),
                        usage=usage,
                    )
                )
            else:
                out.append(
                    Attempt(
                        outcome="error",
                        latency_ms=a.get("latency_ms", 0.0),
                        error_type=a.get("error_type"),
                        http_status=a.get("http_status"),
                        retry_after_s=a.get("retry_after_s"),
                    )
                )
        return out
    return [Attempt(outcome="ok", usage=usage)]
