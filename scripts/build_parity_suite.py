#!/usr/bin/env python
"""Build the frozen parity manifests. Deterministic — safe to re-run."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.corpus.suites import load_records, stratified_sample, write_manifest  # noqa: E402

FULL_DEV = ROOT / "data/bird/dev_20240627/dev.json"
MINI_DEV = ROOT / "data/minidev/MINIDEV/mini_dev_sqlite.json"
SUITES = ROOT / "suites"


def main() -> None:
    # ---- primary: stratified sample of FULL DEV ---------------------------
    recs = load_records(FULL_DEV)
    tasks = stratified_sample(recs, suite_id="parity-full", n=220, seed=20260723, floor=4)
    h = write_manifest(
        tasks,
        SUITES / "parity-full.json",
        source="dev.json",
        release="dev_20240627",
        seed=20260723,
        notes=(
            "PRIMARY evaluation.py parity sample. Drawn from full dev because full "
            "dev is the suite the headline number is quoted from. Stratified over "
            "(db_id x difficulty) with a floor of 4 per cell: parity is about "
            "exercising the scorer's comparison edge cases, so coverage breadth "
            "beats reproducing dev's 60%-simple mix."
        ),
    )
    print(f"parity-full   n={len(tasks):4d}  sha256={h[:16]}...")

    # ---- secondary: all of MINI-DEV ---------------------------------------
    mini = load_records(MINI_DEV)
    mtasks = stratified_sample(
        mini, suite_id="parity-mini", n=len(mini), seed=20260723, floor=0
    )
    mh = write_manifest(
        mtasks,
        SUITES / "parity-mini.json",
        source="mini_dev_sqlite.json",
        release="minidev_v1_202406",
        seed=20260723,
        notes=(
            "SECONDARY parity pass — all 500 records. Harder than full dev (20% "
            "challenging vs 9.5%), so it pressures more comparison edge cases. "
            "Cannot substitute for parity-full: different databases for 5 of 11 "
            "db_ids and different gold for 13 of 500 shared question_ids."
        ),
    )
    print(f"parity-mini   n={len(mtasks):4d}  sha256={mh[:16]}...")


if __name__ == "__main__":
    main()
