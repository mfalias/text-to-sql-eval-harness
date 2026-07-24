"""Pricing and cost accounting.

Cost is read straight from trace usage — the *same* code path whether that
usage is the mock's synthetic numbers now or the real API's numbers the moment
a key exists. So the smoke-suite cost estimate becomes a real calculation with
no plumbing change; only the numbers stop being synthetic.

Prices are dated. Sonnet 5 runs on introductory pricing that ends 2026-08-31,
so a run record must snapshot both the ``pricing_epoch`` label *and* the actual
rates applied — otherwise a run scored today becomes uninterpretable once the
intro period lapses. ``price()`` returns the resolved rate table so the runner
can store it verbatim.

Cache accounting follows the published multipliers: a cache *read* costs ~0.1x
base input, a cache *write* ~1.25x (5-minute TTL). ``input_tokens`` is the
uncached remainder only, so total input cost is
``input + 1.25*cache_creation + 0.1*cache_read`` at the input rate.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import Usage

# rate = ($ per input MTok, $ per output MTok)
_PRICING: dict[str, dict[str, object]] = {
    "sonnet-5-intro-through-2026-08-31": {
        "note": "Sonnet 5 introductory pricing; ends 2026-08-31.",
        "models": {"claude-sonnet-5": (2.00, 10.00)},
    },
    "sonnet-5-standard": {
        "note": "Sonnet 5 standard pricing after intro period.",
        "models": {"claude-sonnet-5": (3.00, 15.00)},
    },
    "opus-4-8-standard": {
        "note": "Opus 4.8 standard pricing.",
        "models": {"claude-opus-4-8": (5.00, 25.00)},
    },
    "haiku-4-5-standard": {
        "note": "Haiku 4.5 standard pricing.",
        "models": {"claude-haiku-4-5": (1.00, 5.00)},
    },
}

# Default epoch for the nominal specimen model. Explicit so it is a recorded,
# reviewable choice rather than an implicit "latest".
DEFAULT_EPOCH = "sonnet-5-intro-through-2026-08-31"

_CACHE_WRITE_MULT = 1.25
_CACHE_READ_MULT = 0.10


@dataclass(frozen=True)
class Rate:
    model: str
    epoch: str
    input_per_mtok: float
    output_per_mtok: float
    note: str

    def to_dict(self) -> dict[str, object]:
        return {
            "model": self.model,
            "pricing_epoch": self.epoch,
            "input_per_mtok": self.input_per_mtok,
            "output_per_mtok": self.output_per_mtok,
            "note": self.note,
        }


def resolve_rate(model: str, epoch: str = DEFAULT_EPOCH) -> Rate:
    if epoch not in _PRICING:
        raise KeyError(f"unknown pricing epoch: {epoch}")
    models = _PRICING[epoch]["models"]  # type: ignore[index]
    if model not in models:  # type: ignore[operator]
        raise KeyError(f"model {model} not priced in epoch {epoch}")
    inp, out = models[model]  # type: ignore[index]
    return Rate(
        model=model,
        epoch=epoch,
        input_per_mtok=inp,
        output_per_mtok=out,
        note=str(_PRICING[epoch]["note"]),
    )


def cost_usd(usage: Usage, rate: Rate) -> float:
    """USD for one usage total under a rate. Cache reads/writes priced at their
    multipliers off the input rate."""
    input_units = (
        usage.input_tokens
        + _CACHE_WRITE_MULT * usage.cache_creation_input_tokens
        + _CACHE_READ_MULT * usage.cache_read_input_tokens
    )
    return (
        input_units / 1_000_000 * rate.input_per_mtok
        + usage.output_tokens / 1_000_000 * rate.output_per_mtok
    )
