"""The classifier: precedence unit tests, adversarial boundaries, and the
fixture construction/regression check.

The unit tests drive ``classify`` directly with a hand-built ``Execution`` and a
small catalog, so they need no database. The construction test runs the real
scorer over the committed fixtures and asserts each engine label equals the
fixture's ``expected_label`` — a regression signal, **not** correctness
evidence; a mismatch here is a rule finding to record, not a fixture to tune.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tsql_eval.taxonomy.classify import Execution, classify
from tsql_eval.taxonomy.labels import Label

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "bird" / "dev_20240627" / "dev_databases"
FIXTURES = ROOT / "fixtures" / "mock_smoke"

CATALOG = {"a": {"id", "x", "y"}, "b": {"aid", "other", "z"}}


def _ex(pred_ok, pred_error=None, pred_rows=None, gold_ok=True, gold_rows=5):
    return Execution(pred_ok, pred_error, pred_rows, gold_ok, gold_rows)


def _label(final_sql, gold_sql, execution, qid=1, disputes=None):
    return classify(
        final_sql=final_sql,
        gold_sql=gold_sql,
        catalog=CATALOG,
        execution=execution,
        question_id=qid,
        disputes=disputes or set(),
    ).label


def test_no_sql_first():
    assert _label(None, "SELECT x FROM a", _ex(False)) is Label.NO_SQL_PRODUCED


def test_gold_disputed_registry_and_exec():
    assert _label("SELECT x FROM a", "SELECT x FROM a", _ex(True, pred_rows=1), qid=99, disputes={99}) is Label.GOLD_DISPUTED
    assert _label("SELECT x FROM a", "SELECT x FROM a", _ex(True, pred_rows=1, gold_ok=False)) is Label.GOLD_DISPUTED


def test_syntax_static_and_engine():
    assert _label("SELECT FROM WHERE", "SELECT x FROM a", _ex(False)) is Label.SYNTAX_ERROR
    assert _label('SELECT * FROM a WHERE', "SELECT x FROM a", _ex(False, "near \"WHERE\": syntax error")) is Label.SYNTAX_ERROR


def test_timeout_stub():
    # No real slow query needed — the execution outcome drives the label.
    assert _label("SELECT x FROM a", "SELECT x FROM a", _ex(False, "timeout (budget 30.0s)")) is Label.TIMEOUT


def test_hallucinated_table_and_column():
    assert _label("SELECT * FROM ghost", "SELECT x FROM a", _ex(False, "no such table: ghost")) is Label.HALLUCINATED_TABLE
    v = classify(
        final_sql="SELECT t.fake FROM a AS t",
        gold_sql="SELECT x FROM a",
        catalog=CATALOG,
        execution=_ex(False, "no such column: fake"),
        question_id=1,
    )
    assert v.label is Label.HALLUCINATED_COLUMN
    assert ["a", "fake"] in v.evidence["columns"]


def test_empty_result():
    assert _label("SELECT x FROM a WHERE y = 9", "SELECT x FROM a", _ex(True, pred_rows=0, gold_rows=5)) is Label.EMPTY_RESULT


def test_structural_discrimination():
    # Same tables, wrong join key -> bad_join.
    assert _label(
        "SELECT a.x FROM a JOIN b ON a.id = b.other",
        "SELECT a.x FROM a JOIN b ON a.id = b.aid",
        _ex(True, pred_rows=3),
    ) is Label.BAD_JOIN


# --- join shape: how the tables are joined, not only which columns ------------
# Added 2026-08-01 per docs/join-signature-prereg.md. Before this the edge set
# alone was compared, so INNER-vs-LEFT and a fabricated LIKE join were both
# invisible and the label fell through to a later rule whose own precondition
# (joins, aggregation and filters all matched) was not satisfied.


def test_join_type_difference_is_bad_join():
    """Identical edge set, INNER vs LEFT. Was wrong_projection; now bad_join."""
    verdict = classify(
        final_sql="SELECT a.x, a.y FROM a LEFT JOIN b ON a.id = b.aid",
        gold_sql="SELECT a.x FROM a INNER JOIN b ON a.id = b.aid",
        catalog=CATALOG,
        execution=_ex(True, pred_rows=157),
        question_id=1,
    )
    assert verdict.label is Label.BAD_JOIN
    # The projection also differs; bad_join must win, and the evidence must say
    # the edges matched so a reader is not sent looking for a missing edge.
    assert verdict.evidence["shape_only"] is True
    assert verdict.evidence["missing_edges"] == []


def test_noneq_join_predicate_is_bad_join():
    """A LIKE join alongside a real equality. The equality matches gold, so the
    edge set matches; the LIKE is the fabricated join and must be seen."""
    verdict = classify(
        final_sql="SELECT a.x FROM a JOIN b ON (a.y LIKE b.z AND a.id = b.aid)",
        gold_sql="SELECT a.x FROM a JOIN b ON a.id = b.aid",
        catalog=CATALOG,
        execution=_ex(True, pred_rows=1),
        question_id=1,
    )
    assert verdict.label is Label.BAD_JOIN
    assert verdict.evidence["shape_only"] is True


def test_comma_join_equals_inner_join():
    """The INNER default is load-bearing: a comma join parses as kind='CROSS'
    with no ON, and must not diff against an explicit INNER JOIN. Without this
    normalisation the rule fires on two queries that mean the same thing."""
    assert _label(
        "SELECT a.x FROM a, b WHERE a.id = b.aid",
        "SELECT a.x FROM a INNER JOIN b ON a.id = b.aid",
        _ex(True, pred_rows=3),
    ) is not Label.BAD_JOIN


def test_bare_join_equals_inner_join():
    assert _label(
        "SELECT a.x FROM a JOIN b ON a.id = b.aid",
        "SELECT a.x FROM a INNER JOIN b ON a.id = b.aid",
        _ex(True, pred_rows=3),
    ) is not Label.BAD_JOIN


def test_single_table_filter_in_on_does_not_fire():
    """Only *cross-table* non-EQ predicates are join-shaped. A single-table
    filter inside ON is a filter, and flagging it would fire bad_join on
    gold-shaped SQL.

    **Asymmetric on purpose.** The predicate sits in ON for the prediction and in
    WHERE for gold, so a marker that wrongly fired on single-table predicates
    would appear on one side only and produce a diff. A symmetric fixture cannot
    catch that mutation — the spurious marker would appear on both sides and
    cancel, which is exactly what the first version of this test did.
    """
    assert _label(
        "SELECT a.x FROM a JOIN b ON (a.id = b.aid AND a.y > 5)",
        "SELECT a.x FROM a JOIN b ON a.id = b.aid WHERE a.y > 5",
        _ex(True, pred_rows=3),
    ) is not Label.BAD_JOIN
    # Same tables + joins, dropped GROUP BY -> wrong_aggregation.
    assert _label(
        "SELECT COUNT(*) FROM a",
        "SELECT COUNT(*) FROM a GROUP BY x",
        _ex(True, pred_rows=1),
    ) is Label.WRONG_AGGREGATION
    # Same everything but a filter constant -> wrong_filter.
    assert _label(
        "SELECT x FROM a WHERE y = 2",
        "SELECT x FROM a WHERE y = 1",
        _ex(True, pred_rows=3),
    ) is Label.WRONG_FILTER


def test_ambiguous_falls_to_unclassified_not_mislabelled():
    # 'x' exists in table a, so it is not hallucinated; an ambiguous-column
    # engine error is not in the label set and must not be forced into one.
    assert _label("SELECT x FROM a, b", "SELECT a.x FROM a", _ex(False, "ambiguous column name: x")) is Label.UNCLASSIFIED


def test_structurally_equal_but_wrong_is_unclassified():
    # Identical structure, still wrong (e.g. projection) -> honest residual.
    assert _label("SELECT x FROM a", "SELECT x FROM a", _ex(True, pred_rows=3, gold_rows=5)) is Label.UNCLASSIFIED


# --- construction / regression over the committed fixtures ------------------

pytestmark_corpus = pytest.mark.skipif(
    not CORPUS.exists(), reason="BIRD corpus not fetched"
)


@pytestmark_corpus
def test_fixture_construction_regression():
    """Engine label == fixture expected_label for every failing fixture.

    This is a construction/regression signal, not correctness evidence. A
    mismatch is a rule finding — the assertion message reports it as such.
    """
    from tsql_eval.scoring.execute import score
    from tsql_eval.taxonomy.catalog import load_catalog

    dev = {r["question_id"]: r for r in json.loads((ROOT / "data/bird/dev_20240627/dev.json").read_text())}
    smoke = {t["row_index"]: t for t in json.loads((ROOT / "suites/smoke.json").read_text())["tasks"]}
    smap = json.loads((FIXTURES / "scenario_map.json").read_text())["map"]

    findings = []
    checked = 0
    for task_key, entry in smap.items():
        expected = entry.get("expected_label")
        if not expected:
            continue  # passing fixture
        row = int(task_key.split(":")[1])
        task = smoke[row]
        rec = dev[task["question_id"]]
        fixture = json.loads((FIXTURES / entry["fixture"]).read_text())
        final_sql = _submit_sql(fixture)

        if final_sql is None:
            execution = Execution(False, None, None, True, None)
        else:
            s = score(final_sql, rec["SQL"], CORPUS / task["db_id"] / f"{task['db_id']}.sqlite")
            execution = Execution(
                s.pred.ok,
                s.pred.error,
                len(s.pred.rows) if s.pred.rows is not None else None,
                s.gold.ok,
                len(s.gold.rows) if s.gold.rows is not None else None,
            )
        label = classify(
            final_sql=final_sql,
            gold_sql=rec["SQL"],
            catalog=load_catalog(CORPUS, task["db_id"]),
            execution=execution,
            question_id=task["question_id"],
        ).label.value
        checked += 1
        if label != expected:
            findings.append({"task": task_key, "expected": expected, "engine": label})

    assert not findings, f"RULE FINDINGS (record, do not tune fixtures): {findings}"
    assert checked >= 8  # covers 8/10 labels via fixtures


def _submit_sql(fixture: dict) -> str | None:
    for turn in fixture["turns"]:
        for block in turn["content"]:
            if block.get("type") == "tool_use" and block.get("name") == "submit_sql":
                return block["input"]["sql"]
    return None


# --- rule extensions of 2026-07-30 -----------------------------------------
#
# Both came from the first live `iter` run, which put `unclassified` at 14.3%
# against a <5% criterion. Neither is fixture tuning: cluster A extended a rule
# to cover a named residual (which the residual's own protocol prescribes), and
# cluster B extended the closed label set rather than amending the bar.


def _verdict(final_sql, gold_sql, execution, qid=1):
    return classify(
        final_sql=final_sql,
        gold_sql=gold_sql,
        catalog=CATALOG,
        execution=execution,
        question_id=qid,
        disputes=set(),
    )


@pytest.mark.parametrize(
    "engine_error",
    [
        "OperationalError: no such function: YEAR",
        "OperationalError: wrong number of arguments to function INSTR()",
    ],
)
def test_dialect_refusal_is_a_syntax_error(engine_error):
    """Cluster A: the engine declined the statement, so it is not a residual.

    Both strings are verbatim from the live iter run — 6 of the 7 cluster-A
    cases were the YEAR one (MySQL's function, absent from SQLite).
    """
    v = _verdict(
        "SELECT YEAR(a.x) FROM a", "SELECT a.x FROM a", _ex(False, engine_error)
    )
    assert v.label is Label.SYNTAX_ERROR
    # The class survives into the evidence, so a dialect refusal stays
    # distinguishable from malformed grammar despite sharing a label.
    assert v.evidence["error_class"] == "dialect"
    assert v.evidence["engine_error"] == engine_error


def test_malformed_grammar_still_reports_its_own_class():
    """The pre-existing syntax path must not be relabelled by the extension."""
    v = _verdict("SELECT FROM", "SELECT a.x FROM a", _ex(False, 'near "FROM": syntax error'))
    assert v.label is Label.SYNTAX_ERROR
    assert v.evidence.get("error_class") in (None, "syntax")


def test_wrong_projection_fires_on_different_select_list():
    """Cluster B: same joins, same aggregation, same filters, wrong columns."""
    v = _verdict("SELECT a.x FROM a WHERE a.id = 1",
                 "SELECT a.y FROM a WHERE a.id = 1", _ex(True, pred_rows=3))
    assert v.label is Label.WRONG_PROJECTION
    assert v.evidence["same_set_wrong_order"] is False


def test_wrong_projection_catches_column_order():
    """Order is part of the claim — the scorer compares result sets positionally,
    so the right columns in the wrong order is a real failure, not an alias nit."""
    v = _verdict("SELECT a.y, a.x FROM a", "SELECT a.x, a.y FROM a", _ex(True, pred_rows=3))
    assert v.label is Label.WRONG_PROJECTION
    assert v.evidence["same_set_wrong_order"] is True


def test_output_alias_difference_is_not_a_projection_failure():
    """`SELECT x AS foo` vs `AS bar` returns identical data. If this labelled
    wrong_projection, the label would be firing on a non-difference."""
    v = _verdict("SELECT a.x AS foo FROM a", "SELECT a.x AS bar FROM a", _ex(True, pred_rows=3))
    assert v.label is not Label.WRONG_PROJECTION


def test_residual_survives_when_projection_also_matches():
    """The point of the exercise: `unclassified` must still mean something.

    Identical on joins, aggregation, filters *and* projection, yet wrong — that
    is a real residual (value formatting, or semantics the signatures miss), and
    relabelling it would be widening the bucket rather than extending the rules.
    """
    v = _verdict("SELECT a.x FROM a", "SELECT a.x FROM a", _ex(True, pred_rows=3))
    assert v.label is Label.UNCLASSIFIED
    assert "projection" in v.evidence["note"]
