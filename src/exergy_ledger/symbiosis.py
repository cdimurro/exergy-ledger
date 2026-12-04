"""Spatial waste-heat pinch and industrial symbiosis screening engine."""

from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from .constants import CANONICAL_T0_C, KELVIN_OFFSET
from .quality import carnot_exergy_factor_c, sensible_logmean_exergy_factor_c

EARTH_RADIUS_KM = 6371.0088
GAS_BOILER_EFFICIENCY = 0.85
GAS_EMISSIONS_TCO2E_PER_MWH_HHV = 0.182
VALID_STREAM_ROLES: frozenset[str] = frozenset({"waste_heat_source", "heat_sink"})

_REFERENCE_ROWS: tuple[tuple[Any, ...], ...] = (
    (
        "DC-01",
        "Hyperscale Data Center Liquid Cooling",
        "NLD",
        51.9050,
        4.4100,
        "J63",
        "waste_heat_source",
        45.0,
        35.0,
        45_000.0,
        8760.0,
        "Direct-to-chip warm-water cooling loop",
    ),
    (
        "DH-01",
        "Port District Heating Network",
        "NLD",
        51.9180,
        4.4320,
        "D35",
        "heat_sink",
        75.0,
        45.0,
        60_000.0,
        5000.0,
        "Municipal 3rd-gen district heating supply",
    ),
    (
        "CM-01",
        "Cement Kiln Preheater Flue Gas",
        "NLD",
        51.8950,
        4.3800,
        "C23",
        "waste_heat_source",
        320.0,
        160.0,
        95_000.0,
        7500.0,
        "Post-preheater exhaust gas stream",
    ),
    (
        "FD-01",
        "Food Processing Sterilization Line",
        "NLD",
        51.9020,
        4.3950,
        "C10",
        "heat_sink",
        120.0,
        70.0,
        55_000.0,
        6000.0,
        "Retort and pasteurization process heat",
    ),
    (
        "RF-01",
        "Refinery Overhead Condenser",
        "NLD",
        51.8880,
        4.3500,
        "C19",
        "waste_heat_source",
        180.0,
        110.0,
        140_000.0,
        8200.0,
        "Distillation column overhead heat rejection",
    ),
    (
        "PM-01",
        "Paper Mill Drying Cylinders",
        "NLD",
        51.8960,
        4.3680,
        "C17",
        "heat_sink",
        110.0,
        80.0,
        110_000.0,
        7800.0,
        "Low-pressure steam drying hood",
    ),
    (
        "ST-01",
        "Steel EAF Off-Gas Recovery",
        "NLD",
        51.8820,
        4.3350,
        "C24",
        "waste_heat_source",
        450.0,
        200.0,
        180_000.0,
        7200.0,
        "Electric arc furnace post-combustion duct",
    ),
    (
        "CH-01",
        "Chemical Process Steam Header",
        "NLD",
        51.8900,
        4.3480,
        "C20",
        "heat_sink",
        185.0,
        120.0,
        150_000.0,
        8000.0,
        "Medium-pressure process steam demand",
    ),
    (
        "GH-01",
        "Commercial Greenhouse Complex",
        "NLD",
        51.9220,
        4.4050,
        "A01",
        "heat_sink",
        55.0,
        35.0,
        35_000.0,
        4500.0,
        "Low-temperature horticultural space heating",
    ),
    (
        "AL-FAR",
        "Distant Aluminum Smelter Potline",
        "NLD",
        52.4800,
        4.6200,
        "C24",
        "waste_heat_source",
        260.0,
        140.0,
        120_000.0,
        8400.0,
        "Located >60 km north; outside 10 km radius",
    ),
)


def _finite(value: float, name: str) -> float:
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
        if not (-90.0 <= _finite(self.lat, "lat") <= 90.0) or not (
            -180.0 <= _finite(self.lon, "lon") <= 180.0
        ):
            raise ValueError(f"{self.asset_id}: invalid coordinates")
        t_c = _finite(self.temp_c, "temp_c")
        if t_c <= -KELVIN_OFFSET:
            raise ValueError(f"{self.asset_id}: temp_c must be > -273.15 C")
        if self.return_c is not None:
            r_c = _finite(self.return_c, "return_c")
            if r_c <= -KELVIN_OFFSET or r_c > t_c:
                raise ValueError(
                    f"{self.asset_id}: return_c must be in (-273.15, temp_c]"
                )
        if _finite(self.annual_mwh, "annual_mwh") <= 0.0:
            raise ValueError(f"{self.asset_id}: annual_mwh must be positive")
        if not (0.0 < _finite(self.operating_hours, "operating_hours") <= 8784.0):
            raise ValueError(f"{self.asset_id}: operating_hours must be in (0, 8784]")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Exact great-circle distance in kilometers between two WGS84 points."""
    la1, lo1 = _finite(lat1, "lat1"), _finite(lon1, "lon1")
    la2, lo2 = _finite(lat2, "lat2"), _finite(lon2, "lon2")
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
    fidelity_tier: str
    screening_caveat: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _asset_fx(asset: ThermalAsset, sink_c: float) -> float:
    if asset.return_c is not None and asset.return_c >= sink_c:
        return sensible_logmean_exergy_factor_c(asset.temp_c, asset.return_c, sink_c)
    return carnot_exergy_factor_c(asset.temp_c, sink_c)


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
    max_dist = _finite(max_distance_km, "max_distance_km")
    pinch_min = _finite(min_pinch_k, "min_pinch_k")
    max_lift = _finite(max_boost_lift_k, "max_boost_lift_k")
    eta_ii = _finite(eta_second_law, "eta_second_law")
    t0_c = _finite(sink_c, "sink_c")
    grid_ci = _finite(grid_gco2e_per_kwh, "grid_gco2e_per_kwh")
    if max_dist < 0.0 or pinch_min < 0.0 or max_lift <= 0.0 or grid_ci < 0.0:
        raise ValueError("distance, pinch, lift, and grid intensity must be valid")
    if not (0.0 < eta_ii <= 1.0) or t0_c <= -KELVIN_OFFSET:
        raise ValueError("eta_second_law must be in (0, 1] and sink_c > -273.15 C")

    sources = [a for a in assets if a.stream_role == "waste_heat_source"]
    sinks = [a for a in assets if a.stream_role == "heat_sink"]
    matches: list[SymbiosisMatch] = []

    for src in sources:
        if src.temp_c <= t0_c:
            continue
        src_fx = _asset_fx(src, t0_c)
        for snk in sinks:
            if snk.temp_c <= t0_c:
                continue
            dist = haversine_km(src.lat, src.lon, snk.lat, snk.lon)
            if dist > max_dist:
                continue
            snk_fx = _asset_fx(snk, t0_c)
            matched_heat = min(src.annual_mwh, snk.annual_mwh)
            if src.temp_c >= snk.temp_c + pinch_min:
                mode, boost_cop, boost_elec = "direct_pinch", None, 0.0
            elif allow_heat_pump_boost and src.temp_c >= t0_c:
                lift_k = (
                    snk.temp_c - src.temp_c if snk.temp_c > src.temp_c else pinch_min
                )
                if lift_k > max_lift:
                    continue
                raw_cop = eta_ii * ((snk.temp_c + KELVIN_OFFSET) / lift_k)
                boost_cop = min(8.0, max(1.2, raw_cop))
                mode, boost_elec = "heat_pump_boosted", matched_heat / boost_cop
            else:
                continue

            fuel_disp = matched_heat / GAS_BOILER_EFFICIENCY
            avoided = fuel_disp * GAS_EMISSIONS_TCO2E_PER_MWH_HHV - boost_elec * (
                grid_ci / 1000.0
            )
            geo = (
                src.geo_code
                if src.geo_code == snk.geo_code
                else f"{src.geo_code}->{snk.geo_code}"
            )
            tier = (
                "F1"
                if (src.fidelity_tier == "F1" or snk.fidelity_tier == "F1")
                else "F2"
            )
            caveat = (
                f"{tier} screening only (T0={t0_c:.1f} C, great-circle distance, gas boiler "
                "0.85 eff / 0.182 tCO2e/MWh_HHV); not pipe-routing or site-certified design."
            )
            matches.append(
                SymbiosisMatch(
                    src.asset_id,
                    src.name,
                    snk.asset_id,
                    snk.name,
                    geo,
                    dist,
                    mode,
                    src.temp_c,
                    snk.temp_c,
                    src.temp_c - snk.temp_c,
                    matched_heat,
                    src_fx,
                    snk_fx,
                    matched_heat * snk_fx,
                    boost_cop,
                    boost_elec,
                    fuel_disp,
                    avoided,
                    tier,
                    caveat,
                )
            )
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
        for row in _REFERENCE_ROWS
    ]
