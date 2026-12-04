"""Local F3 telemetry ingesters: SRC-XAI4HEAT (district heating SCADA) and SRC-HEAPO (heat pumps)."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path

from ..models import LedgerRecord
from ..quality import compute_quality


def _opt_float(val: str | None) -> float | None:
    if val is None or val.strip() == "":
        return None
    try:
        return float(val)
    except ValueError:
        return None


def ingest_xai4heat_csv(
    csv_path: Path,
    *,
    facility_id: str = "xai4heat:substation-1",
    energy_unit: str = "kWh_th",
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest XAI4HEAT SCADA district-heating telemetry into F3 sensible-heat chains.

    Maps each valid interval with measured supply/return/outdoor temperatures to:
    - final stage (primary substation loop: t_sup_prim -> t_ret_prim)
    - useful stage (secondary building loop: t_sup_sec -> t_ret_sec)
    using synchronized outdoor temperature t_amb as local T0 (F3 dynamic interval).
    Invalid intervals (missing temps, negative heat, or inverted temps) are skipped.
    """
    raw_bytes = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()
    src_unit = energy_unit.split("_", 1)[0]

    records: list[LedgerRecord] = []
    seq = 0
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            ts = (row.get("datetime") or row.get("timestamp") or "").strip()
            t_amb = _opt_float(row.get("t_amb"))
            t_sp = _opt_float(row.get("t_sup_prim"))
            t_rp = _opt_float(row.get("t_ret_prim"))
            t_ss = _opt_float(row.get("t_sup_sec"))
            t_rs = _opt_float(row.get("t_ret_sec"))
            q = _opt_float(row.get("qizm") or row.get("heat_kwh"))
            if not ts or q is None or q <= 0.0 or t_amb is None:
                continue

            day = ts[:10]
            chain_id = f"XAI4HEAT-{facility_id.split(':')[-1]}-{ts.replace(':', '').replace('-', '')}"
            for stage, t_sup, t_ret, btype in (
                ("final", t_sp, t_rp, "site_gate"),
                ("useful", t_ss, t_rs, "device_outlet"),
            ):
                if t_sup is None or t_ret is None or not (t_amb <= t_ret <= t_sup):
                    continue
                seq += 1
                rec = LedgerRecord(
                    record_id=f"XAI4HEAT-{seq:06d}",
                    chain_id=chain_id,
                    stage=stage,
                    geo_code="RS-20",
                    geo_scheme="ISO3166-2",
                    facility_id=facility_id,
                    sector_code="3530",
                    sector_scheme="ISIC4",
                    end_use="space_heating",
                    period_start=day,
                    period_end=day,
                    stream_type="heat",
                    carrier="district_heat",
                    energy_basis="NA",
                    device_type="direct_use" if stage == "useful" else None,
                    energy_value=q,
                    energy_unit=energy_unit,
                    source_c=t_sup,
                    return_c=t_ret,
                    sink_c=t_amb,
                    phase="liquid",
                    temperature_basis="measured",
                    boundary_type=btype,
                    boundary_note=f"XAI4HEAT SCADA interval {ts}; local outdoor T0={t_amb} C",
                    operating_basis="measured_interval",
                    exergy_method_id="thermal.sensible.integrated.v1",
                    fidelity_tier="F3",
                    evidence_class="Reported",
                    source_id="SRC-XAI4HEAT",
                    source_record_ref=f"{csv_path.name}#row={row_idx}&ts={ts}",
                    source_value=q,
                    source_unit=src_unit,
                    source_label=f"XAI4HEAT {facility_id} {stage}",
                    transform_params=json.dumps(
                        {"timestamp": ts, "t_amb_c": t_amb}, sort_keys=True
                    ),
                    license="CC-BY-4.0",
                    redistributable="Y",
                    retrieved_date=ret_date,
                    source_sha256=sha256,
                    data_quality_flag="ok",
                )
                records.append(compute_quality(rec))
    return records


def ingest_heapo_csv(
    csv_path: Path,
    *,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest HEAPO Swiss residential heat-pump smart meter daily/interval CSV."""
    raw_bytes = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()

    records: list[LedgerRecord] = []
    seq = 0
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            hh_id = (row.get("household_id") or row.get("id") or "").strip()
            day = (row.get("date") or row.get("timestamp") or "").strip()[:10]
            kwh = _opt_float(
                row.get("electricity_kwh")
                or row.get("consumption_kwh")
                or row.get("kwh")
            )
            if not hh_id or not day or kwh is None or kwh <= 0.0:
                continue
            seq += 1
            rec = LedgerRecord(
                record_id=f"HEAPO-{seq:06d}",
                chain_id=f"HEAPO-{hh_id}-{day}",
                stage="final",
                geo_code="CH-ZH",
                geo_scheme="ISO3166-2",
                facility_id=f"heapo:{hh_id}",
                sector_code="9700",
                sector_scheme="ISIC4",
                end_use="space_heating",
                period_start=day,
                period_end=day,
                stream_type="electricity",
                carrier="electricity",
                energy_basis="NA",
                device_type="heat_pump",
                energy_value=kwh,
                energy_unit="kWh_e",
                boundary_type="meter",
                boundary_note="HEAPO residential heat-pump smart electricity meter reading",
                operating_basis="measured_interval",
                exergy_method_id="electricity.work_equivalent.v1",
                fidelity_tier="F3",
                evidence_class="Reported",
                source_id="SRC-HEAPO",
                source_record_ref=f"{csv_path.name}#row={row_idx}",
                source_value=kwh,
                source_unit="kWh",
                source_label=f"HEAPO household {hh_id}",
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))
    return records
