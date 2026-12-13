"""Additive SQLite storage for companion tables (never touches Ledger core tables)."""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import fields
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .companion_models import (
    EquipmentPointRecord,
    PriceSnapshotRecord,
    ProjectCostRecord,
    ServiceBenchmarkRecord,
)

# Companion table name -> (model, primary key) plus the public views it owns.
COMPANION_TABLES: dict[str, tuple[type, str]] = {
    "price_snapshots": (PriceSnapshotRecord, "price_id"),
    "service_benchmarks": (ServiceBenchmarkRecord, "service_id"),
    "equipment_points": (EquipmentPointRecord, "equipment_id"),
    "project_costs": (ProjectCostRecord, "project_id"),
}
PUBLIC_VIEWS: dict[str, str] = {
    "v_public_price_snapshots": "price_snapshots",
    "v_public_project_costs": "project_costs",
}
_INT_FIELDS = frozenset({"fy"})
_TEXT_SORT: dict[str, str] = {
    "price_snapshots": "geo_code, carrier, effective_start, price_id",
    "service_benchmarks": "service_id",
    "equipment_points": "equipment_id",
    "project_costs": "geo_code, measure_code, fy, project_id",
}
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sql_type(name: str, value: Any) -> str:
    if name in _INT_FIELDS:
        return "INTEGER"
    if isinstance(value, float):
        return "REAL"
    return "TEXT"


def _write_table(
    conn: sqlite3.Connection,
    table: str,
    model: type,
    pk: str,
    rows: Sequence[Any],
) -> int:
    names = [f.name for f in fields(model)]
    sample = rows[0].to_row() if rows else None
    dtypes = {
        n: (
            _sql_type(n, sample[n])
            if sample is not None
            else ("INTEGER" if n in _INT_FIELDS else "TEXT")
        )
        for n in names
    }
    col_defs = ", ".join(
        f"{n} {dtypes[n]}" + (" PRIMARY KEY" if n == pk else "") for n in names
    )
    cur = conn.cursor()
    for view, source in PUBLIC_VIEWS.items():
        if source == table:
            cur.execute(f"DROP VIEW IF EXISTS {view}")
    cur.execute(f"DROP TABLE IF EXISTS {table}")
    cur.execute(f"CREATE TABLE {table} ({col_defs})")
    for col in ("geo_code", "carrier", "source_id"):
        if col in dtypes:
            cur.execute(f"CREATE INDEX idx_{table}_{col} ON {table} ({col})")
    if rows:
        placeholders = ", ".join("?" for _ in names)
        cur.executemany(
            f"INSERT INTO {table} ({', '.join(names)}) VALUES ({placeholders})",
            [tuple(r.to_row()[n] for n in names) for r in rows],
        )
    return len(rows)


def write_companion_tables(
    db_path: Path,
    *,
    prices: Iterable[Any] = (),
    services: Iterable[Any] = (),
    equipment: Iterable[Any] = (),
    projects: Iterable[Any] = (),
) -> dict[str, int]:
    """Add or replace only the four companion tables and their public views.

    ``records``, ``sources``, ``chains`` and the existing Ledger views are left
    exactly as they are; companion rows join them by stable IDs.
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "price_snapshots": list(prices),
        "service_benchmarks": list(services),
        "equipment_points": list(equipment),
        "project_costs": list(projects),
    }
    conn = sqlite3.connect(path)
    try:
        counts: dict[str, int] = {}
        for table, rows in payload.items():
            model, pk = COMPANION_TABLES[table]
            counts[table] = _write_table(conn, table, model, pk, rows)
        for view, source in PUBLIC_VIEWS.items():
            conn.execute(
                f"CREATE VIEW {view} AS SELECT * FROM {source} "
                "WHERE redistributable = 'Y' AND data_quality_flag != 'example'"
            )
        conn.commit()
        return counts
    finally:
        conn.close()


def query_companion_table(
    db_path: Path,
    table: str,
    *,
    geo_code: str | None = None,
    carrier: str | None = None,
    source_id: str | None = None,
    public_only: bool = True,
    limit: int | None = 100,
) -> list[dict[str, Any]]:
    """Query one companion table with structured filters and stable ordering."""
    if table not in COMPANION_TABLES:
        raise ValueError(f"unknown companion table {table!r}")
    clauses = ["1=1"]
    params: list[Any] = []
    if public_only:
        clauses.append("redistributable = 'Y' AND data_quality_flag != 'example'")
    for col, value in (
        ("geo_code", geo_code),
        ("carrier", carrier),
        ("source_id", source_id),
    ):
        if value:
            clauses.append(f"{col} = ?")
            params.append(value)
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        # SQLite orders INTEGER/REAL columns numerically and ISO dates lexically,
        # so every sort key below is a single-typed column, never a mixed unit string.
        order = _TEXT_SORT[table]
        sql = f"SELECT * FROM {table} WHERE {' AND '.join(clauses)} ORDER BY {order}"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, int(limit)))
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES):
        # Neutralize spreadsheet formula injection by forcing a text cell.
        return "'" + text
    return text


def export_companion_csv(
    rows: Sequence[Mapping[str, Any]],
    *,
    columns: Sequence[str] | None = None,
) -> str:
    """Serialize companion rows to CSV, refusing anything not cleared for release."""
    for row in rows:
        if str(row.get("redistributable") or "") != "Y":
            raise ValueError(
                f"row {row.get('price_id') or row.get('project_id') or row} is not redistributable"
            )
        if str(row.get("data_quality_flag") or "") == "example":
            raise ValueError("example rows are excluded from public export")
    if not rows:
        return ""
    header = list(columns) if columns else list(rows[0].keys())
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf, fieldnames=header, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _csv_cell(row.get(key)) for key in header})
    return buf.getvalue()
