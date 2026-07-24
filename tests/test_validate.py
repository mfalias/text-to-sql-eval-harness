"""The hand-label validation harness (exercised now on synthetic labels)."""

from __future__ import annotations

import json

from tsql_eval.taxonomy import validate


def test_load_hand_labels(tmp_path):
    p = tmp_path / "hand.jsonl"
    p.write_text(
        "# a comment\n"
        + json.dumps({"task_key": "smoke:1", "label": "bad_join"})
        + "\n\n"
        + json.dumps({"task_key": "smoke:2", "label": "wrong_filter"})
        + "\n"
    )
    hand = validate.load_hand_labels(p)
    assert hand == {"smoke:1": "bad_join", "smoke:2": "wrong_filter"}


def test_agreement_and_confusion():
    engine = {"smoke:1": "bad_join", "smoke:2": "wrong_filter", "smoke:3": "empty_result"}
    hand = {"smoke:1": "bad_join", "smoke:2": "bad_join", "smoke:3": "empty_result"}
    a = validate.agreement(engine, hand)
    assert a.n == 3 and a.agree == 2
    assert a.agreement_rate == round(2 / 3, 4)
    # confusion keyed hand -> engine (only hand labels that actually appear)
    assert "wrong_filter" not in a.confusion  # hand never says wrong_filter
    assert a.confusion["bad_join"]["wrong_filter"] == 1
    assert a.disagreements == [{"task_key": "smoke:2", "hand": "bad_join", "engine": "wrong_filter"}]


def test_unclassified_rate():
    u, rate = validate.unclassified_rate(["bad_join", "unclassified", "wrong_filter", "unclassified"])
    assert u == 2 and rate == 0.5


def test_write_unclassified_md(tmp_path):
    out = tmp_path / "unclassified.md"
    validate.write_unclassified_md(
        [{"key": "smoke:5", "db_id": "financial", "evidence": {"note": "x"}}], out
    )
    text = out.read_text()
    assert "smoke:5" in text and "financial" in text

    validate.write_unclassified_md([], out)
    assert "_None._" in out.read_text()
