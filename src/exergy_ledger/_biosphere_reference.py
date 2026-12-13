"""Curated open biosphere and restoration reference rows.

One row per line is intentional: these are data tables, not code, so they are
kept compact and readable rather than expanded by the formatter. Figures are
published open statistics or explicit F0 abstentions, never invented values.
"""

from __future__ import annotations

from typing import Any

# fmt: off
# biome, geo, area_km2, incident solar MWh/km2/yr, NPP MWh_ex/km2/yr,
# carbon stock tCO2/km2, watershed thermal limit C, citation, fidelity tier
STOCK_ROWS: tuple[tuple[Any, ...], ...] = (
    ("BIO-TEM-FOREST-EU", "temperate_forest", "EU27", 2020, 1.6e6, 1.0e6, 55_000.0, 42_000.0, 32.0, "EEA / FAO public forest statistics", "F2"),
    ("BIO-TRO-FOREST-BRA", "tropical_forest", "BRA", 2020, 4.0e6, 1.6e6, 210_000.0, 150_000.0, 36.0, "FAO FRA public statistics", "F2"),
    ("BIO-COAST-WETLAND-USA", "coastal_wetland", "USA", 2020, 2.0e5, 1.2e6, 45_000.0, 60_000.0, 30.0, "USGS / EPA wetland inventory", "F2"),
    ("BIO-MANGROVE-IND", "mangrove", "IND", 2020, 5.0e3, 1.8e6, 120_000.0, 110_000.0, 34.0, "FAO mangrove public statistics", "F2"),
    ("BIO-KELP-USA", "kelp_forest", "USA", 2020, 1.0e4, 9.0e5, 90_000.0, 12_000.0, 26.0, "NOAA public kelp surveys", "F2"),
    ("BIO-CROP-REGEN-USA", "regenerative_cropland", "USA", 2020, 4.0e5, 1.3e6, 34_000.0, 25_000.0, 40.0, "USDA public soil surveys", "F2"),
    ("BIO-FRESH-WATERSHED-DEU", "freshwater_watershed", "DEU", 2020, 3.0e4, 1.1e6, 26_000.0, 8_000.0, 28.0, "EEA public water statistics", "F2"),
)
# id, intervention, species, in ppm, out ppm, unit, moles_per_unit, empirical, citation
RESTORATION_ROWS: tuple[tuple[Any, ...], ...] = (
    ("dac_co2_air_contact", "direct_air_capture", "CO2", 420.0, 1.0e6, "tCO2", 22722.0, 1.75, "DOE/NETL public DAC baselines"),
    ("desal_sea_nacl", "seawater_desalination", "NaCl", 35_000.0, 500.0, "m3_fresh", 599.0, 0.0035, "US DOI / EPA desalination baselines"),
    ("nutrient_n_struvite", "nutrient_n_recovery", "N", 30.0, 4.0, "kg_N", 71.4, 5.0e-4, "US EPA public nutrient recovery data"),
    ("nutrient_p_struvite", "nutrient_p_recovery", "P", 8.0, 1.0, "kg_P", 32.3, 8.0e-4, "US EPA public nutrient recovery data"),
    ("wetland_sediment_ss", "wetland_water_filtration", "TSS", 120.0, 10.0, "m3_water", 1100.0, 0.004, "US EPA public wetland treatment data"),
    ("soil_carbon_rebuild", "soil_carbon_rebuild", "CO2", 1.0e4, 420.0, "tCO2", 22722.0, 0.9, "USDA public soil carbon ranges"),
    ("so2_scrubber", "flue_so2_scrubber", "SO2", 1200.0, 50.0, "tSO2", 15625.0, 0.45, "US EPA public scrubber data"),
    # Heat rejection toward ambient is spontaneous, so this task has no separation floor.
    ("thermal_plume_cooling", "thermal_plume_cooling", "DeltaT", 8.0, 1.0, "MW_th", 0.0, 0.01, "US EPA 316(b) public thermal limits"),
)
STOCK_ROW_WIDTH = 11
# fmt: on
