# Federated Physical State Pack Contributions

Energy statistics worldwide publish millions of TWh of heat and unspecified fuel
without temperatures, pressures, or heating-value bases. In **Exergy Ledger**,
those flows are flagged as `F0` (exergy-blind) and ranked by energy volume in
the **Exergy Blindness Index** (`exergy_ledger.blindness`).

Anyone can submit a **Physical State Pack** pull request in this directory to
upgrade an `F0` gap to `F1` (temperature-binned / carrier-resolved), `F2`
(facility/header operating state), or `F3` (synchronized SCADA/telemetry).

## Requirements

1. **Open, redistributable license**: Every pack and every record must set
   `"redistributable": "Y"` and declare a verified open license (for example
   `CC0-1.0`, `CC-BY-4.0`, `US-Gov-Public-Domain`, or `OGL-UK-3.0`). Proprietary
   or restricted data are automatically rejected by `V14`.
2. **Schema compliance**: Files must match
   `schemas/physical_state_pack_v0.2.schema.json`, and every record inside
   `records` must match `schemas/exergy_ledger_record_v0.2.schema.json`.
3. **Zero validation errors (`V01`-`V18`)**: Every record is run through
   `compute_quality()` and `validate_records(..., release_mode=True)`.
   - Thermal rows must declare `temperature_basis` (avoiding `V16` warnings).
   - Physics-derived saturation temperatures must declare `pressure_bar_abs` and
     `transform_id`.
   - Named fuels must declare `energy_basis` (`HHV` or `LHV`) and cite
     `transform_id` for lookup factors (`V07`).
   - Do not use `EXAMPLE-` record IDs or `data_quality_flag="example"` (`V15`).

## Validate Locally Before Opening a PR

```bash
python -c "from pathlib import Path; import json; from exergy_ledger.blindness import validate_state_pack; print(json.dumps(validate_state_pack(Path('contributions/example_state_pack.json')), indent=2))"
```

## Automated PR Gate

Opening a pull request triggers `.github/workflows/validate_pr.yml`, which runs:

- `ruff check` and `ruff format --check`
- Full `pytest` test suite
- `validate_state_pack()` across every `contributions/*.json` file
