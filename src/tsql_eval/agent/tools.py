"""The agent's tool surface and its real executor.

Three tools, chosen so the failure taxonomy is measurable from the trace:

* ``list_tables`` — table names + row counts. Cheap orientation.
* ``describe_tables`` — DDL + BIRD descriptions for named tables, fetched on
  demand. A hallucinated table name is rejected here (``is_error``), which is
  how "invalid call + recovery after an error" appears without an execute tool.
* ``submit_sql`` — the terminal action; the agent's answer. Handled by the loop
  (it ends the run), not executed here. SELECT-only is *not* enforced: a
  mutating prediction is recorded and scored 0 by the read-only scorer, keeping
  refusal-vs-execution observable.

Deliberately no exploratory ``run_sql`` tool in this minimal specimen — it
would blur "did it look before writing" and add turns/cost. It is the first
planned variant once cost is calibrated.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import schema

TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "list_tables",
        "description": (
            "List the tables in the database with their row counts. Call this "
            "first to see what is available before requesting schema detail."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "describe_tables",
        "description": (
            "Return the schema (CREATE TABLE plus column descriptions and value "
            "encodings) for the named tables. Request only the tables you need. "
            "Requesting a table that does not exist returns an error listing the "
            "valid table names."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tables": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Exact table names to describe.",
                }
            },
            "required": ["tables"],
        },
    },
    {
        "name": "submit_sql",
        "description": (
            "Submit your final SQLite SELECT query as the answer. This ends the "
            "task. The query is run against the database and its result set is "
            "compared to the reference answer."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "The final SQLite query."}
            },
            "required": ["sql"],
        },
    },
]

SUBMIT_TOOL = "submit_sql"


@dataclass(frozen=True)
class ToolResult:
    content: str
    is_error: bool = False


class ToolExecutor:
    """Executes ``list_tables`` / ``describe_tables`` against the real corpus.

    ``submit_sql`` is never routed here — the loop intercepts it as the terminal
    action. Bound to a single ``db_id`` for the task.
    """

    def __init__(self, corpus_root: str | Path, db_id: str) -> None:
        self.corpus_root = corpus_root
        self.db_id = db_id
        self._valid = schema.real_table_names(corpus_root, db_id)

    def execute(self, name: str, tool_input: dict[str, Any]) -> ToolResult:
        if name == "list_tables":
            return self._list_tables()
        if name == "describe_tables":
            return self._describe_tables(tool_input.get("tables", []))
        # An unknown tool name is itself an invalid call the taxonomy may want
        # to see — surface it as an error result rather than raising.
        return ToolResult(content=f"Error: unknown tool '{name}'.", is_error=True)

    def _list_tables(self) -> ToolResult:
        rows = schema.list_tables(self.corpus_root, self.db_id)
        body = "\n".join(f"- {name} ({n} rows)" for name, n in rows)
        return ToolResult(content=f"Tables:\n{body}")

    def _describe_tables(self, tables: list[str]) -> ToolResult:
        if not tables:
            return ToolResult(
                content="Error: no tables named. Provide a non-empty 'tables' list.",
                is_error=True,
            )
        unknown = [t for t in tables if t not in self._valid]
        if unknown:
            valid = ", ".join(sorted(self._valid))
            return ToolResult(
                content=(
                    f"Error: no such table(s): {', '.join(unknown)}. "
                    f"Valid tables are: {valid}."
                ),
                is_error=True,
            )
        cards = [
            schema.describe_table(self.corpus_root, self.db_id, t) for t in tables
        ]
        return ToolResult(content="\n\n".join(cards))
