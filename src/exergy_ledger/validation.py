"""Batch validation engine implementing rules V01 through V18 and release gating."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from typing import Iterable

from .constants import SECOND_LAW_TOLERANCE, STAGE_ORDER
from .models import LedgerRecord, ValidationIssue, ValidationReport
from .validation_rules import validate_row


def _stage_exergy_bounds(
    rows: list[LedgerRecord],
) -> tuple[float | None, float | None, bool]:
    """Return (lower_bound, upper_bound, has_open_upper) across streams in one stage."""
    has_any = False
    lo = 0.0
    hi = 0.0
    open_hi = False
    for r in rows:
        if r.accessible_exergy_mwh is not None:
            has_any = True
            lo += r.accessible_exergy_mwh
            hi += r.accessible_exergy_mwh
        elif r.accessible_exergy_mwh_low is not None:
            has_any = True
            lo += r.accessible_exergy_mwh_low
            if r.accessible_exergy_mwh_high is not None:
                hi += r.accessible_exergy_mwh_high
            else:
                open_hi = True
                hi += (
                    r.energy_mwh
                    if r.energy_mwh is not None
                    else r.accessible_exergy_mwh_low
                )
    if not has_any:
        return None, None, False
    return lo, hi, open_hi


def validate_records(
    records: Iterable[LedgerRecord],
    *,
    release_mode: bool = False,
    second_law_tolerance: float = SECOND_LAW_TOLERANCE,
    annotate: bool = True,
) -> tuple[list[LedgerRecord], ValidationReport]:
    """Validate all records against rules V01-V18 and optionally update qa_status/qa_notes."""
    recs = [replace(r) for r in records]
    issues: list[ValidationIssue] = []
    record_issues: dict[str, list[ValidationIssue]] = defaultdict(list)

    # Row-level checks (V01, V02, V05-V11, V14-V18) + V03 uniqueness
    seen_record_ids: set[str] = set()
    seen_grains: set[tuple[str, str, str]] = set()
    by_chain: dict[str, list[LedgerRecord]] = defaultdict(list)

    for rec in recs:
        if rec.record_id in seen_record_ids:
            iss = ValidationIssue(
                "V03",
                "error",
                rec.record_id,
                rec.chain_id,
                f"duplicate record_id {rec.record_id!r}",
            )
            issues.append(iss)
            record_issues[rec.record_id].append(iss)
        seen_record_ids.add(rec.record_id)

        grain = (rec.chain_id, rec.stage, rec.stream_id or "")
        if grain in seen_grains:
            iss = ValidationIssue(
                "V03", "error", rec.record_id, rec.chain_id, f"duplicate grain {grain}"
            )
            issues.append(iss)
            record_issues[rec.record_id].append(iss)
        seen_grains.add(grain)

        for iss in validate_row(rec, release_mode=release_mode):
            issues.append(iss)
            record_issues[rec.record_id].append(iss)

        by_chain[rec.chain_id].append(rec)

    # Chain-level checks (V04, V12, V13)
    for chain_id, chain_rows in by_chain.items():
        # V04: Chain consistency
        geos = {r.geo_code for r in chain_rows}
        sectors = {r.sector_code for r in chain_rows}
        starts = {r.period_start for r in chain_rows}
        ends = {r.period_end for r in chain_rows}
        sinks = {r.sink_c for r in chain_rows if r.sink_c is not None}
        if (
            len(geos) > 1
            or len(sectors) > 1
            or len(starts) > 1
            or len(ends) > 1
            or len(sinks) > 1
        ):
            msg = (
                f"inconsistent chain context: geos={sorted(geos)}, sectors={sorted(sectors)}, "
                f"sinks={sorted(sinks)}"
            )
            iss = ValidationIssue("V04", "error", None, chain_id, msg)
            issues.append(iss)
            for r in chain_rows:
                record_issues[r.record_id].append(iss)

        # Group by stage order for V12 (Second law) and V13 (Energy increase)
        by_stage: dict[int, list[LedgerRecord]] = defaultdict(list)
        for r in chain_rows:
            if r.stage in STAGE_ORDER:
                by_stage[STAGE_ORDER[r.stage]].append(r)

        prev_x_hi: float | None = None
        prev_x_stage: str | None = None
        prev_e: float | None = None
        prev_e_stage: str | None = None

        for order in sorted(by_stage):
            stage_rows = by_stage[order]
            stage_name = stage_rows[0].stage

            x_lo, x_hi, _ = _stage_exergy_bounds(stage_rows)
            if x_lo is not None and x_hi is not None:
                if (
                    prev_x_hi is not None
                    and x_lo > prev_x_hi * (1.0 + second_law_tolerance) + 1e-9
                ):
                    msg = (
                        f"second-law check failed: {stage_name} exergy lower bound ({x_lo:.4g} MWh_ex) "
                        f"exceeds {prev_x_stage} upper bound ({prev_x_hi:.4g} MWh_ex)"
                    )
                    iss = ValidationIssue("V12", "warn", None, chain_id, msg)
                    issues.append(iss)
                    for r in stage_rows:
                        record_issues[r.record_id].append(iss)
                prev_x_hi = x_hi
                prev_x_stage = stage_name

            energies = [r.energy_mwh for r in stage_rows if r.energy_mwh is not None]
            if energies:
                stage_e = sum(energies)
                has_ambient_device = any(
                    r.device_type in {"heat_pump", "chiller"} for r in stage_rows
                )
                if (
                    prev_e is not None
                    and stage_e > prev_e * (1.0 + second_law_tolerance) + 1e-9
                    and not has_ambient_device
                ):
                    msg = (
                        f"energy increases from {prev_e_stage} ({prev_e:.4g} MWh) to "
                        f"{stage_name} ({stage_e:.4g} MWh) without heat_pump/chiller ambient input"
                    )
                    iss = ValidationIssue("V13", "warn", None, chain_id, msg)
                    issues.append(iss)
                    for r in stage_rows:
                        record_issues[r.record_id].append(iss)
                prev_e = stage_e
                prev_e_stage = stage_name

    passed = warned = failed = 0
    for rec in recs:
        r_iss = record_issues.get(rec.record_id, [])
        has_err = any(i.severity == "error" for i in r_iss)
        has_warn = any(i.severity == "warn" for i in r_iss)
        status = "fail" if has_err else ("warn" if has_warn else "pass")
        if status == "fail":
            failed += 1
        elif status == "warn":
            warned += 1
        else:
            passed += 1
        if annotate:
            rec.qa_status = status
            rec.qa_notes = (
                "; ".join(f"{i.rule_id}: {i.message}" for i in r_iss) if r_iss else None
            )

    return recs, ValidationReport(
        total_records=len(recs),
        passed=passed,
        warned=warned,
        failed=failed,
        issues=issues,
    )


def filter_public_release(records: Iterable[LedgerRecord]) -> list[LedgerRecord]:
    """Enforce V14 (redistributable='Y') and V15 (no example rows) for public export."""
    return [
        r
        for r in records
        if r.redistributable == "Y"
        and r.data_quality_flag != "example"
        and not r.record_id.startswith("EXAMPLE-")
    ]
