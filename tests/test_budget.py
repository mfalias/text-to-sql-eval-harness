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
