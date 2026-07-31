#!/usr/bin/env python3
"""25-trace hand-check: re-derive the tool-call metrics from the raw transcript
and compare against what the engine computed.

The point is INDEPENDENCE. This deliberately does not call `toolcalls.py` to
produce its own numbers — it walks `transcript` itself, with its own logic, and
only then asks the engine for its answer. Calling the same function twice would
prove the code agrees with itself, which is the construction-fixture failure this
repo already refuses elsewhere: when one author writes both the rule and the
thing that checks it, a green run proves only that the code matches its author's
intent.

So the two implementations are allowed to disagree, and a disagreement is a
finding about `toolcalls.py`, not something to reconcile by editing this file.

Run:  PYTHONPATH=src python scripts/handcheck_traces.py [--n 25]
Exits non-zero on any mismatch, naming the trace, the field and both values.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.taxonomy.toolcalls import tool_call_metrics

SCHEMA_TOOLS = {"list_tables", "describe_tables"}
SUBMIT = "submit_sql"
RUNS = ("live-smoke-20260729", "live-iter-20260730")


def rederive(d: dict[str, Any]) -> dict[str, Any]:
    """Walk the raw transcript. Independent of toolcalls.py by design."""
    seq: list[str] = []
    errors = 0
    requested: set[str] = set()
    for message in d["transcript"]:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if block.get("type") == "tool_use":
                seq.append(block["name"])
                if block["name"] == "describe_tables":
                    for t in (block.get("input") or {}).get("tables") or []:
                        requested.add(t.lower())
            elif block.get("type") == "tool_result" and block.get("is_error"):
                errors += 1
    before = seq[: seq.index(SUBMIT)] if SUBMIT in seq else seq
    final_sql = d.get("final_sql")
    return {
        "tool_call_sequence": seq,
        "tables_requested": sorted(requested),
        "invalid_tool_calls": errors,
        "schema_inspected_before_sql": any(t in SCHEMA_TOOLS for t in before),
        "recovery_after_error": (final_sql is not None) if errors > 0 else None,
    }


def sample(n: int) -> list[str]:
    """Deterministic and stratified by difficulty — a sample drawn by hand is a
    sample drawn to flatter. Fixed order in, fixed traces out."""
    by_difficulty: dict[str, list[str]] = {}
    for run in RUNS:
        for p in sorted(glob.glob(str(ROOT / "runs" / run / "tasks" / "*.json"))):
            d = json.loads(Path(p).read_text())
            by_difficulty.setdefault(d["difficulty"], []).append(p)
    per = max(1, n // len(by_difficulty) + 1)
    picked: list[str] = []
    for difficulty in sorted(by_difficulty):
        paths = sorted(by_difficulty[difficulty])
        step = max(1, len(paths) // per)
        picked += paths[::step][:per]
    return sorted(set(picked))[:n]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=25)
    args = ap.parse_args()

    review = ROOT / "handlabel" / "review-114-failures.csv"
    gold: dict[str, str] = {}
    if review.exists():
        with open(review, encoding="utf-8-sig") as fh:
            gold = {r["task_key"]: r["gold_sql"] for r in csv.DictReader(fh)}

    mismatches: list[tuple[str, str, Any, Any]] = []
    paths = sample(args.n)
    for p in paths:
        d = json.loads(Path(p).read_text())
        key = f"{d['suite_id']}:{d['row_index']}"
        mine = rederive(d)
        engine = tool_call_metrics(
            tool_call_sequence=d["tool_call_sequence"],
            transcript=d["transcript"],
            tables_requested=d["tables_requested"],
            final_sql=d.get("final_sql"),
            gold_sql=gold.get(key, ""),
        )
        stored_tables = sorted(t.lower() for t in d["tables_requested"])
        for field, a, b in (
            ("tool_call_sequence", mine["tool_call_sequence"], d["tool_call_sequence"]),
            ("tables_requested", mine["tables_requested"], stored_tables),
            ("invalid_tool_calls", mine["invalid_tool_calls"], engine["invalid_tool_calls"]),
            (
                "schema_inspected_before_sql",
                mine["schema_inspected_before_sql"],
                engine["schema_inspected_before_sql"],
            ),
            (
                "recovery_after_error",
                mine["recovery_after_error"],
                engine["recovery_after_error"],
            ),
        ):
            if a != b:
                mismatches.append((key, field, a, b))

    print(f"traces hand-checked : {len(paths)}")
    print(f"fields per trace     : 5  ->  {len(paths) * 5} comparisons")
    print(f"mismatches           : {len(mismatches)}")
    for key, field, mine_v, engine_v in mismatches:
        print(f"  MISMATCH {key} {field}: re-derived={mine_v!r} engine={engine_v!r}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
