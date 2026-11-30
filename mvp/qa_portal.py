"""Client QA portal: a client signs in, sees every build and every test (LambdaTest is the source of truth), imports
builds from Bitrise, and connects its own Claude to our MCP server to run the same real-iPhone tests our QA agent runs.

Web:  /qa (sign in or dashboard), /qa/join?t=INVITE (one-click sign-in), /qa/api/state, /qa/run/<id>
MCP:  qa_overview, qa_playbook, qa_bitrise_import, qa_start, qa_look, qa_act, qa_note, qa_finish
      Auth for MCP: the per-user key in the connector URL (https://.../mcp?key=KEY) or 'Authorization: Bearer KEY'.

Accounts live in QA_PORTAL_FILE (default /etc/usersim/qa_portal.json, never in the repo):
  {"secret": "...", "users": {"email": {"client": "reframe", "pw": "pbkdf2$salt$hash", "key": "...", "invite": "..."}},
   "clients": {"reframe": {"match": "reframe", "bitrise_token": "", "playbook_gcs": "gs://.../playbook.md"}}}
Runs are written under QA_RUNS_DIR (default /opt/usersim/qa_runs) and copied to the client's bucket folder.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import io
import json
import os
import secrets
import subprocess
import threading
import time
from typing import Any

import requests
from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

try:  # module level: FastMCP resolves the tools' string annotations from these globals
    from mcp.server.fastmcp import Context, Image
except Exception:  # noqa: BLE001
    Context = Image = Any  # type: ignore[misc,assignment]

PORTAL_FILE = os.environ.get("QA_PORTAL_FILE", "/etc/usersim/qa_portal.json")
RUNS_DIR = os.environ.get("QA_RUNS_DIR", "/opt/usersim/qa_runs")
GCS_CLIENTS = "gs://usersim-bakeoff-347838016394/usersim_sim/client_qa"
LT_APPS = "https://manual-api.lambdatest.com/app/data?type=ios&level=user"
LT_SESSIONS = "https://mobile-api.lambdatest.com/mobile-automation/api/v1/sessions"
LT_UPLOAD = "https://manual-api.lambdatest.com/app/upload/realDevice"
BITRISE = "https://api.bitrise.io/v0.1"
_LOCK = threading.Lock()
_SESS: dict[str, dict[str, Any]] = {}  # qa session id -> live device session


# ---------- accounts ----------
def _load() -> dict[str, Any]:
    try:
        return json.load(open(PORTAL_FILE))
    except Exception:  # noqa: BLE001
        return {"secret": "", "users": {}, "clients": {}}


def _save(d: dict[str, Any]) -> None:
    tmp = PORTAL_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, PORTAL_FILE)


def hash_pw(pw: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(8)
    return f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 200_000).hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _k, salt, _h = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_pw(pw, salt), stored)


def add_user(email: str, client: str, pw: str | None = None) -> dict[str, str]:
    """Create or refresh an account. Returns the one-click invite link token, the MCP key and the password (if set)."""
    d = _load()
    if not d.get("secret"):
        d["secret"] = secrets.token_hex(16)
    u = d.setdefault("users", {}).setdefault(email.lower(), {})
    u.update(client=client, key=u.get("key") or secrets.token_urlsafe(24), invite=secrets.token_urlsafe(18))
    if pw:
        u["pw"] = hash_pw(pw)
    d.setdefault("clients", {}).setdefault(client, {"match": client, "bitrise_token": ""})
    _save(d)
    return {"invite": u["invite"], "key": u["key"]}


def client_for_email(email: str) -> str:
    """The client an address may sign up for: its domain is listed in that client's "domains"."""
    known = _load().get("users", {}).get(email.lower())
    if known:  # an account that already exists can always get a sign-in link
        return known.get("client", "")
    dom = email.lower().rsplit("@", 1)[-1]
    for name, c in _load().get("clients", {}).items():
        if dom in [x.lower() for x in c.get("domains", [])]:
            return name
    return ""


def email_link(email: str, link: str) -> None:
    import smtplib
    from email.message import EmailMessage
    user, pw = os.environ.get("GMAIL_USER", ""), os.environ.get("GMAIL_APP_PASSWORD", "")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = f"Atelier QA <{user}>", email, "Your Atelier QA sign-in link"
    m.set_content(f"Click to sign in to Atelier QA:\n\n{link}\n\nThe link signs you in on this device. "
                  "If you did not ask for it, ignore this email.")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, pw)
        smtp.send_message(m)


def _cookie(email: str, secret: str) -> str:
    sig = hmac.new(secret.encode(), email.encode(), hashlib.sha256).hexdigest()[:32]
    return email.encode().hex() + "." + sig


def _user_from_cookie(c: str | None) -> tuple[str, dict[str, Any]] | None:
    if not c or "." not in c:
        return None
    d = _load()
    b, sig = c.rsplit(".", 1)
    try:
        email = bytes.fromhex(b).decode()
    except Exception:  # noqa: BLE001
        return None
    if not d.get("secret") or not hmac.compare_digest(_cookie(email, d["secret"]), c):
        return None
    u = d["users"].get(email)
    return (email, u) if u else None


def user_from_key(key: str) -> tuple[str, dict[str, Any]] | None:
    if not key:
        return None
    for email, u in _load().get("users", {}).items():
        if u.get("key") and hmac.compare_digest(u["key"], key):
            return email, u
    return None


def _client_cfg(client: str) -> dict[str, Any]:
    return _load().get("clients", {}).get(client, {"match": client})


# ---------- LambdaTest + Bitrise ----------
def _lt_auth() -> tuple[str, str]:
    from mvp.device.ios_lambdatest import creds
    return creds()


def lt_builds(match: str) -> list[dict[str, Any]]:
    r = requests.get(LT_APPS, auth=_lt_auth(), timeout=30)
    r.raise_for_status()
    out = []
    for a in r.json().get("data") or []:
        if match.lower() in (a.get("name", "") + a.get("bundleId", "")).lower():
            out.append({"app_url": "lt://" + a["app_id"], "name": a.get("name"), "version": a.get("version"),
                        "build": a.get("build_number"), "uploaded": a.get("updated_at")})
    return sorted(out, key=lambda x: x.get("uploaded") or "", reverse=True)


def lt_tests(match: str, limit: int = 100) -> list[dict[str, Any]]:
    r = requests.get(LT_SESSIONS, params={"limit": limit}, auth=_lt_auth(), timeout=30)
    r.raise_for_status()
    out = []
    for s in r.json().get("data") or []:
        if match.lower() not in ((s.get("build_name") or "") + " " + (s.get("name") or "")).lower():
            continue
        out.append({"name": s.get("name"), "build": s.get("build_name"), "status": s.get("status_ind"),
                    "device": f"{s.get('device')} iOS {s.get('version')}", "started": s.get("start_timestamp") or s.get("create_timestamp"),
                    "seconds": s.get("duration"), "video": s.get("video_url"), "session_id": s.get("session_id")})
    return out


def bitrise_builds(token: str, limit: int = 10) -> list[dict[str, Any]]:
    h = {"Authorization": token}
    apps = requests.get(f"{BITRISE}/apps", headers=h, timeout=30).json().get("data") or []
    out = []
    for app in apps:
        bs = requests.get(f"{BITRISE}/apps/{app['slug']}/builds", params={"limit": limit}, headers=h, timeout=30).json()
        for b in bs.get("data") or []:
            out.append({"app": app.get("title"), "app_slug": app["slug"], "build_slug": b["slug"],
                        "number": b.get("build_number"), "branch": b.get("branch"), "status": b.get("status_text"),
                        "finished": b.get("finished_at"), "message": (b.get("commit_message") or "")[:80]})
    return sorted(out, key=lambda x: x.get("finished") or "", reverse=True)[:limit * 2]


def bitrise_import(token: str, app_slug: str, build_slug: str, name_prefix: str) -> dict[str, Any]:
    """Download the build's .ipa artifact from Bitrise and upload it to LambdaTest. Returns the lt:// app URL."""
    h = {"Authorization": token}
    arts = requests.get(f"{BITRISE}/apps/{app_slug}/builds/{build_slug}/artifacts", headers=h, timeout=30).json().get("data") or []
    ipa = next((a for a in arts if (a.get("title") or "").lower().endswith(".ipa")), None)
    if not ipa:
        return {"error": "this Bitrise build has no .ipa artifact"}
    a = requests.get(f"{BITRISE}/apps/{app_slug}/builds/{build_slug}/artifacts/{ipa['slug']}", headers=h, timeout=30).json()["data"]
    os.makedirs(f"{RUNS_DIR}/_builds", exist_ok=True)
    path = f"{RUNS_DIR}/_builds/{build_slug}.ipa"
    with requests.get(a["expiring_download_url"], stream=True, timeout=900) as r, open(path, "wb") as f:
        r.raise_for_status()
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    info = ipa_info(path)
    with open(path, "rb") as f:
        up = requests.post(LT_UPLOAD, auth=_lt_auth(), files={"appFile": f},
                           data={"name": f"{name_prefix}-{info['build']}.ipa"}, timeout=900)
    os.unlink(path)
    up.raise_for_status()
    return {**info, "app_url": up.json()["app_url"]}


def ipa_info(path: str) -> dict[str, Any]:
    import plistlib
    import zipfile
    z = zipfile.ZipFile(path)
    name = next(n for n in z.namelist() if n.count("/") == 2 and n.endswith(".app/Info.plist"))
    d = plistlib.loads(z.read(name))
    return {"bundle": d.get("CFBundleIdentifier"), "version": d.get("CFBundleShortVersionString"), "build": d.get("CFBundleVersion")}


# ---------- runs ----------
def portal_runs(client: str) -> list[dict[str, Any]]:
    out = []
    base = f"{RUNS_DIR}/{client}"
    for rid in sorted(os.listdir(base), reverse=True) if os.path.isdir(base) else []:
        try:
            m = json.load(open(f"{base}/{rid}/session.json"))
        except Exception:  # noqa: BLE001
            continue
        out.append({"id": rid, **{k: m.get(k) for k in ("name", "app", "build", "device", "started_utc", "seconds",
                                                        "video_url", "by", "status", "counts")}})
    return out


def _sync_run(client: str, rid: str) -> None:
    subprocess.Popen(["gsutil", "-q", "-m", "rsync", "-r", f"{RUNS_DIR}/{client}/{rid}",
                      f"{GCS_CLIENTS}/{client}/portal_runs/{rid}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _jpeg(png: bytes, width: int = 500) -> bytes:
    from PIL import Image as PImage
    im = PImage.open(io.BytesIO(png))
    if im.width > width:
        im = im.resize((width, int(im.height * width / im.width)))
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=72)
    return b.getvalue()


def _look(s: dict[str, Any], tag: str) -> tuple[dict[str, Any], bytes]:
    o = s["dev"].observe()
    s["n"] += 1
    shot = f"shots/{s['n']:03d}_{tag[:24]}.jpg"
    jpg = _jpeg(o["screenshot_png"], 600)
    open(f"{s['out']}/{shot}", "wb").write(jpg)
    s["last"] = shot
    els = [{k: e[k] for k in ("type", "label", "x", "y")} for e in o["elements"]
           if not any(n in e["label"] for n in ("scroll bar", "Screen Recording", "Key '"))]
    _log(s, {"kind": "look", "shot": shot})
    return {"qa_session": s["id"], "screen": o["size"], "shot": shot, "elements": els[:90]}, jpg


def _log(s: dict[str, Any], rec: dict[str, Any]) -> None:
    rec["t"] = round(time.time() - s["t0"], 1)
    with open(f"{s['out']}/log.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


def start_session(email: str, client: str, app: str, device: str, os_version: str, name: str, network: str) -> dict[str, Any]:
    from mvp.device.ios_lambdatest import LTDevice
    os.environ.setdefault("LT_ENV", "/root/.usersim/lambdatest.env")
    rid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)
    out = f"{RUNS_DIR}/{client}/{rid}"
    os.makedirs(f"{out}/shots", exist_ok=True)
    t0 = time.time()
    build = next((b["build"] for b in lt_builds(_client_cfg(client).get("match", client)) if b["app_url"] == app), "")
    dev, err = None, ""
    while time.time() - t0 < 240:  # one device slot on the plan: wait for it
        try:
            dev = LTDevice(app, device, os_version, name=name or f"{client} portal test", build=f"{client}-{build or 'app'}-portal",
                           network=network)
            break
        except Exception as e:  # noqa: BLE001
            err = repr(e)[:200]
            time.sleep(15)
    if dev is None:
        return {"error": f"no LambdaTest device became free within 4 minutes ({err}). Try again shortly."}
    meta = {"id": rid, "name": name, "app": app, "build": build, "device": f"{device} iOS {os_version}", "by": email,
            "lt_session": dev.session_id, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
            "connect_s": round(time.time() - t0, 1), "status": "running"}
    json.dump(meta, open(f"{out}/session.json", "w"), indent=1)
    s = {"id": rid, "dev": dev, "out": out, "t0": t0, "n": 0, "last": None, "meta": meta, "client": client, "email": email}
    _SESS[rid] = s
    return s


def finish_session(s: dict[str, Any], summary: str) -> dict[str, Any]:
    from mvp.device.ios_lambdatest import session_info
    sid = s["dev"].session_id
    try:
        s["dev"].quit()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(6)
    info = session_info(sid).get("data") or {}
    notes = [json.loads(line) for line in open(f"{s['out']}/log.jsonl") if '"kind": "note"' in line]
    counts: dict[str, int] = {}
    for n in notes:
        counts[n.get("status", "?")] = counts.get(n.get("status", "?"), 0) + 1
    s["meta"].update(status="finished", seconds=round(time.time() - s["t0"]), video_url=info.get("video_url"),
                     summary=summary, counts=counts)
    json.dump(s["meta"], open(f"{s['out']}/session.json", "w"), indent=1)
    _SESS.pop(s["id"], None)
    _sync_run(s["client"], s["id"])
    return {**s["meta"], "notes": len(notes)}


# ---------- MCP tools ----------
def _caller(ctx: Any) -> tuple[str, dict[str, Any]] | None:
    try:
        req = ctx.request_context.request
        key = req.query_params.get("key") or ""
        auth = req.headers.get("authorization", "")
        if not key and auth.startswith("Bearer "):
            key = auth[7:].strip()
        return user_from_key(key)
    except Exception:  # noqa: BLE001
        return None


NEED_KEY = json.dumps({"error": "QA tools need your personal connector URL from https://atelier-sim.com/qa (it carries your key)."})


def register_tools(mcp: Any) -> None:
    def _sess(ctx: Any, qa_session: str) -> tuple[dict[str, Any] | None, str]:
        who = _caller(ctx)
        s = _SESS.get(qa_session)
        if not who:
            return None, NEED_KEY
        if not s or s["client"] != who[1]["client"]:
            return None, json.dumps({"error": "no live QA session with that id (finished, or idle >10 min)"})
        return s, ""

    @mcp.tool(structured_output=False)
    async def qa_overview(ctx: Context) -> str:
        """Client QA: every build on the device cloud, the tests running now and all past tests, plus portal runs.
        Call this first."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        cfg = _client_cfg(who[1]["client"])
        m = cfg.get("match", who[1]["client"])
        builds, tests = await asyncio.gather(asyncio.to_thread(lt_builds, m), asyncio.to_thread(lt_tests, m))
        bit = []
        if cfg.get("bitrise_token"):
            try:
                bit = await asyncio.to_thread(bitrise_builds, cfg["bitrise_token"], 8)
            except Exception as e:  # noqa: BLE001
                bit = [{"error": repr(e)[:120]}]
        return json.dumps({"dashboard": "https://atelier-sim.com/qa", "builds_on_device_cloud": builds[:15],
                           "bitrise_builds": bit, "running": [t for t in tests if t["status"] == "running"],
                           "past_tests": tests[:40], "portal_runs": portal_runs(who[1]["client"])[:20],
                           "next": "qa_playbook for how to test, then qa_start with a build's app_url"}, indent=1)

    @mcp.tool(structured_output=False)
    async def qa_playbook(ctx: Context) -> str:
        """The QA procedure our QA agent follows for this client (what the team checks, how to drive the phone,
        how to report). Read it before qa_start."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        c = who[1]["client"]
        try:
            return subprocess.run(["gsutil", "cat", f"{GCS_CLIENTS}/{c}/playbook.md"], capture_output=True, text=True,
                                  timeout=30).stdout or "(no playbook yet)"
        except Exception as e:  # noqa: BLE001
            return f"playbook unavailable: {e!r}"

    @mcp.tool(structured_output=False)
    async def qa_bitrise_import(ctx: Context, build_number: str = "", build_slug: str = "") -> str:
        """Bring a Bitrise build onto the device cloud: downloads its .ipa from Bitrise and uploads it to LambdaTest.
        Give the Bitrise build number (or slug) from qa_overview. Returns the app_url for qa_start."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        cfg = _client_cfg(who[1]["client"])
        if not cfg.get("bitrise_token"):
            return json.dumps({"error": "no Bitrise token saved yet: add one on https://atelier-sim.com/qa"})
        bs = await asyncio.to_thread(bitrise_builds, cfg["bitrise_token"], 20)
        b = next((x for x in bs if str(x.get("number")) == str(build_number) or x.get("build_slug") == build_slug), None)
        if not b:
            return json.dumps({"error": "build not found in recent Bitrise builds"})
        res = await asyncio.to_thread(bitrise_import, cfg["bitrise_token"], b["app_slug"], b["build_slug"],
                                      who[1]["client"].capitalize())
        return json.dumps(res)

    @mcp.tool(structured_output=False)
    async def qa_start(ctx: Context, app_url: str, test_name: str, device: str = "iPhone 15", ios: str = "17",
                       network: str = "") -> list[Any] | str:
        """Start a real iPhone on LambdaTest with this build installed (app_url 'lt://APP...' from qa_overview).
        network: optional LambdaTest profile, e.g. '4g-lte-poor'. Takes ~2 min. Returns the first screenshot and the
        visible elements (label, centre x,y in points). The session is recorded; finish with qa_finish."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        s = await asyncio.to_thread(start_session, who[0], who[1]["client"], app_url, device, ios, test_name, network)
        if "error" in s:
            return json.dumps(s)
        meta, jpg = await asyncio.to_thread(_look, s, "start")
        return [json.dumps(meta), Image(data=jpg, format="jpeg")]

    @mcp.tool(structured_output=False)
    async def qa_look(ctx: Context, qa_session: str) -> list[Any] | str:
        """Screenshot and visible elements of the phone now."""
        s, err = _sess(ctx, qa_session)
        if not s:
            return err
        meta, jpg = await asyncio.to_thread(_look, s, "look")
        return [json.dumps(meta), Image(data=jpg, format="jpeg")]

    @mcp.tool(structured_output=False)
    async def qa_act(ctx: Context, qa_session: str, action: dict[str, Any], settle_s: float = 1.5) -> list[Any] | str:
        """One action on the phone, then a fresh screenshot. x,y are in POINTS, the same units as the elements list and
        'screen' (not screenshot pixels: the screenshot is scaled). action is one of:
        {"action":"tap","x":X,"y":Y} | {"action":"tap_label","label":"Text"} | {"action":"type","text":"..."} (types into
        the focused field: tap the field first) | {"action":"swipe","direction":"up|down|left|right"} |
        {"action":"long_press","x":X,"y":Y,"duration":1.5} | {"action":"multi_tap","x":X,"y":Y,"n":3,"hold":1.5} |
        {"action":"back"} | {"action":"wait","s":2}. Typed text is never logged."""
        s, err = _sess(ctx, qa_session)
        if not s:
            return err

        def run() -> tuple[dict[str, Any], bytes]:
            a = dict(action)
            try:
                res = (s["dev"].d.back() or "ok") if a.get("action") == "back" else s["dev"].act(a)
            except Exception as e:  # noqa: BLE001
                res = f"error: {type(e).__name__}"
            _log(s, {"kind": "act", "action": {k: v for k, v in a.items() if k != "text"}, "result": res, "on": s["last"]})
            time.sleep(max(0.0, min(float(settle_s), 10.0)))
            meta, jpg = _look(s, str(a.get("action", "act")))
            return {**meta, "result": res}, jpg

        meta, jpg = await asyncio.to_thread(run)
        return [json.dumps(meta), Image(data=jpg, format="jpeg")]

    @mcp.tool(structured_output=False)
    async def qa_note(ctx: Context, qa_session: str, item: str, status: str, what_happened: str, expected: str = "") -> str:
        """Record a finding on the current screenshot. status: pass | fail | blocked | confusing. Use one note per
        checklist item, and one per visual-consistency problem."""
        s, err = _sess(ctx, qa_session)
        if not s:
            return err
        _log(s, {"kind": "note", "item": item, "status": status, "what": what_happened, "expected": expected, "shot": s["last"]})
        return json.dumps({"noted": item, "status": status, "shot": s["last"]})

    @mcp.tool(structured_output=False)
    async def qa_finish(ctx: Context, qa_session: str, summary: str) -> str:
        """End the session: frees the phone, saves the run (notes, screenshots, LambdaTest video) to the dashboard."""
        s, err = _sess(ctx, qa_session)
        if not s:
            return err
        res = await asyncio.to_thread(finish_session, s, summary)
        res["report"] = f"https://atelier-sim.com/qa/run/{s['id']}"
        return json.dumps(res)


# ---------- web ----------
CSS = """:root{--bg:#fff;--fg:#16181d;--mute:#667085;--line:#e4e7ec;--acc:#2f5bea;--ok:#12805c;--bad:#c0362c}
@media (prefers-color-scheme:dark){:root{--bg:#111318;--fg:#e8eaf0;--mute:#98a2b3;--line:#2a2f3a;--acc:#7c9cff;--ok:#3ccf91;--bad:#ff7a6e}}
body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0 auto;max-width:980px;padding:24px 16px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:28px 0 8px}small,.m{color:var(--mute)}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.box{border:1px solid var(--line);border-radius:10px;padding:14px;margin:12px 0}code{word-break:break-all;font-size:12px}
input{font:inherit;padding:8px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);width:100%;box-sizing:border-box;margin:4px 0}
button{font:inherit;padding:8px 14px;border:0;border-radius:8px;background:var(--acc);color:#fff;cursor:pointer}
a{color:var(--acc)}.pass{color:var(--ok)}.fail,.error{color:var(--bad)}.wrap{overflow-x:auto}img{max-width:220px;border-radius:8px}"""


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>{body}</body></html>")


LOGIN = """<h1>Atelier QA</h1><p class=m>Sign in to see your builds and tests.</p>
<form class=box method=post action=/qa/login style='max-width:360px'><input name=email type=email placeholder=Email required>
<input name=password type=password placeholder=Password required><button>Sign in</button></form>
<form class=box method=post action=/qa/email style='max-width:360px'><b>New here, or no password?</b><p class=m>Enter your work email and we'll send you a sign-in link.</p>
<input name=email type=email placeholder=you@company.com required><button>Email me a link</button></form>{err}"""

DASH = """<h1>Atelier QA <small>· {client}</small></h1><p class=m>{email} · <a href=/qa/logout>sign out</a></p>
<div class=box><b>Test from your own Claude</b> (one step): in Claude open <i>Settings → Connectors → Add custom connector</i>,
name it <i>Atelier QA</i> and paste this URL:<br><code id=u>{mcp}</code> <button onclick="navigator.clipboard.writeText(document.getElementById('u').textContent);this.textContent='Copied'">Copy</button>
<p class=m>Then ask Claude: <i>"Use Atelier QA: read the playbook and test build 4267 on an iPhone."</i> It runs the same real-device tests
our QA agent runs, and every run appears below. Keep this URL private: it is your key.</p></div>
<div class=box><b>Bitrise</b> <span class=m>{bitrise_state}</span>
<form method=post action=/qa/bitrise style='display:flex;gap:8px;margin-top:6px'><input name=token type=password placeholder='Bitrise personal access token'><button>Save</button></form></div>
<h2>Running now</h2><div id=running class=m>Loading…</div>
<h2>Builds on the device cloud</h2><div id=builds class=m>Loading…</div>
<h2>Bitrise builds</h2><div id=bitrise class=m>Loading…</div>
<h2>Test runs with findings</h2><div id=runs class=m>Loading…</div>
<h2>All device tests</h2><div id=tests class=m>Loading…</div>
<script>
const e=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const t=(rows,cols)=>rows.length?'<div class=wrap><table><tr>'+cols.map(c=>'<th>'+c[0]+'</th>').join('')+'</tr>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+c[1](r)+'</td>').join('')+'</tr>').join('')+'</table></div>':'<span class=m>None.</span>';
fetch('/qa/api/state').then(r=>r.json()).then(d=>{
 if(d.error){document.getElementById('builds').textContent=d.error;return}
 document.getElementById('running').innerHTML=t(d.running,[['Test',r=>e(r.name)],['Build',r=>e(r.build)],['Device',r=>e(r.device)],['Started',r=>e(r.started)]]);
 document.getElementById('builds').innerHTML=t(d.builds,[['Build',r=>e(r.build)],['Version',r=>e(r.version)],['Uploaded',r=>e((r.uploaded||'').slice(0,16))],['App URL',r=>'<code>'+e(r.app_url)+'</code>']]);
 document.getElementById('bitrise').innerHTML=d.bitrise_error?e(d.bitrise_error):t(d.bitrise,[['#',r=>e(r.number)],['App',r=>e(r.app)],['Branch',r=>e(r.branch)],['Status',r=>e(r.status)],['Finished',r=>e((r.finished||'').slice(0,16))]]);
 document.getElementById('runs').innerHTML=t(d.runs,[['Run',r=>'<a href="/qa/run/'+e(r.id)+'">'+e(r.name||r.id)+'</a>'],['Build',r=>e(r.build)],['By',r=>e(r.by)],['Status',r=>e(r.status)],['Findings',r=>e(Object.entries(r.counts||{}).map(x=>x.join(' ')).join(', '))],['Video',r=>r.video_url?'<a href="'+e(r.video_url)+'">video</a>':'']]);
 document.getElementById('tests').innerHTML=t(d.tests,[['Test',r=>e(r.name)],['Build',r=>e(r.build)],['Status',r=>'<span class="'+e(r.status)+'">'+e(r.status)+'</span>'],['Device',r=>e(r.device)],['Started',r=>e((r.started||'').slice(0,16))],['Video',r=>r.video?'<a href="'+e(r.video)+'">video</a>':'']]);
});
</script>"""


def make_router() -> Any:
    r = APIRouter()

    def me(req: Request) -> tuple[str, dict[str, Any]] | None:
        return _user_from_cookie(req.cookies.get("qa"))

    def signed_in(email: str) -> RedirectResponse:
        resp = RedirectResponse("/qa", status_code=303)
        resp.set_cookie("qa", _cookie(email, _load()["secret"]), max_age=60 * 86400, httponly=True, secure=True, samesite="lax")
        return resp

    @r.get("/qa", response_class=HTMLResponse)
    def qa(req: Request) -> Any:
        u = me(req)
        if not u:
            return HTMLResponse(_page("Atelier QA", LOGIN.replace("{err}", "")))
        email, info = u
        cfg = _client_cfg(info["client"])
        host = req.headers.get("host", "atelier-sim.com")
        body = DASH
        for k, v in {"{client}": html.escape(info["client"]), "{email}": html.escape(email),
                     "{mcp}": html.escape(f"https://{host}/mcp?key={info['key']}"),
                     "{bitrise_state}": "connected" if cfg.get("bitrise_token") else "not connected: paste a token to list and import builds"}.items():
            body = body.replace(k, v)
        return HTMLResponse(_page("Atelier QA", body))

    @r.get("/qa/join")
    def join(t: str = "") -> Any:
        for email, u in _load().get("users", {}).items():
            if t and u.get("invite") and hmac.compare_digest(u["invite"], t):
                return signed_in(email)
        return HTMLResponse(_page("Atelier QA", LOGIN.replace("{err}", "<p class=fail>That link is not valid. Sign in instead.</p>")))

    @r.post("/qa/login")
    def login(email: str = Form(...), password: str = Form(...)) -> Any:
        u = _load().get("users", {}).get(email.lower().strip())
        if u and u.get("pw") and check_pw(password, u["pw"]):
            return signed_in(email.lower().strip())
        return HTMLResponse(_page("Atelier QA", LOGIN.replace("{err}", "<p class=fail>Wrong email or password.</p>")), status_code=401)

    @r.post("/qa/email")
    def email_signin(req: Request, email: str = Form(...)) -> Any:
        email = email.lower().strip()
        client = client_for_email(email)
        sent = "<p class=pass>If that address can use Atelier QA, a sign-in link is on its way. Check your inbox.</p>"
        if client:
            with _LOCK:
                u = _load().get("users", {}).get(email)
                tok = add_user(email, (u or {}).get("client") or client)["invite"]
            host = req.headers.get("host", "atelier-sim.com")
            try:
                email_link(email, f"https://{host}/qa/join?t={tok}")
            except Exception as e:  # noqa: BLE001
                return HTMLResponse(_page("Atelier QA", LOGIN.replace("{err}", f"<p class=fail>Could not send the email ({type(e).__name__}). Try again in a minute.</p>")), status_code=502)
        return HTMLResponse(_page("Atelier QA", LOGIN.replace("{err}", sent)))

    @r.get("/qa/logout")
    def logout() -> Any:
        resp = RedirectResponse("/qa", status_code=303)
        resp.delete_cookie("qa")
        return resp

    @r.post("/qa/bitrise")
    def bitrise(req: Request, token: str = Form("")) -> Any:
        u = me(req)
        if not u:
            return RedirectResponse("/qa", status_code=303)
        with _LOCK:
            d = _load()
            d.setdefault("clients", {}).setdefault(u[1]["client"], {"match": u[1]["client"]})["bitrise_token"] = token.strip()
            _save(d)
        return RedirectResponse("/qa", status_code=303)

    @r.get("/qa/api/state")
    def state(req: Request) -> Any:
        u = me(req)
        if not u:
            return JSONResponse({"error": "sign in"}, status_code=401)
        c = u[1]["client"]
        cfg = _client_cfg(c)
        m = cfg.get("match", c)
        out: dict[str, Any] = {"runs": portal_runs(c), "bitrise": []}
        try:
            out["builds"] = lt_builds(m)
            out["tests"] = lt_tests(m)
        except Exception as e:  # noqa: BLE001
            out.update(builds=[], tests=[], error=f"device cloud unavailable: {e!r}"[:200])
        out["running"] = [t for t in out.get("tests", []) if t["status"] == "running"]
        if cfg.get("bitrise_token"):
            try:
                out["bitrise"] = bitrise_builds(cfg["bitrise_token"], 8)
            except Exception as e:  # noqa: BLE001
                out["bitrise_error"] = f"Bitrise error: {e!r}"[:200]
        else:
            out["bitrise_error"] = "Not connected."
        return JSONResponse(out)

    @r.get("/qa/run/{rid}", response_class=HTMLResponse)
    def run(req: Request, rid: str) -> Any:
        u = me(req)
        base = f"{RUNS_DIR}/{u[1]['client']}/{rid}" if u else ""
        if not u or "/" in rid or ".." in rid or not os.path.isdir(base):
            return RedirectResponse("/qa", status_code=303)
        m = json.load(open(f"{base}/session.json"))
        notes = [json.loads(line) for line in open(f"{base}/log.jsonl") if '"kind": "note"' in line] if os.path.exists(f"{base}/log.jsonl") else []
        rows = "".join(f"<tr><td>{html.escape(n.get('item',''))}</td><td class='{html.escape(n.get('status',''))}'>{html.escape(n.get('status',''))}</td>"
                       f"<td>{html.escape(n.get('what',''))}<br><small>{html.escape(n.get('expected',''))}</small></td>"
                       f"<td>{'<img src=/qa/run/'+rid+'/'+html.escape(n['shot'])+'>' if n.get('shot') else ''}</td></tr>" for n in notes)
        vid = f"<a href='{html.escape(m['video_url'])}'>LambdaTest video</a>" if m.get("video_url") else "video pending"
        body = (f"<p><a href=/qa>← dashboard</a></p><h1>{html.escape(m.get('name') or rid)}</h1><p class=m>Build {html.escape(str(m.get('build')))} · "
                f"{html.escape(m.get('device',''))} · {html.escape(m.get('started_utc',''))} · by {html.escape(m.get('by',''))} · {vid}</p>"
                f"<p>{html.escape(m.get('summary') or '')}</p><div class=wrap><table><tr><th>Item</th><th>Result</th><th>What happened / expected</th><th>Screen</th></tr>{rows}</table></div>")
        return HTMLResponse(_page("QA run", body))

    @r.get("/qa/run/{rid}/shots/{name}")
    def shot(req: Request, rid: str, name: str) -> Any:
        u = me(req)
        p = f"{RUNS_DIR}/{u[1]['client']}/{rid}/shots/{name}" if u else ""
        if not u or ".." in rid + name or "/" in rid + name or not os.path.exists(p):
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(p)

    return r


if __name__ == "__main__":  # admin: python -m mvp.qa_portal add EMAIL CLIENT [PASSWORD]
    import sys
    if sys.argv[1:2] == ["add"]:
        print(json.dumps(add_user(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)))
