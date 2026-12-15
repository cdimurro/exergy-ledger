"""Weather observations for dynamic T0(x,t): CSV loading and Open-Meteo fetch."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from ._numeric import finite_float as _finite
from .constants import KELVIN_OFFSET

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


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
