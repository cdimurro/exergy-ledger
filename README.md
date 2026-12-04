# Exergy Ledger (v0.2)

**Energy statistics tell you how many megawatt-hours were used, not what work they can do.** Exergy Ledger pairs open energy records (`MWh`) with physical state (`temperature`, `pressure`, `phase`), deterministic **exergy quality (`fx`)**, **accessible exergy (`MWh_ex`)**, and plain-language work equivalents.

> *Example (`T0 = 20 C`):* `1 MWh of 80 °C heat can do at most the work of 0.17 MWh of electricity.`

Exergy Ledger complements `cdimurro`'s open exergy stack:
- [`exergy-factor`](https://github.com/cdimurro/exergy-factor): public specification & interactive reference (`exergyfactor.com`)
- [`quantity-and-quality`](https://github.com/cdimurro/quantity-and-quality): deterministic `fx` kernel (`v0.13.3`)
- [`the-exergy-imperative`](https://github.com/cdimurro/the-exergy-imperative): engineering, emissions, health & economics toolkit

---

## Verified Empirical Headlines (8 Open Sources, 18,708 Records)

These findings come directly from upstream publisher data and deterministic Layer-3 thermodynamics (with zero modeled COP, load-factor, or synthetic plant assumptions):

1. **Economy-Wide Energy Quality Gap (EU27 Industrial Heat, `SRC-IHEU`):**
   - Of **1,039.54 TWh_th** of EU27 useful industrial heat, **52.8% (549.25 TWh_th)** lacks a published temperature band (`F0`, primarily non-electric steam boilers and electric thermal).
   - Across the **490.30 TWh_th** with reported temperature bands, **26.4% (129.62 TWh_th, or 12.5% of total useful heat)** sits below `fx = 0.21` (`<= 100 C`), with minimum total accessible exergy **>= 248.78 TWh_ex**.
   - Full verified breakdown written to `data/published/eu_industrial_heat_energy_vs_exergy.md` & `.json` on every build.
2. **Per-Source Missing-Temperature Blindness (`F0` Share with Deduplicated Denominator):**
   - Across **55,693.32 TWh** of deduplicated leaf empirical energy (10,876 latest-year/single-stage leaf records across 18,687 raw empirical rows), **4,050.31 TWh (7.27%)** lacks physical-state metadata (`F0`): `SRC-EUROSTAT` **16.00%** (1,848.48 / 11,555.00 TWh final), `SRC-IHEU` **69.18%** (1,602.21 / 2,315.84 TWh final), `SRC-EIA-SEDS` **5.86%** (592.11 / 10,110.27 TWh final), `SRC-DOE-ITAC` **8.64%** (7.51 / 86.89 TWh plant audits), and **0.00%** for `SRC-EMBER`, `SRC-EGRID`, and `SRC-XAI4HEAT`.
   - Full per-source table written to `data/published/exergy_blindness_index.md` & `.json` (`by_source`).

Exergy Ledger is the open physical-state data engine powering the **Exergy Factor** Global Ledger ([`exergyfactor.com/ledger.html`](https://exergyfactor.com/ledger.html)). You can also preview the local explorer via `exergy-ledger serve` (`web/`), and see [`DATA_CARD.md`](DATA_CARD.md) for source licenses, exact limitations, and [`CITATION.cff`](CITATION.cff) for citation metadata.

---

## Resolving Missing Temperatures (Barrier 2) & Plain-Language Gloss (Barrier 1)

Two core capabilities address why practitioners struggle to adopt exergy accounting:

1. **Plain-Language Work Gloss & Distinguishability (`notation.py`):**
   - `format_plain_gloss(...)` turns any record into a clear sentence: e.g. `"1 MWh of 80 °C heat can do at most the work of 0.17 MWh of electricity."`
   - `explain_distinguishability(...)` (backed by `quantity_quality.assess_distinguishability`) states when temperature intervals overlap or stay strictly separated.
2. **Cited Temperature Dictionary & Resolver (`resolver.py`, `data/temperature_dictionary.json`):**
   - Resolves missing temperatures in strict precedence without inventing point estimates:
     1. Measured/setpoint temperature (`F3` / `F2`)
     2. Steam pressure -> IAPWS-IF97 saturation temperature via `quantity_quality` / `CoolProp` (`F2`)
     3. Nameplate supply/return/pressure fields (`F1`)
     4. Cited 24-entry `temperature_dictionary.json` (`F1` interval with `citation` & `source_url`)
     5. Conservative `F0` `[0, 1)` open range + **one targeted `next_question`**
   - Available via CLI (`exergy-ledger resolve`), HTTP (`GET /api/v1/resolve`), and MCP (`resolve_temperature_state`).

---

## Four-Layer Architecture

1. **Layer 1 — Source (Immutable):** Verbatim publisher values, units, labels, citations, license, `redistributable` flag, and SHA-256 fingerprint.
2. **Layer 2 — Physical State:** Canonical carrier, stage (`primary`, `secondary`, `final`, `useful`, `applied`), `energy_mwh` (nullable at `applied`), temperatures (`source_c`, `source_c_min`, `source_c_max`, `return_c`, `sink_c`, `cold_service_c`, `ambient_sink_c`), pressure, phase, geography, sector, and boundary.
3. **Layer 3 — Quality (Derived, Versioned):** Deterministic `fx`, interval bounds (`fx_low`, `fx_high`, `fx_high_open` for `>1000 C`), and accessible exergy (`MWh_ex`) at canonical `T0 = 20.0 C` (recomputable in one command).
4. **Layer 4 — Presentation:** Self-verifying notation, plain-language electricity-equivalent gloss, `Chain_View`, SQLite, Parquet, CSV, JSONL, Excel v0.2, Static Browser Explorer (live `T0` slider + DuckDB-WASM SQL drawer), HTTP/Sheets API, CLI, and 12-tool MCP server.

---

## Epistemic Separation: Verified Core vs. Modeled Scenarios vs. Draft Benchmark

| Layer / Artifact | Epistemic Status | Location | Notes |
|---|---|---|---|
| **Verified Empirical Core** | Publisher values + deterministic `quantity-and-quality` bounds | `data/published/`, `eu_industrial_heat_energy_vs_exergy.*`, `exergy_blindness_index.*` | Zero assumed COPs, load hours, or synthetic sites. |
| **Modeled Scenarios** | Projection / screening under explicit assumptions | `data/published/scenarios/`, `exergy_ledger.scenarios` (`wedge`, `symbiosis`) | Includes `assumptions_table` and `sensitivity_ranges`; synthetic `SYMB-*` archetypes are illustrative only. |
| **QA Benchmark v1.0** | **Draft unreviewed self-consistency suite** | `benchmarks/exergy_qa_benchmark_v1.json`, `exergy_ledger.benchmark` | `expert_reviewed: false`, `llm_runs_recorded: 0`. Held-out split is a scaffold pending external authoring. |

---

## Quickstart

```bash
python -m pip install -e ".[dev]"

# Full glocal build (verified SQLite/Parquet/CSV/JSONL/Excel/Web + verified reports + labeled scenarios)
exergy-ledger build --raw-dir data/raw --output-dir data/published --web-dir web

# Strict release-gate validation (V01-V18 + JSON Schema)
exergy-ledger validate data/published/exergy_ledger.sqlite --release-mode --json-schema

# Resolve an unknown or pressure-only thermal flow without inventing a point temperature
exergy-ledger resolve --pressure-bar-g 10 --energy-mwh 50
exergy-ledger resolve --process-key pasteurization --energy-mwh 10
exergy-ledger resolve --list-dictionary

# Launch interactive Browser Explorer + zero-dependency REST / Google Sheets API
exergy-ledger serve --db data/published/exergy_ledger.sqlite --web-dir web --port 8080

# Verified F0 Missing-Temperature Blindness Breakdown (with per-source denominators)
exergy-ledger blindness --db data/published/exergy_ledger.sqlite --top 20

# Labeled Modeled Scenarios (outputs include explicit assumptions_table & sensitivity_ranges)
exergy-ledger wedge --db data/published/exergy_ledger.sqlite --geo EU27
exergy-ledger symbiosis --max-distance-km 10

# Audit / Compliance CSV Bridges (EPA ENERGY STAR, ISO 50001 / EU EED, GHG Protocol)
exergy-ledger audit-import --bridge energy-star --input site_energy_star.csv --output-md roadmap.md

# Validate a community Physical State Pack contribution
exergy-ledger validate-pack contributions/example_state_pack.json

# Run the draft 25-case self-consistency QA check
exergy-ledger benchmark

# One-command dead-state T0 recomputation (e.g. 25 C)
exergy-ledger recompute --input data/published/exergy_ledger.sqlite --output data/published/exergy_ledger_t25.parquet --sink-c 25.0

# Launch the 12-tool MCP server for AI agents
exergy-ledger-mcp --db data/published/exergy_ledger.sqlite
```

## HTTP & Google Sheets Endpoints

Run `exergy-ledger serve` to expose:
- `/` — Interactive Static Browser Explorer (verified EU27 & per-source headlines, live `T0` slider, SVG waterfalls, plain-language gloss, notation verifier, DuckDB-WASM SQL drawer)
- `/api/v1/health`, `/api/v1/sources`, `/api/v1/records`, `/api/v1/chains`, `/api/v1/recompute`, `/api/v1/verify-notation`, `/api/v1/resolve`
- `/api/v1/export.csv?geo=EU27&stage=useful&max_temp_c=400` — Ready for `=IMPORTDATA("http://127.0.0.1:8080/api/v1/export.csv?geo=EU27&stage=useful")` in Google Sheets
- `/api/v1/blindness-index`, `/api/v1/storage-tiers`, `/api/v1/electrification-wedge` (modeled scenario), `/api/v1/symbiosis` (modeled scenario), `/api/v1/benchmark` (draft self-consistency check)

## MCP Server (12 Tools)

`list_sources`, `query_ledger`, `get_chain_view`, `find_electrification_opportunities`, `recompute_t0_preview`, `verify_notation`, `resolve_temperature_state`, `analyze_exergy_wedge`, `get_blindness_index`, `match_symbiosis`, `screen_thermal_storage`, and `run_exergy_benchmark`.

## Validation Rules (V01-V18)

All builds pass 18 automated validation rules, including:
- **V08** open-ended high-temperature bin integrity (`>1000 C` sets `fx_high = null`, `fx_high_open = true`, formatted as `fx >= 0.77 [Th > 1000 C, T0 = 20 C]`)
- **V09 / V10** nullable `energy_value` at `stage = applied` for exergy-only tasks (`applied.exergy_only.v1`)
- **V11** interval-aware chain second-law consistency (`Ex_out_low <= Ex_in_high`)
- **V14** public release license gate (`redistributable = 'Y'` and non-proprietary license)
- **V17** reference vs. empirical separation (`geo_code = 'REF'` requires `data_quality_flag = 'reference_calculation'`)
- **V18** counterfactual substitution primary-energy guard (blocks `fx` and accessible exergy on substitution-method primary records)

## Development & Tests

```bash
python -m pytest -v
python -m ruff check src tests
python -m ruff format --check src tests
```

## License

- Code and schemas: **Apache-2.0** (`LICENSE`, `NOTICE`)
- Public data outputs: source-attributed under upstream open licenses (`CC0-1.0`, `CC-BY-4.0`, `US-Gov-Public-Domain`); proprietary datasets (`IEA`, `Energy Institute`) are never stored or redistributed.
