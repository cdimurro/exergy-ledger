"""Public-only MCP companion tools registered on the Exergy Ledger MCP server."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Any

from ._mcp_contract import READ_ONLY_ANNOTATIONS, missing_database
from .accounting import (
    compute_fuel_to_service_cost,
    evaluate_replacement_decision,
    evaluate_stranded_heat_pricing,
)
from .biosphere_companion import (
    default_biosphere_stocks,
    default_restoration_benchmarks,
    restoration_floors,
)
from .companion_storage import query_companion_table
from .materials_companion import (
    build_waste_feedstock_matches,
    default_material_streams,
)
from .units_adapter import convert_energy_unit


def has_companion_tables(db_path: Path | None) -> bool:
    """Return True if at least one cost/benchmark companion table exists in db_path.

    Only the classic price, service, equipment, and project tables open the
    companion tool surface: a standard build also writes the open material and
    biosphere tables, and that must not change which tools a plain ledger serves.
    """
    if db_path is None or not db_path.exists():
        return False
    try:
        with contextlib.closing(sqlite3.connect(db_path)) as conn:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name IN ('price_snapshots','service_benchmarks',"
                "'equipment_points','project_costs') LIMIT 1"
            ).fetchone()
            return row is not None
    except sqlite3.Error:
        return False


def _safe_query(
    db_path: Path | None,
    table: str,
    *,
    geo_code: str | None = None,
    carrier: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return missing_database(db_path)
    bounded = max(1, min(int(limit), 200))
    try:
        rows = query_companion_table(
            db_path,
            table,
            geo_code=geo_code,
            carrier=carrier,
            public_only=True,
            limit=bounded,
        )
    except sqlite3.OperationalError:
        return {
            "ok": True,
            "table": table,
            "count": 0,
            "rows": [],
            "note": "companion tables not initialized in database",
        }
    return {"ok": True, "table": table, "count": len(rows), "rows": rows}


def register_open_domain_tools(server: Any, target_db: Path | None) -> None:
    """Register always-available open circularity, biosphere, mismatch, and accounting tools."""

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def query_material_circularity(
        material_code: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Query open material streams and waste-to-feedstock circularity matches."""
        bounded = max(1, min(int(limit), 200))
        streams = _safe_query(target_db, "material_streams", limit=bounded).get(
            "rows", []
        )
        matches = _safe_query(target_db, "waste_feedstock_matches", limit=bounded).get(
            "rows", []
        )
        if material_code:
            wanted = material_code.strip().upper()
            streams = [
                r for r in streams if str(r.get("material_code", "")).upper() == wanted
            ]
            matches = [
                r for r in matches if str(r.get("material_code", "")).upper() == wanted
            ]
        if not streams and not matches:
            streams = [r.to_row() for r in default_material_streams()][:bounded]
            matches = [r.to_row() for r in build_waste_feedstock_matches()][:bounded]
            if material_code:
                wanted = material_code.strip().upper()
                streams = [r for r in streams if r["material_code"].upper() == wanted]
                matches = [r for r in matches if r["material_code"].upper() == wanted]
        return {
            "ok": True,
            "material_code": material_code,
            "streams": streams,
            "matches": matches,
        }

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def query_biosphere_restoration(
        geo_code: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Query open biosphere stocks and restoration Second-Law floors."""
        bounded = max(1, min(int(limit), 200))
        stocks = _safe_query(
            target_db, "biosphere_stocks", geo_code=geo_code, limit=bounded
        ).get("rows", [])
        benchmarks = _safe_query(
            target_db, "restoration_benchmarks", limit=bounded
        ).get("rows", [])
        floors = restoration_floors()[:bounded]
        if not stocks:
            stocks = [r.to_row() for r in default_biosphere_stocks()]
            if geo_code:
                stocks = [r for r in stocks if r["geo_code"] == geo_code]
        if not benchmarks:
            benchmarks = [r.to_row() for r in default_restoration_benchmarks()]
        return {
            "ok": True,
            "geo_code": geo_code,
            "stocks": stocks,
            "restoration": floors,
            "benchmarks": benchmarks,
        }

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def query_exergy_mismatch(
        max_fx: float = 0.45,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Rank low-quality empirical streams by destroyed exergy at T0 = 20 C."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
        bounded = max(1, min(int(limit), 200))
        try:
            with contextlib.closing(sqlite3.connect(target_db)) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    "SELECT record_id, geo_code, carrier, source_c, demand_fx, "
                    "exergy_destroyed_mwh, entropy_generated_mj_per_k, "
                    "matching_efficiency FROM v_exergy_mismatch "
                    "WHERE demand_fx < ? ORDER BY exergy_destroyed_mwh DESC LIMIT ?",
                    (float(max_fx), bounded),
                ).fetchall()
        except sqlite3.OperationalError:
            return {
                "ok": True,
                "count": 0,
                "rows": [],
                "note": "v_exergy_mismatch is not present in this database",
            }
        payload = [dict(r) for r in rows]
        return {
            "ok": True,
            "max_fx": float(max_fx),
            "count": len(payload),
            "rows": payload,
        }

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def evaluate_accounting_case(
        mode: str = "service_cost",
        price_per_input_unit: float = 12.0,
        input_unit: str = "MMBtu_IT",
        efficiency_or_cop: float | None = 0.80,
        annual_service_mwh: float = 4000.0,
        unavoidable_replacement_usd: float = 1_200_000.0,
        alternative_capex_usd: float = 1_650_000.0,
        annual_net_savings_usd: float = 150_000.0,
        horizon_years: int = 5,
        discount_rate: float = 0.08,
    ) -> dict[str, Any]:
        """Run accounting contract v1 for fuel-to-service cost, replacement NPV, or stranded heat."""
        if mode == "replacement":
            return {
                "ok": True,
                **evaluate_replacement_decision(
                    baseline_cost=unavoidable_replacement_usd,
                    option_cost=alternative_capex_usd,
                    annual_savings=annual_net_savings_usd,
                    years=horizon_years,
                    discount_rate=discount_rate,
                ),
            }
        if mode == "stranded_heat":
            return {
                "ok": True,
                **evaluate_stranded_heat_pricing(
                    coincident_extraction_mwh=600.0,
                    upgrade_cop=3.0,
                    electricity_price_per_mwh=100.0,
                    network_loss_fraction=0.10,
                    buyer_avoidable_cost_per_mwh_th=60.0,
                    buyer_power_cost=30_000.0,
                    annualized_network_and_equipment_cost=9_000.0,
                    supplier_net_incremental_cost=2_400.0,
                ),
            }
        return {
            "ok": True,
            **compute_fuel_to_service_cost(
                input_price=price_per_input_unit,
                input_unit=input_unit,
                delivered_efficiency=efficiency_or_cop,
                annual_useful_mwh=annual_service_mwh,
            ),
        }


def register_companion_tools(server: Any, target_db: Path | None) -> None:
    """Register strictly public-only cost/benchmark companion and unit-conversion MCP tools."""
    # Gated on the database carrying optional price/service/equipment/project tables.

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def query_companion_prices(
        geo_code: str | None = None,
        carrier: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Query redistributable public energy price snapshots from companion tables."""
        return _safe_query(
            target_db,
            "price_snapshots",
            geo_code=geo_code,
            carrier=carrier,
            limit=limit,
        )

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def query_companion_projects(
        geo_code: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Query redistributable public project cost records from companion tables."""
        return _safe_query(target_db, "project_costs", geo_code=geo_code, limit=limit)

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def query_service_benchmarks(limit: int = 25) -> dict[str, Any]:
        """Query public reference service benchmarks and equipment performance maps."""
        svc = _safe_query(target_db, "service_benchmarks", limit=limit)
        eq = _safe_query(target_db, "equipment_points", limit=limit)
        return {
            "ok": bool(svc.get("ok") and eq.get("ok")),
            "services": svc.get("rows", []),
            "equipment": eq.get("rows", []),
        }

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def convert_energy_units(
        value: float,
        unit: str,
        heat_content_mmbtu_per_unit: float | None = None,
        hhv_to_lhv_ratio: float | None = None,
        price_basis: str | None = None,
        target_basis: str | None = None,
    ) -> dict[str, Any]:
        """Convert energy units to MWh without inventing site heat contents."""
        return convert_energy_unit(
            value,
            unit,
            heat_content_mmbtu_per_unit=heat_content_mmbtu_per_unit,
            hhv_to_lhv_ratio=hhv_to_lhv_ratio,
            price_basis=price_basis,
            target_basis=target_basis,
        )


def _has_extended_companions(db_path: Path | None) -> bool:
    """True when the database carries the material or biosphere companion tables."""
    if db_path is None or not db_path.exists():
        return False
    try:
        with contextlib.closing(sqlite3.connect(db_path)) as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name IN "
                    "('material_streams','waste_feedstock_matches','biosphere_stocks',"
                    "'restoration_benchmarks') LIMIT 1"
                ).fetchone()
                is not None
            )
    except sqlite3.Error:
        return False
