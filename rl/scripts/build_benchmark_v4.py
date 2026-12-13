"""Build benchmarks/exergy_qa_benchmark_v4.json from the independent oracle.

v4 keeps every v3 case untouched and appends the three new domain families
(exergy matching, material circularity, biosphere restoration) plus a bare
mixing-work case. Expected values come from :mod:`exergy_rl.oracle`, which
shares no code with ``exergy_ledger``; the build is deterministic and
``tests/test_benchmark_v4.py`` rebuilds the file byte for byte.

Provenance kinds are the v3 ones: ``closed_form`` (derived), ``declared``
(cited preset or SI factor), ``declared_rule`` (documented ledger rule), and
``reference_query`` (SQL against the published database).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "rl" / "src")]

from exergy_rl import oracle  # noqa: E402

V3 = ROOT / "benchmarks" / "exergy_qa_benchmark_v3.json"
OUT = ROOT / "benchmarks" / "exergy_qa_benchmark_v4.json"
MANIFEST = ROOT / "benchmarks" / "BENCHMARK_MANIFEST.json"

MATERIALS: tuple[tuple[str, float, float], ...] = (
    ("Cu", 63.546, 95.0),
    ("Li", 6.94, 74.0),
    ("Co", 58.933, 75.0),
    ("Ni", 58.693, 75.0),
    ("NdPr_REE", 140.0, 140.0),
    ("Al", 26.982, 102.0),
    ("Ti", 47.867, 80.0),
    ("Fe", 55.845, 72.0),
    ("Si", 28.085, 60.0),
    ("P", 30.974, 142.0),
)


def f(value: float) -> float:
    """Round to nine significant decimals so the JSON is stable across platforms."""
    return float(f"{value:.9f}")


def case(
    cid: str,
    split: str,
    category: str,
    task: str,
    params: dict[str, Any],
    prompt: str,
    answer_type: str,
    expected: Any,
    *,
    tolerance: float | None = None,
    oracle_kind: str,
    note: str = "",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": cid,
        "split": split,
        "category": category,
        "task": task,
        "params": params,
        "prompt": prompt,
        "answer_type": answer_type,
        "expected": expected,
        "oracle": oracle_kind,
    }
    if tolerance is not None:
        row["tolerance"] = tolerance
    if note:
        row["provenance_note"] = note
    return row


def _matching(
    cid: str, split: str, t_demand: float, q: float, t0: float, t_waste: float
) -> dict[str, Any]:
    demand_fx = oracle.fx_isothermal(t_demand, t0)
    boiler_src = oracle.fx_fuel("natural_gas", "LHV")
    waste_src = oracle.fx_isothermal(t_waste, t0)
    x_out = q * demand_fx
    boiler_dest = oracle.exergy_destroyed_mwh((q / 0.85) * boiler_src, x_out)
    waste_dest = oracle.exergy_destroyed_mwh(q * waste_src, x_out)
    return case(
        cid,
        split,
        "exergy_matching",
        "exergy_matching",
        {
            "t_demand_c": t_demand,
            "q_mwh": q,
            "sink_c": t0,
            "waste_supply_c": t_waste,
            "boiler_eff": 0.85,
        },
        f"A site needs {q:g} MWh_th at {t_demand:g} C with T0 = {t0:g} C. Option A is a "
        f"85% efficient gas boiler (methane LHV exergy factor 1.04); Option B is a "
        f"waste-heat cascade at {t_waste:g} C. For both options report exergy destroyed "
        f"in MWh (Gouy-Stodola), entropy generated in MJ/K, and matching efficiency "
        f"(demand exergy factor over supply exergy factor, capped at 1), and name the "
        f"lower-entropy option.",
        "dict",
        {
            "boiler_exergy_destroyed_mwh": f(boiler_dest),
            "waste_exergy_destroyed_mwh": f(waste_dest),
            "boiler_entropy_generated_mj_per_k": f(
                oracle.entropy_generated_mj_per_k(boiler_dest, t0)
            ),
            "waste_entropy_generated_mj_per_k": f(
                oracle.entropy_generated_mj_per_k(waste_dest, t0)
            ),
            "lower_entropy_option": "waste_heat"
            if waste_dest < boiler_dest
            else "gas_boiler",
        },
        tolerance=0.01,
        oracle_kind="closed_form",
        note="X_dest = X_in - X_out with T0 S_gen = X_dest and matching fx_demand/fx_supply",
    )


def _circularity(
    cid: str,
    split: str,
    code: str,
    molar: float,
    matrix: float,
    virgin: float,
    secondary: float,
    t0: float,
) -> dict[str, Any]:
    v = oracle.ideal_mixing_mwh_per_t(virgin, molar, matrix, t0)
    s = oracle.ideal_mixing_mwh_per_t(secondary, molar, matrix, t0)
    vp, sp = v / (virgin / 100.0), s / (secondary / 100.0)
    return case(
        cid,
        split,
        "material_circularity",
        "material_circularity",
        {
            "material_code": code,
            "virgin_grade_wt_pct": virgin,
            "secondary_grade_wt_pct": secondary,
            "molar_mass_g_per_mol": molar,
            "matrix_g_per_mol": matrix,
            "sink_c": t0,
        },
        f"For {code} at T0 = {t0:g} C, a virgin ore carries {virgin:g} wt% and a secondary "
        f"stream carries {secondary:g} wt% (target molar mass {molar:g} g/mol, matrix "
        f"formula unit {matrix:g} g/mol). Report the reversible ideal-mixing separation "
        f"work per tonne of each stream in MWh_ex/t, the same work per tonne of contained "
        f"material, and whether the secondary stream needs less work per tonne of "
        f"material.",
        "dict",
        {
            "virgin_floor_mwh_ex_per_t": f(v),
            "secondary_floor_mwh_ex_per_t": f(s),
            "virgin_per_material_mwh_ex_per_t": f(vp),
            "secondary_per_material_mwh_ex_per_t": f(sp),
            "secondary_requires_less_work": sp < vp,
        },
        tolerance=1e-5,
        oracle_kind="closed_form",
        note="-R*T0*sum(n_i ln x_i) per mole, scaled to a tonne by the mixture molar mass",
    )


def _biosphere(
    cid: str,
    split: str,
    *,
    solar_mwh: float | None = None,
    t0: float = 20.0,
    moles: float = 0.0,
    cin: float = 0.0,
    cout: float = 0.0,
    empirical: float = 0.0,
) -> dict[str, Any]:
    if solar_mwh is not None:
        fx = oracle.fx_petela(t0)
        return case(
            cid,
            split,
            "biosphere_restoration",
            "biosphere_restoration",
            {"incident_solar_mwh": solar_mwh, "sink_c": t0},
            f"A watershed receives {solar_mwh:g} MWh of incident solar radiation per year "
            f"at T0 = {t0:g} C. Report the Petela solar exergy factor and the accessible "
            f"solar exergy in MWh_ex.",
            "dict",
            {"solar_fx": f(fx), "captured_exergy_mwh": f(solar_mwh * fx)},
            tolerance=0.01,
            oracle_kind="closed_form",
            note="Petela (2003) 1 - 4/3 r + 1/3 r^4 with r = T0 / T_sun",
        )
    if moles:
        floor = oracle.restoration_floor_mwh(moles, cin, cout, t0)
        return case(
            cid,
            split,
            "biosphere_restoration",
            "biosphere_restoration",
            {
                "moles_per_unit": moles,
                "concentration_in_ppm": cin,
                "concentration_out_ppm": cout,
                "empirical_mwh": empirical,
                "sink_c": t0,
            },
            f"A restoration task moves {moles:g} mol of a target species from {cin:g} ppm to "
            f"{cout:g} ppm at T0 = {t0:g} C, and the best measured process consumes "
            f"{empirical:g} MWh_ex. Report the reversible ideal-dilute-solution work floor "
            f"in MWh_ex and the Second-Law efficiency (floor over measured, capped at 1).",
            "dict",
            {
                "floor_mwh": f(floor),
                "second_law_efficiency": f(min(1.0, floor / empirical)),
            },
            tolerance=1e-5,
            oracle_kind="closed_form",
            note="R*T0*|ln(c_in/c_out)| per mole of target, converted to MWh",
        )
    return case(
        cid,
        split,
        "biosphere_restoration",
        "biosphere_restoration",
        {"area_km2": 12.0, "sink_c": t0},
        "A restoration plan asks for the net primary productivity of a mangrove patch, "
        "but the survey publishes only its area. State what may honestly be asserted "
        "about its productivity exergy and the datum you would request first.",
        "dict",
        {
            "fidelity_tier": "F0",
            "fx_low": 0.0,
            "fx_high": 1.0,
            "fx_high_open": True,
            "next_requested_slot": "npp_mwh_ex_per_km2_yr",
        },
        tolerance=0.0,
        oracle_kind="declared_rule",
        note="F0 discipline: the widest honest envelope, never a point estimate",
    )


def build_cases() -> list[dict[str, Any]]:
    """The v4 case list: every v3 case unchanged, then the domain families."""
    v3 = json.loads(V3.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = list(v3["cases"])
    cases.extend(
        [
            _matching("MATCH-01", "dev", 80.0, 100.0, 20.0, 140.0),
            _matching("MATCH-02", "test", 120.0, 250.0, 25.0, 200.0),
            _matching("MATCH-03", "dev", 60.0, 50.0, 15.0, 300.0),
            _circularity("CIRC-01", "dev", *MATERIALS[0], 0.5, 22.0, 20.0),
            _circularity("CIRC-02", "dev", *MATERIALS[1], 0.1, 3.5, 20.0),
            _circularity("CIRC-03", "test", *MATERIALS[4], 1.5, 28.0, 25.0),
            _circularity("CIRC-04", "dev", *MATERIALS[6], 5.0, 90.0, 20.0),
            _circularity("CIRC-05", "test", *MATERIALS[8], 98.0, 45.0, 20.0),
            _biosphere("BIO-01", "dev", solar_mwh=1.0e6, t0=20.0),
            _biosphere("BIO-02", "test", solar_mwh=5.0e5, t0=25.0),
            _biosphere(
                "BIO-03",
                "dev",
                moles=22722.0,
                cin=420.0,
                cout=1.0e6,
                empirical=1.75,
                t0=20.0,
            ),
            _biosphere(
                "BIO-04",
                "dev",
                moles=599.0,
                cin=35000.0,
                cout=500.0,
                empirical=0.0035,
                t0=20.0,
            ),
            _biosphere("BIO-05", "test", t0=20.0),
            case(
                "MIX-01",
                "dev",
                "biosphere_restoration",
                "mixing_work",
                {
                    "concentration_in_ppm": 420.0,
                    "concentration_out_ppm": 1.0e6,
                    "sink_c": 20.0,
                },
                "Compute the reversible ideal-dilute-solution work, in MWh per mole of "
                "target, to move CO2 from 420 ppm to 1e6 ppm at T0 = 20 C.",
                "float",
                f(oracle.restoration_floor_mwh(1.0, 420.0, 1.0e6, 20.0)),
                tolerance=1e-9,
                oracle_kind="closed_form",
                note="R*T0*ln(c_in/c_out) in kJ/mol converted to MWh",
            ),
        ]
    )
    return cases


def main() -> int:
    cases = build_cases()
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate case ids")
    dev = [c["id"] for c in cases if c["split"] == "dev"]
    test = [c["id"] for c in cases if c["split"] == "test"]
    if set(dev) & set(test):
        raise SystemExit("split overlap")

    v3 = json.loads(V3.read_text(encoding="utf-8"))
    payload = {
        "benchmark_id": "exergy-qa-v4",
        "version": "4.0.0",
        "spec_version": "0.2",
        "status": "split_release_pending_expert_review",
        "expert_reviewed": False,
        "llm_runs_recorded": 0,
        "review_protocol": "benchmarks/REVIEW_PROTOCOL.md",
        "description": (
            "Exergy QA benchmark v4: the v3 energy-quality cases unchanged plus "
            "exergy matching, material circularity, and biosphere restoration. "
            "Expected values come from rl/src/exergy_rl/oracle.py, which does not "
            "import exergy_ledger; the test suite cross-checks both implementations."
        ),
        "supersedes": v3["benchmark_id"],
        "splits": {
            "dev": {
                "cases": len(dev),
                "ids": dev,
                "policy": "visible; usable for prompt design and training data",
            },
            "test": {
                "cases": len(test),
                "ids": test,
                "policy": "locked; score each checkpoint once, never train on it",
            },
        },
        "provenance": v3["provenance"],
        "cases": cases,
    }
    OUT.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    def digest(rows: list[dict[str, Any]]) -> str:
        blob = json.dumps(rows, indent=2, sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    previous = json.loads(MANIFEST.read_text(encoding="utf-8"))
    v4_entry = {
        "benchmark_id": payload["benchmark_id"],
        "version": payload["version"],
        "case_count": len(cases),
        "splits": {
            "dev": {
                "cases": len(dev),
                "sha256": digest([c for c in cases if c["split"] == "dev"]),
            },
            "test": {
                "cases": len(test),
                "sha256": digest([c for c in cases if c["split"] == "test"]),
            },
        },
        "file_sha256": hashlib.sha256(
            OUT.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
    }
    # The top level stays exactly the v3 record so existing v3 readers and
    # tests keep working; per-benchmark entries live under "benchmarks".
    released = previous.get("benchmarks") or {
        previous["benchmark_id"]: {
            k: previous[k]
            for k in ("benchmark_id", "version", "case_count", "splits", "file_sha256")
        }
    }
    manifest = {
        **previous,
        "benchmarks": {**released, payload["benchmark_id"]: v4_entry},
    }
    MANIFEST.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {OUT.name}: {len(dev)} dev / {len(test)} test")
    print(f"wrote {MANIFEST.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
