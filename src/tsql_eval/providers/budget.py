"""A hard ceiling on outbound HTTP requests per run.

This is deliberately **not** the cost kill-switch. The two guard different
failure modes and neither substitutes for the other:

* The ``1.2x`` spend tracker compares actual USD against a pre-run
  ``count_tokens`` estimate. It assumes the harness behaves roughly as modelled
  — it samples cost *after* calls return, so it detects a run that is
  systematically pricier than expected.
* This ceiling counts **HTTP requests, including retries**, and refuses the
  next one the moment the count is reached. It assumes nothing. A retry loop
  that misclassifies a permanent error as retryable, or an agent loop that
  fails to terminate, can issue requests far faster than a cost check samples
  — and every one of them is billable.

The distinction matters most the first time live code executes at all: a cost
tracker guards a harness known to work, while this guards one that has never
run. Charge happens *before* the request is issued, so the ceiling is a bound
on requests *attempted*, never on requests already paid for.

It is permanent, not a bring-up scaffold. Removing it would mean the only thing
standing between a bug and an unbounded bill is a check that samples after the
money is spent.
"""

from __future__ import annotations

from dataclasses import dataclass, field


class RequestBudgetExceeded(RuntimeError):
    """Raised when a run tries to issue more HTTP requests than its ceiling.

    Carries the counts so the runner can record them on the partial run record
    rather than reporting a bare failure.
    """

    def __init__(self, used: int, limit: int) -> None:
        self.used = used
        self.limit = limit
        super().__init__(
            f"request ceiling reached: {used} of {limit} HTTP requests used. "
            f"Run halted before issuing another. This is a hard stop, not a cost "
            f"estimate — see providers/budget.py."
        )


@dataclass
class RequestBudget:
    """Counts outbound HTTP requests and halts the run at ``limit``.

    ``charge()`` is called once per HTTP attempt — so a ``complete()`` that
    retries four times consumes five, not one. That is the point: retries are
    exactly what a per-call counter would miss.
    """

    limit: int
    used: int = 0
    #: Requests that were charged and then failed at the transport layer. Not
    #: refunded — a failed request is still a request the API saw — but tracked
    #: separately so a ceiling hit driven by retry churn is legible afterwards.
    failed: int = 0
    _history: list[str] = field(default_factory=list, repr=False)

    def charge(self, note: str = "") -> None:
        """Reserve one request. Raises before the caller issues it."""
        if self.used >= self.limit:
            raise RequestBudgetExceeded(self.used, self.limit)
        self.used += 1
        if note:
            self._history.append(note)

    def record_failure(self) -> None:
        self.failed += 1

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)

    def to_dict(self) -> dict[str, int | bool]:
        return {
            "limit": self.limit,
            "used": self.used,
            "failed": self.failed,
            "remaining": self.remaining,
            "exhausted": self.used >= self.limit,
        }


def default_limit(n_tasks: int, *, expected_rounds_per_task: int = 3) -> int:
    """Two times the expected request count for a run of this size.

    ``expected_rounds_per_task`` is the *typical* number of model calls a task
    takes, not the cap. The agent's ``turn_cap`` of 6 bounds each task's rounds,
    so with the default this returns ``6 * n_tasks`` — equal to the structural
    maximum with zero retries. It therefore leaves normal runs untouched and
    bites precisely on retry churn, which is the unbounded case.
    """
    return 2 * n_tasks * expected_rounds_per_task
