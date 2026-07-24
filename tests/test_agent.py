"""Agent loop: stop conditions and derived taxonomy fields.

Uses a throwaway two-table database built in a tmp dir — no dependency on the
real corpus, same convention as test_readonly.
"""

from __future__ import annotations

import sqlite3

import pytest

from tsql_eval.agent.loop import run_task
from tsql_eval.providers.mock import MockProvider, Scenario


@pytest.fixture
def corpus(tmp_path):
    """A minimal corpus_root with one database 'mini' (tables a, b)."""
    db_dir = tmp_path / "mini"
    db_dir.mkdir()
    conn = sqlite3.connect(db_dir / "mini.sqlite")
    conn.executescript(
        """
        CREATE TABLE a (id INTEGER, name TEXT);
        INSERT INTO a VALUES (1,'x'),(2,'y');
        CREATE TABLE b (id INTEGER);
        INSERT INTO b VALUES (1);
        """
    )
    conn.commit()
    conn.close()
    return tmp_path


def _tu(step, name, inp):
    return {"type": "tool_use", "id": f"tu_{step}", "name": name, "input": inp}


def _turn(blocks):
    return {"stop_reason": "tool_use", "content": blocks, "usage": {"input_tokens": 5, "output_tokens": 2}}


def _run(corpus, turns, turn_cap=6):
    mock = MockProvider(Scenario(name="s", task_key="smoke:0", turns=turns))
    return run_task(
        mock,
        corpus_root=corpus,
        suite_id="smoke",
        row_index=0,
        question_id=0,
        db_id="mini",
        difficulty="simple",
        question="how many rows in a?",
        evidence="",
        model="claude-sonnet-5",
        turn_cap=turn_cap,
    )


def test_submitted_sets_final_sql(corpus):
    turns = [
        _turn([_tu(0, "list_tables", {})]),
        _turn([_tu(1, "describe_tables", {"tables": ["a"]})]),
        _turn([_tu(2, "submit_sql", {"sql": "SELECT COUNT(*) FROM a"})]),
    ]
    tr = _run(corpus, turns)
    assert tr.stop_condition == "submitted"
    assert tr.final_sql == "SELECT COUNT(*) FROM a"
    assert tr.tool_call_sequence == ["list_tables", "describe_tables", "submit_sql"]
    assert tr.tables_requested == ["a"]
    assert tr.n_rounds == 3


def test_turn_cap_produces_no_sql(corpus):
    turns = [_turn([_tu(i, "describe_tables", {"tables": ["a"]})]) for i in range(8)]
    tr = _run(corpus, turns, turn_cap=3)
    assert tr.stop_condition == "turn_cap"
    assert tr.final_sql is None
    assert tr.n_rounds == 3


def test_hallucinated_table_is_real_error_then_recovers(corpus):
    turns = [
        _turn([_tu(0, "describe_tables", {"tables": ["ghost"]})]),
        _turn([_tu(1, "describe_tables", {"tables": ["a"]})]),
        _turn([_tu(2, "submit_sql", {"sql": "SELECT id FROM a"})]),
    ]
    tr = _run(corpus, turns)
    # The real executor rejected the bad table — the error is genuine, not scripted.
    errs = [
        b
        for m in tr.transcript
        if m["role"] == "user"
        for b in m["content"]
        if isinstance(b, dict) and b.get("is_error")
    ]
    assert len(errs) == 1
    assert "no such table" in errs[0]["content"].lower()
    assert tr.stop_condition == "submitted"
    # Only the valid table is recorded as requested (the bad one still shows in
    # the tool-call sequence for the taxonomy).
    assert "a" in tr.tables_requested
    assert tr.tool_call_sequence.count("describe_tables") == 2


def test_ended_no_sql_on_bare_text_turn(corpus):
    turns = [{"stop_reason": "end_turn", "content": [{"type": "text", "text": "I give up"}], "usage": {"input_tokens": 5, "output_tokens": 2}}]
    tr = _run(corpus, turns)
    assert tr.stop_condition == "ended_no_sql"
    assert tr.final_sql is None
