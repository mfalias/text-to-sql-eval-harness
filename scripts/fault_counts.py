#!/usr/bin/env python3
"""Re-derive the co-occurring-fault table behind criterion 3's stated ceiling.

Offline, no model, no spend — same property as the taxonomy itself.

The criterion-3 ceiling argument is that single-primary-label scoring cannot
approach 90% agreement on this corpus, because most real failures carry more
than one structural fault at once and "exactly one primary label" then forces a
choice that precedence makes deterministically and a human makes by salience.

That argument is only worth anything if the table under it is reproducible, so
this script computes it from the stored traces and the gold SQL rather than from
a number written down once. **Fault counts are derived from SQL structure
alone** — they never read a label — so this half of the evidence is independent
of the hand labels and of their provenance caveat.

A "fault" is a difference from gold in one of four dimensions:

    joins/tables (incl. join shape) · aggregation · filters · projection

A row is **structural** if it reaches the structural-diff step of the precedence
at all — i.e. it produced SQL, gold is not disputed and runs, the prediction
parses and executes, and it is not empty-where-gold-has-rows. Rows that fail
earlier (no SQL, disputed gold, syntax, hallucinated identifier, timeout, empty
result) are excluded: the four signature comparisons say nothing about them.
That exclusion is why the structural denominator is smaller than the pooled
failure count, and reporting the smaller one is the point.

Usage:
    ./.venv/bin/python scripts/fault_counts.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.report.trace import TaskTrace
from tsql_eval.taxonomy import sqlanalysis as sa
from tsql_eval.taxonomy.catalog import load_catalog
from tsql_eval.taxonomy.classify import Execution, classify

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
DISPUTES = ROOT / "corpus-manifest" / "gold_disputes.json"
HAND_LABELS = ROOT / "docs" / "hand_labels.jsonl"
OUT = ROOT / "evidence" / "fault-counts.json"

RUNS = ["live-iter-20260730", "live-smoke-20260729"]

# The labels a structural row can end up with. Used as a consistency check, not
# as the definition — if a row we call structural lands outside this set, our
# gate has drifted from classify.py's precedence and the run says so loudly
# rather than quietly reporting a wrong denominator.
STRUCTURAL_LABELS = {
    "bad_join",
    "wrong_aggregation",
    "wrong_filter",
    "wrong_projection",
    "unclassified",
}

DIFFICULTIES = ["simple", "moderate", "challenging"]


def load_disputes(path: Path) -> set[int]:
    if not path.exists():
        return set()
    return {int(d["question_id"]) for d in json.loads(path.read_text()).get("disputes", [])}


def load_hand_labels(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        rec = json.loads(line)
        out[rec["task_key"]] = rec["label"]
    return out


def execution_of(execd: dict[str, Any] | None) -> Execution:
    if execd is None:
        return Execution(False, None, None, True, None)
    p, g = execd["pred"], execd["gold"]
    return Execution(
        pred_ok=p["ok"],
        pred_error=p.get("error"),
        pred_rowcount=p.get("rowcount"),
        gold_ok=g["ok"],
        gold_rowcount=g.get("rowcount"),
    )


def fault_dimensions(pred_sql: str, gold_sql: str) -> list[str] | None:
    """Which of the four dimensions differ from gold. None if either side is
    unparseable, in which case the row is not structural."""
    try:
        ps = sa.signatures(sa.parse(pred_sql))
        gs = sa.signatures(sa.parse(gold_sql))
    except sa.ParseError:
        return None
    faults = []
    if ps.joins != gs.joins or ps.tables != gs.tables or ps.join_shape != gs.join_shape:
        faults.append("joins")
    if ps.agg != gs.agg:
        faults.append("aggregation")
    if ps.filters != gs.filters:
        faults.append("filters")
    if ps.projection != gs.projection:
        faults.append("projection")
    return faults


def collect() -> tuple[list[dict[str, Any]], list[str]]:
    dev = {r["question_id"]: r for r in json.loads(DEV_JSON.read_text())}
    disputes = load_disputes(DISPUTES)
    catalog_cache: dict[str, dict[str, set[str]]] = {}
    rows: list[dict[str, Any]] = []
    anomalies: list[str] = []

    for run_id in RUNS:
        task_dir = ROOT / "runs" / run_id / "tasks"
        if not task_dir.exists():
            raise SystemExit(f"missing run: {task_dir}")
        for p in sorted(task_dir.glob("*.json")):
            tr = TaskTrace.read(p)
            scoring = tr.scoring or {}
            if scoring.get("ex") != 0:
                continue  # passes are not failures; nothing to classify

            gold = dev[tr.question_id]["SQL"]
            cat = catalog_cache.setdefault(tr.db_id, load_catalog(CORPUS, tr.db_id))
            ex = execution_of(scoring.get("execution"))
            label = classify(
                final_sql=tr.final_sql,
                gold_sql=gold,
                catalog=cat,
                execution=ex,
                question_id=tr.question_id,
                disputes=disputes,
            ).label.value

            # Mirror classify.py's precedence gates 1-7. Kept explicit rather
            # than inferred from the label, because `unclassified` is reachable
            # both from the structural residual and from an engine error outside
            # the class map — reading the label alone would merge the two.
            structural = (
                tr.final_sql is not None
                and tr.question_id not in disputes
                and ex.gold_ok
                and ex.pred_ok
                and not (ex.pred_rowcount == 0 and (ex.gold_rowcount or 0) > 0)
            )
            faults = (
                fault_dimensions(tr.final_sql, gold)
                if structural and tr.final_sql is not None
                else None
            )
            if faults is None:
                structural = False

            if structural and label not in STRUCTURAL_LABELS:
                anomalies.append(
                    f"{tr.key}: gate says structural, engine label is {label!r}"
                )

            rows.append(
                {
                    "key": tr.key,
                    "run": run_id,
                    "difficulty": tr.difficulty,
                    "label": label,
                    "structural": structural,
                    "faults": faults,
                    "n_faults": len(faults) if faults is not None else None,
                }
            )
    return rows, anomalies


def main() -> None:
    rows, anomalies = collect()
    hand = load_hand_labels(HAND_LABELS)
    structural = [r for r in rows if r["structural"]]

    by_difficulty = {}
    for d in DIFFICULTIES:
        sel = [r for r in structural if r["difficulty"] == d]
        if not sel:
            continue
        multi = [r for r in sel if r["n_faults"] >= 2]
        by_difficulty[d] = {
            "n": len(sel),
            "mean_faults": round(sum(r["n_faults"] for r in sel) / len(sel), 2),
            "exactly_1": sum(1 for r in sel if r["n_faults"] == 1),
            "two_or_more": len(multi),
            "pct_2plus": round(100 * len(multi) / len(sel), 1),
        }
    multi_all = [r for r in structural if r["n_faults"] >= 2]
    totals = {
        "n": len(structural),
        "mean_faults": round(sum(r["n_faults"] for r in structural) / len(structural), 2),
        "exactly_1": sum(1 for r in structural if r["n_faults"] == 1),
        "two_or_more": len(multi_all),
        "pct_2plus": round(100 * len(multi_all) / len(structural), 1),
    }

    # Agreement against fault count. Uses the hand labels, so this half inherits
    # their provenance caveat — the table above does not.
    agreement_by_faults = {}
    for k in sorted({r["n_faults"] for r in structural}):
        sel = [r for r in structural if r["n_faults"] == k and r["key"] in hand]
        if not sel:
            continue
        agree = sum(1 for r in sel if hand[r["key"]] == r["label"])
        agreement_by_faults[k] = {
            "n": len(sel),
            "agree": agree,
            "rate": round(100 * agree / len(sel), 1),
        }

    labelled = [r for r in rows if r["key"] in hand]
    overall_agree = sum(1 for r in labelled if hand[r["key"]] == r["label"])

    doc = {
        "generated_by": "scripts/fault_counts.py",
        "runs": RUNS,
        "pooled_failures": len(rows),
        "structural_rows": len(structural),
        "non_structural_rows": len(rows) - len(structural),
        "non_structural_by_label": _counts(
            [r["label"] for r in rows if not r["structural"]]
        ),
        "fault_definition": ["joins/tables/join_shape", "aggregation", "filters", "projection"],
        "by_difficulty": by_difficulty,
        "totals": totals,
        "agreement_by_fault_count": agreement_by_faults,
        "overall_agreement": {
            "n": len(labelled),
            "agree": overall_agree,
            "rate": round(100 * overall_agree / len(labelled), 2) if labelled else None,
        },
        "gate_anomalies": anomalies,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2) + "\n")

    print(f"pooled failures      : {doc['pooled_failures']}")
    print(f"structural rows      : {doc['structural_rows']}")
    print(f"non-structural       : {doc['non_structural_rows']}  {doc['non_structural_by_label']}")
    print()
    print(f"{'difficulty':<14}{'n':>4}{'mean':>7}{'=1':>5}{'>=2':>6}{'%2+':>8}")
    for d, v in by_difficulty.items():
        print(
            f"{d:<14}{v['n']:>4}{v['mean_faults']:>7}{v['exactly_1']:>5}"
            f"{v['two_or_more']:>6}{v['pct_2plus']:>7}%"
        )
    print(
        f"{'ALL':<14}{totals['n']:>4}{totals['mean_faults']:>7}{totals['exactly_1']:>5}"
        f"{totals['two_or_more']:>6}{totals['pct_2plus']:>7}%"
    )
    print()
    print("agreement by fault count (uses hand labels):")
    for k, v in agreement_by_faults.items():
        print(f"  {k} fault(s): {v['agree']}/{v['n']} = {v['rate']}%")
    print(f"\noverall agreement    : {overall_agree}/{len(labelled)} = {doc['overall_agreement']['rate']}%")
    if anomalies:
        print(f"\n!! GATE ANOMALIES ({len(anomalies)}) — the structural gate has drifted:")
        for a in anomalies:
            print(f"   {a}")
    print(f"\nwrote {OUT.relative_to(ROOT)}")


def _counts(labels: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in labels:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


if __name__ == "__main__":
    main()
