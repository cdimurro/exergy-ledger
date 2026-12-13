"""Exergy-matching and Second-Law headroom views (read-only over records/chains).

Both views are analytical projections only: they never alter the core tables,
the scope classification, or the V01-V18 release gates.
"""

from __future__ import annotations

# Canonical dead state (20.0 C) and the exact MWh -> MJ conversion.
CANONICAL_T0_K = 293.15
MWH_TO_MJ = 3600.0
# Carriers whose exergy content is chemical rather than thermal.
FUEL_CARRIERS = (
    "'natural_gas'",
    "'methane'",
    "'coal'",
    "'crude_oil'",
    "'diesel'",
    "'gasoline'",
    "'fuel_unspecified'",
)

_IMPLIED_SOURCE_FX = f"""CASE
        WHEN r.carrier IN ({", ".join(FUEL_CARRIERS)}) THEN 1.04
        WHEN r.carrier = 'electricity' THEN 1.00
        ELSE r.fx
    END"""

EXERGY_MISMATCH_VIEW = f"""
CREATE VIEW v_exergy_mismatch AS
WITH mismatch AS (
    SELECT
        r.*,
        {_IMPLIED_SOURCE_FX} AS implied_source_fx
    FROM v_empirical_records r
    JOIN record_scope s ON s.record_id = r.record_id
    WHERE r.fx IS NOT NULL
      AND r.fx < 0.45
      AND r.energy_mwh > 0
      AND s.is_geo_aggregate = 0
)
SELECT
    record_id,
    geo_code,
    sector_code,
    source_id,
    stage,
    carrier,
    stream_type,
    source_c,
    fx AS demand_fx,
    implied_source_fx,
    energy_mwh,
    energy_mwh * fx AS accessible_exergy_mwh,
    energy_mwh * implied_source_fx AS exergy_supplied_mwh,
    MAX(energy_mwh * (implied_source_fx - fx), 0.0) AS exergy_destroyed_mwh,
    MAX(energy_mwh * (implied_source_fx - fx), 0.0) * {MWH_TO_MJ} / {CANONICAL_T0_K}
        AS entropy_generated_mj_per_k,
    MIN(1.0, fx / implied_source_fx) AS matching_efficiency,
    fidelity_tier,
    notation
FROM mismatch
ORDER BY exergy_destroyed_mwh DESC
"""

SECOND_LAW_HEADROOM_VIEW = f"""
CREATE VIEW v_second_law_headroom AS
SELECT
    'record' AS level,
    r.record_id AS entity_id,
    r.geo_code,
    r.sector_code,
    r.carrier,
    r.source_id,
    r.stage,
    r.energy_mwh,
    r.accessible_exergy_mwh AS exergy_mwh,
    MAX(r.energy_mwh - r.accessible_exergy_mwh, 0.0) AS exergy_destroyed_mwh,
    MAX(r.energy_mwh - r.accessible_exergy_mwh, 0.0) * {MWH_TO_MJ} / {CANONICAL_T0_K}
        AS entropy_generated_mj_per_k,
    r.accessible_exergy_mwh / r.energy_mwh AS second_law_efficiency,
    r.fx,
    r.fidelity_tier
FROM v_empirical_records r
JOIN record_scope s ON s.record_id = r.record_id
WHERE r.energy_mwh > 0
  AND r.accessible_exergy_mwh IS NOT NULL
  AND s.is_geo_aggregate = 0
UNION ALL
SELECT
    'chain' AS level,
    c.chain_id AS entity_id,
    c.geo_code,
    c.sector_code,
    c.end_use AS carrier,
    c.source_id,
    'chain' AS stage,
    c.useful_energy_mwh AS energy_mwh,
    c.useful_exergy_mwh AS exergy_mwh,
    MAX(c.useful_exergy_mwh - c.applied_exergy_mwh, 0.0) AS exergy_destroyed_mwh,
    MAX(c.useful_exergy_mwh - c.applied_exergy_mwh, 0.0) * {MWH_TO_MJ} / {CANONICAL_T0_K}
        AS entropy_generated_mj_per_k,
    c.applied_exergy_mwh / c.useful_exergy_mwh AS second_law_efficiency,
    c.useful_fx AS fx,
    NULL AS fidelity_tier
FROM chains c
WHERE c.stage_count >= 2
  AND c.useful_exergy_mwh > 0
  AND c.applied_exergy_mwh IS NOT NULL
ORDER BY exergy_destroyed_mwh DESC
"""

MATCHING_VIEWS: tuple[str, ...] = (EXERGY_MISMATCH_VIEW, SECOND_LAW_HEADROOM_VIEW)

# Appended to v_ledger_catalog so agents can discover the matching views.
MATCHING_CATALOG_ROWS = """
UNION ALL
SELECT 'v_exergy_mismatch', 'view', 0, 'record',
       'Empirical low-quality streams (fx < 0.45) with implied source fx (1.04 fuel, 1.00 electricity, else own fx), exergy destroyed, entropy generated, and matching efficiency at T0 = 20 C.',
       'Finding where high-quality supply is degraded into low-temperature demand; a thermal row served at its own quality shows zero destruction.'
UNION ALL
SELECT 'v_second_law_headroom', 'view', 0, 'record_or_chain',
       'Records and multi-stage chains ranked by destroyed exergy and entropy generation, with Second-Law efficiency.',
       'Ranking the largest Second-Law and electrification discovery headroom.'
"""
