#!/usr/bin/env python
"""Parity: does our scorer agree with BIRD's `evaluation_ex.py`, task for task?

Primary run is `parity-full` (a stratified sample of full dev) because full dev
is the suite the headline number is quoted from. `parity-mini` is a cheaper,
harder secondary pass.

There is no agent yet, so predictions are *deterministic perturbations of the
gold*. That is stronger than model output for this purpose: model output
wanders around the space at random, whereas perturbations sit exactly on the
semantic boundaries the metric is defined by — row order, duplicate collapse,
column shape, empty results, NULLs, execution failure, timeout.

SAFETY: the official scorer opens the database READ-WRITE and executes whatever
it is handed. A mutating prediction would therefore be run against the corpus.
No perturbation here emits anything but a SELECT. The read-only divergence is
tested separately, against a throwaway copy — see tests/test_readonly.py.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MINI_DEV = ROOT / "data/raw/mini_dev"

# Importing from this clone runs its code, so it has to be the pinned commit and
# unchanged. The check prints its own reason when it refuses.
checked = subprocess.run(
    [
        "bash",
        str(ROOT / "scripts/check_mini_dev.sh"),
        str(MINI_DEV),
        str(ROOT / "corpus-manifest/mini_dev.commit"),
    ],
    check=False,
)
if checked.returncode != 0:
    raise SystemExit("not importing the official scorer from data/raw/mini_dev")

# The check allows __pycache__, so point Python away from the compiled files in it.
# The folder is new on each run, so nothing stale or planted can be read from it.
_pycache = tempfile.TemporaryDirectory(prefix="check-parity-pycache-")
sys.pycache_prefix = _pycache.name

sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(MINI_DEV / "evaluation"))

from func_timeout import FunctionTimedOut, func_timeout  # noqa: E402

from evaluation_ex import calculate_ex  # noqa: E402  (official)
from evaluation_utils import execute_sql  # noqa: E402  (official)

from tsql_eval.corpus.suites import read_manifest  # noqa: E402
from tsql_eval.scoring.execute import score  # noqa: E402

SUITES = {
    "parity-full": {
        "manifest": ROOT / "suites/parity-full.json",
        "records": ROOT / "data/bird/dev_20240627/dev.json",
        "db_root": ROOT / "data/bird/dev_20240627/dev_databases",
    },
    "parity-mini": {
        "manifest": ROOT / "suites/parity-mini.json",
        "records": ROOT / "data/minidev/MINIDEV/mini_dev_sqlite.json",
        "db_root": ROOT / "data/minidev/MINIDEV/dev_databases",
    },
}

# A slow query that is database-independent and reliably outruns any budget.
SLOW = (
    "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 100000000) "
    "SELECT COUNT(*) FROM c"
)


def drop_order_by(sql: str) -> str:
    """Strip a trailing ORDER BY. Tests the metric's order-insensitivity.

    Only rewrites when the ORDER BY is the last clause and outside any bracket,
    so a windowed or subquery ORDER BY is left alone.
    """
    depth, cut = 0, -1
    for i, ch in enumerate(sql):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and sql[i : i + 8].upper() == "ORDER BY":
            cut = i
    return sql[:cut].strip() if cut != -1 else sql


def perturb(kind: str, gold: str) -> str:
    g = gold.strip().rstrip(";")
    return {
        "identity": g,
        # Pad around the statement only — do NOT normalise interior whitespace,
        # which would rewrite string literals ('John Smith' -> 'John  Smith')
        # and test string corruption rather than whitespace tolerance.
        "whitespace": f"\n   {g}\n\n",
        "order_drop": drop_order_by(g),
        "wrap_star": f"SELECT * FROM ({g})",
        "union_dup": f"SELECT * FROM ({g}) UNION ALL SELECT * FROM ({g})",
        "distinct": f"SELECT DISTINCT * FROM ({g})",
        "limit_1": f"SELECT * FROM ({g}) LIMIT 1",
        "empty": f"SELECT * FROM ({g}) WHERE 0",
        "null_row": "SELECT NULL",
        "extra_col": f"SELECT *, 1 AS pad FROM ({g})",
        "syntax_error": f"{g} FROM FROM",
        "missing_table": "SELECT x FROM no_such_table_xyz",
        "slow": SLOW,
    }[kind]


# Weighted so the cheap, high-signal cases dominate and `slow` stays rare
# (each slow task burns the whole timeout budget twice over).
PLAN = (
    ["identity"] * 3
    + ["whitespace", "order_drop", "wrap_star", "union_dup", "distinct"]
    + ["limit_1", "empty", "null_row", "extra_col", "syntax_error", "missing_table"]
)


def official_ex(pred: str, gold: str, db: str, timeout_s: float) -> int:
    """Replicates `evaluation_ex.execute_model` exactly, using their code."""
    try:
        return func_timeout(
            timeout_s, execute_sql, args=(pred, gold, db, "SQLite", calculate_ex)
        )
    except FunctionTimedOut:
        return 0
    except Exception:  # noqa: BLE001 — the official script also catches broadly
        return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="parity-full", choices=sorted(SUITES))
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--slow-every", type=int, default=97,
                    help="inject a guaranteed-timeout prediction every Nth task")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    cfg = SUITES[args.suite]
    doc, tasks = read_manifest(cfg["manifest"])
    with open(cfg["records"]) as f:
        records = json.load(f)
    if args.limit:
        tasks = tasks[: args.limit]

    print(f"suite     {args.suite}  (release {doc['release']}, manifest "
          f"{doc['content_sha256'][:16]}...)")
    print(f"tasks     {len(tasks)}   timeout {args.timeout}s (shared per task)")
    print()

    rows, disagreements = [], []
    t0 = time.monotonic()
    for i, t in enumerate(tasks):
        rec = records[t.row_index]
        gold = rec["SQL"]
        kind = "slow" if (args.slow_every and i % args.slow_every == 0 and i) \
            else PLAN[i % len(PLAN)]
        pred = perturb(kind, gold)
        db = str(cfg["db_root"] / t.db_id / f"{t.db_id}.sqlite")

        off = official_ex(pred, gold, db, args.timeout)
        mine = score(pred, gold, db, timeout_s=args.timeout)

        row = {
            "key": t.key, "row_index": t.row_index, "question_id": t.question_id,
            "db_id": t.db_id, "difficulty": t.difficulty, "perturbation": kind,
            "official_ex": off, "ours_ex": mine.ex, "agree": off == mine.ex,
            "our_reason": mine.reason,
        }
        rows.append(row)
        if not row["agree"]:
            row["predicted_sql"] = pred
            row["gold_sql"] = gold
            disagreements.append(row)

        if (i + 1) % 25 == 0:
            print(f"  {i+1:4d}/{len(tasks)}  disagreements so far: {len(disagreements)}")

    elapsed = time.monotonic() - t0

    # ---- report -----------------------------------------------------------
    print()
    print(f"ran {len(rows)} tasks in {elapsed:.0f}s")
    agree = sum(r["agree"] for r in rows)
    print(f"AGREEMENT   {agree}/{len(rows)}  ({100*agree/len(rows):.2f}%)")
    print(f"official EX {sum(r['official_ex'] for r in rows)}   "
          f"ours EX {sum(r['ours_ex'] for r in rows)}")
    print()
    print(f"{'perturbation':16} {'n':>4} {'off=1':>6} {'ours=1':>7} {'disagree':>9}")
    for k in sorted({r["perturbation"] for r in rows}):
        sub = [r for r in rows if r["perturbation"] == k]
        print(f"{k:16} {len(sub):>4} {sum(r['official_ex'] for r in sub):>6} "
              f"{sum(r['ours_ex'] for r in sub):>7} "
              f"{sum(not r['agree'] for r in sub):>9}")

    if disagreements:
        print(f"\n!!! {len(disagreements)} DISAGREEMENT(S) !!!")
        for d in disagreements[:10]:
            print(f"\n  {d['key']} db={d['db_id']} perturbation={d['perturbation']}")
            print(f"    official={d['official_ex']} ours={d['ours_ex']}  ({d['our_reason']})")
            print(f"    pred: {' '.join(d['predicted_sql'].split())[:160]}")

    out = ROOT / "runs" / f"parity-{args.suite}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        json.dump(
            {"suite": args.suite, "release": doc["release"],
             "manifest_sha256": doc["content_sha256"], "timeout_s": args.timeout,
             "n": len(rows), "agreement": agree, "elapsed_s": round(elapsed, 1),
             "rows": rows},
            f, indent=2,
        )
    print(f"\nwrote {out.relative_to(ROOT)}")
    return 0 if not disagreements else 1


if __name__ == "__main__":
    raise SystemExit(main())
