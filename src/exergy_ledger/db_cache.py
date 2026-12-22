"""Resolve or verify a versioned published SQLite asset; never substitute latest."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import sys
import tempfile
import urllib.request
from contextlib import closing
from pathlib import Path

from .constants import SPEC_VERSION

DEFAULT_REPO = "cdimurro/exergy-ledger"
DEFAULT_LOCAL_DB = Path("data/published/exergy_ledger.sqlite")
DEFAULT_DATASET_VERSION = "0.5.3"
DB_ASSET_NAME = "exergy_ledger.sqlite"
CHECKSUM_ASSET_NAME = "SHA256SUMS.txt"
_CHUNK_BYTES = 1024 * 1024
_HEADERS = {"User-Agent": "exergy-ledger-db-cache"}
_RELEASES = {
    # Published SHA256SUMS.txt, not the in-repository local build manifest.
    "0.5.3": (
        "01859890e62ea9a52d982bcdfe1e35617ec8441eab85ce6f7bb9e30098e52bb1",
        20124,
    ),
    "0.4.3": (
        "932dfe814c1ce82cb9b66bee95c3bf523a41415c53cf995f808ed1b3a4579775",
        20113,
    ),
}


class PublishedDatabaseError(RuntimeError):
    """The requested published dataset could not be verified or obtained."""


def dataset_version(version: str | None = None) -> str:
    """Normalize an exact dataset release tag, independently of the package version."""
    tag = DEFAULT_DATASET_VERSION if version is None else version.removeprefix("v")
    if len(tag) > 64 or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9][A-Za-z0-9.-]*", tag):
        raise ValueError(
            f"Invalid dataset version {version!r}; use an exact release tag."
        )
    return tag


def default_cache_dir() -> Path:
    """Return the per-user cache directory for published Exergy Ledger databases."""
    override = os.environ.get("EXERGY_LEDGER_CACHE_DIR", "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "exergy-ledger"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base_dir = Path(xdg) if xdg else Path.home() / ".cache"
    return base_dir / "exergy-ledger"


def cached_db_path(version: str | None = None) -> Path:
    """Return the versioned cache path for the requested dataset."""
    return default_cache_dir() / f"v{dataset_version(version)}" / DB_ASSET_NAME


def caller_db_path(db_path: Path | str | None = None) -> Path | None:
    """Return a caller-selected DB path without asserting any release provenance."""
    if db_path is not None:
        return Path(db_path)
    env_db = os.environ.get("EXERGY_LEDGER_DB", "").strip()
    return Path(env_db) if env_db else None


def resolve_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve an explicit DB or revalidate the pinned cache without network access."""
    return ensure_published_db(db_path, auto_download=False)


def _auto_download_enabled(auto_download: bool) -> bool:
    flag = os.environ.get("EXERGY_LEDGER_AUTO_DOWNLOAD", "").strip().lower()
    return auto_download and flag not in {"0", "false", "no", "off"}


def _fetch_expected_sha256(checksum_url: str, timeout: float) -> str:
    req = urllib.request.Request(checksum_url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(1024 * 1024 + 1)
    except OSError as exc:
        raise PublishedDatabaseError(
            f"Cannot obtain required checksum {checksum_url}: {exc}"
        ) from exc
    if len(body) > 1024 * 1024:
        raise PublishedDatabaseError(f"Checksum manifest too large: {checksum_url}")
    matches = []
    for line in body.decode("utf-8", errors="replace").splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2 and parts[1].removeprefix("*") == DB_ASSET_NAME:
            matches.append(parts[0].lower())
    if len(matches) != 1 or not re.fullmatch(r"[0-9a-f]{64}", matches[0]):
        raise PublishedDatabaseError(
            f"Missing or invalid SHA-256 for {DB_ASSET_NAME} in {checksum_url}"
        )
    return matches[0]


def _reject_sidecars(path: Path) -> None:
    # The digest covers the main database only, not a mutable SQLite journal or WAL.
    if any(
        os.path.lexists(f"{path}{suffix}") for suffix in ("-wal", "-shm", "-journal")
    ):
        raise PublishedDatabaseError(
            f"SQLite sidecar present for {path}; close writers and remove the sidecar safely before retrying."
        )


def _verify_sqlite_database(path: Path, *, expected_records: int | None) -> None:
    try:
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise PublishedDatabaseError(f"SQLite quick_check failed for {path}")
            row = conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN spec_version = ? THEN 0 ELSE 1 END) FROM records",
                (SPEC_VERSION,),
            ).fetchone()
            if (
                not row
                or not row[0]
                or row[1]
                or (expected_records is not None and row[0] != expected_records)
            ):
                raise PublishedDatabaseError(
                    f"Unexpected record count or schema version for {path}; expected Ledger spec {SPEC_VERSION}"
                )
            for sql in (
                "SELECT record_id, source_id, source_c, sink_c, fx FROM records LIMIT 0",
                "SELECT stage_count FROM chains LIMIT 0",
                "SELECT record_id, scope_level FROM record_scope LIMIT 0",
                "SELECT record_id FROM v_empirical_records LIMIT 0",
                "SELECT * FROM v_ledger_catalog LIMIT 0",
            ):
                conn.execute(sql)
    except sqlite3.Error as exc:
        raise PublishedDatabaseError(
            f"Invalid Ledger SQLite schema or integrity for {path}: {exc}"
        ) from exc


def _check_digest(actual: str, expected: str | None) -> None:
    if expected is not None and actual != expected:
        raise PublishedDatabaseError(
            f"SHA-256 mismatch for {DB_ASSET_NAME}: expected {expected}, got {actual}"
        )


def _verify_cache(
    path: Path, expected_sha: str | None, expected_records: int | None
) -> None:
    try:
        _reject_sidecars(path)
        if expected_sha is not None:
            with path.open("rb") as handle:
                _check_digest(
                    hashlib.file_digest(handle, "sha256").hexdigest(), expected_sha
                )
        _verify_sqlite_database(path, expected_records=expected_records)
    except OSError as exc:
        raise PublishedDatabaseError(f"Cannot read Ledger cache {path}: {exc}") from exc


def _stream_download(url: str, part_path: Path, timeout: float) -> str:
    req = urllib.request.Request(url, headers=_HEADERS)
    hasher = hashlib.sha256()
    with (
        urllib.request.urlopen(req, timeout=timeout) as resp,
        part_path.open("wb") as handle,
    ):
        while chunk := resp.read(_CHUNK_BYTES):
            handle.write(chunk)
            hasher.update(chunk)
    return hasher.hexdigest()


def download_published_db(
    dest: Path | str | None = None,
    *,
    version: str | None = None,
    repo: str = DEFAULT_REPO,
    force: bool = False,
    verify_sha256: bool = True,
    timeout: float = 60.0,
) -> Path:
    """Download or verify an exact dataset; an unverified copy requires an explicit path."""
    tag = dataset_version(version)
    if not verify_sha256 and dest is None:
        raise ValueError(
            "Unverified downloads require an explicit destination outside the default cache."
        )
    target = Path(dest) if dest is not None else cached_db_path(tag)
    if not verify_sha256 and target.resolve() == cached_db_path(tag).resolve():
        raise ValueError("An unverified download cannot replace the versioned cache.")
    base = f"https://github.com/{repo}/releases/download/v{tag}"
    expected_sha, expected_records = _RELEASES.get(tag, (None, None))
    if verify_sha256 and expected_sha is None:
        expected_sha = _fetch_expected_sha256(f"{base}/{CHECKSUM_ASSET_NAME}", timeout)
    if not verify_sha256:
        expected_sha = None
    _reject_sidecars(target)
    if target.exists() and not force:
        try:
            _verify_cache(target, expected_sha, expected_records)
        except PublishedDatabaseError as exc:
            print(
                f"exergy-ledger: rejecting existing database ({exc})", file=sys.stderr
            )
        else:
            return target

    url = f"{base}/{DB_ASSET_NAME}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=target.parent, prefix=f"{target.name}.part.")
        part_path = Path(name)
        try:
            os.close(fd)
            print(f"exergy-ledger: downloading {url} -> {target}", file=sys.stderr)
            _check_digest(_stream_download(url, part_path, timeout), expected_sha)
            _verify_sqlite_database(part_path, expected_records=expected_records)
            _reject_sidecars(target)
            os.replace(part_path, target)
        finally:
            part_path.unlink(missing_ok=True)
    except OSError as exc:
        raise PublishedDatabaseError(
            f"Cannot obtain pinned dataset v{tag} from {url}: {exc}"
        ) from exc
    status = "verified published database" if verify_sha256 else "unverified local copy"
    print(f"exergy-ledger: {status} at {target}", file=sys.stderr)
    return target


def ensure_published_db(
    db_path: Path | str | None = None,
    *,
    auto_download: bool = True,
    timeout: float = 60.0,
) -> Path:
    """Return a caller path or the verified default cache; missing offline cache may not exist.

    A corrupt or stale cache is never returned on failure, including with auto-download
    disabled. A missing cache with auto-download enabled raises if download fails.
    """
    explicit = caller_db_path(db_path)
    if explicit is not None:
        return explicit
    if _auto_download_enabled(auto_download):
        return download_published_db(timeout=timeout)
    target = cached_db_path()
    if target.exists():
        _verify_cache(target, *_RELEASES[DEFAULT_DATASET_VERSION])
    return target
