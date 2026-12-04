"""Dynamic spatio-temporal dead-state T0(x,t) exergy & thermal storage screening."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlencode
from urllib.request import urlopen

from .constants import CANONICAL_T0_C, KELVIN_OFFSET, to_mwh
from .models import LedgerRecord
from .quality import carnot_exergy_factor_c, sensible_logmean_exergy_factor_c

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
CAVEAT_DYNAMIC = (
    "F2 screening only: dynamic T0(t) assumes uniform load weighting across "
    "weather intervals; not a site-metered load-coupled audit."
)
CAVEAT_STORAGE = (
    "F1 screening only: idealized Carnot/second-law thermal storage tier screen "
    "with constant thermal loss fraction; not a site-certified battery design."
)


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric, got {value!r}")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return val


@dataclass(frozen=True)
class WeatherPoint:
    """One timestamped ambient temperature observation T0(x,t) in Celsius."""

    timestamp: str
    temp_c: float
    lat: float | None = None
    lon: float | None = None

    def __post_init__(self) -> None:
        if not self.timestamp or not self.timestamp.strip():
            raise ValueError("timestamp must be non-empty")
        if _finite(self.temp_c, "temp_c") <= -KELVIN_OFFSET:
            raise ValueError("temp_c must be above absolute zero")
        if self.lat is not None and not (-90.0 <= _finite(self.lat, "lat") <= 90.0):
            raise ValueError("lat must be within [-90, 90]")
        if self.lon is not None and not (-180.0 <= _finite(self.lon, "lon") <= 180.0):
            raise ValueError("lon must be within [-180, 180]")


def load_weather_csv(path: Path) -> list[WeatherPoint]:
    """Load WeatherPoint rows from CSV (timestamp/datetime, temp_c/t_amb/temperature_2m)."""
    csv_path = Path(path)
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{csv_path}: CSV has no header row")
        hmap = {name.strip().lower(): name for name in reader.fieldnames if name}
        ts_col = next((hmap[k] for k in ("timestamp", "datetime") if k in hmap), None)
        t_col = next(
            (hmap[k] for k in ("temp_c", "t_amb", "temperature_2m") if k in hmap), None
        )
        if ts_col is None or t_col is None:
            raise ValueError(f"{csv_path}: missing timestamp/temperature columns")
        lat_col, lon_col = hmap.get("lat"), hmap.get("lon")
        points: list[WeatherPoint] = []
        for idx, row in enumerate(reader, start=2):
            ts, temp = (row.get(ts_col) or "").strip(), (row.get(t_col) or "").strip()
            if not ts or not temp:
                raise ValueError(f"{csv_path}:{idx}: missing timestamp or temperature")
            lat_s = (row.get(lat_col) or "").strip() if lat_col else ""
            lon_s = (row.get(lon_col) or "").strip() if lon_col else ""
            points.append(
                WeatherPoint(
                    timestamp=ts,
                    temp_c=float(temp),
                    lat=float(lat_s) if lat_s else None,
                    lon=float(lon_s) if lon_s else None,
                )
            )
    if not points:
        raise ValueError(f"{csv_path}: CSV contains no weather rows")
    return points


def fetch_open_meteo_hourly(
    lat: float,
    lon: float,
    start_date: str,
    end_date: str,
    *,
    timeout: int = 30,
) -> list[WeatherPoint]:
    """Fetch CC-BY-4.0 hourly outdoor temperatures from Open-Meteo Archive API."""
    la, lo = _finite(lat, "lat"), _finite(lon, "lon")
    if not (-90.0 <= la <= 90.0) or not (-180.0 <= lo <= 180.0):
        raise ValueError(f"invalid coordinates lat={la}, lon={lo}")
    if not start_date or not end_date or timeout <= 0:
        raise ValueError("start_date, end_date must be non-empty and timeout > 0")
    query = urlencode(
        {
            "latitude": f"{la:.6f}",
            "longitude": f"{lo:.6f}",
            "start_date": start_date,
            "end_date": end_date,
            "hourly": "temperature_2m",
            "timezone": "UTC",
        }
    )
    with urlopen(f"{OPEN_METEO_ARCHIVE_URL}?{query}", timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    hourly = payload.get("hourly") or {}
    times, temps = hourly.get("time"), hourly.get("temperature_2m")
    if (
        not isinstance(times, list)
        or not isinstance(temps, list)
        or len(times) != len(temps)
    ):
        raise ValueError("Open-Meteo response missing aligned hourly arrays")
    if not times:
        raise ValueError("Open-Meteo response returned zero observations")
    points: list[WeatherPoint] = []
    for ts, temp in zip(times, temps):
        if temp is None:
            raise ValueError(f"Open-Meteo returned missing temperature at {ts!r}")
        points.append(WeatherPoint(str(ts), float(temp), lat=la, lon=lo))
    return points


def _interval_fx(
    mode: str, rec: LedgerRecord, t0_c: float
) -> tuple[float, float | None, float | None, bool]:
    if mode == "isothermal":
        assert rec.source_c is not None
        if t0_c >= rec.source_c:
            return 0.0, None, None, True
        return carnot_exergy_factor_c(rec.source_c, t0_c), None, None, False
    if mode == "sensible":
        assert rec.source_c is not None and rec.return_c is not None
        if t0_c >= rec.source_c:
            return 0.0, None, None, True
        if t0_c <= rec.return_c:
            fx = sensible_logmean_exergy_factor_c(rec.source_c, rec.return_c, t0_c)
            return fx, None, None, False
        frac = (rec.source_c - t0_c) / (rec.source_c - rec.return_c)
        return (
            frac * sensible_logmean_exergy_factor_c(rec.source_c, t0_c, t0_c),
            None,
            None,
            False,
        )
    assert rec.source_c_min is not None
    fx_lo = (
        0.0
        if t0_c >= rec.source_c_min
        else carnot_exergy_factor_c(rec.source_c_min, t0_c)
    )
    if rec.source_c_max is not None:
        clamped = t0_c >= rec.source_c_max
        fx_hi = 0.0 if clamped else carnot_exergy_factor_c(rec.source_c_max, t0_c)
        return 0.5 * (fx_lo + fx_hi), fx_lo, fx_hi, clamped
    return fx_lo, fx_lo, None, t0_c >= rec.source_c_min


def _hp_cop(delivery_c: float, t0_c: float, eta_ii: float) -> float | None:
    if delivery_c <= t0_c:
        return None
    th_k = delivery_c + KELVIN_OFFSET
    return eta_ii * (th_k / (th_k - (t0_c + KELVIN_OFFSET)))


def evaluate_dynamic_thermal_profile(
    record: LedgerRecord,
    weather: Sequence[WeatherPoint],
    *,
    eta_second_law: float = 0.45,
) -> dict[str, Any]:
    """Evaluate a thermal LedgerRecord across a spatio-temporal T0(t) series."""
    if not weather:
        raise ValueError("weather sequence must be non-empty")
    eta_ii = _finite(eta_second_law, "eta_second_law")
    if not (0.0 < eta_ii <= 1.0):
        raise ValueError(f"eta_second_law must be in (0, 1], got {eta_ii}")
    if record.evidence_class == "Bounded" and record.source_c_min is not None:
        mode = "bounded"
        _finite(record.source_c_min, "source_c_min")
        if (
            record.source_c_max is not None
            and _finite(record.source_c_max, "source_c_max") < record.source_c_min
        ):
            raise ValueError("source_c_max must be >= source_c_min")
        delivery_c = (
            0.5 * (record.source_c_min + record.source_c_max)
            if record.source_c_max is not None
            else record.source_c_min
        )
    elif record.source_c is not None and record.return_c is not None:
        mode = "sensible"
        if _finite(record.return_c, "return_c") > _finite(record.source_c, "source_c"):
            raise ValueError("return_c must be <= source_c")
        delivery_c = record.source_c
    elif record.source_c is not None:
        mode, delivery_c = "isothermal", _finite(record.source_c, "source_c")
    else:
        raise ValueError(f"{record.record_id}: thermal record requires source_c")

    energy_mwh = record.energy_mwh
    if energy_mwh is None and record.energy_value is not None and record.energy_unit:
        energy_mwh = to_mwh(record.energy_value, record.energy_unit)
    if energy_mwh is not None and _finite(energy_mwh, "energy_mwh") < 0.0:
        raise ValueError("energy_mwh must be non-negative")

    fx_vals, lo_vals, hi_vals, series = [], [], [], []
    zero_count = 0
    for pt in weather:
        fx, fx_lo, fx_hi, clamped = _interval_fx(mode, record, pt.temp_c)
        zero_count += int(clamped)
        fx_vals.append(fx)
        if fx_lo is not None:
            lo_vals.append(fx_lo)
        if fx_hi is not None:
            hi_vals.append(fx_hi)
        row: dict[str, Any] = {"timestamp": pt.timestamp, "temp_c": pt.temp_c, "fx": fx}
        if mode == "bounded":
            row["fx_low"], row["fx_high"] = fx_lo, fx_hi
        series.append(row)

    temps = [p.temp_c for p in weather]
    winter_t0, summer_t0 = min(temps), max(temps)
    min_fx, max_fx = min(fx_vals), max(fx_vals)
    mean_fx = sum(fx_vals) / len(fx_vals)
    canon_fx, canon_lo, canon_hi, _ = _interval_fx(mode, record, CANONICAL_T0_C)
    dyn_ex = energy_mwh * mean_fx if energy_mwh is not None else None
    can_ex = energy_mwh * canon_fx if energy_mwh is not None else None
    err_mwh = (dyn_ex - can_ex) if dyn_ex is not None and can_ex is not None else None
    result: dict[str, Any] = {
        "record_id": record.record_id,
        "thermal_mode": mode,
        "intervals": len(weather),
        "zero_exergy_intervals": zero_count,
        "min_fx": min_fx,
        "mean_fx": mean_fx,
        "max_fx": max_fx,
        "fx_swing_pct": ((max_fx - min_fx) / mean_fx * 100.0) if mean_fx > 0.0 else 0.0,
        "winter_peak_t0_c": winter_t0,
        "summer_trough_t0_c": summer_t0,
        "delivery_temp_c": delivery_c,
        "eta_second_law": eta_ii,
        "cop_at_coldest_t0": _hp_cop(delivery_c, winter_t0, eta_ii),
        "cop_at_warmest_t0": _hp_cop(delivery_c, summer_t0, eta_ii),
        "canonical_t0_c": CANONICAL_T0_C,
        "canonical_20c_fx": canon_fx,
        "energy_mwh": energy_mwh,
        "annual_exergy_mwh_dynamic": dyn_ex,
        "annual_exergy_mwh_canonical_20c": can_ex,
        "annual_exergy_error_mwh": err_mwh,
        "annual_exergy_error_pct": (err_mwh / can_ex * 100.0)
        if err_mwh is not None and can_ex
        else None,
        "fidelity_tier": "F2",
        "screening_caveat": CAVEAT_DYNAMIC,
        "interval_series": series,
    }
    if mode == "bounded":
        result["mean_fx_low"] = sum(lo_vals) / len(lo_vals)
        result["mean_fx_high"] = sum(hi_vals) / len(hi_vals) if hi_vals else None
        result["canonical_20c_fx_low"], result["canonical_20c_fx_high"] = (
            canon_lo,
            canon_hi,
        )
    return result


def screen_thermal_storage_tiers(
    storage_temps_c: Sequence[float] = (90.0, 150.0, 300.0, 600.0, 1000.0),
    *,
    sink_c: float = CANONICAL_T0_C,
    thermal_loss_fraction: float = 0.05,
    charge_electricity_mwh: float = 1.0,
    heat_pump_charge_eta_ii: float = 0.45,
) -> list[dict[str, Any]]:
    """Compare thermal battery tiers under resistance vs heat-pump charging."""
    if not storage_temps_c:
        raise ValueError("storage_temps_c must be non-empty")
    t0 = _finite(sink_c, "sink_c")
    loss = _finite(thermal_loss_fraction, "thermal_loss_fraction")
    elec = _finite(charge_electricity_mwh, "charge_electricity_mwh")
    eta_ii = _finite(heat_pump_charge_eta_ii, "heat_pump_charge_eta_ii")
    if (
        t0 <= -KELVIN_OFFSET
        or not (0.0 <= loss < 1.0)
        or elec <= 0.0
        or not (0.0 < eta_ii <= 1.0)
    ):
        raise ValueError("invalid storage screening parameter range")
    retention = 1.0 - loss
    tiers: list[dict[str, Any]] = []
    for raw_t in storage_temps_c:
        temp_c = _finite(raw_t, "storage_temp_c")
        if temp_c <= t0:
            raise ValueError(f"storage_temp_c ({temp_c}) must be > sink_c ({t0})")
        fx = carnot_exergy_factor_c(temp_c, t0)
        hp_ok = temp_c <= 200.0
        hp_cop = _hp_cop(temp_c, t0, eta_ii) if hp_ok else None
        hp_heat = elec * hp_cop if hp_cop is not None else None
        hp_ex = hp_heat * fx if hp_heat is not None else None
        hp_rt = retention * (hp_ex / elec) if hp_ex is not None else None
        tiers.append(
            {
                "storage_temp_c": temp_c,
                "sink_c": t0,
                "storage_fx": fx,
                "thermal_loss_fraction": loss,
                "charge_electricity_mwh": elec,
                "resistance_cop": 1.0,
                "resistance_stored_heat_mwh_th": elec,
                "resistance_stored_exergy_mwh_ex": elec * fx,
                "resistance_round_trip_exergy_retention": retention * fx,
                "resistance_carnot_battery_rte_upper_bound": retention * fx,
                "heat_pump_applicable": hp_ok,
                "heat_pump_cop": hp_cop,
                "heat_pump_stored_heat_mwh_th": hp_heat,
                "heat_pump_stored_exergy_mwh_ex": hp_ex,
                "heat_pump_round_trip_exergy_retention": hp_rt,
                "heat_pump_carnot_battery_rte_upper_bound": hp_rt,
                "fidelity_tier": "F1",
                "screening_caveat": CAVEAT_STORAGE,
            }
        )
    return tiers
