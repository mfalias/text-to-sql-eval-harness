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


def stratified_sample(
    records: list[dict],
    *,
    suite_id: str,
    n: int,
    seed: int,
    floor: int = 4,
) -> list[Task]:
    """Sample ``n`` tasks stratified over (db_id x difficulty).

    Every non-empty cell contributes at least ``floor`` tasks (or all of it, if
    smaller), then the remainder is allocated proportionally. The floor matters
    for a *parity* sample specifically: parity is about hitting the scorer's
    edge cases, so breadth of coverage beats faithfully reproducing dev's
    difficulty mix — dev is 60% simple, and simple queries exercise the
    comparison least.
    """
    cells: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, r in enumerate(records):
        cells[(r["db_id"], r["difficulty"])].append(i)

    # Deterministic cell order, independent of dict insertion order.
    ordered = sorted(cells.items())

    alloc = {k: min(floor, len(v)) for k, v in ordered}
    remaining = n - sum(alloc.values())
    if remaining < 0:
        raise ValueError(f"n={n} is below the floor total {sum(alloc.values())}")

    # Proportional top-up over the headroom each cell still has.
    headroom = {k: len(v) - alloc[k] for k, v in ordered}
    total_headroom = sum(headroom.values())
    if remaining > total_headroom:
        raise ValueError(f"n={n} exceeds corpus size {len(records)}")

    for k, _ in ordered:
        if remaining <= 0:
            break
        take = min(headroom[k], round(remaining * headroom[k] / total_headroom))
        alloc[k] += take

    # Fix rounding drift deterministically, largest headroom first.
    drift = n - sum(alloc.values())
    for k, _ in sorted(ordered, key=lambda kv: (-headroom[kv[0]], kv[0])):
        if drift == 0:
            break
        step = 1 if drift > 0 else -1
        if 0 <= alloc[k] + step <= len(cells[k]):
            alloc[k] += step
            drift -= step

    rng = random.Random(seed)
    tasks: list[Task] = []
    for k, idxs in ordered:
        chosen = sorted(rng.sample(idxs, alloc[k]))
        for i in chosen:
            r = records[i]
            tasks.append(
                Task(
                    suite_id=suite_id,
                    row_index=i,
                    question_id=r["question_id"],
                    db_id=r["db_id"],
                    difficulty=r["difficulty"],
                )
            )
    tasks.sort(key=lambda t: t.row_index)
    return tasks


def write_manifest(
    tasks: list[Task],
    out: Path,
    *,
    source: str,
    release: str,
    seed: int,
    notes: str = "",
) -> str:
    """Write a manifest and return its content hash.

    The hash covers the task list only — not the timestamp or notes — so an
    identical draw hashes identically across regenerations.
    """
    body = [asdict(t) for t in tasks]
    content_sha256 = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    doc = {
        "suite_id": tasks[0].suite_id if tasks else "",
        "source": source,
        "release": release,
        "seed": seed,
        "n": len(tasks),
        "content_sha256": content_sha256,
        "notes": notes,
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
