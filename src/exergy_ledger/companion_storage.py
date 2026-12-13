"""Additive SQLite storage for companion tables (never touches Ledger core tables)."""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import fields
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .biosphere_companion import (
    BIOSPHERE_FLOORS_VIEW,
    BIOSPHERE_TABLES,
    INDUSTRIAL_BIOSPHERE_INTERFACE_VIEW,
)
from .companion_models import (
    EquipmentPointRecord,
    PriceSnapshotRecord,
    ProjectCostRecord,
    ServiceBenchmarkRecord,
)
from .materials_companion import (
    CIRCULARITY_HEADROOM_VIEW,
    MATERIAL_TABLES,
)

# Companion table name -> (model, primary key) plus the public views it owns.
_CLASSIC_TABLES: dict[str, tuple[type, str]] = {
    "price_snapshots": (PriceSnapshotRecord, "price_id"),
    "service_benchmarks": (ServiceBenchmarkRecord, "service_id"),
    "equipment_points": (EquipmentPointRecord, "equipment_id"),
    "project_costs": (ProjectCostRecord, "project_id"),
}
COMPANION_TABLES: dict[str, tuple[type, str]] = {
    **_CLASSIC_TABLES,
    **MATERIAL_TABLES,
    **BIOSPHERE_TABLES,
}
PUBLIC_VIEWS: dict[str, str] = {
    "v_public_price_snapshots": "price_snapshots",
    "v_public_project_costs": "project_costs",
    "v_public_material_streams": "material_streams",
    "v_public_waste_feedstock_matches": "waste_feedstock_matches",
    "v_public_biosphere_stocks": "biosphere_stocks",
    "v_public_restoration_benchmarks": "restoration_benchmarks",
}
_INT_FIELDS = frozenset({"fy", "year"})
_TEXT_SORT: dict[str, str] = {
    "price_snapshots": "geo_code, carrier, effective_start, price_id",
    "service_benchmarks": "service_id",
    "equipment_points": "equipment_id",
    "project_costs": "geo_code, measure_code, fy, project_id",
    "material_streams": "material_code, grade_wt_pct, stream_id",
    "waste_feedstock_matches": "material_code, target_application, match_id",
    "biosphere_stocks": "biome_type, geo_code, stock_id",
    "restoration_benchmarks": "intervention_type, restoration_id",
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
    material_streams: Iterable[Any] = (),
    waste_matches: Iterable[Any] = (),
    biosphere_stocks: Iterable[Any] = (),
    restoration_benchmarks: Iterable[Any] = (),
) -> dict[str, int]:
    """Add or replace only the companion tables and their public views.

    ``records``, ``sources``, ``chains`` and the existing Ledger views are left
    exactly as they are; companion rows join them by stable IDs. The four cost
    tables are always (re)created so older callers see the same schema. The
    material and biosphere tables are created only when rows are supplied, so a
    database that does not use them carries no empty companion tables and
    ``counts`` keeps its original four keys.
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    classic = {
        "price_snapshots": list(prices),
        "service_benchmarks": list(services),
        "equipment_points": list(equipment),
        "project_costs": list(projects),
    }
    extended = {
        "material_streams": list(material_streams),
        "waste_feedstock_matches": list(waste_matches),
        "biosphere_stocks": list(biosphere_stocks),
        "restoration_benchmarks": list(restoration_benchmarks),
    }
    return _write_groups(
        db_path, {**classic, **{k: v for k, v in extended.items() if v}}
    )


def write_extended_companions(
    db_path: Path,
    *,
    material_streams: Iterable[Any] = (),
    waste_matches: Iterable[Any] = (),
    biosphere_stocks: Iterable[Any] = (),
    restoration_benchmarks: Iterable[Any] = (),
) -> dict[str, int]:
    """Write only the material and biosphere companion tables and their views.

    Unlike :func:`write_companion_tables`, this never creates the classic cost
    tables, so a standard build does not gain empty companion tables it has no
    rows for.
    """
    groups = {
        "material_streams": list(material_streams),
        "waste_feedstock_matches": list(waste_matches),
        "biosphere_stocks": list(biosphere_stocks),
        "restoration_benchmarks": list(restoration_benchmarks),
    }
    payload = {k: v for k, v in groups.items() if v}
    if not payload:
        return {}
    return _write_groups(db_path, payload)


def _write_groups(db_path: Path, payload: dict[str, list[Any]]) -> dict[str, int]:
    """Create/replace the given companion tables, their indexes, and safe views."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        counts: dict[str, int] = {}
        for table, rows in payload.items():
            model, pk = COMPANION_TABLES[table]
            counts[table] = _write_table(conn, table, model, pk, rows)
        written = set(counts)
        for view, source in PUBLIC_VIEWS.items():
            if source in written:
                conn.execute(
                    f"CREATE VIEW {view} AS SELECT * FROM {source} "
                    "WHERE redistributable = 'Y' AND data_quality_flag != 'example'"
                )
        for view_sql in (
            CIRCULARITY_HEADROOM_VIEW,
            BIOSPHERE_FLOORS_VIEW,
            INDUSTRIAL_BIOSPHERE_INTERFACE_VIEW,
        ):
            conn.execute(f"DROP VIEW IF EXISTS {_view_name(view_sql)}")
            if _view_dependencies(view_sql) <= written | {"records"}:
                conn.execute(view_sql)
        conn.commit()
        return counts
    finally:
        conn.close()


def _view_name(view_sql: str) -> str:
    """The name declared by a CREATE VIEW statement."""
    tokens = view_sql.split()
    return tokens[tokens.index("VIEW") + 1]


def _view_dependencies(view_sql: str) -> set[str]:
    """Companion/Ledger tables a curated view reads (declared explicitly)."""
    return _VIEW_DEPENDENCIES.get(_view_name(view_sql), set())


_VIEW_DEPENDENCIES: dict[str, set[str]] = {
    "v_circularity_headroom": {"waste_feedstock_matches"},
    "v_biosphere_restoration_floors": {"restoration_benchmarks"},
    "v_industrial_biosphere_interface": {"biosphere_stocks", "records"},
}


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
