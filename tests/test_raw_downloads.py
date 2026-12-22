from __future__ import annotations

import io

from exergy_ledger import __version__, pipeline


def test_downloads_identify_the_project_with_a_contact_url(tmp_path, monkeypatch):
    agents: list[str] = []

    def fake_urlopen(req, **_kwargs):
        agents.append(req.get_header("User-agent"))
        return io.BytesIO(b"data")

    monkeypatch.setattr(pipeline.urllib.request, "urlopen", fake_urlopen)
    pipeline.ensure_open_raw_files(tmp_path, ("SRC-EIA-SEDS",))

    assert agents == [
        f"exergy-ledger/{__version__} (+https://github.com/cdimurro/exergy-ledger)"
    ]
