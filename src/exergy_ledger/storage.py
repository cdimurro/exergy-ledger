"""Multi-format storage (SQLite with analytical views, Parquet, CSV, JSONL)."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping, Sequence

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


def write_csv(records: Sequence[LedgerRecord], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=RECORD_COLUMNS)
        writer.writeheader()
        for rec in records:
            writer.writerow(rec.to_dict())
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
    dicts = [r.to_dict() for r in records]
    fields = []
    for col in RECORD_COLUMNS:
        if col == "stage_order":
            dtype = pa.int32()
        elif col == "fx_high_open":
            dtype = pa.bool_()
        elif col in _SQL_REAL_COLS:
            dtype = pa.float64()
        else:
            dtype = pa.string()
        fields.append(pa.field(col, dtype))
    schema = pa.schema(fields)
    columns = {col: [d[col] for d in dicts] for col in RECORD_COLUMNS}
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
            chain_defs = ", ".join(
                f"{c} "
                + (
                    "TEXT PRIMARY KEY"
                    if c == "chain_id"
                    else (
                        "INTEGER"
                        if c.endswith("has_open_upper")
                        else (
                            "REAL"
                            if any(
                                k in c
                                for k in (
                                    "energy_mwh",
                                    "_fx",
                                    "exergy_mwh",
                                    "exergy_retained",
                                )
                            )
                            else "TEXT"
                        )
                    )
                )
                for c in chain_cols
            )
            cur.execute(f"CREATE TABLE chains ({chain_defs})")
            c_ph = ", ".join("?" for _ in chain_cols)
            cur.executemany(
                f"INSERT INTO chains ({', '.join(chain_cols)}) VALUES ({c_ph})",
                [
                    tuple(
                        (1 if row[c] else 0) if c.endswith("has_open_upper") else row[c]
                        for c in chain_cols
                    )
                    for row in chains
                ],
            )

        # Indexes for fast glocal queries
        for idx_col in (
            "chain_id",
            "geo_code",
            "sector_code",
            "stage",
            "source_id",
            "carrier",
            "data_quality_flag",
        ):
            cur.execute(f"CREATE INDEX idx_records_{idx_col} ON records ({idx_col})")

        # Analytical SQL views
        cur.execute(
            """
            CREATE VIEW v_public_release AS
            SELECT * FROM records
            WHERE redistributable = 'Y' AND data_quality_flag != 'example'
            """
        )
        cur.execute(
            """
            CREATE VIEW v_empirical_records AS
            SELECT * FROM v_public_release
            WHERE data_quality_flag != 'reference_calculation'
            """
        )
        cur.execute(
            """
            CREATE VIEW v_reference_chains AS
            SELECT * FROM v_public_release
            WHERE data_quality_flag = 'reference_calculation'
            """
        )
        cur.execute(
            """
            CREATE VIEW v_electrification_opportunities AS
            SELECT
                geo_code,
                sector_code,
                source_label,
                period_start,
                carrier,
                source_c,
                source_c_min,
                source_c_max,
                energy_mwh,
                fx,
                fx_low,
                fx_high,
                fx_high_open,
                accessible_exergy_mwh,
                accessible_exergy_mwh_low,
                accessible_exergy_mwh_high,
                notation,
                source_id
            FROM v_empirical_records
            WHERE stage = 'useful'
              AND stream_type = 'heat'
              AND (
                  (source_c IS NOT NULL AND source_c <= 400.0)
                  OR (source_c_max IS NOT NULL AND source_c_max <= 400.0)
              )
            ORDER BY energy_mwh DESC
            """
        )
        conn.commit()
    finally:
        conn.close()
    return path


def query_sqlite(
    db_path: Path,
    *,
    geo_code: str | None = None,
    sector_code: str | None = None,
    stage: str | None = None,
    carrier: str | None = None,
    source_id: str | None = None,
    evidence_class: str | None = None,
    include_reference: bool = True,
    max_temp_c: float | None = None,
    limit: int | None = 100,
) -> list[dict[str, Any]]:
    """Query records from the SQLite database with structured filters."""
    clauses = ["1=1"]
    params: list[Any] = []
    if geo_code:
        clauses.append("geo_code = ?")
        params.append(geo_code)
    if sector_code:
        clauses.append("sector_code = ?")
        params.append(sector_code)
    if stage:
        clauses.append("stage = ?")
        params.append(stage)
    if carrier:
        clauses.append("carrier = ?")
        params.append(carrier)
    if source_id:
        clauses.append("source_id = ?")
        params.append(source_id)
    if evidence_class:
        clauses.append("evidence_class = ?")
        params.append(evidence_class)
    if not include_reference:
        clauses.append("data_quality_flag != 'reference_calculation'")
    if max_temp_c is not None:
        clauses.append(
            "((source_c IS NOT NULL AND source_c <= ?) OR (source_c_max IS NOT NULL AND source_c_max <= ?))"
        )
        params.extend([max_temp_c, max_temp_c])

    sql = (
        f"SELECT {', '.join(RECORD_COLUMNS)} FROM records "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY geo_code, chain_id, stage_order"
    )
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
