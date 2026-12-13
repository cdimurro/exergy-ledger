"""Record-scope classification, canonical-leaf deduplication, and analytical SQL views."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from exergy_ledger import build_chain_views, query_sqlite, write_sqlite
from exergy_ledger._scope import SCOPE_COLUMNS, compute_record_scope
from exergy_ledger.blindness import _deduplicate_empirical_scope
from exergy_ledger.models import LedgerRecord


def _rec(
    rid: str,
    *,
    source_id: str = "SRC-A",
    geo_code: str = "FRA",
    geo_scheme: str = "ISO3166-1-a3",
    stage: str = "final",
    sector_code: str = "TOTAL",
    year: str = "2023",
    energy_mwh: float | None = 10.0,
    facility_id: str | None = None,
    redistributable: str = "Y",
    data_quality_flag: str = "ok",
    boundary_type: str = "sector_aggregate",
    stream_type: str = "fuel",
    carrier: str = "natural_gas",
    source_c: float | None = None,
    chain_id: str | None = None,
) -> LedgerRecord:
    return LedgerRecord(
        record_id=rid,
        chain_id=chain_id or f"CH-{rid}",
        stage=stage,
        geo_code=geo_code,
        geo_scheme=geo_scheme,
        facility_id=facility_id,
        sector_code=sector_code,
        period_start=f"{year}-01-01",
        period_end=f"{year}-12-31",
        stream_type=stream_type,
        carrier=carrier,
        energy_mwh=energy_mwh,
        source_id=source_id,
        source_label=f"{source_id} label",
        license="CC0-1.0",
        redistributable=redistributable,
        data_quality_flag=data_quality_flag,
        boundary_type=boundary_type,
        source_c=source_c,
    )


def _scope_by_id(records: list[LedgerRecord]) -> dict[str, dict[str, object]]:
    return {row["record_id"]: row for row in compute_record_scope(records)}


def _view_energy(db: Path, view: str) -> float:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            f"SELECT COALESCE(SUM(energy_mwh), 0.0) FROM {view}"
        ).fetchone()[0]


def _view_ids(db: Path, view: str, key: str = "record_id") -> set[str]:
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute(f"SELECT {key} FROM {view}")}


# --- record_scope classification -------------------------------------------------


def test_scope_multi_year_multi_stage_flags():
    recs = [
        _rec("A-2022-F", year="2022", stage="final", energy_mwh=5.0),
        _rec("A-2023-F", year="2023", stage="final", energy_mwh=7.0),
        _rec("A-2023-U", year="2023", stage="useful", energy_mwh=3.0),
    ]
    scope = _scope_by_id(recs)
    assert [
        scope[r]["reporting_year"] for r in ("A-2022-F", "A-2023-F", "A-2023-U")
    ] == [
        2022,
        2023,
        2023,
    ]
    # only the latest year per (source, geo, facility, stage) survives
    assert scope["A-2022-F"]["is_latest_year"] == 0
    assert scope["A-2023-F"]["is_latest_year"] == 1
    # only the preferred stage (final) is primary
    assert scope["A-2023-F"]["is_primary_stage"] == 1
    assert scope["A-2023-U"]["is_primary_stage"] == 0
    assert scope["A-2023-F"]["is_canonical_leaf"] == 1
    assert scope["A-2022-F"]["is_canonical_leaf"] == 0
    assert scope["A-2023-U"]["is_canonical_leaf"] == 0


def test_scope_unparseable_year_is_zero():
    rec = _rec("BAD-YEAR")
    rec.period_start = "unknown"
    assert compute_record_scope([rec])[0]["reporting_year"] == 0


def test_scope_geo_aggregates_eu27_and_usa():
    recs = [
        _rec("EU-27", source_id="SRC-B", geo_code="EU27"),
        _rec("EU-FRA", source_id="SRC-B", geo_code="FRA"),
        _rec("US-USA", source_id="SRC-B", geo_code="USA"),
        _rec("US-CA", source_id="SRC-B", geo_code="US-CA", geo_scheme="ISO3166-2"),
    ]
    scope = _scope_by_id(recs)
    assert scope["EU-27"]["is_geo_aggregate"] == 1
    assert scope["EU-27"]["scope_level"] == "regional_aggregate"
    assert scope["US-USA"]["is_geo_aggregate"] == 1
    assert scope["EU-FRA"]["is_geo_aggregate"] == 0
    assert scope["US-CA"]["is_geo_aggregate"] == 0
    assert scope["EU-27"]["is_canonical_leaf"] == 0
    assert scope["US-USA"]["is_canonical_leaf"] == 0
    assert scope["EU-FRA"]["is_canonical_leaf"] == 1
    assert scope["US-CA"]["is_canonical_leaf"] == 1
    assert scope["US-CA"]["scope_level"] == "subnational_balance"


def test_scope_egrid_subregions_yield_to_iso_states():
    recs = [
        _rec("EG-CAMX", source_id="SRC-EGRID", geo_code="CAMX", geo_scheme="eGRID"),
        _rec(
            "EG-USCA", source_id="SRC-EGRID", geo_code="US-CA", geo_scheme="ISO3166-2"
        ),
        _rec("EG-USA", source_id="SRC-EGRID", geo_code="USA", geo_scheme="eGRID"),
    ]
    scope = _scope_by_id(recs)
    assert scope["EG-CAMX"]["is_geo_aggregate"] == 1
    assert scope["EG-CAMX"]["is_canonical_leaf"] == 0
    assert scope["EG-USCA"]["is_geo_aggregate"] == 0
    assert scope["EG-USCA"]["is_canonical_leaf"] == 1


def test_scope_total_sector_aggregate():
    recs = [
        _rec("C-TOTAL", source_id="SRC-C", sector_code="TOTAL"),
        _rec("C-CEMENT", source_id="SRC-C", sector_code="CEMENT"),
    ]
    scope = _scope_by_id(recs)
    assert scope["C-TOTAL"]["is_sector_aggregate"] == 1
    assert scope["C-TOTAL"]["is_canonical_leaf"] == 0
    assert scope["C-CEMENT"]["is_sector_aggregate"] == 0
    assert scope["C-CEMENT"]["is_canonical_leaf"] == 1


def test_scope_facility_audits_are_isolated_and_all_kept():
    recs = [
        _rec("F-1", facility_id="PLANT-1", source_id="SRC-AUDIT", stream_type="heat"),
        _rec("F-2", facility_id="PLANT-2", source_id="SRC-AUDIT", stream_type="heat"),
        _rec("F-NAT", source_id="SRC-AUDIT"),
    ]
    scope = _scope_by_id(recs)
    assert scope["F-1"]["scope_level"] == "facility_audit"
    assert scope["F-2"]["scope_level"] == "facility_audit"
    # distinct facilities are separate latest-year keys, so neither is dropped
    assert scope["F-1"]["is_canonical_leaf"] == 1
    assert scope["F-2"]["is_canonical_leaf"] == 1
    assert scope["F-NAT"]["scope_level"] == "national_balance"


def test_scope_non_leaf_quality_and_energy_guards():
    recs = [
        _rec("Q-REF", data_quality_flag="reference_calculation"),
        _rec("Q-EX", data_quality_flag="example"),
        _rec("Q-NR", redistributable="N"),
        _rec("Q-NULL", energy_mwh=None),
        _rec("Q-ZERO", energy_mwh=0.0),
        _rec("Q-OK"),
    ]
    scope = _scope_by_id(recs)
    assert scope["Q-REF"]["scope_level"] == "reference"
    for rid in ("Q-REF", "Q-EX", "Q-NR", "Q-NULL", "Q-ZERO"):
        assert scope[rid]["is_canonical_leaf"] == 0, rid
    assert scope["Q-OK"]["is_canonical_leaf"] == 1


# --- cross-source global reconciliation ------------------------------------------


def _cross_source_records() -> list[LedgerRecord]:
    return [
        _rec("EUR-DEU", source_id="SRC-EUROSTAT", geo_code="DEU", energy_mwh=100.0),
        _rec("EUR-FRA", source_id="SRC-EUROSTAT", geo_code="FRA", energy_mwh=50.0),
        _rec("EMB-DEU", source_id="SRC-EMBER", geo_code="DEU", energy_mwh=100.0),
        _rec("EMB-FRA", source_id="SRC-EMBER", geo_code="FRA", energy_mwh=50.0),
        _rec("EMB-USA", source_id="SRC-EMBER", geo_code="USA", energy_mwh=40.0),
        _rec("EMB-GBR", source_id="SRC-EMBER", geo_code="GBR", energy_mwh=25.0),
        _rec("SED-USA", source_id="SRC-EIA-SEDS", geo_code="USA", energy_mwh=40.0),
        _rec("IHE-FRA", source_id="SRC-IHEU", geo_code="FRA", energy_mwh=8.0),
        _rec("EMB-USA-SEC", source_id="SRC-EMBER", geo_code="USA", stage="secondary"),
    ]


def test_global_reconciliation_cross_source_precedence():
    scope = _scope_by_id(_cross_source_records())
    # Eurostat wins over Ember where both cover a geography
    assert scope["EUR-DEU"]["is_global_reconciled"] == 1
    assert scope["EMB-DEU"]["is_global_reconciled"] == 0
    assert scope["EUR-FRA"]["is_global_reconciled"] == 1
    assert scope["EMB-FRA"]["is_global_reconciled"] == 0
    # no Eurostat coverage -> Ember stands
    assert scope["EMB-GBR"]["is_global_reconciled"] == 1
    # SEDS covers the USA -> Ember USA yields
    assert scope["SED-USA"]["is_global_reconciled"] == 1
    assert scope["EMB-USA"]["is_global_reconciled"] == 0
    # sector_thermal and non-final stages are excluded from the reconciled balance
    assert scope["IHE-FRA"]["scope_level"] == "sector_thermal"
    assert scope["IHE-FRA"]["is_global_reconciled"] == 0
    assert scope["EMB-USA-SEC"]["is_global_reconciled"] == 0
    cross_source_energy = sum(
        r.energy_mwh or 0.0
        for r in _cross_source_records()
        if scope[r.record_id]["is_global_reconciled"] == 1
    )
    assert cross_source_energy == 215.0  # 100 + 50 + 40 + 25, no double count


def test_scope_matches_blindness_deduplication():
    recs = _cross_source_records() + [
        _rec("A-2022", source_id="SRC-X", geo_code="ITA", year="2022", energy_mwh=4.0),
        _rec("A-2023", source_id="SRC-X", geo_code="ITA", year="2023", energy_mwh=6.0),
        _rec(
            "A-2023-U",
            source_id="SRC-X",
            geo_code="ITA",
            stage="useful",
            energy_mwh=2.0,
        ),
        _rec("T-TOTAL", source_id="SRC-Y", geo_code="ESP", sector_code="TOTAL"),
        _rec("T-SUB", source_id="SRC-Y", geo_code="ESP", sector_code="IRON"),
        _rec("R-REF", source_id="SRC-REF", data_quality_flag="reference_calculation"),
    ]
    scope = compute_record_scope(recs)
    leaves = [
        r for r in recs if _scope_by_id(recs)[r.record_id]["is_canonical_leaf"] == 1
    ]
    scoped, _, _ = _deduplicate_empirical_scope(recs)
    assert {r.record_id for r in leaves} == {r.record_id for r in scoped}
    assert sum(r.energy_mwh or 0.0 for r in leaves) == sum(
        r.energy_mwh or 0.0 for r in scoped
    )
    assert len(scope) == len(recs)


# --- SQLite schema, views, and query flags ---------------------------------------


def _db_records() -> list[LedgerRecord]:
    return _cross_source_records() + [
        _rec(
            "USEFUL-EU27",
            source_id="SRC-H",
            geo_code="EU27",
            stage="useful",
            stream_type="heat",
            source_c=200.0,
            energy_mwh=30.0,
        ),
        _rec(
            "USEFUL-FRA",
            source_id="SRC-H",
            geo_code="FRA",
            stage="useful",
            stream_type="heat",
            source_c=250.0,
            energy_mwh=20.0,
        ),
        _rec(
            "FAC-1",
            source_id="SRC-AUDIT",
            facility_id="PLANT-1",
            stream_type="heat",
            source_c=90.0,
        ),
        _rec(
            "MULTI-F",
            source_id="SRC-M",
            stage="final",
            energy_mwh=12.0,
            chain_id="CH-MULTI",
        ),
        _rec(
            "MULTI-U",
            source_id="SRC-M",
            stage="useful",
            energy_mwh=5.0,
            chain_id="CH-MULTI",
        ),
        _rec("SINGLE", source_id="SRC-M", geo_code="BEL", energy_mwh=1.0),
    ]


def test_sqlite_scope_table_indexes_and_views(tmp_path: Path):
    recs = _db_records()
    db = write_sqlite(recs, [], tmp_path / "ledger.sqlite")
    with sqlite3.connect(db) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        views = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
        indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
        scope_cols = {r[1] for r in conn.execute("PRAGMA table_info(record_scope)")}
        chain_cols = {r[1]: r[2] for r in conn.execute("PRAGMA table_info(chains)")}
        scope_count = conn.execute("SELECT COUNT(*) FROM record_scope").fetchone()[0]

    assert "record_scope" in tables
    assert scope_cols == set(SCOPE_COLUMNS)
    assert scope_count == len(recs)
    assert "stage_count" in chain_cols and chain_cols["stage_count"] == "INTEGER"
    assert "idx_chains_stage_count" in indexes
    for idx in (
        "idx_record_scope_canonical",
        "idx_record_scope_reconciled",
        "idx_record_scope_level",
        "idx_record_scope_year",
    ):
        assert idx in indexes
    # original views stay intact alongside the six new ones
    assert {
        "v_public_release",
        "v_empirical_records",
        "v_reference_chains",
        "v_electrification_opportunities",
        "v_canonical_leaf",
        "v_global_reconciled",
        "v_macro_balances",
        "v_facility_audits",
        "v_multi_stage_chains",
        "v_electrification_opportunities_leaf",
    } <= views


def test_sqlite_view_contents_and_no_double_counting(tmp_path: Path):
    recs = _db_records()
    db = write_sqlite(recs, [], tmp_path / "ledger.sqlite")
    scope = _scope_by_id(recs)

    expected_leaf = {rid for rid, row in scope.items() if row["is_canonical_leaf"] == 1}
    expected_reconciled = {
        rid for rid, row in scope.items() if row["is_global_reconciled"] == 1
    }
    assert _view_ids(db, "v_canonical_leaf") == expected_leaf
    assert _view_ids(db, "v_global_reconciled") == expected_reconciled
    assert _view_energy(db, "v_global_reconciled") == sum(
        r.energy_mwh or 0.0 for r in recs if r.record_id in expected_reconciled
    )
    # cross-source overlap is counted once: Ember yields where Eurostat/SEDS cover
    reconciled_geos = _view_ids(db, "v_global_reconciled", key="geo_code")
    assert reconciled_geos >= {"DEU", "FRA", "USA", "GBR"}
    with sqlite3.connect(db) as conn:
        ember_geos = {
            r[0]
            for r in conn.execute(
                "SELECT geo_code FROM v_global_reconciled WHERE source_id = 'SRC-EMBER'"
            )
        }
    assert ember_geos == {"GBR"}

    assert _view_ids(db, "v_facility_audits") == {"FAC-1"}
    assert {"EUR-DEU", "EMB-DEU", "SED-USA", "IHE-FRA"} <= _view_ids(
        db, "v_macro_balances"
    )
    assert "FAC-1" not in _view_ids(db, "v_macro_balances")
    assert _view_ids(db, "v_multi_stage_chains", key="chain_id") == {"CH-MULTI"}

    with sqlite3.connect(db) as conn:
        leaf_geos = {
            r[0]
            for r in conn.execute(
                "SELECT geo_code FROM v_electrification_opportunities_leaf"
            )
        }
        all_geos = {
            r[0]
            for r in conn.execute(
                "SELECT geo_code FROM v_electrification_opportunities"
            )
        }
    assert "EU27" in all_geos
    assert "EU27" not in leaf_geos
    assert "FRA" in leaf_geos


def test_query_sqlite_scope_flags(tmp_path: Path):
    recs = _db_records()
    db = write_sqlite(recs, [], tmp_path / "ledger.sqlite")
    scope = _scope_by_id(recs)

    canonical = query_sqlite(db, canonical_only=True, limit=None)
    assert {r["record_id"] for r in canonical} == {
        rid for rid, row in scope.items() if row["is_canonical_leaf"] == 1
    }
    reconciled = query_sqlite(db, global_reconciled_only=True, limit=None)
    assert {r["record_id"] for r in reconciled} == {
        rid for rid, row in scope.items() if row["is_global_reconciled"] == 1
    }
    both = query_sqlite(
        db, canonical_only=True, global_reconciled_only=True, limit=None
    )
    assert {r["record_id"] for r in both} == {
        rid
        for rid, row in scope.items()
        if row["is_canonical_leaf"] == 1 and row["is_global_reconciled"] == 1
    }
    # default behaviour is unchanged
    plain = query_sqlite(db, limit=None)
    assert len(plain) == len(recs)
    filtered = query_sqlite(db, geo_code="DEU", canonical_only=True, limit=None)
    assert {r["geo_code"] for r in filtered} == {"DEU"}
    assert all(r["record_id"] in {x["record_id"] for x in canonical} for r in filtered)


def test_chain_stage_count_and_min_stages():
    recs = [
        _rec("M-F", stage="final", chain_id="CH-MULTI"),
        _rec("M-U", stage="useful", chain_id="CH-MULTI"),
        _rec("S-F", stage="final", chain_id="CH-SINGLE"),
    ]
    all_chains = {c.chain_id: c for c in build_chain_views(recs)}
    assert all_chains["CH-MULTI"].to_flat_dict()["stage_count"] == 2
    assert all_chains["CH-SINGLE"].to_flat_dict()["stage_count"] == 1

    multi = build_chain_views(recs, min_stages=2)
    assert [c.chain_id for c in multi] == ["CH-MULTI"]
    assert [c.chain_id for c in build_chain_views(recs)] == ["CH-MULTI", "CH-SINGLE"]
