---
name: exergy-ledger
description: Query and reconcile the 20,124-row open physical-state Exergy Ledger SQLite database, find industrial electrification opportunities, measure F0 physical blindness, and screen symbiosis/storage/circularity via the 21 exergy-ledger MCP tools.
---

# Exergy Ledger Agent Skill (Layer 3 — 21 MCP Tools)

Use this skill to ground energy, industrial heat, cooling, material
circularity, and companion pricing/project questions in verified empirical
physical-state rows.

## Tool Selection (21 Read-Only MCP Tools)

- **Start here (avoid double-counting)**: `describe_ledger`, `summarize_ledger`,
  `list_sources`
- **Core physical queries**: `query_ledger`, `get_chain_view`,
  `find_electrification_opportunities`, `analyze_exergy_wedge`,
  `get_blindness_index`, `match_symbiosis`, `screen_thermal_storage`,
  `recompute_t0_preview`, `verify_notation`, `run_exergy_benchmark`
- **Companion datasets & checks**: `query_companion_prices`,
  `query_companion_projects`, `query_service_benchmarks`,
  `query_material_circularity`, `query_biosphere_restoration`,
  `query_exergy_mismatch`, `convert_energy_units`, `evaluate_accounting_case`

## Core Rules

1. Call `describe_ledger` first and filter with `scope="global_reconciled"` or
   `"canonical_leaf"` when summing totals to avoid double-counting.
2. Keep empirical rows strictly separate from `reference_calculation` rows and
   preserve interval bounds (including open-ended `>1000 C` bins).
3. **Never fabricate a temperature for an `F0` (`temperature_basis = not_stated`)
   row.** Carry candidate states into `information-physics`
   (`evaluate_decision_policy` or `price_measurement`) to price resolving `F0`.
