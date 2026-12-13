"""Record-scope classification shared by the blindness index and SQLite exports.

Every row of the scope table answers one question about a ledger record: does it
represent a disjoint leaf of the global energy balance, or an aggregate that would
double-count if summed alongside its own components?
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Sequence

from .models import LedgerRecord

# Lower rank wins when a source reports the same energy at several stages.
STAGE_PRIORITY: dict[str, int] = {
    "final": 0,
    "secondary": 1,
    "useful": 2,
    "primary": 3,
    "applied": 4,
}
AGGREGATE_GEOS: frozenset[str] = frozenset({"EU27", "USA"})
SUBNATIONAL_SCHEMES: frozenset[str] = frozenset({"ISO3166-2", "eGRID", "FIPS", "NUTS"})
SECTOR_THERMAL_SOURCES: frozenset[str] = frozenset({"SRC-IHEU", "SRC-NREL-THERM"})
REGIONAL_AGGREGATE_GEOS: frozenset[str] = frozenset({"EU27", "WORLD"})
RECONCILED_SCOPE_LEVELS: frozenset[str] = frozenset(
    {"national_balance", "subnational_balance"}
)

SCOPE_COLUMNS: tuple[str, ...] = (
    "record_id",
    "reporting_year",
    "scope_level",
    "is_geo_aggregate",
    "is_sector_aggregate",
    "is_latest_year",
    "is_primary_stage",
    "is_canonical_leaf",
    "is_global_reconciled",
)
SCOPE_INT_COLUMNS: frozenset[str] = frozenset(
    {
        "reporting_year",
        "is_geo_aggregate",
        "is_sector_aggregate",
        "is_latest_year",
        "is_primary_stage",
        "is_canonical_leaf",
        "is_global_reconciled",
    }
)


def reporting_year(period_start: str) -> int:
    """Parse the leading year of an ISO period start, 0 when unparseable."""
    head = (period_start or "")[:4]
    return int(head) if head.isdigit() else 0


def _scope_level(rec: LedgerRecord) -> str:
    if rec.data_quality_flag == "reference_calculation":
        return "reference"
    if rec.facility_id:
        return "facility_audit"
    if rec.source_id in SECTOR_THERMAL_SOURCES:
        return "sector_thermal"
    if rec.geo_code in REGIONAL_AGGREGATE_GEOS or rec.boundary_type == (
        "regional_aggregate"
    ):
        return "regional_aggregate"
    if rec.geo_scheme in SUBNATIONAL_SCHEMES:
        return "subnational_balance"
    return "national_balance"


def compute_record_scope(records: Sequence[LedgerRecord]) -> list[dict[str, Any]]:
    """Classify every record into one scope row keyed by record_id."""
    by_src_geos: dict[str, set[str]] = defaultdict(set)
    by_src_schemes: dict[str, set[str]] = defaultdict(set)
    has_subsectors: set[tuple[str, str, str, int]] = set()
    latest_year: dict[tuple[str, str, str, str], int] = {}
    chosen_stage: dict[str, str] = {}

    for rec in records:
        year = reporting_year(rec.period_start)
        by_src_geos[rec.source_id].add(rec.geo_code)
        if rec.geo_scheme:
            by_src_schemes[rec.source_id].add(rec.geo_scheme)
        if rec.sector_code != "TOTAL":
            has_subsectors.add((rec.source_id, rec.geo_code, rec.stage, year))
        yk = (rec.source_id, rec.geo_code, rec.facility_id or "", rec.stage)
        if yk not in latest_year or year > latest_year[yk]:
            latest_year[yk] = year
        if rec.stage in STAGE_PRIORITY:
            current = chosen_stage.get(rec.source_id)
            if current is None or STAGE_PRIORITY[rec.stage] < STAGE_PRIORITY[current]:
                chosen_stage[rec.source_id] = rec.stage

    base: list[dict[str, Any]] = []
    for rec in records:
        year = reporting_year(rec.period_start)
        sub_geos = by_src_geos[rec.source_id] - AGGREGATE_GEOS
        geo_aggregate = (
            (rec.geo_code in AGGREGATE_GEOS and bool(sub_geos))
            or (
                rec.geo_scheme == "eGRID"
                and "ISO3166-2" in by_src_schemes[rec.source_id]
            )
            or rec.boundary_type == "regional_aggregate"
        )
        sector_aggregate = (
            rec.sector_code == "TOTAL"
            and (rec.source_id, rec.geo_code, rec.stage, year) in has_subsectors
        )
        yk = (rec.source_id, rec.geo_code, rec.facility_id or "", rec.stage)
        latest = latest_year[yk] == year
        primary_stage = chosen_stage.get(rec.source_id) == rec.stage
        canonical_leaf = (
            rec.data_quality_flag != "reference_calculation"
            and rec.redistributable == "Y"
            and rec.data_quality_flag != "example"
            and rec.energy_mwh is not None
            and rec.energy_mwh > 0.0
            and not geo_aggregate
            and not sector_aggregate
            and latest
            and primary_stage
        )
        base.append(
            {
                "record_id": rec.record_id,
                "reporting_year": year,
                "scope_level": _scope_level(rec),
                "is_geo_aggregate": 1 if geo_aggregate else 0,
                "is_sector_aggregate": 1 if sector_aggregate else 0,
                "is_latest_year": 1 if latest else 0,
                "is_primary_stage": 1 if primary_stage else 0,
                "is_canonical_leaf": 1 if canonical_leaf else 0,
                "_source_id": rec.source_id,
                "_geo_code": rec.geo_code,
                "_stage": rec.stage,
            }
        )

    # Cross-source reconciliation: Ember rows yield to Eurostat where Eurostat
    # covers the same geography, and to EIA-SEDS for the USA, so the global sum
    # counts each jurisdiction once.
    eurostat_geos = {
        row["_geo_code"]
        for row in base
        if row["is_canonical_leaf"] and row["_source_id"] == "SRC-EUROSTAT"
    }
    has_seds_us = any(
        row["is_canonical_leaf"] and row["_source_id"] == "SRC-EIA-SEDS" for row in base
    )
    for row in base:
        reconciled = (
            row["is_canonical_leaf"] == 1
            and row["scope_level"] in RECONCILED_SCOPE_LEVELS
            and row["_stage"] == "final"
        )
        if reconciled and row["_source_id"] == "SRC-EMBER":
            if row["_geo_code"] in eurostat_geos or (
                has_seds_us and row["_geo_code"] == "USA"
            ):
                reconciled = False
        row["is_global_reconciled"] = 1 if reconciled else 0
        del row["_source_id"], row["_geo_code"], row["_stage"]

    return base


SCOPE_TABLE_DDL = """
CREATE TABLE record_scope (
    record_id TEXT PRIMARY KEY,
    reporting_year INTEGER,
    scope_level TEXT,
    is_geo_aggregate INTEGER,
    is_sector_aggregate INTEGER,
    is_latest_year INTEGER,
    is_primary_stage INTEGER,
    is_canonical_leaf INTEGER,
    is_global_reconciled INTEGER
)
"""

SCOPE_INDEXES: tuple[str, ...] = (
    "CREATE INDEX idx_record_scope_canonical ON record_scope (is_canonical_leaf)",
    "CREATE INDEX idx_record_scope_reconciled ON record_scope (is_global_reconciled)",
    "CREATE INDEX idx_record_scope_level ON record_scope (scope_level)",
    "CREATE INDEX idx_record_scope_year ON record_scope (reporting_year)",
)
