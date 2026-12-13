"""SRC-DOE-ITAC companion ingesters: observed tariff ratios and documented projects."""

from __future__ import annotations

import math
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from ..companion_models import PriceSnapshotRecord, ProjectCostRecord

SOURCE_ID = "SRC-DOE-ITAC"
LICENSE = "US-Gov-Public-Domain"
# 1 MMBtu_IT = 1.05505585262 GJ = 0.2930710701722 MWh.
MWH_PER_MMBTU_IT = 0.2930710701722
MWH_PER_KWH = 0.001

_ARC2_CATEGORIES: dict[str, str] = {
    "2.2": "process_heating_steam",
    "2.4": "hvac_cooling",
    "2.7": "heat_pump_thermal",
}
# Purchased-energy codes whose conserved quantity converts to MWh exactly.
_ENERGY_CODES: dict[str, tuple[str, float]] = {
    "EC": ("electricity", MWH_PER_KWH),
    "E2": ("natural_gas", MWH_PER_MMBTU_IT),
}
_IMPLEMENTED = {"I": "implemented", "N": "not_implemented"}


def _pos_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0.0 else None


def _cell(row: Any, col: dict[str, int], name: str) -> Any:
    return row[col[name]] if name in col else None


def _num_cell(row: Any, col: dict[str, int], name: str) -> float | None:
    return _pos_float(_cell(row, col, name))


def _text_cell(row: Any, col: dict[str, int], name: str, default: str = "") -> str:
    value = _cell(row, col, name)
    text = str(value).strip() if value is not None else ""
    return text or default


def _fiscal_year(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _geo_code(state: str) -> str:
    state = state.strip().upper()
    return f"US-{state}" if len(state) == 2 and state.isalpha() else "USA"


@contextmanager
def _sheet_rows(
    path: Path, sheet: str
) -> Iterator[tuple[tuple[str, ...], Iterator[Any]]]:
    """Stream one worksheet of an .xlsx file or of an .xlsx inside a .zip archive."""
    try:
        import openpyxl  # noqa: F401
    except ImportError as exc:
        raise ImportError(
            "openpyxl is required to ingest DOE ITAC workbooks; install exergy-ledger[excel]"
        ) from exc

    def _open(fobj: Any) -> Iterator[Any]:
        stream = _workbook_rows_from(fobj, sheet)
        header = next(stream)
        return header, stream

    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".xlsx")]
            if not names:
                raise FileNotFoundError(f"no .xlsx file found inside {path}")
            with zf.open(names[0]) as xf:
                yield _open(xf)
    else:
        with path.open("rb") as fh:
            yield _open(fh)


def _workbook_rows_from(fobj: Any, sheet: str) -> Iterator[Any]:
    import openpyxl

    wb = openpyxl.load_workbook(fobj, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise KeyError(f"{sheet} sheet missing from workbook")
        it = wb[sheet].iter_rows(values_only=True)
        yield tuple(str(c).strip() if c is not None else "" for c in next(it))
        for row_idx, row in enumerate(it, start=2):
            yield row_idx, row
    finally:
        wb.close()


def ingest_itac_tariffs(
    zip_or_xlsx_path: Path,
    *,
    min_fy: int = 2020,
    limit: int | None = 5000,
) -> list[PriceSnapshotRecord]:
    """Derive observed facility price ratios from reported plant cost and usage.

    The ratio is a plant-level average, not a marginal tariff: no schedule,
    rider or time-of-use band is claimed.
    """
    path = Path(zip_or_xlsx_path)
    out: list[PriceSnapshotRecord] = []
    seen: set[str] = set()
    with _sheet_rows(path, "ASSESS") as (header, rows):
        col = {name: i for i, name in enumerate(header)}
        for row_idx, row in rows:
            fy = _fiscal_year(_cell(row, col, "FY"))
            if fy is None or fy < min_fy:
                continue
            assess_id = _text_cell(row, col, "ID")
            if not assess_id:
                continue
            state = _text_cell(row, col, "STATE").upper()
            geo_code = _geo_code(state)
            ref = f"{path.name}#ASSESS:row={row_idx}"
            start, end = f"{fy - 1}-10-01", f"{fy}-09-30"
            label = f"US DOE ITAC plant audit {assess_id} ({state or 'US'}, FY{fy})"

            ec_cost = _num_cell(row, col, "EC_plant_cost")
            ec_use = _num_cell(row, col, "EC_plant_usage")
            ed_cost = _num_cell(row, col, "ED_plant_cost")
            ed_use = _num_cell(row, col, "ED_plant_usage")
            e2_cost = _num_cell(row, col, "E2_plant_cost")
            e2_use = _num_cell(row, col, "E2_plant_usage")

            demand: float | None = None
            note: str | None = None
            if ec_cost is not None and ed_cost is not None and ed_use is not None:
                demand = ed_cost / ed_use / 12.0
                note = "facility_annual_implied_demand_ratio"

            for code, (carrier, basis, unit, cost, usage) in (
                ("EC", ("electricity", "NA", "USD/kWh", ec_cost, ec_use)),
                ("E2", ("natural_gas", "HHV", "USD/MMBtu_IT", e2_cost, e2_use)),
            ):
                if cost is None or usage is None:
                    continue
                observed = cost / usage
                per_mwh = observed / (MWH_PER_KWH if code == "EC" else MWH_PER_MMBTU_IT)
                price_id = f"ITAC-P-{fy}-{assess_id}-{code}"
                if price_id in seen:
                    price_id = f"{price_id}-r{row_idx}"
                seen.add(price_id)
                kw_demand = demand if code == "EC" else None
                out.append(
                    PriceSnapshotRecord(
                        price_id=price_id,
                        geo_code=geo_code,
                        place_label=label,
                        carrier=carrier,
                        energy_basis=basis,
                        original_unit=unit,
                        original_price=observed,
                        currency="USD",
                        price_per_input_mwh=per_mwh,
                        demand_charge_per_kw_month=kw_demand,
                        charge_scope="energy_plus_demand"
                        if kw_demand
                        else "energy_only",
                        effective_start=start,
                        effective_end=end,
                        source_id=SOURCE_ID,
                        source_record_ref=ref,
                        evidence_class="Reported",
                        license=LICENSE,
                        redistributable="Y",
                        data_quality_flag="ok",
                        notes=note if kw_demand else None,
                    )
                )
                if limit is not None and len(out) >= limit:
                    return out
    return out


def ingest_itac_projects(
    zip_or_xlsx_path: Path,
    *,
    min_fy: int = 2018,
    arc2_prefixes: tuple[str, ...] = ("2.2", "2.4", "2.7"),
    limit: int | None = 5000,
) -> list[ProjectCostRecord]:
    """Join RECC heat-recovery/HVAC/heat-pump measures to ASSESS plant metadata."""
    path = Path(zip_or_xlsx_path)
    meta: dict[str, tuple[str, str | None, int | None]] = {}
    with _sheet_rows(path, "ASSESS") as (header, rows):
        col = {name: i for i, name in enumerate(header)}
        for _row_idx, row in rows:
            assess_id = _text_cell(row, col, "ID")
            if not assess_id:
                continue
            state = _text_cell(row, col, "STATE").upper()
            meta[assess_id] = (
                _geo_code(state),
                _text_cell(row, col, "NAICS") or None,
                _fiscal_year(_cell(row, col, "FY")),
            )

    out: list[ProjectCostRecord] = []
    with _sheet_rows(path, "RECC") as (header, rows):
        col = {name: i for i, name in enumerate(header)}
        for row_idx, row in rows:
            arc = _text_cell(row, col, "ARC2")
            prefix = next((p for p in arc2_prefixes if arc.startswith(p)), None)
            if prefix is None:
                continue
            superid = _text_cell(row, col, "SUPERID")
            assess_id = _text_cell(row, col, "ID")
            if not superid or not assess_id:
                continue
            geo_code, naics, assess_fy = meta.get(assess_id, ("USA", None, None))
            fy = _fiscal_year(_cell(row, col, "FY"))
            fy = fy if fy is not None else assess_fy
            if fy is None or fy < min_fy:
                continue

            imp_cost = _num_cell(row, col, "IMPCOST")
            ic_capital = _num_cell(row, col, "IC_CAPITAL")
            conserved = _num_cell(row, col, "PCONSERVED")
            source_code = _text_cell(row, col, "PSOURCCODE")
            capex = imp_cost if imp_cost is not None else ic_capital

            carrier, factor = _ENERGY_CODES.get(source_code, (None, 0.0))
            energy_saved = (
                conserved * factor if conserved is not None and carrier else None
            )
            tokens = [f"ARC2={arc}", f"PSOURCCODE={source_code}"]
            if conserved is not None:
                tokens.append(f"PCONSERVED={conserved:g}")
            if ic_capital is not None:
                tokens.append(f"IC_CAPITAL={ic_capital:g}")
            if source_code and not carrier:
                tokens.append("energy_saved_mwh=not_convertible")
            out.append(
                ProjectCostRecord(
                    project_id=f"ITAC-PRJ-{superid}",
                    geo_code=geo_code,
                    naics=naics,
                    measure_code=arc,
                    measure_label=f"ARC2 {arc} measure at plant {assess_id}",
                    measure_category=_ARC2_CATEGORIES.get(prefix),
                    fy=fy,
                    capex_usd=capex,
                    incremental_flag=_text_cell(row, col, "INCREMNTAL", "N").upper(),
                    annual_savings_usd=_num_cell(row, col, "PSAVED"),
                    energy_saved_mwh=energy_saved,
                    simple_payback_years=_num_cell(row, col, "PAYBACK"),
                    rebate_flag=_text_cell(row, col, "REBATE", "N").upper(),
                    imp_status=_IMPLEMENTED.get(
                        _text_cell(row, col, "IMPSTATUS").upper()
                    ),
                    outcome_status="documented"
                    if capex is not None
                    else "cost_missing",
                    evidence_class="Reported",
                    source_id=SOURCE_ID,
                    source_record_ref=f"{path.name}#RECC:row={row_idx};SUPERID={superid}",
                    license=LICENSE,
                    redistributable="Y",
                    data_quality_flag="ok",
                    notes="; ".join(tokens),
                )
            )
            if limit is not None and len(out) >= limit:
                return out
    return out
