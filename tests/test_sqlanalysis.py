"""Static SQL analysis: parsing, error classing, resolution, signatures."""

from __future__ import annotations

import pytest

from tsql_eval.taxonomy import sqlanalysis as sa

CATALOG = {
    "a": {"id", "x", "y"},
    "b": {"aid", "other", "z"},
}


def test_classify_engine_error():
    assert sa.classify_engine_error("no such table: ghost") == "no_such_table"
    assert sa.classify_engine_error("no such column: fake") == "no_such_column"
    assert sa.classify_engine_error("near \"WHERE\": syntax error") == "syntax"
    assert sa.classify_engine_error("incomplete input") == "syntax"
    assert sa.classify_engine_error("timeout (budget 30.0s)") == "timeout"
    assert sa.classify_engine_error("ambiguous column name: x") == "ambiguous"
    assert sa.classify_engine_error(None) == "none"


def test_parse_error_raised():
    with pytest.raises(sa.ParseError):
        sa.parse("SELECT FROM WHERE")


def test_unknown_tables_and_columns():
    ast = sa.parse("SELECT a.x, ghost.q FROM a JOIN ghost ON a.id = ghost.k")
    assert "ghost" in sa.unknown_tables(ast, CATALOG)

    # aliased fake column; real table.
    ast2 = sa.parse("SELECT t.fake FROM a AS t")
    unk = sa.unknown_columns(ast2, CATALOG)
    assert ("a", "fake") in unk

    # output alias in ORDER BY must not be flagged.
    ast3 = sa.parse("SELECT COUNT(*) AS c FROM a ORDER BY c")
    assert sa.unknown_columns(ast3, CATALOG) == []


def test_join_edges_alias_independent():
    a1 = sa.parse("SELECT a.x FROM a JOIN b ON a.id = b.aid")
    a2 = sa.parse("SELECT p.x FROM a AS p JOIN b AS q ON p.id = q.aid")
    assert sa.join_edges(a1) == sa.join_edges(a2)
    assert len(sa.join_edges(a1)) == 1

    # wrong join key -> different edge set.
    a3 = sa.parse("SELECT a.x FROM a JOIN b ON a.id = b.other")
    assert sa.join_edges(a3) != sa.join_edges(a1)


def test_agg_signature_group_and_minmax():
    g = sa.parse("SELECT MIN(x) FROM a GROUP BY y")
    drop = sa.parse("SELECT MIN(x) FROM a")
    swap = sa.parse("SELECT MAX(x) FROM a GROUP BY y")
    assert sa.agg_signature(g) != sa.agg_signature(drop)  # missing GROUP BY
    assert sa.agg_signature(g) != sa.agg_signature(swap)  # MIN vs MAX


def test_filter_signature_excludes_joins():
    # Join equality must not appear as a filter predicate.
    j = sa.parse("SELECT a.x FROM a JOIN b ON a.id = b.aid WHERE a.y = 1")
    sig = sa.filter_signature(j)
    assert len(sig) == 1  # only a.y = 1
    diff = sa.parse("SELECT a.x FROM a JOIN b ON a.id = b.aid WHERE a.y = 2")
    assert sa.filter_signature(diff) != sig
