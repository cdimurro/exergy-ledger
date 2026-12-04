# Data Card: Exergy Ledger (v0.2)

## Summary

Exergy Ledger is an open, four-layer physical-state energy-quality database linking raw publisher energy records (`MWh`) to physical states (`source_c`, `return_c`, `sink_c`, pressure, phase), deterministic thermodynamic exergy factors (`fx`) at `T0 = 20.0 C` via `quantity-and-quality`, and plain-language work-equivalent notation.

**Core release scope (what is verified vs. what is modeled):**
1. **Verified Empirical Core (`data/published/`, `out/`):** Immutable upstream publisher values paired with deterministic Layer-3 thermodynamic bounds (`fx`, `fx_low`, `fx_high`, `fx_high_open`) and per-source missing-temperature (`F0`) accounting.
2. **Modeled Scenarios (`out/scenarios/`, `exergy_ledger.scenarios`):** Policy/engineering projections (`electrification-wedge` and synthetic 10-archetype `symbiosis`) separated from the empirical core and shipped with explicit assumptions tables and sensitivity bounds.
3. **Draft Self-Consistency QA Suite (`benchmarks/exergy_qa_benchmark_v1.json`):** Unreviewed 25-case thermodynamic sanity-check suite (`expert_reviewed: false`, `llm_runs_recorded: 0`). Held-out independent test split is a scaffold pending external authoring.

---

## Upstream Sources, Scope & Licenses

| Source ID | Dataset | Spatial / Temporal Coverage | License | Redistributable | Physical-State Fidelity |
|---|---|---|---|---|---|
| `SRC-IHEU` | IndustryHeat-EU v1.0.0 (Zenodo `17414346`) | EU27 + 27 Member States, 12 subsectors, 7 temperature bands (2022) | CC-BY-4.0 | Yes | `F1` / `F2` (closed intervals + `>1000 C` open upper bin) |
| `SRC-EUROSTAT` | Eurostat Complete Energy Balances (`nrg_bal_c`) | 39 European economies, 2022-2024 | CC-BY-4.0 | Yes | Electricity `F2` (`fx=1.0`), fuels `F1`, heat/end-use largely `F0` |
| `SRC-EIA-SEDS` | US EIA State Energy Data System (SEDS) | 50 US states + DC + USA national, 2022-2024 | US-Gov-Public-Domain | Yes | Electricity `F2`, fuels `F1`, thermal/end-use `F0` |
| `SRC-DOE-ITAC` | US DOE Industrial Training & Assessment Centers (ITAC/IAC) | US manufacturing plant audits (`FY >= 2020`) | US-Gov-Public-Domain | Yes | Plant-level energy/carrier records; thermal streams without temperature flagged `F0` |
| `SRC-EMBER` | Ember Yearly Electricity Data | 215+ countries, 2020-2025 | CC-BY-4.0 | Yes | Electricity generation (`F2`, `fx = 1.0`, primary `fossil_equiv` guarded by V18) |
| `SRC-EGRID` | EPA eGRID 2023 Summary Tables Rev 2 | USA national, 27 subregions, 50 states + DC/PR | US-Gov-Public-Domain | Yes | Electricity generation & emission factors (`F2`) |
| `SRC-XAI4HEAT` | XAI4HEAT District Heating SCADA | Metered supply/return/outdoor telemetry | CC-BY-4.0 | Yes | `F3` (measured `Ts`, `Tr`, `T0`) |
| `SRC-REF-PHYSICS` | Deterministic physical reference chains | `geo_code = REF` (non-empirical) | CC0-1.0 | Yes | `F3` / `F2` (separated via `data_quality_flag = reference_calculation`) |

Proprietary datasets (`SRC-IEA`, `SRC-EI`) are schema-mapped only; no proprietary publisher data is stored, committed, or redistributed (enforced by validation rule V14).

---

## Known Limitations & Epistemic Boundaries

1. **Missing-Temperature Blindness (`F0`) Is Uneven Across Sources:**
   - National and state energy balances (`SRC-EUROSTAT`, `SRC-EIA-SEDS`) and plant-audit rollups (`SRC-DOE-ITAC`) omit process and delivery temperatures on nearly all non-electricity thermal/end-use flows.
   - Exergy Ledger **never invents point temperatures** for `F0` records. Unknown states remain `F0` (`fx_low = 0.0`, `fx_high = 1.0`, `fx_high_open = true`) until resolved from steam pressure (IAPWS-IF97 saturation), nameplate telemetry, or a cited temperature dictionary entry (`exergy-ledger resolve`).
2. **Temperature Dictionary Ranges Are Cited Screening Bounds, Not Site Measurements:**
   - `data/temperature_dictionary.json` contains 24 literature-cited process, equipment, and end-use temperature ranges (`temp_c_min` to `temp_c_max`, with `citation` and `source_url`).
   - Dictionary lookups return `evidence_class = literature_range` and `fidelity_tier = F1`, never measured `F3`.
3. **Open Upper Bin (`>1000 C`) Preservation:**
   - For high-temperature industrial heat above `1000 C`, only the lower Carnot bound (`fx >= 0.770` at `T0 = 20 C`) is asserted; `fx_high` stays `null` with `fx_high_open = true` (V08).
4. **Substitution Primary Energy Guard (V18):**
   - Fossil-equivalent primary energy records (`primary_energy_method = fossil_equivalent_substitution`) have `fx = null` and `accessible_exergy_mwh = null` so counterfactual thermal-equivalent MWh are never multiplied by `fx = 1.0`.
5. **Modeled Scenarios Are Not Empirical Measurements:**
   - `electrification-wedge` relies on assumed heat-pump COP curves (`COP = 0.45 * COP_Carnot` capped at `[1.5, 4.5]`), `6,000 h/yr` operating hours, and grid emission intensities (`0.35 tCO2e/MWh` fossil vs. `0.18 tCO2e/MWh` grid).
   - `symbiosis` relies on 10 synthetic illustrative industrial archetypes (`SYMB-*`), not real geolocated plant registries.
6. **Draft QA Benchmark Circularity:**
   - `benchmarks/exergy_qa_benchmark_v1.json` is an unreviewed draft self-consistency suite where `run_reference_solver()` generated the answer key (`expert_reviewed: false`, `llm_runs_recorded: 0`). It must not be cited as an independent LLM evaluation until externally reviewed and tested on live models against a held-out split.
