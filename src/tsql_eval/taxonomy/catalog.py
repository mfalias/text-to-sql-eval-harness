"""Database catalog for identifier resolution.

Returns ``{table: {columns}}`` with names **case-folded**, because SQLite
identifiers are case-insensitive — resolving `T2.District` against a catalog
keyed by `district` must match. Read-only; reuses the same DB path convention as
the agent's schema tools.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..agent.schema import db_path


def load_catalog(corpus_root: str | Path, db_id: str) -> dict[str, set[str]]:
    conn = sqlite3.connect(f"file:{db_path(corpus_root, db_id)}?mode=ro", uri=True)
    try:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        catalog: dict[str, set[str]] = {}
        for t in tables:
            cols = {
                row[1].lower()
                for row in conn.execute(f'PRAGMA table_info("{t}")').fetchall()
            }
            catalog[t.lower()] = cols
        return catalog
    finally:
        conn.close()
