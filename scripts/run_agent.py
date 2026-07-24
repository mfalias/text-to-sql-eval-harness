#!/usr/bin/env python3
"""Run the specimen agent over a suite (mock provider) and render a report.

Usage:
    ./.venv/bin/python scripts/run_agent.py --suite smoke

This is the mock path — no API key, no network. It produces genuine traces, a
run record, and an HTML report. Every accuracy and cost figure it produces is
synthetic and marked as such; see docs/agent.md.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.agent.run import run_suite
from tsql_eval.report.render import render_run

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
FIXTURES = ROOT / "fixtures" / "mock_smoke"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="smoke")
    ap.add_argument("--model", default="claude-sonnet-5")
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()

    record = run_suite(
        suite_path=ROOT / "suites" / f"{args.suite}.json",
        corpus_root=CORPUS,
        dev_json=DEV_JSON,
        scenario_map_path=FIXTURES / "scenario_map.json",
        fixtures_dir=FIXTURES,
        runs_dir=ROOT / "runs",
        cache_dir=ROOT / "cache" / "replay",
        model=args.model,
        run_id=args.run_id,
    )
    run_dir = ROOT / "runs" / record["run_id"]
    report_path = render_run(record, run_dir / "report.html")

    print(f"run_id: {record['run_id']}")
    print(f"  provider:        {record['provider']}")
    print(f"  accuracy_source: {record['accuracy_source']}  (NOT QUOTABLE)")
    print(f"  usage_source:    {record['usage_source']}  (NOT QUOTABLE)")
    print(f"  EX (synthetic):  {record['ex_sum']}/{record['n']} = {record['ex_synthetic']}")
    print(f"  cost (synthetic):${record['cost_usd']:.4f}  epoch={record['pricing_epoch']}")
    print(f"  cache:           {record['cache']}")
    print(f"  scenarios:       {record['scenario_counts']}")
    print(f"  report:          {report_path}")
    print("  (run scripts/run_taxonomy.py for failure labels + tool-call metrics)")


if __name__ == "__main__":
    main()
