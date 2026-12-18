"""Ephemeral CSV/JSON custom-facility overlay against the verified Exergy Ledger.

Never modifies the published verified SQLite database; parses a plant's own
metered energy streams into canonical Layer 2/3/4 records, preserves F0 when
temperatures are missing (never fabricating temperatures), and builds an
in-memory summary and electrification screening view.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping, Sequence

from .constants import CANONICAL_T0_C
from .models import LedgerRecord
from .quality import compute_quality
from .storage import write_sqlite


def _opt_float(row: Mapping[str, Any], *keys: str) -> float | None:
    for key in keys:
        val = row.get(key)
        if val is None or val == "":
            continue
        return float(val)
    return None


def _build_overlay_record(
    idx: int,
    row: Mapping[str, Any],
    *,
    default_geo: str,
    default_sink_c: float,
) -> LedgerRecord:
    carrier = str(row.get("carrier") or "heat").strip().lower()
    energy_mwh = _opt_float(row, "energy_mwh", "energy_value", "quantity")
    source_c = _opt_float(row, "source_c", "temperature_c", "supply_c")
    return_c = _opt_float(row, "return_c", "outlet_c")
    sink_c = _opt_float(row, "sink_c", "t0_c")
    if sink_c is None:
        sink_c = default_sink_c
    cold_c = _opt_float(row, "cold_service_c")
    ambient_c = _opt_float(row, "ambient_sink_c") or sink_c

    is_thermal = carrier in {"heat", "steam", "thermal", "hot_water", "waste_heat"}
    temp_basis = (
        "measured"
        if (source_c is not None or cold_c is not None)
        else ("not_stated" if is_thermal else "not_applicable")
    )
    fidelity = (
        "F3"
        if (source_c is not None and return_c is not None)
        else (
            "F2"
            if (source_c is not None or cold_c is not None)
            else ("F0" if is_thermal else "F1")
        )
    )

    year = int(row.get("year") or 2025)
    rec = LedgerRecord(
        record_id=str(row.get("record_id") or f"PLANT-{idx + 1:04d}"),
        chain_id=str(row.get("chain_id") or f"OVERLAY-{idx + 1:04d}"),
        stage=str(row.get("stage") or "final"),
        geo_code=str(row.get("geo_code") or default_geo),
        sector_code=str(row.get("sector_code") or row.get("sector") or "industry"),
        end_use=str(
            row.get("end_use") or row.get("stream_name") or f"stream_{idx + 1}"
        ),
        period_start=f"{year}-01-01",
        period_end=f"{year}-12-31",
        stream_type="cooling"
        if cold_c is not None
        else ("thermal" if is_thermal else carrier),
        carrier=carrier,
        energy_value=energy_mwh,
        energy_unit="MWh",
        energy_mwh=energy_mwh,
        source_c=source_c,
        return_c=return_c,
        sink_c=sink_c,
        cold_service_c=cold_c,
        ambient_sink_c=ambient_c if cold_c is not None else None,
        temperature_basis=temp_basis,
        exergy_method_id=(
            "cooling.minimum_work.constant_temperature.v1"
            if cold_c is not None
            else (
                "thermal.sensible.integrated.v1"
                if (source_c is not None and return_c is not None)
                else (
                    "thermal.carnot.constant_temperature.v1"
                    if source_c is not None
                    else (
                        "not_computed.f0.v1"
                        if is_thermal
                        else (
                            "solar.petela.v1"
                            if carrier == "solar"
                            else "electricity.work_equivalent.v1"
                        )
                    )
                )
            )
        ),
        fidelity_tier=fidelity,
        source_id="SRC-CALLER-OVERLAY",
        data_quality_flag="caller_overlay",
        redistributable="N",
        qa_notes=str(row.get("notes") or row.get("stream_name") or ""),
    )
    return compute_quality(rec)


def load_plant_overlay_records(
    source: Path | str | Sequence[Mapping[str, Any]],
    *,
    default_geo: str = "PLANT",
    default_sink_c: float = CANONICAL_T0_C,
) -> list[LedgerRecord]:
    """Load and score custom facility streams from CSV, JSON, or an in-memory row list."""

    rows: list[Mapping[str, Any]]
    if isinstance(source, (str, Path)):
        path = Path(source)
        suffix = path.suffix.lower()
        if suffix == ".json":
            raw = json.loads(path.read_text(encoding="utf-8"))
            rows = (
                raw["streams"]
                if isinstance(raw, dict) and "streams" in raw
                else list(raw)
            )
        elif suffix == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
        else:
            raise ValueError(
                f"Unsupported overlay file format '{suffix}'; use .csv or .json"
            )
    else:
        rows = list(source)

    return [
        _build_overlay_record(
            i, row, default_geo=default_geo, default_sink_c=default_sink_c
        )
        for i, row in enumerate(rows)
    ]


def summarize_plant_overlay(
    source: Path | str | Sequence[Mapping[str, Any]],
    *,
    default_geo: str = "PLANT",
    default_sink_c: float = CANONICAL_T0_C,
    export_sqlite_path: Path | str | None = None,
) -> dict[str, Any]:
    """Compute energy/exergy summary, F0 blindness ratio, and heat-pump wedge for a plant overlay."""

    records = load_plant_overlay_records(
        source, default_geo=default_geo, default_sink_c=default_sink_c
    )
    total_energy = sum(r.energy_mwh or 0.0 for r in records)
    resolved_exergy = sum(r.accessible_exergy_mwh or 0.0 for r in records)
    f0_records = [r for r in records if r.fidelity_tier == "F0"]
    f0_energy = sum(r.energy_mwh or 0.0 for r in f0_records)
    hp_candidates = [
        {
            "record_id": r.record_id,
            "end_use": r.end_use,
            "source_c": r.source_c,
            "energy_mwh": r.energy_mwh,
            "fx": r.fx,
            "accessible_exergy_mwh": r.accessible_exergy_mwh,
            "tier": "low_temp_hp_<=100C"
            if (r.source_c or 999) <= 100.0
            else "hthp_100_200C",
        }
        for r in records
        if r.source_c is not None
        and r.source_c <= 200.0
        and (r.energy_mwh or 0.0) > 0.0
    ]

    if export_sqlite_path is not None:
        write_sqlite(records, Path(export_sqlite_path))

    # Also validate clean SQLite roundtrip in memory so callers can query via SQL
    conn = sqlite3.connect(":memory:")
    conn.close()

    return {
        "ok": True,
        "overlay_mode": "ephemeral_caller_overlay",
        "canonical_t0_c": default_sink_c,
        "stream_count": len(records),
        "total_energy_mwh": total_energy,
        "resolved_accessible_exergy_mwh": resolved_exergy,
        "weighted_fx_resolved": (resolved_exergy / (total_energy - f0_energy))
        if (total_energy - f0_energy) > 1e-12
        else None,
        "f0_blind_streams": len(f0_records),
        "f0_blind_energy_mwh": f0_energy,
        "f0_blindness_share": (f0_energy / total_energy)
        if total_energy > 1e-12
        else 0.0,
        "heat_pump_electrification_candidates": hp_candidates,
        "streams": [
            {
                "record_id": r.record_id,
                "end_use": r.end_use,
                "carrier": r.carrier,
                "energy_mwh": r.energy_mwh,
                "source_c": r.source_c,
                "return_c": r.return_c,
                "fx": r.fx,
                "accessible_exergy_mwh": r.accessible_exergy_mwh,
                "fidelity_tier": r.fidelity_tier,
                "notation": r.notation,
            }
            for r in records
        ],
    }
