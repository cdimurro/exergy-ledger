"""Multi-format storage (SQLite with analytical views, Parquet, CSV, JSONL)."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping, Sequence

from ._scope import (
    SCOPE_COLUMNS,
    SCOPE_INDEXES,
    SCOPE_TABLE_DDL,
    compute_record_scope,
)
from ._sqlite_views import (
    ANALYTICS_VIEWS,
    BASE_VIEWS,
    SCOPE_VIEWS,
    chain_column_type,
    chain_row_values,
)
from .chains import build_chain_views
from .models import RECORD_COLUMNS, LedgerRecord

_SQL_REAL_COLS = {
    "energy_value",
    "energy_mwh",
    "energy_value_low",
    "energy_value_high",
    "source_c",
    "source_c_min",
    "source_c_max",
    "return_c",
    "sink_c",
    "cold_service_c",
    "ambient_sink_c",
    "pressure_bar_abs",
    "fx",
    "fx_low",
    "fx_high",
    "accessible_exergy_mwh",
    "accessible_exergy_mwh_low",
    "accessible_exergy_mwh_high",
    "source_value",
}
_SQL_INT_COLS = {"stage_order", "fx_high_open"}


def _sql_type(col: str) -> str:
    if col in _SQL_REAL_COLS:
        return "REAL"
    if col in _SQL_INT_COLS:
        return "INTEGER"
    return "TEXT"


_EXPORT_SCOPE_COLUMNS: tuple[str, ...] = (
    "scope_level",
    "is_canonical_leaf",
    "is_global_reconciled",
)


def _scope_by_record_id(records: Sequence[LedgerRecord]) -> dict[str, dict[str, Any]]:
    return {row["record_id"]: row for row in compute_record_scope(records)}


def write_csv(records: Sequence[LedgerRecord], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    scope_map = _scope_by_record_id(records)
    fieldnames = (*RECORD_COLUMNS, *_EXPORT_SCOPE_COLUMNS)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            row = rec.to_dict()
            sc = scope_map.get(rec.record_id, {})
            row["scope_level"] = sc.get("scope_level", "")
            row["is_canonical_leaf"] = bool(sc.get("is_canonical_leaf", 0))
            row["is_global_reconciled"] = bool(sc.get("is_global_reconciled", 0))
            writer.writerow(row)
    return path


def read_csv(path: Path) -> list[LedgerRecord]:
    with path.open("r", newline="", encoding="utf-8") as fh:
        return [LedgerRecord.from_dict(row) for row in csv.DictReader(fh)]


def write_jsonl(records: Sequence[LedgerRecord], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")
    return path


def read_jsonl(path: Path) -> list[LedgerRecord]:
    rows: list[LedgerRecord] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(LedgerRecord.from_dict(json.loads(line)))
    return rows


def write_parquet(records: Sequence[LedgerRecord], path: Path) -> Path:
    """Write columnar Apache Parquet via pyarrow."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ImportError(
            "pyarrow is required for Parquet export: pip install 'exergy-ledger[parquet]'"
        ) from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    scope_map = _scope_by_record_id(records)
    dicts = []
    for rec in records:
        row = rec.to_dict()
        sc = scope_map.get(rec.record_id, {})
        row["scope_level"] = sc.get("scope_level", "")
        row["is_canonical_leaf"] = bool(sc.get("is_canonical_leaf", 0))
        row["is_global_reconciled"] = bool(sc.get("is_global_reconciled", 0))
        dicts.append(row)
    export_cols = (*RECORD_COLUMNS, *_EXPORT_SCOPE_COLUMNS)
    fields = []
    for col in export_cols:
        if col == "stage_order":
            dtype = pa.int32()
        elif col in {"fx_high_open", "is_canonical_leaf", "is_global_reconciled"}:
            dtype = pa.bool_()
        elif col in _SQL_REAL_COLS:
            dtype = pa.float64()
        else:
            dtype = pa.string()
        fields.append(pa.field(col, dtype))
    schema = pa.schema(fields)
    columns = {col: [d[col] for d in dicts] for col in export_cols}
    table = pa.Table.from_pydict(columns, schema=schema)
    pq.write_table(table, path, compression="zstd")
    return path


def read_parquet(path: Path) -> list[LedgerRecord]:
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    return [LedgerRecord.from_dict(row) for row in table.to_pylist()]


def write_sqlite(
    records: Sequence[LedgerRecord],
    sources: Sequence[Mapping[str, Any]],
    path: Path,
) -> Path:
    """Write indexed SQLite database with records, sources, chains, and analytical views."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        cur = conn.cursor()
        col_defs = ", ".join(
            f"{col} {_sql_type(col)}" + (" PRIMARY KEY" if col == "record_id" else "")
            for col in RECORD_COLUMNS
        )
        cur.execute(f"CREATE TABLE records ({col_defs})")
        cur.execute(
            """
            CREATE TABLE sources (
                source_id TEXT PRIMARY KEY,
                name TEXT,
                publisher TEXT,
                geography TEXT,
                vintage TEXT,
                license TEXT,
                license_verified INTEGER,
                redistributable TEXT,
                url TEXT,
                status TEXT,
                raw_json TEXT
            )
            """
        )

        placeholders = ", ".join("?" for _ in RECORD_COLUMNS)
        rows_to_insert = []
        for rec in records:
            d = rec.to_dict()
            d["fx_high_open"] = 1 if d["fx_high_open"] else 0
            rows_to_insert.append(tuple(d[c] for c in RECORD_COLUMNS))
        cur.executemany(
            f"INSERT INTO records ({', '.join(RECORD_COLUMNS)}) VALUES ({placeholders})",
            rows_to_insert,
        )

        for src in sources:
            cur.execute(
                """
                INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    src["source_id"],
                    src.get("name"),
                    src.get("publisher"),
                    src.get("geography"),
                    src.get("vintage"),
                    src.get("license"),
                    1 if src.get("license_verified") else 0,
                    src.get("redistributable"),
                    src.get("url"),
                    src.get("status"),
                    json.dumps(src, ensure_ascii=False),
                ),
            )

        chains = [c.to_flat_dict() for c in build_chain_views(records)]
        if chains:
            chain_cols = list(chains[0].keys())
            chain_defs = ", ".join(f"{c} {chain_column_type(c)}" for c in chain_cols)
            cur.execute(f"CREATE TABLE chains ({chain_defs})")
            c_ph = ", ".join("?" for _ in chain_cols)
            cur.executemany(
                f"INSERT INTO chains ({', '.join(chain_cols)}) VALUES ({c_ph})",
                [chain_row_values(row, chain_cols) for row in chains],
            )
            cur.execute("CREATE INDEX idx_chains_stage_count ON chains (stage_count)")
            for c_idx in ("geo_code", "source_id", "second_law_check"):
                if c_idx in chain_cols:
                    cur.execute(f"CREATE INDEX idx_chains_{c_idx} ON chains ({c_idx})")

        # Per-record scope classification: which rows are disjoint leaves of the
        # global balance and which are aggregates of other rows.
        cur.execute(SCOPE_TABLE_DDL)
        cur.executemany(
            f"INSERT INTO record_scope ({', '.join(SCOPE_COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in SCOPE_COLUMNS)})",
            [
                tuple(scope_row[c] for c in SCOPE_COLUMNS)
                for scope_row in compute_record_scope(records)
            ],
        )
        for index_sql in SCOPE_INDEXES:
            cur.execute(index_sql)

        # Indexes for fast glocal queries
        for idx_col in (
            "chain_id",
            "geo_code",
            "sector_code",
            "stage",
            "source_id",
            "carrier",
            "fidelity_tier",
            "data_quality_flag",
        ):
            cur.execute(f"CREATE INDEX idx_records_{idx_col} ON records ({idx_col})")
        cur.execute(
            "CREATE INDEX idx_records_geo_stage_period "
            "ON records (geo_code, stage, period_start)"
        )
        cur.execute(
            "CREATE INDEX idx_records_heat_band "
            "ON records (stage, stream_type, source_c_max)"
        )

        # Analytical SQL views: base views, scope views, then summary/catalog views
        for view_sql in (*BASE_VIEWS, *SCOPE_VIEWS, *ANALYTICS_VIEWS):
            cur.execute(view_sql)
        conn.commit()
    finally:
        conn.close()
    return path


_SCOPE_PREDICATES: dict[str, str] = {
    "canonical_leaf": "s.is_canonical_leaf = 1",
    "global_reconciled": "s.is_global_reconciled = 1",
    "macro_balances": (
        "s.scope_level IN ('regional_aggregate', 'national_balance', "
        "'subnational_balance', 'sector_thermal')"
    ),
    "facility_audit": "s.scope_level = 'facility_audit'",
    "sector_thermal": "s.scope_level = 'sector_thermal'",
    "reference": "s.scope_level = 'reference'",
}


def query_sqlite(
    db_path: Path,
    *,
    geo_code: str | None = None,
    sector_code: str | None = None,
    stage: str | None = None,
    carrier: str | None = None,
    source_id: str | None = None,
    evidence_class: str | None = None,
    fidelity_tier: str | None = None,
    stream_type: str | None = None,
    year: int | None = None,
    scope: str | None = None,
    include_reference: bool = True,
    min_temp_c: float | None = None,
    max_temp_c: float | None = None,
    canonical_only: bool = False,
    global_reconciled_only: bool = False,
    limit: int | None = 100,
) -> list[dict[str, Any]]:
    """Query records from the SQLite database with structured filters."""
    clauses = ["1=1"]
    params: list[Any] = []
    norm_scope = scope.strip().lower() if scope else None
    if norm_scope and norm_scope != "all" and norm_scope not in _SCOPE_PREDICATES:
        raise ValueError(
            f"unknown scope {scope!r}; expected one of {sorted(_SCOPE_PREDICATES)} or 'all'"
        )
    needs_scope = bool(
        canonical_only
        or global_reconciled_only
        or year is not None
        or (norm_scope and norm_scope != "all")
    )
    if needs_scope:
        clauses.append("s.record_id IS NOT NULL")
        if canonical_only:
            clauses.append("s.is_canonical_leaf = 1")
        if global_reconciled_only:
            clauses.append("s.is_global_reconciled = 1")
        if norm_scope and norm_scope != "all":
            clauses.append(_SCOPE_PREDICATES[norm_scope])
        if year is not None:
            clauses.append("s.reporting_year = ?")
            params.append(int(year))
    if geo_code:
        clauses.append("r.geo_code = ?")
        params.append(geo_code)
    if sector_code:
        clauses.append("r.sector_code = ?")
        params.append(sector_code)
    if stage:
        clauses.append("r.stage = ?")
        params.append(stage)
    if carrier:
        clauses.append("r.carrier = ?")
        params.append(carrier)
    if source_id:
        clauses.append("r.source_id = ?")
        params.append(source_id)
    if evidence_class:
        clauses.append("r.evidence_class = ?")
        params.append(evidence_class)
    if fidelity_tier:
        clauses.append("r.fidelity_tier = ?")
        params.append(fidelity_tier)
    if stream_type:
        clauses.append("r.stream_type = ?")
        params.append(stream_type)
    if not include_reference:
        clauses.append("r.data_quality_flag != 'reference_calculation'")
    if min_temp_c is not None:
        clauses.append(
            "((r.source_c IS NOT NULL AND r.source_c >= ?) "
            "OR (r.source_c_min IS NOT NULL AND r.source_c_min >= ?))"
        )
        params.extend([min_temp_c, min_temp_c])
    if max_temp_c is not None:
        clauses.append(
            "((r.source_c IS NOT NULL AND r.source_c <= ?) "
            "OR (r.source_c_max IS NOT NULL AND r.source_c_max <= ?))"
        )
        params.extend([max_temp_c, max_temp_c])

    cols = ", ".join(f"r.{c}" for c in RECORD_COLUMNS)
    if needs_scope:
        source = "records r JOIN record_scope s ON s.record_id = r.record_id"
        order = "r.geo_code, r.chain_id, r.stage_order"
    else:
        source = "records r"
        order = "r.geo_code, r.chain_id, r.stage_order"
    sql = f"SELECT {cols} FROM {source} WHERE {' AND '.join(clauses)} ORDER BY {order}"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(max(1, int(limit)))

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql, params).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["fx_high_open"] = bool(d["fx_high_open"])
            result.append(d)
        return result
    finally:
        conn.close()


def read_sqlite_records(db_path: Path, limit: int | None = None) -> list[LedgerRecord]:
    """Load LedgerRecord instances from SQLite without artificial truncation."""
    rows = query_sqlite(db_path, limit=limit)
    return [LedgerRecord.from_dict(r) for r in rows]
