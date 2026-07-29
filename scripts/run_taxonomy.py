#!/usr/bin/env python3
"""Run the failure taxonomy over a completed run's traces (offline, no model).

Usage:
    ./.venv/bin/python scripts/run_taxonomy.py --run <run_id>

Produces runs/<run_id>/taxonomy.json + taxonomy_report.html and refreshes
docs/unclassified.md. Every figure is a construction/regression signal, not a
taxonomy-correctness number — see docs/taxonomy.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.report.render import render_taxonomy
from tsql_eval.taxonomy.run import run_taxonomy

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
DISPUTES = ROOT / "corpus-manifest" / "gold_disputes.json"
FIXTURES = ROOT / "fixtures" / "mock_smoke"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run_id under runs/")
    args = ap.parse_args()

    run_dir = ROOT / "runs" / args.run
    if not run_dir.exists():
        raise SystemExit(f"no such run: {run_dir}")

    # `expected_label` comes from the mock fixtures, and it is only meaningful
    # when those same fixtures produced the SQL being labelled. On a live run the
    # model writes its own SQL, so attaching fixture labels compares two
    # unrelated things and reports every difference as a rule finding. Found
    # 2026-07-29 on the first live smoke run, which produced "0/20 match" and 20
    # spurious findings. Read the provenance off the run record rather than
    # guessing from the run id.
    with open(run_dir / "run.json") as fh:
        fixture_backed = json.load(fh).get("accuracy_source") == "synthetic-fixtures"

    record = run_taxonomy(
        run_dir=run_dir,
        corpus_root=CORPUS,
        dev_json=DEV_JSON,
        disputes_path=DISPUTES,
        scenario_map_path=(FIXTURES / "scenario_map.json") if fixture_backed else None,
        hand_labels_path=ROOT / "docs" / "hand_labels.jsonl",
        unclassified_md=run_dir / "unclassified.md",
    )
    report = render_taxonomy(record, run_dir / "taxonomy_report.html")

    cc = record["construction_check"]
    print(f"run_id: {record['run_id']}")
    print(f"  failures:            {record['n_failures']}/{record['n']}")
    print(f"  label counts:        {record['label_counts']}")
    print(f"  unclassified:        {record['unclassified']['count']} ({record['unclassified']['rate']})")
    if cc["checked"]:
        print(
            f"  construction* :      {cc['matches']}/{cc['checked']} match"
            f"  (NOT a correctness figure)"
        )
    else:
        print(f"  construction* :      n/a — {cc['kind']}")
    if cc["findings"]:
        print(f"  RULE FINDINGS:       {cc['findings']}")
    tcm = record["tool_call_metrics"]
    print(f"  schema-first rate:   {tcm['schema_inspected_before_sql_rate']}")
    print(f"  mean tbl recall/prec:{tcm['mean_table_recall']}/{tcm['mean_table_precision']}")
    print(f"  recovery rate:       {tcm['recovery_after_error_rate']} ({tcm['tasks_with_errors']} w/ errors)")
    print(f"  hand-label:          {record['hand_label_agreement'].get('status','present')}")
    print(f"  report:              {report}")


if __name__ == "__main__":
    main()
