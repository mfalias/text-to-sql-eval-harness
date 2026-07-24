"""Tool-call correctness metrics."""

from __future__ import annotations

from tsql_eval.taxonomy.toolcalls import tool_call_metrics

GOLD = "SELECT a.x FROM a JOIN b ON a.id = b.aid"


def _err_result(is_error=True):
    return {"role": "user", "content": [{"type": "tool_result", "is_error": is_error, "content": "e"}]}


def test_schema_before_and_table_metrics():
    m = tool_call_metrics(
        tool_call_sequence=["list_tables", "describe_tables", "submit_sql"],
        transcript=[],
        tables_requested=["a", "b", "c"],  # asked for an extra table
        final_sql="SELECT a.x FROM a JOIN b ON a.id = b.aid",
        gold_sql=GOLD,
    )
    assert m["schema_inspected_before_sql"] is True
    assert m["table_recall"] == 1.0  # a, b both retrieved
    assert m["table_precision"] == round(2 / 3, 4)  # c was extra
    assert m["used_table_recall"] == 1.0
    assert m["invalid_tool_calls"] == 0
    assert m["recovery_after_error"] is None  # no error to recover from


def test_no_schema_before_sql():
    m = tool_call_metrics(
        tool_call_sequence=["submit_sql"],
        transcript=[],
        tables_requested=[],
        final_sql="SELECT a.x FROM a",
        gold_sql=GOLD,
    )
    assert m["schema_inspected_before_sql"] is False
    assert m["table_recall"] == 0.0
    assert m["table_precision"] is None  # nothing requested


def test_invalid_calls_and_recovery():
    m = tool_call_metrics(
        tool_call_sequence=["describe_tables", "describe_tables", "submit_sql"],
        transcript=[_err_result(), {"role": "assistant", "content": []}],
        tables_requested=["a"],
        final_sql="SELECT a.x FROM a JOIN b ON a.id = b.aid",
        gold_sql=GOLD,
    )
    assert m["invalid_tool_calls"] == 1
    assert m["recovery_after_error"] is True  # reached submit after the error


def test_no_recovery_when_no_sql():
    m = tool_call_metrics(
        tool_call_sequence=["describe_tables"],
        transcript=[_err_result()],
        tables_requested=["a"],
        final_sql=None,
        gold_sql=GOLD,
    )
    assert m["invalid_tool_calls"] == 1
    assert m["recovery_after_error"] is False
