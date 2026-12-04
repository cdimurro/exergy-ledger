"""SRC-EIA-SEDS: Live ingester for US EIA State Energy Data System (50 states + DC + US)."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Collection

from ..models import LedgerRecord
from ..quality import compute_quality

_ELEC_M = "electricity.work_equivalent.v1"
_FUEL_M = "fuel.reference_factor.v1"
_F0_M = "not_computed.f0.v1"
_QQ = "qq-fuel-lookup@0.13.3"

# MSN -> (sector, sec_scheme, end_use, stype, carrier, basis, unit, method, tier, xform, label)
_SEDS_MSN_SPEC: dict[
    str, tuple[str, str, str, str, str, str, str, str, str, str | None, str]
] = {
    "ESICB": (
        "31-33",
        "NAICS",
        "other",
        "electricity",
        "electricity",
        "NA",
        "MMBtu_e",
        _ELEC_M,
        "F1",
        None,
        "Electricity (Industrial)",
    ),
    "ESCCB": (
        "COMMERCIAL",
        "custom",
        "other",
        "electricity",
        "electricity",
        "NA",
        "MMBtu_e",
        _ELEC_M,
        "F1",
        None,
        "Electricity (Commercial)",
    ),
    "ESRCB": (
        "RESIDENTIAL",
        "custom",
        "other",
        "electricity",
        "electricity",
        "NA",
        "MMBtu_e",
        _ELEC_M,
        "F1",
        None,
        "Electricity (Residential)",
    ),
    "NGICB": (
        "31-33",
        "NAICS",
        "process_heat",
        "fuel",
        "natural_gas",
        "HHV",
        "MMBtu_HHV_NG",
        _FUEL_M,
        "F1",
        _QQ,
        "Natural Gas (Industrial, HHV)",
    ),
    "NGCCB": (
        "COMMERCIAL",
        "custom",
        "space_heating",
        "fuel",
        "natural_gas",
        "HHV",
        "MMBtu_HHV_NG",
        _FUEL_M,
        "F1",
        _QQ,
        "Natural Gas (Commercial, HHV)",
    ),
    "NGRCB": (
        "RESIDENTIAL",
        "custom",
        "space_heating",
        "fuel",
        "natural_gas",
        "HHV",
        "MMBtu_HHV_NG",
        _FUEL_M,
        "F1",
        _QQ,
        "Natural Gas (Residential, HHV)",
    ),
    "CLICB": (
        "31-33",
        "NAICS",
        "process_heat",
        "fuel",
        "fuel_unspecified",
        "HHV",
        "MMBtu",
        _F0_M,
        "F0",
        None,
        "Coal (Industrial, HHV)",
    ),
    "DFICB": (
        "31-33",
        "NAICS",
        "process_heat",
        "fuel",
        "fuel_unspecified",
        "HHV",
        "MMBtu",
        _F0_M,
        "F0",
        None,
        "Distillate Fuel Oil (Industrial, HHV)",
    ),
}


def _pos_float(value: str | None) -> float | None:
    if not value or not value.strip():
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) and parsed > 0.0 else None


def ingest_eia_seds(
    csv_path: Path,
    *,
    years: Collection[int] | None = (2022, 2023, 2024),
    include_national: bool = True,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest US EIA SEDS Btu consumption CSV into state/national LedgerRecords."""
    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()
    year_list = sorted(years) if years is not None else [2022, 2023, 2024]
    records: list[LedgerRecord] = []
    seq = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            msn = (row.get("MSN") or "").strip()
            if msn not in _SEDS_MSN_SPEC:
                continue
            state = (row.get("State") or "").strip().upper()
            if not state or (state == "US" and not include_national):
                continue

            geo_code, geo_scheme, btype = (
                ("USA", "ISO3166-1-a3", "national")
                if state == "US"
                else (f"US-{state}", "ISO3166-2", "subnational")
            )
            (
                sector,
                sec_scheme,
                end_use,
                stype,
                carrier,
                basis,
                unit,
                method,
                tier,
                xform,
                label,
            ) = _SEDS_MSN_SPEC[msn]

            for year in year_list:
                val_bbtu = _pos_float(row.get(str(year)))
                if val_bbtu is None:
                    continue
                val_mmbtu = val_bbtu * 1000.0
                seq += 1
                meta = {
                    "data_status": (row.get("Data_Status") or "").strip(),
                    "msn": msn,
                    "raw_unit": "Billion Btu",
                    "raw_value_bbtu": val_bbtu,
                    "state": state,
                }
                rec = LedgerRecord(
                    record_id=f"SEDS-{seq:05d}",
                    chain_id=f"SEDS-{year}-{geo_code}-{msn}",
                    stage="final",
                    stream_id=msn,
                    geo_code=geo_code,
                    geo_scheme=geo_scheme,
                    sector_code=sector,
                    sector_scheme=sec_scheme,
                    end_use=end_use,
                    period_start=f"{year}-01-01",
                    period_end=f"{year}-12-31",
                    stream_type=stype,
                    carrier=carrier,
                    energy_basis=basis,
                    energy_value=val_mmbtu,
                    energy_unit=unit,
                    boundary_type=btype,
                    boundary_note=f"US EIA SEDS {msn} end-use consumption ({geo_code})",
                    operating_basis="annual_average",
                    exergy_method_id=method,
                    fidelity_tier=tier,
                    evidence_class="Reported",
                    source_id="SRC-EIA-SEDS",
                    source_record_ref=f"{csv_path.name}#row={row_idx}:col={year}",
                    source_value=val_mmbtu,
                    source_unit="MMBtu",
                    source_label=label,
                    transform_id=xform,
                    transform_params=json.dumps(meta, sort_keys=True),
                    license="US-Gov-Public-Domain",
                    redistributable="Y",
                    retrieved_date=ret_date,
                    source_sha256=sha256,
                    data_quality_flag="ok",
                )
                records.append(compute_quality(rec))
    return records
