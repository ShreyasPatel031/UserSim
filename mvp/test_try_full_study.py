"""Try page full-study block: contact parsing and the progress / contact endpoints."""
import pytest

server = pytest.importorskip("mvp.server")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.mark.parametrize("raw,want", [
    ("ana@example.com", ("email", "ana@example.com")),
    ("https://www.linkedin.com/in/ana-lee/", ("linkedin", "https://www.linkedin.com/in/ana-lee")),
    ("linkedin.com/in/ana-lee?utm=x", ("linkedin", "https://www.linkedin.com/in/ana-lee")),
    ("@ana_lee", ("x", "@ana_lee")),
    ("ana_lee", ("x", "@ana_lee")),
    ("https://x.com/ana_lee", ("x", "@ana_lee")),
    ("twitter.com/ana_lee/", ("x", "@ana_lee")),
    ("not an email or handle", None),
    ("<script>", None),
])
def test_classify_contact(raw, want):
    assert server.classify_contact(raw) == want


def test_progress_and_contact(monkeypatch):
    from types import SimpleNamespace

    from mvp import study as study_mod
    from mvp.ph_site import gcs

    sid = "2418e1a4-9b20-4825-a816-1fc0390ce890"
    monkeypatch.setitem(study_mod.STUDIES, sid, SimpleNamespace(id=sid, url="https://x.test", status="running",
                                                                 phase="Live browser agents — 3/108 done"))
    logged = []
    monkeypatch.setattr(gcs, "write_json_cas", lambda path, upd: logged.append((path, upd({}))))
    c = TestClient(server.app)
    r = c.get(f"/api/studies/{sid}/progress").json()
    assert r["status"] == "running" and "3/108" in r["phase"]
    r = c.post(f"/api/studies/{sid}/contact", json={"contact": "@ana_lee"})
    assert r.status_code == 200 and r.json() == {"ok": True, "kind": "x", "value": "@ana_lee"}
    assert logged and logged[0][0].startswith("site/study_contacts/") and logged[0][1]["rows"][0]["kind"] == "x"
    assert c.post(f"/api/studies/{sid}/contact", json={"contact": "nope nope"}).status_code == 400
    assert c.post("/api/studies/..%2f/contact", json={"contact": "@a"}).status_code in (400, 404)
