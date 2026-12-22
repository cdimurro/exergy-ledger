# SCENARIO (Unaudited): EU27 Industrial Process Heat Exergy Wedge

**Scope:** `EU27` | **Useful-Heat Streams Analyzed:** 30

## Executive Summary

Electrifying **490.3 TWh_th** of industrial useful heat (currently requiring **924.6 TWh** of final fuel) needs **367.83-430.15 TWh_e** instead of 1:1 resistance heat. That Exergy Wedge cuts final energy demand by **494.44-556.75 TWh**, avoids **10.02-20.41 GW** of grid generation capacity (at 6000 h/yr), and reduces emissions by **77.58-90.72 MtCO2e**.

| Metric | Value / Interval |
| --- | --- |
| Useful Heat Demand | 490.30 TWh_th |
| Displaced Fossil Final Energy | 924.59 TWh |
| Accessible Exergy | >=248.78 TWh_ex |
| Electricity Needed | 367.83-430.15 TWh_e |
| Exergy Wedge (Final Energy Saved) | 494.44-556.75 TWh |
| Avoided Grid Capacity vs Resistance | 10.02-20.41 GW |
| Emissions Avoided | 77.58-90.72 MtCO2e |

## Breakdown by Thermal Tier

| Thermal Tier | Streams | Useful Heat (TWh_th) | Electricity Needed (TWh_e) | Exergy Wedge Saved (TWh) | Avoided Grid (GW) | Emissions Avoided (MtCO2e) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `direct_electric_furnace_molecular` | 15 | 342.06 | 342.06 | 319.50 | 0.00 | 48.28 |
| `heat_pump_prime` | 12 | 129.62 | 18.52-69.47 | 151.43-202.39 | 10.02-18.52 | 25.56-36.30 |
| `hybrid_mvr_thermal_battery` | 3 | 18.62 | 7.26-18.62 | 23.51-34.87 | 0.00-1.89 | 3.74-6.14 |

## Top Sectors

| Sector | Streams | Useful Heat (TWh_th) | Exergy Wedge Saved (TWh) | Avoided Grid (GW) |
| --- | ---: | ---: | ---: | ---: |
| `17` | 2 | 84.23 | 78.91-110.05 | 6.13-11.32 |
| `231-239` | 4 | 102.77 | 89.38-95.51 | 0.12-1.14 |
| `2410` | 6 | 91.58 | 81.77-81.98 | 0.04-0.08 |
| `20` | 2 | 47.23 | 58.05-62.68 | 0.91-1.68 |
| `2394` | 3 | 75.85 | 61.04-62.21 | 0.23-0.42 |
| `10-12` | 2 | 27.11 | 44.85-56.83 | 1.63-3.62 |
| `28` | 3 | 27.12 | 31.38-32.15 | 0.15-0.28 |
| `2420` | 4 | 18.43 | 25.76-27.95 | 0.01-0.38 |
| `29-30` | 2 | 10.50 | 14.02-15.97 | 0.38-0.71 |
| `13-15` | 1 | 3.71 | 5.39-6.85 | 0.29-0.53 |

## Top 15 Electrification Opportunities (Merit Order)

| Rank | Geo | Sector | Stream | Temp | Modeled COP range | Wedge Saved (TWh) | Notation | Source |
| ---: | --- | --- | --- | --- | ---: | ---: | --- | --- |
| 1 | EU27 | `17` | Pulp and Paper (TWh) / Non-electric process heat (<100 C) | 20-100 C | 1.87-7.00 | 75.97-107.11 | 79.2196 TWh_th, fx = 0.00-0.21 [Th = 20-100 C, T0 = 20 C] | `SRC-IHEU` |
| 2 | EU27 | `10-12` | Food, Beverages and Tobacco (TWh) / Non-electric process heat (<100 C) | 20-100 C | 1.87-7.00 | 39.27-47.54 | 21.0351 TWh_th, fx = 0.00-0.21 [Th = 20-100 C, T0 = 20 C] | `SRC-IHEU` |
| 3 | EU27 | `231-239` | Ceramics and Glass (TWh) / Non-electric process heat (>1000 C) | >1000 C | 1.00 | 74.02 | 90.5873 TWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C] | `SRC-IHEU` |
| 4 | EU27 | `2410` | Primary Steel (TWh) / Non-electric process heat (>1000 C) | >1000 C | 1.00 | 61.82 | 71.3553 TWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C] | `SRC-IHEU` |
| 5 | EU27 | `20` | Chemicals (TWh) / Non-electric process heat (<100 C) | 20-100 C | 1.87-7.00 | 12.83-17.46 | 11.7775 TWh_th, fx = 0.00-0.21 [Th = 20-100 C, T0 = 20 C] | `SRC-IHEU` |
| 6 | EU27 | `20` | Chemicals (TWh) / Non-electric process heat (400-1000 C) | 400-1000 C | 1.00 | 45.22 | 35.4482 TWh_th, fx = 0.56-0.77 [Th = 400-1000 C, T0 = 20 C] | `SRC-IHEU` |
| 7 | EU27 | `29-30` | Transport Equipment (TWh) / Non-electric process heat (<100 C) | 20-100 C | 1.87-7.00 | 8.07-10.02 | 4.95825 TWh_th, fx = 0.00-0.21 [Th = 20-100 C, T0 = 20 C] | `SRC-IHEU` |
| 8 | EU27 | `2394` | Cement (TWh) / Non-electric process heat (400-1000 C) | 400-1000 C | 1.00 | 30.21 | 24.438 TWh_th, fx = 0.56-0.77 [Th = 400-1000 C, T0 = 20 C] | `SRC-IHEU` |
| 9 | EU27 | `231-239` | Ceramics and Glass (TWh) / Non-electric process heat (100-400 C) | 100-400 C | 1.00-2.57 | 12.65-18.19 | 9.08019 TWh_th, fx = 0.21-0.56 [Th = 100-400 C, T0 = 20 C] | `SRC-IHEU` |
| 10 | EU27 | `2394` | Cement (TWh) / Non-electric process heat (>1000 C) | >1000 C | 1.00 | 28.05 | 48.4379 TWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C] | `SRC-IHEU` |
| 11 | EU27 | `13-15` | Textiles and Leather (TWh) / Non-electric process heat (<100 C) | 20-100 C | 1.87-7.00 | 5.39-6.85 | 3.71093 TWh_th, fx = 0.00-0.21 [Th = 20-100 C, T0 = 20 C] | `SRC-IHEU` |
| 12 | EU27 | `2420` | Non-ferrous Metals (TWh) / Non-electric process heat (>1000 C) | >1000 C | 1.00 | 19.37 | 13.8614 TWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C] | `SRC-IHEU` |
| 13 | EU27 | `28` | Machinery and Equipment (TWh) / Non-electric process heat (>1000 C) | >1000 C | 1.00 | 15.54 | 14.2983 TWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C] | `SRC-IHEU` |
| 14 | EU27 | `16` | Wood and Wood Products (TWh) / Non-electric process heat (<100 C) | 20-100 C | 1.87-7.00 | 3.89-4.58 | 1.76919 TWh_th, fx = 0.00-0.21 [Th = 20-100 C, T0 = 20 C] | `SRC-IHEU` |
| 15 | EU27 | `28` | Machinery and Equipment (TWh) / Non-electric process heat (400-1000 C) | 400-1000 C | 1.00 | 14.10 | 10.8496 TWh_th, fx = 0.56-0.77 [Th = 400-1000 C, T0 = 20 C] | `SRC-IHEU` |

## Screening Assumptions & Caveats

- Second-law heat-pump efficiency interval: `0.40-0.55` times the reciprocal of the applicable exergy factor (capped at `COP <= 7.0`).
- For isothermal service, the reciprocal is the reversible heating COP ceiling between the stated service temperature and reference T0. It is not a minimum or a prediction of equipment COP.
- Fallback boiler HHV efficiency (only when no linked `final` stage exists in `chain_id`): `0.85`.
- Reference natural gas combustion factor (HHV): `182.0 gCO2e/kWh`.
- Capacity factor denominator: `6000 h/yr`.
- **Caveat:** Screening-level thermodynamic bounds derived from sector-aggregate temperature bins and default second-law efficiencies. These figures are not site-specific measurements, equipment quotes, or engineering design certifications.

## Scenario Layer Notice & Sensitivity Ranges

- **Layer:** `modeled_scenario` (`unaudited_screening_model`)

### Assumptions Table

| Parameter | Baseline | Sensitivity Low | Sensitivity High | Unit | Caveat |
| --- | --- | --- | --- | --- | --- |
| Heat-pump second-law efficiency (eta_II) | 0.40-0.55 | 0.35 | 0.60 | fraction of Carnot COP | Screening literature band; varies by refrigerant, lift, and part-load. |
| Maximum practical COP ceiling | 7.0 | 5.0 | 7.0 | dimensionless | Prevents unphysical divergence near T0. |
| Fallback displaced boiler efficiency (HHV) | 0.85 | 0.75 | 0.92 | MWh_th / MWh_HHV | Used only when no linked final-stage chain record exists. |
| Annual equivalent operating hours | 6000 | 4000 | 8000 | h/yr | Translates annual TWh_e avoided into average GW capacity. |
| Grid & natural gas carbon intensities | Grid: Ember/eGRID; Gas: 182 | 50% cleaner grid | marginal fossil grid | gCO2e/kWh | Annual-average intensity; not marginal hourly dispatch. |

### Sensitivity Cases

| Case | eta_II | Hours/yr | Electricity Needed (TWh_e) | Exergy Wedge Saved (TWh) | Avoided Grid (GW) |
| --- | --- | ---: | ---: | ---: | ---: |
| `conservative` | 0.35-0.35 | 8000 | 372.0-440.1 | 484.5-552.6 | 6.3-14.8 |
| `baseline` | 0.40-0.55 | 6000 | 367.8-430.1 | 494.4-556.8 | 10.0-20.4 |
| `optimistic` | 0.60-0.60 | 4000 | 367.2-405.9 | 518.7-557.4 | 21.1-30.8 |
