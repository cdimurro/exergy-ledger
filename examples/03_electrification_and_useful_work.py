"""03 - Electrification, useful work, and the four-repository handoff.

Compares heat pump, gas boiler, and resistance heat over the same chain,
summarizes EU27 useful heat when the published DB exists, and walks the stack.

Run: python examples/03_electrification_and_useful_work.py
"""

from __future__ import annotations

from pathlib import Path

from exergy_ledger import (
    analyze_electrification_wedge,
    build_chain_views,
    build_eu_industrial_heat_summary,
    read_sqlite_records,
)
from exergy_ledger.ingesters.reference_physics import build_reference_physics_records

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_DB = REPO_ROOT / "data" / "published" / "exergy_ledger.sqlite"
REFERENCE_CHAINS = ("REF-HP-ISO-80C", "REF-GAS-BOILER-80C", "REF-ELEC-RES-80C")


def fmt(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def compare_reference_chains() -> None:
    views = {
        v.chain_id: v for v in build_chain_views(build_reference_physics_records())
    }
    print("Final -> useful -> applied exergy retention (T0 = 20 C)")
    print(f"{'chain':<22}{'final':>8}{'useful':>9}{'applied':>9}{'f->u':>8}{'f->a':>8}")
    for chain_id in REFERENCE_CHAINS:
        view = views.get(chain_id)
        if view is None:
            continue
        stages = view.stages
        print(
            f"{chain_id:<22}"
            f"{fmt(stages['final'].exergy_mwh_point if 'final' in stages else None):>8}"
            f"{fmt(stages['useful'].exergy_mwh_point if 'useful' in stages else None):>9}"
            f"{fmt(stages['applied'].exergy_mwh_point if 'applied' in stages else None):>9}"
            f"{fmt(view.exergy_retained_final_to_useful):>8}"
            f"{fmt(view.exergy_retained_final_to_applied):>8}"
        )
    print("  A heat pump keeps the most final exergy; a boiler loses chemical")
    print("  exergy in combustion; resistance heat is worst.")


def summarize_eu27() -> None:
    if not PUBLISHED_DB.exists():
        print("\nEU27 summary skipped: data/published/exergy_ledger.sqlite not built.")
        return
    s = build_eu_industrial_heat_summary(read_sqlite_records(PUBLISHED_DB))
    total = s["total_useful_heat_twh"]
    f0 = s["unspecified_f0_twh"]
    print("\nEU27 useful industrial heat (SRC-IHEU, verified Layer 1-3)")
    print(f"  useful heat        : {total:9,.2f} TWh_th ({s['stream_count']} streams)")
    print(f"  no temp band (F0)  : {f0:9,.2f} TWh_th ({100.0 * f0 / total:.1f}%)")
    print(f"  temperature banded: {s['temperature_banded_twh']:9,.2f} TWh_th")
    print(f"  exergy low         : {s['total_accessible_exergy_twh_low']:9,.2f} TWh_ex")
    print(f"  below fx = 0.21    : {s['below_fx_0_21_twh']:9,.2f} TWh_th")


def screen_electrification() -> None:
    opportunities = analyze_electrification_wedge(
        build_reference_physics_records(), include_reference=True
    )
    print("\nElectrification screening (modeled COP assumptions, not measurements)")
    for opp in sorted(opportunities, key=lambda o: -o.useful_heat_mwh)[:3]:
        print(
            f"  {opp.chain_id:<22} tier={opp.thermal_tier:<32} "
            f"fx={fmt(opp.fx_low)}-{fmt(opp.fx_high)} "
            f"electricity={fmt(opp.electricity_needed_mwh_low)}-"
            f"{fmt(opp.electricity_needed_mwh_high)} MWh_e"
        )


def stack_handoff() -> None:
    print("\nExergy Lab stack handoff (four open repositories)")
    rows = {
        "exergy-factor": "Public specification and interactive reference",
        "quantity-and-quality": "Deterministic fx kernel used for Layer 3",
        "exergy-ledger": "Physical-state records, views, and exports",
        "the-exergy-imperative": "Engineering, emissions, health, economics",
    }
    for name, role in rows.items():
        print(f"  {name:<24} {role}")
    try:
        import quantity_quality

        print(f"\n  quantity-and-quality {quantity_quality.__version__} is installed:")
        print("  exergy_ledger imports it for the kernel, while the RL oracle at")
        print("  rl/src/exergy_rl/oracle.py checks results without importing it.")
    except ImportError:
        print("\n  quantity-and-quality not installed; using the packaged kernel.")


def main() -> None:
    compare_reference_chains()
    summarize_eu27()
    screen_electrification()
    stack_handoff()


if __name__ == "__main__":
    main()
