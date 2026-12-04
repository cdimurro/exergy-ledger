"""Typed data models for Exergy Ledger v0.2 physical-state records and chains."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

from .constants import SPEC_VERSION, STAGE_ORDER, normalize_method_id

RECORD_COLUMNS: tuple[str, ...] = (
    "record_id",
    "chain_id",
    "stage",
    "stage_order",
    "stream_id",
    "spec_version",
    "geo_code",
    "geo_scheme",
    "facility_id",
    "sector_code",
    "sector_scheme",
    "end_use",
    "period_start",
    "period_end",
    "stream_type",
    "carrier",
    "energy_basis",
    "primary_equivalence_method",
    "device_type",
    "energy_value",
    "energy_unit",
    "energy_mwh",
    "energy_value_low",
    "energy_value_high",
    "source_c",
    "source_c_min",
    "source_c_max",
    "return_c",
    "sink_c",
    "cold_service_c",
    "ambient_sink_c",
    "pressure_bar_abs",
    "phase",
    "temperature_basis",
    "boundary_type",
    "boundary_note",
    "operating_basis",
    "exergy_method_id",
    "fx",
    "fx_low",
    "fx_high",
    "fx_high_open",
    "accessible_exergy_mwh",
    "accessible_exergy_mwh_low",
    "accessible_exergy_mwh_high",
    "fidelity_tier",
    "notation",
    "plain_gloss",
    "evidence_class",
    "source_id",
    "source_record_ref",
    "source_value",
    "source_unit",
    "source_label",
    "transform_id",
    "transform_params",
    "license",
    "redistributable",
    "retrieved_date",
    "source_sha256",
    "data_quality_flag",
    "qa_status",
    "qa_notes",
)

_FLOAT_FIELDS: frozenset[str] = frozenset(
    {
        "energy_value",
        "energy_mwh",
        "energy_value_low",
        "energy_value_high",
        "source_c",
        "source_c_min",
        "source_c_max",
        "return_c",
        "sink_c",
        "cold_service_c",
        "ambient_sink_c",
        "pressure_bar_abs",
        "fx",
        "fx_low",
        "fx_high",
        "accessible_exergy_mwh",
        "accessible_exergy_mwh_low",
        "accessible_exergy_mwh_high",
        "source_value",
    }
)


@dataclass
class LedgerRecord:
    """One stream at one energy stage in the four-layer Exergy Ledger."""

    # A. Identity & linkage
    record_id: str
    chain_id: str
    stage: str
    stage_order: int = 0
    stream_id: str | None = None
    spec_version: str = SPEC_VERSION

    # B. Scope
    geo_code: str = ""
    geo_scheme: str = "ISO3166-1-a3"
    facility_id: str | None = None
    sector_code: str = ""
    sector_scheme: str = "ISIC4"
    end_use: str | None = None
    period_start: str = ""
    period_end: str = ""

    # C. Carrier & stream
    stream_type: str = ""
    carrier: str = ""
    energy_basis: str = "NA"
    primary_equivalence_method: str | None = None
    device_type: str | None = None

    # D. Quantity (energy_value is nullable at stage='applied' for exergy-only tasks)
    energy_value: float | None = None
    energy_unit: str | None = None
    energy_mwh: float | None = None
    energy_value_low: float | None = None
    energy_value_high: float | None = None

    # E. Physical state
    source_c: float | None = None
    source_c_min: float | None = None
    source_c_max: float | None = None
    return_c: float | None = None
    sink_c: float | None = None
    cold_service_c: float | None = None
    ambient_sink_c: float | None = None
    pressure_bar_abs: float | None = None
    phase: str | None = None
    temperature_basis: str | None = None

    # F. Boundary & basis
    boundary_type: str = "sector_aggregate"
    boundary_note: str | None = None
    operating_basis: str = "annual_average"

    # G. Quality (Layer 3 derived) & Presentation (Layer 4 derived)
    exergy_method_id: str = "not_computed.f0.v1"
    fx: float | None = None
    fx_low: float | None = None
    fx_high: float | None = None
    fx_high_open: bool = False
    accessible_exergy_mwh: float | None = None
    accessible_exergy_mwh_low: float | None = None
    accessible_exergy_mwh_high: float | None = None
    fidelity_tier: str = "F0"
    notation: str | None = None
    plain_gloss: str | None = None

    # H. Evidence & provenance (Layer 1 immutable)
    evidence_class: str = "Reported"
    source_id: str = ""
    source_record_ref: str = ""
    source_value: float | None = None
    source_unit: str | None = None
    source_label: str | None = None
    transform_id: str | None = None
    transform_params: str | None = None
    license: str = ""
    redistributable: str = "N"
    retrieved_date: str = ""
    source_sha256: str | None = None
    data_quality_flag: str = "ok"
    qa_status: str = "unchecked"
    qa_notes: str | None = None

    def __post_init__(self) -> None:
        if self.stage in STAGE_ORDER and self.stage_order == 0:
            self.stage_order = STAGE_ORDER[self.stage]
        self.exergy_method_id = normalize_method_id(self.exergy_method_id)

    def parsed_transform_params(self) -> dict[str, Any]:
        """Decode JSON transform_params if present."""
        if not self.transform_params:
            return {}
        try:
            loaded = json.loads(self.transform_params)
            return loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            return {}

    def to_dict(self) -> dict[str, Any]:
        """Serialize record in exact schema column order."""
        raw = asdict(self)
        return {col: raw[col] for col in RECORD_COLUMNS}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LedgerRecord:
        """Construct a LedgerRecord from a dictionary or CSV row."""
        kwargs: dict[str, Any] = {}
        for col in RECORD_COLUMNS:
            val = data.get(col)
            if val == "":
                val = None
            if col == "stage_order":
                kwargs[col] = int(val) if val is not None else 0
            elif col == "fx_high_open":
                if isinstance(val, bool):
                    kwargs[col] = val
                elif isinstance(val, str):
                    kwargs[col] = val.strip().lower() in {"true", "1", "yes", "y"}
                else:
                    kwargs[col] = bool(val) if val is not None else False
            elif col in _FLOAT_FIELDS:
                kwargs[col] = float(val) if val is not None else None
            elif val is not None:
                kwargs[col] = val
        return cls(**kwargs)


@dataclass(frozen=True)
class ValidationIssue:
    """One validation finding from rules V01 through V18."""

    rule_id: str
    severity: str  # "error" or "warn"
    record_id: str | None
    chain_id: str | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    """Summary of a batch validation run."""

    total_records: int
    passed: int
    warned: int
    failed: int
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failed == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "total_records": self.total_records,
            "passed": self.passed,
            "warned": self.warned,
            "failed": self.failed,
            "error_count": sum(1 for i in self.issues if i.severity == "error"),
            "warning_count": sum(1 for i in self.issues if i.severity == "warn"),
            "issues": [i.to_dict() for i in self.issues],
        }
