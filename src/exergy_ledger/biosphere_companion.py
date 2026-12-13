"""Biosphere & restoration companion tables and reference data.

Additive companion tables inside ``exergy_ledger.sqlite``: they never enter
``records``, ``chains``, ``sources`` or ``v_global_reconciled``. The
industrial/biosphere interface view joins them to energy rows only by
``geo_code`` so a joined query cannot inflate an energy total.

Every figure is either a published open figure or an explicit ``F0`` abstention:
a missing local measurement is never replaced by a plausible number.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from ._biosphere_reference import RESTORATION_ROWS, STOCK_ROW_WIDTH, STOCK_ROWS
from .quality import petela_solar_exergy_factor_c

KELVIN_OFFSET = 273.15
CANONICAL_T0_C = 20.0
T_SUN_K = 5778.0
GAS_CONSTANT_KJ_PER_MOL_K = 0.00831446261815324
MWH_PER_MJ = 1.0 / 3600.0
LICENSE_PUBLIC_DOMAIN = "US-Gov-Public-Domain"
LICENSE_CC0 = "CC0-1.0"
LICENSE_CC_BY = "CC-BY-4.0"
OPEN_LICENSES: frozenset[str] = frozenset(
    {LICENSE_PUBLIC_DOMAIN, LICENSE_CC0, LICENSE_CC_BY}
)

BIOME_TYPES: frozenset[str] = frozenset(
    {
        "temperate_forest",
        "tropical_forest",
        "coastal_wetland",
        "mangrove",
        "kelp_forest",
        "regenerative_cropland",
        "freshwater_watershed",
    }
)
INTERVENTION_TYPES: frozenset[str] = frozenset(
    {
        "direct_air_capture",
        "seawater_desalination",
        "nutrient_n_recovery",
        "nutrient_p_recovery",
        "wetland_water_filtration",
        "soil_carbon_rebuild",
        "flue_so2_scrubber",
        "thermal_plume_cooling",
    }
)
# Solar_petela_fx is a property of the dead state (T0 / T_sun), not of the site.
SOLAR_PETELA_FX = round(petela_solar_exergy_factor_c(CANONICAL_T0_C), 4)


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric, got {value!r}")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return val


@dataclass
class BiosphereStockRecord:
    """One ecosystem stock: area, solar exergy, productivity, watershed limit."""

    stock_id: str
    biome_type: str
    geo_code: str = "REF"
    year: int | None = None
    area_km2: float | None = None
    incident_solar_mwh_per_km2_yr: float | None = None
    solar_petela_fx: float = SOLAR_PETELA_FX
    net_primary_productivity_mwh_ex_per_km2_yr: float | None = None
    carbon_stock_tco2_per_km2: float | None = None
    watershed_thermal_limit_c: float | None = None
    ambient_sink_c: float = CANONICAL_T0_C
    fidelity_tier: str = "F2"
    source_id: str = "SRC-REF-BIOSPHERE"
    source_citation: str = ""
    license: str = LICENSE_CC0
    redistributable: str = "Y"
    data_quality_flag: str = "reference_calculation"

    def to_row(self) -> dict[str, Any]:
        return asdict(self)

    def captured_solar_exergy_mwh_per_km2_yr(self) -> float | None:
        """Accessible solar exergy of the incident radiation, if it is published."""
        if self.incident_solar_mwh_per_km2_yr is None:
            return None
        return self.incident_solar_mwh_per_km2_yr * self.solar_petela_fx


def default_biosphere_stocks() -> list[BiosphereStockRecord]:
    """Curated open biosphere stocks; missing local data stays F0, never invented."""
    out: list[BiosphereStockRecord] = []
    for row in STOCK_ROWS:
        if len(row) != STOCK_ROW_WIDTH:
            raise ValueError(f"{row[0]}: malformed stock row")
        (stock_id, biome, geo, year, area, solar, npp, carbon, limit, cite, tier) = row
        if biome not in BIOME_TYPES:
            raise ValueError(f"{stock_id}: unknown biome type")
        out.append(
            BiosphereStockRecord(
                stock_id=stock_id,
                biome_type=biome,
                geo_code=geo,
                year=year,
                area_km2=area,
                incident_solar_mwh_per_km2_yr=solar,
                net_primary_productivity_mwh_ex_per_km2_yr=npp,
                carbon_stock_tco2_per_km2=carbon,
                watershed_thermal_limit_c=limit,
                fidelity_tier=tier,
                source_citation=cite,
            )
        )
    return out


def ideal_mixing_work_kj_per_mol(
    concentration_in_ppm: float, concentration_out_ppm: float, *, sink_c: float
) -> float:
    """Reversible work to move one mole of target between two ppm levels.

    This is the chemical-potential difference of an ideal dilute solution,
    ``R*T0*|ln(c_in / c_out)|`` in kJ per mole of target. It is symmetric in
    direction: scrubbing a gas out of air and concentrating it into a product
    cost the same ideal work, and equal concentrations give exactly zero.
    """
    cin = _finite(concentration_in_ppm, "concentration_in_ppm")
    cout = _finite(concentration_out_ppm, "concentration_out_ppm")
    t0_k = _finite(sink_c, "sink_c") + KELVIN_OFFSET
    if cin <= 0.0 or cout <= 0.0:
        raise ValueError("concentrations must be positive ppm values")
    return GAS_CONSTANT_KJ_PER_MOL_K * t0_k * abs(math.log(cin / cout))


@dataclass
class RestorationBenchmarkRecord:
    """One restoration separation task with its floor and empirical consumption."""

    restoration_id: str
    intervention_type: str
    target_species: str = ""
    concentration_in_ppm: float | None = None
    concentration_out_ppm: float | None = None
    theoretical_min_mwh_ex_per_unit: float | None = None
    empirical_mwh_ex_per_unit: float | None = None
    unit_label: str = "unit"
    second_law_efficiency: float | None = None
    ambient_sink_c: float = CANONICAL_T0_C
    source_id: str = "SRC-REF-BIOSPHERE"
    source_citation: str = ""
    license: str = LICENSE_CC0
    redistributable: str = "Y"
    data_quality_flag: str = "reference_calculation"

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


def separation_floor_mwh_per_unit(
    concentration_in_ppm: float,
    concentration_out_ppm: float,
    moles_per_unit: float,
    *,
    sink_c: float = CANONICAL_T0_C,
) -> float:
    """Ideal separation exergy floor in MWh per reported unit of product."""
    moles = _finite(moles_per_unit, "moles_per_unit")
    if moles < 0.0:
        raise ValueError("moles_per_unit must be non-negative")
    if moles == 0.0:
        return 0.0
    kj = ideal_mixing_work_kj_per_mol(
        concentration_in_ppm, concentration_out_ppm, sink_c=sink_c
    )
    return kj * moles * 1.0e-3 * MWH_PER_MJ


def default_restoration_benchmarks() -> list[RestorationBenchmarkRecord]:
    """Curated open restoration benchmarks with exact ideal separation floors."""
    out: list[RestorationBenchmarkRecord] = []
    for (
        restoration_id,
        intervention,
        species,
        cin,
        cout,
        unit,
        moles_per_unit,
        empirical,
        cite,
    ) in RESTORATION_ROWS:
        if intervention not in INTERVENTION_TYPES:
            raise ValueError(f"{restoration_id}: unknown intervention type")
        floor = separation_floor_mwh_per_unit(cin, cout, moles_per_unit)
        eff = floor / empirical if empirical > 0 else None
        out.append(
            RestorationBenchmarkRecord(
                restoration_id=restoration_id,
                intervention_type=intervention,
                target_species=species,
                concentration_in_ppm=cin,
                concentration_out_ppm=cout,
                theoretical_min_mwh_ex_per_unit=floor,
                empirical_mwh_ex_per_unit=empirical,
                unit_label=unit,
                second_law_efficiency=None if eff is None else min(eff, 1.0),
                source_citation=cite,
            )
        )
    return out


def restoration_floors(
    rows: Iterable[RestorationBenchmarkRecord] | None = None,
) -> list[dict[str, Any]]:
    """Public rows ranked by remaining Second-Law headroom (largest first)."""
    items = list(rows) if rows is not None else default_restoration_benchmarks()
    public = [
        r
        for r in items
        if r.redistributable == "Y" and r.data_quality_flag != "example"
    ]
    payload = []
    for rec in public:
        empirical = float(rec.empirical_mwh_ex_per_unit or 0.0)
        floor = float(rec.theoretical_min_mwh_ex_per_unit or 0.0)
        payload.append(
            {
                **rec.to_row(),
                "headroom_mwh_ex_per_unit": max(0.0, empirical - floor),
            }
        )
    payload.sort(key=lambda r: (-r["headroom_mwh_ex_per_unit"], r["restoration_id"]))
    return payload


BIOSPHERE_FLOORS_VIEW = """
CREATE VIEW v_biosphere_restoration_floors AS
SELECT
    restoration_id, intervention_type, target_species,
    concentration_in_ppm, concentration_out_ppm,
    theoretical_min_mwh_ex_per_unit, empirical_mwh_ex_per_unit, unit_label,
    second_law_efficiency, ambient_sink_c, source_id, license,
    MAX(COALESCE(empirical_mwh_ex_per_unit, 0.0)
        - COALESCE(theoretical_min_mwh_ex_per_unit, 0.0), 0.0)
        AS headroom_mwh_ex_per_unit
FROM restoration_benchmarks
WHERE redistributable = 'Y' AND data_quality_flag != 'example'
ORDER BY headroom_mwh_ex_per_unit DESC, restoration_id
"""

# Energy rows are pre-aggregated per geo_code so the join can only annotate,
# never multiply, an energy total.
INDUSTRIAL_BIOSPHERE_INTERFACE_VIEW = """
CREATE VIEW v_industrial_biosphere_interface AS
WITH industrial AS (
    SELECT
        geo_code,
        COUNT(*) AS record_count,
        SUM(COALESCE(energy_mwh, 0.0)) AS industrial_energy_mwh,
        SUM(COALESCE(accessible_exergy_mwh, 0.0)) AS industrial_exergy_mwh
    FROM records
    GROUP BY geo_code
)
SELECT
    i.geo_code,
    i.record_count,
    i.industrial_energy_mwh,
    i.industrial_exergy_mwh,
    b.stock_id,
    b.biome_type,
    b.area_km2,
    b.net_primary_productivity_mwh_ex_per_km2_yr,
    b.incident_solar_mwh_per_km2_yr * b.solar_petela_fx
        AS captured_solar_exergy_mwh_per_km2_yr,
    b.carbon_stock_tco2_per_km2,
    b.watershed_thermal_limit_c,
    b.fidelity_tier
FROM industrial i
LEFT JOIN biosphere_stocks b ON b.geo_code = i.geo_code
ORDER BY i.industrial_energy_mwh DESC, b.stock_id
"""

BIOSPHERE_TABLES: dict[str, tuple[type, str]] = {
    "biosphere_stocks": (BiosphereStockRecord, "stock_id"),
    "restoration_benchmarks": (RestorationBenchmarkRecord, "restoration_id"),
}
BIOSPHERE_VIEWS: dict[str, str] = {
    "v_biosphere_restoration_floors": "restoration_benchmarks",
}
BIOSPHERE_INTERFACE_VIEW_NAME = "v_industrial_biosphere_interface"
