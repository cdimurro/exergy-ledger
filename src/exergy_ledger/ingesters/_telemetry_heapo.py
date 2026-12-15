"""HEAPO building-level telemetry ingestion."""

from __future__ import annotations

import csv
import hashlib
from datetime import date
from pathlib import Path

from ..models import LedgerRecord
from ..quality import compute_quality
from ._telemetry_xai4heat import _opt_float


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
