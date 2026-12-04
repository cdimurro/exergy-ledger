"""Institutional audit & compliance bridges (ENERGY STAR, ISO 50001/EED/CSRD, GHG Protocol)."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

from .chains import build_chain_views
from .constants import CANONICAL_T0_C
from .models import LedgerRecord
from .quality import compute_quality

_CARRIERS: dict[str, tuple[str, str, str]] = {
    "electricity": ("electricity", "_e", "NA"),
    "natural_gas": ("fuel", "_NG", "HHV"),
    "methane": ("fuel", "_CH4", "HHV"),
    "hydrogen": ("fuel", "_H2", "HHV"),
    "diesel": ("fuel", "_diesel", "LHV"),
    "gasoline": ("fuel", "_gasoline", "LHV"),
    "crude_oil": ("fuel", "_crude", "LHV"),
    "coal": ("fuel", "_coal", "LHV"),
    "district_heat": ("heat", "_th", "NA"),
    "steam": ("heat", "_th", "NA"),
    "hot_water": ("heat", "_th", "NA"),
}
_ACTIONS: dict[str, str] = {
    "heat_pump": "Optimize lift temperature, controls, and heat-source integration",
    "chiller": "Optimize chilled-water setpoint, condenser approach, and VFD staging",
    "electric_motor": "Audit VFD retrofit, right-sizing, and IE4/IE5 motor upgrade",
}


def _col(row: Mapping[str, str], *keys: str) -> str:
    low = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    return next((low[k.lower()] for k in keys if low.get(k.lower(), "") != ""), "")


def _num(row: Mapping[str, str], *keys: str) -> float | None:
    return float(raw) if (raw := _col(row, *keys)) != "" else None


def _jp(**data: Any) -> str:
    return json.dumps({k: v for k, v in data.items() if v is not None}, sort_keys=True)


def _carrier_cfg(car: str, b_in: str) -> tuple[str, str, str, str, str, str | None]:
    st, sfx, db = _CARRIERS.get(car.strip().lower(), ("fuel", "", "HHV"))
    basis = b_in.strip().upper() or db
    if st == "electricity":
        return st, sfx, "NA", "electricity.work_equivalent.v1", "F2", None
    if st == "fuel":
        return st, sfx, basis, "fuel.reference_factor.v1", "F1", "qq-fuel-lookup@0.13.3"
    return st, sfx, "NA", "not_computed.f0.v1", "F0", None


def _ctx(
    geo_r: str,
    yr_r: str,
    fid: str,
    sec: str,
    src: str,
    red: str,
    ret: str,
    bnd: str,
    op: str,
) -> tuple[str, dict[str, Any]]:
    c = geo_r.strip().upper() or "USA"
    geo, sch = (
        (f"US-{c}", "ISO3166-2")
        if len(c) == 2 and c.isalpha()
        else (c, "ISO3166-2" if "-" in c else "ISO3166-1-a3")
    )
    d = "".join(ch for ch in yr_r if ch.isdigit())
    yr = d[:4] if len(d) >= 4 else str(date.today().year)
    return yr, {
        "geo_code": geo,
        "geo_scheme": sch,
        "facility_id": fid,
        "sector_code": sec,
        "sector_scheme": "ISIC4",
        "period_start": f"{yr}-01-01",
        "period_end": f"{yr}-12-31",
        "boundary_type": bnd,
        "operating_basis": op,
        "source_id": src,
        "license": "User-Supplied",
        "redistributable": red,
        "retrieved_date": ret,
        "data_quality_flag": "ok",
    }


def _make(base: Mapping[str, Any], spec: Mapping[str, Any]) -> LedgerRecord:
    d = {**base, **spec}
    if d.get("evidence_class", "Reported") == "Reported":
        d.setdefault("source_value", d.get("energy_value"))
        unit = str(d.get("energy_unit") or "")
        d.setdefault("source_unit", unit.split("_", 1)[0] if unit else None)
    return compute_quality(LedgerRecord(**d))


def import_energy_star_csv(
    csv_path: Path,
    *,
    sink_c: float = CANONICAL_T0_C,
    redistributable: str = "N",
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Convert EPA ENERGY STAR Portfolio Manager CSV export into LedgerRecords."""
    ret, fn, out = retrieved_date or date.today().isoformat(), Path(csv_path).name, []
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        for i, r in enumerate(csv.DictReader(fh), start=1):
            pid = _col(r, "Property ID", "property_id") or f"PROP-{i:03d}"
            pn = _col(r, "Property Name", "property_name") or pid
            yr, b = _ctx(
                _col(r, "State", "geo_code"),
                _col(r, "Year Ending", "year"),
                pid,
                "68",
                "SRC-USER-ENERGYSTAR",
                redistributable,
                ret,
                "site_gate",
                "annual_average",
            )
            h_sp = _num(r, "Heating Setpoint (C)", "heating_setpoint_c")
            b_eff = _num(r, "Boiler Efficiency", "boiler_efficiency")
            c_sup = _num(r, "Cooling Supply (C)", "cooling_supply_c") or 7.0
            c_amb = _num(r, "Ambient Cooling (C)", "ambient_cooling_c") or 30.0
            specs: list[dict[str, Any]] = []
            if (el := _num(r, "Electricity Use - Grid Purchase (kWh)")) and el > 0:
                cid = f"ES-{pid}-{yr}-ELEC"
                specs.append(
                    dict(
                        record_id=f"{cid}-F",
                        chain_id=cid,
                        stage="final",
                        stream_type="electricity",
                        carrier="electricity",
                        energy_value=el,
                        energy_unit="kWh_e",
                        exergy_method_id="electricity.work_equivalent.v1",
                        fidelity_tier="F2",
                        source_record_ref=f"{fn}#row={i}:elec",
                        source_label=f"{pn} | Electricity",
                        transform_params=_jp(property_name=pn),
                    )
                )
            kbtu, thm = (
                _num(r, "Natural Gas Use (kBtu)"),
                _num(r, "Natural Gas Use (therms)"),
            )
            ng = (
                kbtu / 1000.0
                if kbtu and kbtu > 0
                else (thm * 0.1 if thm and thm > 0 else None)
            )
            if ng is not None:
                cid = f"ES-{pid}-{yr}-NG"
                specs.append(
                    dict(
                        record_id=f"{cid}-F",
                        chain_id=cid,
                        stage="final",
                        stream_type="fuel",
                        carrier="natural_gas",
                        energy_basis="HHV",
                        device_type="boiler",
                        energy_value=ng,
                        energy_unit="MMBtu_NG",
                        sink_c=sink_c,
                        exergy_method_id="fuel.reference_factor.v1",
                        fidelity_tier="F1",
                        source_record_ref=f"{fn}#row={i}:ng",
                        source_label=f"{pn} | Natural Gas",
                        transform_id="qq-fuel-lookup@0.13.3",
                        transform_params=_jp(
                            property_name=pn, raw_kbtu=kbtu, raw_therms=thm
                        ),
                    )
                )
                if h_sp is not None or b_eff is not None:
                    eff, sp = b_eff or 0.80, h_sp or 65.0
                    specs.append(
                        dict(
                            record_id=f"{cid}-U",
                            chain_id=cid,
                            stage="useful",
                            end_use="space_heating",
                            stream_type="heat",
                            carrier="hot_water",
                            device_type="boiler",
                            energy_value=ng * eff,
                            energy_unit="MMBtu_th",
                            source_c=sp,
                            sink_c=sink_c,
                            temperature_basis="setpoint",
                            exergy_method_id="thermal.carnot.constant_temperature.v1",
                            fidelity_tier="F2",
                            evidence_class="Derived",
                            source_record_ref=f"{fn}#row={i}:ng_u",
                            source_label=f"{pn} | Boiler Heat",
                            transform_id="energystar-boiler-useful@v1",
                            transform_params=_jp(
                                property_name=pn, boiler_efficiency=eff
                            ),
                        )
                    )
            if (st := _num(r, "District Steam Use (kBtu)")) and st > 0:
                cid = f"ES-{pid}-{yr}-STEAM"
                specs.append(
                    dict(
                        record_id=f"{cid}-F",
                        chain_id=cid,
                        stage="final",
                        stream_type="heat",
                        carrier="steam",
                        energy_value=st / 1000.0,
                        energy_unit="MMBtu_th",
                        source_c=max(h_sp or 65.0, 120.0),
                        sink_c=sink_c,
                        temperature_basis="setpoint",
                        exergy_method_id="thermal.carnot.constant_temperature.v1",
                        fidelity_tier="F2",
                        source_record_ref=f"{fn}#row={i}:steam",
                        source_label=f"{pn} | District Steam",
                        transform_params=_jp(property_name=pn, raw_kbtu=st),
                    )
                )
            if (cw := _num(r, "District Chilled Water Use (kBtu)")) and cw > 0:
                cid = f"ES-{pid}-{yr}-CHW"
                specs.append(
                    dict(
                        record_id=f"{cid}-F",
                        chain_id=cid,
                        stage="final",
                        end_use="cooling_refrigeration",
                        stream_type="cooling",
                        carrier="chilled_water",
                        energy_value=cw / 1000.0,
                        energy_unit="MMBtu_cooling",
                        cold_service_c=c_sup,
                        ambient_sink_c=c_amb,
                        exergy_method_id="cooling.minimum_work.constant_temperature.v1",
                        fidelity_tier="F2",
                        source_record_ref=f"{fn}#row={i}:chw",
                        source_label=f"{pn} | District Chilled Water",
                        transform_params=_jp(property_name=pn, raw_kbtu=cw),
                    )
                )
            out.extend(_make(b, s) for s in specs)
    return out


def import_iso50001_audit_csv(
    csv_path: Path,
    *,
    sink_c: float = CANONICAL_T0_C,
    redistributable: str = "N",
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Convert ISO 50001 / EU EED / CSRD SEU audit CSV into linked LedgerRecords."""
    ret, fn, out = retrieved_date or date.today().isoformat(), Path(csv_path).name, []
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        for i, r in enumerate(csv.DictReader(fh), start=1):
            fid = _col(r, "facility_id") or f"FAC-{i:03d}"
            yr, b = _ctx(
                _col(r, "geo_code"),
                _col(r, "year"),
                fid,
                _col(r, "sector_code") or "20",
                "SRC-USER-ISO50001",
                redistributable,
                ret,
                "meter",
                "measured_interval",
            )
            seu, dev = (
                _col(r, "seu_name") or f"SEU-{i}",
                _col(r, "device_type") or "other",
            )
            car = _col(r, "carrier") or "natural_gas"
            fin, eff = (
                float(_col(r, "final_energy_mwh")),
                float(_col(r, "device_efficiency_or_cop")),
            )
            u_c, ret_c = _num(r, "useful_temp_c"), _num(r, "return_temp_c")
            c_c, amb_c = _num(r, "cold_service_c"), _num(r, "ambient_sink_c")
            app_c, d_eff = _num(r, "applied_temp_c"), _num(r, "distribution_eff")
            cid = f"ISO-{fid}-{yr}-{i:03d}"
            st, sfx, basis, fm, ft, ftx = _carrier_cfg(car, _col(r, "energy_basis"))
            c_sink = None if dev in {"chiller", "electric_motor"} else sink_c
            b.update(
                chain_id=cid,
                end_use=_col(r, "end_use") or "process_heat",
                device_type=dev,
            )
            out.append(
                _make(
                    b,
                    dict(
                        record_id=f"{cid}-F",
                        stage="final",
                        stream_type=st,
                        carrier=car,
                        energy_basis=basis,
                        energy_value=fin,
                        energy_unit=f"MWh{sfx}",
                        sink_c=c_sink,
                        exergy_method_id=fm,
                        fidelity_tier=ft,
                        source_record_ref=f"{fn}#row={i}:final",
                        source_label=f"{seu} | Final {car}",
                        transform_id=ftx,
                        transform_params=_jp(seu_name=seu),
                    ),
                )
            )
            use_mwh = fin * eff
            u: dict[str, Any] = dict(
                record_id=f"{cid}-U",
                stage="useful",
                energy_value=use_mwh,
                boundary_type="device_outlet",
                evidence_class="Derived",
                source_record_ref=f"{fn}#row={i}:useful",
                source_label=f"{seu} | Useful",
                transform_id=f"iso50001-{dev}-useful@v1",
                transform_params=_jp(seu_name=seu, device_efficiency_or_cop=eff),
            )
            if dev == "chiller":
                u.update(
                    stream_type="cooling",
                    carrier="chilled_water",
                    energy_unit="MWh_cooling",
                    cold_service_c=c_c if c_c is not None else (u_c or 7.0),
                    ambient_sink_c=amb_c if amb_c is not None else max(sink_c, 30.0),
                    exergy_method_id="cooling.minimum_work.constant_temperature.v1",
                    fidelity_tier="F2",
                )
            elif dev == "electric_motor":
                u.update(
                    stream_type="mechanical",
                    carrier="mechanical_work",
                    energy_unit="MWh_m",
                    exergy_method_id="mechanical.work_equivalent.v1",
                    fidelity_tier="F2",
                )
            else:
                uc = (
                    "heat_unspecified"
                    if dev == "furnace_kiln"
                    else ("steam" if (u_c or 0) >= 100 else "hot_water")
                )
                sens = ret_c is not None
                u.update(
                    stream_type="heat",
                    carrier=uc,
                    energy_unit="MWh_th",
                    source_c=u_c,
                    return_c=ret_c,
                    sink_c=c_sink,
                    temperature_basis="measured",
                    fidelity_tier="F3" if sens else "F2",
                    exergy_method_id="thermal.sensible.integrated.v1"
                    if sens
                    else "thermal.carnot.constant_temperature.v1",
                )
            out.append(_make(b, u))
            if app_c is not None or d_eff is not None:
                de = d_eff if d_eff is not None else 1.0
                a = {
                    **u,
                    "record_id": f"{cid}-A",
                    "stage": "applied",
                    "energy_value": use_mwh * de,
                    "boundary_type": "process_interface",
                    "source_record_ref": f"{fn}#row={i}:applied",
                    "source_label": f"{seu} | Applied",
                    "transform_id": "iso50001-applied-dist@v1",
                    "transform_params": _jp(seu_name=seu, distribution_eff=de),
                }
                if dev == "chiller" and app_c is not None:
                    a["cold_service_c"] = app_c
                elif dev not in {"chiller", "electric_motor"} and app_c is not None:
                    a.update(
                        source_c=app_c,
                        return_c=None,
                        fidelity_tier="F2",
                        exergy_method_id="thermal.carnot.constant_temperature.v1",
                    )
                out.append(_make(b, a))
    return out


def import_ghg_protocol_csv(
    csv_path: Path,
    *,
    sink_c: float = CANONICAL_T0_C,
    redistributable: str = "N",
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Convert GHG Protocol Scope 1 & 2 CSV into parallel energy/exergy/CO2e records."""
    ret, fn, out = retrieved_date or date.today().isoformat(), Path(csv_path).name, []
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        for i, r in enumerate(csv.DictReader(fh), start=1):
            org, fid = (
                _col(r, "org_id") or "ORG",
                _col(r, "facility_id") or f"FAC-{i:03d}",
            )
            yr, b = _ctx(
                _col(r, "geo_code"),
                _col(r, "year"),
                fid,
                "20",
                "SRC-USER-GHGPROTOCOL",
                redistributable,
                ret,
                "site_gate",
                "annual_average",
            )
            scope, car = (
                _col(r, "scope") or "Scope 1",
                _col(r, "carrier") or "natural_gas",
            )
            emwh, co2, pc = (
                float(_col(r, "energy_mwh")),
                float(_col(r, "tco2e")),
                _num(r, "process_temp_c"),
            )
            st, sfx, basis, meth, tier, tx = _carrier_cfg(car, _col(r, "energy_basis"))
            cid = f"GHG-{org}-{fid}-{yr}-{i:03d}"
            spec: dict[str, Any] = dict(
                record_id=cid,
                chain_id=cid,
                stage="final",
                end_use=_col(r, "end_use") or None,
                stream_type=st,
                carrier=car,
                energy_basis=basis,
                energy_value=emwh,
                energy_unit=f"MWh{sfx}",
                exergy_method_id=meth,
                fidelity_tier=tier,
                source_record_ref=f"{fn}#row={i}",
                source_label=f"{org} | {scope} | {car}",
                transform_id=tx,
            )
            if st == "heat":
                if pc is not None:
                    spec.update(
                        source_c=pc,
                        sink_c=sink_c,
                        temperature_basis="setpoint",
                        exergy_method_id="thermal.carnot.constant_temperature.v1",
                        fidelity_tier="F2",
                    )
                else:
                    spec["temperature_basis"] = "not_stated"
            rec = _make(b, spec)
            ex = rec.accessible_exergy_mwh
            rec.transform_params = _jp(
                org_id=org,
                scope=scope,
                tco2e=co2,
                tco2e_per_mwh=round(co2 / emwh, 6) if emwh > 0 else None,
                tco2e_per_mwh_ex=round(co2 / ex, 6) if ex and ex > 0 else None,
            )
            out.append(rec)
    return out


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
