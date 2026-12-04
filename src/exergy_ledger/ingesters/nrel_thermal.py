"""SRC-NREL-THERM: Local-file ingester for NREL 2014 US Manufacturing Thermal Energy Use."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import date
from pathlib import Path

from ..constants import CANONICAL_T0_C
from ..models import LedgerRecord
from ..quality import compute_quality


def _parse_temp_band(
    label: str, sink_c: float
) -> tuple[float | None, float | None, bool]:
    """Parse NREL temperature band strings like '<100', '100-250', '>1000'."""
    s = label.strip().replace("°C", "").replace("C", "").strip()
    if m := re.match(r"^<\s*(\d+(?:\.\d+)?)$", s):
        return sink_c, float(m.group(1)), True
    if m := re.match(r"^>\s*(\d+(?:\.\d+)?)$", s):
        return float(m.group(1)), None, False
    if m := re.match(r"^(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)$", s):
        return float(m.group(1)), float(m.group(2)), False
    return None, None, False


def ingest_nrel_thermal_csv(
    csv_path: Path,
    *,
    sink_c: float = CANONICAL_T0_C,
    stage: str = "useful",
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest NREL 2014 county/NAICS manufacturing thermal CSV into Bounded LedgerRecords."""
    raw_bytes = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()

    records: list[LedgerRecord] = []
    seq = 0
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            fips = (
                row.get("COUNTY_FIPS")
                or row.get("fips")
                or row.get("county_fips")
                or ""
            ).strip()
            naics = (row.get("naics") or row.get("NAICS") or "").strip()
            temp_str = (row.get("Temp_C") or row.get("temp_band") or "").strip()
            end_use_raw = (
                row.get("End_use") or row.get("end_use") or "process_heat"
            ).strip()
            unit_raw = (row.get("unit") or row.get("Unit") or "TBtu").strip()
            val_raw = (
                row.get("energy")
                or row.get("Energy")
                or row.get("TBtu")
                or row.get("MMBtu")
            )
            try:
                val = float(val_raw)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            if not fips or not naics or val <= 0.0:
                continue

            t_min, t_max, lower_is_amb = _parse_temp_band(temp_str, sink_c)
            seq += 1
            is_bounded = t_min is not None
            params: dict = {"temp_band": temp_str, "nrel_end_use": end_use_raw}
            if lower_is_amb:
                params["lower_bound_is_ambient"] = True
            if is_bounded and t_max is None:
                params["open_upper"] = True

            rec = LedgerRecord(
                record_id=f"NREL-TH-{seq:06d}",
                chain_id=f"NREL-2014-{fips}-{naics}-{seq:06d}",
                stage=stage,
                geo_code=fips.zfill(5),
                geo_scheme="FIPS",
                sector_code=naics,
                sector_scheme="NAICS",
                end_use="process_heat",
                period_start="2014-01-01",
                period_end="2014-12-31",
                stream_type="heat",
                carrier="heat_unspecified",
                energy_basis="NA",
                device_type="boiler"
                if "boiler" in end_use_raw.lower()
                else "furnace_kiln",
                energy_value=val,
                energy_unit=f"{unit_raw}_th",
                source_c_min=t_min,
                source_c_max=t_max,
                sink_c=sink_c if is_bounded else None,
                temperature_basis="bin_bounds" if is_bounded else "not_stated",
                boundary_type="sector_aggregate",
                operating_basis="annual_average",
                exergy_method_id=(
                    "thermal.carnot.constant_temperature.v1"
                    if is_bounded
                    else "not_computed.f0.v1"
                ),
                fidelity_tier="F1" if is_bounded else "F0",
                evidence_class="Bounded" if is_bounded else "Reported",
                source_id="SRC-NREL-THERM",
                source_record_ref=f"{csv_path.name}#row={row_idx}",
                source_value=val,
                source_unit=unit_raw,
                source_label=f"NAICS {naics} | {end_use_raw} | {temp_str}",
                transform_id="nrel-bin-to-fx@0.2" if is_bounded else None,
                transform_params=json.dumps(params, sort_keys=True),
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))
    return records
