#!/usr/bin/env python
"""Build every frozen suite manifest. Deterministic — safe to re-run.

Suites drawn from full dev, mutually disjoint:

    holdout  300   touched only at milestones; never during development
    iter     200   the day-to-day workhorse
    smoke     30   every code change

Draw order is **part of the frozen definition** — change it and every suite
changes. Holdout draws first, deliberately: it is the suite that must never be
re-drawn, so it gets first claim on the scarce cells (the smallest
(db x difficulty) cell in dev has only 4 members). Shrinking or regrowing
`iter` later cannot disturb it.

`parity-full` / `parity-mini` are drawn separately — they are scorer fixtures,
not model-evaluation suites, so overlap with the above is harmless (see the
note in docs/corpus.md).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.corpus.suites import (  # noqa: E402
    load_ceiling,
    load_records,
    read_manifest,
    stratified_partition,
    stratified_sample,
    write_manifest,
)

FULL_DEV = ROOT / "data/bird/dev_20240627/dev.json"
MINI_DEV = ROOT / "data/minidev/MINIDEV/mini_dev_sqlite.json"
SUITES = ROOT / "suites"
CEILING = ROOT / "corpus-manifest/benchmark-ceiling.json"

SEED = 20260723
# (suite_id, n, per-cell floor) — order is load-bearing, see module docstring.
PARTITION = [
    ("holdout", 300, 2),
    ("iter", 200, 2),
    ("smoke", 30, 0),
]

NOTES = {
    "holdout": (
        "NEVER touched during development. Reserved for milestone runs only; "
        "every use must be logged in docs/holdout-log.md with date and reason. "
        "Exists because project 1's segmentation validation set was used for "
        "checkpoint selection and so never yielded a clean generalisation "
        "estimate — this is the structural fix for that."
    ),
    "iter": (
        "The day-to-day iteration suite. At n=200 a single accuracy estimate "
        "carries a 95% CI of roughly +/-7pp, so it CANNOT detect a 3pp "
        "aggregate change. Gate on paired per-task diffs (McNemar) against a "
        "previous run, never on an aggregate delta."
    ),
    "smoke": (
        "Runs on every code change. Sized for speed, not for estimation - no "
        "accuracy figure from this suite should ever be quoted. Covers all 11 "
        "databases so a missing or corrupt database file fails fast."
    ),
}


def main() -> None:
    ceiling = load_ceiling(CEILING)
    recs = load_records(FULL_DEV)

    parts = stratified_partition(recs, PARTITION, seed=SEED)

    order = " -> ".join(s for s, _, _ in PARTITION)
    for suite_id, tasks in parts.items():
        h = write_manifest(
            tasks,
            SUITES / f"{suite_id}.json",
            source="dev.json",
            release="dev_20240627",
            seed=SEED,
            notes=NOTES[suite_id],
            ceiling=ceiling,
            extra={
                "disjoint_from": [s for s, _, _ in PARTITION if s != suite_id],
                "draw_order": order,
            },
        )
        print(f"{suite_id:9} n={len(tasks):4d}  sha256={h[:16]}...")

    # ---- scorer fixtures (independent draws) ------------------------------
    ptasks = stratified_sample(recs, suite_id="parity-full", n=220, seed=SEED, floor=4)
    ph = write_manifest(
        ptasks,
        SUITES / "parity-full.json",
        source="dev.json",
        release="dev_20240627",
        seed=SEED,
        notes=(
            "PRIMARY evaluation.py parity sample. Drawn from full dev because full "
            "dev is the suite the headline number is quoted from. Stratified over "
            "(db_id x difficulty) with a floor of 4 per cell: parity is about "
            "exercising the scorer's comparison edge cases, so coverage breadth "
            "beats reproducing dev's 60%-simple mix. Scorer fixture, not a "
            "model-evaluation suite — overlap with holdout/iter/smoke is not "
            "contamination, since no model or prompt decision depends on it."
        ),
        ceiling=ceiling,
    )
    print(f"{'parity-full':9} n={len(ptasks):4d}  sha256={ph[:16]}...")

    mini = load_records(MINI_DEV)
    mtasks = stratified_sample(mini, suite_id="parity-mini", n=len(mini), seed=SEED, floor=0)
    mh = write_manifest(
        mtasks,
        SUITES / "parity-mini.json",
        source="mini_dev_sqlite.json",
        release="minidev_v1_202406",
        seed=SEED,
        notes=(
            "SECONDARY parity pass - all 500 records. Harder than full dev (20% "
            "challenging vs 9.5%), so it pressures more comparison edge cases. "
            "Cannot substitute for parity-full: different databases for 5 of 11 "
            "db_ids and different gold for 13 of 500 shared question_ids."
        ),
        ceiling=ceiling,
    )
    print(f"{'parity-mini':9} n={len(mtasks):4d}  sha256={mh[:16]}...")

    # ---- verification -----------------------------------------------------
    print("\nverification")
    sets = {}
    for suite_id in ("holdout", "iter", "smoke"):
        doc, tasks = read_manifest(SUITES / f"{suite_id}.json")
        sets[suite_id] = {t.row_index for t in tasks}
        dbs = {t.db_id for t in tasks}
        cells = {(t.db_id, t.difficulty) for t in tasks}
        marks = doc["benchmark_ceiling"]
        print(
            f"  {suite_id:9} n={doc['n']:4d} scorable={doc['scorable_n']:4d} "
            f"dbs={len(dbs):2d}/11 cells={len(cells):2d}/33 "
            f"ceiling={[m['question_id'] for m in marks] or '-'}"
        )
        assert len(dbs) == 11, f"{suite_id} misses a database"

    pairs = [("holdout", "iter"), ("holdout", "smoke"), ("iter", "smoke")]
    for a, b in pairs:
        overlap = sets[a] & sets[b]
        print(f"  {a} n {b}: {len(overlap)} overlapping tasks")
        assert not overlap, f"{a} and {b} overlap"
    print("  DISJOINT: holdout / iter / smoke share no task")


if __name__ == "__main__":
    main()
