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
from ..providers.budget import RequestBudget, RequestBudgetExceeded, default_limit
from ..providers.cache import CachingProvider
from ..providers.mock import MockProvider, Scenario
from ..providers.spend import (
    Estimate,
    SpendCeilingExceeded,
    SpendTracker,
    estimate_run_cost,
)
from ..report.trace import harness_sha as _harness_sha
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
    runs_dir: str | Path,
    cache_dir: str | Path,
    scenario_map_path: str | Path | None = None,
    fixtures_dir: str | Path | None = None,
    provider_name: str = "mock",
    model: str = "claude-sonnet-5",
    pricing_epoch: str = pricing.DEFAULT_EPOCH,
    thinking: str = "disabled",
    turn_cap: int = loop.DEFAULT_TURN_CAP,
    timeout_s: float = 30.0,
    run_id: str | None = None,
    max_tasks: int | None = None,
    request_limit: int | None = None,
    spend_factor: float = 1.2,
) -> dict[str, Any]:
    doc, tasks = read_manifest(Path(suite_path))
    if max_tasks is not None:
        # Deliberately a prefix of the frozen manifest, not a resample: the
        # suite's membership and ordering stay exactly as committed, so a
        # 2-task plumbing check is a strict subset of the 30-task run and the
        # two are directly comparable.
        tasks = tasks[:max_tasks]
    dev = {r["question_id"]: r for r in json.loads(Path(dev_json).read_text())}
    rate = pricing.resolve_rate(model, pricing_epoch)

    is_mock = provider_name == "mock"

    # Fixtures are a mock-only concept. A live run has no scenario to bind, so
    # requiring the map would make the live path depend on mock scaffolding.
    smap: dict[str, Any] = {}
    if is_mock:
        if scenario_map_path is None or fixtures_dir is None:
            raise ValueError(
                "the mock provider needs scenario_map_path and fixtures_dir"
            )
        smap = json.loads(Path(scenario_map_path).read_text())["map"]

    # The request ceiling is created per run and enforced inside the client on
    # every HTTP attempt (retries included). Independent of the cost estimate by
    # design — see providers/budget.py.
    limit = request_limit if request_limit is not None else default_limit(len(tasks))
    budget = RequestBudget(limit=limit)

    provider: Any
    if is_mock:
        provider = MockProvider()
    elif provider_name == "anthropic":
        from ..providers.anthropic_client import AnthropicClient

        provider = AnthropicClient(budget=budget)
    else:
        raise ValueError(f"unknown provider: {provider_name!r} (mock|anthropic)")
    cached = CachingProvider(provider, cache_dir)
    budget_exceeded: RequestBudgetExceeded | None = None
    spend_exceeded: SpendCeilingExceeded | None = None
    sha = _harness_sha()

    # Pre-run cost estimate — the last of Now #2's live-only criteria. Built from
    # a *real* count_tokens call on the first task's first-round prompt, which is
    # free and consumes no credits. Mock runs skip it: there is no spend to bound
    # and no client to count with.
    estimate: Estimate | None = None
    if not is_mock and tasks:
        first = dev[tasks[0].question_id]
        probe = loop.build_first_round_request(
            corpus_root=corpus_root,
            db_id=tasks[0].db_id,
            question=first["question"],
            evidence=first.get("evidence", ""),
            model=model,
            thinking=thinking,
        )
        estimate = estimate_run_cost(
            n_tasks=len(tasks),
            first_round_input_tokens=provider.count_tokens(probe),
            rate=rate,
        )
    spend = SpendTracker(
        estimate_usd=(estimate.usd if estimate else 0.0), factor=spend_factor
    )

    if run_id is None:
        run_id = f"{doc['suite_id']}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    run_dir = Path(runs_dir) / run_id
    tasks_dir = run_dir / "tasks"
    # Created up front, not at the end: everything below persists as it goes,
    # so the directory has to exist before the first task rather than after the
    # last one.
    run_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    ex_sum = 0
    cost_total = 0.0
    usage_total = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }

    # How the loop ended. `completed` is only ever set by falling off the end of
    # the suite, so every other exit — halt, crash, Ctrl-C — leaves a reason
    # behind instead of an absence.
    termination: dict[str, Any] = {"reason": "in_progress", "detail": None}

    # One JSON object per completed task, appended and flushed immediately.
    # This is the crash-durable record: `run.json` is written in the `finally`
    # below, which does not run if the process is killed outright, but a line
    # already flushed here has landed.
    rows_path = run_dir / "tasks.jsonl"

    with open(rows_path, "w") as rows_fh:
        try:
            for t in tasks:
                rec = dev[t.question_id]
                # Fixture binding is mock-only. A live provider has no scenario, and
                # calling bind() on it would be a bug rather than a no-op.
                entry: dict[str, Any] = {"scenario": None}
                if is_mock:
                    entry = smap[t.key]
                    assert fixtures_dir is not None  # guaranteed by the check above
                    scenario = Scenario.load(Path(fixtures_dir) / entry["fixture"])
                    provider.bind(scenario)

                try:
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
                        harness_sha=sha,
                    )
                except RequestBudgetExceeded as exc:
                    # Hard stop. Everything already completed stays on the record —
                    # a halted run reports partial results plus why it halted, rather
                    # than losing the work or pretending the suite finished.
                    budget_exceeded = exc
                    termination = {
                        "reason": "request_budget_exceeded",
                        "detail": str(exc),
                        "failed_task": t.key,
                    }
                    break

                # Score with the real scorer against the real gold DB. Store the
                # execution facts on the trace; failure *labelling* is the taxonomy
                # pass's job (offline, re-runnable), not the runner's.
                db_path = schema_mod.db_path(corpus_root, t.db_id)
                execution = None
                if trace.final_sql is None:
                    ex, reason = 0, "no SQL produced"
                else:
                    scored = score(
                        trace.final_sql, rec["SQL"], db_path, timeout_s=timeout_s
                    )
                    ex, reason = scored.ex, scored.reason
                    execution = _exec_block(scored)

                usage = trace.total_usage()
                row_cost = pricing.cost_usd(usage, rate)
                trace.scoring = {
                    "ex": ex,
                    "reason": reason,
                    "scenario": entry["scenario"],
                    "accuracy_source": "synthetic-fixtures" if is_mock else "live-model",
                    "execution": execution,
                }
                trace.write(tasks_dir)

                ex_sum += ex
                cost_total += row_cost
                for k in usage_total:
                    usage_total[k] += getattr(usage, k)
                row = {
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
                rows.append(row)
                # Append + flush per task. A task is only "done" once its row is on
                # disk, so the last durable line is also the last completed task.
                rows_fh.write(json.dumps(row) + "\n")
                rows_fh.flush()

                # Sampled after the fact, so this bounds spend already incurred
                # plus at most one more task — never a hard cap. RequestBudget is
                # the hard bound; see providers/spend.py.
                try:
                    spend.charge(row_cost)
                except SpendCeilingExceeded as exc:
                    spend_exceeded = exc
                    termination = {
                        "reason": "spend_ceiling_exceeded",
                        "detail": str(exc),
                        "failed_task": t.key,
                    }
                    break
            else:
                termination = {"reason": "completed", "detail": None}
        except BaseException as exc:
            # NOT a wider exception handler: nothing is swallowed. The exception is
            # re-raised unchanged one line down, so the caller sees exactly what it
            # would have seen before. The only thing added is that the reason lands
            # on the run record before it propagates — which makes the failure
            # louder, not quieter, because a crashed run stops being an empty
            # directory and starts being a partial record that says what happened.
            #
            # BaseException rather than Exception so a Ctrl-C or a SystemExit at
            # task 150 also leaves 149 real records plus a reason.
            termination = {
                "reason": "error",
                "detail": f"{type(exc).__name__}: {exc}",
                "failed_task": (rows[-1]["key"] if rows else None),
            }
            raise
        finally:
            record = _build_record(
                run_id=run_id,
                doc=doc,
                cached=cached,
                model=model,
                thinking=thinking,
                turn_cap=turn_cap,
                tasks=tasks,
                rows=rows,
                is_mock=is_mock,
                budget=budget,
                budget_exceeded=budget_exceeded,
                estimate=estimate,
                spend=spend,
                harness_sha=sha,
                termination=termination,
                pricing_epoch=pricing_epoch,
                rate=rate,
                cost_total=cost_total,
                usage_total=usage_total,
                ex_sum=ex_sum,
            )
            with open(run_dir / "run.json", "w") as fh:
                json.dump(record, fh, indent=2)
                fh.write("\n")

    return record


def _build_record(
    *,
    run_id: str,
    doc: dict[str, Any],
    cached: CachingProvider,
    model: str,
    thinking: str,
    turn_cap: int,
    tasks: list[Any],
    rows: list[dict[str, Any]],
    is_mock: bool,
    budget: RequestBudget,
    budget_exceeded: RequestBudgetExceeded | None,
    estimate: Any,
    spend: Any,
    harness_sha: str,
    termination: dict[str, Any],
    pricing_epoch: str,
    rate: Any,
    cost_total: float,
    usage_total: dict[str, int],
    ex_sum: int,
) -> dict[str, Any]:
    """Assemble the run record from whatever the loop got through.

    Split out of ``run_suite`` so the identical record is produced whether the
    suite finished, halted on the request ceiling, or died at task 150 — there
    is no separate, thinner "crash record" shape that a reader would have to
    learn.
    """
    completed = termination["reason"] == "completed"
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
        # --- provenance guards: first-class, not footnotes ---
        # A live run flips all three. The guards exist so a number can never be
        # lifted out of a record without its provenance; that cuts both ways —
        # leaving them set to "synthetic" on a real run would bar a figure that
        # is actually quotable, which is its own kind of wrong.
        "accuracy_source": "synthetic-fixtures" if is_mock else "live-model",
        "usage_source": "synthetic-mock" if is_mock else "live-api",
        # `completed` is part of the gate, not just `halted`: a run that died at
        # task 150 has real numbers over a truncated, non-random prefix of the
        # suite, which is exactly the shape that reads quotable and is not.
        "quotable": (not is_mock) and completed,
        "guard_note": (
            (
                "Mock run. EX is determined by fixture SQL and measures no model; "
                "usage is synthetic. No accuracy or cost figure here may be quoted. "
                "Run with --provider anthropic and a live key to produce real numbers."
            )
            if is_mock
            else (
                "Live run against the real API. Accuracy and usage are measured. "
                "Check `budget`, `halted` and `termination` before quoting: a run "
                "that halted or errored covers a prefix of the suite, and its "
                "aggregates are not comparable to a full one."
            )
        ),
        # --- request ceiling (independent of the cost estimate) ---
        "harness_sha": harness_sha,
        "budget": budget.to_dict(),
        # Pre-run estimate and the 1.2x tracker. `estimate` is null on a mock run
        # — there is no spend to bound and no client to count tokens with.
        "cost_estimate": (estimate.to_dict() if estimate is not None else None),
        "spend_ceiling": spend.to_dict(),
        "halted": budget_exceeded is not None,
        "halt_reason": (str(budget_exceeded) if budget_exceeded else None),
        # Why the loop stopped. Always present, so "the run finished" is a
        # positive assertion on the record rather than the absence of an error.
        "termination": termination,
        "tasks_attempted": len(rows),
        "tasks_in_suite": len(tasks),
        # --- cost accounting (real plumbing, synthetic inputs) ---
        "pricing_epoch": pricing_epoch,
        "rate": rate.to_dict(),
        "cost_usd": round(cost_total, 6),
        "usage_totals": usage_total,
        # --- EX aggregate ---
        # Renamed from `ex_synthetic` on 2026-07-28: the field name must not
        # assert provenance, because on a live run it would assert the wrong
        # one. `accuracy_source` carries that and is the single place to read
        # it. Denominator is tasks *attempted*, so a halted run reports the rate
        # over what actually ran rather than diluting it against the full suite.
        "ex_sum": ex_sum,
        "ex_rate": round(ex_sum / len(rows), 4) if rows else 0.0,
        # --- provenance / breakdowns ---
        "cache": {"hits": cached.hits, "misses": cached.misses},
        "scenario_counts": _tally(rows, "scenario"),
        "stop_conditions": _tally(rows, "stop_condition"),
        "rows": rows,
    }
    return record


def _tally(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r[field]] = out.get(r[field], 0) + 1
    return dict(sorted(out.items()))
