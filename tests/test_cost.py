"""Cost accounting: cache multipliers and pricing-epoch snapshotting."""

from __future__ import annotations

import pytest

from tsql_eval.providers import pricing
from tsql_eval.providers.base import Usage


def test_plain_input_output_cost():
    rate = pricing.resolve_rate("claude-sonnet-5", "sonnet-5-intro-through-2026-08-31")
    # 1M input @ $2, 1M output @ $10.
    u = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert pricing.cost_usd(u, rate) == pytest.approx(12.0)


def test_cache_multipliers():
    rate = pricing.resolve_rate("claude-sonnet-5")
    # cache read ~0.1x, cache write ~1.25x of the input rate.
    read = pricing.cost_usd(Usage(cache_read_input_tokens=1_000_000), rate)
    write = pricing.cost_usd(Usage(cache_creation_input_tokens=1_000_000), rate)
    assert read == pytest.approx(0.1 * 2.0)
    assert write == pytest.approx(1.25 * 2.0)


def test_epoch_snapshot_differs():
    intro = pricing.resolve_rate("claude-sonnet-5", "sonnet-5-intro-through-2026-08-31")
    std = pricing.resolve_rate("claude-sonnet-5", "sonnet-5-standard")
    assert intro.input_per_mtok == 2.0 and std.input_per_mtok == 3.0
    d = intro.to_dict()
    assert d["pricing_epoch"] == "sonnet-5-intro-through-2026-08-31"
    assert "ends 2026-08-31" in d["note"]


def test_unknown_epoch_or_model_raises():
    with pytest.raises(KeyError):
        pricing.resolve_rate("claude-sonnet-5", "no-such-epoch")
    with pytest.raises(KeyError):
        pricing.resolve_rate("claude-nonexistent", pricing.DEFAULT_EPOCH)


# --- report rendering on the live path (added 2026-07-29) -------------------
#
# The first live run crashed in the renderer *after* the API calls were paid
# for: `scenario` is a mock-only field, None on every live run, and
# html.escape(None) raises. The mock path could never catch it because the mock
# always sets a scenario. Same class as the provider-swap defect of 2026-07-28
# — a live-only code path that had never executed.


def _live_row(**over):
    row = {
        "key": "smoke:40",
        "row_index": 40,
        "question_id": 40,
        "db_id": "california_schools",
        "difficulty": "moderate",
        "scenario": None,  # live runs have no fixture
        "ex": 1,
        "reason": "match",
        "stop_condition": "submitted",
        "n_rounds": 3,
        "final_sql_present": True,
        "usage": {
            "input_tokens": 7009,
            "output_tokens": 325,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
        "cost_usd": 0.008634,
    }
    row.update(over)
    return row


def _record(**over):
    rec = {
        "run_id": "live-x",
        "suite": "smoke",
        "manifest_sha256": "0" * 64,
        "provider": "cached:anthropic",
        "model": "claude-haiku-4-5",
        "thinking": "omit",
        "prompt_version": "abc123",
        "agent_version": "0.1.0",
        "turn_cap": 6,
        "n": 1,
        "accuracy_source": "live-model",
        "usage_source": "live-api",
        "quotable": True,
        "guard_note": "live",
        "termination": {"reason": "completed", "detail": None},
        "tasks_attempted": 1,
        "pricing_epoch": "haiku-4-5-standard",
        "rate": {"model": "claude-haiku-4-5"},
        "cost_usd": 0.008634,
        "usage_totals": {"input_tokens": 7009, "output_tokens": 325},
        "ex_sum": 1,
        "ex_rate": 1.0,
        "cache": {"hits": 0, "misses": 3},
        "scenario_counts": {},
        "stop_conditions": {"submitted": 1},
        "rows": [_live_row()],
    }
    rec.update(over)
    return rec


def test_report_renders_a_live_run_with_no_scenario(tmp_path):
    """The regression: a None scenario must not blow up the renderer."""
    from tsql_eval.report.render import render_run

    out = render_run(_record(), tmp_path / "r.html")
    html_text = out.read_text()
    assert "live" in html_text
    assert "SYNTHETIC RUN" not in html_text, "a measured run was banner-guarded"


def test_live_run_is_not_labelled_synthetic(tmp_path):
    """The inverse guard. Calling a measured figure synthetic bars a number
    that is actually quotable — its own kind of wrong (see run.py)."""
    from tsql_eval.report.render import render_run

    live = render_run(_record(), tmp_path / "live.html").read_text()
    assert "EX* and $* are synthetic" not in live
    assert "Usage totals (measured)" in live

    mock = render_run(
        _record(
            quotable=False,
            usage_source="synthetic-mock",
            accuracy_source="synthetic-fixtures",
            rows=[_live_row(scenario="correct")],
        ),
        tmp_path / "mock.html",
    ).read_text()
    assert "SYNTHETIC RUN — NOT QUOTABLE" in mock
    assert "Usage totals (synthetic)" in mock


def test_incomplete_run_shows_its_termination(tmp_path):
    """`quotable` depends on termination, so the report must show it."""
    from tsql_eval.report.render import render_run

    out = render_run(
        _record(
            quotable=False,
            termination={"reason": "error", "detail": "RuntimeError: boom"},
            tasks_attempted=1,
            n=30,
        ),
        tmp_path / "err.html",
    ).read_text()
    assert "error" in out
    assert "1/30 tasks" in out


# --- harness git SHA on the trace (2026-07-30) ------------------------------


def test_harness_sha_marks_a_dirty_tree():
    """`-dirty` matters more than the SHA: it says the run cannot be reproduced
    from any commit, which is what a reader needs before quoting a number."""
    import subprocess

    from tsql_eval.report.trace import harness_sha

    sha = harness_sha()
    assert sha != "unknown"
    porcelain = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=False
    ).stdout.strip()
    assert sha.endswith("-dirty") == bool(porcelain)


def test_harness_sha_never_raises_outside_a_repo(tmp_path):
    """A trace whose provenance is honestly unknown beats a trace that cannot be
    written at all."""
    from tsql_eval.report.trace import harness_sha

    assert harness_sha(tmp_path) == "unknown"


def test_run_record_and_trace_report_the_same_sha():
    """One run must not report two provenances.

    Caught 2026-07-30: the run record carried `8a36f13-dirty` while every trace
    in the same run said `unknown`, because the SHA reached `_build_record` but
    not `run_task`. A reader trusting the trace would attribute a metric to no
    commit at all. Pinned so the two cannot drift apart again.
    """
    import json
    from pathlib import Path as _P

    root = _P(__file__).resolve().parents[1]
    run_dir = root / "runs" / "mock-guards-20260730"
    if not run_dir.exists():
        pytest.skip("reference mock run not present")
    record = json.loads((run_dir / "run.json").read_text())
    traces = sorted(run_dir.glob("tasks/*.json"))
    assert traces, "run has no traces"
    for p in traces:
        assert json.loads(p.read_text())["harness_sha"] == record["harness_sha"]
    # FIXED 2026-07-31. This line was `assert record["harness_sha"] == harness_sha()`,
    # which compared a frozen artifact to a moving value: the reference run recorded
    # `8a36f13-dirty` and `harness_sha()` returns whatever HEAD is now. It could only
    # pass at the exact commit that produced the run, so it had failed on every commit
    # since the one that wrote it — a red suite that said nothing about the invariant.
    #
    # Comparing the record to the traces is what the loop above already does, so
    # repeating it here would assert nothing. What the loop *cannot* catch is both
    # sides agreeing on no provenance at all: if record and traces all read "unknown"
    # the loop passes while the run is unattributable. That is the residual, and it is
    # commit-independent, so it is what this line checks now.
    assert record["harness_sha"] != "unknown"


# A trace as it was written before `harness_sha` existed, with made-up values. It is
# a literal and not built from TaskTrace: a built one would gain any field added
# later, so it could not show that a real old trace had stopped loading.
_PRE_FIELD_TRACE = {
    "suite_id": "example",
    "row_index": 999_999,
    "question_id": 999_999,
    "db_id": "example_db",
    "difficulty": "simple",
    "question": "How many widgets are there?",
    "evidence": "",
    "provider": "mock",
    "model": "example-model",
    "thinking": "disabled",
    "prompt_version": "example",
    "agent_version": "0.0.0",
    "turn_cap": 6,
    "transcript": [{"role": "user", "content": "How many widgets are there?"}],
    "system": "example",
    "steps": [
        {
            "request_sha256": "0" * 64,
            "response": {
                "content": [],
                "stop_reason": "end_turn",
                "model": "example-model",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
            "attempts": [],
        }
    ],
    "final_sql": "SELECT COUNT(*) FROM widgets",
    "tool_call_sequence": ["submit_sql"],
    "tables_requested": [],
    "stop_condition": "submitted",
    "n_rounds": 1,
    "scoring": None,
}


def _write_pre_field_trace(tmp_path):
    import json

    path = tmp_path / "pre_field.json"
    path.write_text(json.dumps(_PRE_FIELD_TRACE))
    return path


def test_pre_field_trace_reads_as_provenance_absent_not_unknown(tmp_path):
    """A trace written before `harness_sha` existed must be readable, and must not
    claim its provenance was checked.

    Found 2026-07-31: making `harness_sha` required broke `TaskTrace.read` for every
    trace that predates it — 0 of 230 across both live runs — which silently made
    the "re-run the taxonomy over every historical run for $0" property false.
    """
    from tsql_eval.report.trace import NO_SHA_RECORDED, TaskTrace

    t = TaskTrace.read(_write_pre_field_trace(tmp_path))
    assert t.harness_sha == NO_SHA_RECORDED
    # The whole point of a separate sentinel: absent is not ambiguous.
    assert t.harness_sha != "unknown"


def test_the_sentinel_is_read_only_and_never_written(tmp_path):
    """Reading is widened; writing is not. A new trace cannot acquire the sentinel
    by omission — the constructor still demands a real value, so the only way to get
    `no_sha_recorded` is to read a file that genuinely predates the field."""
    import json

    from tsql_eval.report.trace import NO_SHA_RECORDED, TaskTrace

    t = TaskTrace.read(_write_pre_field_trace(tmp_path))
    out = json.loads((t.write(tmp_path / "out")).read_text())
    # Round-tripping preserves the sentinel rather than upgrading it to a real SHA:
    # rewriting the file must not invent provenance the original never had.
    assert out["harness_sha"] == NO_SHA_RECORDED
