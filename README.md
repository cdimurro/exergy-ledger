# Exergy Ledger

[![PyPI](https://img.shields.io/pypi/v/exergy-ledger.svg)](https://pypi.org/project/exergy-ledger/)
[![Python](https://img.shields.io/pypi/pyversions/exergy-ledger.svg)](https://pypi.org/project/exergy-ledger/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP Registry](https://img.shields.io/badge/MCP_Registry-io.github.cdimurro%2Fexergy--ledger-blue)](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.cdimurro%2Fexergy-ledger)
[![M8ven Score](https://m8ven.ai/badge/mcp/cdimurro/exergy-ledger)](https://m8ven.ai/mcp/cdimurro/exergy-ledger?s=readme)

**An open physical-state database of energy quality, material circularity, and biosphere integrity.**

Conventional energy statistics tell you how many megawatt-hours were produced or consumed, but not how much useful work that energy can actually perform. 1 MWh of electricity can deliver 1 MWh of useful work, whereas 1 MWh of 80 °C hot water can at most deliver 0.17 MWh of useful work relative to a 20 °C environment.

**Exergy Ledger** exists to bridge this gap. It combines major public energy datasets with physical state metadata (temperature, pressure, phase, and fuel basis) and computes deterministic **exergy quality (`fx`)**, **accessible exergy (`MWh_ex`)**, and plain-language work equivalents across global, national, regional, industrial, and facility scales.

One currency (**accessible exergy**) now covers three physical domains in one SQLite/Parquet/MCP/RL bundle: **energy quality**, **materials & critical-mineral circularity**, and **biosphere & restoration**. The governing principle is **Exergy Matching**: match the quality of the source to the quality the task actually needs, and the destroyed exergy `X_dest = T0 * S_gen` collapses.

*Official Notation:* `1 MWh_th, fx = 0.170 [Th = 80 °C, T0 = 20 °C]`

---

## What You Can Do With Exergy Ledger

- **Compare energy on a useful-work basis:** Evaluate electricity, fuels, steam, district heat, and industrial process heat using a single physically consistent metric (`fx` and `MWh_ex`).
- **Identify electrification and heat-pump opportunities:** Filter industrial and building thermal demand by temperature band (`<100 °C`, `100–400 °C`, `400–1000 °C`, `>1000 °C`) to see where heat pumps, mechanical vapor recompression, or direct electrification deliver the largest primary-energy savings.
- **Analyze conversion chains from primary energy to useful work:** Trace energy and exergy retention across `primary -> secondary -> final -> useful -> applied` stages for real sectors and reference technologies.
- **Measure data gaps in public energy statistics:** Use the built-in **Exergy Blindness Index** to see where national and industrial statistics omit temperature or carrier metadata (`F0`), without ever fabricating point estimates.
- **Query anywhere:** Download ready-to-use **SQLite, Apache Parquet, CSV, JSONL, and Excel** files, explore in the browser with no install, call the read-only HTTP/CSV API, or connect AI assistants via the built-in MCP server.
- **Match supply to demand, not just measure it:** `v_exergy_mismatch` and `v_second_law_headroom` rank where high-quality exergy is being degraded into low-quality demand, so the largest Second-Law and electrification opportunities surface first.
- **Screen material circularity:** Compare virgin ore, tailings, e-waste, black mass, and scrap on an exact ideal-mixing separation floor (`MWh_ex/t`), per tonne of stream and per tonne of contained material, and see where recovery avoids the most exergy.
- **Stay honest about the biosphere:** Ecosystem stocks, solar exergy capture (Petela), watershed thermal limits, and restoration Second-Law floors live in companion tables with an `F0` abstention instead of an invented ecological measurement.

---

## What's Inside the Database

All data in Exergy Ledger comes from verified public-domain or open-licensed sources (`CC0-1.0`, `CC-BY-4.0`, `US-Gov-Public-Domain`). Proprietary datasets are never stored or redistributed.

| Dataset | Coverage | What It Provides | License |
|---|---|---|---|
| **Eurostat Energy Balances** (`nrg_bal_c`) | 38 European economies + EU27 (2022–2024) | Primary, transformation, and sectoral final energy by carrier | CC-BY-4.0 |
| **US EIA SEDS** | 50 US states + DC + National (2022–2024) | State-level industrial, commercial, and residential energy by fuel and electricity | Public Domain |
| **IndustryHeat-EU** | EU27 + 27 Member States (12 subsectors) | Industrial final and useful heat demand broken down by temperature band | CC-BY-4.0 |
| **Ember Yearly Electricity** | 209 countries & economies (2020–2025) | Annual electricity generation, demand, capacity, and emissions intensity | CC-BY-4.0 |
| **EPA eGRID** | US national, 27 subregions, 50 states + DC/PR | Power-sector generation mix and grid emission rates | Public Domain |
| **US DOE ITAC Plant Audits** | 4,025 US manufacturing facilities (`FY >= 2020`) | Metered facility electricity and fuel usage, plus energy-saving measure economics | Public Domain |
| **Physical Reference Chains** | Standard textbook benchmarks | Exact thermodynamic baselines for heat pumps, boilers, steam, chillers, PV, and separation | CC0-1.0 |

### Companion Domains (same database, separate tables)

| Table group | Rows | What It Provides | License |
|---|---|---|---|
| **`material_streams`** | 22 curated streams | 10 materials (Cu, Li, Co, Ni, NdPr_REE, Al, Ti, Fe, Si, P) across 8 stream classes, with exact ideal-mixing separation and declared reduction floors | CC0-1.0 |
| **`waste_feedstock_matches`** | 11 matches | Secondary-to-application matches with exergy saved and entropy avoided per tonne of contained material | CC0-1.0 |
| **`biosphere_stocks`** | 7 stocks | Biome area, incident solar exergy, productivity, carbon stock, and watershed thermal limit | CC0-1.0 |
| **`restoration_benchmarks`** | 8 interventions | Reversible separation floors vs measured consumption for DAC, desalination, nutrient recovery, filtration, scrubbing, and thermal plume cooling | CC0-1.0 |

Materials and biosphere rows never enter `records`, `chains`, `sources`, or `v_global_reconciled`; they join the energy ledger only by `geo_code`, `year`, and `source_id`.

Optional local ingesters are also included for **NREL US manufacturing thermal bands**, **XAI4HEAT district heating SCADA**, **HPLib heat-pump performance maps**, and user-supplied facility CSVs. See [`DATA_CARD.md`](DATA_CARD.md) for full provenance, scope, and limitations.

---

## Quickstart

### 1. Install the Python Package & CLI

```bash
pip install -e ".[dev]"
```

Build the complete open database locally (downloads open upstream datasets automatically if not present) and run the automated validation suite:

```bash
exergy-ledger build --download-missing --raw-dir data/raw --output-dir data/published --web-dir web
exergy-ledger validate data/published/exergy_ledger.sqlite --release-mode --json-schema
```

Pre-built **SQLite, Parquet, CSV, Excel, and JSONL** files with SHA-256 checksums are published with the [v0.5.3 data release](https://github.com/cdimurro/exergy-ledger/releases/tag/v0.5.3). Package `0.5.3` defaults to that dataset; record IDs from the earlier v0.4.3 dataset are unchanged. Run `exergy-ledger download-db` to populate the versioned cache; the default asset is checked against an embedded digest, the expected schema and row count, and SQLite `quick_check` before use. The default cached asset is revalidated offline at startup. No download falls back to `latest`. For another dataset tag, `download-db --version <tag>` requires the checksum from that exact release.

### 2. Query Ready-to-Use SQL Views

The SQLite database includes pre-built analytical views for the most common questions:

| View | Use It For |
|---|---|
| `v_global_reconciled` | Global final energy across 259 jurisdictions (`45,692 TWh`) ready for aggregation |
| `v_electrification_opportunities_leaf` | Useful industrial process heat `<= 400 °C` ranked by energy volume (`148.2 TWh_th`) |
| `v_multi_stage_chains` | Multi-stage conversion chains (`1,693` chains) comparing input and output exergy |
| `v_facility_audits` | Metered US plant audits and district-heating substations (`7,825` records across `4,030` sites) |
| `v_reference_chains` | Exact thermodynamic benchmark chains (heat pumps vs. boilers, steam, chillers) |
| `v_exergy_mismatch` | Empirical streams with `fx < 0.45` ranked by destroyed exergy, entropy generated, and matching efficiency |
| `v_second_law_headroom` | Records and multi-stage chains ranked by destroyed exergy and Second-Law efficiency |
| `v_circularity_headroom` | Public material matches ordered by exergy saved per tonne of contained material |
| `v_biosphere_restoration_floors` | Restoration benchmarks with remaining Second-Law headroom |
| `v_industrial_biosphere_interface` | Per-jurisdiction energy rows annotated with local ecosystem stocks and watershed limits (never multiplied) |

```sql
-- Top industrial heat-pump & electrification opportunities (<= 400 °C)
SELECT geo_code, sector_code, ROUND(energy_mwh / 1e6, 2) AS twh_th, notation
FROM v_electrification_opportunities_leaf
ORDER BY energy_mwh DESC
LIMIT 10;
```

### 3. Run the Cookbook Examples

```bash
python examples/01_quickstart_sql_and_views.py
python examples/02_recompute_t0_and_resolve.py
python examples/03_electrification_and_useful_work.py
```

### 4. Resolve Missing Temperatures & Recompute Ambient Conditions

When a dataset omits temperature, Exergy Ledger resolves physical state in strict precedence — measured telemetry -> steam saturation pressure (IAPWS-IF97) -> cited literature range -> conservative unknown (`F0`) — without inventing point estimates:

```bash
# Resolve 10 bar gauge saturated steam to temperature and exergy quality
exergy-ledger resolve --pressure-bar-g 10 --energy-mwh 50

# Look up a cited process temperature band
exergy-ledger resolve --process-key pasteurization --energy-mwh 10

# Recompute the entire database to a different reference temperature (e.g. 25 °C)
exergy-ledger recompute --input data/published/exergy_ledger.sqlite \
  --output data/published/exergy_ledger_t25.parquet --sink-c 25.0
```

### 5. Launch the Browser Explorer, HTTP API, or MCP Server

```bash
# Interactive browser explorer (DuckDB-WASM SQL drawer + live T0 slider) and read-only HTTP/CSV API
exergy-ledger serve --db data/published/exergy_ledger.sqlite --web-dir web --port 8080

# MCP with the pinned GitHub release (add --no-auto-download for offline use)
exergy-ledger-mcp

# MCP with your own local build, not treated as a verified release
exergy-ledger-mcp --db data/published/exergy_ledger.sqlite
```

Key read-only API endpoints when running `exergy-ledger serve`:
- `/` — Interactive browser explorer
- `/api/v1/sources`, `/api/v1/records`, `/api/v1/chains`, `/api/v1/recompute`, `/api/v1/resolve`, `/api/v1/verify-notation`
- `/api/v1/export.csv?geo=EU27&stage=useful&max_temp_c=400` — Direct CSV export (compatible with Google Sheets `=IMPORTDATA(...)`)
- `/api/v1/prices`, `/api/v1/services`, `/api/v1/equipment`, `/api/v1/projects-public` — Open companion benchmark tables
- `/api/v1/materials`, `/api/v1/circularity-matches`, `/api/v1/biosphere`, `/api/v1/restoration` — Open material and biosphere companion tables
- `/api/v1/exergy-mismatch?max_fx=0.45` — Ranked exergy mismatch rows from the published database

`--db` or `EXERGY_LEDGER_DB` selects a caller-supplied database without a release-verification claim. Without either, MCP does not pick up a similarly named file in the working directory. `describe_ledger` and `list_sources` distinguish verified release data, caller-supplied data, and missing/unverified release data. The default stdio surface has 18 tools; clients negotiating MCP `2025-06-18` or `2025-11-25` receive output schemas and structured success payloads alongside the same JSON text provided to older clients.

`find_electrification_opportunities` reports a **reversible heating COP ceiling**, `carnot_heating_cop_ceiling_at_upper_temp`. It uses `Th/(Th - Tc)` in Kelvin, where `Th` is the heat point or closed upper temperature and `Tc` is the row's reference `T0`, not a measured heat-source temperature. It is neither a COP floor nor an equipment-performance prediction. The ceiling is null without a closed hot-side temperature and positive lift. The v0.5.3 dataset uses the same field in `v_industrial_heat_bands`; the older v0.4.3 SQLite asset retains its historical `carnot_cop_floor_upper` column, which should not be used as a COP bound.

MCP tools mirror the same surface: `query_material_circularity`, `query_biosphere_restoration`, and `query_exergy_mismatch` alongside the price, project, service, and accounting tools.

---

## Architecture & Data Integrity

Exergy Ledger separates every record into four clear layers:

1. **Source (Immutable):** Verbatim publisher values, units, labels, citations, license, and SHA-256 fingerprint.
2. **Physical State:** Canonical energy carrier, stage (`primary` through `applied`), temperatures, pressure, phase, geography, sector, and boundary.
3. **Energy Quality (Derived):** Deterministic `fx`, interval bounds (`fx_low`, `fx_high`, open upper bounds for `>1000 °C`), and accessible exergy (`MWh_ex`) at canonical `T0 = 20.0 °C` (`293.15 K`).
4. **Presentation & Exports:** Self-verifying notation, plain-language gloss, multi-stage chain views, SQLite/Parquet/CSV/JSONL/Excel outputs, browser explorer, and API/MCP interfaces.

Every build is verified against **18 automated validation rules (V01–V18)** and JSON Schema Draft 2020-12, enforcing physical bounds, second-law chain consistency, open-ended high-temperature intervals, non-proprietary licensing (V14), and counterfactual substitution-method guards (V18).

The matching and companion views are strictly additive projections: they read `records`, `chains`, and their own companion tables, and none of them changes a core table or a release gate.

Modeled policy scenarios (`electrification-wedge`, `symbiosis`) and open QA benchmarks (`benchmarks/`) are kept strictly separated from the verified empirical core.

---

## Contributing & Development

We welcome new open-licensed dataset ingesters, verified temperature dictionary entries, and community **Physical State Packs** (`contributions/`) that resolve `F0` missing-state gaps. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for guidelines.

```bash
python -m pytest -v
python -m ruff check src tests rl examples
python -m ruff format --check src tests rl examples
```

---

## Related Open-Source Tools

The Exergy Lab stack is five MIT-licensed repositories, each depending only on the layer below it:

| Layer | Repository | Role |
|---|---|---|
| 5 | **Information Physics** | Observation channels, identifiability, and the value of information |
| 4 | **[The Exergy Imperative](https://github.com/cdimurro/the-exergy-imperative)** | Engineering consequences, matching optimizer, materials and biosphere impact, techno-economics |
| 3 | **Exergy Ledger** (this repository) | Unified physical-state database and verifiable RL gym |
| 2 | **[Quantity and Quality](https://github.com/cdimurro/quantity-and-quality)** | Deterministic thermodynamic kernel (`fx`, Gouy-Stodola, cascades, separation work) |
| 1 | **[Exergy Factor](https://exergyfactor.com)** ([GitHub](https://github.com/cdimurro/exergy-factor)) | Public notation standard, web calculator, and Exergy Match Meter |

## Citation & License

- **Code & schemas:** MIT (`LICENSE`, `NOTICE`)
- **Published datasets:** Attributed under upstream open licenses (`CC0-1.0`, `CC-BY-4.0`, `US-Gov-Public-Domain`)
- **Citation metadata:** [`CITATION.cff`](CITATION.cff)

<!-- mcp-name: io.github.cdimurro/exergy-ledger -->
