"""Default open companion payloads written by the build pipeline.

The materials and biosphere companion tables are curated open reference data, so
a standard build can populate them without any network access or restricted
input. They stay in their own tables and never enter ``records``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .biosphere_companion import (
    default_biosphere_stocks,
    default_restoration_benchmarks,
)
from .companion_storage import write_extended_companions
from .materials_companion import (
    build_waste_feedstock_matches,
    default_material_streams,
)


def open_companion_payload() -> dict[str, list[Any]]:
    """Curated default material and biosphere companion rows, keyed by keyword."""
    streams = default_material_streams()
    return {
        "material_streams": streams,
        "waste_matches": build_waste_feedstock_matches(streams),
        "biosphere_stocks": default_biosphere_stocks(),
        "restoration_benchmarks": default_restoration_benchmarks(),
    }


def populate_open_companions(db_path: Path) -> dict[str, int]:
    """Write the curated material and biosphere companion tables into db_path."""
    return write_extended_companions(db_path, **open_companion_payload())
