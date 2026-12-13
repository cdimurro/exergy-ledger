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


_US_FIPS_STATE: dict[int, str] = {
    1: "AL",
    2: "AK",
    4: "AZ",
    5: "AR",
    6: "CA",
    8: "CO",
    9: "CT",
    10: "DE",
    11: "DC",
    12: "FL",
    13: "GA",
    15: "HI",
    16: "ID",
    17: "IL",
    18: "IN",
    19: "IA",
    20: "KS",
    21: "KY",
    22: "LA",
    23: "ME",
    24: "MD",
    25: "MA",
    26: "MI",
    27: "MN",
    28: "MS",
    29: "MO",
    30: "MT",
    31: "NE",
    32: "NV",
    33: "NH",
    34: "NJ",
    35: "NM",
    36: "NY",
    37: "NC",
    38: "ND",
    39: "OH",
    40: "OK",
    41: "OR",
    42: "PA",
    44: "RI",
    45: "SC",
    46: "SD",
    47: "TN",
    48: "TX",
    49: "UT",
    50: "VT",
    51: "VA",
    53: "WA",
    54: "WV",
    55: "WI",
    56: "WY",
}

_NAICS3_LABELS: dict[str, str] = {
    "311": "Food Manufacturing",
    "312": "Beverage and Tobacco Product Manufacturing",
    "313": "Textile Mills",
    "314": "Textile Product Mills",
    "315": "Apparel Manufacturing",
    "316": "Leather and Allied Product Manufacturing",
    "321": "Wood Product Manufacturing",
    "322": "Paper Manufacturing",
    "323": "Printing and Related Support Activities",
    "324": "Petroleum and Coal Products Manufacturing",
    "325": "Chemical Manufacturing",
    "326": "Plastics and Rubber Products Manufacturing",
    "327": "Nonmetallic Mineral Product Manufacturing",
    "331": "Primary Metal Manufacturing",
    "332": "Fabricated Metal Product Manufacturing",
    "333": "Machinery Manufacturing",
    "334": "Computer and Electronic Product Manufacturing",
    "335": "Electrical Equipment, Appliance, and Component Manufacturing",
    "336": "Transportation Equipment Manufacturing",
    "337": "Furniture and Related Product Manufacturing",
    "339": "Miscellaneous Manufacturing",
}

# Canonical 5-band temperature partition aligned with electrification.py tiers.
_TEMP_BANDS: tuple[tuple[str, str, float | None, float | None, bool], ...] = (
    ("<100 C", "lt100c", None, 100.0, True),
    ("100-200 C", "100-200c", 100.0, 200.0, False),
    ("200-400 C", "200-400c", 200.0, 400.0, False),
    ("400-1000 C", "400-1000c", 400.0, 1000.0, False),
    (">1000 C", "gt1000c", 1000.0, None, False),
)


def _classify_temp_band(
    temp_c: float,
) -> tuple[str, str, float | None, float | None, bool]:
    if temp_c < 100.0:
        return _TEMP_BANDS[0]
    if temp_c < 200.0:
        return _TEMP_BANDS[1]
    if temp_c < 400.0:
        return _TEMP_BANDS[2]
    if temp_c <= 1000.0:
        return _TEMP_BANDS[3]
    return _TEMP_BANDS[4]


def ingest_nrel_thermal_archive(
    tar_gz_path: Path,
    *,
    sink_c: float = CANONICAL_T0_C,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest NREL 2014 US manufacturing thermal Parquet archive aggregated to state x NAICS-3 x temp band.

    Preserves NREL's combusted-fuel basis at stage='final' with Bounded Carnot thermal
    exergy bounds across 5 canonical process-temperature bands (<100, 100-200, 200-400,
    400-1000, >1000 C) for all 50 US states plus DC.
    """
    import io
    import tarfile
    from collections import defaultdict

    import pyarrow.parquet as pq

    raw_bytes = tar_gz_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()

    # Accumulate (state_abbr, naics3, band_label) -> stats
    totals: dict[tuple[str, str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
    by_end_use: dict[tuple[str, str, str], dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    by_fuel: dict[tuple[str, str, str], dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )

    with tarfile.open(tar_gz_path, "r:gz") as tf:
        for member in sorted(tf.getmembers(), key=lambda m: m.name):
            if not member.isfile() or not member.name.endswith(".parquet"):
                continue
            m = re.search(r"fipstate=(\d+)", member.name)
            if not m:
                continue
            state_abbr = _US_FIPS_STATE.get(int(m.group(1)))
            if not state_abbr:
                continue
            fobj = tf.extractfile(member)
            if fobj is None:
                continue
            tbl = pq.read_table(
                io.BytesIO(fobj.read()),
                columns=["naics", "End_use", "MECS_FT", "Temp_C", "MMBtu"],
            )
            naics_col = tbl.column("naics").to_pylist()
            eu_col = tbl.column("End_use").to_pylist()
            ft_col = tbl.column("MECS_FT").to_pylist()
            temp_col = tbl.column("Temp_C").to_pylist()
            mmbtu_col = tbl.column("MMBtu").to_pylist()
            for naics_val, eu_val, ft_val, temp_val, mmbtu_val in zip(
                naics_col, eu_col, ft_col, temp_col, mmbtu_col
            ):
                if mmbtu_val is None or mmbtu_val <= 0.0 or temp_val is None:
                    continue
                naics3 = str(naics_val).strip()[:3]
                if not naics3:
                    continue
                b_label = _classify_temp_band(float(temp_val))[0]
                key = (state_abbr, naics3, b_label)
                slot = totals[key]
                slot[0] += float(mmbtu_val)
                slot[1] += float(mmbtu_val) * float(temp_val)
                slot[2] += 1
                by_end_use[key][str(eu_val or "other")] += float(mmbtu_val)
                by_fuel[key][str(ft_val or "Other")] += float(mmbtu_val)

    band_lookup = {b[0]: b for b in _TEMP_BANDS}
    records: list[LedgerRecord] = []
    seq = 0
    for state_abbr, naics3, b_label in sorted(totals):
        mmbtu_sum, temp_weighted, row_cnt = totals[(state_abbr, naics3, b_label)]
        if mmbtu_sum <= 0.0:
            continue
        _, slug, t_lo_raw, t_hi, lower_is_amb = band_lookup[b_label]
        t_min = sink_c if lower_is_amb else t_lo_raw
        t_max = t_hi
        seq += 1
        naics_name = _NAICS3_LABELS.get(naics3, f"NAICS {naics3}")
        params: dict[str, object] = {
            "temp_band": b_label,
            "temp_weighted_mean_c": round(temp_weighted / mmbtu_sum, 2),
            "county_row_count": int(row_cnt),
            "energy_accounting_basis": "combusted_fuel_input_by_process_temp",
            "end_use_mmbtu": {
                k: round(v, 2)
                for k, v in sorted(by_end_use[(state_abbr, naics3, b_label)].items())
            },
            "fuel_type_mmbtu": {
                k: round(v, 2)
                for k, v in sorted(by_fuel[(state_abbr, naics3, b_label)].items())
            },
        }
        if lower_is_amb:
            params["lower_bound_is_ambient"] = True
        if t_max is None:
            params["open_upper"] = True

        rec = LedgerRecord(
            record_id=f"NREL-TH-{seq:05d}",
            chain_id=f"NREL-2014-US-{state_abbr}-NAICS{naics3}-{slug}",
            stage="final",
            stream_id=f"naics{naics3}:{slug}",
            geo_code=f"US-{state_abbr}",
            geo_scheme="ISO3166-2",
            sector_code=naics3,
            sector_scheme="NAICS",
            end_use="process_heat",
            period_start="2014-01-01",
            period_end="2014-12-31",
            stream_type="heat",
            carrier="heat_unspecified",
            energy_basis="NA",
            device_type="boiler"
            if b_label in {"<100 C", "100-200 C"}
            else "furnace_kiln",
            energy_value=mmbtu_sum,
            energy_unit="MMBtu_th",
            source_c_min=t_min,
            source_c_max=t_max,
            sink_c=sink_c,
            temperature_basis="bin_bounds",
            boundary_type="sector_aggregate",
            boundary_note=(
                "NREL 2014 US manufacturing fuel combustion by process temperature "
                "(McMillan 2019, DOI 10.7799/1570008); combusted fuel input basis "
                "aggregated to state x NAICS-3 x temperature band."
            ),
            operating_basis="modeled_by_source",
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            fidelity_tier="F1",
            evidence_class="Bounded",
            source_id="SRC-NREL-THERM",
            source_record_ref=f"{tar_gz_path.name}#state={state_abbr}&naics3={naics3}&band={slug}",
            source_value=mmbtu_sum,
            source_unit="MMBtu",
            source_label=f"US-{state_abbr} | {naics_name} (NAICS {naics3}) | {b_label}",
            transform_id="nrel-state-naics3-band@0.3",
            transform_params=json.dumps(params, sort_keys=True),
            license="DOE-NREL-Open-Data",
            redistributable="Y",
            retrieved_date=ret_date,
            source_sha256=sha256,
            data_quality_flag="source_estimate",
        )
        records.append(compute_quality(rec))
    return records
