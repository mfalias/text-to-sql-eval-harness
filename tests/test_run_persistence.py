"""Per-task durability, and the provenance gate that a replay must not launder.

Two separate guarantees, tested together because the same tmp suite exercises
both:

**Durability.** A run that dies at task N must leave N-1 real records plus a
reason it stopped. Before this, only ``RequestBudgetExceeded`` was caught, so
any other failure at the API boundary unwound the whole run and took every
completed task with it — at 2 tasks that costs nothing, at 200 it throws away
hours of paid work. The fix must not make failures quieter: the exception is
still raised, unchanged.

**Provenance.** ``usage_source`` / ``accuracy_source`` / ``quotable`` are set in
the runner from ``is_mock`` — the *call site* — and never from the cache layer.
That was asserted in prose but never tested, which is the weaker half of the
2026-07-28 cache-isolation fix: namespacing entries was the instance fix, and
this is the class fix. The failure it bars is a live run replaying fixture
responses and stamping them ``live-api, quotable: true`` — a fabricated
measurement wearing a real run's provenance.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from tsql_eval.agent import run as run_mod
from tsql_eval.agent.run import _build_record, run_suite
from tsql_eval.corpus.suites import Task, write_manifest
from tsql_eval.providers.base import LLMRequest, LLMResponse, Usage

N_TASKS = 4
FAIL_AT = 3  # 1-indexed: tasks 1 and 2 complete, task 3 blows up


def _turn(blocks: list[dict[str, Any]], stop: str = "tool_use") -> dict[str, Any]:
    return {
        "stop_reason": stop,
        "content": blocks,
        "usage": {"input_tokens": 11, "output_tokens": 3},
    }


def _submit_turns(sql: str) -> list[dict[str, Any]]:
    """The shortest trajectory that reaches a scored answer."""
    return [
        _turn([{"type": "tool_use", "id": "tu_0", "name": "list_tables", "input": {}}]),
        _turn(
            [
                {
                    "type": "tool_use",
                    "id": "tu_1",
                    "name": "submit_sql",
                    "input": {"sql": sql},
                }
            ]
        ),
    ]


@pytest.fixture
def env(tmp_path: Path) -> dict[str, Any]:
    """A complete, self-contained 4-task mock suite in a tmp dir.

    Built from the real `write_manifest` rather than a hand-written JSON blob so
    the manifest's content hash is genuine and `read_manifest` accepts it — the
    same path a real run takes.
    """
    corpus = tmp_path / "corpus"
    db_dir = corpus / "mini"
    db_dir.mkdir(parents=True)
    conn = sqlite3.connect(db_dir / "mini.sqlite")
    conn.executescript(
        "CREATE TABLE a (id INTEGER, name TEXT);"
        "INSERT INTO a VALUES (1,'x'),(2,'y'),(3,'z');"
    )
    conn.commit()
    conn.close()

    dev = [
        {
            "question_id": i,
            "db_id": "mini",
            "difficulty": "simple",
            "question": f"question {i}?",
            "evidence": "",
            "SQL": "SELECT COUNT(*) FROM a",
        }
        for i in range(N_TASKS)
    ]
    dev_json = tmp_path / "dev.json"
    dev_json.write_text(json.dumps(dev))

    tasks = [
        Task(
            suite_id="tmp",
            row_index=i,
            question_id=i,
            db_id="mini",
            difficulty="simple",
        )
        for i in range(N_TASKS)
    ]
    suite_path = tmp_path / "tmp.json"
    write_manifest(tasks, suite_path, source="dev.json", release="test", seed=1)

    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    smap: dict[str, Any] = {}
    for t in tasks:
        name = f"tmp_{t.row_index}.json"
        (fixtures / name).write_text(
            json.dumps(
                {
                    "scenario": "correct",
                    "task_key": t.key,
                    "expected_label": None,
                    "turns": _submit_turns("SELECT COUNT(*) FROM a"),
                }
            )
        )
        smap[t.key] = {"scenario": "correct", "fixture": name, "expected_label": None}
    scenario_map = tmp_path / "scenario_map.json"
    scenario_map.write_text(json.dumps({"suite": "tmp", "map": smap}))

    return {
        "suite_path": suite_path,
        "corpus_root": corpus,
        "dev_json": dev_json,
        "runs_dir": tmp_path / "runs",
        "cache_dir": tmp_path / "cache",
        "scenario_map_path": scenario_map,
        "fixtures_dir": fixtures,
    }


def _run(env: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return run_suite(**env, run_id=kw.pop("run_id", "r"), **kw)


def _read(env: dict[str, Any], run_id: str = "r") -> dict[str, Any]:
    return json.loads((env["runs_dir"] / run_id / "run.json").read_text())


def _jsonl(env: dict[str, Any], run_id: str = "r") -> list[dict[str, Any]]:
    path = env["runs_dir"] / run_id / "tasks.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


# --------------------------------------------------------------------------
# Durability
# --------------------------------------------------------------------------


def test_completed_run_says_so_positively(env: dict[str, Any]) -> None:
    """The control. `completed` must be asserted, not inferred from silence."""
    record = _run(env)
    assert record["termination"]["reason"] == "completed"
    assert record["termination"]["detail"] is None
    assert record["tasks_attempted"] == N_TASKS
    assert record["tasks_in_suite"] == N_TASKS
    assert len(_jsonl(env)) == N_TASKS


def test_failure_mid_suite_keeps_completed_records_and_a_reason(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole point: task 3 of 4 explodes; tasks 1 and 2 survive intact.

    The injected failure is an arbitrary RuntimeError raised from inside the
    agent loop — deliberately *not* RequestBudgetExceeded, since that path was
    already handled. This is the shape of the 2026-07-28 live failure: an
    unexpected exception at the API boundary, mid-suite.
    """
    real = run_mod.loop.run_task
    calls = {"n": 0}

    def flaky(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == FAIL_AT:
            raise RuntimeError("injected: provider exploded at task 3")
        return real(*a, **k)

    monkeypatch.setattr(run_mod.loop, "run_task", flaky)

    # The failure is NOT swallowed — it still reaches the caller unchanged.
    with pytest.raises(RuntimeError, match="injected: provider exploded"):
        _run(env)

    record = _read(env)
    assert record["tasks_attempted"] == FAIL_AT - 1 == 2
    assert record["tasks_in_suite"] == N_TASKS
    assert len(record["rows"]) == 2

    term = record["termination"]
    assert term["reason"] == "error"
    assert "RuntimeError" in term["detail"]
    assert "injected: provider exploded" in term["detail"]

    # The surviving records are real, not stubs: both scored against the real DB.
    assert [r["ex"] for r in record["rows"]] == [1, 1]
    assert all(r["final_sql_present"] for r in record["rows"])

    # One trace file per completed task, and no trace for the task that died.
    traces = sorted(p.name for p in (env["runs_dir"] / "r" / "tasks").glob("*.json"))
    assert traces == ["tmp_0.json", "tmp_1.json"]


def test_rows_are_durable_per_task_not_only_at_the_end(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`tasks.jsonl` is the crash-durable half: flushed per task, so it survives
    a kill that never runs `finally`."""
    real = run_mod.loop.run_task
    calls = {"n": 0}

    def flaky(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == FAIL_AT:
            raise RuntimeError("boom")
        return real(*a, **k)

    monkeypatch.setattr(run_mod.loop, "run_task", flaky)
    with pytest.raises(RuntimeError):
        _run(env)

    lines = _jsonl(env)
    assert len(lines) == 2, "a completed task's row was still only in memory"
    assert [r["key"] for r in lines] == ["tmp:0", "tmp:1"]
    # And it agrees with the record assembled in `finally` — one source of truth
    # written twice, not two drifting ones.
    assert lines == _read(env)["rows"]


def test_keyboard_interrupt_also_leaves_a_record(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """BaseException, not Exception: Ctrl-C at task 150 is exactly the case
    where losing 149 completed tasks hurts most."""
    real = run_mod.loop.run_task
    calls = {"n": 0}

    def interrupted(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == FAIL_AT:
            raise KeyboardInterrupt
        return real(*a, **k)

    monkeypatch.setattr(run_mod.loop, "run_task", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _run(env)

    record = _read(env)
    assert record["termination"]["reason"] == "error"
    assert "KeyboardInterrupt" in record["termination"]["detail"]
    assert record["tasks_attempted"] == 2


def test_partial_run_is_never_quotable(env: dict[str, Any]) -> None:
    """A truncated live run has real numbers over a non-random prefix of the
    suite — the shape most likely to be mistaken for a result.

    Exercised through `_build_record` because the interesting case is a *live*
    run that died, which cannot be produced without a key.
    """
    base: dict[str, Any] = {
        "run_id": "x",
        "doc": {"suite_id": "tmp", "content_sha256": "deadbeef"},
        "cached": _FakeCached(hits=0, misses=4),
        "model": "claude-haiku-4-5",
        "thinking": "disabled",
        "turn_cap": 6,
        "tasks": [1, 2, 3, 4],
        "rows": [{"scenario": None, "stop_condition": "submitted"}] * 2,
        "is_mock": False,
        "budget": _FakeBudget(),
        "budget_exceeded": None,
        "estimate": None,
        "spend": _FakeSpend(),
        "harness_sha": "abc1234",
        "pricing_epoch": "default",
        "rate": _FakeRate(),
        "cost_total": 1.0,
        "usage_total": {"input_tokens": 1},
        "ex_sum": 2,
    }

    done = _build_record(**base, termination={"reason": "completed", "detail": None})
    assert done["quotable"] is True

    for reason in ("error", "request_budget_exceeded", "in_progress"):
        partial = _build_record(**base, termination={"reason": reason, "detail": "d"})
        assert partial["quotable"] is False, f"{reason} run was marked quotable"


# --------------------------------------------------------------------------
# Provenance — the class fix
# --------------------------------------------------------------------------


class _FakeBudget:
    def to_dict(self) -> dict[str, Any]:
        return {"limit": 99, "used": 0}


class _FakeSpend:
    def to_dict(self) -> dict[str, Any]:
        return {"estimate_usd": 0.0, "spent_usd": 0.0, "exceeded": False}


class _FakeRate:
    def to_dict(self) -> dict[str, Any]:
        return {"model": "m"}


class _FakeCached:
    name = "cached:stub"

    def __init__(self, hits: int, misses: int) -> None:
        self.hits = hits
        self.misses = misses


def test_provenance_is_a_function_of_the_call_site_not_the_cache(
    env: dict[str, Any],
) -> None:
    """The gap recorded on 2026-07-28: this was asserted, never tested.

    Identical inputs, opposite cache behaviour (all-miss vs all-hit). If any
    provenance field moved with the cache, a fully-replayed run could describe
    itself differently from the run that populated it — which is the only way a
    fixture-backed response could ever end up stamped `live-api`.
    """
    common: dict[str, Any] = {
        "run_id": "x",
        "doc": {"suite_id": "tmp", "content_sha256": "deadbeef"},
        "model": "claude-haiku-4-5",
        "thinking": "disabled",
        "turn_cap": 6,
        "tasks": [1, 2],
        "rows": [{"scenario": None, "stop_condition": "submitted"}] * 2,
        "budget": _FakeBudget(),
        "budget_exceeded": None,
        "estimate": None,
        "spend": _FakeSpend(),
        "harness_sha": "abc1234",
        "termination": {"reason": "completed", "detail": None},
        "pricing_epoch": "default",
        "rate": _FakeRate(),
        "cost_total": 0.0,
        "usage_total": {"input_tokens": 0},
        "ex_sum": 1,
    }
    fields = ("usage_source", "accuracy_source", "quotable")

    for is_mock, expected in (
        (True, ("synthetic-mock", "synthetic-fixtures", False)),
        (False, ("live-api", "live-model", True)),
    ):
        all_miss = _build_record(
            **common, is_mock=is_mock, cached=_FakeCached(hits=0, misses=2)
        )
        all_hit = _build_record(
            **common, is_mock=is_mock, cached=_FakeCached(hits=2, misses=0)
        )
        assert tuple(all_miss[f] for f in fields) == expected
        assert tuple(all_hit[f] for f in fields) == expected, (
            "a fully-replayed run described its provenance differently from the "
            "run that populated the cache"
        )


def test_replayed_mock_run_stays_mock_end_to_end(env: dict[str, Any]) -> None:
    """The same guarantee through the real runner: run twice, second is 100%
    replay, provenance unchanged."""
    first = _run(env, run_id="a")
    second = _run(env, run_id="b")

    assert first["cache"]["misses"] > 0 and first["cache"]["hits"] == 0
    assert second["cache"]["hits"] == first["cache"]["misses"]
    assert second["cache"]["misses"] == 0, "second run was not a pure replay"

    for rec in (first, second):
        assert rec["usage_source"] == "synthetic-mock"
        assert rec["accuracy_source"] == "synthetic-fixtures"
        assert rec["quotable"] is False


def test_live_run_over_a_mock_populated_cache_calls_the_real_provider(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The end-to-end version of the fabricated-measurement scenario.

    Set up exactly the trap: a cache already full of fixture responses, then a
    live-configured run of the *same* suite. If the mock entries were reachable,
    the live run would replay fixture SQL and — because `usage_source` is set
    from the call site — stamp it `live-api, quotable: true`.

    The stub provider stands in for `AnthropicClient` so no key and no network
    are needed; it returns text distinguishable from any fixture, and counts its
    own calls. Every model turn must come from it.
    """
    _run(env, run_id="mock-first")
    mock_entries = list((env["cache_dir"] / "mock").glob("*.json"))
    assert mock_entries, "precondition failed: no fixture entries were cached"

    calls = {"n": 0}

    class _StubLive:
        name = "anthropic"

        def __init__(self, budget: Any = None) -> None:
            self.budget = budget

        def count_tokens(self, req: LLMRequest) -> int:
            # The pre-run estimate calls this; it is free on the real client and
            # must not be charged against the request budget.
            return 900

        def complete(self, req: LLMRequest) -> LLMResponse:
            calls["n"] += 1
            # Answer immediately with a query no fixture uses, so a replayed
            # fixture would be visible in the trace rather than merely inferred.
            return LLMResponse(
                content=[
                    {
                        "type": "tool_use",
                        "id": "tu_live",
                        "name": "submit_sql",
                        "input": {"sql": "SELECT COUNT(*) FROM a -- LIVE"},
                    }
                ],
                stop_reason="tool_use",
                model=req.model,
                usage=Usage(input_tokens=7, output_tokens=2),
                attempts=[],
            )

    monkeypatch.setattr(
        "tsql_eval.providers.anthropic_client.AnthropicClient", _StubLive
    )

    record = _run(env, run_id="live", provider_name="anthropic")

    assert calls["n"] == N_TASKS, "a live turn was served from cache"
    assert record["cache"]["hits"] == 0, "live run read the mock's namespace"
    assert record["usage_source"] == "live-api"
    assert record["accuracy_source"] == "live-model"
    assert record["quotable"] is True

    # And the SQL that was scored is the live provider's, not a fixture's.
    traces = (env["runs_dir"] / "live" / "tasks").glob("*.json")
    for p in traces:
        assert "-- LIVE" in json.loads(p.read_text())["final_sql"]
