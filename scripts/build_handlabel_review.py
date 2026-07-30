#!/usr/bin/env python3
"""Build the blind hand-label review file for the taxonomy validation.

The ≥100-hand-labelled-failures criterion needs labels assigned **independently
of the engine**, so this writes one row per failure with the automated label
**withheld**. Anchoring on the engine's answer would make the agreement figure
measure agreement-with-itself.

**Output is deliberately gitignored.** Rows carry BIRD questions, gold SQL and
result values, and this repo's rule is that it never redistributes the CC BY-SA
corpus (`evidence/README.md`: metadata only, no SQL text). The *labels* that come
back are metadata and are committed, at `docs/hand_labels.jsonl`.

Usage:
    ./.venv/bin/python scripts/build_handlabel_review.py --run live-iter-20260730 \
                                                          --run live-smoke-20260729
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.scoring.execute import connect_readonly, run_query
from tsql_eval.taxonomy import sqlanalysis as sa
from tsql_eval.taxonomy.labels import DESCRIPTIONS, Label

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
OUT_DIR = ROOT / "handlabel"
SAMPLE_ROWS = 3
CELL_CAP = 200


def _fmt_rows(rows: frozenset | None, error: str | None) -> str:
    """Render a sample of the result set the metric actually compares.

    ``rows`` is a frozenset, because that is the metric's view: row order and
    duplicate rows are collapsed (see scoring/execute.py). **Column order inside
    each row is preserved**, so a projection-order difference is visible here;
    a pure row-ordering difference is not, and the legend says so.
    """
    if error:
        return f"ERROR: {error}"
    if rows is None:
        return "(not executed)"
    if not rows:
        return "(0 rows)"
    ordered = sorted(rows, key=lambda r: tuple(str(v) for v in r))
    out = [
        " | ".join("NULL" if v is None else str(v) for v in r)
        for r in ordered[:SAMPLE_ROWS]
    ]
    s = "; ".join(out)
    if len(rows) > SAMPLE_ROWS:
        s += f"  …(+{len(rows) - SAMPLE_ROWS} more distinct rows)"
    return s[:CELL_CAP]


def _exec(db: Path, sql: str | None):
    """(rows, error) for one query, read-only and SELECT-only."""
    if sql is None:
        return None, None
    import time
    conn = connect_readonly(db)
    try:
        o = run_query(conn, sql, deadline=time.monotonic() + 30.0)
        return o.rows, o.error
    finally:
        conn.close()


def _ambiguity(pred_sql: str | None, gold_sql: str, pred_rows: int | None,
               gold_rows: int | None, pred_error: str | None) -> tuple[str, str]:
    """Flag only cases where the *right answer* is genuinely debatable.

    Deliberately narrow. A first pass flagged 94 of 114 by treating any
    multi-dimensional difference as ambiguous — but real model SQL routinely
    differs from gold on two or three dimensions at once, and the label set has a
    documented precedence for exactly that. Flagging 82% of rows tells a labeller
    nothing about where to spend attention.

    What is left is the four cases where a careful labeller could reasonably
    disagree with *any* fixed rule:

    1. gold itself returns nothing or errors — a `gold_disputed` candidate;
    2. zero rows returned *and* a structural difference — the label set puts
       `empty_result` ahead of the structural diffs, and that ordering is a
       judgement call rather than a fact;
    3. identical to gold on joins, aggregation, filters *and* projection, yet
       wrong — nothing in the set obviously fits;
    4. one of the two queries will not parse.

    None of these reveals the engine's label; each states something a labeller
    would see anyway from the two queries and the two result sets.
    """
    if pred_sql is None:
        return "", ""
    if gold_rows == 0 or gold_rows is None:
        return "Y", "gold itself returns no rows or failed — is gold at fault here?"
    if pred_error:
        return "", ""
    try:
        ps, gs = sa.signatures(sa.parse(pred_sql)), sa.signatures(sa.parse(gold_sql))
    except sa.ParseError:
        return "Y", "one of the two queries does not parse cleanly"
    diffs: list[str] = []
    if ps.joins != gs.joins or ps.tables != gs.tables:
        diffs.append("tables/joins")
    if ps.agg != gs.agg:
        diffs.append("aggregation/order")
    if ps.filters != gs.filters:
        diffs.append("filters")
    if ps.projection != gs.projection:
        diffs.append("projection")
    if pred_rows == 0 and diffs:
        return "Y", (
            f"returns 0 rows AND differs on {', '.join(diffs)} — "
            "'empty result' and the structural fault are both defensible"
        )
    if not diffs:
        return "Y", "identical to gold on joins, aggregation, filters and projection, yet wrong"
    return "", ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="append", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    dev = {r["question_id"]: r for r in json.loads(DEV_JSON.read_text())}
    OUT_DIR.mkdir(exist_ok=True)
    out_path = Path(args.out) if args.out else OUT_DIR / "review-114-failures.csv"

    rows_out = []
    n_care = 0
    for run_id in args.run:
        run_dir = ROOT / "runs" / run_id
        record = json.loads((run_dir / "run.json").read_text())
        for r in record["rows"]:
            if r["ex"] != 0:
                continue
            rec = dev[r["question_id"]]
            trace = json.loads(
                (run_dir / "tasks" / f"{r['key'].replace(':', '_')}.json").read_text()
            )
            pred_sql = trace.get("final_sql")
            db = CORPUS / r["db_id"] / f"{r['db_id']}.sqlite"
            g_rows, g_err = _exec(db, rec["SQL"])
            p_rows, p_err = _exec(db, pred_sql)
            care, why = _ambiguity(
                pred_sql, rec["SQL"],
                len(p_rows) if p_rows is not None else None,
                len(g_rows) if g_rows is not None else None,
                p_err,
            )
            n_care += care == "Y"
            rows_out.append({
                "row": len(rows_out) + 1,
                "run": run_id,
                "task_key": r["key"],
                "db": r["db_id"],
                "difficulty": r["difficulty"],
                "question": rec["question"],
                "hint_evidence": rec.get("evidence", ""),
                "gold_sql": rec["SQL"],
                "predicted_sql": pred_sql or "(no SQL produced)",
                "predicted_error": p_err or "",
                "gold_rowcount": len(g_rows) if g_rows is not None else "",
                "pred_rowcount": len(p_rows) if p_rows is not None else "",
                "expected_result": _fmt_rows(g_rows, g_err),
                "actual_result": _fmt_rows(p_rows, p_err),
                "needs_care": care,
                "needs_care_why": why,
                "YOUR_LABEL": "",
                "YOUR_NOTES": "",
            })

    with open(out_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows_out[0].keys()))
        w.writeheader()
        w.writerows(rows_out)

    legend = OUT_DIR / "LABELS.md"
    legend.write_text(
        "# The eleven labels — put exactly one in `YOUR_LABEL`\n\n"
        "Assign the label you think is right from the question, the two queries and\n"
        "the two result sets. The engine's label is **withheld on purpose**: if you\n"
        "see it first, the agreement figure measures agreement with itself.\n\n"
        "Use `unclassified` if none fits — an honest residual is a finding, and a\n"
        "forced label is not.\n\n"
        + "".join(
            f"- **`{lab.value}`** — {DESCRIPTIONS[lab]}\n" for lab in Label
        )
        + "\n`needs_care = Y` means more than one label is defensible, or gold itself\n"
        "looks suspect. The reason column says what differs — never which label the\n"
        "engine picked.\n\n"
        "**On the result columns:** these show the result set *as the metric compares\n"
        "it* — duplicate rows and row order are collapsed, so a pure row-ordering\n"
        "difference will not be visible in `expected_result` / `actual_result`. Column\n"
        "order within a row *is* preserved. If two result samples look identical and\n"
        "the task still failed, read the two SQL statements: the difference is in\n"
        "ordering or in value formatting.\n"
    )
    print(f"wrote {out_path}  ({len(rows_out)} failures, {n_care} flagged needs_care)")
    print(f"wrote {legend}")


if __name__ == "__main__":
    main()
