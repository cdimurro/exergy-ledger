"""02 - Recompute exergy quality for a local dead state, and resolve unknowns.

Three operations that never invent a number: dead-state (T0) recomputation
(80 C heat at 0 C winter vs 35 C summer ambient), steam pressure ->
saturation temperature through IAPWS-IF97, and a cited temperature
dictionary lookup that returns a bounded interval, not a point estimate.

Run: python examples/02_recompute_t0_and_resolve.py
"""

from __future__ import annotations

from exergy_ledger import (
    LedgerRecord,
    compute_quality,
    lookup_temperature_dictionary,
    recompute_record_t0,
    resolve_temperature_state,
    steam_saturation_c_from_pressure,
)


def hot_water_record() -> LedgerRecord:
    """A 10 MWh_th hot-water stream at 80 C, canonical T0 = 20 C."""
    return LedgerRecord(
        record_id="DEMO-T0-0001",
        chain_id="DEMO-T0-CHAIN",
        stage="useful",
        geo_code="LOCAL",
        sector_code="C",
        period_start="2024-01-01",
        period_end="2024-12-31",
        stream_type="heat",
        carrier="hot_water",
        energy_value=10.0,
        energy_unit="MWh_th",
        source_c=80.0,
        sink_c=20.0,
        temperature_basis="setpoint",
        exergy_method_id="thermal.carnot.constant_temperature.v1",
        fidelity_tier="F2",
        source_id="SRC-REF-PHYSICS",
        source_record_ref="demo:t0",
    )


def main() -> None:
    record = compute_quality(hot_water_record())
    print("Dead-state recomputation of 10 MWh_th at 80 C")
    print(
        f"  canonical T0=20 C: fx={record.fx:.3f} exergy={record.accessible_exergy_mwh:.3f} MWh_ex"
    )
    for label, t0 in (("winter ambient", 0.0), ("summer ambient", 35.0)):
        out = recompute_record_t0(hot_water_record(), sink_c=t0)
        print(
            f"  {label} T0={t0:>4.0f} C: fx={out.fx:.3f} "
            f"exergy={out.accessible_exergy_mwh:.3f} MWh_ex"
        )
    print("  Colder ambient -> more work is available; warmer ambient -> less.")

    print("\nSteam pressure -> saturation temperature (IAPWS-IF97)")
    t_sat, p_abs, source = steam_saturation_c_from_pressure(pressure_bar_gauge=10.0)
    print(f"  10 bar gauge = {p_abs:.5f} bar abs -> Tsat = {t_sat:.4f} C")
    print(f"  method: {source}")

    print("\nCited temperature dictionary")
    entry = lookup_temperature_dictionary(process_key="pasteurization")
    if entry:
        print(f"  process_id : {entry['process_id']}")
        print(f"  range      : {entry['temp_c_min']:g} to {entry['temp_c_max']:g} C")
        print(f"  citation   : {entry['citation']}")
        print("  (a cited screening band, not a site measurement)")

    resolved = resolve_temperature_state(process_key="pasteurization", energy_mwh=10.0)
    print("\nresolve_temperature_state(process_key='pasteurization')")
    for key in (
        "resolution_method",
        "fidelity_tier",
        "source_c_min",
        "source_c_max",
        "fx_low",
        "fx_high",
        "notation",
    ):
        print(f"  {key:<18}: {resolved[key]}")
    print(f"  next_question     : {resolved['next_question']}")

    unknown = resolve_temperature_state(energy_mwh=10.0)
    print("\nUnresolved stream stays exergy-blind (F0):")
    print(f"  fidelity_tier: {unknown['fidelity_tier']}")
    widest = unknown["widest_honest_bin"]
    print(f"  fx range     : {widest['fx_low']} to {widest['fx_high']} (open upper)")
    print(f"  note         : {widest['note']}")
    print(f"  next_question: {unknown['next_question']}")


if __name__ == "__main__":
    main()
