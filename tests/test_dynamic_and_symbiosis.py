"""Tests for dynamic T0(x,t) exergy profiling, thermal storage screening, and symbiosis."""

from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path
from unittest.mock import patch

import pytest

from exergy_ledger.constants import CANONICAL_T0_C, KELVIN_OFFSET
from exergy_ledger.dynamic_t0 import (
    WeatherPoint,
    evaluate_dynamic_thermal_profile,
    fetch_open_meteo_hourly,
    load_weather_csv,
    screen_thermal_storage_tiers,
)
from exergy_ledger.models import LedgerRecord
from exergy_ledger.quality import carnot_exergy_factor_c
from exergy_ledger.symbiosis import (
    GAS_BOILER_EFFICIENCY,
    GAS_EMISSIONS_TCO2E_PER_MWH_HHV,
    ThermalAsset,
    haversine_km,
    load_assets_csv,
    match_waste_heat_symbiosis,
    reference_symbiosis_assets,
)


def _seasonal_weather() -> list[WeatherPoint]:
    return [
        WeatherPoint("2025-01-15T06:00Z", -5.0, 51.9, 4.4),
        WeatherPoint("2025-04-15T12:00Z", 10.0, 51.9, 4.4),
        WeatherPoint("2025-07-15T15:00Z", 32.0, 51.9, 4.4),
        WeatherPoint("2025-10-15T12:00Z", 15.0, 51.9, 4.4),
    ]


def test_dynamic_profile_seasonal_fx_cop_and_canonical_error() -> None:
    record = LedgerRecord(
        record_id="REC-HEAT-65",
        chain_id="CHAIN-1",
        stage="useful",
        energy_mwh=1000.0,
        source_c=65.0,
        sink_c=20.0,
        exergy_method_id="thermal.carnot.constant_temperature.v1",
    )
    weather = _seasonal_weather()
    res = evaluate_dynamic_thermal_profile(record, weather, eta_second_law=0.45)

    assert res["thermal_mode"] == "isothermal"
    assert res["intervals"] == 4
    assert res["zero_exergy_intervals"] == 0
    assert res["winter_peak_t0_c"] == -5.0
    assert res["summer_trough_t0_c"] == 32.0
    assert res["fidelity_tier"] == "F2"
    assert "screening" in res["screening_caveat"].lower()

    # Winter (-5 C) has higher fx than summer (32 C)
    fx_winter = carnot_exergy_factor_c(65.0, -5.0)
    fx_summer = carnot_exergy_factor_c(65.0, 32.0)
    assert res["max_fx"] == pytest.approx(fx_winter)
    assert res["min_fx"] == pytest.approx(fx_summer)
    assert res["max_fx"] > res["min_fx"]

    # Heat pump COP drops in winter (larger lift) vs summer (smaller lift)
    th_k = 65.0 + KELVIN_OFFSET
    expected_cop_cold = 0.45 * (th_k / (th_k - (-5.0 + KELVIN_OFFSET)))
    expected_cop_warm = 0.45 * (th_k / (th_k - (32.0 + KELVIN_OFFSET)))
    assert res["cop_at_coldest_t0"] == pytest.approx(expected_cop_cold)
    assert res["cop_at_warmest_t0"] == pytest.approx(expected_cop_warm)
    assert res["cop_at_coldest_t0"] < res["cop_at_warmest_t0"]

    # Exact dynamic vs canonical 20 C annual exergy comparison
    expected_mean_fx = (
        sum(carnot_exergy_factor_c(65.0, p.temp_c) for p in weather) / 4.0
    )
    expected_canon_fx = carnot_exergy_factor_c(65.0, CANONICAL_T0_C)
    assert res["mean_fx"] == pytest.approx(expected_mean_fx)
    assert res["annual_exergy_mwh_dynamic"] == pytest.approx(1000.0 * expected_mean_fx)
    assert res["annual_exergy_mwh_canonical_20c"] == pytest.approx(
        1000.0 * expected_canon_fx
    )
    assert res["annual_exergy_error_mwh"] == pytest.approx(
        1000.0 * (expected_mean_fx - expected_canon_fx)
    )


def test_dynamic_profile_zero_exergy_clamping_sensible_and_bounded() -> None:
    low_temp = LedgerRecord(
        record_id="REC-LOW-30",
        chain_id="C1",
        stage="useful",
        energy_mwh=400.0,
        source_c=30.0,
        exergy_method_id="thermal.carnot.constant_temperature.v1",
    )
    res_low = evaluate_dynamic_thermal_profile(low_temp, _seasonal_weather())
    assert res_low["zero_exergy_intervals"] == 1
    assert res_low["min_fx"] == 0.0

    sensible = LedgerRecord(
        record_id="REC-SENS",
        chain_id="C2",
        stage="useful",
        energy_mwh=500.0,
        source_c=80.0,
        return_c=30.0,
        exergy_method_id="thermal.sensible.integrated.v1",
    )
    res_sens = evaluate_dynamic_thermal_profile(sensible, _seasonal_weather())
    assert res_sens["thermal_mode"] == "sensible"
    assert 0.0 < res_sens["min_fx"] < res_sens["max_fx"]

    bounded = LedgerRecord(
        record_id="REC-BND",
        chain_id="C3",
        stage="useful",
        energy_mwh=800.0,
        evidence_class="Bounded",
        source_c_min=60.0,
        source_c_max=100.0,
        exergy_method_id="thermal.carnot.constant_temperature.v1",
    )
    res_bnd = evaluate_dynamic_thermal_profile(bounded, _seasonal_weather())
    assert res_bnd["thermal_mode"] == "bounded"
    assert res_bnd["mean_fx_low"] < res_bnd["mean_fx"] < res_bnd["mean_fx_high"]


def test_load_weather_csv_and_mocked_open_meteo(tmp_path: Path) -> None:
    csv_path = tmp_path / "weather.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["datetime", "temperature_2m", "lat", "lon"])
        writer.writerow(["2025-01-01T00:00Z", "-2.5", "51.9", "4.4"])
        writer.writerow(["2025-07-01T12:00Z", "28.0", "51.9", "4.4"])

    pts = load_weather_csv(csv_path)
    assert len(pts) == 2
    assert pts[0].temp_c == -2.5
    assert pts[1].temp_c == 28.0

    fake_payload = json.dumps(
        {
            "hourly": {
                "time": ["2025-01-01T00:00", "2025-01-01T01:00"],
                "temperature_2m": [3.2, 2.8],
            }
        }
    ).encode("utf-8")

    class _FakeResp(io.BytesIO):
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            self.close()

    with patch(
        "exergy_ledger.dynamic_t0.urlopen", return_value=_FakeResp(fake_payload)
    ):
        fetched = fetch_open_meteo_hourly(51.9, 4.4, "2025-01-01", "2025-01-01")
    assert len(fetched) == 2
    assert fetched[0].temp_c == pytest.approx(3.2)
    assert fetched[1].lat == pytest.approx(51.9)


def test_screen_thermal_storage_tiers() -> None:
    tiers = screen_thermal_storage_tiers(
        (90.0, 150.0, 300.0, 600.0, 1000.0),
        sink_c=20.0,
        thermal_loss_fraction=0.05,
        charge_electricity_mwh=1.0,
        heat_pump_charge_eta_ii=0.45,
    )
    assert len(tiers) == 5
    fx_list = [t["storage_fx"] for t in tiers]
    assert fx_list == sorted(fx_list)
    assert len(set(fx_list)) == 5  # strictly increasing

    # Heat pump charging applicable <= 200 C delivers more MWh_th than resistance
    for tier in tiers[:2]:
        assert tier["heat_pump_applicable"] is True
        assert (
            tier["heat_pump_stored_heat_mwh_th"] > tier["resistance_stored_heat_mwh_th"]
        )
        assert tier["heat_pump_stored_exergy_mwh_ex"] == pytest.approx(0.45)
        assert tier["heat_pump_carnot_battery_rte_upper_bound"] == pytest.approx(
            0.95 * 0.45
        )
        assert tier["fidelity_tier"] == "F1"

    for tier in tiers[2:]:
        assert tier["heat_pump_applicable"] is False
        assert tier["heat_pump_cop"] is None
        assert tier["resistance_carnot_battery_rte_upper_bound"] == pytest.approx(
            0.95 * tier["storage_fx"]
        )

    with pytest.raises(ValueError):
        screen_thermal_storage_tiers((float("nan"),))


def test_haversine_known_city_pair() -> None:
    # London (51.5074, -0.1278) to Paris (48.8566, 2.3522) is ~343.5 km
    dist = haversine_km(51.5074, -0.1278, 48.8566, 2.3522)
    assert dist == pytest.approx(343.55, abs=1.0)
    assert haversine_km(40.0, -74.0, 40.0, -74.0) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        haversine_km(float("inf"), 0.0, 0.0, 0.0)


def test_symbiosis_reference_matching_direct_boosted_and_distance_cutoff() -> None:
    assets = reference_symbiosis_assets()
    assert len(assets) == 10
    assert all(a.data_quality_flag == "reference_calculation" for a in assets)

    matches = match_waste_heat_symbiosis(assets, max_distance_km=10.0)
    assert matches

    # Sorted descending by recovered_exergy_mwh
    exergies = [m.recovered_exergy_mwh for m in matches]
    assert exergies == sorted(exergies, reverse=True)

    # Distant smelter (> 60 km away) must NOT appear in any match
    assert all(m.source_asset_id != "AL-FAR" for m in matches)

    # Check Data Center (45 C) -> District Heating (75 C) boosted match
    dc_dh = next(
        m
        for m in matches
        if m.source_asset_id == "DC-01" and m.sink_asset_id == "DH-01"
    )
    assert dc_dh.match_mode == "heat_pump_boosted"
    expected_cop = 0.45 * ((75.0 + KELVIN_OFFSET) / (75.0 - 45.0))
    assert dc_dh.boost_cop == pytest.approx(expected_cop)
    assert dc_dh.boost_electricity_mwh == pytest.approx(
        dc_dh.matched_heat_mwh / expected_cop
    )
    assert dc_dh.to_dict()["match_mode"] == "heat_pump_boosted"
    assert "screening" in dc_dh.screening_caveat.lower()

    # Check direct pinch matches (Cement -> Food, Refinery -> Paper, Steel -> Chemical)
    for src_id, snk_id in [("CM-01", "FD-01"), ("RF-01", "PM-01"), ("ST-01", "CH-01")]:
        pair = next(
            m
            for m in matches
            if m.source_asset_id == src_id and m.sink_asset_id == snk_id
        )
        assert pair.match_mode == "direct_pinch"
        assert pair.boost_cop is None
        assert pair.boost_electricity_mwh == 0.0
        expected_fuel = pair.matched_heat_mwh / GAS_BOILER_EFFICIENCY
        assert pair.net_fuel_displaced_mwh == pytest.approx(expected_fuel)
        assert pair.avoided_tco2e == pytest.approx(
            expected_fuel * GAS_EMISSIONS_TCO2E_PER_MWH_HHV
        )


def test_symbiosis_pinch_delta_exclusion_and_csv_loader(tmp_path: Path) -> None:
    src = ThermalAsset(
        "S1",
        "Src 85C",
        "USA",
        40.0,
        -74.0,
        "C20",
        "waste_heat_source",
        85.0,
        60.0,
        5000.0,
    )
    snk = ThermalAsset(
        "K1", "Sink 80C", "USA", 40.01, -74.0, "C10", "heat_sink", 80.0, 50.0, 5000.0
    )
    # Pinch delta is 5 K < min_pinch_k (10 K): excluded when heat pump boost is disabled
    assert (
        match_waste_heat_symbiosis(
            [src, snk], min_pinch_k=10.0, allow_heat_pump_boost=False
        )
        == []
    )
    # Allowed when min_pinch_k <= 5 K
    direct = match_waste_heat_symbiosis(
        [src, snk], min_pinch_k=5.0, allow_heat_pump_boost=False
    )
    assert len(direct) == 1 and direct[0].match_mode == "direct_pinch"

    # CSV round-trip
    csv_path = tmp_path / "assets.csv"
    fieldnames = [
        "asset_id",
        "name",
        "geo_code",
        "lat",
        "lon",
        "sector_code",
        "stream_role",
        "temp_c",
        "return_c",
        "annual_mwh",
        "operating_hours",
        "source_id",
        "fidelity_tier",
        "data_quality_flag",
        "notes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for a in (src, snk):
            writer.writerow(
                {
                    "asset_id": a.asset_id,
                    "name": a.name,
                    "geo_code": a.geo_code,
                    "lat": a.lat,
                    "lon": a.lon,
                    "sector_code": a.sector_code,
                    "stream_role": a.stream_role,
                    "temp_c": a.temp_c,
                    "return_c": a.return_c,
                    "annual_mwh": a.annual_mwh,
                    "operating_hours": a.operating_hours,
                    "source_id": a.source_id,
                    "fidelity_tier": a.fidelity_tier,
                    "data_quality_flag": a.data_quality_flag,
                    "notes": a.notes or "",
                }
            )
    loaded = load_assets_csv(csv_path)
    assert len(loaded) == 2
    assert loaded[0].asset_id == "S1"
    assert loaded[1].temp_c == pytest.approx(80.0)
    assert math.isfinite(loaded[0].annual_mwh)
