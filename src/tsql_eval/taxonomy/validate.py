"""The hand-label validation harness — built now, run for real on the live run.

The taxonomy's *correctness* can only be established against independent,
human-assigned labels on real failures (the construction test proves the code
matches its author's intent, not that the rules are right). This module is the
turnkey machinery for that: load a hand-label file, compute agreement and a
confusion matrix against the engine, check the unclassified rate, and list the
residuals.

There is no funded key yet, so there are no real failures to label — the ≥100
hand-labelled validation at ≥90% agreement is deferred to the live `iter` run.
The functions here are exercised now on a tiny synthetic hand-label file in the
tests, so the harness itself is verified.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .labels import Label


def load_hand_labels(path: str | Path) -> dict[str, str]:
    """Read `docs/hand_labels.jsonl`: one `{task_key, label}` object per line."""
    out: dict[str, str] = {}
    p = Path(path)
    if not p.exists():
        return out
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        obj = json.loads(line)
        out[obj["task_key"]] = obj["label"]
    return out


@dataclass
class Agreement:
    n: int
    agree: int
    agreement_rate: float | None
    confusion: dict[str, dict[str, int]]  # hand_label -> engine_label -> count
    disagreements: list[dict[str, str]]

    def to_dict(self) -> dict[str, object]:
        return {
            "n": self.n,
            "agree": self.agree,
            "agreement_rate": self.agreement_rate,
            "confusion": self.confusion,
            "disagreements": self.disagreements,
        }


def agreement(
    engine_labels: dict[str, str], hand_labels: dict[str, str]
) -> Agreement:
    """Compare engine vs hand labels on the tasks that appear in both."""
    keys = sorted(set(engine_labels) & set(hand_labels))
    confusion: dict[str, dict[str, int]] = {}
    disagreements: list[dict[str, str]] = []
    agree = 0
    for k in keys:
        h, e = hand_labels[k], engine_labels[k]
        confusion.setdefault(h, {})
        confusion[h][e] = confusion[h].get(e, 0) + 1
        if h == e:
            agree += 1
        else:
            disagreements.append({"task_key": k, "hand": h, "engine": e})
    n = len(keys)
    return Agreement(
        n=n,
        agree=agree,
        agreement_rate=round(agree / n, 4) if n else None,
        confusion=confusion,
        disagreements=disagreements,
    )


def unclassified_rate(labels: list[str]) -> tuple[int, float | None]:
    n = len(labels)
    u = sum(1 for x in labels if x == Label.UNCLASSIFIED.value)
    return u, (round(u / n, 4) if n else None)


def label_counts(labels: list[str]) -> dict[str, int]:
    return dict(sorted(Counter(labels).items()))


def write_unclassified_md(
    residuals: list[dict[str, object]], path: str | Path
) -> Path:
    """List every unclassified failure individually — the PLAN requires each
    residual be named, not just counted."""
    lines = [
        "# Unclassified failures",
        "",
        (
            "Every task the taxonomy could not label, listed individually. A "
            "growing or >5% list is a signal to extend the rules, not to widen "
            "`unclassified`."
        ),
        "",
    ]
    if not residuals:
        lines.append("_None._")
    else:
        lines.append("| task | db | reason / evidence |")
        lines.append("|---|---|---|")
        for r in residuals:
            ev = json.dumps(r.get("evidence", {}), separators=(",", ":"))
            lines.append(f"| {r['key']} | {r.get('db_id','')} | `{ev}` |")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n")
    return p
