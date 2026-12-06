"""POST /api/studies runs the full study on the seed VMs (scripts/mcp_study_runner.py), not the old engine."""
from __future__ import annotations

import sys
import textwrap

import pytest
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path, script: str):
    fake = tmp_path / "runner.py"
    fake.write_text(textwrap.dedent(script))
    monkeypatch.setenv("MVP_RUNNER_SCRIPT", str(fake))
    monkeypatch.setenv("MVP_RUNNER_ROOT", str(tmp_path / "runs"))
    monkeypatch.setenv("MVP_RUNNER_START_S", "20")
    monkeypatch.delenv("MVP_WEBSITE_STUDY_ENGINE", raising=False)
    import mvp.server as srv

    async def _same(u):
        return u
    monkeypatch.setattr(srv, "_landing_url", _same)
    return TestClient(srv.app), srv


def test_start_returns_runner_study_id(monkeypatch, tmp_path):
    c, srv = _client(monkeypatch, tmp_path, """
        import sys, time
        print("planning", flush=True)
        print(f"[{sys.argv[1]}] study 1234abcd-0000-4000-8000-000000000001 108 cells  watch x", flush=True)
        print("args " + " ".join(sys.argv[2:]), flush=True)
    """)
    r = c.post("/api/studies", json={"url": "https://kamari.amplify.app/",
                                     "competitors": ["https://www.punchh.com/", "https://www.thanx.com/"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["study_id"] == "1234abcd-0000-4000-8000-000000000001"
    assert j["engine"] == "seed_vm"


def test_start_fails_cleanly_when_runner_prints_no_study(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, tmp_path, """
        print("ERROR: usersim_start_study refused", flush=True)
    """)
    r = c.post("/api/studies", json={"url": "https://example.com/"})
    assert r.status_code == 502
    assert "refused" in r.json()["detail"]


def test_partial_competitors_rejected_before_runner(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, tmp_path, "raise SystemExit('should not run')\n")
    r = c.post("/api/studies", json={"url": "https://example.com/", "competitors": ["https://a.com"]})
    assert r.status_code == 400
