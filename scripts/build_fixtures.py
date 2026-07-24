#!/usr/bin/env python3
"""Generate the mock-provider fixtures for the smoke suite.

Each of the 30 smoke tasks is bound to one of seven scenarios, spread across
the suite so that (a) every taxonomy branch is exercised across real databases,
and (b) the resulting EX is self-evidently synthetic rather than a flattering
~0.8 that a "mostly-correct" default would produce. The scenarios are derived
correct-by-construction from the *real* schema and gold SQL — hand-designed
logic, deterministic output — so the failure cases the taxonomy must classify
exist as durable committed data.

The mock fabricates only the model's decisions (which tools it calls, what SQL
it submits). Every tool result and every score is produced by the real executor
and the real scorer:

* correct                       -> submit gold verbatim                (EX 1)
* rate-limit-retry              -> gold, but first call 429-then-ok     (EX 1)
* hallucinated-table-recovered  -> bad table -> real is_error -> gold   (EX 1)
* hallucinated-column           -> SELECT a fake column                 (EX 0)
* malformed-sql                 -> dangling WHERE, syntax error         (EX 0)
* wrong-but-valid               -> valid COUNT(*), wrong result set     (EX 0)
* turn-cap                      -> keeps describing, never submits      (EX 0)

Synthetic token usage is computed by simulating prompt growth over the *real*
tool-result text, so a mock run's cost lands in the right ballpark — but it is
recorded as usage_source: synthetic-mock, never a measured claim.

Run: ./.venv/bin/python scripts/build_fixtures.py
Output: fixtures/mock_smoke/<suite>_<row>.json + scenario_map.json (committed).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tsql_eval.agent import prompts
from tsql_eval.agent.schema import real_table_names
from tsql_eval.agent.tools import TOOL_DEFS, ToolExecutor

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
SMOKE = ROOT / "suites" / "smoke.json"
OUT_DIR = ROOT / "fixtures" / "mock_smoke"

# Assignment cycle — round-robined over tasks in suite order. Two scenarios get
# 5 tasks, the rest 4; EX-passing scenarios (correct, rate-limit-retry,
# hallucinated-table-recovered) total 14/30 so the synthetic EX sits near 0.47.
SCENARIO_CYCLE = [
    "correct",
    "hallucinated-table-recovered",
    "hallucinated-column",
    "malformed-sql",
    "wrong-but-valid",
    "turn-cap",
    "rate-limit-retry",
]


def est(text: str) -> int:
    """Rough token estimate for synthetic usage. A char/4 proxy — deliberately
    crude, because these numbers are synthetic and labelled as such."""
    return max(1, len(text) // 4)


def tool_use(step: int, name: str, tool_input: dict) -> dict:
    return {
        "type": "tool_use",
        "id": f"tu_{step}",
        "name": name,
        "input": tool_input,
    }


class UsageSim:
    """Simulates cumulative prompt growth to attach plausible per-turn usage."""

    def __init__(self, user_text: str) -> None:
        prefix = est(prompts.SYSTEM_PROMPT) + est(
            json.dumps(TOOL_DEFS, separators=(",", ":"))
        )
        self.running_input = prefix + est(user_text)

    def turn(self, assistant_blocks: list[dict], result_text: str | None) -> dict:
        out_tok = sum(
            est(json.dumps(b.get("input", b.get("text", "")))) + 20
            for b in assistant_blocks
        )
        usage = {
            "input_tokens": self.running_input,
            "output_tokens": out_tok,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        # The assistant turn and (if any) its tool result are re-sent next call.
        self.running_input += out_tok
        if result_text is not None:
            self.running_input += est(result_text)
        return usage


def build_scenario(
    scenario: str,
    task: dict,
    gold_sql: str,
    tables: list[str],
    executor: ToolExecutor,
    user_text: str,
) -> dict:
    sim = UsageSim(user_text)
    turns: list[dict] = []
    bogus = "nonexistent_table"
    first = tables[0]

    def emit(blocks, result_text, *, stop_reason="tool_use", attempts=None):
        usage = sim.turn(blocks, result_text)
        turn = {"stop_reason": stop_reason, "content": blocks, "usage": usage}
        if attempts is not None:
            turn["attempts"] = attempts
        turns.append(turn)

    # Common opening: list_tables, then describe all tables (for the scenarios
    # that inspect before acting).
    def open_and_describe(start=0):
        lt = executor.execute("list_tables", {})
        emit([tool_use(start, "list_tables", {})], lt.content)
        dt = executor.execute("describe_tables", {"tables": tables})
        emit([tool_use(start + 1, "describe_tables", {"tables": tables})], dt.content)

    if scenario in ("correct", "rate-limit-retry"):
        attempts = None
        if scenario == "rate-limit-retry":
            attempts = [
                {"outcome": "error", "error_type": "RateLimitError",
                 "http_status": 429, "retry_after_s": 1.0, "latency_ms": 5.0},
                {"outcome": "ok", "latency_ms": 8.0},
            ]
        lt = executor.execute("list_tables", {})
        emit([tool_use(0, "list_tables", {})], lt.content, attempts=attempts)
        dt = executor.execute("describe_tables", {"tables": tables})
        emit([tool_use(1, "describe_tables", {"tables": tables})], dt.content)
        emit([tool_use(2, "submit_sql", {"sql": gold_sql})], None)

    elif scenario == "hallucinated-table-recovered":
        lt = executor.execute("list_tables", {})
        emit([tool_use(0, "list_tables", {})], lt.content)
        bad = executor.execute("describe_tables", {"tables": [bogus]})
        emit([tool_use(1, "describe_tables", {"tables": [bogus]})], bad.content)
        dt = executor.execute("describe_tables", {"tables": tables})
        emit([tool_use(2, "describe_tables", {"tables": tables})], dt.content)
        emit([tool_use(3, "submit_sql", {"sql": gold_sql})], None)

    elif scenario == "hallucinated-column":
        open_and_describe()
        bad_sql = f'SELECT no_such_column FROM "{first}"'
        emit([tool_use(2, "submit_sql", {"sql": bad_sql})], None)

    elif scenario == "malformed-sql":
        open_and_describe()
        bad_sql = f'SELECT * FROM "{first}" WHERE'
        emit([tool_use(2, "submit_sql", {"sql": bad_sql})], None)

    elif scenario == "wrong-but-valid":
        open_and_describe()
        wrong_sql = f'SELECT COUNT(*) FROM "{first}"'
        emit([tool_use(2, "submit_sql", {"sql": wrong_sql})], None)

    elif scenario == "turn-cap":
        # Never submits: describe repeatedly past the turn cap (6).
        for i in range(8):
            dt = executor.execute("describe_tables", {"tables": tables})
            emit([tool_use(i, "describe_tables", {"tables": tables})], dt.content)

    else:  # pragma: no cover
        raise ValueError(f"unknown scenario {scenario}")

    return {
        "scenario": scenario,
        "task_key": f"{task['suite_id']}:{task['row_index']}",
        "turns": turns,
    }


def main() -> None:
    smoke = json.loads(SMOKE.read_text())["tasks"]
    dev = {r["question_id"]: r for r in json.loads(DEV_JSON.read_text())}
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    scenario_map: dict[str, dict] = {}
    for i, task in enumerate(smoke):
        scenario = SCENARIO_CYCLE[i % len(SCENARIO_CYCLE)]
        rec = dev[task["question_id"]]
        db_id = task["db_id"]
        tables = sorted(real_table_names(CORPUS, db_id))
        executor = ToolExecutor(CORPUS, db_id)
        user_text = prompts.build_user_message(
            rec["question"], rec.get("evidence", ""), db_id
        )
        doc = build_scenario(
            scenario, task, rec["SQL"], tables, executor, user_text
        )
        fname = f"{task['suite_id']}_{task['row_index']}.json"
        (OUT_DIR / fname).write_text(json.dumps(doc, indent=2) + "\n")
        scenario_map[doc["task_key"]] = {"scenario": scenario, "fixture": fname}

    (OUT_DIR / "scenario_map.json").write_text(
        json.dumps(
            {
                "suite": "smoke",
                "note": (
                    "Mock-provider scenarios. A mock run measures nothing about "
                    "any model: EX is determined entirely by the SQL authored "
                    "here. See docs/agent.md — no mock-run accuracy figure may "
                    "be quoted anywhere."
                ),
                "scenario_counts": _counts(scenario_map),
                "map": scenario_map,
            },
            indent=2,
        )
        + "\n"
    )
    print(f"wrote {len(smoke)} fixtures + scenario_map.json to {OUT_DIR}")
    for name, n in sorted(_counts(scenario_map).items()):
        print(f"  {name:<32} {n}")


def _counts(m: dict[str, dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in m.values():
        out[v["scenario"]] = out.get(v["scenario"], 0) + 1
    return out


if __name__ == "__main__":
    main()
