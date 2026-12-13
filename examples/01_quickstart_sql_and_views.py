"""01 - Quickstart: query the SQLite ledger and its analytical SQL views.

`records` is long-format: one chain stores several stage rows (primary ->
secondary -> final -> useful -> applied), so SUM(energy_mwh) over `records`
counts energy more than once. Views expose a non-overlapping slice per
question. Uses data/published/exergy_ledger.sqlite when present, otherwise a
temporary ledger built from the reference-physics chains.

Run: python examples/01_quickstart_sql_and_views.py
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from exergy_ledger import load_sources, write_sqlite
from exergy_ledger.ingesters.reference_physics import build_reference_physics_records

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_DB = REPO_ROOT / "data" / "published" / "exergy_ledger.sqlite"


def open_ledger() -> tuple[sqlite3.Connection, str]:
    """Open the published ledger read-only, or build a temporary reference one."""
    if PUBLISHED_DB.exists():
        uri = f"file:{PUBLISHED_DB.as_posix()}?mode=ro"
        return sqlite3.connect(uri, uri=True), f"published ledger: {PUBLISHED_DB}"
    tmp = Path(tempfile.mkdtemp()) / "reference_ledger.sqlite"
    write_sqlite(build_reference_physics_records(), load_sources(), tmp)
    return sqlite3.connect(tmp), f"temporary reference ledger: {tmp}"


def total(conn: sqlite3.Connection, sql: str) -> float:
    row = conn.execute(sql).fetchone()
    return (row[0] or 0.0) if row else 0.0


def main() -> None:
    conn, label = open_ledger()
    print(f"Ledger: {label}\n")
    views = {
        n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
    }
    print("Available views:", ", ".join(sorted(views)))

    print("\nWhy a naive SUM double counts:")
    every_row = total(conn, "SELECT SUM(energy_mwh) FROM records")
    final_only = total(conn, "SELECT SUM(energy_mwh) FROM records WHERE stage='final'")
    print(f"  every record row    : {every_row:>15,.1f} MWh")
    print(f"  final stage only    : {final_only:>15,.1f} MWh")
    for view in ("v_canonical_leaf", "v_global_reconciled"):
        if view in views:
            summed = total(conn, f"SELECT SUM(energy_mwh) FROM {view}")
            print(f"  {view:<20}: {summed:>15,.1f} MWh")
    if "v_canonical_leaf" not in views:
        print("  (canonical views absent: rebuild with `exergy-ledger build`)")

    print("\nMulti-stage chains (final -> useful):")
    if "v_multi_stage_chains" in views:
        for chain_id, count in conn.execute(
            "SELECT chain_id, stage_count FROM v_multi_stage_chains LIMIT 5"
        ):
            print(f"  {chain_id:<28} stages={count}")
    else:
        rows = conn.execute(
            "SELECT chain_id, final_energy_mwh, useful_energy_mwh, "
            "exergy_retained_final_to_useful FROM chains "
            "WHERE useful_energy_mwh IS NOT NULL "
            "ORDER BY exergy_retained_final_to_useful IS NULL, final_energy_mwh DESC LIMIT 5"
        )
        for chain_id, final_mwh, useful_mwh, retained in rows:
            kept = "n/a" if retained is None else f"{retained:.3f}"
            print(
                f"  {chain_id:<28} final={final_mwh:,.2f} useful={useful_mwh:,.2f} kept={kept}"
            )

    view = (
        "v_electrification_opportunities_leaf"
        if "v_electrification_opportunities_leaf" in views
        else "v_electrification_opportunities"
    )
    print(f"\nTop electrification candidates from {view}:")
    rows = conn.execute(
        f"SELECT geo_code, sector_code, energy_mwh, notation FROM {view} "
        "ORDER BY energy_mwh DESC LIMIT 5"
    )
    for geo, sector, energy_mwh, notation in rows:
        print(
            f"  {geo:<5} sector={sector:<7} {energy_mwh / 1e6:>6.2f} TWh_th | {notation}"
        )
    conn.close()


if __name__ == "__main__":
    main()
