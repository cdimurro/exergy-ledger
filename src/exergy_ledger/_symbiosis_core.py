"""Thermal-asset primitives shared by the symbiosis screening modules."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from .constants import KELVIN_OFFSET
from .quality import carnot_exergy_factor_c, sensible_logmean_exergy_factor_c

EARTH_RADIUS_KM = 6371.0088
GAS_BOILER_EFFICIENCY = 0.85
# Chemical exergy / LHV ratio of methane (quantity-and-quality preset, 25 C basis).
GAS_FUEL_FX_LHV = 1.04
GAS_EMISSIONS_TCO2E_PER_MWH_HHV = 0.182
VALID_STREAM_ROLES: frozenset[str] = frozenset({"waste_heat_source", "heat_sink"})


def finite(value: float, name: str) -> float:
    """Coerce a real number, rejecting bools, non-numbers, and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric, got {value!r}")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return val


@dataclass(frozen=True)
class ThermalAsset:
    """One spatially located industrial waste-heat source or heat sink."""

    asset_id: str
    name: str
    geo_code: str
    lat: float
    lon: float
    sector_code: str
    stream_role: str
    temp_c: float
    return_c: float | None
    annual_mwh: float
    operating_hours: float = 6000.0
    source_id: str = "reference_archetype"
    fidelity_tier: str = "F2"
    data_quality_flag: str = "reference_calculation"
    notes: str | None = None

    def __post_init__(self) -> None:
        if not self.asset_id.strip():
            raise ValueError("asset_id must be non-empty")
        if self.stream_role not in VALID_STREAM_ROLES:
            raise ValueError(
                f"{self.asset_id}: invalid stream_role {self.stream_role!r}"
            )
        if not (-90.0 <= finite(self.lat, "lat") <= 90.0) or not (
            -180.0 <= finite(self.lon, "lon") <= 180.0
        ):
            raise ValueError(f"{self.asset_id}: invalid coordinates")
        t_c = finite(self.temp_c, "temp_c")
        if t_c <= -KELVIN_OFFSET:
            raise ValueError(f"{self.asset_id}: temp_c must be > -273.15 C")
        if self.return_c is not None:
            r_c = finite(self.return_c, "return_c")
            if r_c <= -KELVIN_OFFSET or r_c > t_c:
                raise ValueError(
                    f"{self.asset_id}: return_c must be in (-273.15, temp_c]"
                )
        if finite(self.annual_mwh, "annual_mwh") <= 0.0:
            raise ValueError(f"{self.asset_id}: annual_mwh must be positive")
        if not (0.0 < finite(self.operating_hours, "operating_hours") <= 8784.0):
            raise ValueError(f"{self.asset_id}: operating_hours must be in (0, 8784]")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Exact great-circle distance in kilometers between two WGS84 points."""
    la1, lo1 = finite(lat1, "lat1"), finite(lon1, "lon1")
    la2, lo2 = finite(lat2, "lat2"), finite(lon2, "lon2")
    if not (-90.0 <= la1 <= 90.0 and -90.0 <= la2 <= 90.0):
        raise ValueError("latitudes must be within [-90, 90]")
    if not (-180.0 <= lo1 <= 180.0 and -180.0 <= lo2 <= 180.0):
        raise ValueError("longitudes must be within [-180, 180]")
    phi1, phi2 = math.radians(la1), math.radians(la2)
    dphi, dlam = math.radians(la2 - la1), math.radians(lo2 - lo1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


@dataclass(frozen=True)
class SymbiosisMatch:
    """One thermodynamically valid waste-heat symbiosis screening match."""

    source_asset_id: str
    source_name: str
    sink_asset_id: str
    sink_name: str
    geo_code: str
    distance_km: float
    match_mode: str
    source_temp_c: float
    sink_temp_c: float
    pinch_delta_k: float
    matched_heat_mwh: float
    source_fx: float
    sink_fx: float
    recovered_exergy_mwh: float
    boost_cop: float | None
    boost_electricity_mwh: float
    net_fuel_displaced_mwh: float
    avoided_tco2e: float
    exergy_destroyed_avoided_mwh: float
    entropy_generated_avoided_mj_per_k: float
    exergy_matching_efficiency: float
    fidelity_tier: str
    screening_caveat: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def asset_fx(asset: ThermalAsset, sink_c: float) -> float:
    """Exergy factor of one asset stream against the dead state sink_c."""
    if asset.return_c is not None and asset.return_c >= sink_c:
        return sensible_logmean_exergy_factor_c(asset.temp_c, asset.return_c, sink_c)
    return carnot_exergy_factor_c(asset.temp_c, sink_c)


def boiler_exergy_demand_mwh(fuel_displaced_mwh: float, sink_fx: float = 0.0) -> float:
    """Exergy a gas boiler destroys to deliver displaced heat at ``sink_fx`` (LHV basis).

    Gouy-Stodola balance: ``X_dest = X_fuel_in - X_heat_out``, where
    ``X_heat_out = (fuel * GAS_BOILER_EFFICIENCY) * sink_fx``.
    """
    fuel = finite(fuel_displaced_mwh, "fuel_displaced_mwh")
    sfx = finite(sink_fx, "sink_fx")
    if sfx < 0.0:
        raise ValueError("sink_fx must be non-negative")
    return max(0.0, fuel * GAS_FUEL_FX_LHV - fuel * GAS_BOILER_EFFICIENCY * sfx)


def matching_efficiency(source_fx: float, demand_fx: float) -> float:
    """Share of the source quality the demand can use, clamped to [0, 1].

    A sink hotter than its source is only reachable with a heat pump, so the
    ratio is clamped rather than reported above unity.
    """
    src = finite(source_fx, "source_fx")
    dem = finite(demand_fx, "demand_fx")
    if src <= 0.0 or dem < 0.0:
        raise ValueError("source_fx must be positive and demand_fx non-negative")
    return min(1.0, dem / src)
