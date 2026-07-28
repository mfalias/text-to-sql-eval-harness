#!/usr/bin/env python3
"""Run the specimen agent over a suite and render a report.

Usage:
    ./.venv/bin/python scripts/run_agent.py --suite smoke                    # mock
    ./.venv/bin/python scripts/run_agent.py --suite smoke --provider anthropic

**The mock path** needs no API key and no network. It produces genuine traces, a
run record, and an HTML report, but every accuracy and cost figure it produces
is synthetic and marked as such; see docs/agent.md.

**The anthropic path** calls the real API and costs real money. Two independent
guards apply, and neither replaces the other:

* ``--max-requests`` — a hard ceiling on outbound HTTP requests, retries
  included, enforced inside the client before each request is issued. Defaults
  to 2x the expected count for the run size.
* ``--max-tasks`` — run only the first N tasks of the frozen suite, for
  plumbing checks that should not be mistaken for measurements.

The key is read from the environment by the SDK. This script loads ``.env``
first so that a key kept in a gitignored file (the documented setup) actually
reaches the environment — without that step a live run fails with a 401 that
looks like a bad key rather than an unloaded one.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.agent.run import run_suite
from tsql_eval.report.render import render_run

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
FIXTURES = ROOT / "fixtures" / "mock_smoke"

KEY_VAR = "ANTHROPIC_API_KEY"


def load_env_file(path: Path) -> list[str]:
    """Minimal ``.env`` loader — returns the names of the keys it set.

    Deliberately not a dependency: the file is ours, the format is
    ``NAME=value`` with ``#`` comments, and a third-party loader would be more
    surface than the six lines it replaces. **Never returns or logs a value**,
    only names, so nothing here can put a secret in stdout or a traceback.

    Existing environment variables win — an explicitly exported key should not
    be silently overridden by a stale file.
    """
    set_names: list[str] = []
    if not path.exists():
        return set_names
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip().strip("'\"")
        if not name or not value:
            continue
        if name not in os.environ:
            os.environ[name] = value
            set_names.append(name)
    return set_names


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="smoke")
    ap.add_argument("--provider", default="mock", choices=["mock", "anthropic"])
    ap.add_argument("--model", default="claude-sonnet-5")
    ap.add_argument("--run-id", default=None)
    ap.add_argument(
        "--max-tasks",
        type=int,
        default=None,
        help="run only the first N tasks of the frozen suite (plumbing checks)",
    )
    ap.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help="hard ceiling on HTTP requests incl. retries (default 2x expected)",
    )
    ap.add_argument(
        "--pricing-epoch",
        default=None,
        help="pricing epoch label; must price --model (see providers/pricing.py)",
    )
    ap.add_argument(
        "--thinking",
        default="disabled",
        choices=["disabled", "adaptive", "omit"],
        help="'omit' sends no thinking field — required for Haiku 4.5, which "
        "has no adaptive mode and predates the disabled/adaptive parameter",
    )
    args = ap.parse_args()

    live = args.provider == "anthropic"

    if live:
        loaded = load_env_file(ROOT / ".env")
        if loaded:
            # Names only — never values.
            print(f"loaded from .env: {', '.join(sorted(loaded))}")
        if not os.environ.get(KEY_VAR):
            sys.exit(
                f"error: {KEY_VAR} is not set.\n"
                f"  Looked for an exported variable, then {ROOT / '.env'}.\n"
                f"  Copy .env.example to .env and fill in the key, or export it.\n"
                f"  (Failing here rather than sending an unauthenticated request, "
                f"which would return a 401 that reads like a bad key.)"
            )

    record = run_suite(
        suite_path=ROOT / "suites" / f"{args.suite}.json",
        corpus_root=CORPUS,
        dev_json=DEV_JSON,
        scenario_map_path=(FIXTURES / "scenario_map.json") if not live else None,
        fixtures_dir=FIXTURES if not live else None,
        runs_dir=ROOT / "runs",
        cache_dir=ROOT / "cache" / "replay",
        provider_name=args.provider,
        model=args.model,
        thinking=args.thinking,
        run_id=args.run_id,
        max_tasks=args.max_tasks,
        request_limit=args.max_requests,
        **(
            {"pricing_epoch": args.pricing_epoch} if args.pricing_epoch else {}
        ),
    )
    run_dir = ROOT / "runs" / record["run_id"]
    report_path = render_run(record, run_dir / "report.html")

    quotable = record["quotable"]
    tag = "" if quotable else "  (NOT QUOTABLE)"
    print(f"run_id: {record['run_id']}")
    print(f"  provider:        {record['provider']}")
    print(f"  accuracy_source: {record['accuracy_source']}{tag}")
    print(f"  usage_source:    {record['usage_source']}{tag}")
    print(f"  EX:              {record['ex_sum']}/{record['tasks_attempted']} "
          f"= {record['ex_rate']}")
    print(f"  cost USD:        ${record['cost_usd']:.6f}  epoch={record['pricing_epoch']}")
    print(f"  usage totals:    {record['usage_totals']}")
    print(f"  cache:           {record['cache']}")
    print(f"  request budget:  {record['budget']}")
    if record["halted"]:
        print(f"  HALTED:          {record['halt_reason']}")
    print(f"  report:          {report_path}")
    print("  (run scripts/run_taxonomy.py for failure labels + tool-call metrics)")


if __name__ == "__main__":
    main()
