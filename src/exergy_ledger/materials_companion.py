"""Materials & critical-mineral circularity companion tables and reference data.

These are additive companion tables inside ``exergy_ledger.sqlite``. They are
never mixed into ``records``, ``chains``, ``sources`` or ``v_global_reconciled``;
they join the Ledger only by ``geo_code``, ``year`` and ``source_id``. Every
curated row is open-licensed and cleared for redistribution.

Separation work is the exact ideal-gas mixing exergy for an assumed matrix
formula, ``-R*T0*sum(n_i*ln(x_i))``, so it is a reversible floor and never a real
plant consumption. ``mass_kt_per_yr`` and ``year`` are deliberately ``None``:
this module curates concentrations and thermodynamic floors, not tonnages.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from ._materials_reference import _MATCH_ROWS, _REDUCTION_MWH_PER_T, _STREAM_ROWS

GAS_CONSTANT_KJ_PER_MOL_K = 0.00831446261815324
MWH_PER_MJ = 1.0 / 3600.0
KELVIN_OFFSET = 273.15
CANONICAL_T0_C = 20.0
CHEMICAL_REF_C = 25.0

LICENSE_PUBLIC_DOMAIN = "US-Gov-Public-Domain"
LICENSE_CC0 = "CC0-1.0"
LICENSE_CC_BY = "CC-BY-4.0"
OPEN_LICENSES: frozenset[str] = frozenset(
    {LICENSE_PUBLIC_DOMAIN, LICENSE_CC0, LICENSE_CC_BY}
)

# Assumed formula unit and matrix molar mass for each material. The matrix mass
# is the gauge material the target element is diluted in, so a grade in weight
# percent converts to a mole fraction without inventing a full ore mineralogy.
MATERIAL_MATRIX_G_PER_MOL: dict[str, float] = {
    "Cu": 95.0,  # Cu in silicate/sulfide gangue
    "Li": 74.0,  # Li2O equivalent in aluminosilicate
    "Co": 75.0,  # CoO equivalent in laterite/sulfide
    "Ni": 75.0,  # NiO equivalent in laterite/sulfide
    "NdPr_REE": 140.0,  # mixed REE oxide in bastnaesite
    "Al": 102.0,  # Al2O3
    "Ti": 80.0,  # TiO2
    "Fe": 72.0,  # FeO / Fe2O3 blend
    "Si": 60.0,  # SiO2
    "P": 142.0,  # P2O5
}
MATERIAL_NAMES: dict[str, str] = {
    "Cu": "Copper",
    "Li": "Lithium",
    "Co": "Cobalt",
    "Ni": "Nickel",
    "NdPr_REE": "Neodymium-Praseodymium rare earths",
    "Al": "Aluminium",
    "Ti": "Titanium",
    "Fe": "Iron / steel",
    "Si": "Silicon",
    "P": "Phosphorus",
}
MOLAR_MASS_G_PER_MOL: dict[str, float] = {
    "Cu": 63.546,
    "Li": 6.94,
    "Co": 58.933,
    "Ni": 58.693,
    "NdPr_REE": 140.0,
    "Al": 26.982,
    "Ti": 47.867,
    "Fe": 55.845,
    "Si": 28.085,
    "P": 30.974,
}
STREAM_CLASSES: frozenset[str] = frozenset(
    {
        "virgin_ore",
        "mine_tailings",
        "smelter_slag",
        "e_waste_pcb",
        "battery_black_mass",
        "alloy_scrap",
        "coal_ash",
        "industrial_waste",
    }
)
TARGET_APPLICATIONS: frozenset[str] = frozenset(
    {
        "clean_energy_grid",
        "ev_battery",
        "aerospace_alloy",
        "wind_magnet",
        "semiconductor",
        "fertilizer",
    }
)


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric, got {value!r}")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return val


def mole_fraction(
    grade_wt_pct: float, molar_mass_g_per_mol: float, matrix_g_per_mol: float
) -> float:
    """Mole fraction of the target element in an assumed matrix formula unit."""
    grade = _finite(grade_wt_pct, "grade_wt_pct")
    mass = _finite(molar_mass_g_per_mol, "molar_mass_g_per_mol")
    matrix = _finite(matrix_g_per_mol, "matrix_g_per_mol")
    if not (0.0 < grade < 100.0) or mass <= 0.0 or matrix <= 0.0:
        raise ValueError("grade must be in (0, 100) wt% and masses positive")
    moles_target = grade / mass
    moles_matrix = (100.0 - grade) / matrix
    if moles_matrix <= 0.0:
        raise ValueError("grade leaves no matrix moles")
    return moles_target / (moles_target + moles_matrix)


def ideal_mixing_separation_mwh_per_t(
    grade_wt_pct: float,
    molar_mass_g_per_mol: float,
    matrix_g_per_mol: float,
    *,
    sink_c: float = CANONICAL_T0_C,
) -> float:
    """Exact ideal mixing separation exergy floor in MWh_ex per tonne of stream.

    ``-R*T0*sum(n_i*ln(x_i))`` for one mole of formula unit, converted from kJ to
    MWh and from per-mole to per-tonne with the mixture molar mass.
    """
    t0_k = _finite(sink_c, "sink_c") + KELVIN_OFFSET
    if t0_k <= 0.0:
        raise ValueError("sink_c must be above absolute zero")
    x = mole_fraction(grade_wt_pct, molar_mass_g_per_mol, matrix_g_per_mol)
    mixture_mass = x * molar_mass_g_per_mol + (1.0 - x) * matrix_g_per_mol
    mix_kj_per_mol = (
        -GAS_CONSTANT_KJ_PER_MOL_K
        * t0_k
        * (x * math.log(x) + (1.0 - x) * math.log(1.0 - x))
    )
    mol_per_t = 1.0e6 / mixture_mass
    return mix_kj_per_mol * mol_per_t * 1.0e-3 * MWH_PER_MJ


@dataclass
class MaterialStreamRecord:
    """One open material stream with its concentration and separation floors."""

    stream_id: str
    material_code: str
    material_name: str = ""
    stream_class: str = "virgin_ore"
    geo_code: str = "REF"
    year: int | None = None
    mass_kt_per_yr: float | None = None
    grade_wt_pct: float | None = None
    molar_mass_g_per_mol: float | None = None
    chemical_matrix: str = ""
    matrix_g_per_mol: float | None = None
    min_separation_mwh_ex_per_t: float | None = None
    min_reduction_mwh_ex_per_t: float | None = None
    theoretical_min_mwh_ex_per_t: float | None = None
    empirical_recovery_mwh_ex_per_t: float | None = None
    second_law_efficiency: float | None = None
    ambient_sink_c: float = CANONICAL_T0_C
    fidelity_tier: str = "F2"
    source_id: str = "SRC-REF-MATERIALS"
    source_citation: str = ""
    license: str = LICENSE_CC0
    redistributable: str = "Y"
    data_quality_flag: str = "reference_calculation"

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WasteFeedstockMatchRecord:
    """One secondary-to-application match with its avoided exergy and entropy."""

    match_id: str
    material_code: str
    waste_stream_id: str
    virgin_baseline_stream_id: str
    geo_code: str = "REF"
    target_application: str = "clean_energy_grid"
    exergy_saved_mwh_ex_per_t: float = 0.0
    entropy_avoided_mj_per_k_per_t: float = 0.0
    annual_exergy_saving_gwh_ex: float | None = None
    tailings_avoided_t_per_t: float | None = None
    source_id: str = "SRC-REF-MATERIALS"
    license: str = LICENSE_CC0
    redistributable: str = "Y"
    data_quality_flag: str = "reference_calculation"

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


METALLIC_SECONDARY_CLASSES: frozenset[str] = frozenset({"alloy_scrap", "e_waste_pcb"})


def _stream_from_row(
    row: tuple[str, str, str, float, str, str], sink_c: float, tier: str
) -> MaterialStreamRecord:
    stream_id, code, stream_class, grade, citation, matrix_label = row
    molar = MOLAR_MASS_G_PER_MOL[code]
    matrix = MATERIAL_MATRIX_G_PER_MOL[code]
    # Express both separation and reduction floors per tonne of contained target
    # material so min_separation + min_reduction shares one physical denominator.
    separation_per_t_metal = ideal_mixing_separation_mwh_per_t(
        grade, molar, matrix, sink_c=sink_c
    ) / (grade / 100.0)
    reduction = (
        0.0
        if stream_class in METALLIC_SECONDARY_CLASSES
        else _REDUCTION_MWH_PER_T[code]
    )
    return MaterialStreamRecord(
        stream_id=stream_id,
        material_code=code,
        material_name=MATERIAL_NAMES[code],
        stream_class=stream_class,
        grade_wt_pct=grade,
        molar_mass_g_per_mol=molar,
        chemical_matrix=matrix_label,
        matrix_g_per_mol=matrix,
        min_separation_mwh_ex_per_t=separation_per_t_metal,
        min_reduction_mwh_ex_per_t=reduction,
        theoretical_min_mwh_ex_per_t=separation_per_t_metal + reduction,
        ambient_sink_c=sink_c,
        fidelity_tier=tier,
        source_citation=citation,
    )


def default_material_streams(
    *, sink_c: float = CANONICAL_T0_C, fidelity_tier: str = "F2"
) -> list[MaterialStreamRecord]:
    """Curated open reference streams for 10 materials and 8 stream classes."""
    rows = [_stream_from_row(row, sink_c, fidelity_tier) for row in _STREAM_ROWS]
    for rec in rows:
        if rec.stream_class not in STREAM_CLASSES:
            raise ValueError(f"{rec.stream_id}: unknown stream class")
    return rows


def entropy_from_exergy_mwh(exergy_mwh: float, sink_c: float) -> float:
    """Entropy in MJ/K for a destroyed exergy at sink_c (Gouy-Stodola inverse)."""
    x = _finite(exergy_mwh, "exergy_mwh")
    t0_k = _finite(sink_c, "sink_c") + KELVIN_OFFSET
    if t0_k <= 0.0:
        raise ValueError("sink_c must be above absolute zero")
    return x * 3600.0 / t0_k


def build_waste_feedstock_matches(
    streams: Iterable[MaterialStreamRecord] | None = None,
) -> list[WasteFeedstockMatchRecord]:
    """Match each secondary stream against its virgin baseline deterministically.

    The separation floor is reported per tonne of *stream*, but a tonne of 22%
    e-waste yields far more metal than a tonne of 0.5% ore, so the saved exergy
    is compared per tonne of contained material (floor divided by the grade
    fraction). Comparing per stream tonne instead would reward dilution.
    """
    rows = list(streams) if streams is not None else default_material_streams()
    index = {r.stream_id: r for r in rows}
    matches: list[WasteFeedstockMatchRecord] = []
    for waste_id, virgin_id, application in _MATCH_ROWS:
        waste, virgin = index[waste_id], index[virgin_id]
        if waste.material_code != virgin.material_code:
            raise ValueError(f"{waste_id}: material mismatch with {virgin_id}")
        floor = per_tonne_of_material(waste)
        baseline = per_tonne_of_material(virgin)
        saved = max(0.0, baseline - floor)
        matches.append(
            WasteFeedstockMatchRecord(
                match_id=f"CIRC-{waste.material_code}-{waste.stream_class}",
                material_code=waste.material_code,
                waste_stream_id=waste_id,
                virgin_baseline_stream_id=virgin_id,
                target_application=application,
                exergy_saved_mwh_ex_per_t=saved,
                entropy_avoided_mj_per_k_per_t=entropy_from_exergy_mwh(
                    saved, waste.ambient_sink_c
                ),
                source_id=waste.source_id,
                license=waste.license,
                data_quality_flag=waste.data_quality_flag,
            )
        )
    matches.sort(key=lambda m: (-m.exergy_saved_mwh_ex_per_t, m.match_id))
    return matches


def per_tonne_of_material(stream: MaterialStreamRecord) -> float:
    """Theoretical minimum exergy floor in MWh_ex per tonne of contained material."""
    grade = float(stream.grade_wt_pct or 0.0)
    if not 0.0 < grade <= 100.0:
        raise ValueError(f"{stream.stream_id}: grade must be in (0, 100] wt%")
    return float(stream.theoretical_min_mwh_ex_per_t or 0.0)


CIRCULARITY_HEADROOM_VIEW = """
CREATE VIEW v_circularity_headroom AS
SELECT
    match_id, material_code, waste_stream_id, virgin_baseline_stream_id,
    geo_code, target_application, exergy_saved_mwh_ex_per_t,
    entropy_avoided_mj_per_k_per_t, annual_exergy_saving_gwh_ex,
    tailings_avoided_t_per_t, source_id, license
FROM waste_feedstock_matches
WHERE redistributable = 'Y' AND data_quality_flag != 'example'
ORDER BY exergy_saved_mwh_ex_per_t DESC, match_id
"""

MATERIAL_TABLES: dict[str, tuple[type, str]] = {
    "material_streams": (MaterialStreamRecord, "stream_id"),
    "waste_feedstock_matches": (WasteFeedstockMatchRecord, "match_id"),
}
MATERIAL_VIEWS: dict[str, str] = {
    "v_circularity_headroom": "waste_feedstock_matches",
}
