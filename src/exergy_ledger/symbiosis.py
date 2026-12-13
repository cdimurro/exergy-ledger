"""Spatial waste-heat pinch and industrial symbiosis screening engine."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Sequence

from ._symbiosis_core import (
    EARTH_RADIUS_KM,
    GAS_BOILER_EFFICIENCY,
    GAS_EMISSIONS_TCO2E_PER_MWH_HHV,
    GAS_FUEL_FX_LHV,
    VALID_STREAM_ROLES,
    SymbiosisMatch,
    ThermalAsset,
    asset_fx,
    boiler_exergy_demand_mwh,
    finite,
    haversine_km,
    matching_efficiency,
)
from ._symbiosis_reference import REFERENCE_ROWS
from .constants import CANONICAL_T0_C, KELVIN_OFFSET

# Single definition of the published constants, re-exported for callers.
__all__ = [
    "EARTH_RADIUS_KM",
    "GAS_BOILER_EFFICIENCY",
    "GAS_EMISSIONS_TCO2E_PER_MWH_HHV",
    "GAS_FUEL_FX_LHV",
    "VALID_STREAM_ROLES",
    "SymbiosisMatch",
    "ThermalAsset",
    "boiler_exergy_demand_mwh",
    "haversine_km",
    "load_assets_csv",
    "match_waste_heat_symbiosis",
    "matching_efficiency",
    "reference_symbiosis_assets",
]


def _match(
    src: ThermalAsset,
    snk: ThermalAsset,
    *,
    max_lift: float,
    eta_ii: float,
    t0_c: float,
    grid_ci: float,
    pinch_min: float,
    allow_boost: bool,
) -> SymbiosisMatch | None:
    """One source/sink pair, or None when no thermodynamically valid match exists."""
    if snk.temp_c <= t0_c:
        return None
    src_fx, snk_fx = asset_fx(src, t0_c), asset_fx(snk, t0_c)
    matched_heat = min(src.annual_mwh, snk.annual_mwh)
    if src.temp_c >= snk.temp_c + pinch_min:
        mode, boost_cop, boost_elec = "direct_pinch", None, 0.0
    elif allow_boost:
        lift_k = snk.temp_c - src.temp_c if snk.temp_c > src.temp_c else pinch_min
        if lift_k > max_lift:
            return None
        raw_cop = eta_ii * ((snk.temp_c + KELVIN_OFFSET) / lift_k)
        boost_cop = min(8.0, max(1.2, raw_cop))
        mode, boost_elec = "heat_pump_boosted", matched_heat / boost_cop
    else:
        return None

    fuel_disp = matched_heat / GAS_BOILER_EFFICIENCY
    avoided = fuel_disp * GAS_EMISSIONS_TCO2E_PER_MWH_HHV - boost_elec * (
        grid_ci / 1000.0
    )
    # Park-level Gouy-Stodola balance: the waste stream enters the park either
    # way (dumped to ambient before, routed to sink after) and the sink receives
    # the same heat exergy, so net avoided exergy destruction equals displaced
    # fuel chemical exergy minus any heat-pump boost electricity exergy.
    destroyed_avoided = max(0.0, fuel_disp * GAS_FUEL_FX_LHV - boost_elec)
    entropy_avoided = destroyed_avoided * 3600.0 / (t0_c + KELVIN_OFFSET)
    geo = (
        src.geo_code
        if src.geo_code == snk.geo_code
        else f"{src.geo_code}->{snk.geo_code}"
    )
    tier = "F1" if "F1" in {src.fidelity_tier, snk.fidelity_tier} else "F2"
    return SymbiosisMatch(
        source_asset_id=src.asset_id,
        source_name=src.name,
        sink_asset_id=snk.asset_id,
        sink_name=snk.name,
        geo_code=geo,
        distance_km=haversine_km(src.lat, src.lon, snk.lat, snk.lon),
        match_mode=mode,
        source_temp_c=src.temp_c,
        sink_temp_c=snk.temp_c,
        pinch_delta_k=src.temp_c - snk.temp_c,
        matched_heat_mwh=matched_heat,
        source_fx=src_fx,
        sink_fx=snk_fx,
        recovered_exergy_mwh=matched_heat * snk_fx,
        boost_cop=boost_cop,
        boost_electricity_mwh=boost_elec,
        net_fuel_displaced_mwh=fuel_disp,
        avoided_tco2e=avoided,
        exergy_destroyed_avoided_mwh=destroyed_avoided,
        entropy_generated_avoided_mj_per_k=entropy_avoided,
        exergy_matching_efficiency=matching_efficiency(max(src_fx, snk_fx), snk_fx),
        fidelity_tier=tier,
        screening_caveat=(
            f"{tier} screening only (T0={t0_c:.1f} C, great-circle distance, gas boiler "
            "0.85 eff / 0.182 tCO2e/MWh_HHV); not pipe-routing or site-certified design."
        ),
    )


def match_waste_heat_symbiosis(
    assets: Sequence[ThermalAsset],
    *,
    max_distance_km: float = 10.0,
    min_pinch_k: float = 10.0,
    allow_heat_pump_boost: bool = True,
    max_boost_lift_k: float = 80.0,
    eta_second_law: float = 0.45,
    sink_c: float = CANONICAL_T0_C,
    grid_gco2e_per_kwh: float = 250.0,
) -> list[SymbiosisMatch]:
    """Find thermodynamically valid direct-pinch and heat-pump-boosted pairs."""
    max_dist = finite(max_distance_km, "max_distance_km")
    pinch_min = finite(min_pinch_k, "min_pinch_k")
    max_lift = finite(max_boost_lift_k, "max_boost_lift_k")
    eta_ii = finite(eta_second_law, "eta_second_law")
    t0_c = finite(sink_c, "sink_c")
    grid_ci = finite(grid_gco2e_per_kwh, "grid_gco2e_per_kwh")
    if max_dist < 0.0 or pinch_min < 0.0 or max_lift <= 0.0 or grid_ci < 0.0:
        raise ValueError("distance, pinch, lift, and grid intensity must be valid")
    if not (0.0 < eta_ii <= 1.0) or t0_c <= -KELVIN_OFFSET:
        raise ValueError("eta_second_law must be in (0, 1] and sink_c > -273.15 C")

    matches: list[SymbiosisMatch] = []
    for src in (a for a in assets if a.stream_role == "waste_heat_source"):
        if src.temp_c <= t0_c:
            continue
        for snk in (a for a in assets if a.stream_role == "heat_sink"):
            if haversine_km(src.lat, src.lon, snk.lat, snk.lon) > max_dist:
                continue
            match = _match(
                src,
                snk,
                max_lift=max_lift,
                eta_ii=eta_ii,
                t0_c=t0_c,
                grid_ci=grid_ci,
                pinch_min=pinch_min,
                allow_boost=allow_heat_pump_boost,
            )
            if match is not None:
                matches.append(match)
    matches.sort(
        key=lambda m: (
            -m.recovered_exergy_mwh,
            m.distance_km,
            m.source_asset_id,
            m.sink_asset_id,
        )
    )
    return matches


def load_assets_csv(path: Path) -> list[ThermalAsset]:
    """Load ThermalAsset records from a structured CSV file."""
    csv_path = Path(path)
    required = {
        "asset_id",
        "name",
        "geo_code",
        "lat",
        "lon",
        "sector_code",
        "stream_role",
        "temp_c",
        "annual_mwh",
    }
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{csv_path}: CSV has no header row")
        missing = required - set(reader.fieldnames)
        if missing:
            raise ValueError(f"{csv_path}: missing required columns {sorted(missing)}")
        assets: list[ThermalAsset] = []
        for idx, row in enumerate(reader, start=2):
            if any(not (row.get(c) or "").strip() for c in required):
                raise ValueError(f"{csv_path}:{idx}: missing required field")
            ret_s, hrs_s = (
                (row.get("return_c") or "").strip(),
                (row.get("operating_hours") or "").strip(),
            )
            assets.append(
                ThermalAsset(
                    asset_id=row["asset_id"].strip(),
                    name=row["name"].strip(),
                    geo_code=row["geo_code"].strip(),
                    lat=float(row["lat"].strip()),
                    lon=float(row["lon"].strip()),
                    sector_code=row["sector_code"].strip(),
                    stream_role=row["stream_role"].strip(),
                    temp_c=float(row["temp_c"].strip()),
                    return_c=float(ret_s) if ret_s else None,
                    annual_mwh=float(row["annual_mwh"].strip()),
                    operating_hours=float(hrs_s) if hrs_s else 6000.0,
                    source_id=(row.get("source_id") or "").strip() or "csv_import",
                    fidelity_tier=(row.get("fidelity_tier") or "").strip() or "F2",
                    data_quality_flag=(row.get("data_quality_flag") or "").strip()
                    or "reference_calculation",
                    notes=(row.get("notes") or "").strip() or None,
                )
            )
    if not assets:
        raise ValueError(f"{csv_path}: CSV contains no asset rows")
    return assets


def reference_symbiosis_assets() -> list[ThermalAsset]:
    """Return 10 reference_calculation industrial-park thermal archetypes."""
    src = "exergy_ledger.reference_industrial_park.v1"
    return [
        ThermalAsset(*row[:-1], src, "F2", "reference_calculation", row[-1])
        for row in REFERENCE_ROWS
    ]
