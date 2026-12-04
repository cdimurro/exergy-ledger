"""SRC-EGRID: Live ingester for EPA eGRID 2023 Summary Tables Rev 2 (US Public Data)."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from ..models import LedgerRecord
from ..quality import compute_quality

_MIX_KEYS = (
    "coal",
    "oil",
    "gas",
    "other_fossil",
    "nuclear",
    "hydro",
    "biomass",
    "wind",
    "solar",
    "geothermal",
    "other_unknown",
)


def _num(val: Any) -> float | None:
    if isinstance(val, (int, float)):
        return float(val)
    return None


def _read_emission_rates(
    ws: Any, key_col: int, co2e_col: int, nox_col: int, so2_col: int
) -> dict[str, dict[str, float]]:
    rates: dict[str, dict[str, float]] = {}
    for r in range(5, ws.max_row + 1):
        code = ws.cell(r, key_col).value
        co2e = _num(ws.cell(r, co2e_col).value)
        if not isinstance(code, str) or co2e is None:
            continue
        code_clean = code.strip()
        rates[code_clean] = {
            "co2e_lb_per_mwh": co2e,
            "co2e_kg_per_mwh": round(co2e * 0.45359237, 4),
            "nox_lb_per_mwh": _num(ws.cell(r, nox_col).value) or 0.0,
            "so2_lb_per_mwh": _num(ws.cell(r, so2_col).value) or 0.0,
        }
    return rates


def ingest_egrid_2023(
    xlsx_path: Path,
    *,
    retrieved_date: str | None = None,
) -> list[LedgerRecord]:
    """Ingest EPA eGRID 2023 Rev 2 subregions, states, and US national net generation."""
    import openpyxl

    raw_bytes = xlsx_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ret_date = retrieved_date or date.today().isoformat()

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    sub_rates = _read_emission_rates(
        wb["Table 1"], key_col=2, co2e_col=7, nox_col=8, so2_col=10
    )
    state_rates = _read_emission_rates(
        wb["Table 3"], key_col=2, co2e_col=6, nox_col=7, so2_col=9
    )

    records: list[LedgerRecord] = []
    seq = 0

    # Table 2: eGRID Subregions + U.S. National total
    ws2 = wb["Table 2"]
    for r in range(4, ws2.max_row + 1):
        code = ws2.cell(r, 2).value
        name = ws2.cell(r, 3).value
        cap_mw = _num(ws2.cell(r, 4).value)
        gen_mwh = _num(ws2.cell(r, 5).value)
        if not isinstance(code, str) or gen_mwh is None or gen_mwh <= 0.0:
            continue
        code_clean = code.strip()
        is_us = code_clean in {"U.S.", "US"}
        geo_code = "USA" if is_us else code_clean
        geo_scheme = "ISO3166-1-a3" if is_us else "eGRID"
        boundary_type = "national" if is_us else "subnational"

        mix = {
            k: round(_num(ws2.cell(r, 6 + idx).value) or 0.0, 4)
            for idx, k in enumerate(_MIX_KEYS)
            if 6 + idx <= ws2.max_column
        }
        meta = {
            "egrid_name": str(name or code_clean).strip(),
            "nameplate_capacity_mw": cap_mw,
            "resource_mix_share": mix,
            **(sub_rates.get(code_clean, {})),
        }
        seq += 1
        rec = LedgerRecord(
            record_id=f"EGRID-{seq:04d}",
            chain_id=f"EGRID-2023-{geo_code}",
            stage="secondary",
            geo_code=geo_code,
            geo_scheme=geo_scheme,
            sector_code="3510",
            sector_scheme="ISIC4",
            end_use="power_generation",
            period_start="2023-01-01",
            period_end="2023-12-31",
            stream_type="electricity",
            carrier="electricity",
            energy_basis="NA",
            device_type="power_plant",
            energy_value=gen_mwh,
            energy_unit="MWh_e",
            boundary_type=boundary_type,
            boundary_note=f"EPA eGRID 2023 Rev 2 net generation ({meta['egrid_name']})",
            operating_basis="annual_average",
            exergy_method_id="electricity.work_equivalent.v1",
            fidelity_tier="F1",
            evidence_class="Reported",
            source_id="SRC-EGRID",
            source_record_ref=f"Table 2#row={r}",
            source_value=gen_mwh,
            source_unit="MWh",
            source_label=f"{code_clean} | {meta['egrid_name']}",
            transform_params=json.dumps(meta, sort_keys=True),
            license="US-Gov-Public-Domain",
            redistributable="Y",
            retrieved_date=ret_date,
            source_sha256=sha256,
            data_quality_flag="ok",
        )
        records.append(compute_quality(rec))

    # Table 4: U.S. States + DC + PR
    ws4 = wb["Table 4"]
    for r in range(4, ws4.max_row + 1):
        st = ws4.cell(r, 2).value
        cap_mw = _num(ws4.cell(r, 3).value)
        gen_mwh = _num(ws4.cell(r, 4).value)
        if (
            not isinstance(st, str)
            or len(st.strip()) != 2
            or gen_mwh is None
            or gen_mwh <= 0.0
        ):
            continue
        st_code = st.strip().upper()
        geo_code = f"US-{st_code}"
        mix = {
            k: round(_num(ws4.cell(r, 5 + idx).value) or 0.0, 4)
            for idx, k in enumerate(_MIX_KEYS)
            if 5 + idx <= ws4.max_column
        }
        meta = {
            "state": st_code,
            "nameplate_capacity_mw": cap_mw,
            "resource_mix_share": mix,
            **(state_rates.get(st_code, {})),
        }
        seq += 1
        rec = LedgerRecord(
            record_id=f"EGRID-{seq:04d}",
            chain_id=f"EGRID-2023-{geo_code}",
            stage="secondary",
            geo_code=geo_code,
            geo_scheme="ISO3166-2",
            sector_code="3510",
            sector_scheme="ISIC4",
            end_use="power_generation",
            period_start="2023-01-01",
            period_end="2023-12-31",
            stream_type="electricity",
            carrier="electricity",
            energy_basis="NA",
            device_type="power_plant",
            energy_value=gen_mwh,
            energy_unit="MWh_e",
            boundary_type="subnational",
            boundary_note=f"EPA eGRID 2023 Rev 2 state net generation ({geo_code})",
            operating_basis="annual_average",
            exergy_method_id="electricity.work_equivalent.v1",
            fidelity_tier="F1",
            evidence_class="Reported",
            source_id="SRC-EGRID",
            source_record_ref=f"Table 4#row={r}",
            source_value=gen_mwh,
            source_unit="MWh",
            source_label=f"State {st_code}",
            transform_params=json.dumps(meta, sort_keys=True),
            license="US-Gov-Public-Domain",
            redistributable="Y",
            retrieved_date=ret_date,
            source_sha256=sha256,
            data_quality_flag="ok",
        )
        records.append(compute_quality(rec))

    return records
