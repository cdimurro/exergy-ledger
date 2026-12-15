"""Shared carrier tables and record helpers for audit bridges."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Mapping

from .models import LedgerRecord
from .quality import compute_quality

_CARRIERS: dict[str, tuple[str, str, str]] = {
    "electricity": ("electricity", "_e", "NA"),
    "natural_gas": ("fuel", "_NG", "HHV"),
    "methane": ("fuel", "_CH4", "HHV"),
    "hydrogen": ("fuel", "_H2", "HHV"),
    "diesel": ("fuel", "_diesel", "LHV"),
    "gasoline": ("fuel", "_gasoline", "LHV"),
    "crude_oil": ("fuel", "_crude", "LHV"),
    "coal": ("fuel", "_coal", "LHV"),
    "district_heat": ("heat", "_th", "NA"),
    "steam": ("heat", "_th", "NA"),
    "hot_water": ("heat", "_th", "NA"),
}
_ACTIONS: dict[str, str] = {
    "heat_pump": "Optimize lift temperature, controls, and heat-source integration",
    "chiller": "Optimize chilled-water setpoint, condenser approach, and VFD staging",
    "electric_motor": "Audit VFD retrofit, right-sizing, and IE4/IE5 motor upgrade",
}


def _col(row: Mapping[str, str], *keys: str) -> str:
    low = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    return next((low[k.lower()] for k in keys if low.get(k.lower(), "") != ""), "")


def _num(row: Mapping[str, str], *keys: str) -> float | None:
    return float(raw) if (raw := _col(row, *keys)) != "" else None


def _jp(**data: Any) -> str:
    return json.dumps({k: v for k, v in data.items() if v is not None}, sort_keys=True)


def _carrier_cfg(car: str, b_in: str) -> tuple[str, str, str, str, str, str | None]:
    st, sfx, db = _CARRIERS.get(car.strip().lower(), ("fuel", "", "HHV"))
    basis = b_in.strip().upper() or db
    if st == "electricity":
        return st, sfx, "NA", "electricity.work_equivalent.v1", "F2", None
    if st == "fuel":
        return st, sfx, basis, "fuel.reference_factor.v1", "F1", "qq-fuel-lookup@0.13.3"
    return st, sfx, "NA", "not_computed.f0.v1", "F0", None


def _ctx(
    geo_r: str,
    yr_r: str,
    fid: str,
    sec: str,
    src: str,
    red: str,
    ret: str,
    bnd: str,
    op: str,
) -> tuple[str, dict[str, Any]]:
    c = geo_r.strip().upper() or "USA"
    geo, sch = (
        (f"US-{c}", "ISO3166-2")
        if len(c) == 2 and c.isalpha()
        else (c, "ISO3166-2" if "-" in c else "ISO3166-1-a3")
    )
    d = "".join(ch for ch in yr_r if ch.isdigit())
    yr = d[:4] if len(d) >= 4 else str(date.today().year)
    return yr, {
        "geo_code": geo,
        "geo_scheme": sch,
        "facility_id": fid,
        "sector_code": sec,
        "sector_scheme": "ISIC4",
        "period_start": f"{yr}-01-01",
        "period_end": f"{yr}-12-31",
        "boundary_type": bnd,
        "operating_basis": op,
        "source_id": src,
        "license": "User-Supplied",
        "redistributable": red,
        "retrieved_date": ret,
        "data_quality_flag": "ok",
    }


def _make(base: Mapping[str, Any], spec: Mapping[str, Any]) -> LedgerRecord:
    d = {**base, **spec}
    if d.get("evidence_class", "Reported") == "Reported":
        d.setdefault("source_value", d.get("energy_value"))
        unit = str(d.get("energy_unit") or "")
        d.setdefault("source_unit", unit.split("_", 1)[0] if unit else None)
    return compute_quality(LedgerRecord(**d))
