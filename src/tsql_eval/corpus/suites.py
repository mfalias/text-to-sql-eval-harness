"""Suite manifests: deterministic, frozen, content-hashed.

A *task key* is ``(suite_id, row_index)`` — never ``question_id`` alone.
Mini-Dev has 500 records but only 498 unique ``question_id``s, so keying by
question id silently drops tasks and corrupts the denominator. See
docs/corpus.md.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

DIFFICULTIES = ("simple", "moderate", "challenging")


@dataclass(frozen=True)
class Task:
    suite_id: str
    row_index: int          # index into the source file — the identity
    question_id: int        # foreign key into full dev; NOT unique in mini-dev
    db_id: str
    difficulty: str

    @property
    def key(self) -> str:
        return f"{self.suite_id}:{self.row_index}"


def load_records(path: Path) -> list[dict]:
    with open(path) as fh:
        return json.load(fh)


def _cells(records: list[dict]) -> list[tuple[tuple[str, str], list[int]]]:
    """(db_id, difficulty) -> row indices, in deterministic order."""
    out: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, r in enumerate(records):
        out[(r["db_id"], r["difficulty"])].append(i)
    return sorted(out.items())


def _allocate(
    n: int, capacity: dict[tuple[str, str], int], floor: int
) -> dict[tuple[str, str], int]:
    """Split ``n`` across cells: ``floor`` each (capped by capacity), then
    proportional over the remaining headroom. Deterministic."""
    keys = sorted(capacity)
    alloc = {k: min(floor, capacity[k]) for k in keys}
    remaining = n - sum(alloc.values())
    if remaining < 0:
        raise ValueError(f"n={n} is below the floor total {sum(alloc.values())}")

    headroom = {k: capacity[k] - alloc[k] for k in keys}
    total_headroom = sum(headroom.values())
    if remaining > total_headroom:
        raise ValueError(
            f"n={n} exceeds available capacity {sum(capacity.values())}"
        )

    for k in keys:
        if remaining <= 0:
            break
        take = min(headroom[k], round(remaining * headroom[k] / total_headroom))
        alloc[k] += take

    # Fix rounding drift deterministically, largest headroom first.
    drift = n - sum(alloc.values())
    for k in sorted(keys, key=lambda x: (-headroom[x], x)):
        if drift == 0:
            break
        step = 1 if drift > 0 else -1
        if 0 <= alloc[k] + step <= capacity[k]:
            alloc[k] += step
            drift -= step
    if sum(alloc.values()) != n:
        raise ValueError(f"could not allocate exactly {n}")
    return alloc


def _build(records: list[dict], suite_id: str, idxs: list[int]) -> list[Task]:
    tasks = [
        Task(
            suite_id=suite_id,
            row_index=i,
            question_id=records[i]["question_id"],
            db_id=records[i]["db_id"],
            difficulty=records[i]["difficulty"],
        )
        for i in sorted(idxs)
    ]
    return tasks


def stratified_sample(
    records: list[dict], *, suite_id: str, n: int, seed: int, floor: int = 4
) -> list[Task]:
    """Sample ``n`` tasks stratified over (db_id x difficulty).

    Every non-empty cell contributes at least ``floor`` tasks (or all of it, if
    smaller), then the remainder is allocated proportionally.
    """
    cells = _cells(records)
    alloc = _allocate(n, {k: len(v) for k, v in cells}, floor)
    rng = random.Random(seed)
    picked: list[int] = []
    for k, idxs in cells:
        picked.extend(rng.sample(idxs, alloc[k]))
    return _build(records, suite_id, picked)


def stratified_partition(
    records: list[dict],
    specs: list[tuple[str, int, int]],
    *,
    seed: int,
) -> dict[str, list[Task]]:
    """Carve several **mutually disjoint** stratified suites in one pass.

    ``specs`` is ``[(suite_id, n, floor), ...]``, drawn in the order given.

    Disjointness is structural rather than checked afterwards: each cell is
    shuffled **once**, and every suite consumes a contiguous slice from a
    per-cell cursor. No index can be handed out twice, so there is no
    reconciliation step that could silently fail to run.

    Draw order therefore matters and is part of the frozen definition — change
    it and every suite changes. It is recorded in each manifest.
    """
    cells = _cells(records)
    rng = random.Random(seed)
    # Shuffle each cell once, deterministically, in sorted cell order.
    pool = {k: rng.sample(v, len(v)) for k, v in cells}
    cursor: dict[tuple[str, str], int] = {k: 0 for k, _ in cells}

    out: dict[str, list[Task]] = {}
    for suite_id, n, floor in specs:
        capacity = {k: len(pool[k]) - cursor[k] for k, _ in cells}
        alloc = _allocate(n, capacity, floor)
        picked: list[int] = []
        for k, _ in cells:
            take = alloc[k]
            picked.extend(pool[k][cursor[k] : cursor[k] + take])
            cursor[k] += take
        out[suite_id] = _build(records, suite_id, picked)

    # Belt and braces — the slicing above cannot overlap, so this is an
    # assertion about the code, not a filter that fixes anything.
    seen: set[int] = set()
    for suite_id, tasks in out.items():
        idxs = {t.row_index for t in tasks}
        if idxs & seen:
            raise AssertionError(f"{suite_id} overlaps an earlier suite")
        seen |= idxs
    return out


def load_ceiling(path: Path) -> dict[int, dict]:
    """Known benchmark-ceiling tasks, keyed by question_id.

    These are tasks no system can score 1 on at BIRD's default settings — see
    docs/parity.md. Single source of truth; manifests annotate from it.
    """
    if not path.exists():
        return {}
    with open(path) as fh:
        return {int(e["question_id"]): e for e in json.load(fh)["tasks"]}


def write_manifest(
    tasks: list[Task],
    out: Path,
    *,
    source: str,
    release: str,
    seed: int,
    notes: str = "",
    ceiling: dict[int, dict] | None = None,
    extra: dict | None = None,
) -> str:
    """Write a manifest and return its content hash.

    ``content_sha256`` covers **the task list only** — not notes, not the
    ceiling annotation. So annotating an existing manifest with newly-discovered
    ceiling tasks does not invalidate run records that reference its hash, while
    editing the task list still does.
    """
    body = [asdict(t) for t in tasks]
    content_sha256 = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    marked = []
    for t in tasks:
        e = (ceiling or {}).get(t.question_id)
        if e is not None:
            marked.append(
                {
                    "row_index": t.row_index,
                    "question_id": t.question_id,
                    "db_id": t.db_id,
                    "reason": e["reason"],
                }
            )

    doc = {
        "suite_id": tasks[0].suite_id if tasks else "",
        "source": source,
        "release": release,
        "seed": seed,
        "n": len(tasks),
        "content_sha256": content_sha256,
        "notes": notes,
        # Tasks no system can pass at BIRD's default settings. Scorable n is
        # therefore n - len(benchmark_ceiling); see docs/parity.md.
        "benchmark_ceiling": marked,
        "scorable_n": len(tasks) - len(marked),
        **(extra or {}),
        "tasks": body,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    return content_sha256


def read_manifest(path: Path) -> tuple[dict, list[Task]]:
    with open(path) as fh:
        doc = json.load(fh)
    tasks = [Task(**t) for t in doc["tasks"]]
    body = [asdict(t) for t in tasks]
    actual = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if actual != doc["content_sha256"]:
        raise ValueError(
            f"manifest {path} has been edited: hash {actual} != {doc['content_sha256']}"
        )
    return doc, tasks
