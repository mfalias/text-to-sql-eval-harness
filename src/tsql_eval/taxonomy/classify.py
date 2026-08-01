"""The precedence decision: one failed task -> one primary label + evidence.

Deterministic and offline (no model, no LLM judge). Precedence is fixed, first
match wins:

    1 no_sql_produced     4 timeout              7 empty_result      10 wrong_filter
    2 gold_disputed       5 hallucinated_table   8 bad_join          11 wrong_projection
    3 syntax_error        6 hallucinated_column  9 wrong_aggregation  -- unclassified

Rationale: crisp, execution-verifiable labels (1-7) before heuristic structural
diffs (8-10); a missing table outranks the missing columns it causes; a wrong
join graph outranks a wrong aggregation outranks a wrong filter.

The engine's own error string is authoritative for the error-class labels
(3-6) — it is SQLite's real verdict, not a guess — while sqlglot + catalog name
the offending identifier for the evidence. Structural labels (8-11) run only
when the prediction executed successfully but returned the wrong rows.

`wrong_projection` is last of the structural diffs by design: it fires only once
the join graph, aggregation and filters have all matched gold, so it means "the
logic is right and the output shape is not". Anything still unlabelled after it
returns the same rows with the same columns in the same order and is *still*
wrong — value formatting, or a semantics our signatures do not model — which is
a residual worth naming rather than a bucket to widen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import sqlanalysis as sa
from .labels import Label


@dataclass(frozen=True)
class Execution:
    """The execution facts the classifier needs, produced by the scorer. Kept
    separate from the SQL text so the classifier is trivially unit-testable and
    so a stored trace can carry it without re-execution."""

    pred_ok: bool
    pred_error: str | None
    pred_rowcount: int | None
    gold_ok: bool
    gold_rowcount: int | None

    @property
    def pred_error_class(self) -> str:
        return sa.classify_engine_error(self.pred_error)


@dataclass(frozen=True)
class Verdict:
    label: Label
    evidence: dict[str, Any]


def classify(
    *,
    final_sql: str | None,
    gold_sql: str,
    catalog: dict[str, set[str]],
    execution: Execution,
    question_id: int,
    disputes: set[int] | None = None,
) -> Verdict:
    disputes = disputes or set()

    # 1. No SQL at all.
    if final_sql is None:
        return Verdict(Label.NO_SQL_PRODUCED, {"reason": "no submit_sql in trace"})

    # 2. Gold disputed — registry, or gold objectively fails to execute. A
    #    semantic dispute is never rule-assigned; it comes from the registry.
    if question_id in disputes:
        return Verdict(Label.GOLD_DISPUTED, {"source": "registry"})
    if not execution.gold_ok:
        return Verdict(Label.GOLD_DISPUTED, {"gold_failed": True})

    # 3. Syntax — static parse failure first, then engine-reported syntax.
    try:
        pred_ast = sa.parse(final_sql)
    except sa.ParseError as exc:
        return Verdict(Label.SYNTAX_ERROR, {"parse_error": str(exc).splitlines()[0]})

    ec = execution.pred_error_class
    if not execution.pred_ok:
        if ec == "timeout":
            return Verdict(Label.TIMEOUT, {"engine_error": execution.pred_error})
        if ec in ("syntax", "dialect"):
            # A dialect/arity refusal is the engine declining the statement, same
            # as malformed grammar — one label, but the class is kept in the
            # evidence so the two stay distinguishable when reading findings.
            return Verdict(
                Label.SYNTAX_ERROR,
                {"engine_error": execution.pred_error, "error_class": ec},
            )
        if ec == "no_such_table":
            return Verdict(
                Label.HALLUCINATED_TABLE,
                {
                    "engine_error": execution.pred_error,
                    "tables": sa.unknown_tables(pred_ast, catalog),
                },
            )
        if ec == "no_such_column":
            return Verdict(
                Label.HALLUCINATED_COLUMN,
                {
                    "engine_error": execution.pred_error,
                    "columns": [list(c) for c in sa.unknown_columns(pred_ast, catalog)],
                },
            )
        # Engine failed for a reason not in the class map (e.g. not-read-only,
        # ambiguous). Try static localisation before giving up.
        unk_t = sa.unknown_tables(pred_ast, catalog)
        if unk_t:
            return Verdict(
                Label.HALLUCINATED_TABLE,
                {"engine_error": execution.pred_error, "tables": unk_t, "static_only": True},
            )
        unk_c = sa.unknown_columns(pred_ast, catalog)
        if unk_c:
            return Verdict(
                Label.HALLUCINATED_COLUMN,
                {
                    "engine_error": execution.pred_error,
                    "columns": [list(c) for c in unk_c],
                    "static_only": True,
                },
            )
        return Verdict(
            Label.UNCLASSIFIED,
            {"engine_error": execution.pred_error, "error_class": ec},
        )

    # Prediction executed but is wrong (caller guarantees ex == 0).
    # 7. Empty where gold has rows.
    if execution.pred_rowcount == 0 and (execution.gold_rowcount or 0) > 0:
        return Verdict(
            Label.EMPTY_RESULT,
            {"pred_rows": 0, "gold_rows": execution.gold_rowcount},
        )

    # 8-10. Structural diffs against gold.
    try:
        gold_ast = sa.parse(gold_sql)
    except sa.ParseError:
        # Gold that our parser can't read but the engine ran — treat as a dispute
        # candidate rather than blaming the prediction.
        return Verdict(Label.GOLD_DISPUTED, {"gold_unparseable": True})

    ps, gs = sa.signatures(pred_ast), sa.signatures(gold_ast)

    if ps.joins != gs.joins or ps.tables != gs.tables or ps.join_shape != gs.join_shape:
        return Verdict(
            Label.BAD_JOIN,
            {
                "missing_edges": _edges(gs.joins - ps.joins),
                "extra_edges": _edges(ps.joins - gs.joins),
                "pred_tables": sorted(ps.tables),
                "gold_tables": sorted(gs.tables),
                # Set when the edge sets and tables agree and only *how* they are
                # joined differs — join type, or a non-EQ cross-table predicate in
                # ON. Before 2026-08-01 these were invisible and the label fell
                # through to a later rule whose own precondition was unsatisfied.
                "shape_only": (
                    ps.joins == gs.joins
                    and ps.tables == gs.tables
                    and ps.join_shape != gs.join_shape
                ),
                "pred_shape": _shape(ps.join_shape),
                "gold_shape": _shape(gs.join_shape),
            },
        )
    if ps.agg != gs.agg:
        return Verdict(
            Label.WRONG_AGGREGATION,
            {
                "pred": _agg(ps.agg),
                "gold": _agg(gs.agg),
            },
        )
    if ps.filters != gs.filters:
        return Verdict(
            Label.WRONG_FILTER,
            {
                "missing": sorted(gs.filters - ps.filters),
                "extra": sorted(ps.filters - gs.filters),
            },
        )

    if ps.projection != gs.projection:
        return Verdict(
            Label.WRONG_PROJECTION,
            {
                "pred": list(ps.projection),
                "gold": list(gs.projection),
                "same_set_wrong_order": sorted(ps.projection) == sorted(gs.projection),
            },
        )

    return Verdict(
        Label.UNCLASSIFIED,
        {
            "note": (
                "executed, non-empty, wrong, and identical to gold on joins, "
                "aggregation, filters and projection"
            ),
            "hint": "likely value formatting, or semantics the signatures do not model",
        },
    )


def _edges(edges: set[frozenset[sa.ColKey]]) -> list[list[list[Any]]]:
    return sorted([sorted([list(c) for c in e]) for e in edges])


def _shape(shape: frozenset[Any]) -> list[str]:
    """Render the join shape for evidence: readable, stable, JSON-safe.

    ``(edge, join_type)`` renders as ``a.x=b.y [LEFT]``; a non-EQ cross-table
    marker renders as ``like(a, b)``.
    """
    out: list[str] = []
    for item in shape:
        if len(item) == 2 and isinstance(item[0], frozenset):
            cols = sorted(f"{t}.{c}" for t, c in item[0])
            out.append(f"{'='.join(cols)} [{item[1]}]")
        else:
            out.append(f"{item[0]}({', '.join(item[1])})")
    return sorted(out)


def _agg(a: sa.AggSignature) -> dict[str, Any]:
    return {
        "aggs": sorted([list(x) for x in a.aggs]),
        "group_keys": sorted(a.group_keys),
        "distinct": a.distinct,
        "limit": a.limit,
        "order": [list(o) for o in a.order],
    }
