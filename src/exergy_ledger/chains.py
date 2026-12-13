"""Interval-aware multi-stage Chain View aggregator with second-law checks."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .constants import SECOND_LAW_TOLERANCE, STAGE_ORDER
from .models import LedgerRecord


@dataclass(frozen=True)
class StageAggregate:
    """Aggregated energy and exergy (point + interval) at one stage of a chain."""

    stage: str
    energy_mwh: float | None
    exergy_mwh_point: float | None
    exergy_mwh_low: float | None
    exergy_mwh_high: float | None
    fx_effective: float | None
    fx_low_effective: float | None
    fx_high_effective: float | None
    has_bounded: bool
    has_open_upper_bound: bool
    record_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ChainSummary:
    """Side-by-side primary -> secondary -> final -> useful -> applied chain view."""

    chain_id: str
    geo_code: str
    sector_code: str
    end_use: str | None
    period_start: str
    period_end: str
    source_id: str
    data_quality_flag: str
    stages: dict[str, StageAggregate]
    exergy_retained_final_to_useful: float | None
    exergy_retained_final_to_applied: float | None
    exergy_retained_primary_to_applied: float | None
    second_law_check: str  # "OK" | "CHECK" | "n/a"

    def to_flat_dict(self) -> dict[str, Any]:
        """Flatten chain summary for SQLite/CSV/Excel Chain_View export."""
        row: dict[str, Any] = {
            "chain_id": self.chain_id,
            "geo_code": self.geo_code,
            "sector_code": self.sector_code,
            "end_use": self.end_use,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "source_id": self.source_id,
            "data_quality_flag": self.data_quality_flag,
            "stage_count": len(self.stages),
        }
        for stage in ("primary", "secondary", "final", "useful", "applied"):
            agg = self.stages.get(stage)
            row[f"{stage}_energy_mwh"] = agg.energy_mwh if agg else None
            row[f"{stage}_fx"] = agg.fx_effective if agg else None
            row[f"{stage}_exergy_mwh"] = agg.exergy_mwh_point if agg else None
            row[f"{stage}_exergy_mwh_low"] = agg.exergy_mwh_low if agg else None
            row[f"{stage}_exergy_mwh_high"] = agg.exergy_mwh_high if agg else None
            row[f"{stage}_has_open_upper"] = agg.has_open_upper_bound if agg else False
        row["exergy_retained_final_to_useful"] = self.exergy_retained_final_to_useful
        row["exergy_retained_final_to_applied"] = self.exergy_retained_final_to_applied
        row["exergy_retained_primary_to_applied"] = (
            self.exergy_retained_primary_to_applied
        )
        row["second_law_check"] = self.second_law_check
        return row


def _aggregate_stage(stage: str, rows: list[LedgerRecord]) -> StageAggregate:
    energies = [r.energy_mwh for r in rows if r.energy_mwh is not None]
    energy_sum = sum(energies) if energies else None

    has_point_only = True
    has_any_ex = False
    has_bounded = False
    has_open = False
    ex_lo = 0.0
    ex_hi = 0.0
    for r in rows:
        if r.accessible_exergy_mwh is not None:
            has_any_ex = True
            ex_lo += r.accessible_exergy_mwh
            ex_hi += r.accessible_exergy_mwh
        elif r.accessible_exergy_mwh_low is not None:
            has_any_ex = True
            has_point_only = False
            has_bounded = True
            ex_lo += r.accessible_exergy_mwh_low
            if r.accessible_exergy_mwh_high is not None:
                ex_hi += r.accessible_exergy_mwh_high
            else:
                has_open = True
                ex_hi += (
                    r.energy_mwh
                    if r.energy_mwh is not None
                    else r.accessible_exergy_mwh_low
                )
        else:
            has_point_only = False

    ex_point = ex_lo if (has_any_ex and has_point_only) else None
    ex_low_out = ex_lo if has_any_ex else None
    ex_high_out = None if (not has_any_ex or has_open) else ex_hi

    fx_eff = (
        (ex_point / energy_sum)
        if (ex_point is not None and energy_sum and energy_sum > 0)
        else None
    )
    fx_lo_eff = (
        (ex_low_out / energy_sum)
        if (ex_low_out is not None and energy_sum and energy_sum > 0)
        else None
    )
    fx_hi_eff = (
        (ex_high_out / energy_sum)
        if (ex_high_out is not None and energy_sum and energy_sum > 0)
        else None
    )

    return StageAggregate(
        stage=stage,
        energy_mwh=energy_sum,
        exergy_mwh_point=ex_point,
        exergy_mwh_low=ex_low_out,
        exergy_mwh_high=ex_high_out,
        fx_effective=fx_eff,
        fx_low_effective=fx_lo_eff,
        fx_high_effective=fx_hi_eff,
        has_bounded=has_bounded,
        has_open_upper_bound=has_open,
        record_count=len(rows),
    )


def _ratio(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or den <= 0.0:
        return None
    return num / den


def build_chain_views(
    records: Iterable[LedgerRecord],
    *,
    second_law_tolerance: float = SECOND_LAW_TOLERANCE,
    min_stages: int = 1,
) -> list[ChainSummary]:
    """Pivot long stage rows into interval-aware ChainSummary objects.

    ``min_stages`` drops chains holding fewer distinct stages, so callers can ask
    for multi-stage chains only (``min_stages=2``) instead of every stub.
    """
    by_chain: dict[str, list[LedgerRecord]] = defaultdict(list)
    for rec in records:
        by_chain[rec.chain_id].append(rec)

    summaries: list[ChainSummary] = []
    for chain_id in sorted(by_chain):
        rows = by_chain[chain_id]
        by_stage: dict[str, list[LedgerRecord]] = defaultdict(list)
        for r in rows:
            by_stage[r.stage].append(r)

        stages: dict[str, StageAggregate] = {
            stage: _aggregate_stage(stage, stage_rows)
            for stage, stage_rows in sorted(
                by_stage.items(), key=lambda kv: STAGE_ORDER.get(kv[0], 99)
            )
        }
        if len(stages) < min_stages:
            continue

        # Second-law monotonicity check across stages with exergy values
        ex_stages = [agg for agg in stages.values() if agg.exergy_mwh_low is not None]
        if len(ex_stages) < 2:
            sl_check = "n/a"
        else:
            sl_check = "OK"
            prev_hi = ex_stages[0].exergy_mwh_high
            if prev_hi is None:
                prev_hi = ex_stages[0].energy_mwh
            for agg in ex_stages[1:]:
                if (
                    prev_hi is not None
                    and agg.exergy_mwh_low is not None
                    and agg.exergy_mwh_low
                    > prev_hi * (1.0 + second_law_tolerance) + 1e-9
                ):
                    sl_check = "CHECK"
                    break
                prev_hi = (
                    agg.exergy_mwh_high
                    if agg.exergy_mwh_high is not None
                    else agg.energy_mwh
                )

        first = rows[0]
        end_use = next((r.end_use for r in rows if r.end_use), None)
        fin = stages.get("final")
        use = stages.get("useful")
        app = stages.get("applied")
        pri = stages.get("primary")

        summaries.append(
            ChainSummary(
                chain_id=chain_id,
                geo_code=first.geo_code,
                sector_code=first.sector_code,
                end_use=end_use,
                period_start=first.period_start,
                period_end=first.period_end,
                source_id=first.source_id,
                data_quality_flag=first.data_quality_flag,
                stages=stages,
                exergy_retained_final_to_useful=_ratio(
                    use.exergy_mwh_point if use else None,
                    fin.exergy_mwh_point if fin else None,
                ),
                exergy_retained_final_to_applied=_ratio(
                    app.exergy_mwh_point if app else None,
                    fin.exergy_mwh_point if fin else None,
                ),
                exergy_retained_primary_to_applied=_ratio(
                    app.exergy_mwh_point if app else None,
                    pri.exergy_mwh_point if pri else None,
                ),
                second_law_check=sl_check,
            )
        )
    return summaries
