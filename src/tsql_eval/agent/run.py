"""The run orchestrator.

Iterates a suite, runs the specimen agent for each task through the caching
provider, scores the submitted SQL with the *real* ``execute.py`` against the
real gold database, writes one self-contained trace per task, and emits a run
record with aggregates.

Two guards are first-class fields on the run record, not footnotes, because a
mock run measures nothing about any model:

* ``usage_source: synthetic-mock`` — the cost is real *plumbing* over synthetic
  token counts; a real number the moment a key exists, not before.
* ``accuracy_source: synthetic-fixtures`` — EX is determined entirely by the
  SQL authored in the fixtures. No mock-run accuracy figure may be quoted
  anywhere (see docs/agent.md). The report renders this as a banner.

The pricing epoch and the resolved rate are snapshotted so the cost stays
interpretable after Sonnet 5's intro pricing lapses on 2026-08-31.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..corpus.suites import read_manifest
from ..providers import pricing
from ..providers.cache import CachingProvider
from ..providers.mock import MockProvider, Scenario
from ..scoring.execute import score
from . import loop
from . import schema as schema_mod


def _exec_block(scored: Any) -> dict[str, Any]:
    """The execution facts the taxonomy needs, stored on the trace so labels
    re-derive offline without re-running any SQL."""
    def facts(o: Any) -> dict[str, Any]:
        return {
            "ok": o.ok,
            "error": o.error,
            "rowcount": (len(o.rows) if o.rows is not None else None),
            "elapsed_s": round(o.elapsed_s, 4),
        }

    return {"pred": facts(scored.pred), "gold": facts(scored.gold)}


def run_suite(
    *,
    suite_path: str | Path,
    corpus_root: str | Path,
    dev_json: str | Path,
    scenario_map_path: str | Path,
    fixtures_dir: str | Path,
    runs_dir: str | Path,
    cache_dir: str | Path,
    model: str = "claude-sonnet-5",
    pricing_epoch: str = pricing.DEFAULT_EPOCH,
    thinking: str = "disabled",
    turn_cap: int = loop.DEFAULT_TURN_CAP,
    timeout_s: float = 30.0,
    run_id: str | None = None,
) -> dict[str, Any]:
    doc, tasks = read_manifest(Path(suite_path))
    dev = {r["question_id"]: r for r in json.loads(Path(dev_json).read_text())}
    smap = json.loads(Path(scenario_map_path).read_text())["map"]
    rate = pricing.resolve_rate(model, pricing_epoch)

    provider = MockProvider()
    cached = CachingProvider(provider, cache_dir)

    if run_id is None:
        run_id = f"{doc['suite_id']}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    run_dir = Path(runs_dir) / run_id
    tasks_dir = run_dir / "tasks"

    rows: list[dict[str, Any]] = []
    ex_sum = 0
    cost_total = 0.0
    usage_total = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }

    for t in tasks:
        rec = dev[t.question_id]
        # Bind the mock to this task's scenario before the agent runs.
        entry = smap[t.key]
        scenario = Scenario.load(Path(fixtures_dir) / entry["fixture"])
        provider.bind(scenario)

        trace = loop.run_task(
            cached,
            corpus_root=corpus_root,
            suite_id=t.suite_id,
            row_index=t.row_index,
            question_id=t.question_id,
            db_id=t.db_id,
            difficulty=t.difficulty,
            question=rec["question"],
            evidence=rec.get("evidence", ""),
            model=model,
            thinking=thinking,
            turn_cap=turn_cap,
        )

        # Score with the real scorer against the real gold DB. Store the
        # execution facts on the trace; failure *labelling* is the taxonomy
        # pass's job (offline, re-runnable), not the runner's.
        db_path = schema_mod.db_path(corpus_root, t.db_id)
        execution = None
        if trace.final_sql is None:
            ex, reason = 0, "no SQL produced"
        else:
            scored = score(trace.final_sql, rec["SQL"], db_path, timeout_s=timeout_s)
            ex, reason = scored.ex, scored.reason
            execution = _exec_block(scored)

        usage = trace.total_usage()
        row_cost = pricing.cost_usd(usage, rate)
        trace.scoring = {
            "ex": ex,
            "reason": reason,
            "scenario": entry["scenario"],
            "accuracy_source": "synthetic-fixtures",
            "execution": execution,
        }
        trace.write(tasks_dir)

        ex_sum += ex
        cost_total += row_cost
        for k in usage_total:
            usage_total[k] += getattr(usage, k)
        rows.append(
            {
                "key": t.key,
                "row_index": t.row_index,
                "question_id": t.question_id,
                "db_id": t.db_id,
                "difficulty": t.difficulty,
                "scenario": entry["scenario"],
                "ex": ex,
                "reason": reason,
                "stop_condition": trace.stop_condition,
                "n_rounds": trace.n_rounds,
                "final_sql_present": trace.final_sql is not None,
                "usage": usage.to_dict(),
                "cost_usd": round(row_cost, 6),
            }
        )

    record = {
        "run_id": run_id,
        "suite": doc["suite_id"],
        "manifest_sha256": doc["content_sha256"],
        "provider": cached.name,
        "model": model,
        "thinking": thinking,
        "prompt_version": loop.prompts.PROMPT_VERSION,
        "agent_version": loop.AGENT_VERSION,
        "turn_cap": turn_cap,
        "n": len(tasks),
        # --- synthetic guards: first-class, not footnotes ---
        "accuracy_source": "synthetic-fixtures",
        "usage_source": "synthetic-mock",
        "quotable": False,
        "guard_note": (
            "Mock run. EX is determined by fixture SQL and measures no model; "
            "usage is synthetic. No accuracy or cost figure here may be quoted. "
            "Swap provider=anthropic with a live key to produce real numbers."
        ),
        # --- cost accounting (real plumbing, synthetic inputs) ---
        "pricing_epoch": pricing_epoch,
        "rate": rate.to_dict(),
        "cost_usd": round(cost_total, 6),
        "usage_totals": usage_total,
        # --- EX aggregate (synthetic) ---
        "ex_sum": ex_sum,
        "ex_synthetic": round(ex_sum / len(tasks), 4) if tasks else 0.0,
        # --- provenance / breakdowns ---
        "cache": {"hits": cached.hits, "misses": cached.misses},
        "scenario_counts": _tally(rows, "scenario"),
        "stop_conditions": _tally(rows, "stop_condition"),
        "rows": rows,
    }
    run_dir.mkdir(parents=True, exist_ok=True)
    with open(run_dir / "run.json", "w") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    return record


def _tally(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r[field]] = out.get(r[field], 0) + 1
    return dict(sorted(out.items()))
