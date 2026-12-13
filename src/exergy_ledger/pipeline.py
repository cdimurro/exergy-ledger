"""End-to-end Exergy Ledger ETL pipeline with V01-V18 release gate and reports."""

from __future__ import annotations

import csv
import hashlib
import json
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .chains import build_chain_views
from .companion_defaults import populate_open_companions
from .constants import CANONICAL_T0_C, SPEC_VERSION
from .excel_export import export_excel_v02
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
from .models import LedgerRecord, ValidationReport
from .recompute import recompute_records_t0
from .reports import write_pipeline_reports
from .storage import write_csv, write_jsonl, write_parquet, write_sqlite
from .validation import filter_public_release, validate_records
from .vocab import load_sources, source_index
from .web_export import export_web_bundle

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


@dataclass
class PipelineConfig:
    """Configuration for a reproducible Exergy Ledger build."""

    raw_dir: Path
    output_dir: Path
    sink_c: float = CANONICAL_T0_C
    ember_years: tuple[int, ...] | None = (2022, 2023, 2024, 2025)
    eurostat_years: tuple[int, ...] | None = (2022, 2023, 2024)
    seds_years: tuple[int, ...] | None = (2022, 2023, 2024)
    doe_itac_min_fy: int = 2020
    doe_itac_max_fy: int | None = 2026
    include_ember_regions: bool = False
    include_reference_physics: bool = True
    xai4heat_csv: Path | None = None
    heapo_csv: Path | None = None
    nrel_thermal_csv: Path | None = None
    export_excel: bool = True
    excel_max_rows: int = 500
    export_reports: bool = True
    web_dir: Path | None = None
    strict_release_gate: bool = True
    download_missing: bool = False


@dataclass
class BuildResult:
    """Summary of a completed Exergy Ledger pipeline build."""

    records_total: int
    records_published: int
    chains_count: int
    sink_c: float
    sources_ingested: dict[str, int]
    validation_report: ValidationReport
    artifacts: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "spec_version": SPEC_VERSION,
            "sink_c": self.sink_c,
            "records_total": self.records_total,
            "records_published": self.records_published,
            "chains_count": self.chains_count,
            "sources_ingested": self.sources_ingested,
            "validation": self.validation_report.to_dict(),
            "artifacts": self.artifacts,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_open_raw_files(
    raw_dir: Path, source_ids: tuple[str, ...] = tuple(RAW_FILENAMES)
) -> dict[str, Path]:
    """Download missing open-license seed datasets from verified URLs in sources.json."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    idx = source_index()
    paths: dict[str, Path] = {}
    for sid in source_ids:
        fname = RAW_FILENAMES[sid]
        dest = raw_dir / fname
        if not dest.exists():
            url = idx[sid].get("download_url")
            if not url:
                continue
            req = urllib.request.Request(
                url, headers={"User-Agent": "exergy-ledger/0.2"}
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                dest.write_bytes(resp.read())
        paths[sid] = dest
    return paths


def _write_chains_csv(records: list[LedgerRecord], path: Path) -> tuple[Path, int]:
    chains = [c.to_flat_dict() for c in build_chain_views(records)]
    path.parent.mkdir(parents=True, exist_ok=True)
    if chains:
        fieldnames = list(chains[0].keys())
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(chains)
    return path, len(chains)


def _select_excel_sample(
    records: list[LedgerRecord], max_rows: int
) -> list[LedgerRecord]:
    """Prioritize reference physics, F3 telemetry, and multi-source empirical rows."""
    buckets = (
        [r for r in records if r.source_id == "SRC-REF-PHYSICS"],
        [r for r in records if r.fidelity_tier == "F3"],
        [r for r in records if r.source_id == "SRC-IHEU" and r.geo_code == "EU27"],
        [
            r
            for r in records
            if r.source_id == "SRC-EGRID" and r.geo_scheme in {"ISO3166-1-a3", "eGRID"}
        ],
        [
            r
            for r in records
            if r.source_id == "SRC-EUROSTAT"
            and r.geo_code in {"EU27", "DEU", "FRA"}
            and r.period_start == "2024-01-01"
        ][:60],
        [
            r
            for r in records
            if r.source_id == "SRC-EIA-SEDS" and r.period_start == "2024-01-01"
        ][:60],
        [r for r in records if r.source_id == "SRC-DOE-ITAC"][:60],
        [
            r
            for r in records
            if r.source_id == "SRC-EMBER" and r.period_start == "2024-01-01"
        ],
        records,
    )
    seen: set[str] = set()
    sample: list[LedgerRecord] = []
    for bucket in buckets:
        for rec in bucket:
            if rec.record_id in seen:
                continue
            seen.add(rec.record_id)
            sample.append(rec)
            if len(sample) >= max_rows:
                return sample
    return sample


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


def run_build(config: PipelineConfig) -> BuildResult:
    """Execute full Layer 1 -> 2 -> 3 -> 4 ingestion, validation, and publication."""
    if config.download_missing:
        ensure_open_raw_files(config.raw_dir)

    all_records, source_counts = _ingest_all(config)
    total_ingested = len(all_records)
    to_publish = (
        filter_public_release(all_records)
        if config.strict_release_gate
        else all_records
    )
    validated, report = validate_records(
        to_publish,
        release_mode=config.strict_release_gate,
        annotate=True,
    )
    if config.strict_release_gate and not report.ok:
        sample_errs = "; ".join(
            f"{i.rule_id}({i.record_id or i.chain_id}): {i.message}"
            for i in report.issues
            if i.severity == "error"
        )[:600]
        raise RuntimeError(
            f"Release gate failed with {report.failed} failing rows: {sample_errs}"
        )

    out = config.output_dir
    out.mkdir(parents=True, exist_ok=True)
    sources_meta = load_sources()

    artifacts: dict[str, str] = {}
    sqlite_path = write_sqlite(validated, sources_meta, out / "exergy_ledger.sqlite")
    artifacts["sqlite"] = str(sqlite_path)
    # Additive companion tables (materials, biosphere) live beside the core
    # tables in the same database and never touch records or the release gates.
    companion_counts = populate_open_companions(sqlite_path)
    artifacts["csv"] = str(write_csv(validated, out / "exergy_ledger.csv"))
    artifacts["jsonl"] = str(write_jsonl(validated, out / "exergy_ledger.jsonl"))
    chains_path, chains_count = _write_chains_csv(
        validated, out / "exergy_ledger_chains.csv"
    )
    artifacts["chains_csv"] = str(chains_path)

    pq_path: Path | None = None
    try:
        pq_path = write_parquet(validated, out / "exergy_ledger.parquet")
        artifacts["parquet"] = str(pq_path)
    except ImportError:
        pass

    if config.export_excel:
        try:
            sample = _select_excel_sample(validated, config.excel_max_rows)
            xlsx_path = export_excel_v02(
                sample,
                out / f"exergy_ledger_physical_schema_v{SPEC_VERSION}.xlsx",
                sources=sources_meta,
                max_data_rows=config.excel_max_rows,
                sink_c=config.sink_c,
            )
            artifacts["excel"] = str(xlsx_path)
        except ImportError:
            pass

    scenario_artifacts: dict[str, str] = {}
    if config.export_reports:
        write_pipeline_reports(validated, out, artifacts, scenario_artifacts)
        artifacts.update(scenario_artifacts)

    if config.web_dir is not None:
        export_web_bundle(sqlite_path, config.web_dir, parquet_path=pq_path)
        artifacts["web_bundle"] = str(
            Path(config.web_dir) / "data" / "explorer_bundle.json"
        )

    sources_out = out / "sources.json"
    sources_out.write_text(json.dumps(sources_meta, indent=2) + "\n", encoding="utf-8")
    artifacts["sources"] = str(sources_out)

    verified_keys = [k for k in artifacts if k not in scenario_artifacts]
    manifest = {
        "spec_version": SPEC_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "canonical_t0_c": config.sink_c,
        "records_total": total_ingested,
        "records_published": len(validated),
        "chains_count": chains_count,
        "sources_ingested": source_counts,
        "by_stage": dict(Counter(r.stage for r in validated)),
        "by_fidelity_tier": dict(Counter(r.fidelity_tier for r in validated)),
        "by_evidence_class": dict(Counter(r.evidence_class for r in validated)),
        "by_qa_status": dict(Counter(r.qa_status for r in validated)),
        "companion_counts": companion_counts,
        "verified_core_artifacts": verified_keys,
        "modeled_scenario_artifacts": sorted(scenario_artifacts),
        "validation_summary": {
            "ok": report.ok,
            "passed": report.passed,
            "warned": report.warned,
            "failed": report.failed,
            "error_count": sum(1 for i in report.issues if i.severity == "error"),
            "warning_count": sum(1 for i in report.issues if i.severity == "warn"),
        },
        "artifact_sha256": {k: _sha256_file(Path(p)) for k, p in artifacts.items()},
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    artifacts["manifest"] = str(manifest_path)

    return BuildResult(
        records_total=total_ingested,
        records_published=len(validated),
        chains_count=chains_count,
        sink_c=config.sink_c,
        sources_ingested=source_counts,
        validation_report=report,
        artifacts=artifacts,
    )
