"""Multi-format storage (SQLite with analytical views, Parquet, CSV, JSONL).

Splits into serialization (_storage_serialization) and SQLite
construction/querying (_storage_sqlite); this module keeps the public path stable.
"""

from __future__ import annotations

from ._storage_serialization import (
    read_csv,
    read_jsonl,
    read_parquet,
    write_csv,
    write_jsonl,
    write_parquet,
)
from ._storage_sqlite import (
    query_sqlite,
    read_sqlite_records,
    write_sqlite,
)

__all__ = [
    "query_sqlite",
    "read_csv",
    "read_jsonl",
    "read_parquet",
    "read_sqlite_records",
    "write_csv",
    "write_jsonl",
    "write_parquet",
    "write_sqlite",
]
