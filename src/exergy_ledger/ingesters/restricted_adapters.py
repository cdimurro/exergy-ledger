"""Schema-mapped local adapters for restricted IEA and Energy Institute exports.

NO proprietary publisher values are shipped in exergy-ledger. Every record
produced by these adapters is forced to redistributable='N' and blocked from
public release by validation gate V14.
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

from ..models import LedgerRecord
from ..quality import compute_quality


def _load_adapter_config(name: str) -> dict[str, Any]:
    packaged = resources.files("exergy_ledger").joinpath(f"data/{name}")
    if packaged.is_file():
        return json.loads(packaged.read_text(encoding="utf-8"))
    repo_root = Path(__file__).resolve().parents[3]
    path = repo_root / "adapters" / name
    return json.loads(path.read_text(encoding="utf-8"))


def _pick(row: dict[str, str], candidates: list[str]) -> str:
    for col in candidates:
        if col in row and row[col].strip() != "":
            return row[col].strip()
    return ""


def ingest_iea_balances_csv(
    csv_path: Path,
    *,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Map a user-supplied local IEA Energy Balances CSV (forced redistributable='N')."""
    cfg = _load_adapter_config("iea_energy_balances.json")
    raw_bytes = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()

    records: list[LedgerRecord] = []
    seq = 0
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            geo = _pick(row, cfg["column_map"]["geo_code"])
            year_s = _pick(row, cfg["column_map"]["year"])
            flow = _pick(row, cfg["column_map"]["flow"]).upper()
            product = _pick(row, cfg["column_map"]["product"]).upper()
            val_s = _pick(row, cfg["column_map"]["value"])
            unit_raw = _pick(row, cfg["column_map"]["unit"]) or "TJ"
            if not (geo and year_s and flow and product and val_s):
                continue
            stage = cfg["flow_to_stage"].get(flow)
            prod = cfg["product_to_carrier"].get(product)
            if not stage or not prod:
                continue
            try:
                val = float(val_s)
                year = int(year_s)
            except ValueError:
                continue
            if val <= 0.0:
                continue

            seq += 1
            st = prod["stream_type"]
            method = (
                "electricity.work_equivalent.v1"
                if st == "electricity"
                else (
                    "fuel.reference_factor.v1" if st == "fuel" else "not_computed.f0.v1"
                )
            )
            rec = LedgerRecord(
                record_id=f"IEA-LOCAL-{seq:06d}",
                chain_id=f"IEA-{year}-{geo}-{flow}-{product}",
                stage=stage,
                geo_code=geo,
                geo_scheme="ISO3166-1-a3" if len(geo) == 3 else "custom",
                sector_code="TOTAL",
                sector_scheme="custom",
                end_use="other",
                period_start=f"{year}-01-01",
                period_end=f"{year}-12-31",
                stream_type=st,
                carrier=prod["carrier"],
                energy_basis=prod["energy_basis"],
                primary_equivalence_method="physical_energy_content"
                if stage == "primary"
                else None,
                energy_value=val,
                energy_unit=f"{unit_raw}{prod['suffix']}",
                temperature_basis="not_stated" if st == "heat" else None,
                boundary_type="national",
                boundary_note="Local user-licensed IEA balance row; MUST NOT be redistributed (V14)",
                operating_basis="annual_average",
                exergy_method_id=method,
                fidelity_tier="F1" if method != "not_computed.f0.v1" else "F0",
                evidence_class="Reported",
                source_id="SRC-IEA",
                source_record_ref=f"{csv_path.name}#row={row_idx}",
                source_value=val,
                source_unit=unit_raw,
                source_label=f"{flow} | {product}",
                transform_id="qq-fuel-lookup@0.13.3"
                if method == "fuel.reference_factor.v1"
                else None,
                license="Proprietary-IEA",
                redistributable="N",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))
    return records


def ingest_energy_institute_csv(
    csv_path: Path,
    *,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Map a user-supplied local Energy Institute CSV (forced redistributable='N' + V18 substitution guard)."""
    cfg = _load_adapter_config("energy_institute_srwe.json")
    raw_bytes = csv_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()

    records: list[LedgerRecord] = []
    seq = 0
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row_idx, row in enumerate(csv.DictReader(fh), start=2):
            geo = _pick(row, cfg["column_map"]["geo_code"])
            year_s = _pick(row, cfg["column_map"]["year"])
            var = _pick(row, cfg["column_map"]["variable"]).lower()
            val_s = _pick(row, cfg["column_map"]["value"])
            if not (geo and year_s and var and val_s):
                continue
            rule = cfg["variable_rules"].get(var)
            if not rule:
                continue
            try:
                val = float(val_s)
                year = int(year_s)
            except ValueError:
                continue
            if val <= 0.0:
                continue

            seq += 1
            pem = rule.get("primary_equivalence_method")
            st = rule["stream_type"]
            method = (
                "not_computed.substitution.v1"
                if pem == "substitution"
                else (
                    "electricity.work_equivalent.v1"
                    if st == "electricity"
                    else "fuel.reference_factor.v1"
                )
            )
            rec = LedgerRecord(
                record_id=f"EI-LOCAL-{seq:06d}",
                chain_id=f"EI-{year}-{geo}-{var}",
                stage=rule["stage"],
                geo_code=geo,
                geo_scheme="ISO3166-1-a3" if len(geo) == 3 else "custom",
                sector_code="TOTAL",
                sector_scheme="custom",
                end_use="other",
                period_start=f"{year}-01-01",
                period_end=f"{year}-12-31",
                stream_type=st,
                carrier=rule["carrier"],
                energy_basis=rule.get("energy_basis", "NA"),
                primary_equivalence_method=pem,
                energy_value=val,
                energy_unit=rule["unit"],
                boundary_type="national",
                boundary_note="Local user-licensed Energy Institute row; MUST NOT be redistributed (V14)",
                operating_basis="annual_average",
                exergy_method_id=method,
                fidelity_tier="F0" if pem == "substitution" else "F1",
                evidence_class="Reported",
                source_id="SRC-EI",
                source_record_ref=f"{csv_path.name}#row={row_idx}",
                source_value=val,
                source_unit=rule["unit"].split("_", 1)[0],
                source_label=var,
                transform_id="qq-fuel-lookup@0.13.3"
                if method == "fuel.reference_factor.v1"
                else None,
                license="Proprietary-Energy-Institute",
                redistributable="N",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))
    return records
