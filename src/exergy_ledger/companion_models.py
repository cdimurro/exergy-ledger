"""Versioned companion record models (additive to Ledger layers 1-4).

Companion tables carry prices, service benchmarks, equipment maps and project
costs. They join Ledger rows by stable IDs (``source_id``, ``record_id``,
``chain_id``) and never add a monetary property to a physical source row.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any, ClassVar, Iterable, Mapping

SPEC_VERSION = "0.2"
COMPANION_SPEC_VERSION = SPEC_VERSION
companion_schema = COMPANION_SCHEMA = SPEC_VERSION

_TEXT_FIELDS = (
    "place_label",
    "utility",
    "job_label",
    "measure_label",
    "manufacturer",
    "model",
    "equipment_type",
)
_ID_FIELDS = ("price_id", "service_id", "equipment_id", "project_id")


class CompanionRow:
    """Shared row protocol: a companion record is a flat, versioned mapping."""

    record_kind: ClassVar[str] = ""

    def to_row(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Any:
        names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        return cls(**{k: v for k, v in row.items() if k in names})


def _row_value(item: Any, key: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(key)
    return getattr(item, key, None)


def _sort_key(item: Any) -> tuple[str, str, str]:
    ident = next(
        (str(_row_value(item, key)) for key in _ID_FIELDS if _row_value(item, key)),
        "",
    )
    return (
        str(_row_value(item, "geo_code") or ""),
        str(_row_value(item, "carrier") or ""),
        ident,
    )


def filter_public_companion(items: Iterable[Any]) -> list[Any]:
    """Keep only rows cleared for public release (redistributable and not example)."""
    return [
        item
        for item in items
        if str(_row_value(item, "redistributable") or "") == "Y"
        and str(_row_value(item, "data_quality_flag") or "") != "example"
    ]


def filter_rows(
    items: Iterable[Any],
    *,
    geo_code: str | None = None,
    carrier: str | None = None,
    source_id: str | None = None,
    query_text: str | None = None,
    max_temp_c: float | None = None,
) -> list[Any]:
    """Structured, deterministic filtering over companion rows.

    ``max_temp_c`` bounds the service temperature: it compares ``inlet_c`` when
    present, else ``source_c``, and additionally requires a declared
    ``max_supply_c`` to cover the requested temperature. Rows without a known
    temperature are excluded, never assumed. An empty result returns ``[]``.
    """
    needle = query_text.strip().lower() if query_text else None
    out: list[Any] = []
    for item in items:
        geo = str(_row_value(item, "geo_code") or "")
        if geo_code and geo.upper() != geo_code.upper():
            continue
        row_carrier = str(_row_value(item, "carrier") or "")
        if carrier and row_carrier.lower() != carrier.lower():
            continue
        if source_id and str(_row_value(item, "source_id") or "") != source_id:
            continue
        if needle:
            haystack = " ".join(
                str(_row_value(item, key) or "") for key in _TEXT_FIELDS
            ).lower()
            if needle not in haystack:
                continue
        if max_temp_c is not None:
            service_c = _row_value(item, "inlet_c")
            if service_c is None:
                service_c = _row_value(item, "source_c")
            supply_c = _row_value(item, "max_supply_c")
            if service_c is None or float(service_c) > max_temp_c:
                continue
            if supply_c is not None and float(supply_c) < max_temp_c:
                continue
        out.append(item)
    return sorted(out, key=_sort_key)


@dataclass
class PriceSnapshotRecord(CompanionRow):
    """One effective price observation for a place, carrier and billing basis."""

    record_kind: ClassVar[str] = "price_snapshot"
    price_id: str
    geo_code: str = ""
    place_label: str | None = None
    utility: str | None = None
    carrier: str = ""
    energy_basis: str = "NA"
    original_unit: str | None = None
    original_price: float | None = None
    currency: str = "USD"
    price_per_input_mwh: float | None = None
    demand_charge_per_kw_month: float | None = None
    charge_scope: str = "energy_only"
    effective_start: str = ""
    effective_end: str | None = None
    source_id: str = ""
    source_record_ref: str = ""
    evidence_class: str = "Reported"
    license: str = ""
    redistributable: str = "N"
    data_quality_flag: str = "ok"
    notes: str | None = None


@dataclass
class ServiceBenchmarkRecord(CompanionRow):
    """One duty specification priced per input, delivered and production unit."""

    record_kind: ClassVar[str] = "service_benchmark"
    service_id: str
    job_label: str = ""
    inlet_c: float | None = None
    outlet_c: float | None = None
    pressure_bar_abs: float | None = None
    operating_hours: float | None = None
    carrier: str = "heat"
    delivery_efficiency: float | None = None
    cop: float | None = None
    input_price_mwh: float | None = None
    delivered_cost_per_mwh: float | None = None
    production_unit: str | None = None
    service_cost_per_unit: float | None = None
    scope: str = "energy_only"
    source_id: str = ""
    evidence_class: str = "Derived"
    license: str = ""
    redistributable: str = "N"
    data_quality_flag: str = "ok"
    notes: str | None = None


@dataclass
class EquipmentPointRecord(CompanionRow):
    """One point (or fitted map) of an equipment performance record."""

    record_kind: ClassVar[str] = "equipment_point"
    equipment_id: str
    manufacturer: str | None = None
    model: str | None = None
    equipment_type: str | None = None
    refrigerant: str | None = None
    max_supply_c: float | None = None
    rated_thermal_kw: float | None = None
    source_c: float | None = None
    sink_c: float | None = None
    cop: float | None = None
    eer: float | None = None
    scop: float | None = None
    regression_json: str | None = None
    evidence_class: str = "Reported"
    source_id: str = ""
    source_record_ref: str = ""
    license: str = ""
    redistributable: str = "N"
    data_quality_flag: str = "ok"
    notes: str | None = None


@dataclass
class ProjectCostRecord(CompanionRow):
    """One documented project measure with its real capital and savings."""

    record_kind: ClassVar[str] = "project_cost"
    project_id: str
    geo_code: str = ""
    naics: str | None = None
    measure_code: str = ""
    measure_label: str | None = None
    measure_category: str | None = None
    fy: int | None = None
    capex_usd: float | None = None
    incremental_flag: str = "N"
    annual_savings_usd: float | None = None
    energy_saved_mwh: float | None = None
    simple_payback_years: float | None = None
    rebate_flag: str = "N"
    imp_status: str | None = None
    outcome_status: str | None = None
    evidence_class: str = "Reported"
    source_id: str = ""
    source_record_ref: str = ""
    license: str = ""
    redistributable: str = "N"
    data_quality_flag: str = "ok"
    notes: str | None = None


COMPANION_MODELS: tuple[type[CompanionRow], ...] = (
    PriceSnapshotRecord,
    ServiceBenchmarkRecord,
    EquipmentPointRecord,
    ProjectCostRecord,
)
