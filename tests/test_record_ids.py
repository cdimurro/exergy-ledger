"""Published record IDs must survive dataset rebuilds."""

from __future__ import annotations

from collections import Counter

from exergy_ledger.models import LedgerRecord
from exergy_ledger.record_ids import apply_stable_record_ids, load_registry


def _record(record_id, chain_id, stream_id="electricity"):
    return LedgerRecord(
        record_id=record_id,
        chain_id=chain_id,
        stage="final",
        stream_id=stream_id,
        source_id="SRC-DOE-ITAC",
    )


def test_shipped_registry_pins_each_published_id_once():
    registry = load_registry()
    assert len(registry) >= 20113
    assert max(Counter(registry.values()).values()) == 1
    key = ("SRC-DOE-ITAC", "ITAC-2020-AM0796", "electricity", "final")
    assert registry[key] == "ITAC-000001"


def test_removed_rows_do_not_shift_ids_and_new_rows_never_reuse_them():
    registry = {
        ("SRC-DOE-ITAC", "A", "electricity", "final"): "ITAC-000001",
        ("SRC-DOE-ITAC", "B", "electricity", "final"): "ITAC-000002",
        ("SRC-DOE-ITAC", "C", "electricity", "final"): "ITAC-000003",
    }
    # Row B is gone and row D is new; ingesters number what they see in order.
    records = [
        _record("ITAC-000001", "A"),
        _record("ITAC-000002", "C"),
        _record("ITAC-000003", "D"),
    ]

    apply_stable_record_ids(records, registry)

    assert [r.record_id for r in records] == [
        "ITAC-000001",
        "ITAC-000003",
        "ITAC-000004",
    ]


def test_sources_without_published_ids_are_untouched():
    records = [_record("IEA-LOCAL-000007", "local")]
    apply_stable_record_ids(records, {})
    assert records[0].record_id == "IEA-LOCAL-000007"
