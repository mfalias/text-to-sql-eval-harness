"""Pre-run cost estimate and the 1.2x spend kill-switch.

The last live-only criterion from Now #2, deferred on 2026-07-24 because it
governs real USD and the mock has none. Built 2026-07-30 against measured
figures rather than the estimates it replaces.

**Two guards, deliberately different, neither replacing the other** — the
distinction is spelled out in ``budget.py`` and repeated here because the pair
only works if both are understood:

* ``RequestBudget`` counts HTTP requests *before* issuing them and assumes
  nothing about cost. It bounds a harness that has never run.
* This module compares **actual spend against a pre-run estimate** and aborts at
  ``1.2x``. It samples *after* money is spent, so it cannot bound a runaway loop
  — what it catches is a run that is systematically pricier than modelled: a
  bigger prompt than expected, a model priced differently than assumed, an agent
  taking more rounds per task than the estimate allowed.

``count_tokens`` is **free and consumes no credits**, so the estimate costs
nothing to produce. That is why it is a pre-flight rather than an option.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from .base import Usage
from .pricing import Rate, cost_usd

DEFAULT_OVERRUN_FACTOR = 1.2


class SpendCeilingExceeded(RuntimeError):
    """Raised when actual spend passes ``factor x`` the pre-run estimate.

    Carries the numbers so the runner records them on the partial run record
    instead of reporting a bare failure — same contract as
    ``RequestBudgetExceeded``.
    """

    def __init__(self, spent: float, ceiling: float, estimate: float) -> None:
        self.spent = spent
        self.ceiling = ceiling
        self.estimate = estimate
        super().__init__(
            f"spend ceiling reached: ${spent:.6f} of ${ceiling:.6f} "
            f"(1.2x the ${estimate:.6f} pre-run estimate). "
            f"Nothing further was requested."
        )


class TokenCounter(Protocol):
    """Just enough of a provider to count tokens, so the estimator is testable
    without a network or a key."""

    def count_tokens(self, *, system: str, tools: list[dict[str, Any]], text: str) -> int: ...


@dataclass(frozen=True)
class Estimate:
    """A pre-run cost estimate, with every input recorded.

    The inputs are stored because an estimate whose assumptions are invisible
    cannot be argued with later — and this one *will* be wrong in some direction,
    which is the entire reason the 1.2x tracker exists.
    """

    n_tasks: int
    rounds_per_task: int
    input_tokens_per_round: int
    output_tokens_per_round: int
    usd: float
    rate: Rate

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_tasks": self.n_tasks,
            "rounds_per_task": self.rounds_per_task,
            "input_tokens_per_round": self.input_tokens_per_round,
            "output_tokens_per_round": self.output_tokens_per_round,
            "usd": round(self.usd, 6),
            "rate": self.rate.to_dict(),
            "method": (
                "count_tokens on the real first-round prompt x rounds x tasks; "
                "output tokens from the measured live mean"
            ),
        }


def estimate_run_cost(
    *,
    n_tasks: int,
    first_round_input_tokens: int,
    rate: Rate,
    rounds_per_task: int = 3,
    output_tokens_per_round: int = 100,
    schema_growth_factor: float = 2.0,
) -> Estimate:
    """Estimate a run's cost from a real token count of the first-round prompt.

    ``schema_growth_factor`` accounts for the prompt growing as tool results
    accumulate — measured on 2026-07-29, input per round rose from ~1,013 to
    ~4,869 tokens across three rounds, so later rounds dominate. A flat
    per-round figure would under-estimate by roughly the factor applied here.
    Deliberately crude: this is a tripwire, not an accounting system, and an
    estimate that is confidently wrong is worse than one that is openly rough.
    """
    if n_tasks <= 0:
        raise ValueError("n_tasks must be positive")
    mean_input = int(first_round_input_tokens * schema_growth_factor)
    usage = Usage(
        input_tokens=mean_input * rounds_per_task * n_tasks,
        output_tokens=output_tokens_per_round * rounds_per_task * n_tasks,
    )
    return Estimate(
        n_tasks=n_tasks,
        rounds_per_task=rounds_per_task,
        input_tokens_per_round=mean_input,
        output_tokens_per_round=output_tokens_per_round,
        usd=cost_usd(usage, rate),
        rate=rate,
    )


@dataclass
class SpendTracker:
    """Accumulates actual spend and refuses to continue past ``factor x`` estimate.

    ``charge`` is called *after* each task, so the bound is on spend already
    incurred plus at most one further task — not a hard cap. That is inherent to
    sampling after the fact and is precisely why ``RequestBudget`` exists
    alongside it.
    """

    estimate_usd: float
    factor: float = DEFAULT_OVERRUN_FACTOR
    spent: float = 0.0

    @property
    def ceiling(self) -> float:
        return self.estimate_usd * self.factor

    def charge(self, usd: float) -> None:
        self.spent += usd
        if self.estimate_usd > 0 and self.spent > self.ceiling:
            raise SpendCeilingExceeded(self.spent, self.ceiling, self.estimate_usd)

    def to_dict(self) -> dict[str, Any]:
        return {
            "estimate_usd": round(self.estimate_usd, 6),
            "factor": self.factor,
            "ceiling_usd": round(self.ceiling, 6),
            "spent_usd": round(self.spent, 6),
            "headroom_usd": round(max(0.0, self.ceiling - self.spent), 6),
            "exceeded": self.estimate_usd > 0 and self.spent > self.ceiling,
        }
