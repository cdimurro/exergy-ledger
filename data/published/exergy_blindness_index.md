# Exergy Blindness Index (F0 Missing-State Share)

Verified Layer 1-3 empirical share of reported energy lacking temperature or carrier-state metadata (`fidelity_tier = F0`).
Scope: `deduplicated_leaf_latest_year` (excludes aggregate EU27/USA/TOTAL overlaps, multi-stage double counting, and multi-year duplicate national balances; 20,073 raw empirical rows in DB).

- **Deduplicated empirical records**: 12,926
- **F0 blind records**: 1,803
- **Deduplicated empirical energy**: 58,938.04 TWh
- **F0 blind energy**: 4,048.70 TWh (6.87%)

## Per-Source Exergy Blindness Breakdown

| Source ID | Stage | Records | F0 Records | Total Energy (TWh) | F0 Blind Energy (TWh) | F0 Share (%) | Missing State Fields |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `SRC-EUROSTAT` | `final` | 754 | 234 | 11,555.00 | 1,848.48 | 16.00% | carrier, energy_basis, return_c, sink_c, source_c, source_c_max, source_c_min |
| `SRC-IHEU` | `final` | 1,525 | 951 | 2,315.84 | 1,602.21 | 69.18% | carrier, energy_basis |
| `SRC-EIA-SEDS` | `final` | 397 | 92 | 10,110.27 | 592.11 | 5.86% | chemical_exergy_reference_factor |
| `SRC-DOE-ITAC` | `final` | 7,615 | 526 | 84.75 | 5.90 | 6.96% | carrier, energy_basis |
| `SRC-EMBER` | `final` | 208 | 0 | 27,434.35 | 0.00 | 0.00% | none (F1+) |
| `SRC-EGRID` | `secondary` | 52 | 0 | 4,190.97 | 0.00 | 0.00% | none (F1+) |
| `SRC-NREL-THERM` | `final` | 2,360 | 0 | 3,246.85 | 0.00 | 0.00% | none (F1+) |
| `SRC-XAI4HEAT` | `final` | 15 | 0 | 0.00 | 0.00 | 0.00% | none (F1+) |

## Top 25 Missing-State Bounties

| Rank | Geo | Sector | Carrier | Source | Blind Energy (TWh) | Missing State Fields | Target |
|---:|---|---|---|---|---:|---|---|
| 1 | FRA | RESIDENTIAL | fuel_unspecified | SRC-EUROSTAT | 120.752 | carrier, energy_basis | F1 |
| 2 | DEU | RESIDENTIAL | fuel_unspecified | SRC-EUROSTAT | 96.020 | carrier, energy_basis | F1 |
| 3 | DEU | 20 | fuel_unspecified | SRC-IHEU | 71.463 | carrier, energy_basis | F1 |
| 4 | ITA | RESIDENTIAL | fuel_unspecified | SRC-EUROSTAT | 67.158 | carrier, energy_basis | F1 |
| 5 | NLD | 20 | fuel_unspecified | SRC-IHEU | 64.931 | carrier, energy_basis | F1 |
| 6 | POL | RESIDENTIAL | fuel_unspecified | SRC-EUROSTAT | 60.252 | carrier, energy_basis | F1 |
| 7 | SWE | C | fuel_unspecified | SRC-EUROSTAT | 59.943 | carrier, energy_basis | F1 |
| 8 | DEU | 2410 | fuel_unspecified | SRC-IHEU | 58.967 | carrier, energy_basis | F1 |
| 9 | FIN | 17 | fuel_unspecified | SRC-IHEU | 56.399 | carrier, energy_basis | F1 |
| 10 | SWE | 17 | fuel_unspecified | SRC-IHEU | 50.904 | carrier, energy_basis | F1 |
| 11 | US-TX | 31-33 | diesel | SRC-EIA-SEDS | 49.377 | chemical_exergy_reference_factor | F1 |
| 12 | DEU | 17 | fuel_unspecified | SRC-IHEU | 45.014 | carrier, energy_basis | F1 |
| 13 | TUR | RESIDENTIAL | fuel_unspecified | SRC-EUROSTAT | 44.988 | carrier, energy_basis | F1 |
| 14 | US-PA | 31-33 | coal | SRC-EIA-SEDS | 44.607 | chemical_exergy_reference_factor | F1 |
| 15 | DEU | C | district_heat | SRC-EUROSTAT | 43.816 | return_c, sink_c, source_c, source_c_max, source_c_min | F2 |
| 16 | DEU | 10-12 | fuel_unspecified | SRC-IHEU | 42.641 | carrier, energy_basis | F1 |
| 17 | US-IN | 31-33 | coal | SRC-EIA-SEDS | 42.488 | chemical_exergy_reference_factor | F1 |
| 18 | FIN | C | fuel_unspecified | SRC-EUROSTAT | 41.934 | carrier, energy_basis | F1 |
| 19 | DEU | 231-239 | fuel_unspecified | SRC-IHEU | 41.383 | carrier, energy_basis | F1 |
| 20 | FRA | 10-12 | fuel_unspecified | SRC-IHEU | 39.682 | carrier, energy_basis | F1 |
| 21 | DEU | RESIDENTIAL | district_heat | SRC-EUROSTAT | 39.343 | return_c, sink_c, source_c, source_c_max, source_c_min | F2 |
| 22 | POL | RESIDENTIAL | district_heat | SRC-EUROSTAT | 38.139 | return_c, sink_c, source_c, source_c_max, source_c_min | F2 |
| 23 | FRA | H | fuel_unspecified | SRC-EUROSTAT | 37.770 | carrier, energy_basis | F1 |
| 24 | DEU | C | fuel_unspecified | SRC-EUROSTAT | 32.952 | carrier, energy_basis | F1 |
| 25 | ROU | RESIDENTIAL | fuel_unspecified | SRC-EUROSTAT | 31.610 | carrier, energy_basis | F1 |
