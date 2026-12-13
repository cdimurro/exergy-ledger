# Contributing to Exergy Ledger

Exergy Ledger is an open, MIT-licensed physical-state energy-quality database.
Contributions are welcome across four areas:

1. **Physical State Packs (`contributions/`):** Verified temperature, pressure,
   or carrier-basis metadata that resolves `F0` missing-state rows highlighted in
   the Exergy Blindness Index (`exergy-ledger blindness`).
2. **Open-Licensed Dataset Ingesters (`src/exergy_ledger/ingesters/`):** New
   ingesters for public-domain or open-licensed (`CC0-1.0`, `CC-BY-4.0`,
   `US-Gov-Public-Domain`, `ODbL`) energy datasets.
3. **Temperature Dictionary Entries (`src/exergy_ledger/data/temperature_dictionary.json`):**
   Peer-reviewed or agency-published process temperature ranges (`temp_c_min`,
   `temp_c_max`, `citation`, `source_url`) for `F1` screening bounds.
4. **Core Engine, SQL Views, Examples & Documentation.**

---

## Core Thermodynamic & Licensing Rules

Every pull request is checked automatically against rules **V01–V18** and JSON
Schema Draft 2020-12:

- **Four-layer separation:** Keep Layer 1 (verbatim source values/provenance),
  Layer 2 (canonical physical state), Layer 3 (deterministic `fx` and accessible
  exergy via `quantity-and-quality`), and Layer 4 (notation, views, exports)
  strictly separated.
- **Never fabricate temperatures or point estimates:** If a publisher does not
  state a temperature, pressure, or chemical-exergy basis, keep the row at `F0`
  (`temperature_basis = "not_stated"`) or use a cited interval (`Bounded`, `F1`).
- **No proprietary data (V14):** Never commit IEA, Energy Institute, or other
  non-redistributable publisher data. Local schema adapters are welcome under
  `adapters/` and `restricted_adapters.py`, with `redistributable = "N"` blocked
  from public builds by V14.
- **Counterfactual primary energy guard (V18):** Substitution-method primary
  energy rows must not carry `fx` or accessible exergy.
- **Canonical reference environment:** Default dead state is `T0 = 20.0 C`
  (`293.15 K`), matching `quantity-and-quality`. Fuel chemical-exergy lookup
  factors declare their `25.0 C` (`298.15 K`) thermochemical basis explicitly.

---

## Local Development Setup

```bash
python -m pip install -e ".[dev]"
python -m pytest -v
python -m ruff check src tests rl examples
python -m ruff format --check src tests rl examples
```

To test a full build and strict release-gate validation:

```bash
exergy-ledger build --raw-dir data/raw --output-dir data/published --web-dir web
exergy-ledger validate data/published/exergy_ledger.sqlite --release-mode --json-schema
```

---

## Submitting a Physical State Pack

1. Copy `contributions/example_state_pack.json` to a new file under
   `contributions/<your_pack_name>.json`.
2. Populate cited `source_c` / `source_c_min` / `source_c_max` /
   `pressure_bar_abs` / `carrier` fields and include verifiable citations and an
   open license (`redistributable = "Y"`).
3. Validate locally before opening a PR:

```bash
exergy-ledger validate-pack contributions/<your_pack_name>.json
```

GitHub Actions automatically validates every pack in `contributions/*.json` on
every pull request.
