"""CSV importer for one institutional audit format."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Any

from ._bridge_common import (
    _carrier_cfg,
    _col,
    _ctx,
    _jp,
    _make,
    _num,
)
from .constants import CANONICAL_T0_C
from .models import LedgerRecord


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
