"""Tests for published SQLite resolution, SHA-256-verified auto-download, and MCP startup."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import urllib.error
from pathlib import Path

import pytest

from exergy_ledger import db_cache
from exergy_ledger.cli import main as cli_main
from exergy_ledger.mcp_server import create_mcp_server


def _make_sample_sqlite(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE records (record_id TEXT PRIMARY KEY, source_id TEXT)"
        )
        conn.execute("INSERT INTO records VALUES ('REC-1', 'SRC-REF-PHYSICS')")
        conn.commit()
    finally:
        conn.close()
    return path.read_bytes()


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


def test_resolve_db_path_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EXERGY_LEDGER_DB", raising=False)
    cache_root = tmp_path / "cache"
    monkeypatch.setenv("EXERGY_LEDGER_CACHE_DIR", str(cache_root))

    # Neither local nor cache exists -> canonical relative fallback
    assert db_cache.resolve_db_path() == db_cache.DEFAULT_LOCAL_DB

    # Cached DB exists -> resolves to cached DB
    cached = db_cache.cached_db_path()
    _make_sample_sqlite(cached)
    assert db_cache.resolve_db_path() == cached

    # Local repo DB takes precedence over cache
    local_db = tmp_path / "data" / "published" / "exergy_ledger.sqlite"
    _make_sample_sqlite(local_db)
    assert db_cache.resolve_db_path() == db_cache.DEFAULT_LOCAL_DB

    # EXERGY_LEDGER_DB takes precedence over local repo DB
    env_db = tmp_path / "env.sqlite"
    monkeypatch.setenv("EXERGY_LEDGER_DB", str(env_db))
    assert db_cache.resolve_db_path() == env_db

    # Explicit argument takes precedence over everything
    explicit = tmp_path / "explicit.sqlite"
    assert db_cache.resolve_db_path(explicit) == explicit


def test_download_published_db_verifies_sha256_and_falls_back_on_404(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    payload = _make_sample_sqlite(tmp_path / "fixture.sqlite")
    digest = hashlib.sha256(payload).hexdigest()
    checksum_body = f"{digest}  exergy_ledger.sqlite\n".encode("utf-8")
    calls: list[str] = []

    def fake_urlopen(req, timeout=60.0):  # noqa: ANN001, ARG001
        url = req.full_url if hasattr(req, "full_url") else str(req)
        calls.append(url)
        if "/releases/download/v9.9.9/" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
        if url.endswith("SHA256SUMS.txt"):
            return _FakeResponse(checksum_body)
        if url.endswith("exergy_ledger.sqlite"):
            return _FakeResponse(payload)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(db_cache.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "out" / "exergy_ledger.sqlite"
    result = db_cache.download_published_db(dest, version="9.9.9")
    assert result == dest
    assert dest.read_bytes() == payload
    assert any("/releases/download/v9.9.9/exergy_ledger.sqlite" in u for u in calls)
    assert any("/releases/latest/download/exergy_ledger.sqlite" in u for u in calls)

    # Second call is a cache hit with zero network requests
    prior_calls = len(calls)
    assert db_cache.download_published_db(dest, version="9.9.9") == dest
    assert len(calls) == prior_calls


def test_download_published_db_rejects_bad_sha256_and_cleans_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    payload = _make_sample_sqlite(tmp_path / "fixture.sqlite")

    def fake_urlopen(req, timeout=60.0):  # noqa: ANN001, ARG001
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url.endswith("SHA256SUMS.txt"):
            return _FakeResponse(b"0" * 64 + b"  exergy_ledger.sqlite\n")
        return _FakeResponse(payload)

    monkeypatch.setattr(db_cache.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "bad" / "exergy_ledger.sqlite"
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        db_cache.download_published_db(dest, version="0.4.1")
    assert not dest.exists()
    assert list(dest.parent.glob("*.part*")) == []


def test_ensure_published_db_controls_and_offline_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EXERGY_LEDGER_DB", raising=False)
    monkeypatch.setenv("EXERGY_LEDGER_CACHE_DIR", str(tmp_path / "cache"))

    called = {"count": 0}

    def fake_download(**_kwargs):
        called["count"] += 1
        target = db_cache.cached_db_path()
        _make_sample_sqlite(target)
        return target

    monkeypatch.setattr(db_cache, "download_published_db", fake_download)

    # Explicit missing path never triggers auto-download
    missing = tmp_path / "missing.sqlite"
    assert db_cache.ensure_published_db(missing) == missing
    assert called["count"] == 0

    # Disabled via flag or env var skips download
    assert (
        db_cache.ensure_published_db(auto_download=False) == db_cache.DEFAULT_LOCAL_DB
    )
    assert called["count"] == 0

    monkeypatch.setenv("EXERGY_LEDGER_AUTO_DOWNLOAD", "0")
    assert db_cache.ensure_published_db(auto_download=True) == db_cache.DEFAULT_LOCAL_DB
    assert called["count"] == 0
    monkeypatch.delenv("EXERGY_LEDGER_AUTO_DOWNLOAD", raising=False)

    # Enabled with no local DB triggers auto-download into cache
    got = db_cache.ensure_published_db(auto_download=True)
    assert got == db_cache.cached_db_path()
    assert got.exists()
    assert called["count"] == 1

    # Network failure degrades gracefully without raising
    got.unlink()

    def failing_download(**_kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(db_cache, "download_published_db", failing_download)
    fallback = db_cache.ensure_published_db(auto_download=True)
    assert fallback == db_cache.DEFAULT_LOCAL_DB
    assert not fallback.exists()


def test_cli_download_db_and_mcp_missing_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    target = tmp_path / "dl" / "exergy_ledger.sqlite"

    def fake_download(dest=None, **_kwargs):
        out = Path(dest) if dest is not None else target
        _make_sample_sqlite(out)
        return out

    monkeypatch.setattr(db_cache, "download_published_db", fake_download)
    rc = cli_main(["download-db", "--output", str(target), "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert Path(data["db_path"]) == target
    assert data["bytes"] > 0

    # MCP missing DB error points users to download-db / EXERGY_LEDGER_DB
    server = create_mcp_server(db_path=tmp_path / "nonexistent.sqlite")
    reply = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "query_ledger", "arguments": {"limit": 1}},
        }
    )
    payload = json.loads(reply["result"]["content"][0]["text"])
    assert payload["ok"] is False
    assert "download-db" in payload["error"]
