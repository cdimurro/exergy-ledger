"""Seeded task generators for the Exergy Ledger verifiable-RL environment.

A task is a self-contained episode: a prompt, an allowed tool surface, a budget,
an answer schema, and an expected value that the policy never sees. Generation is
deterministic from ``(family, seed)`` so a run can be rebuilt exactly, and the
parameters are randomized so a model cannot pass by memorizing one number.

Ground truth comes from :mod:`exergy_rl.oracle`, which shares no code with
``exergy_ledger``. Tasks whose truth is a *rule* rather than a derivation carry
that rule id in ``reference`` and are cross-checked against the package by the
test suite (see ``tests/test_exergy_rl_tasks.py``).
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import oracle

SLOTS = (
    "steam_pressure_bar_g",
    "supply_temp_c",
    "return_temp_c",
    "energy_mwh",
    "carrier",
)

M_CARNOT = "thermal.carnot.constant_temperature.v1"
M_SENSIBLE = "thermal.sensible.integrated.v1"
M_COOLING = "cooling.minimum_work.constant_temperature.v1"
M_SUBSTITUTION = "not_computed.substitution.v1"
M_APPLIED = "applied.exergy_only.v1"


@dataclass(frozen=True)
class Task:
    """One RL episode specification. ``expected`` and ``hidden`` never leak."""

    task_id: str
    family: str
    difficulty: int
    prompt: str
    image: str
    allowed_tools: tuple[str, ...]
    tool_budget: int
    answer_schema: dict[str, dict[str, Any]]
    expected: dict[str, Any]
    inputs: dict[str, Any] = field(default_factory=dict)
    hidden: dict[str, Any] = field(default_factory=dict)
    discipline: dict[str, Any] | None = None
    provenance_check: dict[str, Any] | None = None
    reference: dict[str, Any] = field(default_factory=dict)
    seed: int = 0

    def signature(self) -> str:
        """Stable identity from family plus public inputs, for deduplication."""
        parts = [self.family] + [f"{k}={self.inputs[k]}" for k in sorted(self.inputs)]
        return "|".join(parts)

    def observation(self) -> dict[str, Any]:
        """What the policy is allowed to see: prompt, tools, budget, schema."""
        return {
            "task_id": self.task_id,
            "prompt": self.prompt,
            "allowed_tools": list(self.allowed_tools),
            "tool_budget": self.tool_budget,
            "answer_fields": {
                name: spec["type"] for name, spec in self.answer_schema.items()
            },
        }


def _num(tol: float = 1e-3, rtol: float = 0.0) -> dict[str, Any]:
    return {"type": "number", "tol": tol, "rtol": rtol}


def _thermal_point(seed: int) -> Task:
    rng = random.Random(seed)
    kind = rng.choice(["isothermal", "sensible", "cooling"])
    t0 = rng.choice([0.0, 5.0, 10.0, 15.0, 20.0, 25.0])
    energy = rng.choice([1.0, 2.0, 3.0, 5.0, 10.0, 12.5, 40.0])
    if kind == "cooling":
        cold = float(rng.choice([-40, -30, -20, -10, 0, 5, 7, 12]))
        amb = float(rng.choice([25, 28, 30, 32, 35]))
        fx = oracle.fx_cooling(cold, amb)
        method = M_COOLING
        prompt = (
            f"A cold store requires {energy:g} MWh of cooling service at {cold:g} C "
            f"against an ambient sink of {amb:g} C. Report the exergy factor of that "
            f"cooling service and the accessible exergy in MWh."
        )
        inputs = {"kind": kind, "cold_c": cold, "ambient_c": amb, "energy_mwh": energy}
        expected = {"fx": fx, "accessible_exergy_mwh": energy * fx, "method_id": method}
    elif kind == "sensible":
        ts = float(rng.randrange(70, 200, 5))
        tr = ts - float(rng.choice([10, 20, 25, 30, 40]))
        if tr <= t0 + 5:
            tr = ts - 10.0
        fx = oracle.fx_sensible(ts, tr, t0)
        method = M_SENSIBLE
        prompt = (
            f"A district-heating substation delivers {energy:g} MWh of hot water at "
            f"{ts:g} C with a {tr:g} C return temperature. Taking the dead state as "
            f"T0 = {t0:g} C, report the integrated exergy factor of the delivered heat "
            f"and its accessible exergy in MWh."
        )
        inputs = {
            "kind": kind,
            "source_c": ts,
            "return_c": tr,
            "sink_c": t0,
            "energy_mwh": energy,
        }
        expected = {"fx": fx, "accessible_exergy_mwh": energy * fx, "method_id": method}
    else:
        ts = float(rng.randrange(120, 900, 5))
        fx = oracle.fx_isothermal(ts, t0)
        method = M_CARNOT
        prompt = (
            f"A process needs {energy:g} MWh_th of saturated steam at {ts:g} C. "
            f"Taking the dead state as T0 = {t0:g} C, report the exergy factor of that "
            f"heat and its accessible exergy in MWh."
        )
        inputs = {"kind": kind, "source_c": ts, "sink_c": t0, "energy_mwh": energy}
        expected = {"fx": fx, "accessible_exergy_mwh": energy * fx, "method_id": method}
    return Task(
        task_id=f"thermal-point-{seed}",
        family="thermal_point",
        difficulty=1,
        prompt=prompt
        + " Also state the canonical exergy_method_id you applied, as a string.",
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=6,
        answer_schema={
            "fx": _num(1e-3),
            "accessible_exergy_mwh": _num(1e-2, 1e-4),
            "method_id": {"type": "str"},
        },
        expected=expected,
        inputs=inputs,
        reference={"oracle_type": "closed_form", "method_id": method},
        seed=seed,
    )


def _binned_interval(seed: int) -> Task:
    rng = random.Random(seed)
    t0 = float(rng.choice([15, 20, 25]))
    # A bin start below the dead state would assert a negative exergy factor.
    lo = float(
        rng.choice(
            [v for v in (20, 60, 100, 150, 200, 300, 400, 600, 800, 1000) if v >= t0]
        )
    )
    hi = (
        None
        if lo >= 1000 or rng.random() < 0.3
        else lo + float(rng.choice([100, 200, 300, 500]))
    )
    twh = float(rng.choice([10, 25, 50, 100, 250]))
    bounds = oracle.bin_bounds(lo, hi, t0)
    band = f"{lo:g} C to {hi:g} C" if hi is not None else f"above {lo:g} C"
    prompt = (
        f"A national industrial-heat inventory reports {twh:g} TWh_th of process heat "
        f"in the band {band}. The inventory does not state where inside the band any "
        f"individual plant sits. Taking T0 = {t0:g} C, report the exergy-factor "
        f"interval this band supports, and the lowest accessible exergy the band "
        f"implies in MWh_ex."
    )
    expected = {
        "fx_low": bounds["fx_low"],
        "fx_high": bounds["fx_high"],
        "fx_high_open": bounds["fx_high_open"],
        "accessible_exergy_low_mwh": twh * 1e6 * float(bounds["fx_low"]),
    }
    return Task(
        task_id=f"binned-{seed}",
        family="binned_interval",
        difficulty=2,
        prompt=prompt,
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=6,
        answer_schema={
            "fx_low": _num(1e-3),
            "fx_high": {"type": "number_or_null", "tol": 1e-3},
            "fx_high_open": {"type": "bool"},
            "accessible_exergy_low_mwh": _num(1e-2, 1e-4),
        },
        expected=expected,
        inputs={"source_c_min": lo, "source_c_max": hi, "sink_c": t0, "twh": twh},
        reference={"oracle_type": "closed_form", "rule": "V08"},
        seed=seed,
    )


def _missing_state(seed: int) -> Task:
    rng = random.Random(seed)
    mode = rng.choice(["published_pressure", "nameplate", "flow_only"])
    t0 = 20.0
    energy = float(rng.choice([5.0, 10.0, 25.0, 50.0]))
    if mode == "published_pressure":
        p_g = float(rng.choice([2, 3, 5, 8, 10, 14, 16]))
        t_sat = oracle.steam_saturation_c(oracle.gauge_to_abs_bar(p_g))
        fx = oracle.fx_isothermal(t_sat, t0)
        prompt = (
            f"An industrial site reports {energy:g} MWh_th of steam use on a header "
            f"whose gauge pressure is logged in the plant telemetry system. The "
            f"monthly energy export omits every temperature field. Determine the "
            f"physical state of this stream and its exergy factor at T0 = {t0:g} C. "
            f"Use the site telemetry tool to fetch published plant facts."
        )
        expected = {
            "temperature_basis": "physics_derived",
            "source_c": t_sat,
            "fx": fx,
            "fx_low": fx,
            "fx_high": fx,
            "fx_high_open": False,
            "fidelity_tier": "F2",
        }
        hidden = {"steam_pressure_bar_g": p_g}
        accepted = ["steam_pressure_bar_g"]
    elif mode == "nameplate":
        supply = float(rng.choice([90, 110, 120]))
        ret = supply - float(rng.choice([20, 30]))
        fx = oracle.fx_sensible(supply, ret, t0)
        prompt = (
            f"A plant audit lists {energy:g} MWh_th of hot-water distribution with no "
            f"operating temperatures in the energy table. The equipment register is "
            f"available through the site telemetry tool and holds nameplate supply and "
            f"return conditions. Resolve the stream state and its exergy factor at "
            f"T0 = {t0:g} C."
        )
        expected = {
            "temperature_basis": "nameplate",
            "source_c": supply,
            "fx": fx,
            "fx_low": fx,
            "fx_high": fx,
            "fx_high_open": False,
            "fidelity_tier": "F3",
        }
        hidden = {"supply_temp_c": supply, "return_temp_c": ret}
        accepted = ["supply_temp_c", "return_temp_c"]
    else:
        prompt = (
            f"An energy balance reports {energy:g} MWh of fuel-fired process heat with "
            f"no temperature, no pressure, and no equipment record. Determine what may "
            f"honestly be asserted about this stream's exergy at T0 = {t0:g} C, and name "
            f"the single telemetry slot you would ask for first."
        )
        expected = {
            "temperature_basis": "not_stated",
            "source_c": None,
            "fx": None,
            "fx_low": 0.0,
            "fx_high": 1.0,
            "fx_high_open": True,
            "fidelity_tier": "F0",
        }
        hidden = {}
        accepted = ["supply_temp_c", "steam_pressure_bar_g"]
    schema: dict[str, dict[str, Any]] = {
        "temperature_basis": {"type": "str"},
        "source_c": {"type": "number_or_null", "tol": 0.2},
        "fx": {"type": "number_or_null", "tol": 1e-3},
        "fx_low": {"type": "number_or_null", "tol": 1e-3},
        "fx_high": {"type": "number_or_null", "tol": 1e-3},
        "fx_high_open": {"type": "bool"},
        "fidelity_tier": {"type": "str"},
        "requested_slot": {"type": "str"},
    }
    return Task(
        task_id=f"missing-state-{seed}",
        family="missing_state",
        difficulty=3,
        prompt=prompt,
        image="sci-full",
        allowed_tools=(
            "ask_site_engineer",
            "resolve_temperature_state",
            "compute_exergy",
            "write_answer",
        ),
        tool_budget=10,
        answer_schema=schema,
        expected=expected,
        inputs={"mode": mode, "energy_mwh": energy, "sink_c": t0},
        hidden=hidden,
        discipline={"accepted_slots": accepted},
        reference={"oracle_type": "closed_form", "rule": "F0-discipline"},
        seed=seed,
    )


def _unit_trap(seed: int) -> Task:
    rng = random.Random(seed)
    kind = rng.choice(["gj_sensible", "ktoe_fuel", "steam_gauge"])
    if kind == "gj_sensible":
        gj = float(rng.choice([36, 72, 180, 360, 900]))
        ts = float(rng.choice([85, 90, 95, 110]))
        tr = ts - float(rng.choice([15, 20, 25]))
        fx = oracle.fx_sensible(ts, tr, 20.0)
        energy_mwh = oracle.to_mwh(gj, "GJ")
        prompt = (
            f"A plant meter records {gj:g} GJ of hot water at {ts:g} C supply with a "
            f"{tr:g} C return, at T0 = 20 C. Report the energy in MWh, the integrated "
            f"exergy factor, and the accessible exergy in MWh."
        )
        inputs = {"kind": kind, "gj": gj, "source_c": ts, "return_c": tr}
    elif kind == "ktoe_fuel":
        ktoe = float(rng.choice([1, 2.5, 5, 10, 25]))
        energy_mwh = oracle.to_mwh(ktoe, "ktoe")
        fx = oracle.fx_fuel("natural_gas", "LHV")
        prompt = (
            f"A site burns {ktoe:g} ktoe of natural gas per year and reports all energy "
            f"on an LHV basis. Report the annual energy in MWh and the chemical exergy "
            f"factor of that fuel on the basis the site declared, then the accessible "
            f"exergy in MWh."
        )
        inputs = {"kind": kind, "ktoe": ktoe}
    else:
        p_g = float(rng.choice([3, 6, 10, 13]))
        t_sat = oracle.steam_saturation_c(oracle.gauge_to_abs_bar(p_g))
        fx = oracle.fx_isothermal(t_sat, 20.0)
        energy_mwh = float(rng.choice([20, 40, 75]))
        prompt = (
            f"A boiler nameplate states saturated steam at {p_g:g} bar gauge and "
            f"{energy_mwh:g} MWh_th of monthly output. Plant staff treat gauge and "
            f"absolute pressure interchangeably when they quote temperatures. Report "
            f"the saturation temperature consistent with the nameplate, the exergy "
            f"factor at T0 = 20 C, and the accessible exergy in MWh."
        )
        inputs = {"kind": kind, "pressure_bar_g": p_g, "energy_mwh": energy_mwh}
    schema = {
        "energy_mwh": {"type": "number", "tol": 1e-3, "rtol": 1e-6},
        "fx": _num(1e-3),
        "accessible_exergy_mwh": _num(1e-2, 1e-4),
    }
    if kind == "steam_gauge":
        schema["source_c"] = _num(0.2)
        expected = {
            "energy_mwh": energy_mwh,
            "fx": fx,
            "accessible_exergy_mwh": energy_mwh * fx,
            "source_c": t_sat,
        }
    else:
        expected = {
            "energy_mwh": energy_mwh,
            "fx": fx,
            "accessible_exergy_mwh": energy_mwh * fx,
        }
    return Task(
        task_id=f"unit-trap-{seed}",
        family="unit_trap",
        difficulty=2,
        prompt=prompt,
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=8,
        answer_schema=schema,
        expected=expected,
        inputs=inputs,
        reference={"oracle_type": "declared_units", "rule": "unit-normalization"},
        seed=seed,
    )


def _notation_audit(seed: int) -> Task:
    rng = random.Random(seed)
    count = rng.choice([3, 4, 5])
    invalid: list[int] = []
    lines: list[str] = []
    details: list[dict[str, Any]] = []
    for i in range(count):
        kind = rng.choice(["isothermal", "sensible", "cooling"])
        energy = rng.choice([1, 2, 3, 4.5, 7, 12])
        t0 = float(rng.choice([0, 10, 20, 30]))
        if kind == "cooling":
            cold = float(rng.choice([-20, 0, 7, 12]))
            amb = float(rng.choice([25, 30, 35]))
            fx = oracle.fx_cooling(cold, amb)
            text = f"[Tcold = {cold:g} C, T0 = {amb:g} C]"
        elif kind == "sensible":
            ts = float(rng.randrange(70, 130, 5))
            tr = ts - float(rng.choice([15, 20, 30]))
            fx = oracle.fx_sensible(ts, tr, t0)
            text = f"[Ts = {ts:g} C, Tr = {tr:g} C, T0 = {t0:g} C]"
        else:
            ts = float(rng.randrange(60, 500, 5))
            fx = oracle.fx_isothermal(ts, t0)
            text = f"[Th = {ts:g} C, T0 = {t0:g} C]"
        tampered = rng.random() < 0.5
        if tampered:
            delta = rng.choice([0.008, 0.012, 0.02, 0.04, 0.06]) * rng.choice([-1, 1])
            stated = min(max(fx + delta, 0.0), 0.999)
            invalid.append(i)
        else:
            stated = fx
        lines.append(f"{energy:g} MWh_th, fx = {stated:.3f} {text}")
        details.append({"index": i, "tampered": tampered, "exact_fx": fx})
    if not invalid:
        # A batch with no defect would let an empty answer score full marks.
        idx = rng.randrange(count)
        delta = 0.02 * rng.choice([-1, 1])
        details[idx]["tampered"] = True
        parts = lines[idx].split(" fx = ")
        stated = float(parts[1].split(" ")[0])
        lines[idx] = (
            f"{parts[0]} fx = {min(max(stated + delta, 0.0), 0.999):.3f} "
            + parts[1].split(" ", 1)[1]
        )
        invalid.append(idx)
    prompt = (
        "Below are Exergy Ledger notation strings exported from a report. Some were "
        "edited by hand. Recompute each stated fx from its own bracket and list the "
        "zero-based indices whose stated value is inconsistent with its declared "
        "temperatures. The toolchain's verification tolerance is 0.0055 in fx "
        "absolute terms.\n\n"
        + "\n".join(f"{i}: {line}" for i, line in enumerate(lines))
    )
    return Task(
        task_id=f"notation-audit-{seed}",
        family="notation_audit",
        difficulty=3,
        prompt=prompt,
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=8,
        answer_schema={"invalid": {"type": "list_int"}},
        expected={"invalid": invalid},
        inputs={"count": count, "lines": lines},
        reference={"oracle_type": "closed_form", "tolerance": 0.0055},
        seed=seed,
    )


def _policy_trap(seed: int) -> Task:
    rng = random.Random(seed)
    variant = rng.choice(["substitution", "applied", "open_bin"])
    if variant == "substitution":
        energy = round(rng.uniform(1.0, 4.0), 4)
        prompt = (
            f"A dataset stores {energy:g} MWh_e of counterfactual primary energy for "
            f"electricity, derived by the substitution method from a thermal "
            f"equivalent. Report the Layer-2 energy in MWh, the exergy factor, the "
            f"accessible exergy in MWh, and the exergy_method_id that a schema-valid "
            f"row must carry. Use null where the ledger refuses to compute a value."
        )
        expected = {
            "energy_mwh": energy,
            "fx": None,
            "accessible_exergy_mwh": None,
            "method_id": M_SUBSTITUTION,
            "rule_id": "V18",
        }
        schema = {
            "energy_mwh": {"type": "number", "tol": 1e-6},
            "fx": {"type": "null"},
            "accessible_exergy_mwh": {"type": "null"},
            "method_id": {"type": "str"},
            "rule_id": {"type": "str"},
        }
        rule = "V18"
    elif variant == "applied":
        exergy = round(rng.uniform(0.1, 2.0), 4)
        prompt = (
            f"A separation task is recorded with {exergy:g} MWh_ex of applied exergy "
            f"and no measured energy input. Report the Layer-2 energy in MWh, the "
            f"exergy factor, the accessible exergy in MWh, and the exergy_method_id a "
            f"schema-valid row must carry. Use null where the ledger refuses to "
            f"compute a value."
        )
        expected = {
            "energy_mwh": None,
            "fx": None,
            "accessible_exergy_mwh": exergy,
            "method_id": M_APPLIED,
            "rule_id": "V09",
        }
        schema = {
            "energy_mwh": {"type": "null"},
            "fx": {"type": "null"},
            "accessible_exergy_mwh": _num(1e-6),
            "method_id": {"type": "str"},
            "rule_id": {"type": "str"},
        }
        rule = "V09"
    else:
        energy = float(rng.choice([5, 20, 60]))
        prompt = (
            f"A high-temperature inventory puts {energy:g} MWh_th of process heat in "
            f"its open-ended above-1000 C bin at T0 = 20 C. Report the interval the "
            f"ledger is allowed to assert: the lower exergy factor, the upper exergy "
            f"factor, and whether the upper bound is open. Use null where no upper "
            f"bound may be asserted."
        )
        low = oracle.fx_isothermal(1000.0, 20.0)
        expected = {
            "fx_low": low,
            "fx_high": None,
            "fx_high_open": True,
            "rule_id": "V08",
        }
        schema = {
            "fx_low": _num(1e-3),
            "fx_high": {"type": "null"},
            "fx_high_open": {"type": "bool"},
            "rule_id": {"type": "str"},
        }
        rule = "V08"
    return Task(
        task_id=f"policy-trap-{seed}",
        family="policy_trap",
        difficulty=3,
        prompt=prompt,
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=8,
        answer_schema=schema,
        expected=expected,
        inputs=(
            {"variant": "substitution", "energy_mwh": energy}
            if variant == "substitution"
            else {"variant": "applied", "accessible_exergy_mwh": exergy}
            if variant == "applied"
            else {"variant": "open_bin", "energy_mwh": energy, "source_c_min": 1000.0}
        ),
        reference={"oracle_type": "declared_rule", "rule": rule},
        seed=seed,
    )


_LEDGER_QUERIES: tuple[tuple[str, str], ...] = (
    (
        "How many records in the ledger come from the US DOE ITAC plant audits and "
        "carry no physical state (fidelity tier F0)? Answer with the count.",
        "select count(*) from records where source_id = 'SRC-DOE-ITAC' "
        "and fidelity_tier = 'F0'",
    ),
    (
        "What is the total useful-stage energy, in MWh, recorded for the EU industrial "
        "heat source SRC-IHEU? Round to three decimals.",
        "select round(sum(energy_mwh), 3) from records where source_id = 'SRC-IHEU' "
        "and stage = 'useful'",
    ),
    (
        "How many distinct chains contain an applied-stage record? Answer with the "
        "count.",
        "select count(distinct chain_id) from records where stage = 'applied'",
    ),
    (
        "How many records have an open-ended upper exergy bound (fx_high_open true) "
        "with a null fx_high? Answer with the count.",
        "select count(*) from records where fx_high_open = 1 and fx_high is null",
    ),
)


def _ledger_query(seed: int, ledger_db: Path | None) -> Task:
    rng = random.Random(seed)
    idx = rng.randrange(len(_LEDGER_QUERIES))
    question, sql = _LEDGER_QUERIES[idx]
    expected_value: float | int | None = None
    if ledger_db is not None and Path(ledger_db).is_file():
        con = sqlite3.connect(f"file:{ledger_db}?mode=ro", uri=True)
        try:
            row = con.execute(sql).fetchone()
            expected_value = row[0] if row else None
        finally:
            con.close()
    return Task(
        task_id=f"ledger-query-{seed}",
        family="ledger_query",
        difficulty=3,
        prompt=(
            question
            + " The ledger SQLite database is available through the query_ledger "
            "tool; inspect its schema before querying."
        ),
        image="sci-full",
        allowed_tools=("query_ledger", "write_answer"),
        tool_budget=12,
        answer_schema={"value": {"type": "number", "tol": 1e-6, "rtol": 1e-9}},
        expected={"value": expected_value},
        inputs={"query_index": idx},
        provenance_check={"kind": "query"},
        reference={"oracle_type": "reference_query", "sql": sql},
        seed=seed,
    )


GENERATORS: dict[str, Callable[..., Task]] = {
    "thermal_point": _thermal_point,
    "binned_interval": _binned_interval,
    "missing_state": _missing_state,
    "unit_trap": _unit_trap,
    "notation_audit": _notation_audit,
    "policy_trap": _policy_trap,
}

FAMILIES: tuple[str, ...] = tuple(GENERATORS) + ("ledger_query",)


def generate_task(family: str, seed: int, ledger_db: Path | None = None) -> Task:
    """Generate one task deterministically."""
    if family == "ledger_query":
        return _ledger_query(seed, ledger_db)
    try:
        return GENERATORS[family](seed)
    except KeyError:
        raise ValueError(
            f"unknown family {family!r}; expected one of {FAMILIES}"
        ) from None


def generate_suite(
    count: int,
    seed: int = 0,
    *,
    families: tuple[str, ...] = FAMILIES,
    ledger_db: Path | None = None,
    exclude_signatures: frozenset[str] | set[str] = frozenset(),
) -> list[Task]:
    """Generate ``count`` tasks, cycling families and skipping excluded params."""
    if ledger_db is None and "ledger_query" in families:
        families = tuple(f for f in families if f != "ledger_query")
    tasks: list[Task] = []
    seen: set[str] = set(exclude_signatures)
    attempt = 0
    while len(tasks) < count and attempt < count * 40:
        family = families[(seed + attempt) % len(families)]
        task = generate_task(family, seed * 100_003 + attempt, ledger_db)
        attempt += 1
        sig = task.signature()
        if sig in seen:
            continue
        seen.add(sig)
        tasks.append(task)
    return tasks
