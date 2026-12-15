"""CSV, JSONL, and Parquet serialization of LedgerRecords with scope columns."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Sequence

from ._scope import compute_record_scope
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
