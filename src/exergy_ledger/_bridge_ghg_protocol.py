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
