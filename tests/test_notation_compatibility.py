"""Universal notation compatibility & Parquet/CSV record_scope export tests."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from exergy_ledger import (
    classify_energy_unit,
    parse_ledger_notation,
    read_csv,
    read_parquet,
    verify_ledger_notation,
    write_csv,
    write_parquet,
)
from exergy_ledger.cli import main as cli_main
from exergy_ledger.http_api import handle_api_request
from exergy_ledger.ingesters.reference_physics import build_reference_physics_records


def test_both_unqualified_and_thermal_formats_supported_and_distinguished() -> None:
    bare = "1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]"
    thermal = "1 MWh_th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]"

    p_bare = parse_ledger_notation(bare)
    p_thermal = parse_ledger_notation(thermal)

    assert p_bare.unit == "MWh"
    assert p_bare.base_unit == "MWh"
    assert p_bare.energy_form == "unspecified"
    assert p_bare.source_c == 80.0
    assert p_bare.sink_c == 20.0

    assert p_thermal.unit == "MWh_th"
    assert p_thermal.base_unit == "MWh"
    assert p_thermal.energy_form == "thermal"
    assert p_thermal.source_c == 80.0
    assert p_thermal.sink_c == 20.0

    assert verify_ledger_notation(bare)[0] is True
    assert verify_ledger_notation(thermal)[0] is True


@pytest.mark.parametrize(
    ("text", "expected_form"),
    [
        ("1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]", "unspecified"),
        ("1 MWh_th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]", "thermal"),
        ("1 MWh th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]", "thermal"),
        ("1 MWh-th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]", "thermal"),
        ("1 MWh(th), fx = 0.17 [Th = 80 °C, T0 = 20 °C]", "thermal"),
        ("1 MWhth, fx = 0.17 [Th = 80 C, T0 = 20 C]", "thermal"),
        ("1MWh, f_x=0.17 [T_h=80°C; T_0=20°C]", "unspecified"),
        ("1 MWh fx = 0.17 (T_hot = 80 degC, T_amb = 20 degC)", "unspecified"),
        ("1 MWh, FX: 0.17 [Th = 353.15 K, T0 = 293.15 K]", "unspecified"),
        ("1,000 MWh_th, fx = 0.21–0.56 [Th = 100–400 °C, T0 = 20 °C]", "thermal"),
        (
            "1,000 MWh, fx = 0.21 to 0.56 [T_h = 100 to 400 C, T_0 = 20 C]",
            "unspecified",
        ),
        ("1000 MWh_th, fx ≥ 0.77 [Th > 1000 °C, T0 = 20 °C]", "thermal"),
        ("3 MWh, fx = 0.145 [T_s = 80 °C, T_r = 60 °C, T_0 = 20 °C]", "unspecified"),
        ("4.5 MWh_cooling, fx = 0.082 [T_cold = 7 °C, T_0 = 30 °C]", "cooling"),
        ("1 MWh(solar), fx = 0.932 [T0 = 20 °C]", "solar"),
    ],
)
def test_tolerant_notation_variants_verify(text: str, expected_form: str) -> None:
    parsed = parse_ledger_notation(text)
    assert parsed.energy_form == expected_form
    ok, detail = verify_ledger_notation(text)
    assert ok, f"expected valid for {text!r}, got: {detail}"


@pytest.mark.parametrize(
    "bad_text",
    [
        "1 MWh, fx = 0.85 [Th = 80 °C, T0 = 20 °C]",
        "1 MWh_th, fx = 1.00 [Th = 80 °C, T0 = 20 °C]",
        "1000 MWh, fx = 0.50 [Th = 100-400 °C, T0 = 20 °C]",
        "1 MWh, fx = 0.17 [Th = 80 °C]",
    ],
)
def test_tolerant_parser_still_rejects_wrong_physics(bad_text: str) -> None:
    ok, _ = verify_ledger_notation(bad_text)
    assert ok is False


def test_classify_energy_unit_matrix() -> None:
    assert classify_energy_unit("MWh") == ("MWh", "unspecified")
    assert classify_energy_unit("MWh_th") == ("MWh", "thermal")
    assert classify_energy_unit("MWh(th)") == ("MWh", "thermal")
    assert classify_energy_unit("MWh_e") == ("MWh", "electricity")
    assert classify_energy_unit("MMBtu_HHV_NG") == ("MMBtu", "fuel")
    assert classify_energy_unit("kWh_cooling") == ("kWh", "cooling")


def test_cli_and_http_surface_energy_form(tmp_path: Path, capsys) -> None:
    assert (
        cli_main(
            [
                "verify-notation",
                "1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]",
                "--json",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["energy_form"] == "unspecified"

    assert (
        cli_main(
            [
                "verify-notation",
                "1 MWh_th, fx = 0.17 [Th = 80 °C, T0 = 20 °C]",
                "--json",
            ]
        )
        == 0
    )
    out_th = json.loads(capsys.readouterr().out)
    assert out_th["ok"] is True
    assert out_th["energy_form"] == "thermal"

    # Unrecognized string exits cleanly with code 1 instead of traceback
    assert cli_main(["verify-notation", "not a notation", "--json"]) == 1
    out_err = json.loads(capsys.readouterr().out)
    assert out_err["ok"] is False

    from urllib.parse import quote

    q = quote("1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]")
    status, _, body = handle_api_request(
        "GET",
        f"/api/v1/verify-notation?notation={q}",
        db_path=tmp_path / "unused.sqlite",
        web_dir=tmp_path,
    )
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert payload["energy_form"] == "unspecified"


def test_parquet_and_csv_include_scope_columns_and_round_trip(tmp_path: Path) -> None:
    recs = build_reference_physics_records()
    pq_path = write_parquet(recs, tmp_path / "ledger.parquet")
    csv_path = write_csv(recs, tmp_path / "ledger.csv")

    schema = pq.read_schema(pq_path)
    for col in ("scope_level", "is_canonical_leaf", "is_global_reconciled"):
        assert col in schema.names

    with csv_path.open("r", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    for col in ("scope_level", "is_canonical_leaf", "is_global_reconciled"):
        assert col in header

    assert len(read_parquet(pq_path)) == len(recs)
    assert len(read_csv(csv_path)) == len(recs)
