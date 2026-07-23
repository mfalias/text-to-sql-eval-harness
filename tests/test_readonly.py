"""The read-only divergence from the official scorer, asserted rather than assumed.

BIRD's `evaluation_utils.execute_sql` opens the database with a plain
`sqlite3.connect(db_path)` — read-write — and executes whatever it is handed.
A predicted `DROP TABLE` would therefore be executed against the corpus.

This harness opens read-only and installs an authorizer. These tests run
against a throwaway database built in a tmp dir, never the real corpus.
"""

from __future__ import annotations

import sqlite3

import pytest

from tsql_eval.scoring.execute import connect_readonly, run_query, score


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "t.sqlite"
    conn = sqlite3.connect(p)
    conn.executescript(
        """
        CREATE TABLE t (id INTEGER, name TEXT, val REAL);
        INSERT INTO t VALUES (1,'a',1.5),(2,'b',2.5),(2,'b',2.5),(3,NULL,NULL);
        """
    )
    conn.commit()
    conn.close()
    return p


def _deadline():
    import time

    return time.monotonic() + 10


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE t",
        "DELETE FROM t",
        "UPDATE t SET name='x'",
        "INSERT INTO t VALUES (9,'z',9.0)",
        "CREATE TABLE evil (x INT)",
    ],
)
def test_mutating_sql_is_refused(db, sql):
    conn = connect_readonly(db)
    try:
        out = run_query(conn, sql, deadline=_deadline())
    finally:
        conn.close()
    assert not out.ok, f"{sql!r} was NOT refused"

    # and the database is untouched
    check = sqlite3.connect(db)
    assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 4
    check.close()


def test_select_still_works(db):
    conn = connect_readonly(db)
    try:
        out = run_query(conn, "SELECT id FROM t ORDER BY id", deadline=_deadline())
    finally:
        conn.close()
    assert out.ok and out.rows == frozenset({(1,), (2,), (3,)})


# --- the official metric's semantics, pinned so a refactor cannot drift ------


def test_row_order_ignored(db):
    a = "SELECT id FROM t ORDER BY id ASC"
    b = "SELECT id FROM t ORDER BY id DESC"
    assert score(a, b, db).ex == 1


def test_duplicate_rows_collapse(db):
    """The metric uses set(): a missing DISTINCT is invisible."""
    assert score("SELECT name FROM t", "SELECT DISTINCT name FROM t", db).ex == 1


def test_column_order_matters(db):
    assert score("SELECT name, id FROM t", "SELECT id, name FROM t", db).ex == 0


def test_int_and_float_compare_equal(db):
    """Python's 1 == 1.0 and hash(1) == hash(1.0), so storage class is invisible."""
    assert score("SELECT CAST(id AS REAL) FROM t", "SELECT id FROM t", db).ex == 1


def test_float_tolerance_is_zero(db):
    assert score("SELECT 0.1 + 0.2", "SELECT 0.3", db).ex == 0


def test_nulls_compare_equal(db):
    assert score("SELECT val FROM t", "SELECT val FROM t", db).ex == 1


def test_failed_prediction_scores_zero(db):
    assert score("SELECT nope FROM t", "SELECT id FROM t", db).ex == 0


def test_timeout_scores_zero(db):
    slow = (
        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 100000000) "
        "SELECT COUNT(*) FROM c"
    )
    r = score(slow, "SELECT id FROM t", db, timeout_s=1.0)
    assert r.ex == 0 and "timeout" in r.reason


def test_timeout_budget_is_shared_across_the_pair(db):
    """Matches the official func_timeout, which wraps prediction AND gold."""
    slow = (
        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 100000000) "
        "SELECT COUNT(*) FROM c"
    )
    r = score(slow, "SELECT id FROM t", db, timeout_s=1.0)
    # the prediction burned the budget, so the gold gets no time either
    assert not r.pred.ok and not r.gold.ok
