"""SRC-EUROSTAT: Live ingester for Eurostat nrg_bal_c energy balances (CC-BY-4.0)."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Collection

from ..models import LedgerRecord
from ..quality import compute_quality

# Compact Eurostat 2-letter -> ISO3 map (EU27_2020 and XK handled as custom).
_ISO3_PAIRS = (
    "AL:ALB AT:AUT BA:BIH BE:BEL BG:BGR CY:CYP CZ:CZE DE:DEU DK:DNK EE:EST "
    "EL:GRC ES:ESP FI:FIN FR:FRA GE:GEO HR:HRV HU:HUN IE:IRL IS:ISL IT:ITA "
    "LT:LTU LU:LUX LV:LVA MD:MDA ME:MNE MK:MKD MT:MLT NL:NLD NO:NOR PL:POL "
    "PT:PRT RO:ROU RS:SRB SE:SWE SI:SVN SK:SVK TR:TUR UK:GBR"
)
EUROSTAT_GEO_TO_ISO3: dict[str, str] = dict(p.split(":") for p in _ISO3_PAIRS.split())

# nrg_bal -> (stage, sector_code, sector_scheme, end_use, label)
_NRG_BAL_SPEC: dict[str, tuple[str, str, str, str | None, str]] = {
    "GIC": ("primary", "TOTAL", "custom", None, "Gross inland consumption"),
    "NRG_E": ("secondary", "35", "ISIC4", "other", "Energy sector own use"),
    "FC_E": ("final", "TOTAL", "custom", "other", "Final energy consumption"),
    "FC_IND_E": ("final", "C", "ISIC4", "process_heat", "Final - industry"),
    "FC_OTH_HH_E": (
        "final",
        "RESIDENTIAL",
        "custom",
        "space_heating",
        "Final - households",
    ),
    "FC_OTH_CP_E": (
        "final",
        "COMMERCIAL",
        "custom",
        "space_heating",
        "Final - commercial",
    ),
    "FC_TRA_E": ("final", "H", "ISIC4", "transport", "Final - transport"),
}

_QQ = "qq-fuel-lookup@0.13.3"
_F0 = "not_computed.f0.v1"
_FUEL_M = "fuel.reference_factor.v1"

# siec -> (stream_type, carrier, basis, unit, method, tier, xform, temp_basis, label)
_SIEC_SPEC: dict[
    str, tuple[str, str, str, str, str, str, str | None, str | None, str]
] = {
    "E7000": (
        "electricity",
        "electricity",
        "NA",
        "ktoe_e",
        "electricity.work_equivalent.v1",
        "F1",
        None,
        None,
        "Electricity",
    ),
    "G3000": (
        "fuel",
        "natural_gas",
        "LHV",
        "ktoe_LHV_NG",
        _FUEL_M,
        "F1",
        _QQ,
        None,
        "Natural gas (LHV)",
    ),
    "C0000X0350-0370": (
        "fuel",
        "coal",
        "LHV",
        "ktoe_LHV_coal",
        _FUEL_M,
        "F1",
        _QQ,
        None,
        "Solid fossil fuels (LHV)",
    ),
    "O4000XBIO": (
        "fuel",
        "crude_oil",
        "LHV",
        "ktoe_LHV_crude",
        _FUEL_M,
        "F1",
        _QQ,
        None,
        "Oil & petroleum excl. biofuel (LHV)",
    ),
    "H8000": (
        "heat",
        "district_heat",
        "NA",
        "ktoe_th",
        _F0,
        "F0",
        None,
        "not_stated",
        "Derived heat",
    ),
    "RA000": (
        "fuel",
        "fuel_unspecified",
        "LHV",
        "ktoe",
        _F0,
        "F0",
        None,
        None,
        "Renewables & biofuels",
    ),
    "S2000": (
        "heat",
        "heat_unspecified",
        "NA",
        "ktoe_th",
        _F0,
        "F0",
        None,
        "not_stated",
        "Other products S2000",
    ),
}


def _map_geo(raw_geo: str) -> tuple[str, str, str]:
    if raw_geo == "EU27_2020":
        return "EU27", "custom", "regional_aggregate"
    if raw_geo == "XK":
        return "XKX", "custom", "national"
    iso3 = EUROSTAT_GEO_TO_ISO3.get(raw_geo)
    return (
        (iso3, "ISO3166-1-a3", "national") if iso3 else (raw_geo, "custom", "national")
    )


def _pos_float(value: str | None) -> float | None:
    if not value or not value.strip():
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if parsed > 0.0 else None


def ingest_eurostat_nrg_bal(
    csv_path: Path,
    *,
    years: Collection[int] | None = (2022, 2023, 2024),
    include_aggregates: bool = True,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest Eurostat nrg_bal_c CSV into validated LedgerRecord rows."""
    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()
    year_set = set(years) if years is not None else None
    records: list[LedgerRecord] = []
    seq = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            nrg_bal = (row.get("nrg_bal") or "").strip()
            siec = (row.get("siec") or "").strip()
            raw_geo = (row.get("geo") or "").strip()
            if nrg_bal not in _NRG_BAL_SPEC or siec not in _SIEC_SPEC:
                continue
            if raw_geo == "EU27_2020" and not include_aggregates:
                continue
            try:
                year = int((row.get("TIME_PERIOD") or "").strip())
            except ValueError:
                continue
            if year_set is not None and year not in year_set:
                continue
            val = _pos_float(row.get("OBS_VALUE"))
            if val is None:
                continue

            stage, sector, sec_scheme, end_use, bal_label = _NRG_BAL_SPEC[nrg_bal]
            stype, carrier, basis, unit, method, tier, xform, t_basis, s_label = (
                _SIEC_SPEC[siec]
            )
            geo_code, geo_scheme, btype = _map_geo(raw_geo)
            prim_eq = (
                "physical_energy_content"
                if stage == "primary" and stype != "fuel"
                else None
            )
            seq += 1
            meta = {"eurostat_geo": raw_geo, "nrg_bal": nrg_bal, "siec": siec}
            obs_flag = (row.get("OBS_FLAG") or "").strip()
            if obs_flag:
                meta["obs_flag"] = obs_flag

            rec = LedgerRecord(
                record_id=f"ESTAT-{seq:05d}",
                chain_id=f"ESTAT-{year}-{geo_code}-{nrg_bal}-{siec}",
                stage=stage,
                stream_id=siec,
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
                primary_equivalence_method=prim_eq,
                energy_value=val,
                energy_unit=unit,
                temperature_basis=t_basis,
                boundary_type=btype,
                boundary_note=f"Eurostat nrg_bal_c ({nrg_bal}) physical energy balance",
                operating_basis="annual_average",
                exergy_method_id=method,
                fidelity_tier=tier,
                evidence_class="Reported",
                source_id="SRC-EUROSTAT",
                source_record_ref=f"{csv_path.name}#row={row_idx}",
                source_value=val,
                source_unit="ktoe",
                source_label=f"{raw_geo} | {bal_label} | {s_label}",
                transform_id=xform,
                transform_params=json.dumps(meta, sort_keys=True),
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))
    return records
