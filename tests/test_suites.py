"""Suite manifests: determinism, coverage, and tamper detection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tsql_eval.corpus.suites import (
    read_manifest,
    stratified_sample,
    write_manifest,
)

ROOT = Path(__file__).resolve().parents[1]


def _records(n_db=3, n_diff=3, per_cell=20):
    diffs = ["simple", "moderate", "challenging"][:n_diff]
    out = []
    qid = 0
    for d in range(n_db):
        for diff in diffs:
            for _ in range(per_cell):
                out.append(
                    {"question_id": qid, "db_id": f"db{d}", "difficulty": diff, "SQL": "SELECT 1"}
                )
                qid += 1
    return out


def test_sample_is_deterministic():
    recs = _records()
    a = stratified_sample(recs, suite_id="s", n=60, seed=7)
    b = stratified_sample(recs, suite_id="s", n=60, seed=7)
    assert [t.row_index for t in a] == [t.row_index for t in b]


def test_different_seed_gives_different_draw():
    recs = _records()
    a = stratified_sample(recs, suite_id="s", n=60, seed=7)
    b = stratified_sample(recs, suite_id="s", n=60, seed=8)
    assert [t.row_index for t in a] != [t.row_index for t in b]


def test_every_cell_meets_the_floor():
    recs = _records()
    tasks = stratified_sample(recs, suite_id="s", n=60, seed=7, floor=4)
    cells: dict[tuple[str, str], int] = {}
    for t in tasks:
        cells[(t.db_id, t.difficulty)] = cells.get((t.db_id, t.difficulty), 0) + 1
    assert len(cells) == 9
    assert min(cells.values()) >= 4


def test_exact_n_is_returned():
    recs = _records()
    for n in (40, 55, 60, 91):
        assert len(stratified_sample(recs, suite_id="s", n=n, seed=3)) == n


def test_row_index_is_unique():
    recs = _records()
    tasks = stratified_sample(recs, suite_id="s", n=90, seed=3)
    assert len({t.row_index for t in tasks}) == len(tasks)


def test_manifest_roundtrip_and_tamper_detection(tmp_path):
    recs = _records()
    tasks = stratified_sample(recs, suite_id="s", n=60, seed=7)
    p = tmp_path / "m.json"
    write_manifest(tasks, p, source="x.json", release="r1", seed=7)

    doc, back = read_manifest(p)
    assert [t.row_index for t in back] == [t.row_index for t in tasks]

    # Editing the task list must be detected.
    doc = json.load(open(p))
    doc["tasks"][0]["row_index"] = 99999
    json.dump(doc, open(p, "w"))
    with pytest.raises(ValueError, match="has been edited"):
        read_manifest(p)


@pytest.mark.skipif(
    not (ROOT / "suites/parity-full.json").exists(), reason="corpus not fetched"
)
def test_committed_parity_manifest_is_intact():
    doc, tasks = read_manifest(ROOT / "suites/parity-full.json")
    assert doc["release"] == "dev_20240627"
    assert len(tasks) == 220
    assert len({t.row_index for t in tasks}) == 220
    cells = {(t.db_id, t.difficulty) for t in tasks}
    assert len(cells) == 33, "all 11 databases x 3 difficulties must be covered"


@pytest.mark.skipif(
    not (ROOT / "suites/parity-mini.json").exists(), reason="corpus not fetched"
)
def test_mini_dev_question_id_is_not_unique():
    """Pins the corpus quirk that makes row_index the identity, not question_id."""
    _, tasks = read_manifest(ROOT / "suites/parity-mini.json")
    assert len(tasks) == 500
    assert len({t.row_index for t in tasks}) == 500
    assert len({t.question_id for t in tasks}) == 498
