"""SRC-EMBER: Live ingester for Ember Yearly Electricity Data (CC-BY-4.0)."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Collection

from ..models import LedgerRecord
from ..quality import compute_quality


def _opt_float(value: str | None) -> float | None:
    if value is None or value.strip() == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def ingest_ember_yearly(
    csv_path: Path,
    *,
    years: Collection[int] | None = (2020, 2021, 2022, 2023, 2024, 2025),
    include_regions: bool = False,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest Ember Yearly Electricity Data into secondary generation & final demand records."""
    raw_bytes = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()
    year_set = set(years) if years is not None else None

    records: list[LedgerRecord] = []
    seq = 0

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row_idx, row in enumerate(reader, start=2):
            area_type = (row.get("Area type") or "").strip()
            if area_type != "Country or economy" and not include_regions:
                continue
            iso3 = (row.get("ISO 3 code") or "").strip()
            area = (row.get("Area") or "").strip()
            if area_type == "Country or economy" and len(iso3) != 3:
                continue

            try:
                year = int(row["Year"])
            except (KeyError, ValueError):
                continue
            if year_set is not None and year not in year_set:
                continue

            src_name = (row.get("Electricity source") or "").strip()
            if src_name not in {"Total generation", "Demand"}:
                continue

            val = _opt_float(row.get("Generation (TWh)"))
            if val is None or val <= 0.0:
                continue

            seq += 1
            is_gen = src_name == "Total generation"
            stage = "secondary" if is_gen else "final"
            geo_code = iso3 if len(iso3) == 3 else area.upper().replace(" ", "_")
            geo_scheme = "ISO3166-1-a3" if len(iso3) == 3 else "custom"
            chain_prefix = "EMBER-GEN" if is_gen else "EMBER-DEM"
            chain_id = f"{chain_prefix}-{geo_code}-{year}"

            meta: dict = {"area": area, "electricity_source": src_name}
            for col_name, key in (
                ("Capacity (GW)", "capacity_gw"),
                ("Emissions (MtCO2e)", "emissions_mtco2e"),
                (
                    "Emissions intensity (gCO2e/kWh)",
                    "emissions_intensity_gco2e_per_kwh",
                ),
            ):
                parsed = _opt_float(row.get(col_name))
                if parsed is not None:
                    meta[key] = parsed

            rec = LedgerRecord(
                record_id=f"EMBER-{seq:05d}",
                chain_id=chain_id,
                stage=stage,
                geo_code=geo_code,
                geo_scheme=geo_scheme,
                sector_code="3510" if is_gen else "TOTAL",
                sector_scheme="ISIC4" if is_gen else "custom",
                end_use="power_generation" if is_gen else "other",
                period_start=f"{year}-01-01",
                period_end=f"{year}-12-31",
                stream_type="electricity",
                carrier="electricity",
                energy_basis="NA",
                device_type="power_plant" if is_gen else None,
                energy_value=val,
                energy_unit="TWh_e",
                boundary_type="national"
                if geo_scheme == "ISO3166-1-a3"
                else "regional_aggregate",
                boundary_note=(
                    "Ember national electricity generation at plant/grid output"
                    if is_gen
                    else "Ember total electricity demand (generation plus net imports; distinct chain from generation)"
                ),
                operating_basis="annual_average",
                exergy_method_id="electricity.work_equivalent.v1",
                fidelity_tier="F1",
                evidence_class="Reported",
                source_id="SRC-EMBER",
                source_record_ref=f"{csv_path.name}#row={row_idx}",
                source_value=val,
                source_unit="TWh",
                source_label=f"{area} | {src_name}",
                transform_params=json.dumps(meta, sort_keys=True),
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))

    return records
