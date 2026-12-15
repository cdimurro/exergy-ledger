"""Configuration for a reproducible Exergy Ledger build."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .constants import CANONICAL_T0_C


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
