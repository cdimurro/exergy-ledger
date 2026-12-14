"""Published SQLite database resolution and cached GitHub Release auto-download."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_REPO = "cdimurro/exergy-ledger"
DEFAULT_LOCAL_DB = Path("data/published/exergy_ledger.sqlite")
DB_ASSET_NAME = "exergy_ledger.sqlite"
CHECKSUM_ASSET_NAME = "SHA256SUMS.txt"
_CHUNK_BYTES = 1024 * 1024
_USER_AGENT = "exergy-ledger-db-cache"


def _package_version() -> str:
    from . import __version__

    return __version__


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
    """Return the versioned cache path for ``exergy_ledger.sqlite``."""
    ver = (version or _package_version()).lstrip("v")
    return default_cache_dir() / f"v{ver}" / DB_ASSET_NAME


def resolve_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve the SQLite ledger path using explicit arg, env var, local repo, or user cache."""
    if db_path is not None:
        return Path(db_path)
    env_db = os.environ.get("EXERGY_LEDGER_DB", "").strip()
    if env_db:
        return Path(env_db)
    if DEFAULT_LOCAL_DB.exists():
        return DEFAULT_LOCAL_DB
    cached = cached_db_path()
    if cached.exists():
        return cached
    return DEFAULT_LOCAL_DB


def _auto_download_enabled(auto_download: bool) -> bool:
    if not auto_download:
        return False
    flag = os.environ.get("EXERGY_LEDGER_AUTO_DOWNLOAD", "").strip().lower()
    return flag not in {"0", "false", "no", "off"}


def _release_urls(repo: str, version: str | None) -> list[tuple[str, str]]:
    ver = (version or _package_version()).lstrip("v")
    tagged = f"https://github.com/{repo}/releases/download/v{ver}"
    latest = f"https://github.com/{repo}/releases/latest/download"
    return [
        (f"{tagged}/{DB_ASSET_NAME}", f"{tagged}/{CHECKSUM_ASSET_NAME}"),
        (f"{latest}/{DB_ASSET_NAME}", f"{latest}/{CHECKSUM_ASSET_NAME}"),
    ]


def _fetch_expected_sha256(checksum_url: str, timeout: float) -> str | None:
    req = urllib.request.Request(checksum_url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError):
        return None
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and Path(parts[-1]).name == DB_ASSET_NAME:
            return parts[0].lower()
    return None


def _verify_sqlite_database(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='records'"
        ).fetchone()
        if row is None:
            raise RuntimeError(
                f"Downloaded file {path} is not a valid Exergy Ledger SQLite database."
            )
    finally:
        conn.close()


def _stream_download(url: str, part_path: Path, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    hasher = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        with part_path.open("wb") as handle:
            while True:
                chunk = resp.read(_CHUNK_BYTES)
                if not chunk:
                    break
                handle.write(chunk)
                hasher.update(chunk)
    return hasher.hexdigest().lower()


def download_published_db(
    dest: Path | str | None = None,
    *,
    version: str | None = None,
    repo: str = DEFAULT_REPO,
    force: bool = False,
    verify_sha256: bool = True,
    timeout: float = 60.0,
) -> Path:
    """Download the published ``exergy_ledger.sqlite`` release asset into a local cache."""
    target = Path(dest) if dest is not None else cached_db_path(version)
    if target.exists() and not force and target.stat().st_size > 0:
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    part_path = target.with_name(f"{target.name}.part.{os.getpid()}")
    last_error: Exception | None = None

    for db_url, checksum_url in _release_urls(repo, version):
        try:
            print(f"exergy-ledger: downloading {db_url} -> {target}", file=sys.stderr)
            actual_sha = _stream_download(db_url, part_path, timeout=timeout)
            if verify_sha256:
                expected_sha = _fetch_expected_sha256(checksum_url, timeout=timeout)
                if expected_sha is not None and actual_sha != expected_sha:
                    raise RuntimeError(
                        f"SHA-256 mismatch for {DB_ASSET_NAME}: "
                        f"expected {expected_sha}, got {actual_sha}"
                    )
            _verify_sqlite_database(part_path)
            os.replace(part_path, target)
            print(
                f"exergy-ledger: cached published database at {target}", file=sys.stderr
            )
            return target
        except urllib.error.HTTPError as exc:
            part_path.unlink(missing_ok=True)
            last_error = exc
            if exc.code == 404:
                continue
            raise
        except Exception:
            part_path.unlink(missing_ok=True)
            raise

    raise RuntimeError(f"Failed to download {DB_ASSET_NAME} from {repo}: {last_error}")


def ensure_published_db(
    db_path: Path | str | None = None,
    *,
    auto_download: bool = True,
    timeout: float = 60.0,
) -> Path:
    """Return an existing SQLite path, auto-downloading the release asset when appropriate."""
    resolved = resolve_db_path(db_path)
    if resolved.exists():
        return resolved
    # Respect explicit caller path or EXERGY_LEDGER_DB without silently downloading elsewhere.
    if db_path is not None or os.environ.get("EXERGY_LEDGER_DB", "").strip():
        return resolved
    if not _auto_download_enabled(auto_download):
        return resolved
    try:
        return download_published_db(timeout=timeout)
    except Exception as exc:
        print(
            f"exergy-ledger: auto-download skipped ({exc}); "
            "run 'exergy-ledger download-db' or set EXERGY_LEDGER_DB.",
            file=sys.stderr,
        )
        return resolved
