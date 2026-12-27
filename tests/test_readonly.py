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


# --- the 10,000,000 byte cap on a single value -------------------------------
#
# The official scorer has no such cap. The number is written out here rather
# than imported, so changing it in the source fails these tests.

TOO_BIG = "DataError: string or blob too big"


def _run(db, sql):
    conn = connect_readonly(db)
    try:
        return run_query(conn, sql, deadline=_deadline())
    finally:
        conn.close()


def test_value_at_the_cap_is_accepted(db):
    out = _run(db, "SELECT length(zeroblob(10000000))")
    assert out.ok and out.rows == frozenset({(10_000_000,)})


def test_value_one_byte_over_the_cap_is_refused(db):
    """Only the length is returned, so the cap has to act inside the query."""
    out = _run(db, "SELECT length(zeroblob(10000001))")
    assert not out.ok and out.error == TOO_BIG


def test_text_joined_past_the_cap_is_refused(db):
    """Each half is 5,000,002 bytes, under the cap; joined they are over it."""
    out = _run(
        db,
        "WITH h(v) AS (SELECT hex(zeroblob(2500001))) SELECT length(v || v) FROM h",
    )
    assert not out.ok and out.error == TOO_BIG


def test_stored_value_over_the_cap_is_refused(db):
    rw = sqlite3.connect(db)
    rw.execute("CREATE TABLE big (v TEXT)")
    rw.execute("INSERT INTO big VALUES (?)", ("x" * 10_000_001,))
    rw.commit()
    rw.close()

    out = _run(db, "SELECT length(v) FROM big")
    assert not out.ok and out.error == TOO_BIG

    # a query that never reads the value still works on that table
    out = _run(db, "SELECT COUNT(*) FROM big")
    assert out.ok and out.rows == frozenset({(1,)})


def test_prediction_over_the_cap_scores_zero(db):
    r = score("SELECT length(zeroblob(10000001))", "SELECT 1", db)
    assert r.ex == 0 and r.reason == f"prediction failed: {TOO_BIG}"
    # the refusal does not stop the gold from running on the same connection
    assert r.gold.ok


def test_gold_over_the_cap_scores_zero(db):
    """A divergence: without the cap this pair returns equal rows and scores 1."""
    r = score("SELECT 10000001", "SELECT length(zeroblob(10000001))", db)
    assert r.ex == 0 and r.reason == f"GOLD failed: {TOO_BIG}"
