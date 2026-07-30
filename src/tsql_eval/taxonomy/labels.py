"""The closed failure-label set.

Every failed task (`ex == 0`) gets exactly one primary label from this set, or
`unclassified`. Passing tasks get no label. The set is closed and frozen — a new
failure mode is a deliberate, reviewed addition, not an ad-hoc string.

**Eleven labels as of 2026-07-30.** `wrong_projection` was added after the first
live `iter` run put `unclassified` at 14.3% against a <5% criterion: 7 of 98 real
failures had a join graph, aggregation and filter set all identical to gold and
still returned the wrong rows. No existing label covered "right logic, wrong
output shape". The bar was **not** amended to absorb it — the closed set was,
which is the direction the residual's own protocol requires.
"""

from __future__ import annotations

from enum import Enum


class Label(str, Enum):
    NO_SQL_PRODUCED = "no_sql_produced"
    GOLD_DISPUTED = "gold_disputed"
    SYNTAX_ERROR = "syntax_error"
    TIMEOUT = "timeout"
    HALLUCINATED_TABLE = "hallucinated_table"
    HALLUCINATED_COLUMN = "hallucinated_column"
    EMPTY_RESULT = "empty_result"
    BAD_JOIN = "bad_join"
    WRONG_AGGREGATION = "wrong_aggregation"
    WRONG_FILTER = "wrong_filter"
    WRONG_PROJECTION = "wrong_projection"
    UNCLASSIFIED = "unclassified"


DESCRIPTIONS: dict[Label, str] = {
    Label.NO_SQL_PRODUCED: "Agent produced no SQL (hit the turn cap or ended without submitting).",
    Label.GOLD_DISPUTED: "The reference gold is disputed or fails to execute; not the model's fault.",
    Label.SYNTAX_ERROR: "Predicted SQL does not parse, or the engine rejected it as malformed.",
    Label.TIMEOUT: "Predicted query exceeded the shared execution budget.",
    Label.HALLUCINATED_TABLE: "Predicted SQL references a table that is not in the schema.",
    Label.HALLUCINATED_COLUMN: "Predicted SQL references a column that does not exist on its table.",
    Label.EMPTY_RESULT: "Predicted query ran but returned no rows where the gold returns some.",
    Label.BAD_JOIN: "Join graph differs from gold — a missing edge, wrong key, or cartesian product.",
    Label.WRONG_AGGREGATION: "Aggregation differs from gold — function, GROUP BY, DISTINCT, or top-k.",
    Label.WRONG_FILTER: "WHERE/HAVING predicates differ from gold.",
    Label.WRONG_PROJECTION: (
        "Right logic, wrong output shape — joins, aggregation and filters all match "
        "gold, but the SELECT list differs. Wrong columns, or the right columns in "
        "the wrong order."
    ),
    Label.UNCLASSIFIED: "Executed, non-empty, wrong, but no rule fired. A residual to inspect, not a bucket.",
}

# Labels that are failure diagnoses (everything except the residual).
FAILURE_LABELS = [lab for lab in Label if lab is not Label.UNCLASSIFIED]
