#!/usr/bin/env python
"""Time every gold query in a suite against BIRD's default 30s budget.

A gold query that cannot finish inside the official timeout is an automatic
zero for every system evaluated with default settings — no prediction can
match it, including the gold itself. That is a property of the benchmark, not
of any model, and it belongs in the report rather than in a model's error bar.
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tsql_eval.scoring.execute import connect_readonly, run_query

BUDGET = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
with open(ROOT / "data/bird/dev_20240627/dev.json") as f:
    recs = json.load(f)
root = ROOT / "data/bird/dev_20240627/dev_databases"

slow, errs, times = [], [], []
for i, r in enumerate(recs):
    db = root / r["db_id"] / f"{r['db_id']}.sqlite"
    conn = connect_readonly(db)
    try:
        out = run_query(conn, r["SQL"], deadline=time.monotonic() + BUDGET)
    finally:
        conn.close()
    times.append(out.elapsed_s)
    if not out.ok:
        (slow if "timeout" in (out.error or "") else errs).append(
            {"row_index": i, "question_id": r["question_id"], "db_id": r["db_id"],
             "difficulty": r["difficulty"], "error": out.error}
        )
    if (i + 1) % 250 == 0:
        print(f"  {i+1}/{len(recs)}  timeouts={len(slow)} errors={len(errs)}", flush=True)

times.sort()
print(f"\ngold queries: {len(recs)}  budget {BUDGET}s")
print(f"  TIMEOUT (auto-zero for everyone): {len(slow)}")
print(f"  OTHER EXECUTION ERROR:            {len(errs)}")
print(f"  median {times[len(times)//2]*1000:.0f}ms  p95 {times[int(len(times)*.95)]*1000:.0f}ms  max {times[-1]:.1f}s")
for r in slow + errs:
    print(f"    qid={r['question_id']:5d} row={r['row_index']:5d} {r['db_id']:24s} {r['difficulty']:12s} {r['error'][:50]}")
with open(ROOT / "runs/gold-runtime-sweep.json", "w") as f:
    json.dump({"budget_s": BUDGET, "n": len(recs), "timeouts": slow, "errors": errs},
              f, indent=2)
print("\nwrote runs/gold-runtime-sweep.json")
