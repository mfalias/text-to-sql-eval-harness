"""The request ceiling — the guard that has to work before any live call.

These test the thing the cost kill-switch cannot: that a retry loop cannot
outrun the counter, and that the charge happens *before* the request is issued.
"""

from __future__ import annotations

import pytest

from tsql_eval.providers.anthropic_client import AnthropicClient
from tsql_eval.providers.base import LLMRequest
from tsql_eval.providers.budget import (
    RequestBudget,
    RequestBudgetExceeded,
    default_limit,
)


def _req(model: str = "claude-haiku-4-5") -> LLMRequest:
    return LLMRequest(
        model=model,
        system="s",
        tools=[],
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=16,
    )


class _AlwaysRetryable(Exception):
    status_code = 429


class _CountingClient:
    """Stands in for the SDK. Counts how many HTTP requests were actually
    attempted, so a test can assert the ceiling bit before the Nth one."""

    def __init__(self, *, fail_times: int = 0) -> None:
        self.calls = 0
        self.fail_times = fail_times
        self.messages = self

    def create(self, **kwargs: object) -> object:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise _AlwaysRetryable("rate limited")
        raise AssertionError("test should not reach a successful response")


def test_charge_happens_before_the_request_is_issued() -> None:
    """A ceiling of 0 must stop the very first request, not observe it."""
    client = _CountingClient()
    budget = RequestBudget(limit=0)
    provider = AnthropicClient(client=client, budget=budget)

    with pytest.raises(RequestBudgetExceeded):
        provider.complete(_req())

    assert client.calls == 0, "the ceiling let a request through before halting"
    assert budget.used == 0


def test_retries_consume_the_budget() -> None:
    """The failure mode this guard exists for: one complete() that retries.

    A per-call counter would see 1. The ceiling must see every HTTP attempt,
    so a run cannot burn N x max_retries requests against a limit of N.
    """
    client = _CountingClient(fail_times=99)
    budget = RequestBudget(limit=3)
    provider = AnthropicClient(client=client, budget=budget, max_retries=99)

    with pytest.raises(RequestBudgetExceeded):
        provider.complete(_req())

    assert client.calls == 3, "retry loop outran the ceiling"
    assert budget.used == 3
    assert budget.failed == 3
    assert budget.remaining == 0
    assert budget.to_dict()["exhausted"] is True


def test_failed_requests_are_not_refunded() -> None:
    """A request the API saw is spent, whether or not it succeeded."""
    client = _CountingClient(fail_times=1)
    budget = RequestBudget(limit=5)
    provider = AnthropicClient(client=client, budget=budget, max_retries=0)

    with pytest.raises(_AlwaysRetryable):
        provider.complete(_req())

    assert budget.used == 1
    assert budget.failed == 1
    assert budget.remaining == 4


def test_no_budget_means_no_ceiling() -> None:
    """The mock path passes no budget and must be unaffected."""
    client = _CountingClient(fail_times=1)
    provider = AnthropicClient(client=client, budget=None, max_retries=0)
    with pytest.raises(_AlwaysRetryable):
        provider.complete(_req())
    assert client.calls == 1


def test_default_limit_is_twice_expected() -> None:
    assert default_limit(2) == 12
    assert default_limit(30) == 180
    assert default_limit(200) == 1200
    # Equal to the structural max with zero retries (turn_cap 6), so it leaves
    # a normal run alone and bites only on retry churn.
    assert default_limit(30) == 30 * 6


# --- pre-run estimate + 1.2x spend ceiling (2026-07-30) --------------------
#
# The last of Now #2's live-only criteria, deferred 2026-07-24 because it
# governs real USD. Built against measured figures: the live smoke run of
# 2026-07-29 showed input per round rising ~1,013 -> ~4,869 tokens across three
# rounds, which is why the estimator applies a growth factor rather than a flat
# per-round count.


def _rate():
    from tsql_eval.providers.pricing import resolve_rate

    return resolve_rate("claude-haiku-4-5", "haiku-4-5-standard")


def test_estimate_scales_with_task_count():
    from tsql_eval.providers.spend import estimate_run_cost

    one = estimate_run_cost(n_tasks=1, first_round_input_tokens=1000, rate=_rate())
    two_hundred = estimate_run_cost(
        n_tasks=200, first_round_input_tokens=1000, rate=_rate()
    )
    assert two_hundred.usd == pytest.approx(one.usd * 200)
    assert one.usd > 0


def test_estimate_is_in_the_right_order_of_magnitude_for_iter():
    """Sanity-check against a real measurement rather than an invented target.

    The live `iter` run of 2026-07-30 cost $1.377684 for 200 tasks on Haiku 4.5,
    with a round-1 prompt of ~1,013 tokens. A tripwire is useless if it is out by
    an order of magnitude in either direction: too low and it aborts a healthy
    run, too high and it never fires.
    """
    from tsql_eval.providers.spend import estimate_run_cost

    est = estimate_run_cost(n_tasks=200, first_round_input_tokens=1013, rate=_rate())
    assert 0.5 < est.usd < 4.0, est.usd
    # And the real outcome must sit under the 1.2x ceiling it implies.
    assert 1.377684 <= est.usd * 1.2


def test_estimate_records_its_inputs():
    """An estimate whose assumptions are invisible cannot be argued with later."""
    from tsql_eval.providers.spend import estimate_run_cost

    d = estimate_run_cost(n_tasks=10, first_round_input_tokens=1000, rate=_rate()).to_dict()
    for k in ("n_tasks", "rounds_per_task", "input_tokens_per_round", "usd", "rate", "method"):
        assert k in d, k


def test_spend_tracker_aborts_past_the_ceiling():
    from tsql_eval.providers.spend import SpendCeilingExceeded, SpendTracker

    t = SpendTracker(estimate_usd=1.00, factor=1.2)
    t.charge(0.90)
    t.charge(0.29)  # 1.19 — still under
    assert t.spent == pytest.approx(1.19)
    with pytest.raises(SpendCeilingExceeded) as exc:
        t.charge(0.05)  # 1.24 > 1.20
    assert exc.value.ceiling == pytest.approx(1.20)
    assert exc.value.estimate == pytest.approx(1.00)


def test_spend_tracker_is_inert_without_an_estimate():
    """Mock runs have no estimate and no spend. The tracker must not fire on a
    zero estimate, or every mock run would abort on its first task."""
    from tsql_eval.providers.spend import SpendTracker

    t = SpendTracker(estimate_usd=0.0)
    for _ in range(50):
        t.charge(0.01)
    assert t.to_dict()["exceeded"] is False


def test_spend_ceiling_is_not_a_hard_cap_and_says_so():
    """Documented honestly: charge happens after a task, so the bound is spend
    incurred plus at most one more task. RequestBudget is the hard bound."""
    from tsql_eval.providers.spend import SpendCeilingExceeded, SpendTracker

    t = SpendTracker(estimate_usd=1.00, factor=1.2)
    with pytest.raises(SpendCeilingExceeded):
        t.charge(5.00)  # one oversized task blows straight through
    assert t.spent == pytest.approx(5.00)  # already spent — not prevented
