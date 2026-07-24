"""Cost accounting: cache multipliers and pricing-epoch snapshotting."""

from __future__ import annotations

import pytest

from tsql_eval.providers import pricing
from tsql_eval.providers.base import Usage


def test_plain_input_output_cost():
    rate = pricing.resolve_rate("claude-sonnet-5", "sonnet-5-intro-through-2026-08-31")
    # 1M input @ $2, 1M output @ $10.
    u = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert pricing.cost_usd(u, rate) == pytest.approx(12.0)


def test_cache_multipliers():
    rate = pricing.resolve_rate("claude-sonnet-5")
    # cache read ~0.1x, cache write ~1.25x of the input rate.
    read = pricing.cost_usd(Usage(cache_read_input_tokens=1_000_000), rate)
    write = pricing.cost_usd(Usage(cache_creation_input_tokens=1_000_000), rate)
    assert read == pytest.approx(0.1 * 2.0)
    assert write == pytest.approx(1.25 * 2.0)


def test_epoch_snapshot_differs():
    intro = pricing.resolve_rate("claude-sonnet-5", "sonnet-5-intro-through-2026-08-31")
    std = pricing.resolve_rate("claude-sonnet-5", "sonnet-5-standard")
    assert intro.input_per_mtok == 2.0 and std.input_per_mtok == 3.0
    d = intro.to_dict()
    assert d["pricing_epoch"] == "sonnet-5-intro-through-2026-08-31"
    assert "ends 2026-08-31" in d["note"]


def test_unknown_epoch_or_model_raises():
    with pytest.raises(KeyError):
        pricing.resolve_rate("claude-sonnet-5", "no-such-epoch")
    with pytest.raises(KeyError):
        pricing.resolve_rate("claude-nonexistent", pricing.DEFAULT_EPOCH)
