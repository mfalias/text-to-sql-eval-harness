"""sqlglot-based static analysis: identifier resolution and structural signatures.

This is where the taxonomy earns its keep. Two jobs:

1. **Localise identifier faults** — given a parsed query and a catalog, name the
   tables not in the schema and the columns not on their resolved table. This is
   what separates ``hallucinated_table`` from ``hallucinated_column``, with the
   engine error (SQLite's authoritative prepare-time verdict) deciding the label
   and this analysis naming the offending identifier for the evidence dict.

2. **Structural signatures** — canonical, alias-independent representations of a
   query's join graph, aggregation, and filters, so a *wrong-but-valid*
   prediction can be diffed against the gold. Alias resolution (T1 -> satscores)
   is the whole game: without it, two equivalent queries look different and
   everything falls to ``unclassified``.

All comparison keys are case-folded. Structural signatures are only ever
computed on queries that executed successfully (the classifier reaches them only
in that case), so sqlglot parses them without error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

DIALECT = "sqlite"

# Column-key: (resolved_table_or_None, column_name), all lower-cased.
ColKey = tuple[str | None, str]


def parse(sql: str) -> exp.Expression:
    """Parse one statement. Raises ``sqlglot.errors.ParseError`` on malformed SQL."""
    return cast(exp.Expression, sqlglot.parse_one(sql, read=DIALECT))


def classify_engine_error(msg: str | None) -> str:
    """Map a SQLite error string to a coarse class the classifier branches on.
    The engine's own message is authoritative for the error-class labels."""
    if not msg:
        return "none"
    m = msg.lower()
    if "timeout" in m:
        return "timeout"
    if "no such table" in m:
        return "no_such_table"
    if "no such column" in m:
        return "no_such_column"
    if any(s in m for s in ("syntax error", "incomplete input", "unrecognized token")):
        return "syntax"
    # Dialect / arity mismatches. The model wrote SQL for another engine —
    # MySQL's YEAR(), a 3-arg INSTR() — and SQLite rejected it. Added 2026-07-30
    # after 7 of 98 real iter failures fell through to `unclassified` on these:
    # the engine refused the statement, so it belongs under syntax_error. Kept as
    # its own class rather than folded into "syntax" so the evidence still says
    # *why* it was refused; grammar-malformed and dialect-wrong are different
    # findings about the model even though they share a label.
    if "no such function" in m or "wrong number of arguments to function" in m:
        return "dialect"
    if "not read-only" in m:
        return "not_readonly"
    if "ambiguous" in m:
        return "ambiguous"
    return "other"


def _alias_map(ast: exp.Expression) -> dict[str, str]:
    """alias (and real name) -> real table name, all lower-cased."""
    m: dict[str, str] = {}
    for t in ast.find_all(exp.Table):
        name = t.name.lower()
        m[name] = name
        if t.alias:
            m[t.alias.lower()] = name
    return m


def _scope_tables(ast: exp.Expression) -> set[str]:
    return {t.name.lower() for t in ast.find_all(exp.Table)}


def _output_aliases(ast: exp.Expression) -> set[str]:
    """Names introduced by ``SELECT ... AS x`` — these are not real columns, so a
    later ``ORDER BY x`` must not be flagged as a hallucinated column."""
    out: set[str] = set()
    for a in ast.find_all(exp.Alias):
        if a.alias:
            out.add(a.alias.lower())
    return out


def _col_table(col: exp.Column, amap: dict[str, str]) -> str | None:
    q = col.table
    if q:
        return amap.get(q.lower())
    return None


def unknown_tables(ast: exp.Expression, catalog: dict[str, set[str]]) -> list[str]:
    return sorted(
        {t.name for t in ast.find_all(exp.Table) if t.name.lower() not in catalog}
    )


def unknown_columns(
    ast: exp.Expression, catalog: dict[str, set[str]]
) -> list[tuple[str | None, str]]:
    """Columns that resolve to no real column. Qualified columns are checked
    against their table; unqualified ones against the union of in-scope tables.
    Output aliases and columns of unknown tables are skipped (the latter are a
    table fault, reported separately)."""
    amap = _alias_map(ast)
    aliases = _output_aliases(ast)
    scope = _scope_tables(ast)
    union: set[str] = set()
    for t in scope:
        union |= catalog.get(t, set())

    unknown: list[tuple[str | None, str]] = []
    seen: set[tuple[str | None, str]] = set()
    for col in ast.find_all(exp.Column):
        name = col.name.lower()
        if name in aliases:
            continue
        tbl = _col_table(col, amap)
        key: tuple[str | None, str]
        if tbl is not None:
            if tbl not in catalog:
                continue  # table fault, not a column fault
            if name not in catalog[tbl]:
                key = (tbl, name)
                if key not in seen:
                    seen.add(key)
                    unknown.append(key)
        else:
            if name not in union:
                key = (None, name)
                if key not in seen:
                    seen.add(key)
                    unknown.append(key)
    return unknown


# --- structural signatures -------------------------------------------------


def _split_and(node: Any) -> list[exp.Expression]:
    # ``node`` is a sqlglot ``Expr`` (its .left/.right/.this accessors are loosely
    # typed); isinstance guards make the traversal safe.
    if node is None:
        return []
    if isinstance(node, exp.And):
        return _split_and(node.left) + _split_and(node.right)
    if isinstance(node, exp.Paren):
        return _split_and(node.this)
    return [node]


def _is_join_eq(cond: exp.Expression, amap: dict[str, str]) -> bool:
    if not isinstance(cond, exp.EQ):
        return False
    left, right = cond.left, cond.right
    if isinstance(left, exp.Column) and isinstance(right, exp.Column):
        lt, rt = _col_table(left, amap), _col_table(right, amap)
        return lt is not None and rt is not None and lt != rt
    return False


def join_edges(ast: exp.Expression) -> set[frozenset[ColKey]]:
    """Undirected join edges: EQ predicates linking columns of two different
    tables, from both explicit ON clauses and old-style WHERE joins."""
    return _eq_edges(ast, _alias_map(ast))


def _eq_edges(node: exp.Expression, amap: dict[str, str]) -> set[frozenset[ColKey]]:
    """EQ edges under ``node``, resolved against a caller-supplied alias map.

    Split out so a subtree (an ``ON`` clause) can be scanned with the *query's*
    alias map — building one from the subtree alone would find no ``FROM`` and
    resolve every alias to nothing.
    """
    edges: set[frozenset[ColKey]] = set()
    for eq in node.find_all(exp.EQ):
        left, right = eq.left, eq.right
        if isinstance(left, exp.Column) and isinstance(right, exp.Column):
            lt, rt = _col_table(left, amap), _col_table(right, amap)
            if lt and rt and lt != rt:
                edges.add(
                    frozenset({(lt, left.name.lower()), (rt, right.name.lower())})
                )
    return edges


def _normalise_join_type(join: exp.Join) -> str:
    """``LEFT OUTER`` -> ``LEFT``; absent -> ``INNER``.

    **The INNER default is load-bearing.** A bare ``JOIN`` and an explicit
    ``INNER JOIN`` are the same operation, and a comma join parses as
    ``kind='CROSS'`` with no ``ON`` — its linking equality lives in ``WHERE``.
    Without this normalisation, gold's ``INNER JOIN ... ON`` would diff against a
    prediction's equivalent ``FROM a, b WHERE a.x = b.y`` and fire ``bad_join``
    on two queries that mean the same thing.
    """
    side, kind = (join.side or "").upper(), (join.kind or "").upper()
    combined = f"{side} {kind}".strip()
    if combined in ("", "INNER", "OUTER", "CROSS"):
        return "INNER"
    return combined.replace(" OUTER", "")


def _noneq_join_predicates(on: exp.Expression | None, amap: dict[str, str]) -> set[Any]:
    """Non-``EQ`` predicates inside ``ON`` that link two *different* tables.

    Deliberately not "any non-``EQ`` predicate in ``ON``": gold's own
    ``ON a.x = b.y AND a.z > 5`` carries a single-table filter inside ``ON``, and
    flagging that would fire ``bad_join`` on gold-shaped SQL. Only cross-table
    predicates are join-shaped.
    """
    marks: set[Any] = set()
    if on is None:
        return marks
    for node in on.walk():
        if isinstance(node, exp.EQ) or not isinstance(node, exp.Binary):
            continue
        if isinstance(node, exp.Connector):
            continue
        tables = {_col_table(c, amap) for c in node.find_all(exp.Column)}
        tables.discard(None)
        if len(tables) >= 2:
            marks.add((node.key.lower(), tuple(sorted(cast(set[str], tables)))))
    return marks


def join_shape(ast: exp.Expression) -> frozenset[Any]:
    """Join graph including *how* each edge is joined, not only *which* columns.

    Three parts, per ``docs/join-signature-prereg.md``:

    1. equality edges — as ``join_edges``;
    2. the normalised join type carried by each edge;
    3. markers for non-``EQ`` cross-table predicates inside ``ON``.

    ``join_edges`` alone collects only ``EQ`` predicates between two tables, so
    ``INNER`` vs ``LEFT`` was invisible (``smoke:390``: 24 gold rows vs 157) and a
    fabricated ``LIKE`` join was invisible (``iter:328``: 5 vs 1). Both let a
    later rule fire with its own precondition unsatisfied — ``wrong_projection``
    states that joins, aggregation *and* filters have all matched.

    Edges appearing outside any ``ON`` (old-style ``WHERE`` joins) are typed
    ``INNER``, which is what they are.
    """
    amap = _alias_map(ast)
    shape: set[Any] = set()
    on_edges: set[frozenset[ColKey]] = set()
    for join in ast.find_all(exp.Join):
        jtype = _normalise_join_type(join)
        on = join.args.get("on")
        edges = _eq_edges(on, amap) if on is not None else set()
        on_edges |= edges
        for edge in edges:
            shape.add((edge, jtype))
        shape |= _noneq_join_predicates(on, amap)
    for edge in _eq_edges(ast, amap) - on_edges:
        shape.add((edge, "INNER"))
    return frozenset(shape)


@dataclass(frozen=True)
class AggSignature:
    aggs: frozenset[tuple[str, str]] = frozenset()
    group_keys: frozenset[str] = frozenset()
    distinct: bool = False
    limit: str | None = None
    order: tuple[tuple[str, bool], ...] = ()


def _canon_expr(node: exp.Expression, amap: dict[str, str]) -> str:
    """Render an expression with every column rewritten to real_table.col,
    lower-cased — so alias differences (T1 vs satscores) don't create spurious
    diffs."""

    def tf(n: exp.Expression) -> exp.Expression:
        if isinstance(n, exp.Column):
            tbl = _col_table(n, amap) or ""
            return exp.column(n.name.lower(), table=tbl.lower())
        return n

    return node.copy().transform(tf).sql(dialect=DIALECT).lower()


def agg_signature(ast: exp.Expression) -> AggSignature:
    amap = _alias_map(ast)
    aggs = frozenset(
        (a.key.lower(), _canon_expr(a.this, amap) if a.this else "*")
        for a in ast.find_all(exp.AggFunc)
    )
    grp = ast.find(exp.Group)
    group_keys = (
        frozenset(_canon_expr(e, amap) for e in grp.expressions) if grp else frozenset()
    )
    distinct = ast.find(exp.Distinct) is not None
    lim = ast.find(exp.Limit)
    limit = lim.expression.sql(dialect=DIALECT).lower() if lim and lim.expression else None
    order: tuple[tuple[str, bool], ...] = ()
    if lim:
        o = ast.find(exp.Order)
        if o:
            order = tuple(
                (_canon_expr(e.this, amap), bool(e.args.get("desc")))
                for e in o.expressions
            )
    return AggSignature(aggs, group_keys, distinct, limit, order)


def filter_signature(ast: exp.Expression) -> frozenset[str]:
    """Normalised WHERE + HAVING predicates, excluding join equalities."""
    amap = _alias_map(ast)
    preds: set[str] = set()
    for clause in (ast.find(exp.Where), ast.find(exp.Having)):
        if clause is None:
            continue
        for cond in _split_and(clause.this):
            if _is_join_eq(cond, amap):
                continue
            preds.add(_canon_expr(cond, amap))
    return frozenset(preds)


@dataclass
class Signatures:
    joins: set[frozenset[ColKey]] = field(default_factory=set)
    join_shape: frozenset[Any] = frozenset()
    agg: AggSignature = field(default_factory=AggSignature)
    filters: frozenset[str] = frozenset()
    tables: set[str] = field(default_factory=set)
    projection: tuple[str, ...] = ()


def projection_signature(ast: exp.Expression) -> tuple[str, ...]:
    """The top-level SELECT list, canonicalised, **order-sensitive**.

    A tuple and not a frozenset: ``SELECT a, b`` and ``SELECT b, a`` return
    different result sets, so column order is part of the claim.

    Output aliases are stripped. ``SELECT x AS foo`` and ``SELECT x AS bar``
    return identical data, and the scorer compares result sets rather than column
    names, so an alias difference is not a failure.

    Added 2026-07-30 to give ``wrong_projection`` something to actually test.
    Without it that label would be a rename of ``unclassified``, which is the one
    thing the residual's own protocol forbids — widening the bucket instead of
    extending the rules.
    """
    sel = ast if isinstance(ast, exp.Select) else ast.find(exp.Select)
    if sel is None:
        return ()
    amap = _alias_map(ast)
    out: list[str] = []
    for e in sel.expressions:
        node = e.this if isinstance(e, exp.Alias) else e
        out.append(_canon_expr(node, amap))
    return tuple(out)


def signatures(ast: exp.Expression) -> Signatures:
    return Signatures(
        joins=join_edges(ast),
        join_shape=join_shape(ast),
        agg=agg_signature(ast),
        filters=filter_signature(ast),
        tables=_scope_tables(ast),
        projection=projection_signature(ast),
    )


def gold_tables(gold_sql: str) -> set[str]:
    """Tables referenced in the gold query — for tool-call table recall/precision."""
    try:
        return _scope_tables(parse(gold_sql))
    except ParseError:
        return set()
