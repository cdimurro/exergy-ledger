"""Export Exergy Ledger v0.2 physical-state Excel workbook with fixed live formulas."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from .chains import build_chain_views
from .constants import CANONICAL_T0_C, SECOND_LAW_TOLERANCE, SPEC_VERSION, UNIT_TO_MWH
from .excel_meta import STAGES_ROWS, VALIDATION_RULES_ROWS, schema_dictionary_rows
from .models import RECORD_COLUMNS, LedgerRecord
from .vocab import load_sources, load_vocab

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


def export_excel_v02(
    records: Sequence[LedgerRecord],
    output_path: Path,
    *,
    sources: Sequence[Mapping[str, Any]] | None = None,
    max_data_rows: int = 500,
    sink_c: float = CANONICAL_T0_C,
) -> Path:
    """Write Exergy Ledger v0.2 workbook with live formulas and interval-aware Chain_View."""
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    C = _col_map()
    src_list = list(sources) if sources is not None else load_sources()
    vocab = load_vocab()
    selected = list(records[:max_data_rows])
    last_row = max(2, len(selected) + 1)

    # 1. Methodology
    ws_m = wb.active
    ws_m.title = "Methodology"
    ws_m["A1"] = f"Exergy Ledger: canonical physical-state dataset (v{SPEC_VERSION})"
    ws_m["A1"].font = Font(name="Calibri", size=14, bold=True, color="1F4E78")
    meta_rows = [
        ("Spec version", SPEC_VERSION),
        ("Canonical T0 (C)", sink_c),
        ("Chemical reference T (C)", 25.0),
        ("Second-law tolerance", SECOND_LAW_TOLERANCE),
        ("Records in workbook", len(selected)),
        ("Total records in ledger", len(records)),
        (
            "Architecture",
            "4 layers: 1 Source (immutable) -> 2 Physical state -> 3 Quality (deterministic fx) -> 4 Presentation (self-verifying notation).",
        ),
        (
            "v0.2 physics fixes",
            "Nullable applied energy (applied.exergy_only.v1); open-ended >1000 C bins (fx_high_open); V18 substitution guard; fixed sensible [Ts, Tr, T0] & cooling [Tcold, T0] notation; interval-aware Chain_View.",
        ),
        (
            "Method alignment",
            "Canonical method_id strings aligned 1:1 with quantity-and-quality 0.13.3.",
        ),
    ]
    for idx, (k, v) in enumerate(meta_rows, start=3):
        ws_m.cell(idx, 1, k).font = Font(name="Calibri", size=10, bold=True)
        ws_m.cell(idx, 2, v)
    _autofit(ws_m, max_width=90)

    # 2. Stages
    ws_st = wb.create_sheet("Stages")
    st_headers = [
        "Order",
        "Stage",
        "Definition",
        "Measurement point",
        "Energy (E)",
        "Accessible exergy (X)",
        "Next conversion",
        "Convention",
        "Reference example",
    ]
    ws_st.append(st_headers)
    _style_header(ws_st, 1, len(st_headers))
    for row in STAGES_ROWS:
        ws_st.append(list(row))
    ws_st.freeze_panes = "A2"
    _autofit(ws_st)

    # 3. Schema
    ws_sc = wb.create_sheet("Schema")
    sc_headers = ["#", "Field", "Group", "Requirement", "Definition / notes"]
    ws_sc.append(sc_headers)
    _style_header(ws_sc, 1, len(sc_headers))
    for row in schema_dictionary_rows():
        ws_sc.append(list(row))
    ws_sc.freeze_panes = "A2"
    _autofit(ws_sc)

    # 4. Data_Template (with live Excel formulas)
    ws_dt = wb.create_sheet("Data_Template")
    ws_dt.append(list(RECORD_COLUMNS))
    _style_header(ws_dt, 1, len(RECORD_COLUMNS))
    for idx, rec in enumerate(selected, start=2):
        d = rec.to_dict()
        formulas = _row_formulas(idx, C, rec)
        for col_idx, col_name in enumerate(RECORD_COLUMNS, start=1):
            val = formulas[col_name] if col_name in _FORMULA_COLS else d[col_name]
            ws_dt.cell(idx, col_idx, val)
    ws_dt.freeze_panes = "D2"
    _autofit(ws_dt, max_width=36)

    # 5. Chain_View (interval-aware, live formulas pointing to Data_Template)
    ws_cv = wb.create_sheet("Chain_View")
    cv_headers = [
        "chain_id",
        "geo_code",
        "sector_code",
        "end_use",
        "data_quality_flag",
        "final_energy_mwh",
        "final_exergy_point",
        "final_exergy_low",
        "final_exergy_high",
        "useful_energy_mwh",
        "useful_exergy_point",
        "useful_exergy_low",
        "useful_exergy_high",
        "useful_open_upper",
        "applied_energy_mwh",
        "applied_exergy_point",
        "exergy_retained_final_to_useful",
        "exergy_retained_final_to_applied",
        "second_law_check",
    ]
    ws_cv.append(cv_headers)
    _style_header(ws_cv, 1, len(cv_headers))
    chains = build_chain_views(selected)
    dt = "Data_Template"
    rng_cid = f"{dt}!${C['chain_id']}$2:${C['chain_id']}${last_row}"
    rng_stg = f"{dt}!${C['stage']}$2:${C['stage']}${last_row}"
    rng_e = f"{dt}!${C['energy_mwh']}$2:${C['energy_mwh']}${last_row}"
    rng_x = (
        f"{dt}!${C['accessible_exergy_mwh']}$2:${C['accessible_exergy_mwh']}${last_row}"
    )
    rng_xl = f"{dt}!${C['accessible_exergy_mwh_low']}$2:${C['accessible_exergy_mwh_low']}${last_row}"
    rng_xh = f"{dt}!${C['accessible_exergy_mwh_high']}$2:${C['accessible_exergy_mwh_high']}${last_row}"
    rng_open = f"{dt}!${C['fx_high_open']}$2:${C['fx_high_open']}${last_row}"

    def _sum_if_stage(stage: str, rng_val: str, r: int) -> str:
        return f'=IF(COUNTIFS({rng_cid},$A{r},{rng_stg},"{stage}",{rng_val},">=0")=0,"",SUMIFS({rng_val},{rng_cid},$A{r},{rng_stg},"{stage}"))'

    for r_idx, ch in enumerate(chains, start=2):
        ws_cv.cell(r_idx, 1, ch.chain_id)
        ws_cv.cell(
            r_idx,
            2,
            f'=IFERROR(INDEX({dt}!${C["geo_code"]}$2:${C["geo_code"]}${last_row},MATCH($A{r_idx},{rng_cid},0)),"")',
        )
        ws_cv.cell(
            r_idx,
            3,
            f'=IFERROR(INDEX({dt}!${C["sector_code"]}$2:${C["sector_code"]}${last_row},MATCH($A{r_idx},{rng_cid},0)),"")',
        )
        ws_cv.cell(
            r_idx,
            4,
            f'=IFERROR(INDEX({dt}!${C["end_use"]}$2:${C["end_use"]}${last_row},MATCH($A{r_idx},{rng_cid},0)),"")',
        )
        ws_cv.cell(
            r_idx,
            5,
            f'=IFERROR(INDEX({dt}!${C["data_quality_flag"]}$2:${C["data_quality_flag"]}${last_row},MATCH($A{r_idx},{rng_cid},0)),"")',
        )
        ws_cv.cell(r_idx, 6, _sum_if_stage("final", rng_e, r_idx))
        ws_cv.cell(r_idx, 7, _sum_if_stage("final", rng_x, r_idx))
        ws_cv.cell(r_idx, 8, _sum_if_stage("final", rng_xl, r_idx))
        ws_cv.cell(r_idx, 9, _sum_if_stage("final", rng_xh, r_idx))
        ws_cv.cell(r_idx, 10, _sum_if_stage("useful", rng_e, r_idx))
        ws_cv.cell(r_idx, 11, _sum_if_stage("useful", rng_x, r_idx))
        ws_cv.cell(r_idx, 12, _sum_if_stage("useful", rng_xl, r_idx))
        ws_cv.cell(r_idx, 13, _sum_if_stage("useful", rng_xh, r_idx))
        ws_cv.cell(
            r_idx,
            14,
            f'=COUNTIFS({rng_cid},$A{r_idx},{rng_stg},"useful",{rng_open},TRUE)>0',
        )
        ws_cv.cell(r_idx, 15, _sum_if_stage("applied", rng_e, r_idx))
        ws_cv.cell(r_idx, 16, _sum_if_stage("applied", rng_x, r_idx))
        ws_cv.cell(
            r_idx,
            17,
            f'=IF(OR(G{r_idx}="",K{r_idx}="",G{r_idx}=0),"",K{r_idx}/G{r_idx})',
        )
        ws_cv.cell(
            r_idx,
            18,
            f'=IF(OR(G{r_idx}="",P{r_idx}="",G{r_idx}=0),"",P{r_idx}/G{r_idx})',
        )
        ws_cv.cell(
            r_idx,
            19,
            f'=IF(AND(G{r_idx}<>"",OR(K{r_idx}<>"",L{r_idx}<>"")),'
            f'IF(IF(K{r_idx}<>"",K{r_idx},L{r_idx})>G{r_idx}*(1+Methodology!$B$6),"CHECK","OK"),'
            f'IF(AND(G{r_idx}<>"",P{r_idx}<>""),IF(P{r_idx}>G{r_idx}*(1+Methodology!$B$6),"CHECK","OK"),"n/a"))',
        )
    ws_cv.freeze_panes = "B2"
    _autofit(ws_cv)

    # 6. Vocab (with unit conversion table in F5:G19 referenced by Data_Template!)
    ws_v = wb.create_sheet("Vocab")
    ws_v.cell(4, 1, "Vocabulary")
    ws_v.cell(4, 2, "Code")
    ws_v.cell(4, 6, "Unit prefix")
    ws_v.cell(4, 7, "MWh per unit")
    _style_header(ws_v, 4, 2)
    _style_header(ws_v, 4, 7)
    r_v = 5
    for vkey in (
        "stage",
        "evidence_class",
        "stream_type",
        "carrier",
        "energy_basis",
        "exergy_method_id",
        "fidelity_tier",
        "temperature_basis",
        "boundary_type",
        "data_quality_flag",
    ):
        vals = vocab[vkey]
        codes = list(vals.keys()) if isinstance(vals, dict) else list(vals)
        for code in codes:
            ws_v.cell(r_v, 1, vkey)
            ws_v.cell(r_v, 2, code)
            r_v += 1
    for u_idx, (prefix, factor) in enumerate(UNIT_TO_MWH.items(), start=5):
        ws_v.cell(u_idx, 6, prefix)
        ws_v.cell(u_idx, 7, factor)
    _autofit(ws_v)

    # 7. Validation
    ws_val = wb.create_sheet("Validation")
    val_headers = ["Rule", "Name", "Applies to", "Severity", "Check", "Implemented in"]
    ws_val.append(val_headers)
    _style_header(ws_val, 1, len(val_headers))
    for row in VALIDATION_RULES_ROWS:
        ws_val.append(list(row))
    ws_val.freeze_panes = "A2"
    _autofit(ws_val, max_width=65)

    # 8. Sources
    ws_src = wb.create_sheet("Sources")
    src_headers = [
        "source_id",
        "name",
        "publisher",
        "geography",
        "vintage",
        "license",
        "license_verified",
        "redistributable",
        "status",
        "url",
    ]
    ws_src.append(src_headers)
    _style_header(ws_src, 1, len(src_headers))
    for s in src_list:
        ws_src.append([s.get(h) for h in src_headers])
    ws_src.freeze_panes = "A2"
    _autofit(ws_src, max_width=48)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
