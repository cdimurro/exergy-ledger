"""Heat-pump performance maps: FZJ hplib (KEYMARK-derived) and reference equipment."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

from ..companion_models import EquipmentPointRecord, ServiceBenchmarkRecord

HPLIB_SOURCE_ID = "SRC-FZJ-HPLIB"
REFERENCE_SOURCE_ID = "SRC-REF-PHYSICS"
KEYMARK_LICENSE = "License-Unverified-KEYMARK"
REFERENCE_LICENSE = "CC0-1.0"

_MAP_FIELDS = {"Outdoor Air/Water": "air_to_water", "Brine/Water": "brine_to_water"}


def _num(value: Any) -> float | None:
    """Parse a hplib cell, tolerating comma decimals and unit suffixes."""
    token = str(value or "").strip().split(" ")[0]
    if "," in token:
        token = (
            token.replace(".", "").replace(",", ".")
            if "." in token
            else token.replace(",", ".")
        )
    try:
        parsed = float(token)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _regression(row: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key in ("p1_COP", "p2_COP", "p3_COP", "p4_COP"):
        value = _num(row.get(key))
        if value is not None:
            out[key] = value
    return out


def _slug(text: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in text).split()).lower()


def ingest_hplib_csv(
    csv_path: Path,
    *,
    redistributable: str = "N",
    max_rows: int = 2000,
) -> list[EquipmentPointRecord]:
    """Parse the FZJ hplib KEYMARK database into equipment map records.

    KEYMARK-derived values default to non-redistributable: the caller must
    explicitly pass a verified license before any of these rows may be exported.
    """
    path = Path(csv_path)
    out: list[EquipmentPointRecord] = []
    with path.open("r", newline="", encoding="utf-8-sig", errors="replace") as fh:
        # The published corpus is comma-delimited while some exports use
        # semicolons, and comma decimals appear inside quoted fields, so the
        # delimiter is sniffed from the header line rather than assumed.
        sample = fh.readline()
        fh.seek(0)
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
        for row_idx, row in enumerate(csv.DictReader(fh, delimiter=delimiter), start=2):
            if len(out) >= max_rows:
                break
            manufacturer = str(row.get("Manufacturer") or "").strip()
            model = str(row.get("Model") or "").strip()
            if not model:
                continue
            regression = _regression(row)
            equipment_type = _MAP_FIELDS.get(
                str(row.get("Type") or "").strip(), "heat_pump"
            )
            out.append(
                EquipmentPointRecord(
                    equipment_id=f"HPLIB-{row_idx:05d}-{_slug(f'{manufacturer} {model}')}"[
                        :120
                    ],
                    manufacturer=manufacturer or None,
                    model=model,
                    equipment_type=equipment_type,
                    refrigerant=str(row.get("Refrigerant") or "").strip() or None,
                    max_supply_c=_num(row.get("Max. water heating temperature [°C]")),
                    rated_thermal_kw=_num(row.get("Rated Power low T [kW]")),
                    cop=_num(row.get("COP_ref")),
                    scop=_num(row.get("SCOP")),
                    regression_json=json.dumps(regression, sort_keys=True)
                    if regression
                    else None,
                    evidence_class="Reported",
                    source_id=HPLIB_SOURCE_ID,
                    source_record_ref=f"{path.name}#row={row_idx}",
                    license=KEYMARK_LICENSE
                    if redistributable != "Y"
                    else "Verified-Keymark-License",
                    redistributable=redistributable,
                    data_quality_flag="ok" if regression else "no_regression",
                )
            )
    return out


def evaluate_hplib_cop(
    record: EquipmentPointRecord,
    source_c: float,
    sink_c: float,
) -> dict[str, Any]:
    """Evaluate the COP map at one operating point, refusing extrapolation.

    The hplib fit is ``COP = p1*T_in + p2*T_out + p3 + p4*T_amb`` (outdoor air
    temperature). Without a declared ambient air temperature the air term is
    evaluated at 0 C and reported as such, never silently assumed.
    """
    result: dict[str, Any] = {
        "equipment_id": record.equipment_id,
        "source_c": source_c,
        "sink_c": sink_c,
        "cop": None,
        "status": "ok",
    }
    params = json.loads(record.regression_json or "{}")
    if not all(k in params for k in ("p1_COP", "p2_COP", "p3_COP")):
        result["status"] = "no_regression"
        return result
    if record.max_supply_c is not None and sink_c > record.max_supply_c:
        result["status"] = "out_of_domain"
        result["reason"] = (
            f"sink_c {sink_c} C exceeds max_supply_c {record.max_supply_c} C"
        )
        return result
    if sink_c <= source_c:
        result["status"] = "out_of_domain"
        result["reason"] = "sink_c must exceed source_c for heating COP"
        return result
    t_amb = 0.0
    cop = (
        params["p1_COP"] * source_c
        + params["p2_COP"] * sink_c
        + params["p3_COP"]
        + params.get("p4_COP", 0.0) * t_amb
    )
    result["ambient_c"] = t_amb
    if not math.isfinite(cop) or cop <= 0.0:
        result["status"] = "out_of_domain"
        result["reason"] = f"fitted COP {cop:.4f} is not a heating performance"
        return result
    result["cop"] = cop
    return result


def _equipment(
    equipment_id: str,
    label: str,
    equipment_type: str,
    max_supply_c: float,
    rated_kw: float,
    points: tuple[tuple[float, float, float], ...],
) -> list[EquipmentPointRecord]:
    return [
        EquipmentPointRecord(
            equipment_id=f"{equipment_id}-{int(source_c)}_{int(sink_c)}",
            manufacturer="Exergy Lab reference map",
            model=label,
            equipment_type=equipment_type,
            max_supply_c=max_supply_c,
            rated_thermal_kw=rated_kw,
            source_c=source_c,
            sink_c=sink_c,
            cop=cop,
            evidence_class="Derived",
            source_id=REFERENCE_SOURCE_ID,
            source_record_ref=f"reference_map:{equipment_id}",
            license=REFERENCE_LICENSE,
            redistributable="Y",
            data_quality_flag="reference_calculation",
        )
        for source_c, sink_c, cop in points
    ]


def _service(
    service_id: str,
    label: str,
    inlet_c: float,
    outlet_c: float,
    input_price: float,
    cop: float,
    quality: str,
    production_unit: str,
    mwh_per_unit: float,
) -> ServiceBenchmarkRecord:
    delivered = input_price / cop
    return ServiceBenchmarkRecord(
        service_id=service_id,
        job_label=label,
        inlet_c=inlet_c,
        outlet_c=outlet_c,
        operating_hours=4000.0,
        carrier="heat",
        cop=cop,
        input_price_mwh=input_price,
        delivered_cost_per_mwh=delivered,
        production_unit=production_unit,
        service_cost_per_unit=delivered * mwh_per_unit,
        scope="energy_only",
        source_id=REFERENCE_SOURCE_ID,
        evidence_class="Derived",
        license=REFERENCE_LICENSE,
        redistributable="Y",
        data_quality_flag=quality,
    )


def build_reference_companion_records() -> dict[str, list[Any]]:
    """Deterministic reference equipment maps and labeled service benchmarks.

    The maps are illustrative performance shapes for method testing, not
    manufacturer claims; Case A/B/C services reuse documented example inputs.
    """
    equipment: list[EquipmentPointRecord] = []
    for spec in _REFERENCE_MAPS:
        equipment += _equipment(*spec)
    services = [_service(*spec) for spec in _REFERENCE_SERVICES]
    return {"equipment": equipment, "services": services}


# fmt: off
# Reference data tables: id, label, type, max supply C, rated kW, ((source, sink, COP), ...)
_REFERENCE_MAPS: tuple[tuple[Any, ...], ...] = (
    ("REF-EQ-ECONOMIZER", "Condensing flue-gas economizer", "flue_gas_economizer", 90.0, 250.0,
     ((180.0, 60.0, 0.82), (180.0, 75.0, 0.74), (140.0, 55.0, 0.80))),
    ("REF-EQ-AIR-WATER", "Air-to-water heat pump", "air_to_water", 65.0, 35.0,
     ((7.0, 35.0, 3.60), (7.0, 45.0, 3.05), (2.0, 35.0, 3.10), (2.0, 55.0, 2.30))),
    ("REF-EQ-WATER-WATER", "Water-to-water industrial heat pump", "water_to_water", 90.0, 500.0,
     ((30.0, 60.0, 5.20), (30.0, 80.0, 4.10), (45.0, 70.0, 4.60), (45.0, 90.0, 3.50))),
)
# id, label, inlet C, outlet C, input $/MWh, COP, quality, unit, MWh per unit
_REFERENCE_SERVICES: tuple[tuple[Any, ...], ...] = (
    ("REF-SVC-A-GAS", "Case A natural gas boiler", 15.0, 55.0, 40.9457, 0.80, "example", "1000 L processed", 0.040),
    ("REF-SVC-A-RESISTANCE", "Case A electric resistance", 15.0, 55.0, 105.0, 1.00, "example", "1000 L processed", 0.040),
    ("REF-SVC-A-HEAT-PUMP", "Case A heat pump on rejected heat", 15.0, 55.0, 105.0, 3.00, "example", "1000 L processed", 0.040),
    ("REF-SVC-B-CONDENSING", "Case B condensing boiler retrofit", 50.0, 80.0, 40.9457, 0.92, "reference_calculation", "MWh_th delivered", 1.0),
    ("REF-SVC-C-TRANSFER", "Case C source-side heat transfer", 45.0, 55.0, 10.0, 3.00, "reference_calculation", "MWh_th at source meter", 1.0),
)
# fmt: on
