"""SQLite analytical views over records, chains, and the record_scope table."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ._sqlite_analytics_views import ANALYTICS_VIEWS as ANALYTICS_VIEWS

# Chain flat-dict columns stored as INTEGER: boolean flags plus the stage count.
FLAG_SUFFIXES: tuple[str, ...] = ("has_open_upper",)
CHAIN_INT_SUFFIXES: tuple[str, ...] = (*FLAG_SUFFIXES, "stage_count")
_CHAIN_REAL_MARKERS: tuple[str, ...] = (
    "energy_mwh",
    "_fx",
    "exergy_mwh",
    "exergy_retained",
)


def chain_column_type(col: str) -> str:
    """SQLite column type for one flattened chain column."""
    if col == "chain_id":
        return "TEXT PRIMARY KEY"
    if col == "stage_count" or col.endswith(FLAG_SUFFIXES):
        return "INTEGER"
    if any(marker in col for marker in _CHAIN_REAL_MARKERS):
        return "REAL"
    return "TEXT"


def chain_row_values(row: Mapping[str, Any], columns: Sequence[str]) -> tuple[Any, ...]:
    """Coerce a chain flat dict into SQLite-storable values (flags as 0/1)."""
    values: list[Any] = []
    for col in columns:
        val = row[col]
        if col == "stage_count":
            values.append(int(val))
        elif col.endswith(FLAG_SUFFIXES):
            values.append(1 if val else 0)
        else:
            values.append(val)
    return tuple(values)


PUBLIC_RELEASE_VIEW = """
CREATE VIEW v_public_release AS
SELECT * FROM records
WHERE redistributable = 'Y' AND data_quality_flag != 'example'
"""

EMPIRICAL_RECORDS_VIEW = """
CREATE VIEW v_empirical_records AS
SELECT * FROM v_public_release
WHERE data_quality_flag != 'reference_calculation'
"""

REFERENCE_CHAINS_VIEW = """
CREATE VIEW v_reference_chains AS
SELECT * FROM v_public_release
WHERE data_quality_flag = 'reference_calculation'
"""

ELECTRIFICATION_OPPORTUNITIES_VIEW = """
CREATE VIEW v_electrification_opportunities AS
SELECT
    geo_code,
    sector_code,
    source_label,
    period_start,
    carrier,
    source_c,
    source_c_min,
    source_c_max,
    energy_mwh,
    fx,
    fx_low,
    fx_high,
    fx_high_open,
    accessible_exergy_mwh,
    accessible_exergy_mwh_low,
    accessible_exergy_mwh_high,
    notation,
    source_id
FROM v_empirical_records
WHERE stage = 'useful'
  AND stream_type = 'heat'
  AND (
      (source_c IS NOT NULL AND source_c <= 400.0)
      OR (source_c_max IS NOT NULL AND source_c_max <= 400.0)
  )
ORDER BY energy_mwh DESC
"""

BASE_VIEWS: tuple[str, ...] = (
    PUBLIC_RELEASE_VIEW,
    EMPIRICAL_RECORDS_VIEW,
    REFERENCE_CHAINS_VIEW,
    ELECTRIFICATION_OPPORTUNITIES_VIEW,
)

SCOPE_VIEWS: tuple[str, ...] = (
    """
    CREATE VIEW v_canonical_leaf AS
    SELECT r.* FROM records r
    JOIN record_scope s ON s.record_id = r.record_id
    WHERE s.is_canonical_leaf = 1
    """,
    """
    CREATE VIEW v_global_reconciled AS
    SELECT r.* FROM records r
    JOIN record_scope s ON s.record_id = r.record_id
    WHERE s.is_global_reconciled = 1
    """,
    """
    CREATE VIEW v_macro_balances AS
    SELECT r.* FROM records r
    JOIN record_scope s ON s.record_id = r.record_id
    WHERE s.scope_level IN (
        'regional_aggregate', 'national_balance',
        'subnational_balance', 'sector_thermal'
    )
    """,
    """
    CREATE VIEW v_facility_audits AS
    SELECT r.* FROM records r
    JOIN record_scope s ON s.record_id = r.record_id
    WHERE s.scope_level = 'facility_audit'
    """,
    """
    CREATE VIEW v_multi_stage_chains AS
    SELECT * FROM chains WHERE stage_count >= 2
    """,
    """
    CREATE VIEW v_electrification_opportunities_leaf AS
    SELECT
        e.geo_code,
        e.sector_code,
        e.source_label,
        e.period_start,
        e.carrier,
        e.source_c,
        e.source_c_min,
        e.source_c_max,
        e.energy_mwh,
        e.fx,
        e.fx_low,
        e.fx_high,
        e.fx_high_open,
        e.accessible_exergy_mwh,
        e.accessible_exergy_mwh_low,
        e.accessible_exergy_mwh_high,
        e.notation,
        e.source_id
    FROM v_empirical_records e
    JOIN record_scope s ON s.record_id = e.record_id
    WHERE s.is_geo_aggregate = 0
      AND e.stage = 'useful'
      AND e.stream_type = 'heat'
      AND (
          (e.source_c IS NOT NULL AND e.source_c <= 400.0)
          OR (e.source_c_max IS NOT NULL AND e.source_c_max <= 400.0)
      )
    ORDER BY e.energy_mwh DESC
    """,
)
