#!/usr/bin/env python3
"""Generate the mock-provider fixtures for the smoke suite.

Each of the 30 smoke tasks is bound to one scenario; the failing scenarios are
built by **mutating the gold SQL to be genuinely wrong in one specific way**
(drop a GROUP BY, flip a filter operator, change a join key, add an impossible
condition), derived from the gold's semantics — **not** from what the taxonomy's
rules look for. Each mutation is sanity-checked against the real database
(executes / errors as intended, empty vs non-empty as intended, differs from
gold) using ground truth only — the classifier is never consulted here. The
`expected_label` is set from the mutation type by a human reading the fixture.

This gives the taxonomy a **construction/regression** signal: `engine(trace) ==
expected_label` for every failing fixture. It is NOT evidence the taxonomy is
correct (the same author writes the mutation and the rule). If a fixture does
not classify as expected, that is a finding about the rules to record — never a
fixture to tune until it passes. Real correctness evidence is deferred to the
live run's hand-labelled failures. See docs/taxonomy.md.

The mock still fabricates only the model's decisions; every tool result and
every score is produced by the real executor and the real scorer.

Run: ./.venv/bin/python scripts/build_fixtures.py
Output: fixtures/mock_smoke/<suite>_<row>.json + scenario_map.json (committed).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import sqlglot
from sqlglot import exp

from tsql_eval.agent import prompts
from tsql_eval.agent.schema import real_table_names
from tsql_eval.agent.tools import TOOL_DEFS, ToolExecutor
from tsql_eval.scoring.execute import score
from tsql_eval.taxonomy.catalog import load_catalog

CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
DEV_JSON = ROOT / "data" / "bird" / "dev_20240627" / "dev.json"
SMOKE = ROOT / "suites" / "smoke.json"
OUT_DIR = ROOT / "fixtures" / "mock_smoke"

# Failing scenario -> the label a human reading the mutation assigns.
FAIL_EXPECTED = {
    "hallucinated-column": "hallucinated_column",
    "syntax-error": "syntax_error",
    "hallucinated-table": "hallucinated_table",
    "empty-result": "empty_result",
    "bad-join": "bad_join",
    "wrong-aggregation": "wrong_aggregation",
    "wrong-filter": "wrong_filter",
    "turn-cap": "no_sql_produced",
}
PASS_SCENARIOS = ["correct", "rate-limit-retry", "hallucinated-table-recovered"]
# Every scenario must appear at least once; then fill.
GUARANTEED = PASS_SCENARIOS + list(FAIL_EXPECTED)
# Fillers for the remaining tasks: always-eligible scenarios, spread.
FILLERS = [
    "correct",
    "empty-result",
    "hallucinated-column",
    "hallucinated-table",
    "syntax-error",
    "rate-limit-retry",
    "hallucinated-table-recovered",
    "wrong-filter",
    "wrong-aggregation",
    "bad-join",
    "turn-cap",
]


def est(text: str) -> int:
    return max(1, len(text) // 4)


def tool_use(step: int, name: str, tool_input: dict) -> dict:
    return {"type": "tool_use", "id": f"tu_{step}", "name": name, "input": tool_input}


class UsageSim:
    def __init__(self, user_text: str) -> None:
        prefix = est(prompts.SYSTEM_PROMPT) + est(
            json.dumps(TOOL_DEFS, separators=(",", ":"))
        )
        self.running_input = prefix + est(user_text)

    def turn(self, blocks: list[dict], result_text: str | None) -> dict:
        out_tok = sum(
            est(json.dumps(b.get("input", b.get("text", "")))) + 20 for b in blocks
        )
        usage = {
            "input_tokens": self.running_input,
            "output_tokens": out_tok,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        self.running_input += out_tok
        if result_text is not None:
            self.running_input += est(result_text)
        return usage


# --- semantics-driven mutations (each returns candidate SQL strings) --------


def _alias_map(ast: exp.Expression) -> dict[str, str]:
    m: dict[str, str] = {}
    for t in ast.find_all(exp.Table):
        m[t.name.lower()] = t.name.lower()
        if t.alias:
            m[t.alias.lower()] = t.name.lower()
    return m


def mut_hallucinated_column(ast, tables, catalog):
    return [f'SELECT no_such_column FROM "{tables[0]}"']


def mut_syntax(ast, tables, catalog):
    return [f'SELECT * FROM "{tables[0]}" WHERE']


def mut_hallucinated_table(ast, tables, catalog):
    a = ast.copy()
    t = next(iter(a.find_all(exp.Table)), None)
    if t is not None and t.alias:  # alias present -> column refs stay valid
        t.set("this", exp.to_identifier("nonexistent_table"))
        return [a.sql(dialect="sqlite")]
    return ["SELECT * FROM nonexistent_table"]


def mut_empty(ast, tables, catalog):
    # Over-restrict on a column the gold actually references, using the gold's
    # own qualifier so it resolves regardless of aliasing.
    col = next(iter(ast.find_all(exp.Column)), None)
    if col is None:
        return []
    cond = f"{col.sql(dialect='sqlite')} = '__no_such_value__'"
    return [ast.copy().where(cond, append=True, dialect="sqlite").sql(dialect="sqlite")]


def mut_wrong_filter(ast, tables, catalog):
    a = ast.copy()
    where = a.find(exp.Where)
    if not where:
        return []
    for eq in where.find_all(exp.EQ):
        left, right = eq.left, eq.right
        if isinstance(left, exp.Column) and isinstance(right, exp.Literal):
            eq.replace(exp.NEQ(this=left.copy(), expression=right.copy()))
            return [a.sql(dialect="sqlite")]
        if isinstance(right, exp.Column) and isinstance(left, exp.Literal):
            eq.replace(exp.NEQ(this=right.copy(), expression=left.copy()))
            return [a.sql(dialect="sqlite")]
    return []


def mut_wrong_agg(ast, tables, catalog):
    a = ast.copy()
    for f in a.find_all(exp.AggFunc):
        if isinstance(f, exp.Min):
            f.replace(exp.Max(this=f.this.copy()))
            return [a.sql(dialect="sqlite")]
        if isinstance(f, exp.Max):
            f.replace(exp.Min(this=f.this.copy()))
            return [a.sql(dialect="sqlite")]
    a = ast.copy()
    grp = a.find(exp.Group)
    if grp:
        grp.pop()
        return [a.sql(dialect="sqlite")]
    return []


def mut_bad_join(ast, tables, catalog):
    """Change a join key to a different real column of the same table. Multiple
    candidates so a type-mismatch (empty/error) can be skipped for a good one."""
    amap = _alias_map(ast)
    out: list[str] = []
    for eq in ast.find_all(exp.EQ):
        left, right = eq.left, eq.right
        if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
            continue
        rt = amap.get(right.table.lower()) if right.table else None
        if rt is None or rt not in catalog:
            continue
        cur = right.name.lower()
        for cand in sorted(c for c in catalog[rt] if c != cur):
            a = ast.copy()
            # re-find the same EQ position in the copy
            for e2 in a.find_all(exp.EQ):
                if e2.sql() == eq.sql():
                    e2.right.set("this", exp.to_identifier(cand))
                    out.append(a.sql(dialect="sqlite"))
                    break
    return out


MUTATORS = {
    "hallucinated-column": mut_hallucinated_column,
    "syntax-error": mut_syntax,
    "hallucinated-table": mut_hallucinated_table,
    "empty-result": mut_empty,
    "bad-join": mut_bad_join,
    "wrong-aggregation": mut_wrong_agg,
    "wrong-filter": mut_wrong_filter,
}


def _sane(scenario: str, pred_sql: str, gold_sql: str, db_path: Path) -> bool:
    """Ground-truth check that the mutation is genuinely the intended kind of
    wrong. Never consults the taxonomy classifier."""
    s = score(pred_sql, gold_sql, db_path, timeout_s=30.0)
    if scenario in ("hallucinated-column", "hallucinated-table", "syntax-error"):
        return not s.pred.ok
    if scenario == "empty-result":
        return (
            s.pred.ok
            and s.pred.rows is not None
            and len(s.pred.rows) == 0
            and s.gold.ok
            and s.gold.rows is not None
            and len(s.gold.rows) > 0
        )
    # bad-join / wrong-aggregation / wrong-filter: executes, wrong, non-empty
    return (
        s.pred.ok and s.ex == 0 and s.pred.rows is not None and len(s.pred.rows) > 0
    )


def make_pred(scenario, gold_sql, tables, catalog, db_path):
    """Return a mutated pred SQL that passes sanity, or None if ineligible."""
    ast = sqlglot.parse_one(gold_sql, read="sqlite")
    for cand in MUTATORS[scenario](ast, tables, catalog):
        if _sane(scenario, cand, gold_sql, db_path):
            return cand
    return None


# --- turn construction ------------------------------------------------------


def build_turns(scenario, gold_sql, pred_sql, tables, executor, user_text):
    sim = UsageSim(user_text)
    turns: list[dict] = []

    def emit(blocks, result_text, *, stop="tool_use", attempts=None):
        turn = {"stop_reason": stop, "content": blocks, "usage": sim.turn(blocks, result_text)}
        if attempts is not None:
            turn["attempts"] = attempts
        turns.append(turn)

    def describe_all(step):
        r = executor.execute("describe_tables", {"tables": tables})
        emit([tool_use(step, "describe_tables", {"tables": tables})], r.content)

    lt = executor.execute("list_tables", {})

    if scenario == "turn-cap":
        for i in range(8):
            describe_all(i)
        return turns

    if scenario == "hallucinated-table-recovered":
        emit([tool_use(0, "list_tables", {})], lt.content)
        bad = executor.execute("describe_tables", {"tables": ["nonexistent_table"]})
        emit([tool_use(1, "describe_tables", {"tables": ["nonexistent_table"]})], bad.content)
        describe_all(2)
        emit([tool_use(3, "submit_sql", {"sql": gold_sql})], None)
        return turns

    attempts = None
    if scenario == "rate-limit-retry":
        attempts = [
            {"outcome": "error", "error_type": "RateLimitError",
             "http_status": 429, "retry_after_s": 1.0, "latency_ms": 5.0},
            {"outcome": "ok", "latency_ms": 8.0},
        ]
    emit([tool_use(0, "list_tables", {})], lt.content, attempts=attempts)
    describe_all(1)
    submit_sql = gold_sql if scenario in PASS_SCENARIOS else pred_sql
    emit([tool_use(2, "submit_sql", {"sql": submit_sql})], None)
    return turns


def main() -> None:
    smoke = json.loads(SMOKE.read_text())["tasks"]
    dev = {r["question_id"]: r for r in json.loads(DEV_JSON.read_text())}
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Per-task context.
    ctx = {}
    for task in smoke:
        db = task["db_id"]
        ctx[task["row_index"]] = {
            "gold": dev[task["question_id"]]["SQL"],
            "tables": sorted(real_table_names(CORPUS, db)),
            "catalog": load_catalog(CORPUS, db),
            "db_path": CORPUS / db / f"{db}.sqlite",
            "executor": ToolExecutor(CORPUS, db),
            "user_text": prompts.build_user_message(
                dev[task["question_id"]]["question"],
                dev[task["question_id"]].get("evidence", ""),
                db,
            ),
        }

    assigned: dict[int, str] = {}

    def eligible(scenario: str, row: int) -> str | None:
        """Return a pred SQL (or gold for pass/no-mutation) if the scenario can
        be built for this task, else None."""
        c = ctx[row]
        if scenario in PASS_SCENARIOS or scenario == "turn-cap":
            return c["gold"]
        pred = make_pred(scenario, c["gold"], c["tables"], c["catalog"], c["db_path"])
        return pred

    # Pass 1: guarantee every scenario at least once, on the first eligible task.
    for scenario in GUARANTEED:
        for task in smoke:
            row = task["row_index"]
            if row in assigned:
                continue
            pred = eligible(scenario, row)
            if pred is not None:
                assigned[row] = scenario
                ctx[row]["pred"] = pred
                break
        else:
            raise RuntimeError(f"no smoke task supports scenario {scenario!r}")

    # Pass 2: fill the rest from the filler rotation (first eligible wins).
    fi = 0
    for task in smoke:
        row = task["row_index"]
        if row in assigned:
            continue
        for _ in range(len(FILLERS)):
            scenario = FILLERS[fi % len(FILLERS)]
            fi += 1
            pred = eligible(scenario, row)
            if pred is not None:
                assigned[row] = scenario
                ctx[row]["pred"] = pred
                break
        else:
            raise RuntimeError(f"no filler scenario eligible for row {row}")

    # Emit fixtures + scenario_map.
    scenario_map: dict[str, dict] = {}
    for task in smoke:
        row = task["row_index"]
        scenario = assigned[row]
        c = ctx[row]
        turns = build_turns(
            scenario, c["gold"], c.get("pred"), c["tables"], c["executor"], c["user_text"]
        )
        doc = {
            "scenario": scenario,
            "task_key": f"{task['suite_id']}:{row}",
            "expected_label": FAIL_EXPECTED.get(scenario),  # None for passing
            "turns": turns,
        }
        fname = f"{task['suite_id']}_{row}.json"
        (OUT_DIR / fname).write_text(json.dumps(doc, indent=2) + "\n")
        scenario_map[doc["task_key"]] = {
            "scenario": scenario,
            "fixture": fname,
            "expected_label": doc["expected_label"],
        }

    (OUT_DIR / "scenario_map.json").write_text(
        json.dumps(
            {
                "suite": "smoke",
                "note": (
                    "Mock-provider scenarios. Failing fixtures are gold mutated to "
                    "be genuinely wrong in one way (semantics-driven), sanity-checked "
                    "against the DB, not authored to trip a rule. `expected_label` is "
                    "a CONSTRUCTION/REGRESSION oracle, NOT correctness evidence — see "
                    "docs/taxonomy.md. No mock-run figure may be quoted."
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
