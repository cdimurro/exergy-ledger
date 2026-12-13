"""Optional read-only analytics routes for the public HTTP API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

RESOLVE_TEXT_KEYS = ("carrier", "stream_type", "end_use", "process_key")
# Public query names stay short; the resolver takes explicit unit suffixes.
RESOLVE_ALIASES = {"pressure_bar_g": "pressure_bar_gauge", "sector": "sector_code"}
RESOLVE_FLOAT_KEYS = (
    "sector",
    "energy_mwh",
    "sink_c",
    "source_c",
    "return_c",
    "cold_service_c",
    "ambient_sink_c",
    "setpoint_c",
    "pressure_bar_abs",
    "pressure_bar_g",
    "pressure_psi_g",
    "nameplate_supply_c",
    "nameplate_return_c",
    "nameplate_pressure_bar_g",
)
ANALYTICS_ROUTES = frozenset(
    {
        "/api/v1/resolve",
        "/api/v1/electrification-wedge",
        "/api/v1/blindness-index",
        "/api/v1/symbiosis",
        "/api/v1/storage-tiers",
        "/api/v1/benchmark",
    }
)


def _floats(qs: dict[str, list[str]], keys: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in keys:
        values = qs.get(key)
        raw = values[0].strip() if values and values[0].strip() else None
        out[key] = None if raw is None else float(raw)
    return out


def _int(qs: dict[str, list[str]], key: str, default: int, maximum: int = 5000) -> int:
    values = qs.get(key)
    raw = values[0].strip() if values and values[0].strip() else None
    return default if raw is None else max(1, min(maximum, int(raw)))


def _str(qs: dict[str, list[str]], key: str) -> str | None:
    values = qs.get(key)
    return values[0].strip() if values and values[0].strip() else None


def _texts(qs: dict[str, list[str]], keys: tuple[str, ...]) -> dict[str, Any]:
    return {key: _str(qs, key) for key in keys}


def run_analytics(path: str, db_path: Path, qs: dict[str, list[str]]) -> Any:
    """Return the JSON payload of one optional analytics route."""
    if path == "/api/v1/resolve":
        from .resolver import resolve_temperature_state

        params = {**_floats(qs, RESOLVE_FLOAT_KEYS), **_texts(qs, RESOLVE_TEXT_KEYS)}
        for alias, name in RESOLVE_ALIASES.items():
            params[name] = params.pop(alias, None)
        sink = params.pop("sink_c")
        energy = params.pop("energy_mwh")
        carrier = params.pop("carrier")
        end_use = params.pop("end_use")
        return resolve_temperature_state(
            energy_mwh=1.0 if energy is None else energy,
            carrier=carrier or "heat_unspecified",
            end_use=end_use or "process_heat",
            sink_c=20.0 if sink is None else sink,
            **params,
        )
    if path == "/api/v1/electrification-wedge":
        from .scenarios import run_wedge_scenario
        from .storage import read_sqlite_records

        scen = run_wedge_scenario(
            read_sqlite_records(db_path),
            geo_code=_str(qs, "geo"),
            sector_code=_str(qs, "sector"),
            max_temp_c=_floats(qs, ("max_temp_c",))["max_temp_c"],
        )
        scen["top_opportunities"] = scen["top_opportunities"][: _int(qs, "limit", 50)]
        return scen
    if path == "/api/v1/blindness-index":
        from .blindness import compute_blindness_index
        from .storage import read_sqlite_records

        recs = read_sqlite_records(db_path)
        if geo := _str(qs, "geo"):
            recs = [r for r in recs if r.geo_code == geo]
        payload = compute_blindness_index(
            recs, group_by=_str(qs, "group_by") or "geo_source_carrier"
        )
        limit = _int(qs, "limit", 50)
        if isinstance(payload.get("bounty_board"), list):
            payload = {**payload, "bounty_board": payload["bounty_board"][:limit]}
        return payload
    if path == "/api/v1/storage-tiers":
        from .dynamic_t0 import screen_thermal_storage_tiers

        params = _floats(qs, ("sink_c", "thermal_loss_fraction"))
        sink, loss = params["sink_c"], params["thermal_loss_fraction"]
        tiers = screen_thermal_storage_tiers(
            sink_c=20.0 if sink is None else sink,
            thermal_loss_fraction=0.05 if loss is None else loss,
        )
        return {"count": len(tiers), "tiers": tiers}
    if path == "/api/v1/benchmark":
        from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver

        bench = load_benchmark()
        return evaluate_benchmark(run_reference_solver(bench), bench)
    from .scenarios import run_symbiosis_scenario

    max_km = _floats(qs, ("max_distance_km",))["max_distance_km"]
    return run_symbiosis_scenario(
        max_distance_km=15.0 if max_km is None else max_km,
        limit=_int(qs, "limit", 25),
    )
