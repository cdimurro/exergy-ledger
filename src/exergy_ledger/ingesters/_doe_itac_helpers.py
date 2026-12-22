"""Helpers for DOE ITAC/IAC fuel breakdown, sentinel filtering, and anomaly flags."""

from __future__ import annotations

import math
from typing import Any

# Carrier labels verbatim from the DOE ITAC workbook 'Terms' sheet (E3-E12, MMBtu).
OTHER_FUEL_CARRIERS: dict[str, str] = {
    "E3": "lpg",
    "E4": "fuel_oil_1",
    "E5": "fuel_oil_2",
    "E6": "fuel_oil_4",
    "E7": "fuel_oil_6",
    "E8": "coal",
    "E9": "wood",
    "E10": "paper",
    "E11": "other_gas",
    "E12": "other_energy",
}
OTHER_FUEL_COLS: tuple[str, ...] = tuple(
    f"{code}_plant_usage" for code in OTHER_FUEL_CARRIERS
)
LOW_UNIT_COST_USD_PER_MMBTU = 0.25
LARGE_USAGE_MMBTU = 10_000.0
GENERIC_OTHER_CODES = frozenset({"E11", "E12"})


def pos_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0.0 else None


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def extract_other_fuels(
    row: tuple[Any, ...],
    other_cols: list[tuple[str, int, int | None]],
    *,
    e2_val: float | None,
    e2_cost: float | None,
    sector_code: str,
) -> tuple[
    float | None,
    dict[str, dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """Sum kept E3-E12 fuel usage while separating sentinels, duplicates, and outliers.

    Returns ``(other_sum, breakdown, filtered_entries, anomalies)``.
    """
    named_entries: list[tuple[str, float, float | None]] = []
    if e2_val is not None:
        named_entries.append(("E2", e2_val, e2_cost))

    parsed_rows: list[tuple[str, float, float | None]] = []
    for code, u_idx, c_idx in other_cols:
        val = pos_float(row[u_idx])
        if val is None:
            continue
        cost_val = pos_float(row[c_idx]) if c_idx is not None else None
        parsed_rows.append((code, val, cost_val))
        if code not in GENERIC_OTHER_CODES:
            named_entries.append((code, val, cost_val))

    breakdown: dict[str, dict[str, Any]] = {}
    filtered: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    kept_sum = 0.0

    for code, val, cost_val in parsed_rows:
        carrier = OTHER_FUEL_CARRIERS[code]
        # DOE ITAC auditors enter literal 1 MMBtu as a form sentinel when only dollar
        # cost is known for non-metered industrial gases (E11) or other energy (E12).
        if val == 1.0 and cost_val is not None and cost_val >= 50.0:
            filtered.append(
                {
                    "code": code,
                    "carrier": carrier,
                    "usage_mmbtu": val,
                    "cost_usd": cost_val,
                    "reason": "form_sentinel_1mmbtu",
                }
            )
            continue

        unit_cost = (cost_val / val) if cost_val is not None else None
        if code in GENERIC_OTHER_CODES:
            dup_match = _find_named_duplicate(val, cost_val, unit_cost, named_entries)
            if dup_match is not None:
                filtered.append(
                    {
                        "code": code,
                        "carrier": carrier,
                        "usage_mmbtu": val,
                        "cost_usd": cost_val,
                        "reason": f"duplicate_of_{dup_match}",
                    }
                )
                continue
            if (
                val >= LARGE_USAGE_MMBTU
                and cost_val is not None
                and cost_val > 1.0
                and unit_cost is not None
                and unit_cost < LOW_UNIT_COST_USD_PER_MMBTU
            ):
                filtered.append(
                    {
                        "code": code,
                        "carrier": carrier,
                        "usage_mmbtu": val,
                        "cost_usd": cost_val,
                        "usd_per_mmbtu": round(unit_cost, 6),
                        "reason": "extreme_low_unit_cost",
                    }
                )
                continue
            if val > 1.0 and cost_val == 1.0:
                anomalies.append(
                    {
                        "code": "cost_sentinel_1usd",
                        "source_column": code,
                        "carrier": carrier,
                        "usage_mmbtu": val,
                        "cost_usd": cost_val,
                        "naics_wastewater": sector_code == "221320",
                    }
                )

        entry: dict[str, Any] = {"carrier": carrier, "usage_mmbtu": val}
        if cost_val is not None:
            entry["cost_usd"] = cost_val
        breakdown[code] = entry
        kept_sum += val

    return (kept_sum if breakdown else None), breakdown, filtered, anomalies


def _find_named_duplicate(
    val: float,
    cost_val: float | None,
    unit_cost: float | None,
    named_entries: list[tuple[str, float, float | None]],
) -> str | None:
    """Return the matching E2-E10 column code if an E11/E12 entry duplicates it."""
    for ref_code, ref_val, ref_cost in named_entries:
        if abs(val - ref_val) > 1e-6:
            continue
        same_cost = (
            cost_val is not None
            and ref_cost is not None
            and abs(cost_val - ref_cost) <= 1e-2
        )
        tiny_price = unit_cost is not None and unit_cost < LOW_UNIT_COST_USD_PER_MMBTU
        if same_cost or tiny_price:
            return ref_code
    return None


def detect_natural_gas_anomaly(
    e2_val: float | None, e2_cost: float | None
) -> dict[str, Any] | None:
    """Flag implausibly cheap metered natural gas entries without altering source data."""
    if e2_val is None or e2_cost is None or e2_val < LARGE_USAGE_MMBTU:
        return None
    unit_cost = e2_cost / e2_val
    if unit_cost >= LOW_UNIT_COST_USD_PER_MMBTU:
        return None
    return {
        "code": "low_unit_cost",
        "source_column": "E2",
        "carrier": "natural_gas",
        "usage_mmbtu": e2_val,
        "cost_usd": e2_cost,
        "usd_per_mmbtu": round(unit_cost, 6),
    }
