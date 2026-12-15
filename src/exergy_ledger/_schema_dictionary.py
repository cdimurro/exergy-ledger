"""Per-column schema dictionary rows for the Excel workbook."""

from __future__ import annotations

from .models import RECORD_COLUMNS

SCHEMA_FIELD_GROUPS: dict[str, tuple[str, str, str]] = {
    "record_id": ("A. Identity", "Required", "Unique row identifier"),
    "chain_id": ("A. Identity", "Required", "Links stages of one energy flow"),
    "stage": (
        "A. Identity",
        "Required",
        "primary | secondary | final | useful | applied",
    ),
    "stage_order": ("A. Identity", "Derived", "Numeric stage order 1..5"),
    "stream_id": (
        "A. Identity",
        "Optional",
        "Disambiguates parallel streams in one stage",
    ),
    "spec_version": ("A. Identity", "Required", "Schema version (0.2)"),
    "geo_code": ("B. Scope", "Required", "ISO3 / ISO2-sub / FIPS / eGRID / REF"),
    "geo_scheme": ("B. Scope", "Required", "Geography coding standard"),
    "facility_id": ("B. Scope", "Optional", "Site or asset identifier (F3 telemetry)"),
    "sector_code": ("B. Scope", "Required", "ISIC4 / NAICS / NACE2 / custom code"),
    "sector_scheme": ("B. Scope", "Required", "Sector taxonomy"),
    "end_use": ("B. Scope", "Conditional", "Required at useful and applied stages"),
    "period_start": ("B. Scope", "Required", "ISO start date YYYY-MM-DD"),
    "period_end": ("B. Scope", "Required", "ISO end date YYYY-MM-DD"),
    "stream_type": ("C. Carrier", "Required", "Physical stream class"),
    "carrier": (
        "C. Carrier",
        "Required",
        "Carrier code aligned with quantity-and-quality",
    ),
    "energy_basis": ("C. Carrier", "Required", "HHV | LHV | NA"),
    "primary_equivalence_method": (
        "C. Carrier",
        "Conditional",
        "Required for non-combustible primary rows; substitution blocks fx (V18)",
    ),
    "device_type": (
        "C. Carrier",
        "Optional",
        "Conversion device (heat_pump, boiler, chiller, ...)",
    ),
    "energy_value": (
        "D. Quantity",
        "Conditional",
        "Quantity in energy_unit; nullable for applied.exergy_only.v1",
    ),
    "energy_unit": (
        "D. Quantity",
        "Conditional",
        "Unit with carrier suffix (MWh_e, TWh_th, MWh_HHV_CH4)",
    ),
    "energy_mwh": ("D. Quantity", "Derived", "Normalized energy in MWh"),
    "energy_value_low": ("D. Quantity", "Optional", "Lower energy uncertainty bound"),
    "energy_value_high": ("D. Quantity", "Optional", "Upper energy uncertainty bound"),
    "source_c": (
        "E. State",
        "Conditional",
        "Supply / isothermal source temperature (C)",
    ),
    "source_c_min": ("E. State", "Conditional", "Lower temperature bin bound (C)"),
    "source_c_max": (
        "E. State",
        "Conditional",
        "Upper temperature bin bound (C); blank for open >1000 C bins",
    ),
    "return_c": (
        "E. State",
        "Conditional",
        "Return temperature (C) for sensible streams",
    ),
    "sink_c": (
        "E. State",
        "Conditional",
        "Reference / dead-state temperature T0 (C), canonical 20.0 C",
    ),
    "cold_service_c": (
        "E. State",
        "Conditional",
        "Cold delivery temperature (C) for cooling streams",
    ),
    "ambient_sink_c": (
        "E. State",
        "Conditional",
        "Ambient rejection temperature (C) for cooling streams",
    ),
    "pressure_bar_abs": (
        "E. State",
        "Optional",
        "Absolute pressure (bar) for phase-derived states",
    ),
    "phase": ("E. State", "Optional", "liquid | vapor | two_phase | gas | solid"),
    "temperature_basis": (
        "E. State",
        "Conditional",
        "How temperature was obtained (measured, setpoint, bin_bounds, ...)",
    ),
    "boundary_type": ("F. Boundary", "Required", "Measurement boundary"),
    "boundary_note": (
        "F. Boundary",
        "Optional",
        "Allocation, CHP, or boundary assumptions",
    ),
    "operating_basis": (
        "F. Boundary",
        "Required",
        "annual_average | measured_interval | reference_physical | ...",
    ),
    "exergy_method_id": (
        "G. Quality",
        "Required",
        "Canonical quantity-and-quality 0.13.3 method ID",
    ),
    "fx": (
        "G. Quality",
        "Derived",
        "Point exergy factor (blank for Bounded or F0/substitution)",
    ),
    "fx_low": ("G. Quality", "Derived", "Lower exergy factor bound (Bounded rows)"),
    "fx_high": (
        "G. Quality",
        "Derived",
        "Upper exergy factor bound (blank when fx_high_open=True)",
    ),
    "fx_high_open": (
        "G. Quality",
        "Derived",
        "TRUE when upper temperature bin is open-ended (e.g. >1000 C)",
    ),
    "accessible_exergy_mwh": (
        "G. Quality",
        "Derived",
        "Point accessible exergy (MWh_ex)",
    ),
    "accessible_exergy_mwh_low": (
        "G. Quality",
        "Derived",
        "Lower accessible exergy bound (MWh_ex)",
    ),
    "accessible_exergy_mwh_high": (
        "G. Quality",
        "Derived",
        "Upper accessible exergy bound (MWh_ex)",
    ),
    "fidelity_tier": ("G. Quality", "Required", "F0..F4 state fidelity tier"),
    "notation": ("G. Presentation", "Derived", "Self-verifying exergy notation string"),
    "plain_gloss": (
        "G. Presentation",
        "Derived",
        "Plain-language one-sentence thermodynamic summary",
    ),
    "evidence_class": ("H. Provenance", "Required", "Reported | Derived | Bounded"),
    "source_id": ("H. Provenance", "Required", "Foreign key to Sources tab"),
    "source_record_ref": (
        "H. Provenance",
        "Required",
        "Exact row/sheet/cell citation in raw file",
    ),
    "source_value": ("H. Provenance", "Conditional", "Immutable Layer-1 raw number"),
    "source_unit": ("H. Provenance", "Conditional", "Immutable Layer-1 raw unit"),
    "source_label": ("H. Provenance", "Optional", "Verbatim source category label"),
    "transform_id": ("H. Provenance", "Conditional", "Versioned transform identifier"),
    "transform_params": ("H. Provenance", "Optional", "JSON transform metadata"),
    "license": (
        "H. Provenance",
        "Required",
        "SPDX or public-domain license identifier",
    ),
    "redistributable": (
        "H. Provenance",
        "Required",
        "Y or N (V14 public release gate)",
    ),
    "retrieved_date": ("H. Provenance", "Required", "ISO download/generation date"),
    "source_sha256": (
        "H. Provenance",
        "Optional",
        "SHA-256 fingerprint of raw source file",
    ),
    "data_quality_flag": (
        "H. Provenance",
        "Required",
        "ok | reference_calculation | source_estimate | example | ...",
    ),
    "qa_status": ("H. Provenance", "Derived", "unchecked | pass | warn | fail"),
    "qa_notes": ("H. Provenance", "Derived", "Validation diagnostics"),
}


def schema_dictionary_rows() -> list[tuple[int, str, str, str, str]]:
    """Return ordered schema documentation tuples for all 63 v0.2 columns."""
    out = []
    for idx, col in enumerate(RECORD_COLUMNS, start=1):
        grp, req, desc = SCHEMA_FIELD_GROUPS.get(col, ("Other", "Optional", ""))
        out.append((idx, col, grp, req, desc))
    return out
