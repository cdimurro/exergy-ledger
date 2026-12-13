"""Public-only MCP companion tools registered on the Exergy Ledger MCP server."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Any

from .accounting import (
    compute_fuel_to_service_cost,
    evaluate_replacement_decision,
    evaluate_stranded_heat_pricing,
)
from .companion_storage import query_companion_table
from .units_adapter import convert_energy_unit


def has_companion_tables(db_path: Path) -> bool:
    """Return True if at least one additive companion table exists in db_path."""
    if not db_path.exists():
        return False
    try:
        with contextlib.closing(sqlite3.connect(db_path)) as conn:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name IN ('price_snapshots','service_benchmarks','equipment_points','project_costs') LIMIT 1"
            ).fetchone()
            return row is not None
    except sqlite3.Error:
        return False


def _safe_query(
    db_path: Path,
    table: str,
    *,
    geo_code: str | None = None,
    carrier: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    if not db_path.exists():
        return {"ok": False, "error": f"database not found at {db_path}"}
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


def register_companion_tools(server: Any, target_db: Path) -> None:
    """Register strictly public-only companion and unit-accounting MCP tools."""

    @server.tool()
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

    @server.tool()
    def query_companion_projects(
        geo_code: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Query redistributable public project cost records from companion tables."""
        return _safe_query(target_db, "project_costs", geo_code=geo_code, limit=limit)

    @server.tool()
    def query_service_benchmarks(limit: int = 25) -> dict[str, Any]:
        """Query public reference service benchmarks and equipment performance maps."""
        svc = _safe_query(target_db, "service_benchmarks", limit=limit)
        eq = _safe_query(target_db, "equipment_points", limit=limit)
        return {
            "ok": bool(svc.get("ok") and eq.get("ok")),
            "services": svc.get("rows", []),
            "equipment": eq.get("rows", []),
        }

    @server.tool()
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

    @server.tool()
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
