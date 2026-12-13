# Exergy Ledger

**An open global database of energy quantity and energy quality.**

**[Explore in Browser (No Install)](https://cdimurro.github.io/exergy-ledger/)** · **[Download SQLite / Parquet / CSV](https://github.com/cdimurro/exergy-ledger/releases/latest)** · **[Data Card](DATA_CARD.md)** · **[Contributing](CONTRIBUTING.md)**

Conventional energy statistics tell you how many megawatt-hours were produced or consumed, but not how much useful work that energy can actually perform. Exergy Ledger reports **quantity and quality (`fx`) together** alongside the physical state that makes every number self-verifiable:

```text
1 MWh,    fx = 0.17 [Th = 80 °C, T0 = 20 °C]   # source form unspecified
1 MWh_th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]   # explicitly thermal source
```

At a 20 °C reference environment (`T0`), `1 MWh` of 80 °C heat can perform at most `0.17 MWh` of useful work. Both unqualified (`MWh`) and explicitly typed (`MWh_th`, `MWh_e`, `MWh_cooling`) notation formats are supported across the Python library, CLI, HTTP API, MCP server, and browser auditor, along with minor formatting variations (`°C` vs `C`, `f_x`, `T_h`, Unicode `≥`/`–`, Kelvin inputs, and spaced/parenthesized qualifiers like `MWh(th)`).

| Everyday Energy Stream (`T0 = 20 °C`) | Typical `fx` | Max Useful Work per 1 MWh | Example Notation |
|---|---:|---:|---|
| **Electricity** | `1.00` | `1.00 MWh` | `1 MWh_e, fx = 1.000` |
| **Natural gas (HHV)** | `0.93` | `0.93 MWh` | `1 MWh_HHV, fx = 0.930 [basis = HHV, T_chem = 25 C]` |
| **10 bar g saturated steam (184 °C)** | `0.36` | `0.36 MWh` | `1 MWh_th, fx = 0.359 [Th = 184 °C, T0 = 20 °C]` |
| **80 °C hot water / process heat** | `0.17` | `0.17 MWh` | `1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]` |
| **7 °C chilled water (`T0 = 30 °C`)** | `0.08` | `0.08 MWh` | `1 MWh_cooling, fx = 0.082 [Tcold = 7 °C, T0 = 30 °C]` |

---

## What You Can Do With Exergy Ledger

- **Compare energy on a useful-work basis:** Evaluate electricity, fuels, steam, district heat, and industrial process heat using a single physically consistent metric (`fx` and `MWh_ex`).
- **Identify electrification and heat-pump opportunities:** Filter industrial and building thermal demand by temperature band (`<100 °C`, `100–400 °C`, `400–1000 °C`, `>1000 °C`) to see where heat pumps, mechanical vapor recompression, or direct electrification deliver the largest primary-energy savings.
- **Analyze conversion chains from primary energy to useful work:** Trace energy and exergy retention across `primary -> secondary -> final -> useful -> applied` stages for real sectors and reference technologies.
- **Measure data gaps in public energy statistics:** Use the built-in **Exergy Blindness Index** to see where national and industrial statistics omit temperature or carrier metadata (`F0`), without ever fabricating point estimates.
- **Query anywhere:** Download ready-to-use **SQLite, Apache Parquet, CSV, JSONL, and Excel** files, explore in the [browser explorer](https://cdimurro.github.io/exergy-ledger/) with no install, call the read-only HTTP/CSV API, or connect AI assistants via the built-in MCP server.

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
| **US DOE ITAC Plant Audits** | 4,035 US manufacturing facilities (`FY >= 2020`) | Metered facility electricity and fuel usage, plus energy-saving measure economics | Public Domain |
| **Physical Reference Chains** | Standard textbook benchmarks | Exact thermodynamic baselines for heat pumps, boilers, steam, chillers, PV, and separation | CC0-1.0 |

Optional local ingesters are also included for **NREL US manufacturing thermal bands**, **XAI4HEAT district heating SCADA**, **HPLib heat-pump performance maps**, and user-supplied facility CSVs. See [`DATA_CARD.md`](DATA_CARD.md) for full provenance, scope, and limitations.

---

## Quickstart

### 1. Download Ready-to-Query Files (Zero Setup)

Grab the latest pre-built dataset directly from [GitHub Releases](https://github.com/cdimurro/exergy-ledger/releases/latest) (or explore live at [cdimurro.github.io/exergy-ledger](https://cdimurro.github.io/exergy-ledger/)):

```bash
# SQLite (includes all pre-built analytical views)
curl -LO https://github.com/cdimurro/exergy-ledger/releases/latest/download/exergy_ledger.sqlite

# Apache Parquet (includes scope_level, is_canonical_leaf, and is_global_reconciled columns)
curl -LO https://github.com/cdimurro/exergy-ledger/releases/latest/download/exergy_ledger.parquet
```

### 2. Install the Python Package & CLI

```bash
git clone https://github.com/cdimurro/exergy-ledger.git
cd exergy-ledger
pip install -e ".[dev]"
```

Rebuild the complete open database locally (downloads open upstream datasets automatically if not present) and run the automated validation suite:

```bash
exergy-ledger build --download-missing --raw-dir data/raw --output-dir data/published --web-dir web
exergy-ledger validate data/published/exergy_ledger.sqlite --release-mode --json-schema
```

### 3. Query Ready-to-Use SQL Views (SQLite or DuckDB/Parquet)

The SQLite database includes pre-built analytical views for the most common questions, and the Parquet/CSV exports include `scope_level`, `is_canonical_leaf`, and `is_global_reconciled` flags for the same clean filtering in DuckDB, pandas, or R:

| SQLite View | Parquet Filter | Use It For |
|---|---|---|
| `v_global_reconciled` | `is_global_reconciled = true` | Global final energy across 259 jurisdictions (`45,718 TWh`) ready for aggregation |
| `v_electrification_opportunities_leaf` | `is_canonical_leaf AND stage='useful' AND stream_type='heat' AND COALESCE(source_c, source_c_max) <= 400` | Useful industrial process heat `<= 400 °C` ranked by energy volume (`148.2 TWh_th`) |
| `v_multi_stage_chains` | *(SQLite `chains` table)* | Multi-stage conversion chains (`1,598` chains) comparing input and output exergy |
| `v_facility_audits` | `scope_level = 'facility_audit'` | Metered US manufacturing plant audits (`7,925` records across `4,035` facilities) |
| `v_reference_chains` | `scope_level = 'reference'` | Exact thermodynamic benchmark chains (heat pumps vs. boilers, steam, chillers) |

```sql
-- Top industrial heat-pump & electrification opportunities (<= 400 °C)
SELECT geo_code, sector_code, ROUND(energy_mwh / 1e6, 2) AS twh_th, notation
FROM v_electrification_opportunities_leaf
ORDER BY energy_mwh DESC
LIMIT 10;
```

### 4. Run the Cookbook Examples

```bash
python examples/01_quickstart_sql_and_views.py
python examples/02_recompute_t0_and_resolve.py
python examples/03_electrification_and_useful_work.py
```

### 5. Verify Notation, Resolve Missing Temperatures & Recompute `T0`

```bash
# Verify either unqualified or explicitly thermal notation
exergy-ledger verify-notation "1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]" --json
exergy-ledger verify-notation "1 MWh_th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]" --json

# Resolve 10 bar gauge saturated steam to temperature and exergy quality (IAPWS-IF97)
exergy-ledger resolve --pressure-bar-g 10 --energy-mwh 50

# Look up a cited process temperature band (never invents a point estimate)
exergy-ledger resolve --process-key pasteurization --energy-mwh 10

# Recompute the entire database to a different reference temperature (e.g. 25 °C)
exergy-ledger recompute --input data/published/exergy_ledger.sqlite \
  --output data/published/exergy_ledger_t25.parquet --sink-c 25.0
```

### 6. Launch the Browser Explorer, HTTP API, or MCP Server

```bash
# Interactive browser explorer (DuckDB-WASM SQL drawer + live T0 slider) and read-only HTTP/CSV API
exergy-ledger serve --db data/published/exergy_ledger.sqlite --web-dir web --port 8080

# MCP server for AI agents and analytical assistants
exergy-ledger-mcp --db data/published/exergy_ledger.sqlite
```

Key read-only API endpoints when running `exergy-ledger serve`:
- `/` — Interactive browser explorer
- `/api/v1/sources`, `/api/v1/records`, `/api/v1/chains`, `/api/v1/recompute`, `/api/v1/resolve`, `/api/v1/verify-notation`
- `/api/v1/export.csv?geo=EU27&stage=useful&max_temp_c=400` — Direct CSV export (compatible with Google Sheets `=IMPORTDATA(...)`)
- `/api/v1/prices`, `/api/v1/services`, `/api/v1/equipment`, `/api/v1/projects-public` — Open companion benchmark tables

---

## Architecture & Data Integrity

Exergy Ledger separates every record into four clear layers:

1. **Source (Immutable):** Verbatim publisher values, units, labels, citations, license, and SHA-256 fingerprint.
2. **Physical State:** Canonical energy carrier, stage (`primary` through `applied`), temperatures, pressure, phase, geography, sector, and boundary.
3. **Energy Quality (Derived):** Deterministic `fx`, interval bounds (`fx_low`, `fx_high`, open upper bounds for `>1000 °C`), and accessible exergy (`MWh_ex`) at canonical `T0 = 20.0 °C` (`293.15 K`).
4. **Presentation & Exports:** Self-verifying notation, plain-language gloss, multi-stage chain views, SQLite/Parquet/CSV/JSONL/Excel outputs, browser explorer, and API/MCP interfaces.

Every build is verified against **18 automated validation rules (V01–V18)** and JSON Schema Draft 2020-12, enforcing physical bounds, second-law chain consistency, open-ended high-temperature intervals, non-proprietary licensing (V14), and counterfactual substitution-method guards (V18).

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

- **[Exergy Factor](https://exergyfactor.com)** ([GitHub](https://github.com/cdimurro/exergy-factor)) — Free web calculator and public specification for reporting energy quantity and quality.
- **[Quantity and Quality](https://github.com/cdimurro/quantity-and-quality)** — Deterministic Python thermodynamic calculation kernel (`fx` and accessible exergy).
- **[The Exergy Imperative](https://github.com/cdimurro/the-exergy-imperative)** — Engineering, emissions, public-health, and techno-economic analysis toolkit.

## Citation & License

- **Code & schemas:** MIT (`LICENSE`, `NOTICE`)
- **Published datasets:** Attributed under upstream open licenses (`CC0-1.0`, `CC-BY-4.0`, `US-Gov-Public-Domain`)
- **Citation metadata:** [`CITATION.cff`](CITATION.cff)
