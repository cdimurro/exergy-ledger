"""Exergy-destruction audit roadmap construction and Markdown rendering."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Sequence

from ._bridge_common import _ACTIONS
from .chains import build_chain_views
from .models import LedgerRecord


def _recommend(dev: str | None, temp_c: float | None) -> str:
    d = (dev or "").lower()
    if d == "boiler" and (temp_c is None or temp_c <= 150.0):
        return "Replace fuel boiler with industrial/commercial heat pump"
    if d == "electric_resistance" and (temp_c is None or temp_c <= 150.0):
        return "Replace electric resistance heating with high-COP heat pump"
    if d == "furnace_kiln" or (temp_c is not None and temp_c > 150.0):
        return "Evaluate waste-heat recovery, recuperation, or direct electrification"
    return _ACTIONS.get(
        d, "Audit exergy losses and thermal-to-end-use temperature matching"
    )


def generate_audit_roadmap(
    records: Sequence[LedgerRecord],
    *,
    title: str = "Exergy Destruction & Electrification Roadmap",
) -> dict[str, Any]:
    """Rank multi-stage audit chains by exergy destroyed with plain-language upgrade actions."""
    by_c: dict[str, list[LedgerRecord]] = defaultdict(list)
    for rec in records:
        by_c[rec.chain_id].append(rec)
    spots: list[dict[str, Any]] = []
    for s in build_chain_views(records):
        fin, out = (
            s.stages.get("final"),
            s.stages.get("applied") or s.stages.get("useful"),
        )
        if not fin or not out or fin.energy_mwh is None:
            continue
        ix = (
            fin.exergy_mwh_point
            if fin.exergy_mwh_point is not None
            else fin.exergy_mwh_low
        )
        ox = (
            out.exergy_mwh_point
            if out.exergy_mwh_point is not None
            else out.exergy_mwh_low
        )
        if ix is None or ox is None:
            continue
        rows = by_c[s.chain_id]
        dev = next(
            (r.device_type for r in rows if r.stage == "useful" and r.device_type), None
        )
        tc = next(
            (
                r.source_c
                for r in rows
                if r.stage == "useful" and r.source_c is not None
            ),
            None,
        )
        lbl = next(
            (
                p.get("seu_name") or p.get("property_name")
                for r in rows
                if (p := r.parsed_transform_params())
            ),
            s.chain_id,
        )
        spots.append(
            {
                "chain_id": s.chain_id,
                "asset_label": lbl,
                "device_type": dev,
                "end_use": s.end_use,
                "delivered_energy_mwh": round(fin.energy_mwh, 4),
                "accessible_exergy_mwh": round(ox, 4),
                "input_exergy_mwh": round(ix, 4),
                "exergy_destroyed_mwh": round(max(0.0, ix - ox), 4),
                "exergy_retention_pct": round((ox / ix * 100.0) if ix > 0 else 0.0, 2),
                "recommended_upgrade_action": _recommend(dev, tc),
            }
        )
    spots.sort(key=lambda h: h["exergy_destroyed_mwh"], reverse=True)
    ti, to = (
        sum(h["input_exergy_mwh"] for h in spots),
        sum(h["accessible_exergy_mwh"] for h in spots),
    )
    return {
        "title": title,
        "summary": {
            "total_chains": len(spots),
            "total_delivered_energy_mwh": round(
                sum(h["delivered_energy_mwh"] for h in spots), 4
            ),
            "total_accessible_exergy_mwh": round(to, 4),
            "total_exergy_destroyed_mwh": round(
                sum(h["exergy_destroyed_mwh"] for h in spots), 4
            ),
            "portfolio_exergy_retention_pct": round(
                (to / ti * 100.0) if ti > 0 else 0.0, 2
            ),
        },
        "hotspots": spots,
    }


def render_audit_roadmap_markdown(roadmap: dict[str, Any]) -> str:
    """Render plain-language executive Markdown summary and ranked hotspot table."""
    s = roadmap["summary"]
    lines = [
        f"# {roadmap['title']}",
        "",
        f"- **Chains Audited**: {s['total_chains']}",
        f"- **Delivered Energy (MWh)**: {s['total_delivered_energy_mwh']:,.2f}",
        f"- **Work Potential / Accessible Exergy (MWh_ex)**: {s['total_accessible_exergy_mwh']:,.2f}",
        f"- **Exergy Destroyed (MWh_ex)**: {s['total_exergy_destroyed_mwh']:,.2f}",
        f"- **Exergy Retention (%)**: {s['portfolio_exergy_retention_pct']:.1f}%",
        "",
        "| Chain / Asset | Delivered Energy (MWh) | Work Potential / Accessible Exergy (MWh_ex) | Exergy Destroyed (MWh_ex) | Exergy Retention (%) | Recommended Upgrade Action |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for h in roadmap["hotspots"]:
        lines.append(
            f"| {h['asset_label']} (`{h['chain_id']}`) | {h['delivered_energy_mwh']:,.2f} | "
            f"{h['accessible_exergy_mwh']:,.2f} | {h['exergy_destroyed_mwh']:,.2f} | "
            f"{h['exergy_retention_pct']:.1f}% | {h['recommended_upgrade_action']} |"
        )
    return "\n".join(lines) + "\n"
