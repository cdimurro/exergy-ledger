"""Live Excel formula construction for each record row."""

from __future__ import annotations

from typing import Any

from .models import RECORD_COLUMNS, LedgerRecord

_FORMULA_COLS = {
    "stage_order",
    "energy_mwh",
    "fx",
    "fx_low",
    "fx_high",
    "fx_high_open",
    "accessible_exergy_mwh",
    "accessible_exergy_mwh_low",
    "accessible_exergy_mwh_high",
    "notation",
}


def _col_map() -> dict[str, str]:
    from openpyxl.utils import get_column_letter

    return {
        name: get_column_letter(i) for i, name in enumerate(RECORD_COLUMNS, start=1)
    }


def _style_header(ws: Any, row_idx: int, ncols: int, fill_hex: str = "1F4E78") -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    fill = PatternFill("solid", fgColor=fill_hex)
    font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for c in range(1, ncols + 1):
        cell = ws.cell(row_idx, c)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _autofit(ws: Any, max_width: int = 44) -> None:
    from openpyxl.utils import get_column_letter

    for c in range(1, ws.max_column + 1):
        best = 10
        for r in range(1, min(ws.max_row, 80) + 1):
            val = ws.cell(r, c).value
            if val is not None and not str(val).startswith("="):
                best = max(best, min(max_width, len(str(val)) + 3))
        ws.column_dimensions[get_column_letter(c)].width = best


def _row_formulas(
    r: int, C: dict[str, str], rec: LedgerRecord
) -> dict[str, str | float | None]:
    """Build classic Excel formulas fixing all 4 v0.1 workbook bugs."""
    st = f"{C['stage']}{r}"
    ev = f"{C['energy_value']}{r}"
    eu = f"{C['energy_unit']}{r}"
    em = f"{C['energy_mwh']}{r}"
    car = f"{C['carrier']}{r}"
    eb = f"{C['energy_basis']}{r}"
    pem = f"{C['primary_equivalence_method']}{r}"
    sc = f"{C['source_c']}{r}"
    smin = f"{C['source_c_min']}{r}"
    smax = f"{C['source_c_max']}{r}"
    rc = f"{C['return_c']}{r}"
    t0 = f"{C['sink_c']}{r}"
    tc = f"{C['cold_service_c']}{r}"
    ta = f"{C['ambient_sink_c']}{r}"
    m = f"{C['exergy_method_id']}{r}"
    fx = f"{C['fx']}{r}"
    fxl = f"{C['fx_low']}{r}"
    fxh = f"{C['fx_high']}{r}"
    fxo = f"{C['fx_high_open']}{r}"
    evc = f"{C['evidence_class']}{r}"
    ax = f"{C['accessible_exergy_mwh']}{r}"

    f_stage_order = (
        f'=IF({st}="","",IF({st}="primary",1,IF({st}="secondary",2,'
        f'IF({st}="final",3,IF({st}="useful",4,IF({st}="applied",5,""))))))'
    )
    f_energy_mwh = (
        f'=IF(OR({ev}="",{eu}=""),"",{ev}*IFERROR(INDEX(Vocab!$G$5:$G$19,'
        f'MATCH(IF(ISNUMBER(FIND("_",{eu})),LEFT({eu},FIND("_",{eu})-1),{eu}),'
        f'Vocab!$F$5:$F$19,0)),""))'
    )
    fuel_expr = (
        f'IF(AND(OR({car}="methane",{car}="natural_gas"),{eb}="HHV"),0.93,'
        f'IF(AND(OR({car}="methane",{car}="natural_gas"),{eb}="LHV"),1.04,'
        f'IF(AND({car}="hydrogen",{eb}="HHV"),0.83,'
        f'IF(AND({car}="hydrogen",{eb}="LHV"),0.98,'
        f'IF(AND({car}="diesel",{eb}="LHV"),1.06,'
        f'IF(AND({car}="gasoline",{eb}="LHV"),1.07,'
        f'IF(AND({car}="crude_oil",{eb}="LHV"),1.06,'
        f'IF(AND({car}="coal",{eb}="LHV"),1.05,""))))))))'
    )
    petela = f"1-(4/3)*(({t0}+273.15)/5778)+(1/3)*((({t0}+273.15)/5778)^4)"
    sensible = f"IF(ABS({sc}-{rc})<0.000001,1-({t0}+273.15)/({sc}+273.15),1-({t0}+273.15)*LN(({sc}+273.15)/({rc}+273.15))/({sc}-{rc}))"
    f_fx = (
        f'=IF(OR({pem}="substitution",{evc}="Bounded",{m}="applied.exergy_only.v1",{m}="not_computed.f0.v1"),"",'
        f'IF(OR({m}="electricity.work_equivalent.v1",{m}="mechanical.work_equivalent.v1"),1,'
        f'IF(OR({m}="thermal.carnot.constant_temperature.v1",{m}="thermal.phase_change.constant_temperature.v1"),'
        f'IF(OR({sc}="",{t0}=""),"",1-({t0}+273.15)/({sc}+273.15)),'
        f'IF({m}="thermal.sensible.integrated.v1",IF(OR({sc}="",{rc}="",{t0}=""),"",{sensible}),'
        f'IF({m}="cooling.minimum_work.constant_temperature.v1",IF(OR({tc}="",{ta}=""),"",({ta}+273.15)/({tc}+273.15)-1),'
        f'IF({m}="solar.petela.v1",IF({t0}="","",({petela})),'
        f'IF({m}="fuel.reference_factor.v1",{fuel_expr},"")))))))'
    )
    f_fx_low = f'=IF(AND({evc}="Bounded",{smin}<>"",{t0}<>""),1-({t0}+273.15)/({smin}+273.15),"")'
    f_fx_high = f'=IF(AND({evc}="Bounded",{smax}<>"",{t0}<>""),1-({t0}+273.15)/({smax}+273.15),"")'
    f_fx_open = f'=AND({evc}="Bounded",{smin}<>"",{smax}="")'

    # Keep direct numeric value for applied.exergy_only.v1 where energy_mwh is blank
    f_acc: str | float | None = (
        rec.accessible_exergy_mwh
        if rec.exergy_method_id == "applied.exergy_only.v1"
        else f'=IF(OR({em}="",{fx}=""),"",{em}*{fx})'
    )
    f_acc_lo = f'=IF(OR({em}="",{fxl}=""),"",{em}*{fxl})'
    f_acc_hi = f'=IF(OR({em}="",{fxh}=""),"",{em}*{fxh})'

    # Fixes v0.1 bugs 1 (sensible Ts/Tr), 2 (cooling Tcold), 3 (open >1000 C), and V18 substitution
    ev_fmt = f"ROUND({ev},4)"
    f_notation = (
        f'=IF({m}="applied.exergy_only.v1",ROUND({ax},3)&" MWh_ex [applied exergy only]",'
        f'IF(OR({ev}="",{eu}=""),"",'
        f'IF({pem}="substitution",{ev_fmt}&" "&{eu}&" [substitution primary equivalent; fx not applicable]",'
        f'IF({m}="not_computed.f0.v1",{ev_fmt}&" "&{eu}&" [F0 quantity only]",'
        f'IF(AND({fxo}=TRUE,{fxl}<>""),{ev_fmt}&" "&{eu}&", fx >= "&TEXT({fxl},"0.00")&" [Th > "&{smin}&" C, T0 = "&{t0}&" C]",'
        f'IF(AND({fxl}<>"",{fxh}<>""),{ev_fmt}&" "&{eu}&", fx = "&TEXT({fxl},"0.00")&"-"&TEXT({fxh},"0.00")&" [Th = "&{smin}&"-"&{smax}&" C, T0 = "&{t0}&" C]",'
        f'IF({fx}="","",{ev_fmt}&" "&{eu}&", fx = "&TEXT({fx},"0.000")&'
        f'IF(AND({sc}<>"",{rc}<>"",{t0}<>"")," [Ts = "&{sc}&" C, Tr = "&{rc}&" C, T0 = "&{t0}&" C]",'
        f'IF(AND({sc}<>"",{t0}<>"")," [Th = "&{sc}&" C, T0 = "&{t0}&" C]",'
        f'IF(AND({tc}<>"",{ta}<>"")," [Tcold = "&{tc}&" C, T0 = "&{ta}&" C]",'
        f'IF({m}="solar.petela.v1"," [T0 = "&{t0}&" C]",'
        f'IF(OR({eb}="HHV",{eb}="LHV")," [basis = "&{eb}&", T_chem = 25 C]",""))))))))))))'
    )
    return {
        "stage_order": f_stage_order,
        "energy_mwh": f_energy_mwh,
        "fx": f_fx,
        "fx_low": f_fx_low,
        "fx_high": f_fx_high,
        "fx_high_open": f_fx_open,
        "accessible_exergy_mwh": f_acc,
        "accessible_exergy_mwh_low": f_acc_lo,
        "accessible_exergy_mwh_high": f_acc_hi,
        "notation": f_notation,
    }
