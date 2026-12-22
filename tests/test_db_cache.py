"""Pinned SQLite cache and CLI release-provenance regressions."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import urllib.error
from contextlib import closing
from pathlib import Path

import pytest

from exergy_ledger import __version__, db_cache
from exergy_ledger.cli import main as cli_main
from exergy_ledger.mcp_server import create_mcp_server


def _make_sample_sqlite(path, *, spec="0.2", extra=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
            CREATE TABLE records (record_id TEXT, source_id TEXT,
                source_c REAL, sink_c REAL, fx REAL, spec_version TEXT);
            CREATE TABLE chains (stage_count INTEGER);
            CREATE TABLE record_scope (record_id TEXT, scope_level TEXT);
            CREATE VIEW v_empirical_records AS SELECT * FROM records;
            CREATE VIEW v_ledger_catalog AS SELECT 'records' AS object_name;
        """)
        conn.executemany(
            "INSERT INTO records VALUES (?, 'SRC-REF-PHYSICS', 80, 20, 0.17, ?)",
            [(f"REC-{n}", spec) for n in range(1 + extra)],
        )
        conn.commit()
    return path.read_bytes()


def _no_network(*_args, **_kwargs):
    pytest.fail("unexpected network access")


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EXERGY_LEDGER_DB", raising=False)
    monkeypatch.delenv("EXERGY_LEDGER_AUTO_DOWNLOAD", raising=False)
    monkeypatch.setenv("EXERGY_LEDGER_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture
def pinned_payload(tmp_path, monkeypatch):
    body = _make_sample_sqlite(tmp_path / "fixture.sqlite")
    monkeypatch.setitem(
        db_cache._RELEASES, "0.5.3", (hashlib.sha256(body).hexdigest(), 1)
    )
    return body


def test_pin_identity_and_explicit_path_precedence(monkeypatch):
    assert __version__ == "0.5.3"
    assert db_cache.cached_db_path().parent.name == "v0.5.3"
    assert db_cache._RELEASES["0.5.3"] == (
        "01859890e62ea9a52d982bcdfe1e35617ec8441eab85ce6f7bb9e30098e52bb1",
        20124,
    )
    assert db_cache._RELEASES["0.4.3"] == (
        "932dfe814c1ce82cb9b66bee95c3bf523a41415c53cf995f808ed1b3a4579775",
        20113,
    )
    _make_sample_sqlite(db_cache.DEFAULT_LOCAL_DB)
    assert db_cache.resolve_db_path() == db_cache.cached_db_path()
    assert not db_cache.resolve_db_path().exists()
    monkeypatch.setattr(db_cache.urllib.request, "urlopen", _no_network)
    monkeypatch.setenv("EXERGY_LEDGER_DB", str(db_cache.DEFAULT_LOCAL_DB))
    assert db_cache.ensure_published_db() == db_cache.DEFAULT_LOCAL_DB
    assert db_cache.ensure_published_db("explicit.sqlite") == Path("explicit.sqlite")
    server = create_mcp_server()
    info, _ = server.registry.invoke("list_sources", {})
    assert info["database_status"] == "caller_supplied"
    assert info["dataset_version"] is None
    assert info["db_available"] is True


def test_default_download_and_offline_revalidation(pinned_payload, monkeypatch):
    calls = []

    def open_asset(req, timeout):
        calls.append(req.full_url)
        return io.BytesIO(pinned_payload)

    monkeypatch.setattr(db_cache.urllib.request, "urlopen", open_asset)
    target = db_cache.ensure_published_db()
    assert calls == [
        "https://github.com/cdimurro/exergy-ledger/releases/download/v0.5.3/exergy_ledger.sqlite"
    ]
    assert target == db_cache.cached_db_path()
    monkeypatch.setattr(db_cache.urllib.request, "urlopen", _no_network)
    assert db_cache.ensure_published_db(auto_download=False) == target
    assert db_cache.download_published_db() == target
    server = create_mcp_server()
    info, _ = server.registry.invoke("list_sources", {})
    assert info["database_status"] == "verified_release"
    assert info["dataset_version"] == "v0.5.3"


@pytest.mark.parametrize(
    "replacement", [b"bad sqlite", b"", "stale_database", "sidecar"]
)
def test_bad_cache_is_not_served_offline(
    replacement, pinned_payload, tmp_path, monkeypatch
):
    target = db_cache.cached_db_path()
    target.parent.mkdir(parents=True)
    target.write_bytes(pinned_payload)
    if replacement == "sidecar":
        target.with_name(target.name + "-journal").write_bytes(b"not pinned")
    else:
        target.write_bytes(
            _make_sample_sqlite(tmp_path / "stale.sqlite", extra=1)
            if replacement == "stale_database"
            else replacement
        )
    monkeypatch.setattr(db_cache.urllib.request, "urlopen", _no_network)
    with pytest.raises(
        db_cache.PublishedDatabaseError, match="SHA-256 mismatch|sidecar"
    ):
        db_cache.ensure_published_db(auto_download=False)
    server = create_mcp_server()
    assert len(server.tool_names()) == 18
    info, _ = server.registry.invoke("list_sources", {})
    assert info["database_status"] == "unavailable"
    result, is_error = server.registry.invoke("query_ledger", {})
    assert is_error
    assert result["error_code"] == "database_unavailable"
    assert "download-db" in result["error"]


def test_bad_cache_repaired_only_by_verified_download(pinned_payload, monkeypatch):
    target = db_cache.cached_db_path()
    target.parent.mkdir(parents=True)
    target.write_bytes(b"corrupt")

    monkeypatch.setattr(
        db_cache.urllib.request, "urlopen", lambda *_a, **_kw: io.BytesIO(b"wrong")
    )
    with pytest.raises(db_cache.PublishedDatabaseError, match="SHA-256 mismatch"):
        db_cache.ensure_published_db()
    assert target.read_bytes() == b"corrupt"
    assert not list(target.parent.glob("*.part.*"))

    monkeypatch.setattr(
        db_cache.urllib.request,
        "urlopen",
        lambda *_a, **_kw: io.BytesIO(pinned_payload),
    )
    assert db_cache.ensure_published_db() == target
    assert target.read_bytes() == pinned_payload


@pytest.mark.parametrize(
    "bad_manifest", [b"other file", b"short exergy_ledger.sqlite", b"", None]
)
def test_other_versions_require_usable_exact_checksum(
    bad_manifest, tmp_path, monkeypatch
):
    def open_asset(req, timeout):
        assert req.full_url.endswith("/releases/download/v9.9.9/SHA256SUMS.txt")
        if bad_manifest is None:
            raise urllib.error.URLError("offline")
        return io.BytesIO(bad_manifest)

    monkeypatch.setattr(db_cache.urllib.request, "urlopen", open_asset)
    path = tmp_path / "new.sqlite"
    with pytest.raises(
        db_cache.PublishedDatabaseError, match="required checksum|invalid SHA-256"
    ):
        db_cache.download_published_db(path, version="9.9.9")
    assert not path.exists()


def test_tagged_asset_404_never_uses_latest(pinned_payload, monkeypatch, capsys):
    def open_asset(req, timeout):
        assert req.full_url.endswith("/releases/download/v0.5.3/exergy_ledger.sqlite")
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", None, None)

    monkeypatch.setattr(db_cache.urllib.request, "urlopen", open_asset)
    assert cli_main(["download-db", "--json"]) == 1
    assert (
        json.loads(capsys.readouterr().out)["error_code"]
        == "dataset_verification_failed"
    )
    assert not db_cache.cached_db_path().exists()


@pytest.mark.parametrize("issue", ["schema", "corrupt", "count"])
def test_matching_hash_does_not_replace_schema_integrity_and_count_checks(
    issue, tmp_path, monkeypatch
):
    if issue == "corrupt":
        payload = b"not SQLite"
    else:
        payload = _make_sample_sqlite(
            tmp_path / "same_hash.sqlite",
            spec="0.9" if issue == "schema" else "0.2",
            extra=1 if issue == "count" else 0,
        )
    monkeypatch.setitem(
        db_cache._RELEASES, "0.5.3", (hashlib.sha256(payload).hexdigest(), 1)
    )
    monkeypatch.setattr(
        db_cache.urllib.request, "urlopen", lambda *_a, **_kw: io.BytesIO(payload)
    )
    with pytest.raises(db_cache.PublishedDatabaseError, match="schema|integrity"):
        db_cache.download_published_db()
    target = db_cache.cached_db_path()
    assert not target.exists()
    assert not list(target.parent.glob("*.part.*"))


def test_cli_reports_verified_pinned_cache(pinned_payload, monkeypatch, capsys):
    monkeypatch.setattr(
        db_cache.urllib.request,
        "urlopen",
        lambda *_a, **_kw: io.BytesIO(pinned_payload),
    )
    assert cli_main(["download-db", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {
        "ok": True,
        "db_path": str(db_cache.cached_db_path()),
        "bytes": len(pinned_payload),
        "dataset_version": "v0.5.3",
        "sha256_verified": True,
    }


def test_offline_disabled_does_not_download_missing_cache(monkeypatch):
    monkeypatch.setenv("EXERGY_LEDGER_AUTO_DOWNLOAD", "0")
    monkeypatch.setattr(db_cache.urllib.request, "urlopen", _no_network)
    target = db_cache.ensure_published_db()
    assert target == db_cache.cached_db_path()
    assert not target.exists()
