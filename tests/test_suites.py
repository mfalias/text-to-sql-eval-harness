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
    with open(p) as fh:
        doc = json.load(fh)
    doc["tasks"][0]["row_index"] = 99999
    with open(p, "w") as fh:
        json.dump(doc, fh)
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


# --- disjoint partitioning ---------------------------------------------------


def test_partition_is_disjoint_and_exact():
    from tsql_eval.corpus.suites import stratified_partition

    recs = _records(n_db=3, n_diff=3, per_cell=40)
    parts = stratified_partition(
        recs, [("a", 90, 2), ("b", 60, 2), ("c", 30, 0)], seed=1
    )
    assert [len(parts[k]) for k in ("a", "b", "c")] == [90, 60, 30]
    seen: set[int] = set()
    for tasks in parts.values():
        idxs = {t.row_index for t in tasks}
        assert not (idxs & seen), "suites overlap"
        seen |= idxs
    assert len(seen) == 180


def test_partition_is_deterministic():
    from tsql_eval.corpus.suites import stratified_partition

    recs = _records(per_cell=40)
    spec = [("a", 90, 2), ("b", 60, 2)]
    p1 = stratified_partition(recs, spec, seed=5)
    p2 = stratified_partition(recs, spec, seed=5)
    for k in p1:
        assert [t.row_index for t in p1[k]] == [t.row_index for t in p2[k]]


def test_earlier_suites_are_unaffected_by_later_ones():
    """Holdout draws first so resizing `iter` later cannot disturb it."""
    from tsql_eval.corpus.suites import stratified_partition

    recs = _records(per_cell=40)
    a1 = stratified_partition(recs, [("hold", 90, 2), ("iter", 60, 2)], seed=5)["hold"]
    a2 = stratified_partition(recs, [("hold", 90, 2), ("iter", 30, 2)], seed=5)["hold"]
    assert [t.row_index for t in a1] == [t.row_index for t in a2]


def test_ceiling_annotation_does_not_change_content_hash(tmp_path):
    """So annotating a manifest cannot invalidate run records that cite its hash."""
    recs = _records()
    tasks = stratified_sample(recs, suite_id="s", n=60, seed=7)
    plain = write_manifest(tasks, tmp_path / "a.json", source="x", release="r", seed=7)
    marked = write_manifest(
        tasks,
        tmp_path / "b.json",
        source="x",
        release="r",
        seed=7,
        ceiling={tasks[0].question_id: {"reason": "slow gold"}},
    )
    assert plain == marked
    with open(tmp_path / "b.json") as fh:
        doc = json.load(fh)
    assert len(doc["benchmark_ceiling"]) == 1
    assert doc["scorable_n"] == len(tasks) - 1


# --- the committed suites ----------------------------------------------------

_COMMITTED = ("holdout", "iter", "smoke")


@pytest.mark.skipif(
    not (ROOT / "suites/holdout.json").exists(), reason="suites not built"
)
def test_committed_suites_are_mutually_disjoint():
    sets = {}
    for s in _COMMITTED:
        _, tasks = read_manifest(ROOT / f"suites/{s}.json")
        sets[s] = {t.row_index for t in tasks}
    assert not sets["holdout"] & sets["iter"]
    assert not sets["holdout"] & sets["smoke"]
    assert not sets["iter"] & sets["smoke"]


@pytest.mark.skipif(
    not (ROOT / "suites/holdout.json").exists(), reason="suites not built"
)
@pytest.mark.parametrize("suite,n", [("holdout", 300), ("iter", 200), ("smoke", 30)])
def test_committed_suite_shape(suite, n):
    doc, tasks = read_manifest(ROOT / f"suites/{suite}.json")
    assert doc["n"] == n == len(tasks)
    assert len({t.row_index for t in tasks}) == n
    assert len({t.db_id for t in tasks}) == 11, "every database must appear"


@pytest.mark.skipif(
    not (ROOT / "suites/holdout.json").exists(), reason="suites not built"
)
def test_ceiling_tasks_are_marked_wherever_they_appear():
    """qid 518 and 701 can never be scored 1 — no suite may count them."""
    ceiling_qids = {518, 701}
    for s in _COMMITTED + ("parity-full", "parity-mini"):
        p = ROOT / f"suites/{s}.json"
        doc, tasks = read_manifest(p)
        present = {t.question_id for t in tasks} & ceiling_qids
        marked = {m["question_id"] for m in doc["benchmark_ceiling"]}
        assert marked == present, f"{s}: marked {marked} but contains {present}"
        assert doc["scorable_n"] == doc["n"] - len(marked)
