"""Local telemetry ingesters (xai4heat SCADA and HEAPO buildings).

Each source lives in its own module; this module keeps the import path stable.
"""

from __future__ import annotations

from ._telemetry_heapo import ingest_heapo_csv
from ._telemetry_xai4heat import ingest_xai4heat_csv, ingest_xai4heat_zip

__all__ = [
    "ingest_heapo_csv",
    "ingest_xai4heat_csv",
    "ingest_xai4heat_zip",
]
