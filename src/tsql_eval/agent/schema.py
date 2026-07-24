"""Schema loading for the ``describe_tables`` tool.

BIRD ships two sources of schema truth per database: the ``CREATE TABLE`` DDL
in the SQLite file, and a ``database_description/<table>.csv`` carrying column
descriptions and — crucially — value encodings that many gold queries depend on
(e.g. that ``status`` uses ``'CLO'`` for closed). The specimen agent fetches
both, per-table on demand, so its table-selection stays visible to the taxonomy
and the cost reflects the realistic description-heavy schema.

Everything here reads the *real* corpus read-only. The mock provider fabricates
the model's choice of which tables to describe; the bytes returned for that
choice come from here, unmodified.
"""

from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Column:
    name: str
    expanded_name: str
    description: str
    data_format: str
    value_description: str


def db_path(corpus_root: str | Path, db_id: str) -> Path:
    return Path(corpus_root) / db_id / f"{db_id}.sqlite"


def _connect_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def list_tables(corpus_root: str | Path, db_id: str) -> list[tuple[str, int]]:
    """Table names with row counts, in a stable (alphabetical) order."""
    conn = _connect_ro(db_path(corpus_root, db_id))
    try:
        names = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        out: list[tuple[str, int]] = []
        for name in names:
            # Table names come from sqlite_master, not user input — safe to
            # interpolate, and there is no parameter form for an identifier.
            n = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            out.append((name, n))
        return out
    finally:
        conn.close()


def table_ddl(corpus_root: str | Path, db_id: str) -> dict[str, str]:
    """``table name -> CREATE TABLE ...`` for every real table."""
    conn = _connect_ro(db_path(corpus_root, db_id))
    try:
        rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' "
            "AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        return {name: sql for name, sql in rows}
    finally:
        conn.close()


@lru_cache(maxsize=256)
def _descriptions(corpus_root: str, db_id: str, table: str) -> tuple[Column, ...]:
    """Parse ``database_description/<table>.csv``. Cached: the same table is
    described identically every time it is requested across a run.

    The CSVs are inconsistent — UTF-8 BOM in some, latin-1 in others, ragged
    rows — so parsing is defensive and a missing/garbled file degrades to "no
    descriptions" rather than failing the run.
    """
    path = Path(corpus_root) / db_id / "database_description" / f"{table}.csv"
    if not path.exists():
        return ()
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            with open(path, encoding=encoding, newline="") as fh:
                reader = csv.DictReader(fh)
                cols: list[Column] = []
                for row in reader:
                    name = (row.get("original_column_name") or "").strip()
                    if not name:
                        continue
                    cols.append(
                        Column(
                            name=name,
                            expanded_name=(row.get("column_name") or "").strip(),
                            description=(row.get("column_description") or "").strip(),
                            data_format=(row.get("data_format") or "").strip(),
                            value_description=(
                                row.get("value_description") or ""
                            ).strip(),
                        )
                    )
                return tuple(cols)
        except (UnicodeDecodeError, csv.Error):
            continue
    return ()


def describe_table(corpus_root: str | Path, db_id: str, table: str) -> str:
    """A human/model-readable schema card for one table: its DDL, then each
    column's description and value encoding where present."""
    ddl = table_ddl(corpus_root, db_id).get(table, "")
    lines = [f"TABLE {table}", ddl.strip()]
    cols = _descriptions(str(corpus_root), db_id, table)
    if cols:
        lines.append("Columns:")
        for c in cols:
            parts = [f"- {c.name}"]
            if c.expanded_name and c.expanded_name != c.name:
                parts.append(f"({c.expanded_name})")
            if c.description:
                parts.append(f": {c.description}")
            if c.value_description:
                parts.append(f" | values: {c.value_description}")
            lines.append("".join(parts))
    return "\n".join(p for p in lines if p)


def real_table_names(corpus_root: str | Path, db_id: str) -> set[str]:
    return set(table_ddl(corpus_root, db_id).keys())
