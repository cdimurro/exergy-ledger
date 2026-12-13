"""SRC-IHEU: Live ingester for IndustryHeat-EU v1.0.0 (Zenodo 17414346, CC-BY-4.0)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import date
from pathlib import Path

from ..constants import CANONICAL_T0_C
from ..models import LedgerRecord
from ..quality import compute_quality
from ..vocab import load_vocab

_EU_ISO2_TO_ISO3: dict[str, str] = {
    "AT": "AUT",
    "BE": "BEL",
    "BG": "BGR",
    "CY": "CYP",
    "CZ": "CZE",
    "DE": "DEU",
    "DK": "DNK",
    "EE": "EST",
    "EL": "GRC",
    "ES": "ESP",
    "FI": "FIN",
    "FR": "FRA",
    "HR": "HRV",
    "HU": "HUN",
    "IE": "IRL",
    "IT": "ITA",
    "LT": "LTU",
    "LU": "LUX",
    "LV": "LVA",
    "MT": "MLT",
    "NL": "NLD",
    "PL": "POL",
    "PT": "PRT",
    "RO": "ROU",
    "SE": "SWE",
    "SI": "SVN",
    "SK": "SVK",
}

_DEMAND_SPECS: dict[str, dict] = {
    "Electricity Other": {
        "slug": "elec-other",
        "end_use": "mechanical_drive",
        "final": (
            "electricity",
            "electricity",
            "TWh_e",
            "electricity.work_equivalent.v1",
            "F1",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "mechanical",
            "mechanical_work",
            "TWh_m",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            "electric_motor",
            None,
            None,
            None,
        ),
    },
    "Electricity Thermal": {
        "slug": "elec-thermal",
        "end_use": "process_heat",
        "final": (
            "electricity",
            "electricity",
            "TWh_e",
            "electricity.work_equivalent.v1",
            "F1",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "heat",
            "heat_unspecified",
            "TWh_th",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            "electric_resistance",
            "not_stated",
            None,
            None,
        ),
    },
    "Non-electric process heat (<100 C)": {
        "slug": "heat-lt100c",
        "end_use": "process_heat",
        "final": (
            "fuel",
            "fuel_unspecified",
            "TWh",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "heat",
            "heat_unspecified",
            "TWh_th",
            "thermal.carnot.constant_temperature.v1",
            "F1",
            "Bounded",
            "boiler",
            "bin_bounds",
            CANONICAL_T0_C,
            100.0,
        ),
        "lower_bound_is_ambient": True,
    },
    "Non-electric process heat (100-400 C)": {
        "slug": "heat-100-400c",
        "end_use": "process_heat",
        "final": (
            "fuel",
            "fuel_unspecified",
            "TWh",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "heat",
            "heat_unspecified",
            "TWh_th",
            "thermal.carnot.constant_temperature.v1",
            "F1",
            "Bounded",
            "furnace_kiln",
            "bin_bounds",
            100.0,
            400.0,
        ),
    },
    "Non-electric process heat (400-1000 C)": {
        "slug": "heat-400-1000c",
        "end_use": "process_heat",
        "final": (
            "fuel",
            "fuel_unspecified",
            "TWh",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "heat",
            "heat_unspecified",
            "TWh_th",
            "thermal.carnot.constant_temperature.v1",
            "F1",
            "Bounded",
            "furnace_kiln",
            "bin_bounds",
            400.0,
            1000.0,
        ),
    },
    "Non-electric process heat (>1000 C)": {
        "slug": "heat-gt1000c",
        "end_use": "process_heat",
        "final": (
            "fuel",
            "fuel_unspecified",
            "TWh",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "heat",
            "heat_unspecified",
            "TWh_th",
            "thermal.carnot.constant_temperature.v1",
            "F1",
            "Bounded",
            "furnace_kiln",
            "bin_bounds",
            1000.0,
            None,
        ),
    },
    "Steam (non-electric boilers)": {
        "slug": "steam-boiler",
        "end_use": "process_heat",
        "final": (
            "fuel",
            "fuel_unspecified",
            "TWh",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            None,
            None,
            None,
            None,
        ),
        "useful": (
            "heat",
            "steam",
            "TWh_th",
            "not_computed.f0.v1",
            "F0",
            "Reported",
            "boiler",
            "not_stated",
            None,
            None,
        ),
    },
}


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def ingest_industry_heat_eu(
    zip_path: Path,
    *,
    sink_c: float = CANONICAL_T0_C,
    retrieved_date: str | None = None,
    include_eu27_aggregate: bool = True,
) -> list[LedgerRecord]:
    """Ingest IndustryHeat-EU v1.0.0 zip into canonical final + useful LedgerRecords."""
    raw_bytes = zip_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()
    crosswalk = load_vocab()["isic4_industry_heat_eu_crosswalk"]

    records: list[LedgerRecord] = []
    seq = 0

    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        for member in sorted(zf.namelist()):
            if not member.endswith(".csv"):
                continue
            if "industry_final_energy_consumption_" in member:
                stage = "final"
                code_raw = member.rsplit("_", 1)[-1].removesuffix(".csv")
            elif "industry_useful_energy_demand_" in member:
                stage = "useful"
                code_raw = member.rsplit("_", 1)[-1].removesuffix(".csv")
            else:
                continue

            if code_raw == "EU27":
                if not include_eu27_aggregate:
                    continue
                geo_code = "EU27"
                geo_scheme = "custom"
                boundary_type = "regional_aggregate"
            else:
                geo_code = _EU_ISO2_TO_ISO3.get(code_raw, code_raw)
                geo_scheme = "ISO3166-1-a3"
                boundary_type = "sector_aggregate"

            text = zf.read(member).decode("utf-8")
            reader = csv.DictReader(io.StringIO(text))
            for row_idx, row in enumerate(reader, start=2):
                demand_type = (row.get("energy_demand_type") or "").strip()
                spec = _DEMAND_SPECS.get(demand_type)
                if spec is None:
                    continue
                (
                    stream_type,
                    carrier,
                    energy_unit,
                    method_id,
                    tier,
                    ev_class,
                    device_type,
                    temp_basis,
                    t_min,
                    t_max,
                ) = spec[stage]

                for sector_col, val_str in row.items():
                    if (
                        sector_col == "energy_demand_type"
                        or sector_col not in crosswalk
                    ):
                        continue
                    try:
                        val = float(val_str)
                    except (TypeError, ValueError):
                        continue
                    if val <= 0.0:
                        continue

                    seq += 1
                    isic4 = crosswalk[sector_col]["isic4"]
                    sector_slug = _slugify(sector_col.replace("(TWh)", ""))
                    chain_id = f"IHEU-2021-{geo_code}-{sector_slug}-{spec['slug']}"

                    t_params: dict = {
                        "jrc_subsector": sector_col,
                        "demand_type": demand_type,
                    }
                    if spec.get("lower_bound_is_ambient") and stage == "useful":
                        t_params["lower_bound_is_ambient"] = True
                    if ev_class == "Bounded" and t_max is None:
                        t_params["open_upper"] = True

                    is_thermal_useful = stage == "useful" and stream_type == "heat"
                    tx_id = "iheu-bin-to-fx@0.2" if ev_class == "Bounded" else None

                    rec = LedgerRecord(
                        record_id=f"IHEU-{seq:05d}",
                        chain_id=chain_id,
                        stage=stage,
                        stream_id=f"{sector_slug}:{spec['slug']}",
                        geo_code=geo_code,
                        geo_scheme=geo_scheme,
                        sector_code=isic4,
                        sector_scheme="ISIC4",
                        end_use=spec["end_use"],
                        period_start="2021-01-01",
                        period_end="2021-12-31",
                        stream_type=stream_type,
                        carrier=carrier,
                        energy_basis="NA",
                        device_type=device_type,
                        energy_value=val,
                        energy_unit=energy_unit,
                        source_c_min=(
                            sink_c if spec.get("lower_bound_is_ambient") else t_min
                        )
                        if is_thermal_useful
                        else None,
                        source_c_max=t_max if is_thermal_useful else None,
                        sink_c=sink_c
                        if (ev_class == "Bounded" or stream_type == "heat")
                        else None,
                        temperature_basis=temp_basis,
                        boundary_type=boundary_type,
                        boundary_note=(
                            "EU27 aggregate (exclude when summing individual Member States)"
                            if geo_code == "EU27"
                            else None
                        ),
                        operating_basis="annual_average",
                        exergy_method_id=method_id,
                        fidelity_tier=tier,
                        evidence_class=ev_class,
                        source_id="SRC-IHEU",
                        source_record_ref=f"{member}#row={row_idx}&col={sector_col}",
                        source_value=val,
                        source_unit="TWh",
                        source_label=f"{sector_col} | {demand_type}",
                        transform_id=tx_id,
                        transform_params=json.dumps(t_params, sort_keys=True),
                        license="CC-BY-4.0",
                        redistributable="Y",
                        retrieved_date=ret_date,
                        source_sha256=sha256,
                        data_quality_flag="ok",
                    )
                    records.append(compute_quality(rec))

    return records
