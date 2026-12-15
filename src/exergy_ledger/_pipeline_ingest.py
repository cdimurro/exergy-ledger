"""Raw-source file registry and per-source ingestion dispatch."""

from __future__ import annotations

from ._pipeline_config import PipelineConfig
from .constants import CANONICAL_T0_C
from .ingesters import (
    build_reference_physics_records,
    ingest_doe_itac,
    ingest_egrid_2023,
    ingest_eia_seds,
    ingest_ember_yearly,
    ingest_eurostat_nrg_bal,
    ingest_heapo_csv,
    ingest_industry_heat_eu,
    ingest_nrel_thermal_archive,
    ingest_nrel_thermal_csv,
    ingest_xai4heat_csv,
    ingest_xai4heat_zip,
)
from .models import LedgerRecord
from .recompute import recompute_records_t0

RAW_FILENAMES: dict[str, str] = {
    "SRC-IHEU": "industry_heat_eu_v1.0.0.zip",
    "SRC-EMBER": "ember_yearly_electricity_global.csv",
    "SRC-EGRID": "epa_egrid_2023_summary_rev2.xlsx",
    "SRC-EUROSTAT": "eurostat_nrg_bal_c_2022_latest.csv",
    "SRC-EIA-SEDS": "eia_seds_use_all_btu.csv",
    "SRC-DOE-ITAC": "doe_itac_database.zip",
    "SRC-XAI4HEAT": "xai4heat_scada_2024.zip",
    "SRC-NREL-THERM": "nrel_mfg_thermal_2014.tar.gz",
}


def _ingest_all(config: PipelineConfig) -> tuple[list[LedgerRecord], dict[str, int]]:
    all_records: list[LedgerRecord] = []
    counts: dict[str, int] = {}

    if config.include_reference_physics:
        ref = build_reference_physics_records()
        if abs(config.sink_c - CANONICAL_T0_C) > 1e-9:
            ref = recompute_records_t0(ref, sink_c=config.sink_c)
        all_records.extend(ref)
        counts["SRC-REF-PHYSICS"] = len(ref)

    iheu_path = config.raw_dir / RAW_FILENAMES["SRC-IHEU"]
    if iheu_path.exists():
        rows = ingest_industry_heat_eu(iheu_path, sink_c=config.sink_c)
        all_records.extend(rows)
        counts["SRC-IHEU"] = len(rows)

    ember_path = config.raw_dir / RAW_FILENAMES["SRC-EMBER"]
    if ember_path.exists():
        rows = ingest_ember_yearly(
            ember_path,
            years=config.ember_years,
            include_regions=config.include_ember_regions,
        )
        all_records.extend(rows)
        counts["SRC-EMBER"] = len(rows)

    egrid_path = config.raw_dir / RAW_FILENAMES["SRC-EGRID"]
    if egrid_path.exists():
        rows = ingest_egrid_2023(egrid_path)
        all_records.extend(rows)
        counts["SRC-EGRID"] = len(rows)

    euro_path = config.raw_dir / RAW_FILENAMES["SRC-EUROSTAT"]
    if euro_path.exists():
        rows = ingest_eurostat_nrg_bal(euro_path, years=config.eurostat_years)
        all_records.extend(rows)
        counts["SRC-EUROSTAT"] = len(rows)

    seds_path = config.raw_dir / RAW_FILENAMES["SRC-EIA-SEDS"]
    if seds_path.exists():
        rows = ingest_eia_seds(seds_path, years=config.seds_years)
        all_records.extend(rows)
        counts["SRC-EIA-SEDS"] = len(rows)

    itac_path = config.raw_dir / RAW_FILENAMES["SRC-DOE-ITAC"]
    if itac_path.exists():
        rows = ingest_doe_itac(
            itac_path,
            min_fy=config.doe_itac_min_fy,
            max_fy=config.doe_itac_max_fy,
        )
        all_records.extend(rows)
        counts["SRC-DOE-ITAC"] = len(rows)

    if config.xai4heat_csv and config.xai4heat_csv.exists():
        rows = ingest_xai4heat_csv(config.xai4heat_csv)
        all_records.extend(rows)
        counts["SRC-XAI4HEAT"] = len(rows)
    else:
        xai_zip = config.raw_dir / RAW_FILENAMES["SRC-XAI4HEAT"]
        if xai_zip.exists():
            rows = ingest_xai4heat_zip(xai_zip)
            all_records.extend(rows)
            counts["SRC-XAI4HEAT"] = len(rows)

    if config.heapo_csv and config.heapo_csv.exists():
        rows = ingest_heapo_csv(config.heapo_csv)
        all_records.extend(rows)
        counts["SRC-HEAPO"] = len(rows)

    if config.nrel_thermal_csv and config.nrel_thermal_csv.exists():
        rows = ingest_nrel_thermal_csv(config.nrel_thermal_csv, sink_c=config.sink_c)
        all_records.extend(rows)
        counts["SRC-NREL-THERM"] = len(rows)
    else:
        nrel_tar = config.raw_dir / RAW_FILENAMES["SRC-NREL-THERM"]
        if nrel_tar.exists():
            rows = ingest_nrel_thermal_archive(nrel_tar, sink_c=config.sink_c)
            all_records.extend(rows)
            counts["SRC-NREL-THERM"] = len(rows)

    return all_records, counts
