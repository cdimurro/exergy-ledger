"""CSV importer for one institutional audit format."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Any

from ._bridge_common import (
    _col,
    _ctx,
    _jp,
    _make,
    _num,
)
from .constants import CANONICAL_T0_C
from .models import LedgerRecord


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
