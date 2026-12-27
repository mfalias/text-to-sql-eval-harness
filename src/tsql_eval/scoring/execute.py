"""Execution accuracy.

Semantics are deliberately identical to BIRD's `evaluation_ex.py` on any valid
SELECT that stays under the size cap described below, because a scorer that
disagrees with the official one is not measuring the benchmark. The official
rule, in full:

    set(predicted_rows) == set(gold_rows)

Both queries run against the **gold's** database. Any exception, and any query
exceeding the timeout, scores 0.

What that rule actually implies — each of these is a real property of the
official metric, not an approximation of ours:

* **Row order is ignored.** `set` discards it, whether or not the query has an
  ORDER BY. A prediction that omits an ORDER BY the gold has still scores 1.
* **Duplicate rows collapse.** `[(1,), (1,)]` equals `[(1,)]`. A missing
  DISTINCT is invisible to the metric.
* **Column order matters** — tuples are ordered — as does column count.
* **Ints and floats compare equal.** Python's `1 == 1.0` and
  `hash(1) == hash(1.0)`, so a CAST that changes only the storage class does
  not change the score.
* **Floats compare exactly.** There is no tolerance; `0.1+0.2` != `0.3`.
* **NaN never equals itself**, so a NaN anywhere makes even a query compared
  against itself score 0.

Where this implementation deliberately differs from the official script:
databases are opened **read-only** and a SQLite authorizer rejects any
non-read operation. On SELECTs that is unobservable; on a mutating prediction
the official script would *execute it against the corpus*. That divergence is
asserted by a test rather than left implicit.

The second difference is a size cap. SQLite refuses any value over 10,000,000
bytes, and any row over that size which it has to build as one record, such as
a row it sorts. The query then fails and scores 0. The cap applies to the gold
as well as the prediction, so a pair the official script would score 1 can
score 0 here. It does not bound a result made of many rows that are each under
the cap.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# sqlite3 authorizer actions that only read.
_READ_ONLY_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
)

# Size cap in bytes for one value or row record on a scoring connection.
MAX_VALUE_BYTES = 10_000_000


class NotReadOnlyError(Exception):
    """A statement attempted something other than reading."""


class QueryTimeout(Exception):
    pass


@dataclass(frozen=True)
class ExecOutcome:
    ok: bool                    # did it execute at all
    rows: frozenset | None      # result as the metric sees it
    error: str | None
    elapsed_s: float


def _authorizer(action: int, *_args: Any) -> int:
    return sqlite3.SQLITE_OK if action in _READ_ONLY_ACTIONS else sqlite3.SQLITE_DENY


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Open read-only, with an authorizer as a second line of defence.

    `mode=ro` alone would already reject writes, but it surfaces them as a
    generic 'attempt to write a readonly database' at execution time. The
    authorizer refuses at prepare time and names the action.

    Also applies the size cap described in the module docstring.
    """
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.set_authorizer(_authorizer)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
    return conn


def _install_timeout(conn: sqlite3.Connection, deadline: float) -> None:
    # Called every N VM instructions; returning non-zero aborts the query.
    def handler() -> int:
        return 1 if time.monotonic() > deadline else 0

    conn.set_progress_handler(handler, 1000)


def run_query(
    conn: sqlite3.Connection, sql: str, *, deadline: float
) -> ExecOutcome:
    """Run one query against an absolute monotonic ``deadline``.

    Absolute, not per-query: the official scorer wraps *both* the prediction
    and the gold in a single `func_timeout` budget, so a pair that each take
    20s of a 30s budget times out there. Giving each query its own 30s would
    score that pair 1 where the official scores 0 — a boundary divergence, so
    the budget is shared here too.
    """
    started = time.monotonic()
    timeout_s = max(0.0, deadline - started)

    # Refuse before executing if the budget is already spent. The progress
    # handler below only runs every N VM instructions, so a query short enough
    # to finish inside one interval would otherwise complete *after* the
    # deadline — which would silently un-share the budget the official scorer
    # shares across the pair.
    if started >= deadline:
        return ExecOutcome(False, None, "timeout (budget exhausted by earlier query)", 0.0)

    _install_timeout(conn, deadline)
    try:
        cur = conn.cursor()
        cur.execute(sql)
        rows = cur.fetchall()
        return ExecOutcome(True, frozenset(rows), None, time.monotonic() - started)
    except sqlite3.DatabaseError as exc:
        elapsed = time.monotonic() - started
        msg = str(exc)
        # A progress-handler abort and a genuine failure both raise here.
        if time.monotonic() >= deadline or "interrupted" in msg.lower():
            return ExecOutcome(False, None, f"timeout (budget {timeout_s:.1f}s)", elapsed)
        if "not authorized" in msg.lower():
            return ExecOutcome(False, None, f"not read-only: {msg}", elapsed)
        return ExecOutcome(False, None, f"{type(exc).__name__}: {msg}", elapsed)
    except Exception as exc:  # noqa: BLE001 — official scorer also catches broadly
        return ExecOutcome(
            False, None, f"{type(exc).__name__}: {exc}", time.monotonic() - started
        )
    finally:
        conn.set_progress_handler(None, 0)


@dataclass(frozen=True)
class ScoredTask:
    ex: int                     # 1 or 0 — the metric
    pred: ExecOutcome
    gold: ExecOutcome

    @property
    def reason(self) -> str:
        if self.ex == 1:
            return "match"
        if not self.pred.ok:
            return f"prediction failed: {self.pred.error}"
        if not self.gold.ok:
            return f"GOLD failed: {self.gold.error}"
        return "result sets differ"


def score(
    predicted_sql: str,
    gold_sql: str,
    db_path: str | Path,
    *,
    timeout_s: float = 30.0,
) -> ScoredTask:
    """Score one task. Both queries run against the gold's database, sharing
    a single ``timeout_s`` budget (see ``run_query``)."""
    deadline = time.monotonic() + timeout_s
    conn = connect_readonly(db_path)
    try:
        pred = run_query(conn, predicted_sql, deadline=deadline)
        gold = run_query(conn, gold_sql, deadline=deadline)
    finally:
        conn.close()

    ex = int(pred.ok and gold.ok and pred.rows == gold.rows)
    return ScoredTask(ex=ex, pred=pred, gold=gold)
