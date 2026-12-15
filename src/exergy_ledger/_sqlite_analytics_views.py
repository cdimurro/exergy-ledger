"""Agent-ready and analyst-ready SQLite summary and navigation views."""

from __future__ import annotations

from ._sqlite_matching_views import MATCHING_CATALOG_ROWS, MATCHING_VIEWS

LEDGER_CATALOG_VIEW = (
    """
CREATE VIEW v_ledger_catalog AS
SELECT 'records' AS object_name, 'table' AS object_type, 0 AS safe_to_sum,
       'record' AS granularity,
       'All physical-state energy and exergy rows (multiple years, stages, aggregates, facilities, reference).' AS description,
       'Filtered lookups by record_id, chain_id, or explicit scope joins.' AS recommended_for
UNION ALL
SELECT 'record_scope', 'table', 0, 'record',
       'Per-record scope classification (scope_level, reporting_year, is_canonical_leaf, is_global_reconciled).',
       'Joining with records to prevent double-counting.'
UNION ALL
SELECT 'chains', 'table', 0, 'chain',
       'Flattened primary->applied conversion chains with stage_count and second_law_check.',
       'Inspecting stage transitions; prefer v_multi_stage_chains for stage_count >= 2.'
UNION ALL
SELECT 'sources', 'table', 0, 'source',
       'Registered upstream sources, licenses, URLs, and redistribution flags.',
       'Provenance and license verification.'
UNION ALL
SELECT 'v_global_reconciled', 'view', 1, 'jurisdiction_carrier_sector',
       'Cross-source non-overlapping global final energy across unique jurisdictions (Eurostat + EIA-SEDS + Ember RoW).',
       'Default view for global or cross-country final energy and accessible exergy totals.'
UNION ALL
SELECT 'v_canonical_leaf', 'view', 1, 'source_leaf',
       'Within-source disjoint leaf records (latest year, primary stage, no geo/sector aggregates).',
       'Single-source rollups without within-source double-counting.'
UNION ALL
SELECT 'v_country_summary', 'view', 1, 'jurisdiction',
       'Non-double-counted country/state final energy, known exergy, and F0 blindness rollups over v_global_reconciled.',
       'Instant country or US-state comparisons and global totals.'
UNION ALL
SELECT 'v_source_summary', 'view', 0, 'source',
       'Per-source row counts, canonical leaf counts, year spans, TWh, F0 blindness %, and max fidelity tier.',
       'Discovering dataset coverage and fidelity before writing detailed queries.'
UNION ALL
SELECT 'v_industrial_heat_bands', 'view', 1, 'jurisdiction_sector_tempband',
       'Leaf-only temperature-banded industrial heat across EU27 Member States (useful) and US states (final fuel input) with a reversible heating COP ceiling at the stated upper heat temperature and reference T0.',
       'Industrial process-heat temperature distributions and heat-pump/electrification screening.'
UNION ALL
SELECT 'v_electrification_opportunities_leaf', 'view', 1, 'jurisdiction_sector_tempband',
       'Leaf-only useful industrial heat <= 400 C (excludes EU27 regional rollups).',
       'Heat-pump and electrification opportunity totals without regional double-counting.'
UNION ALL
SELECT 'v_grid_electricity_latest', 'view', 0, 'jurisdiction_stage',
       'Latest-year grid electricity generation (secondary) and demand (final) across Ember countries and eGRID US states/subregions.',
       'Grid electricity benchmarks and generation vs demand checks.'
UNION ALL
SELECT 'v_multi_stage_chains', 'view', 0, 'chain',
       'Multi-stage conversion chains (stage_count >= 2) including F3 metered SCADA and reference physics chains.',
       'Second-law efficiency and stage-by-stage exergy destruction analysis.'
UNION ALL
SELECT 'v_facility_audits', 'view', 1, 'facility_stream',
       'Plant-level empirical audits and metered facility telemetry (DOE ITAC plants + XAI4HEAT substations).',
       'Bottom-up facility analysis isolated from national balances.'
UNION ALL
SELECT 'v_macro_balances', 'view', 0, 'macro_record',
       'Macro-level regional, national, subnational, and sector-thermal records excluding facility audits and references.',
       'Macro energy-balance inspection across years and stages.'
UNION ALL
SELECT 'v_reference_chains', 'view', 0, 'reference_record',
       'Deterministic physical reference calculations (geo_code = REF, non-empirical).',
       'Thermodynamic verification and textbook benchmark comparisons.'
"""
    + MATCHING_CATALOG_ROWS
)

SOURCE_SUMMARY_VIEW = """
CREATE VIEW v_source_summary AS
SELECT
    r.source_id,
    COUNT(*) AS record_count,
    SUM(s.is_canonical_leaf) AS canonical_leaf_count,
    SUM(s.is_global_reconciled) AS global_reconciled_count,
    COUNT(DISTINCT r.geo_code) AS geo_count,
    MIN(s.reporting_year) AS year_min,
    MAX(s.reporting_year) AS year_max,
    GROUP_CONCAT(DISTINCT r.stage) AS stages,
    MAX(r.fidelity_tier) AS max_fidelity_tier,
    ROUND(SUM(COALESCE(r.energy_mwh, 0.0)) / 1e6, 4) AS total_energy_twh,
    ROUND(
        SUM(CASE WHEN r.fidelity_tier = 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END) / 1e6,
        4
    ) AS f0_blind_twh,
    CASE
        WHEN SUM(COALESCE(r.energy_mwh, 0.0)) > 0
        THEN ROUND(
            100.0 * SUM(CASE WHEN r.fidelity_tier = 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END)
            / SUM(COALESCE(r.energy_mwh, 0.0)),
            2
        )
        ELSE 0.0
    END AS f0_blind_pct
FROM records r
JOIN record_scope s ON s.record_id = r.record_id
GROUP BY r.source_id
ORDER BY record_count DESC
"""

COUNTRY_SUMMARY_VIEW = """
CREATE VIEW v_country_summary AS
SELECT
    r.geo_code,
    r.geo_scheme,
    r.source_id,
    MAX(s.reporting_year) AS reporting_year,
    COUNT(*) AS record_count,
    ROUND(SUM(COALESCE(r.energy_mwh, 0.0)) / 1e6, 4) AS final_energy_twh,
    ROUND(
        SUM(
            CASE
                WHEN r.accessible_exergy_mwh IS NOT NULL THEN r.accessible_exergy_mwh
                WHEN r.accessible_exergy_mwh_low IS NOT NULL THEN r.accessible_exergy_mwh_low
                ELSE 0.0
            END
        ) / 1e6,
        4
    ) AS known_exergy_twh,
    ROUND(
        SUM(CASE WHEN r.fidelity_tier = 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END) / 1e6,
        4
    ) AS f0_blind_twh,
    CASE
        WHEN SUM(COALESCE(r.energy_mwh, 0.0)) > 0
        THEN ROUND(
            100.0 * SUM(CASE WHEN r.fidelity_tier = 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END)
            / SUM(COALESCE(r.energy_mwh, 0.0)),
            2
        )
        ELSE 0.0
    END AS f0_blind_pct,
    CASE
        WHEN SUM(CASE WHEN r.fidelity_tier != 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END) > 0
        THEN ROUND(
            SUM(
                CASE
                    WHEN r.fidelity_tier != 'F0'
                    THEN COALESCE(r.accessible_exergy_mwh, r.accessible_exergy_mwh_low, 0.0)
                    ELSE 0.0
                END
            ) / SUM(CASE WHEN r.fidelity_tier != 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END),
            4
        )
        ELSE NULL
    END AS effective_fx_known
FROM v_global_reconciled r
JOIN record_scope s ON s.record_id = r.record_id
GROUP BY r.geo_code, r.geo_scheme, r.source_id
ORDER BY final_energy_twh DESC
"""

INDUSTRIAL_HEAT_BANDS_VIEW = """
CREATE VIEW v_industrial_heat_bands AS
SELECT
    r.geo_code,
    r.geo_scheme,
    r.sector_code,
    r.sector_scheme,
    r.stage,
    r.source_id,
    s.reporting_year,
    CASE
        WHEN r.fx_high_open = 1 THEN '>' || CAST(CAST(r.source_c_min AS INTEGER) AS TEXT) || ' C'
        WHEN r.source_c IS NOT NULL THEN CAST(ROUND(r.source_c, 1) AS TEXT) || ' C'
        WHEN r.source_c_min IS NOT NULL AND r.source_c_max IS NOT NULL THEN
            CASE
                WHEN r.source_c_min <= COALESCE(r.sink_c, 20.0) + 0.01
                THEN '<' || CAST(CAST(r.source_c_max AS INTEGER) AS TEXT) || ' C'
                ELSE CAST(CAST(r.source_c_min AS INTEGER) AS TEXT) || '-' || CAST(CAST(r.source_c_max AS INTEGER) AS TEXT) || ' C'
            END
        ELSE 'not_stated'
    END AS temp_band,
    r.source_c,
    r.source_c_min,
    r.source_c_max,
    r.energy_mwh,
    ROUND(r.energy_mwh / 1e6, 6) AS energy_twh,
    r.fx,
    r.fx_low,
    r.fx_high,
    r.fx_high_open,
    r.accessible_exergy_mwh,
    r.accessible_exergy_mwh_low,
    r.accessible_exergy_mwh_high,
    r.sink_c AS carnot_cold_reservoir_c,
    CASE WHEN r.fx_high_open = 0 THEN COALESCE(r.source_c_max, r.source_c) END
        AS carnot_hot_reservoir_c,
    CASE
        WHEN r.fx_high_open = 0 AND r.sink_c > -273.15
          AND COALESCE(r.source_c_max, r.source_c) > r.sink_c
        THEN ROUND(
            (COALESCE(r.source_c_max, r.source_c) + 273.15)
              / (COALESCE(r.source_c_max, r.source_c) - r.sink_c),
            2
        )
        ELSE NULL
    END AS carnot_heating_cop_ceiling_at_upper_temp,
    r.fidelity_tier,
    r.evidence_class,
    r.notation,
    r.source_label
FROM v_empirical_records r
JOIN record_scope s ON s.record_id = r.record_id
WHERE s.scope_level = 'sector_thermal'
  AND s.is_geo_aggregate = 0
  AND r.stream_type = 'heat'
  AND (r.source_c IS NOT NULL OR r.source_c_min IS NOT NULL)
ORDER BY r.energy_mwh DESC
"""

GRID_ELECTRICITY_LATEST_VIEW = """
CREATE VIEW v_grid_electricity_latest AS
SELECT
    r.geo_code,
    r.geo_scheme,
    r.source_id,
    s.reporting_year,
    r.stage,
    r.energy_mwh,
    ROUND(r.energy_mwh / 1e6, 4) AS energy_twh,
    r.fx,
    r.accessible_exergy_mwh,
    r.source_label,
    r.transform_params
FROM v_empirical_records r
JOIN record_scope s ON s.record_id = r.record_id
WHERE r.carrier = 'electricity'
  AND r.source_id IN ('SRC-EMBER', 'SRC-EGRID')
  AND s.is_latest_year = 1
ORDER BY r.energy_mwh DESC
"""

ANALYTICS_VIEWS: tuple[str, ...] = (
    LEDGER_CATALOG_VIEW,
    SOURCE_SUMMARY_VIEW,
    COUNTRY_SUMMARY_VIEW,
    INDUSTRIAL_HEAT_BANDS_VIEW,
    GRID_ELECTRICITY_LATEST_VIEW,
    *MATCHING_VIEWS,
)
