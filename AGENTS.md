# Agent Guide — exergy-ledger

`exergy-ledger` is the open glocal physical-state energy-quality database in the
Exergy Lab stack (`exergy-factor`, `quantity-and-quality`, `the-exergy-imperative`,
and `exergy-ledger`).

## Core thermodynamic and data invariants

1. **Four-layer separation**:
   - Layer 1 (Source): immutable verbatim values, units, labels, SHA-256 fingerprint, SPDX license, and redistribution flag.
   - Layer 2 (Physical): canonical state variables (`carrier`, `energy_mwh`, `source_c`, `source_c_min`, `source_c_max`, `return_c`, `sink_c`, `cold_service_c`, `ambient_sink_c`, `pressure_bar_abs`, `phase`, `stage`, `energy_basis`, `boundary_type`, `operating_basis`).
   - Layer 3 (Quality): deterministic `fx`, interval bounds (`fx_low`, `fx_high`, `fx_high_open`), and `accessible_exergy_mwh*` computed from Layer 2 using versioned `quantity-and-quality`-aligned `exergy_method_id` identifiers.
   - Layer 4 (Presentation): self-verifying notation string, plain-language gloss, interval-aware chain views, SQLite/Parquet/CSV/JSONL/Excel exports, and MCP agent tools.
2. **Canonical default `T0 = 20.0 C` (293.15 K)** matching `quantity-and-quality` `conformance_contract_v1.json`, with one-command recomputation to `25.0 C` or local ambient temperatures. Fuel chemical-exergy lookup factors declare their 25 C (298.15 K) thermochemical basis explicitly.
3. **Strict physics**:
   - `energy_value` is nullable at `stage = applied` when only applied exergy is physically defined.
   - Open-ended bins (`> 1000 C`) store `fx_low` with `fx_high = null`, `fx_high_open = true`, and emit `fx >= 0.77 [Th > 1000 C, T0 = 20 C]`.
   - Counterfactual `primary_equivalence_method = "substitution"` rows MUST NOT carry `fx` or accessible exergy (enforced by V18).
   - Never fabricate empirical values or temperatures when a source does not publish them; leave unknown thermal streams at `F0` (`temperature_basis = not_stated`).
   - Keep deterministic physical reference chains (`SRC-REF-PHYSICS`, `data_quality_flag = "reference_calculation"`, `geo_code = "REF"`) strictly separated from empirical country/facility statistics.
4. **Licensing discipline**:
   - Never commit proprietary IEA, Energy Institute, or other non-redistributable publisher data. Ship local adapter mappings only, and enforce `redistributable = "N"` via gate V14.
   - Remove `data_quality_flag = "example"` rows before release via gate V15.

## Development checks

```powershell
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check src tests rl
python -m ruff format --check src tests rl
```

The verifiable-RL program lives in `rl/`. Two invariants hold there: a task's
`expected` and `hidden` values never enter a prompt, and
`rl/src/exergy_rl/oracle.py` must never import `exergy_ledger` (it is the
independent check on the package, not a wrapper around it).
