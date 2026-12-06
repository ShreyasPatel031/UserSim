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


_P = [{"name": f"P{i}", "bio": f"Owner of venue {i}"} for i in range(6)]
_T = [{"prompt": f"Task {i}"} for i in range(6)]
_OK = """
    import sys
    print(f"[{sys.argv[1]}] study 1234abcd-0000-4000-8000-000000000002 108 cells  watch x", flush=True)
"""


def test_personas_and_tasks_go_to_the_runner(monkeypatch, tmp_path):
    import json
    c, _ = _client(monkeypatch, tmp_path, _OK)
    r = c.post("/api/studies", json={"url": "https://kamari.amplify.app/", "personas": _P, "tasks": _T,
                                     "competitors": ["https://www.punchh.com/", "https://www.thanx.com/"]})
    assert r.status_code == 200, r.text
    plans = list((tmp_path / "runs").glob("plan_*.json"))
    assert len(plans) == 1
    plan = json.loads(plans[0].read_text())
    assert [p["bio"] for p in plan["personas"]] == [p["bio"] for p in _P]
    assert [t["prompt"] for t in plan["tasks"]] == [t["prompt"] for t in _T]


def test_personas_without_tasks_rejected(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, tmp_path, _OK)
    r = c.post("/api/studies", json={"url": "https://example.com/", "personas": _P})
    assert r.status_code == 400


def test_runner_plan_flag_reaches_start_study():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "mcp_study_runner.py").read_text()
    assert '"--plan"' in src and '(plan or {}).get("personas")' in src
