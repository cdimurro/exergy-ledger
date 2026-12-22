# Data Card: Exergy Ledger (v0.3)

## Summary

Exergy Ledger is an open, MIT-licensed four-layer physical-state energy-quality database linking immutable upstream publisher energy records (`MWh`) to physical states (`source_c`, `return_c`, `sink_c`, pressure, phase), deterministic thermodynamic exergy factors (`fx`) at `T0 = 20.0 C` via `quantity-and-quality`, non-overlapping canonical SQL views, and plain-language work-equivalent notation.

**Core release scope (what is verified vs. what is modeled):**
1. **Verified Empirical Core (`data/published/`, GitHub Release assets):** Immutable upstream publisher values (`20,124` records across `9` live open sources in the v0.5.3 default build; `pass=20,124, warn=0, fail=0`, `14,819` chains, `103` verified Second-Law chains) paired with deterministic Layer-3 thermodynamic bounds (`fx`, `fx_low`, `fx_high`, `fx_high_open`), `record_scope` deduplication classifications, `24` SQLite views (`17` core, `7` companion), and per-source missing-state (`F0`) accounting.
2. **Additive Open Companion Tables (`companion_*`):** Open DOE ITAC energy-saving measure capex/savings, HPLib heat-pump COP curves, and transparent service-cost accounting linked by stable IDs without modifying physical Layer 1–3 records.
3. **Modeled Scenarios (`data/published/scenarios/`, `exergy_ledger.scenarios`):** Policy/engineering projections (`electrification-wedge` and synthetic 10-archetype `symbiosis`) separated from the empirical core and shipped with explicit assumptions tables and sensitivity bounds.
4. **QA Benchmarks (`benchmarks/`):** `exergy_qa_benchmark_v3.json` (30 cases, 21/9 locked dev-test split, independent answer key from `rl/src/exergy_rl/oracle.py`) supersedes the draft v1 self-consistency suite. Both remain `expert_reviewed: false` with zero recorded LLM runs (`benchmarks/REVIEW_PROTOCOL.md`).

---

## Upstream Sources, Scope & Licenses

| Source ID | Dataset | Spatial / Temporal Coverage | License | Redistributable | Physical-State Fidelity |
|---|---|---|---|---|---|
| `SRC-IHEU` | IndustryHeat-EU v1.0.0 (Zenodo `17414346`) | EU27 + 27 Member States, 12 subsectors, 7 demand/temperature bands (2021) | CC-BY-4.0 | Yes | `F1` / `F2` (closed intervals + `>1000 C` open upper bin; structured `stream_id` per subsector/band) |
| `SRC-EUROSTAT` | Eurostat Complete Energy Balances (`nrg_bal_c`) | 38 European economies + EU27, 2022–2024 | CC-BY-4.0 | Yes | Electricity `F1` (`fx=1.0`), LHV fuels `F1`, derived heat/renewables `F0` |
| `SRC-EIA-SEDS` | US EIA State Energy Data System (SEDS) | 50 US states + DC + USA national, 2022–2024 | US-Gov-Public-Domain | Yes | Electricity & HHV natural gas `F1`; explicit `coal` and `diesel` HHV carriers preserved at `F0` |
| `SRC-DOE-ITAC` | US DOE Industrial Training & Assessment Centers (ITAC/IAC) | 4,025 US manufacturing plant audits (`FY 2020–2026`; joint-center duplicates, 1 MMBtu placeholder sentinels, duplicated fuel entries and implausibly cheap fuel outliers removed) | US-Gov-Public-Domain | Yes | Metered facility electricity & natural gas `F2`; other fuels `F0`; isolated via `v_facility_audits` |
| `SRC-EMBER` | Ember Yearly Electricity Data | 209 countries/economies, 2022–2025 | CC-BY-4.0 | Yes | Electricity generation (`secondary`) & demand (`final`), `F1` (`fx = 1.0`) |
| `SRC-EGRID` | EPA eGRID 2023 Summary Tables Rev 2 | USA national, 27 subregions, 50 states + DC/PR | US-Gov-Public-Domain | Yes | Electricity generation & emission factors (`secondary`, `F1`) |
| `SRC-XAI4HEAT` | XAI4HEAT District Heating SCADA 2024 (Mendeley `2mwc6x6kwb.1`) | 5 residential district-heating substations in Niš, Serbia, 2019–2024 (95 monthly chains, 190 rows) | CC-BY-4.0 | Yes | `F3` (measured `source_c`, `return_c`, outdoor `sink_c`, all 95 `final -> useful` chains verified Second-Law `OK`) |
| `SRC-NREL-THERM` | NREL Manufacturing Thermal Energy Use in 2014 (DOI `10.7799/1570008`) | 50 US states + DC, 18 NAICS-3 subsectors, 5 process-heat temperature bands (2,360 rows, `3,246.85 TWh` combusted fuel basis) | DOE-NREL-Open-Data | Yes | `F1` bounded thermal bins (`<100`, `100–200`, `200–400`, `400–1000`, `>1000 C`) |
| `SRC-REF-PHYSICS` | Deterministic physical reference chains | `geo_code = REF` (non-empirical) | CC0-1.0 | Yes | `F3` / `F2` (separated via `data_quality_flag = reference_calculation`) |

Proprietary datasets (`SRC-IEA`, `SRC-EI`) are schema-mapped only; no proprietary publisher data is stored, committed, or redistributed (enforced by validation rule V14).

---

## Deduplication & Anti-Double-Counting Guarantees (v0.3)

Because energy statistics contain regional aggregates (`EU27`, `USA`), sector totals (`TOTAL`), multiple years, multiple conversion stages, facility samples, and overlapping publishers, summing raw `records` directly severely overcounts. Exergy Ledger solves this structurally via `record_scope` and `17` core SQL views (self-documented in `v_ledger_catalog`):

- **`v_global_reconciled` (`1,323` rows, `45,691.67 TWh`):** Cross-source non-overlapping global final energy across `259` unique jurisdictions (`0` cross-source geo overlaps): `SRC-EUROSTAT` (`38` European economies), `SRC-EIA-SEDS` (`51` US states + DC), and `SRC-EMBER` (`170` rest-of-world countries).
- **`v_canonical_leaf` (`12,948` rows):** Within-source non-overlapping leaf records (latest year, single primary stage per source, excluding regional aggregates, `TOTAL` sector rollups when subsectors exist, and eGRID subregion overlaps).
- **`v_country_summary` (`259` rows) & `v_source_summary` (`9` rows):** Ready-to-query jurisdiction and publisher rollups (energy TWh, known accessible exergy TWh, and `F0` blindness %).
- **`v_industrial_heat_bands` (`3,052` leaf rows):** Side-by-side EU27 Member State useful industrial heat (`SRC-IHEU`) and US 50-state+DC manufacturing fuel-combustion heat (`SRC-NREL-THERM`) by temperature band. New builds report the reversible heating COP ceiling `Th/(Th - Tc)` at the stated point or closed upper heat temperature `Th` and reference `T0` as `Tc` (Kelvin). This is not an equipment COP forecast or a lower bound. The older v0.4.3 SQLite view calls its historical reciprocal exergy factor `carnot_cop_floor_upper`; do not interpret that column as a COP bound.
- **`v_electrification_opportunities_leaf` (`451` rows):** Useful heat `<= 400 C` excluding regional rollups.
- **`v_multi_stage_chains` (`1,693` chains, `103` verified Second-Law `OK`):** Filters `chains` (`14,819` total) to genuine multi-stage (`stage_count >= 2`) conversion chains including all `95` metered `F3` XAI4HEAT substation chains.
- **`v_facility_audits` (`7,825` rows):** Isolates plant-level DOE ITAC audits (`7,635`) and metered XAI4HEAT district-heating substation records (`190`) from national balances.

---

## Known Limitations & Epistemic Boundaries

1. **Missing-Temperature & Basis Blindness (`F0`) Is Uneven Across Sources:**
   - National balances (`SRC-EUROSTAT`, `SRC-EIA-SEDS`) omit delivery temperatures on derived heat and lack HHV chemical-exergy reference factors for coal and distillate oil (`CLICB`, `DFICB`). Exergy Ledger **never invents point temperatures or unverified chemical-exergy ratios**; those rows remain `F0` until resolved from physics (IAPWS-IF97 steam saturation), telemetry, or a cited dictionary entry.
2. **Temperature Dictionary Ranges Are Cited Screening Bounds, Not Site Measurements:**
   - `data/temperature_dictionary.json` contains 33 literature-cited process, equipment, and end-use temperature ranges (`temp_c_min` to `temp_c_max`, with `citation` and `source_url`), returning `evidence_class = Bounded` / `fidelity_tier = F1`, never measured `F3`.
3. **Open Upper Bin (`>1000 C`) Preservation:**
   - For high-temperature industrial heat above `1000 C`, only the lower Carnot bound (`fx >= 0.770` at `T0 = 20 C`) is asserted; `fx_high` stays `null` with `fx_high_open = true` (V08).
4. **Substitution Primary Energy Guard (V18):**
   - Counterfactual substitution primary energy records have `fx = null` and `accessible_exergy_mwh = null`.
5. **Modeled Scenarios Are Not Empirical Measurements:**
   - `electrification-wedge` uses explicit assumed heat-pump COP curves (`COP = 0.45 * COP_Carnot` capped at `[1.5, 4.5]`), `6,000 h/yr` operating hours, and illustrative grid/fossil emission intensities.
   - `symbiosis` relies on 10 synthetic illustrative industrial archetypes (`SYMB-*`), not geolocated plant registries.
6. **Benchmark Review Status:**
   - `exergy_qa_benchmark_v3.json` fixes v1's circularity via an independent oracle (`rl/src/exergy_rl/oracle.py`, agreeing with `exergy_ledger` to `3e-14`) and locked held-out split, but remains `expert_reviewed: false` with `0` recorded LLM runs.
