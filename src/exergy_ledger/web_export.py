"""Export compact static JSON + Parquet bundle for the zero-install web explorer."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from .blindness import compute_blindness_index
from .constants import CANONICAL_T0_C, SPEC_VERSION
from .resolver import load_temperature_dictionary
from .storage import read_sqlite_records
from .vocab import load_sources

EXPLORER_RECORD_COLUMNS: tuple[str, ...] = (
    "record_id",
    "chain_id",
    "stage",
    "geo_code",
    "sector_code",
    "end_use",
    "stream_type",
    "carrier",
    "energy_mwh",
    "source_c",
    "source_c_min",
    "source_c_max",
    "return_c",
    "sink_c",
    "cold_service_c",
    "ambient_sink_c",
    "exergy_method_id",
    "fx",
    "fx_low",
    "fx_high",
    "fx_high_open",
    "accessible_exergy_mwh",
    "accessible_exergy_mwh_low",
    "accessible_exergy_mwh_high",
    "fidelity_tier",
    "evidence_class",
    "notation",
    "plain_gloss",
    "source_id",
    "license",
    "data_quality_flag",
)

_FACET_COLUMNS: tuple[str, ...] = (
    "geo_code",
    "sector_code",
    "stage",
    "fidelity_tier",
    "evidence_class",
    "source_id",
)


def _fetch_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    counts = {
        r["source_id"]: int(r["cnt"])
        for r in conn.execute(
            "SELECT source_id, COUNT(*) AS cnt FROM records GROUP BY source_id"
        ).fetchall()
    }
    db_sources = {
        r["source_id"]: dict(r)
        for r in conn.execute(
            "SELECT source_id, name, publisher, geography, vintage, license, "
            "redistributable, url, status FROM sources"
        ).fetchall()
    }
    registry = {e["source_id"]: e for e in load_sources()}
    items: list[dict[str, Any]] = []
    for sid in sorted(set(counts) | set(db_sources)):
        meta = db_sources.get(sid) or registry.get(sid) or {"source_id": sid}
        items.append(
            {
                "source_id": sid,
                "name": meta.get("name") or sid,
                "publisher": meta.get("publisher") or "",
                "geography": meta.get("geography") or "",
                "vintage": meta.get("vintage") or "",
                "license": meta.get("license") or "",
                "redistributable": meta.get("redistributable") or "N",
                "url": meta.get("url") or "",
                "record_count": counts.get(sid, 0),
            }
        )
    items.sort(key=lambda item: (-item["record_count"], item["source_id"]))
    return items


def _fetch_facets(conn: sqlite3.Connection) -> dict[str, list[str]]:
    facets: dict[str, list[str]] = {}
    for col in _FACET_COLUMNS:
        rows = conn.execute(
            f"SELECT DISTINCT {col} AS val FROM records "
            f"WHERE {col} IS NOT NULL AND {col} != '' ORDER BY {col}"
        ).fetchall()
        facets[col] = [str(r["val"]) for r in rows]
    return facets


def _fetch_summary_by_geo(
    conn: sqlite3.Connection, *, limit: int = 30
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT geo_code,
               SUM(COALESCE(energy_mwh, 0.0)) AS total_energy_mwh,
               SUM(COALESCE(accessible_exergy_mwh, accessible_exergy_mwh_low, 0.0)) AS known_exergy_low_mwh,
               SUM(COALESCE(accessible_exergy_mwh, accessible_exergy_mwh_high, accessible_exergy_mwh_low, 0.0)) AS known_exergy_high_mwh,
               SUM(CASE WHEN fidelity_tier = 'F0' THEN COALESCE(energy_mwh, 0.0) ELSE 0.0 END) AS f0_blind_energy_mwh,
               COUNT(*) AS record_count
        FROM records
        WHERE data_quality_flag != 'reference_calculation' AND geo_code IS NOT NULL AND geo_code != ''
        GROUP BY geo_code
        ORDER BY total_energy_mwh DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_reference_chains(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chains'"
    ).fetchone():
        return []
    rows = conn.execute(
        "SELECT * FROM chains WHERE source_id IN ('SRC-REF-PHYSICS', 'SRC-XAI4HEAT') ORDER BY source_id, chain_id"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        for k in list(d):
            if k.endswith("has_open_upper"):
                d[k] = bool(d[k])
        out.append(d)
    return out


def _fetch_opportunities(
    conn: sqlite3.Connection, *, limit: int = 150
) -> list[dict[str, Any]]:
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='view' AND name='v_electrification_opportunities'"
    ).fetchone():
        return []
    rows = conn.execute(
        """
        SELECT geo_code, sector_code, source_label, source_c, source_c_min, source_c_max,
               energy_mwh, fx, fx_low, fx_high, notation, source_id
        FROM v_electrification_opportunities
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_blindness_summary(db_path: Path) -> tuple[float, list[dict[str, Any]]]:
    records = read_sqlite_records(db_path)
    idx = compute_blindness_index(records)
    by_source = [
        {
            "source_id": s["source_id"],
            "stages": s.get("stages", []),
            "total_records": s["total_records"],
            "f0_record_count": s["f0_record_count"],
            "total_energy_twh": round(s["total_energy_mwh"] / 1e6, 2),
            "f0_blind_energy_twh": round(s["f0_blind_energy_mwh"] / 1e6, 2),
            "f0_share_pct": round(s["f0_share_pct"], 2),
        }
        for s in idx.get("by_source", [])
    ]
    return float(idx["blind_share_pct"]) / 100.0, by_source


def _fetch_eu_heat_headline(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT COUNT(*) AS streams,
               SUM(COALESCE(energy_mwh, 0.0)) AS total_mwh,
               SUM(CASE WHEN fidelity_tier = 'F0' THEN COALESCE(energy_mwh, 0.0) ELSE 0.0 END) AS f0_mwh,
               SUM(CASE WHEN COALESCE(source_c_max, source_c) <= 100.0 THEN COALESCE(energy_mwh, 0.0) ELSE 0.0 END) AS below_021_mwh,
               SUM(COALESCE(accessible_exergy_mwh_low, accessible_exergy_mwh, 0.0)) AS ex_low_mwh
        FROM records
        WHERE source_id = 'SRC-IHEU' AND geo_code = 'EU27' AND stage = 'useful' AND stream_type = 'heat'
        """
    ).fetchone()
    if not row or not row["streams"]:
        return None
    tot = float(row["total_mwh"] or 0.0)
    f0 = float(row["f0_mwh"] or 0.0)
    banded = max(0.0, tot - f0)
    b021 = float(row["below_021_mwh"] or 0.0)
    return {
        "geo_code": "EU27",
        "streams": int(row["streams"]),
        "total_useful_heat_twh": round(tot / 1e6, 2),
        "unspecified_f0_twh": round(f0 / 1e6, 2),
        "unspecified_f0_share_pct": round(100.0 * f0 / tot, 1) if tot > 0 else 0.0,
        "temperature_banded_twh": round(banded / 1e6, 2),
        "below_fx_0_21_twh": round(b021 / 1e6, 2),
        "below_fx_0_21_share_pct": round(100.0 * b021 / tot, 1) if tot > 0 else 0.0,
        "below_fx_0_21_share_of_banded_pct": round(100.0 * b021 / banded, 1)
        if banded > 0
        else 0.0,
        "min_accessible_exergy_twh": round(float(row["ex_low_mwh"] or 0.0) / 1e6, 2),
    }


def _fetch_prioritized_records(
    conn: sqlite3.Connection, *, max_table_rows: int
) -> list[dict[str, Any]]:
    cols_sql = ", ".join(EXPLORER_RECORD_COLUMNS)
    sql = f"""
        SELECT {cols_sql} FROM records
        ORDER BY
            CASE
                WHEN source_id = 'SRC-REF-PHYSICS' THEN 0
                WHEN fidelity_tier = 'F3' OR source_id = 'SRC-XAI4HEAT' THEN 1
                WHEN geo_code = 'EU27' THEN 2
                WHEN geo_code = 'USA' THEN 3
                WHEN evidence_class IN ('Bounded', 'Reported') AND fidelity_tier != 'F0' THEN 4
                ELSE 5
            END,
            COALESCE(energy_mwh, 0.0) DESC, record_id ASC
        LIMIT ?
    """
    rows = conn.execute(sql, (max(1, int(max_table_rows)),)).fetchall()
    return [{**dict(r), "fx_high_open": bool(r["fx_high_open"])} for r in rows]


def export_web_bundle(
    db_path: Path,
    web_dir: Path,
    *,
    parquet_path: Path | None = None,
    max_table_rows: int = 2500,
) -> dict[str, Any]:
    """Export static explorer_bundle.json (and optional Parquet copy) into web_dir/data."""
    data_dir = Path(web_dir) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    parquet_available = False
    if parquet_path is not None and Path(parquet_path).exists():
        dst = data_dir / "exergy_ledger.parquet"
        if Path(parquet_path).resolve() != dst.resolve():
            shutil.copy2(parquet_path, dst)
        parquet_available = True

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        total_records = int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        has_chains = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chains'"
        ).fetchone()
        total_chains = (
            int(conn.execute("SELECT COUNT(*) FROM chains").fetchone()[0])
            if has_chains
            else 0
        )
        f0_share, blindness_by_source = _fetch_blindness_summary(db_path)

        bundle: dict[str, Any] = {
            "meta": {
                "spec_version": SPEC_VERSION,
                "canonical_t0_c": CANONICAL_T0_C,
                "total_records": total_records,
                "total_chains": total_chains,
                "f0_blind_energy_share": f0_share,
                "sources": _fetch_sources(conn),
                "facets": _fetch_facets(conn),
                "parquet_available": parquet_available,
            },
            "verified_headlines": {
                "blindness_by_source": blindness_by_source,
                "eu_industrial_heat": _fetch_eu_heat_headline(conn),
            },
            "temperature_dictionary": load_temperature_dictionary(),
            "summary_by_geo": _fetch_summary_by_geo(conn),
            "reference_chains": _fetch_reference_chains(conn),
            "opportunities": _fetch_opportunities(conn),
            "records": _fetch_prioritized_records(conn, max_table_rows=max_table_rows),
        }
    finally:
        conn.close()

    (data_dir / "explorer_bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    return bundle
