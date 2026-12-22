"""SRC-DOE-ITAC: Live ingester for US DOE ITAC/IAC industrial plant audits."""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

from ..models import LedgerRecord
from ..quality import compute_quality
from ._doe_itac_helpers import (
    OTHER_FUEL_CARRIERS,
    clean_text,
    detect_natural_gas_anomaly,
    extract_other_fuels,
    pos_float,
)

_QQ = "qq-fuel-lookup@0.13.3"


def _clean_naics(value: Any) -> tuple[str, str]:
    if value is None or str(value).strip() == "":
        return "UNKNOWN", "custom"
    raw = str(value).strip()
    try:
        code = str(int(float(raw)))
        if code and code != "0":
            return code, "NAICS"
    except ValueError:
        pass
    return raw, "custom"


def _iter_assess_rows(
    zip_or_xlsx_path: Path,
) -> tuple[tuple[str, ...], list[tuple[int, tuple[Any, ...]]]]:
    try:
        import openpyxl
    except ImportError as exc:
        raise ImportError(
            "openpyxl is required to ingest DOE ITAC workbooks; install exergy-ledger[excel]"
        ) from exc

    def _read_wb(
        fobj: Any,
    ) -> tuple[tuple[str, ...], list[tuple[int, tuple[Any, ...]]]]:
        wb = openpyxl.load_workbook(fobj, read_only=True, data_only=True)
        try:
            row_iter = wb["ASSESS"].iter_rows(values_only=True)
            header = tuple(
                str(c).strip() if c is not None else "" for c in next(row_iter)
            )
            return header, [(idx, row) for idx, row in enumerate(row_iter, start=2)]
        finally:
            wb.close()

    if zip_or_xlsx_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(zip_or_xlsx_path) as zf:
            xlsx = [n for n in zf.namelist() if n.lower().endswith(".xlsx")]
            if not xlsx:
                raise FileNotFoundError(
                    f"no .xlsx file found inside {zip_or_xlsx_path}"
                )
            with zf.open(xlsx[0]) as xf:
                return _read_wb(xf)
    with zip_or_xlsx_path.open("rb") as fh:
        return _read_wb(fh)


def _facility_streams(
    ec_val: float | None, e2_val: float | None, other_sum: float | None
) -> list[tuple[str, str, str, str, float, str, str, str, str | None, str, str]]:
    out: list[
        tuple[str, str, str, str, float, str, str, str, str | None, str, str]
    ] = []
    if ec_val is not None:
        out.append(
            (
                "electricity",
                "electricity",
                "electricity",
                "NA",
                ec_val,
                "kWh_e",
                "kWh",
                "electricity.work_equivalent.v1",
                None,
                "F2",
                "Plant metered electricity",
            )
        )
    if e2_val is not None:
        out.append(
            (
                "natural_gas",
                "fuel",
                "natural_gas",
                "HHV",
                e2_val,
                "MMBtu_HHV_NG",
                "MMBtu",
                "fuel.reference_factor.v1",
                _QQ,
                "F2",
                "Plant metered natural gas (HHV)",
            )
        )
    if other_sum is not None and other_sum > 0.0:
        out.append(
            (
                "other_fuels",
                "fuel",
                "fuel_unspecified",
                "HHV",
                other_sum,
                "MMBtu",
                "MMBtu",
                "not_computed.f0.v1",
                None,
                "F0",
                "Plant other fuels E3-E12 sum",
            )
        )
    return out


def _assessment_signature(
    state: str,
    sector: str,
    fy: int,
    ec_val: float | None,
    e2_val: float | None,
    other_sum: float | None,
) -> tuple[Any, ...] | None:
    """Identify a full plant assessment, or None when the row is too sparse to be one.

    Two ITAC centers occasionally audit the same plant in the same fiscal year and
    enter identical totals. A signature is only trusted when a metered primary
    carrier is present and either both electricity and gas are metered or the
    single metered value is large enough that a coincidental match is implausible;
    this keeps distinct plants that merely share a small other-fuel placeholder.
    """
    if ec_val is None and e2_val is None:
        return None
    both_metered = ec_val is not None and e2_val is not None
    largest = max(v for v in (ec_val, e2_val) if v is not None)
    if not (both_metered or largest > 100.0):
        return None
    return (
        state,
        sector,
        fy,
        round(ec_val, 3) if ec_val is not None else None,
        round(e2_val, 3) if e2_val is not None else None,
        round(other_sum, 3) if other_sum is not None else None,
    )


def ingest_doe_itac(
    zip_or_xlsx_path: Path,
    *,
    min_fy: int = 2020,
    max_fy: int | None = None,
    retrieved_date: str | None = None,
    deduplicate_assessments: bool = True,
) -> list[LedgerRecord]:
    """Ingest DOE ITAC/IAC plant assessments into F2/F0 facility LedgerRecords."""
    sha256 = hashlib.sha256(zip_or_xlsx_path.read_bytes()).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()
    header, rows = _iter_assess_rows(zip_or_xlsx_path)
    col = {name: i for i, name in enumerate(header)}
    other_cols = [
        (code, col[f"{code}_plant_usage"], col.get(f"{code}_plant_cost"))
        for code in OTHER_FUEL_CARRIERS
        if f"{code}_plant_usage" in col
    ]
    e2_cost_col = col.get("E2_plant_cost")
    products_col = col.get("PRODUCTS")

    records: list[LedgerRecord] = []
    seen_chains: set[str] = set()
    seen_assessments: set[tuple[Any, ...]] = set()
    seq = 0

    for row_idx, row in rows:
        fy_raw = row[col["FY"]] if "FY" in col else None
        try:
            fy = int(fy_raw) if fy_raw is not None else -1
        except (TypeError, ValueError):
            continue
        if fy < min_fy or (max_fy is not None and fy > max_fy):
            continue

        assess_id = str(row[col["ID"]] or "").strip()
        if not assess_id:
            continue
        chain_id = f"ITAC-{fy}-{assess_id}"
        if chain_id in seen_chains:
            chain_id = f"{chain_id}-R{row_idx}"
        seen_chains.add(chain_id)

        state = str(row[col["STATE"]] or "").strip().upper()
        geo_code, geo_scheme = (
            (f"US-{state}", "ISO3166-2")
            if len(state) == 2 and state.isalpha()
            else ("USA", "ISO3166-1-a3")
        )
        sector, sec_scheme = _clean_naics(row[col["NAICS"]] if "NAICS" in col else None)
        ec_val = (
            pos_float(row[col["EC_plant_usage"]]) if "EC_plant_usage" in col else None
        )
        e2_val = (
            pos_float(row[col["E2_plant_usage"]]) if "E2_plant_usage" in col else None
        )
        e2_cost = pos_float(row[e2_cost_col]) if e2_cost_col is not None else None
        other_sum, other_breakdown, filtered_other, other_anomalies = (
            extract_other_fuels(
                row,
                other_cols,
                e2_val=e2_val,
                e2_cost=e2_cost,
                sector_code=sector,
            )
        )

        if deduplicate_assessments:
            signature = _assessment_signature(
                state, sector, fy, ec_val, e2_val, other_sum
            )
            if signature is not None:
                if signature in seen_assessments:
                    continue
                seen_assessments.add(signature)

        meta_base: dict[str, Any] = {
            "assessment_id": assess_id,
            "fy": fy,
            "state": state,
        }
        if products_col is not None and (products := clean_text(row[products_col])):
            meta_base["products"] = products
        for key, cname in (
            ("employees", "EMPLOYEES"),
            ("plant_area_sqft", "PLANT_AREA"),
            ("prod_hours", "PRODHOURS"),
        ):
            if cname in col and (parsed := pos_float(row[col[cname]])) is not None:
                meta_base[key] = parsed
        if filtered_other:
            meta_base["filtered_other_fuels"] = filtered_other
        ng_anomaly = detect_natural_gas_anomaly(e2_val, e2_cost)

        for (
            sid,
            stype,
            carrier,
            basis,
            val,
            unit,
            src_unit,
            method,
            xform,
            tier,
            label,
        ) in _facility_streams(ec_val, e2_val, other_sum):
            seq += 1
            stream_meta: dict[str, Any] = {**meta_base, "stream": sid}
            if sid == "natural_gas" and ng_anomaly is not None:
                stream_meta["anomalies"] = [ng_anomaly]
            elif sid == "other_fuels":
                stream_meta["other_fuel_breakdown"] = other_breakdown
                if other_anomalies:
                    stream_meta["anomalies"] = other_anomalies
            rec = LedgerRecord(
                record_id=f"ITAC-{seq:06d}",
                chain_id=chain_id,
                stage="final",
                stream_id=sid,
                geo_code=geo_code,
                geo_scheme=geo_scheme,
                facility_id=f"doe-itac:{assess_id}",
                sector_code=sector,
                sector_scheme=sec_scheme,
                end_use="other" if stype == "electricity" else "process_heat",
                period_start=f"{fy - 1}-10-01",
                period_end=f"{fy}-09-30",
                stream_type=stype,
                carrier=carrier,
                energy_basis=basis,
                energy_value=val,
                energy_unit=unit,
                boundary_type="meter",
                boundary_note=f"US DOE ITAC/IAC plant audit {assess_id} (FY{fy})",
                operating_basis="annual_average",
                exergy_method_id=method,
                fidelity_tier=tier,
                evidence_class="Reported",
                source_id="SRC-DOE-ITAC",
                source_record_ref=f"{zip_or_xlsx_path.name}#ASSESS:row={row_idx}",
                source_value=val,
                source_unit=src_unit,
                source_label=f"{assess_id} | {state} | {label}",
                transform_id=xform,
                transform_params=json.dumps(stream_meta, sort_keys=True),
                license="US-Gov-Public-Domain",
                redistributable="Y",
                retrieved_date=ret_date,
                source_sha256=sha256,
                data_quality_flag="ok",
            )
            records.append(compute_quality(rec))
    return records
