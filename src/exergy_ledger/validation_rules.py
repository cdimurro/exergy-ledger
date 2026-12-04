"""Row-level validation checks (V01, V02, V05-V11, V14-V18) for Exergy Ledger v0.2."""

from __future__ import annotations

import math
from datetime import date

from .constants import (
    CANONICAL_METHODS,
    STAGE_ORDER,
    UNIT_TO_MWH,
    extract_unit_prefix,
    to_mwh,
)
from .models import LedgerRecord, ValidationIssue
from .quality import compute_quality
from .vocab import load_vocab


def _parse_iso_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def _rel_close(
    a: float, b: float, rel_tol: float = 0.001, abs_tol: float = 1e-6
) -> bool:
    return math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol)


def validate_row(
    rec: LedgerRecord, *, release_mode: bool = False
) -> list[ValidationIssue]:
    """Run all row-level rules (V01, V02, V05-V11, V14-V18) on one record."""
    issues: list[ValidationIssue] = []
    vocab = load_vocab()
    rid, cid = rec.record_id, rec.chain_id

    def add(rule: str, sev: str, msg: str) -> None:
        issues.append(ValidationIssue(rule, sev, rid, cid, msg))

    # V01: Required & conditional fields
    for fname in (
        "record_id",
        "chain_id",
        "stage",
        "spec_version",
        "geo_code",
        "geo_scheme",
        "sector_code",
        "sector_scheme",
        "period_start",
        "period_end",
        "stream_type",
        "carrier",
        "energy_basis",
        "boundary_type",
        "operating_basis",
        "exergy_method_id",
        "fidelity_tier",
        "evidence_class",
        "source_id",
        "source_record_ref",
        "license",
        "redistributable",
        "retrieved_date",
        "data_quality_flag",
    ):
        if not getattr(rec, fname):
            add("V01", "error", f"required field {fname!r} is blank")

    exergy_only_applied = (
        rec.stage == "applied" and rec.exergy_method_id == "applied.exergy_only.v1"
    )
    if not exergy_only_applied:
        if rec.energy_value is None or not rec.energy_unit:
            add(
                "V01",
                "error",
                "energy_value and energy_unit are required unless applied.exergy_only.v1",
            )
    else:
        if rec.accessible_exergy_mwh is None:
            add("V01", "error", "applied.exergy_only.v1 requires accessible_exergy_mwh")

    if rec.stage in {"useful", "applied"} and not rec.end_use:
        add("V01", "error", f"end_use is required at stage={rec.stage!r}")
    if (
        rec.stream_type == "fuel"
        and rec.carrier != "fuel_unspecified"
        and rec.energy_basis not in {"HHV", "LHV"}
    ):
        add("V01", "error", "named fuel stream requires energy_basis HHV or LHV")
    if rec.stream_type == "cooling" and (
        rec.cold_service_c is None or rec.ambient_sink_c is None
    ):
        add("V01", "error", "cooling stream requires cold_service_c and ambient_sink_c")
    if (
        rec.stage == "primary"
        and rec.stream_type != "fuel"
        and not rec.primary_equivalence_method
    ):
        add(
            "V01",
            "error",
            "non-combustible primary row requires primary_equivalence_method",
        )

    # V02: Stage and stage_order
    if rec.stage not in STAGE_ORDER:
        add("V02", "error", f"invalid stage {rec.stage!r}")
    elif rec.stage_order != STAGE_ORDER[rec.stage]:
        add(
            "V02",
            "error",
            f"stage_order {rec.stage_order} does not match stage {rec.stage!r}",
        )

    # V05: Unit and carrier match
    if rec.energy_unit:
        prefix = extract_unit_prefix(rec.energy_unit)
        if prefix not in UNIT_TO_MWH:
            add("V05", "error", f"unsupported energy_unit prefix {prefix!r}")
        if rec.stream_type == "fuel" and rec.energy_basis in {"HHV", "LHV"}:
            other = "LHV" if rec.energy_basis == "HHV" else "HHV"
            if f"_{other}_" in rec.energy_unit:
                add(
                    "V05",
                    "error",
                    f"energy_unit {rec.energy_unit!r} conflicts with energy_basis {rec.energy_basis!r}",
                )
        if rec.stream_type == "electricity" and not rec.energy_unit.endswith("_e"):
            add(
                "V05",
                "error",
                f"electricity row must use _e suffix, got {rec.energy_unit!r}",
            )

    # V06: Reported rows reproducible
    if rec.evidence_class == "Reported" and not exergy_only_applied:
        if rec.source_value is None or not rec.source_unit:
            add("V06", "error", "Reported row requires source_value and source_unit")
        elif rec.energy_mwh is not None:
            try:
                expected_mwh = to_mwh(rec.source_value, rec.source_unit)
                if not _rel_close(
                    expected_mwh, rec.energy_mwh, rel_tol=0.001, abs_tol=1e-6
                ):
                    add(
                        "V06",
                        "error",
                        f"source_value converts to {expected_mwh:.6g} MWh != energy_mwh {rec.energy_mwh:.6g}",
                    )
            except ValueError as exc:
                add("V06", "error", f"source_unit conversion failed: {exc}")

    # V07: Derived rows and lookup methods documented
    if rec.evidence_class == "Derived" and not rec.transform_id:
        add("V07", "error", "Derived row requires transform_id")
    if rec.exergy_method_id == "fuel.reference_factor.v1" and not rec.transform_id:
        add(
            "V07",
            "error",
            "fuel.reference_factor.v1 lookup requires transform_id citation",
        )

    # V18: Substitution primary-energy guard (checked before V08/V09)
    if rec.primary_equivalence_method == "substitution":
        has_quality = any(
            v is not None
            for v in (
                rec.fx,
                rec.fx_low,
                rec.fx_high,
                rec.accessible_exergy_mwh,
                rec.accessible_exergy_mwh_low,
                rec.accessible_exergy_mwh_high,
            )
        )
        if has_quality:
            add(
                "V18",
                "error",
                "substitution primary energy is counterfactual and must not carry fx or exergy",
            )

    # V08: Bounded rows complete (supports open-ended upper bins via fx_high_open)
    if rec.evidence_class == "Bounded":
        if rec.fx is not None:
            add("V08", "error", "Bounded row must keep point fx blank")
        if rec.stream_type == "heat":
            if rec.source_c_min is None:
                add("V08", "error", "Bounded thermal row requires source_c_min")
            elif rec.source_c_max is not None and rec.source_c_min >= rec.source_c_max:
                add(
                    "V08",
                    "error",
                    "Bounded thermal row requires source_c_min < source_c_max",
                )
            if rec.source_c_max is None and not rec.fx_high_open:
                add(
                    "V08",
                    "error",
                    "open-ended Bounded row (source_c_max blank) must set fx_high_open=True",
                )
        if rec.fx_low is None:
            add("V08", "error", "Bounded row requires fx_low")
        elif rec.fx_high is not None and rec.fx_low > rec.fx_high:
            add("V08", "error", "Bounded row requires fx_low <= fx_high")

    # V09 & V10: Recomputable fx and quality identity
    if rec.exergy_method_id not in CANONICAL_METHODS:
        add("V09", "error", f"unknown exergy_method_id {rec.exergy_method_id!r}")
    elif (
        rec.primary_equivalence_method != "substitution"
        and rec.exergy_method_id
        not in {
            "applied.exergy_only.v1",
            "not_computed.f0.v1",
            "other.documented.v1",
        }
    ):
        try:
            recomp = compute_quality(rec)
            if (
                rec.fx is not None
                and recomp.fx is not None
                and abs(rec.fx - recomp.fx) > 0.001
            ):
                add(
                    "V09",
                    "error",
                    f"fx {rec.fx:.5f} differs from recomputed {recomp.fx:.5f}",
                )
            if (
                rec.fx_low is not None
                and recomp.fx_low is not None
                and abs(rec.fx_low - recomp.fx_low) > 0.001
            ):
                add(
                    "V09",
                    "error",
                    f"fx_low {rec.fx_low:.5f} differs from recomputed {recomp.fx_low:.5f}",
                )
            if (
                rec.fx_high is not None
                and recomp.fx_high is not None
                and abs(rec.fx_high - recomp.fx_high) > 0.001
            ):
                add(
                    "V09",
                    "error",
                    f"fx_high {rec.fx_high:.5f} differs from recomputed {recomp.fx_high:.5f}",
                )
        except (ValueError, KeyError) as exc:
            add("V09", "error", f"fx not recomputable: {exc}")

    if rec.energy_mwh is not None and rec.fx is not None:
        expected_x = rec.energy_mwh * rec.fx
        if rec.accessible_exergy_mwh is None or not _rel_close(
            expected_x, rec.accessible_exergy_mwh
        ):
            add(
                "V10",
                "error",
                "accessible_exergy_mwh does not equal energy_mwh * fx within 0.1%",
            )
    if rec.energy_mwh is not None and rec.fx_low is not None:
        expected_lo = rec.energy_mwh * rec.fx_low
        if rec.accessible_exergy_mwh_low is None or not _rel_close(
            expected_lo, rec.accessible_exergy_mwh_low
        ):
            add(
                "V10",
                "error",
                "accessible_exergy_mwh_low does not equal energy_mwh * fx_low within 0.1%",
            )
    if rec.energy_mwh is not None and rec.fx_high is not None:
        expected_hi = rec.energy_mwh * rec.fx_high
        if rec.accessible_exergy_mwh_high is None or not _rel_close(
            expected_hi, rec.accessible_exergy_mwh_high
        ):
            add(
                "V10",
                "error",
                "accessible_exergy_mwh_high does not equal energy_mwh * fx_high within 0.1%",
            )

    # V11: Physical plausibility
    if rec.stream_type == "heat" and rec.sink_c is not None:
        if rec.source_c is not None and rec.source_c < rec.sink_c:
            add(
                "V11",
                "error",
                f"heat source_c ({rec.source_c}) < sink_c ({rec.sink_c})",
            )
        if rec.return_c is not None and rec.source_c is not None:
            if not (rec.sink_c <= rec.return_c <= rec.source_c):
                add("V11", "error", "return_c must lie between sink_c and source_c")
    if (
        rec.stream_type == "cooling"
        and rec.cold_service_c is not None
        and rec.ambient_sink_c is not None
    ):
        if rec.cold_service_c > rec.ambient_sink_c:
            add("V11", "error", "cooling cold_service_c must be <= ambient_sink_c")
    for fx_name, fx_val in (
        ("fx", rec.fx),
        ("fx_low", rec.fx_low),
        ("fx_high", rec.fx_high),
    ):
        if fx_val is not None:
            if fx_val < 0.0:
                add("V11", "error", f"{fx_name} must be nonnegative")
            if (
                rec.stream_type in {"heat", "electricity", "mechanical"}
                and fx_val > 1.0 + 1e-9
            ):
                add(
                    "V11",
                    "error",
                    f"{fx_name} ({fx_val}) exceeds 1.0 for {rec.stream_type}",
                )

    # V14 & V15: Release gates
    if release_mode and rec.redistributable != "Y":
        add(
            "V14",
            "error",
            "non-redistributable row (redistributable='N') blocked from public release",
        )
    if release_mode and (
        rec.data_quality_flag == "example" or rec.record_id.startswith("EXAMPLE-")
    ):
        add("V15", "error", "example placeholder row blocked from public release")

    # V16: Temperature basis (Warn)
    if rec.stream_type == "heat":
        if not rec.temperature_basis:
            add("V16", "warn", "thermal row missing temperature_basis")
        elif rec.temperature_basis == "bin_bounds" and (
            rec.source_c is not None or rec.source_c_min is None
        ):
            add(
                "V16",
                "warn",
                "bin_bounds thermal row should leave source_c blank and populate source_c_min",
            )
        elif rec.temperature_basis == "physics_derived" and (
            rec.pressure_bar_abs is None or not rec.transform_id
        ):
            add(
                "V16",
                "warn",
                "physics_derived thermal row should declare pressure_bar_abs and transform_id",
            )

    # V17: Dates
    d_start = _parse_iso_date(rec.period_start)
    d_end = _parse_iso_date(rec.period_end)
    d_ret = _parse_iso_date(rec.retrieved_date)
    if d_start is None or d_end is None:
        add(
            "V17", "error", "period_start and period_end must be valid YYYY-MM-DD dates"
        )
    elif d_start > d_end:
        add(
            "V17",
            "error",
            f"period_start ({rec.period_start}) > period_end ({rec.period_end})",
        )
    if d_ret is None:
        add("V17", "error", "retrieved_date must be a valid YYYY-MM-DD date")

    if rec.fidelity_tier not in set(vocab["fidelity_tier"]):
        add("V01", "error", f"invalid fidelity_tier {rec.fidelity_tier!r}")
    return issues
