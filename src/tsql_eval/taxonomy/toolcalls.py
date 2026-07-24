"""Tool-call correctness metrics, computed per task from the stored trace.

All four are read straight from the trace — the tool-call sequence, the
transcript's error results, the tables the agent asked to describe, and the
final SQL — so they re-derive offline for free like the failure labels.

* ``schema_inspected_before_sql`` — did a schema tool run before the agent
  committed to SQL. From trace ordering; the core "did it look first" signal.
* ``table_recall`` / ``table_precision`` — the tables the agent *retrieved*
  (describe_tables) against the tables the gold query actually uses. A secondary
  ``used_*`` pair compares the tables the prediction *used* against gold.
* ``invalid_tool_calls`` — tool results flagged ``is_error`` (bad table name,
  unknown tool).
* ``recovery_after_error`` — after an error, did the run still reach a
  submission. ``None`` when there was no error to recover from.
"""

from __future__ import annotations

from typing import Any

from . import sqlanalysis as sa

SCHEMA_TOOLS = {"list_tables", "describe_tables"}
SUBMIT = "submit_sql"


def _ratio(hit: int, denom: int) -> float | None:
    return round(hit / denom, 4) if denom else None


def tool_call_metrics(
    *,
    tool_call_sequence: list[str],
    transcript: list[dict[str, Any]],
    tables_requested: list[str],
    final_sql: str | None,
    gold_sql: str,
) -> dict[str, Any]:
    # schema inspected before SQL: a schema tool appears before the first submit.
    submit_idx = (
        tool_call_sequence.index(SUBMIT)
        if SUBMIT in tool_call_sequence
        else len(tool_call_sequence)
    )
    schema_before = any(
        name in SCHEMA_TOOLS for name in tool_call_sequence[:submit_idx]
    )

    gold_t = {t.lower() for t in sa.gold_tables(gold_sql)}
    req = {t.lower() for t in tables_requested}
    used = _used_tables(final_sql) if final_sql is not None else set()

    invalid = _count_errors(transcript)
    recovery = (final_sql is not None) if invalid > 0 else None

    return {
        "schema_inspected_before_sql": schema_before,
        "tables_requested": sorted(req),
        "gold_tables": sorted(gold_t),
        "table_recall": _ratio(len(req & gold_t), len(gold_t)),
        "table_precision": _ratio(len(req & gold_t), len(req)),
        "used_table_recall": _ratio(len(used & gold_t), len(gold_t)),
        "used_table_precision": _ratio(len(used & gold_t), len(used)),
        "invalid_tool_calls": invalid,
        "recovery_after_error": recovery,
    }


def _used_tables(sql: str) -> set[str]:
    try:
        return {t.name.lower() for t in sa.parse(sql).find_all(sa.exp.Table)}
    except sa.ParseError:
        return set()


def _count_errors(transcript: list[dict[str, Any]]) -> int:
    n = 0
    for msg in transcript:
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("is_error"):
                n += 1
    return n
