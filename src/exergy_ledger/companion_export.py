"""Public companion snapshot exporter for the zero-build web explorer.

Every row in the snapshot must already be cleared for public release:
redistributable, not an example row, and never a synthetic SYMB- reference.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .companion_models import SPEC_VERSION
from .companion_storage import COMPANION_TABLES, query_companion_table
from .ingesters.companion_itac import ingest_itac_projects, ingest_itac_tariffs
from .ingesters.hplib_heat_pumps import (
    build_reference_companion_records,
    ingest_hplib_csv,
)

SNAPSHOT_JSON = "companion_snapshot.json"
SNAPSHOT_JS = "companion_snapshot.js"
JS_ASSIGNMENT = "window.EXERGY_FACTOR_COMPANION_SNAPSHOT = "
SYNTHETIC_ID_PREFIX = "SYMB-"
ITAC_WORKBOOK = "doe_itac_database.zip"
HPLIB_CSV = "hplib_database.csv"
EXAMPLE_FLAG = "example"
TAB_KEYS = ("prices", "services", "equipment", "projects", "available_heat")
FACET_KEYS = ("geo_code", "carrier", "source_id", "measure_category")
_ROW_ID_KEYS = (
    "id asset_id record_id chain_id price_id service_id equipment_id project_id"
).split()
_TABLE_KEYS = {
    "price_snapshots": "prices",
    "service_benchmarks": "services",
    "equipment_points": "equipment",
    "project_costs": "projects",
}
_HEAT_COLUMNS = (
    "record_id chain_id stage geo_code sector_code carrier source_label energy_mwh "
    "source_c source_c_min source_c_max fx fx_low fx_high fx_high_open notation "
    "source_id license redistributable data_quality_flag"
).split()


def _value(item: Any, key: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(key)
    return getattr(item, key, None)


def _row(item: Any) -> dict[str, Any]:
    return dict(item) if isinstance(item, Mapping) else dict(item.to_row())


def _id_of(item: Any) -> str:
    return next((str(_value(item, k)) for k in _ROW_ID_KEYS if _value(item, k)), "")


def _sort_key(item: Any) -> tuple[str, str, str]:
    geo, carrier = _value(item, "geo_code"), _value(item, "carrier")
    return (str(geo or ""), str(carrier or ""), _id_of(item))


def _recency(item: Any) -> tuple[int, str, str, str, str]:
    fy = _value(item, "fy")
    year = int(fy) if isinstance(fy, (int, float)) else 0
    start = str(_value(item, "effective_start") or "")
    return (year, start, *_sort_key(item))


def _is_synthetic(item: Any) -> bool:
    ids = (str(_value(item, k) or "").upper() for k in _ROW_ID_KEYS)
    return any(ident.startswith(SYNTHETIC_ID_PREFIX) for ident in ids)


def _flags(item: Any) -> tuple[bool, bool]:
    """(public, illustrative); an example row is never public."""
    cleared = str(_value(item, "redistributable") or "") == "Y"
    example = str(_value(item, "data_quality_flag") or "") == EXAMPLE_FLAG
    return (cleared and not example, cleared and example)


def _select(
    items: Iterable[Any], limit: int, *, illustrative: bool = False
) -> list[dict[str, Any]]:
    index = 1 if illustrative else 0
    kept = [
        _row(item) for item in items if not _is_synthetic(item) and _flags(item)[index]
    ]
    kept.sort(key=_sort_key)
    return kept[:limit]


def _generated_at() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "")
    when = datetime.fromtimestamp(int(epoch), timezone.utc) if epoch.isdigit() else None
    when = when or datetime.now(timezone.utc)
    return when.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _facets(tabs: Mapping[str, list[dict[str, Any]]]) -> dict[str, list[str]]:
    return {
        key: sorted(
            {
                str(row.get(key) or "").strip()
                for rows in tabs.values()
                for row in rows
                if str(row.get(key) or "").strip()
            }
        )
        for key in FACET_KEYS
    }


def build_companion_snapshot(
    *,
    prices: Iterable[Any] = (),
    services: Iterable[Any] = (),
    equipment: Iterable[Any] = (),
    projects: Iterable[Any] = (),
    available_heat: Iterable[Any] = (),
    max_rows_per_tab: int = 300,
) -> dict[str, Any]:
    """Filter companion rows to the public release set and describe the result."""
    limit = max(0, int(max_rows_per_tab))
    examples = _select(services, limit, illustrative=True)
    tabs = {
        key: _select(rows, limit)
        for key, rows in (
            ("prices", prices),
            ("services", services),
            ("equipment", equipment),
            ("projects", projects),
            ("available_heat", available_heat),
        )
    }
    counts = {key: len(rows) for key, rows in tabs.items()}
    counts["illustrative_examples"] = len(examples)
    return {
        "meta": {
            "spec_version": SPEC_VERSION,
            "generated_at": _generated_at(),
            "counts": counts,
            "facets": _facets(tabs),
        },
        "prices": tabs["prices"],
        "services": tabs["services"],
        "illustrative_examples": examples,
        "equipment": tabs["equipment"],
        "projects": tabs["projects"],
        "available_heat": tabs["available_heat"],
    }


def _balanced(rows: Iterable[Any], limit: int) -> list[Any]:
    """Round-robin across places, newest fiscal year first, then truncate.

    The workbook is ordered by plant, so a plain first-N slice would publish
    only a couple of states; balancing keeps every represented state in view.
    """
    buckets: dict[str, list[Any]] = {}
    for row in rows:
        buckets.setdefault(str(_value(row, "geo_code") or "USA"), []).append(row)
    queues = [
        sorted(buckets[geo], key=_recency, reverse=True) for geo in sorted(buckets)
    ]
    out: list[Any] = []
    while queues and len(out) < limit:
        batch = [queue.pop(0) for queue in queues if queue][: limit - len(out)]
        if not batch:
            break
        out.extend(batch)
    return out


def _payload_from_raw_dir(raw_dir: Path | None, limit: int) -> dict[str, list[Any]]:
    reference = build_reference_companion_records()
    payload: dict[str, list[Any]] = {key: [] for key in TAB_KEYS}
    payload["services"] = reference["services"]
    payload["equipment"] = reference["equipment"]
    if raw_dir is None:
        return payload
    workbook = raw_dir / ITAC_WORKBOOK
    if workbook.exists():
        pool = max(limit * 20, 1000)
        payload["prices"] = _balanced(ingest_itac_tariffs(workbook, limit=pool), limit)
        payload["projects"] = _balanced(
            ingest_itac_projects(workbook, limit=pool), limit
        )
    corpus = raw_dir / HPLIB_CSV
    if corpus.exists():
        # KEYMARK-derived rows default to non-redistributable, so the release
        # gate drops every one of them from the public snapshot.
        payload["equipment"] = [*payload["equipment"], *ingest_hplib_csv(corpus)]
    return payload


def _available_heat(db_path: Path, limit: int) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(records)").fetchall()}
        if not columns:
            return []
        wanted = ", ".join(c for c in _HEAT_COLUMNS if c in columns)
        clauses = ["stream_type = 'heat'"] if "stream_type" in columns else ["1=1"]
        if "redistributable" in columns:
            clauses.append("redistributable = 'Y'")
        if "data_quality_flag" in columns:
            clauses.append("data_quality_flag != 'example'")
        order_parts: list[str] = []
        if "source_c" in columns and "source_c_min" in columns:
            order_parts.append(
                "CASE WHEN source_c IS NOT NULL OR source_c_min IS NOT NULL THEN 0 ELSE 1 END"
            )
        if "energy_mwh" in columns:
            order_parts.append("COALESCE(energy_mwh, 0) DESC")
        order_parts.append("record_id")
        sql = (
            f"SELECT {wanted} FROM records WHERE {' AND '.join(clauses)} "
            f"ORDER BY {', '.join(order_parts)} LIMIT ?"
        )
        return [dict(r) for r in conn.execute(sql, (max(1, limit),)).fetchall()]
    finally:
        conn.close()


def _db_has_companion(db_path: Path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        names = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        return bool(names & set(COMPANION_TABLES))
    finally:
        conn.close()


def _payload_from_db(db_path: Path, limit: int) -> dict[str, list[Any]]:
    payload: dict[str, list[Any]] = {key: [] for key in TAB_KEYS}
    for table, key in _TABLE_KEYS.items():
        if table in COMPANION_TABLES:
            payload[key] = query_companion_table(
                db_path, table, public_only=False, limit=None
            )
    payload["available_heat"] = _available_heat(db_path, limit)
    return payload


def _write_snapshot(web_dir: Path, snapshot: Mapping[str, Any]) -> None:
    data_dir = web_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    (data_dir / SNAPSHOT_JSON).write_text(payload, encoding="utf-8")
    script = f"{JS_ASSIGNMENT}{payload};\n"
    (data_dir / SNAPSHOT_JS).write_text(script, encoding="utf-8")


def export_companion_bundle(
    web_dir: Path,
    *,
    raw_dir: Path | None = None,
    db_path: Path | None = None,
    max_rows_per_tab: int = 300,
) -> dict[str, Any]:
    """Write companion_snapshot.json/.js into web_dir/data and return the snapshot."""
    limit = max(0, int(max_rows_per_tab))
    db = Path(db_path) if db_path is not None else None
    if db is not None and _db_has_companion(db):
        payload = _payload_from_db(db, limit)
    else:
        payload = _payload_from_raw_dir(
            Path(raw_dir) if raw_dir is not None else None, limit
        )
        if db is not None and db.exists():
            payload["available_heat"] = _available_heat(db, limit)
    snapshot = build_companion_snapshot(max_rows_per_tab=limit, **payload)
    _write_snapshot(Path(web_dir), snapshot)
    return snapshot
