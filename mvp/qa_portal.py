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

import re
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
    # keep an existing sign-in link valid: a second "email me a link" must not break the first email's link
    u.update(client=client, key=u.get("key") or secrets.token_urlsafe(24), invite=u.get("invite") or secrets.token_urlsafe(18))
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
    """An account's own key, or a token whose sha256 is listed on the account (`key_sha256`): e.g. the credential a cloud
    environment's network proxy injects for this host, so agents there need no key of their own. Only hashes are stored."""
    if not key:
        return None
    h = hashlib.sha256(key.encode()).hexdigest()
    for email, u in _load().get("users", {}).items():
        if u.get("key") and hmac.compare_digest(u["key"], key):
            return email, u
        if any(hmac.compare_digest(h, x) for x in u.get("key_sha256", [])):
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
                        "build": a.get("build_number"), "uploaded": a.get("updated_at"), "bundle": a.get("bundleId"),
                        "shared": bool(a.get("shared"))})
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
                           data={"name": f"{name_prefix}-{info['build']}.ipa", "visibility": "team"}, timeout=900)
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


_IMPORTS: dict[str, dict[str, Any]] = {}  # client -> {link: status}


def _ipa_url(page_url: str) -> str:
    """The signed .ipa download link on a Bitrise public install page (needs a real browser: plain GETs get 404)."""
    import glob
    from playwright.sync_api import sync_playwright
    exes = sorted(glob.glob("/root/.cache/ms-playwright/chromium-*/chrome-linux64/chrome"))
    with sync_playwright() as p:
        b = p.chromium.launch(**({"executable_path": exes[-1]} if exes else {}))
        try:
            pg = b.new_page()
            pg.goto(page_url, wait_until="networkidle", timeout=90000)
            pg.wait_for_timeout(1500)
            hrefs = pg.eval_on_selector_all("a", "els => els.map(a => a.href)")
        finally:
            b.close()
    return next((h for h in hrefs if ".ipa" in h.lower().split("?")[0]), "") or next(
        (h for h in hrefs if "bitrise-build-storage" in h), "")


def import_install_link(client: str, page_url: str) -> dict[str, Any]:
    """Bitrise install link (the one posted for each build) -> .ipa -> LambdaTest. Skips a build already there."""
    st = _IMPORTS.setdefault(client, {})
    st[page_url] = {"status": "importing", "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "link": page_url}
    try:
        link = _ipa_url(page_url)
        if not link:
            raise RuntimeError("no .ipa download on that Bitrise page (link expired, or not an iOS build)")
        os.makedirs(f"{RUNS_DIR}/_builds", exist_ok=True)
        path = f"{RUNS_DIR}/_builds/{secrets.token_hex(4)}.ipa"
        with requests.get(link, stream=True, timeout=900) as r, open(path, "wb") as f:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        info = ipa_info(path)
        have = next((b for b in lt_builds(_client_cfg(client).get("match", client)) if str(b["build"]) == str(info["build"]) and b.get("shared")), None)
        if have:
            os.unlink(path)
            res = {**info, "app_url": have["app_url"], "status": "ready", "note": "already on the device cloud"}
        else:
            with open(path, "rb") as f:
                up = requests.post(LT_UPLOAD, auth=_lt_auth(), files={"appFile": f},
                                   data={"name": f"{client.capitalize()}-{info['build']}.ipa", "visibility": "team"}, timeout=900)
            os.unlink(path)
            up.raise_for_status()
            res = {**info, "app_url": up.json()["app_url"], "status": "ready"}
    except Exception as e:  # noqa: BLE001
        res = {"status": "failed", "error": str(e)[:200]}
    st[page_url].update(res)
    return st[page_url]


_WARM: dict[str, dict[str, Any]] = {}  # client -> {"thread", "session", "app", "t"}: a phone started before it is asked for
DEFAULT_DEVICE, DEFAULT_OS = "iPhone 16", "18"
# "appium" (LambdaTest Real Device automation) or "applive" (the App Live website in a browser). Appium is tried first;
# our plan answers 403 "Real Mobile Automation not allowed on your current plan", and then App Live is used for an hour.
_BACKEND = {"name": "appium", "until": 0.0}


def phone_backend() -> str:
    if _BACKEND["name"] == "applive" and time.time() > _BACKEND["until"]:
        _BACKEND["name"] = "appium"
    return _BACKEND["name"]


def prewarm(email: str, client: str) -> None:
    """Start a phone with the newest build in the background, so qa_start finds it ready (connecting takes ~2 min)."""
    w = _WARM.get(client)
    if w and (w.get("session") or w["thread"].is_alive()):
        return
    if any(x["client"] == client for x in _SESS.values()):
        return
    if phone_backend() == "applive":  # the plan's one App Live phone is never held for a test nobody asked for
        return
    try:
        bs = lt_builds(_client_cfg(client).get("match", client))
        app = max(bs, key=lambda b: int(b["build"]) if str(b.get("build", "")).isdigit() else -1)["app_url"]
    except Exception:  # noqa: BLE001
        return
    w = {"app": app, "t": time.time(), "session": None}

    def run() -> None:
        s = start_session(email, client, app, DEFAULT_DEVICE, DEFAULT_OS, f"{client} test", "", register=False)
        if "error" not in s:
            w["session"] = s
            w["ready"] = time.time()
    w["thread"] = threading.Thread(target=run, daemon=True)
    _WARM[client] = w
    w["thread"].start()

    def reap() -> None:  # an unclaimed warm phone is released after 8 minutes
        time.sleep(600)
        if _WARM.get(client) is w and w.get("session"):
            _WARM.pop(client, None)
            try:
                w["session"]["dev"].quit()
            except Exception:  # noqa: BLE001
                pass
    threading.Thread(target=reap, daemon=True).start()


def release_warm(client: str) -> None:
    """Free the single device slot when the warm phone is not the one asked for."""
    w = _WARM.pop(client, None)
    if not w:
        return
    w["thread"].join(timeout=240)
    if w.get("session"):
        try:
            w["session"]["dev"].quit()
        except Exception:  # noqa: BLE001
            pass


def claim_warm(client: str, email: str, app: str, device: str, os_version: str, name: str) -> dict[str, Any] | None:
    w = _WARM.get(client)
    if not w or w["app"] != app or device != DEFAULT_DEVICE or os_version != DEFAULT_OS:
        return None
    w["thread"].join(timeout=240)
    s = w.get("session")
    _WARM.pop(client, None)
    if not s:
        return None
    s["meta"].update(name=name, by=email)
    json.dump(s["meta"], open(f"{s['out']}/session.json", "w"), indent=1)
    s["email"] = email
    _SESS[s["id"]] = s
    return s


# ---------- runs ----------
def portal_runs(client: str) -> list[dict[str, Any]]:
    out = []
    base = f"{RUNS_DIR}/{client}"
    for rid in sorted(os.listdir(base), reverse=True) if os.path.isdir(base) else []:
        try:
            m = json.load(open(f"{base}/{rid}/session.json"))
        except Exception:  # noqa: BLE001
            continue
        row = {"id": rid, **{k: m.get(k) for k in ("name", "app", "build", "device", "started_utc", "seconds",
                                                    "video_url", "by", "status", "counts", "ticket", "outcome", "share")}}
        if row["status"] == "running" and rid not in _SESS:
            row["status"] = "ended"  # never finished (connection lost, or the server restarted)
        out.append(row)
    return out


_STARTING: dict[str, dict[str, Any]] = {}  # start ticket -> {"email","client","thread","sid","error","t0","device"}
START_WAIT_S = 25  # a tool call returns within this; the phone keeps starting in the background


def _alive(x: dict[str, Any]) -> bool:
    """True when the session's phone still answers (LambdaTest drops idle or quit sessions)."""
    try:
        x["dev"].d.get_window_size()
        return True
    except Exception:  # noqa: BLE001
        return False


def begin_start(email: str, client: str, app: str, device: str, os_version: str, name: str, network: str,
                ticket: str) -> str:
    """Start a phone in the background and return a start ticket at once. One phone per test (person + test name): a
    retry of the same test returns the phone already starting or running, so retries never queue a second phone, while
    different tests can run side by side when the plan has more than one phone."""
    for k, st in _STARTING.items():
        if st["email"] == email and st.get("name") == name and not st.get("done"):
            return k
    for sid, x in list(_SESS.items()):
        if x.get("email") == email and (x.get("meta") or {}).get("name") == name:
            if _alive(x):
                return sid
            _SESS.pop(sid, None)
    k = "start-" + secrets.token_hex(4)
    st = {"email": email, "client": client, "name": name, "t0": time.time(), "device": f"{device} iOS {os_version}", "sid": "",
          "error": ""}

    def run() -> None:
        try:
            x = None if network else claim_warm(client, email, app, device, os_version, name)
            if x is None:
                release_warm(client)
                x = start_session(email, client, app, device, os_version, name, network)
            if "error" in x:
                st["error"] = x["error"]
                return
            if ticket:
                x["meta"]["ticket"] = ticket[:500]
                json.dump(x["meta"], open(f"{x['out']}/session.json", "w"), indent=1)
            x["seen"] = time.time()
            st["sid"] = x["id"]
        except Exception as e:  # noqa: BLE001
            st["error"] = f"could not start a phone: {e!r}"[:300]
        finally:
            st["done"] = True
    st["thread"] = threading.Thread(target=run, daemon=True)
    _STARTING[k] = st
    st["thread"].start()
    return k


def _lt_progress(st: dict[str, Any]) -> str:
    """What LambdaTest is doing with a phone that is starting, in words."""
    if phone_backend() == "applive":
        return "opening a real iPhone in LambdaTest App Live, installing the build and starting it (usually 1-3 min)"
    try:
        r = requests.get(LT_SESSIONS, params={"limit": 10}, auth=_lt_auth(), timeout=10)
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(st["t0"] - 5))
        mine = [x for x in r.json().get("data") or [] if (x.get("create_timestamp") or "") >= since
                and "portal" in (x.get("build_name") or "")]
        if not mine:
            return "asking LambdaTest for a phone"
        x = mine[-1]
        if x.get("start_timestamp"):
            return f"phone {x.get('device')} assigned; installing the app and opening it"
        return f"waiting for LambdaTest to assign a {x.get('device')} (their queue: usually 1-2 min)"
    except Exception:  # noqa: BLE001
        return "starting"


def resolve(qa_session: str, wait_s: float = START_WAIT_S) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """A live session for an id (a session id or a start ticket), waiting up to wait_s for a phone that is starting.
    Returns (session, None) or (None, status for the caller)."""
    sid = qa_session
    st = _STARTING.get(qa_session)
    if st:
        st["thread"].join(timeout=wait_s)
        if not st.get("done"):
            return None, {"qa_session": qa_session, "status": "starting", "device": st["device"],
                          "waited_s": round(time.time() - st["t0"]), "progress": _lt_progress(st),
                          "next": "tell the user what 'progress' says, then call qa_look again with this same qa_session"}
        if st["error"]:
            return None, {"qa_session": qa_session, "status": "failed", "error": st["error"]}
        sid = st["sid"]
    x = _SESS.get(sid)
    if not x:
        return None, {"qa_session": qa_session, "status": "ended",
                      "error": "this session has ended (finished, idle for 9 min, or the server restarted): start a new one"}
    x["seen"] = time.time()
    return x, None


def _reap_idle() -> None:
    """Finish phones nobody has touched for 9 minutes, so a dropped client never holds the one device or leaves a
    run 'running' forever (LambdaTest itself drops them at 10)."""
    while True:
        time.sleep(60)
        for sid, x in list(_SESS.items()):
            if time.time() - x.get("seen", x["t0"]) > 540:
                try:
                    finish_session(x, "Ended automatically after 9 minutes without activity.")
                except Exception:  # noqa: BLE001
                    _SESS.pop(sid, None)


threading.Thread(target=_reap_idle, daemon=True).start()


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


def mark_shot(out: str, shot: str, screen: dict[str, Any], box: list[float]) -> str:
    """Copy of a screenshot with the problem area boxed in red (box = x, y, width, height in screen points, as in the
    elements list). Returns the new file name, or '' when it cannot be drawn."""
    try:
        from PIL import Image as PImage, ImageDraw
        im = PImage.open(f"{out}/{shot}").convert("RGB")
        sx = im.width / float(screen.get("width") or im.width)
        x, y, w, h = [float(v) for v in box[:4]]
        pad = 6
        r = [max(0, x * sx - pad), max(0, y * sx - pad), min(im.width - 1, (x + w) * sx + pad), min(im.height - 1, (y + h) * sx + pad)]
        d = ImageDraw.Draw(im)
        for k in range(4):
            d.rectangle([r[0] - k, r[1] - k, r[2] + k, r[3] + k], outline=(220, 38, 38))
        name = shot[:-4] + f"_m{secrets.token_hex(2)}.jpg"
        im.save(f"{out}/{name}", "JPEG", quality=80)
        return name
    except Exception:  # noqa: BLE001
        return ""


def _look(s: dict[str, Any], tag: str) -> tuple[dict[str, Any], bytes]:
    o = s["dev"].observe()
    s["n"] += 1
    shot = f"shots/{s['n']:03d}_{tag[:24]}.jpg"
    jpg = _jpeg(o["screenshot_png"], 600)
    open(f"{s['out']}/{shot}", "wb").write(jpg)
    s["last"] = shot
    s["screen"] = o.get("size") or {}
    els = [{k: e[k] for k in ("type", "label", "x", "y")} for e in o["elements"]
           if not any(n in e["label"] for n in ("scroll bar", "Screen Recording", "Key '"))]
    _log(s, {"kind": "look", "shot": shot})
    return {"qa_session": s["id"], "screen": o["size"], "shot": shot, "elements": els[:90]}, jpg


def _log(s: dict[str, Any], rec: dict[str, Any]) -> None:
    rec["t"] = round(time.time() - s["t0"], 1)
    with open(f"{s['out']}/log.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


def _open_phone(app: str, binfo: dict[str, Any], device: str, os_version: str, name: str, build: str, network: str,
                t0: float) -> tuple[Any, str]:
    """A started phone (Appium, else App Live), or (None, the reason in plain words). Only a busy phone is waited for
    (up to 4 minutes): any other failure is reported at once."""
    from mvp.device.ios_applive import ALDevice, PhoneBusy
    from mvp.device.ios_lambdatest import LTDevice
    err = ""
    while time.time() - t0 < 240:
        if phone_backend() == "appium":
            try:
                return LTDevice(app, device, os_version, name=name, build=build, network=network), ""
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if "not allowed on your current plan" in msg:
                    _BACKEND.update(name="applive", until=time.time() + 3600)
                    continue
                err = f"LambdaTest: {msg[:240]}"
                if "unavailable" not in msg.lower() and "queue" not in msg.lower():
                    return None, err
                time.sleep(15)
                continue
        if binfo and not binfo.get("shared"):
            return None, (f"build {binfo.get('build') or app} is private to whoever uploaded it, so the App Live phone cannot "
                          "install it. Import it again with qa_import_build (its Bitrise install link): imports are now "
                          "shared with the device cloud's test login. Takes ~2 min.")
        try:
            return ALDevice(app, device, os_version, name=name, build=build, network=network), ""
        except PhoneBusy as e:
            err = f"{e}: waited 4 minutes. Try again shortly."
            time.sleep(20)
        except Exception as e:  # noqa: BLE001
            return None, f"could not start the App Live phone: {str(e)[:240]}"
    return None, err or "no phone became free within 4 minutes. Try again shortly."


def start_session(email: str, client: str, app: str, device: str, os_version: str, name: str, network: str,
                  register: bool = True) -> dict[str, Any]:
    os.environ.setdefault("LT_ENV", "/root/.usersim/lambdatest.env")
    rid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)
    out = f"{RUNS_DIR}/{client}/{rid}"
    os.makedirs(f"{out}/shots", exist_ok=True)
    t0 = time.time()
    binfo = next((b for b in lt_builds(_client_cfg(client).get("match", client)) if b["app_url"] == app), {})
    build, bundle = binfo.get("build") or "", binfo.get("bundle", "")
    if not build:  # app not matched in the build list (e.g. a fresh Bitrise import): take the build number from the test name
        mb = re.search(r"\((\d{3,6})\)|\b(\d{4,5})\b", name or "")
        build = (mb.group(1) or mb.group(2)) if mb else ""
    dev, err = _open_phone(app, binfo, device, os_version, name or f"{client} portal test",
                           f"{client}-{build or 'app'}-portal", network, t0)
    if dev is None:
        return {"error": err}
    meta = {"id": rid, "name": name, "app": app, "build": build, "bundle": bundle, "device": f"{device} iOS {os_version}", "by": email,
            "backend": getattr(dev, "backend", "appium"),
            "lt_session": dev.session_id, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
            "connect_s": round(time.time() - t0, 1), "status": "running"}
    json.dump(meta, open(f"{out}/session.json", "w"), indent=1)
    s = {"id": rid, "dev": dev, "out": out, "t0": t0, "n": 0, "last": None, "meta": meta, "client": client, "email": email}
    if register:
        _SESS[rid] = s
    return s


def finish_session(s: dict[str, Any], summary: str) -> dict[str, Any]:
    from mvp.device.ios_lambdatest import session_info
    _SESS.pop(s["id"], None)
    sid = s["dev"].session_id
    try:
        s["dev"].quit()
    except Exception:  # noqa: BLE001
        pass
    info = {}
    if getattr(s["dev"], "backend", "appium") == "appium":  # App Live sessions have no automation record
        time.sleep(6)
        info = session_info(sid).get("data") or {}
    log = f"{s['out']}/log.jsonl"
    notes = [json.loads(line) for line in open(log) if '"kind": "note"' in line] if os.path.exists(log) else []
    counts: dict[str, int] = {}
    for n in notes:
        counts[n.get("status", "?")] = counts.get(n.get("status", "?"), 0) + 1
    s["meta"].update(status="finished", seconds=round(time.time() - s["t0"]), video_url=info.get("video_url"),
                     summary=summary, counts=counts, share=s["meta"].get("share") or secrets.token_urlsafe(16))
    json.dump(s["meta"], open(f"{s['out']}/session.json", "w"), indent=1)
    _SESS.pop(s["id"], None)
    _sync_run(s["client"], s["id"])
    return {**s["meta"], "notes": len(notes)}


def _step_text(a: dict[str, Any]) -> str:
    k = a.get("action", "")
    if k == "tap_label":
        return f'Tap "{a.get("label", "")}"'
    if k == "tap":
        return f"Tap at ({a.get('x')}, {a.get('y')})"
    if k == "type":
        return "Type into the field"
    if k in ("swipe", "scroll"):
        return f"Swipe {a.get('direction', 'up')}"
    if k == "drag":
        return f"Drag from ({a.get('x1')}, {a.get('y1')}) to ({a.get('x2')}, {a.get('y2')})"
    if k == "relaunch":
        return f"Relaunch the app in {a.get('language', '')} / {a.get('region', '')}" if a.get("language") else "Relaunch the app"
    if k == "open_app":
        return "Open the app"
    if k == "multi_tap":
        return f"Tap {a.get('n', 3)} times" + (" and hold" if a.get("hold") else "")
    if k == "long_press":
        return "Long-press"
    if k == "back":
        return "Go back"
    if k == "wait":
        return f"Wait {a.get('s', '')} s"
    return k or "?"


def _jsonl(name: str) -> str:
    os.makedirs(f"{RUNS_DIR}/_comms", exist_ok=True)
    return f"{RUNS_DIR}/_comms/{name}.jsonl"


def post_message(client: str, text: str, by: str) -> None:
    """A message from us to a client's agents ('*' = every client): shown in qa_overview and qa_playbook."""
    with open(_jsonl("messages"), "a") as f:
        f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "client": client, "by": by,
                            "text": text[:2000]}) + "\n")


def messages_for(client: str, n: int = 5) -> list[dict[str, Any]]:
    p = _jsonl("messages")
    rows = [json.loads(line) for line in open(p)] if os.path.exists(p) else []
    return [r for r in rows if r.get("client") in (client, "*")][-n:][::-1]


def add_feedback(client: str, who: str, kind: str, text: str, run: str = "") -> None:
    with open(_jsonl("feedback"), "a") as f:
        f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "client": client, "by": who,
                            "kind": kind, "text": text[:3000], "run": run}) + "\n")


def standard_post(meta: dict[str, Any], notes: list[dict[str, Any]], flow_map: str) -> dict[str, Any]:
    """The one result format every test ends with (the Slack post Reframe's team reads):
    '<build> <title>: <verdict> (<pass>/<checked> pass)', then one bullet per finding, then the ticket and flow map."""
    checked = [n for n in notes if n.get("status") in ("pass", "fail", "blocked")]
    passed = sum(1 for n in checked if n["status"] == "pass")
    fails = [n for n in notes if n.get("status") == "fail"]
    blocked = [n for n in notes if n.get("status") == "blocked"]
    minor = [n for n in notes if n.get("status") == "confusing"]
    verdict = ("❌ Not ready (" + str(len(fails)) + " failing)") if fails else (
        "⚠️ Blocked (" + str(len(blocked)) + " not testable)" if blocked else "✅ Ready to ship")
    title = re.sub(r"^\s*[A-Z]+-\d+\s*", "", str(meta.get("name") or "")).strip()
    build = str(meta.get("build") or "")
    if build and not title.startswith(build):
        title = f"{build} {title}"
    head = f"{title}: {verdict} ({passed}/{len(checked)} pass)".strip()
    bullets = [f"• {n.get('item') or n.get('what', '')[:80]}" + (f": {n['what'][:120]}" if n.get("item") and n.get("what") else "")
               for n in fails + blocked + minor]
    lines = [head] + bullets + ([":ticket: <ticket link>"] if fails or minor else []) + ([f"Flow map: {flow_map}"] if flow_map else [])
    return {"verdict": verdict, "headline": head, "text": "\n".join(lines)}


def run_outputs(client: str, rid: str) -> dict[str, Any]:
    """The common output of every test: a flow (screens in order, the action between them, findings on their screen) and
    one Linear-ready ticket per fail / confusing note, with steps to reproduce, expected, actual, screenshot and video."""
    base = f"{RUNS_DIR}/{client}/{rid}"
    meta = json.load(open(f"{base}/session.json"))
    recs = [json.loads(line) for line in open(f"{base}/log.jsonl")] if os.path.exists(f"{base}/log.jsonl") else []
    share = meta.get("share", "")
    public = f"https://atelier-sim.com/qa/s/{share}" if share else ""
    img = (lambda shot: f"{public}/{shot}" if public and shot else "")
    flow: list[dict[str, Any]] = []
    pending = ""
    steps_since: list[str] = []
    tickets = []
    for r in recs:
        if r.get("kind") == "act":
            pending = _step_text(r.get("action") or {})
            steps_since.append(pending)
        elif r.get("kind") == "look":
            if not flow or flow[-1]["shot"] != r.get("shot"):
                flow.append({"shot": r.get("shot"), "via": pending, "notes": []})
            pending = ""
        elif r.get("kind") == "note":
            n = {"item": r.get("item", ""), "status": r.get("status", ""), "what": r.get("what", ""), "expected": r.get("expected", ""),
                 "fix": r.get("fix", ""), "path": r.get("path", ""), "shot": r.get("shot", ""), "marked": r.get("marked", False)}
            if flow:
                flow[-1]["notes"].append(n)
            if n["status"] in ("fail", "confusing"):
                steps = ["Open the app (build " + str(meta.get("build", "")) + ")"] + [x for x in steps_since if x != "Type into the field"][-8:]
                t = {"title": f"{n['item']}: {n['what'][:80]}".strip(": "), "severity": "bug" if n["status"] == "fail" else "ux",
                     "build": meta.get("build"), "device": meta.get("device"), "ticket": meta.get("ticket", ""), "steps": steps,
                     "expected": n["expected"], "actual": n["what"], "screenshot": img(r.get("shot")),
                     "video": meta.get("video_url") or "", "report": public}
                t["markdown"] = (f"### {t['title']}\n\n**Type:** {t['severity']} · **Build:** {t['build']} · **Device:** {t['device']}"
                                 + (f" · **Ticket:** {t['ticket']}" if t["ticket"] else "") + "\n\n**Steps to reproduce**\n"
                                 + "\n".join(f"{i + 1}. {x}" for i, x in enumerate(steps))
                                 + f"\n\n**Expected:** {t['expected'] or '(see ticket)'}\n\n**Actual:** {t['actual']}\n\n"
                                 + (f"![screenshot]({t['screenshot']})\n\n" if t["screenshot"] else "")
                                 + (f"Video: {t['video']}\n\n" if t["video"] else "") + (f"Full run: {public}\n" if public else ""))
                tickets.append(t)
            steps_since = []
    notes_all = [r for r in recs if r.get("kind") == "note"]
    out = {"meta": meta, "flow": flow, "tickets": tickets, "share_url": public, "post": standard_post(meta, latest_notes(notes_all), public)}
    out["handoff_url"] = f"{public}/handoff" if public else ""
    out["handoff"] = handoff_markdown(out, notes_all)
    out["linear"] = linear_subticket(out, notes_all)
    return out


def handoff_markdown(o: dict[str, Any], notes: list[dict[str, Any]]) -> str:
    """The engineer handoff in the client's house style: verdict, setup, tested flow, checks, numbered findings (each with
    screenshot, expected, actual, likely fix). Only engineer-actionable findings; blocked / not tested items stay out
    (they go to the tester in chat)."""
    m, post = o["meta"], o["post"]
    notes = latest_notes(notes)
    img = (lambda shot: f"{o['share_url']}/{shot}" if o["share_url"] and shot else "")
    checks = [n for n in notes if n.get("status") in ("pass", "fail", "confusing")]
    finds = [n for n in notes if n.get("status") in ("fail", "confusing")]
    flow = [f["via"] for f in o["flow"] if f.get("via")]
    lines = [f"# {post['headline']}", "", f"**Verdict:** {post['verdict']}", "", "## Setup",
             f"- Build: {m.get('build', '')}" + (f" ({m['bitrise']})" if m.get("bitrise") else ""),
             f"- Device: {m.get('device', '')}", f"- Ticket: {m.get('ticket') or '(none given)'}",
             f"- Run: {o['share_url'] or '(no link)'}" + (f" · video: {m['video_url']}" if m.get("video_url") else ""), "",
             "## Tested flow"] + [f"{i + 1}. {x}" for i, x in enumerate(flow[:25])] + (["(more steps on the flow map)"] if len(flow) > 25 else []) + \
            ["", "## Checks"] + [f"- {'✅' if n['status'] == 'pass' else '❌' if n['status'] == 'fail' else '⚠️'} {n.get('item', '')}" for n in checks] + \
            ["", f"## Findings ({len(finds)})"]
    if not finds:
        lines.append("No engineer-actionable findings.")
    for i, n in enumerate(finds, 1):
        lines += ["", f"### {i}. {n.get('item', '')}" + (" (UX)" if n["status"] == "confusing" else ""),
                  f"**Actual:** {n.get('what', '')}", f"**Expected:** {n.get('expected') or '(see ticket)'}",
                  f"**Likely fix:** {n.get('fix') or '(not given)'}"] + ([f"![screen]({img(n.get('shot'))})"] if img(n.get("shot")) else [])
    return "\n".join(lines) + "\n"


def _sentence(t: str) -> str:
    t = (t or "").strip()
    return t if not t or t[-1] in ".!?\"'" else t + "."


def latest_notes(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One note per checklist item: a later note on the same item (e.g. a fail re-recorded as 'blocked' or 'pass' once
    the tester finds it was not a bug) replaces the earlier one, in the earlier one's position."""
    order, last = [], {}
    for n in notes:
        k = (n.get("item") or "").strip().lower()
        if k not in last:
            order.append(k)
        last[k] = n
    return [last[k] for k in order]


def ticket_text(o: dict[str, Any], notes: list[dict[str, Any]]) -> str:
    """The developer ticket (Reframe's format, Dec 3): the two links, numbered bugs (title, how to get there, what
    happens and what it should do), small things, and what was tested and works. Plain words, nothing else; blocked or
    not-tested items never go here (they go to the tester in chat)."""
    m = o["meta"]
    notes = latest_notes(notes)
    bugs = [n for n in notes if n.get("status") == "fail"]
    small = [n for n in notes if n.get("status") == "confusing"]
    works = [n.get("item", "") for n in notes if n.get("status") == "pass" and n.get("item")]
    out = ["Testing flow map (every screen tested, in order, with each bug marked):", o["share_url"] or "(no link)",
           "Claude handoff (each bug with screenshot and suggested fix, copyable for Claude):", o.get("handoff_url") or "(no link)", ""]
    if bugs:
        out.append("Bugs")
        for i, n in enumerate(bugs, 1):
            out.append(f"{i}. {n.get('item', '').strip()}")
            if n.get("path"):
                out.append(_sentence(n["path"]))
            line = _sentence(n.get("what", ""))
            if n.get("expected"):
                exp = n["expected"].strip()
                line += " " + (_sentence(exp) if exp.lower().startswith(("it should", "should", "expected")) else f"It should {exp[0].lower() + exp[1:]}".rstrip(".") + ".")
            out += [line.strip()] + ([f"![{n.get('item', 'screenshot')}]({o['share_url']}/{n['shot']})"] if o["share_url"] and n.get("shot") else []) + [""]
    if small:
        out.append("Small things")
        for n in small:
            out.append(f"* {_sentence((n.get('item', '') + (': ' + n['what'] if n.get('what') and n.get('what') != n.get('item') else '')).strip())}")
            if o["share_url"] and n.get("shot") and n.get("marked"):
                out.append(f"  ![{n.get('item', 'screenshot')}]({o['share_url']}/{n['shot']})")
        out.append("")
    out.append("Tested")
    if works:
        out.append("Works: " + ", ".join(works) + ".")
    if m.get("tested_on"):
        out.append(_sentence(m["tested_on"]))
    out.append((f"Build {m['build']} on " if m.get("build") else "On ") + f"{m.get('device') or 'iPhone'}.")
    return "\n".join(out).strip() + "\n"


def linear_subticket(o: dict[str, Any], notes: list[dict[str, Any]]) -> dict[str, str]:
    """The QA sub-ticket under the feature ticket: title with verdict, body = the developer ticket text. The client's
    rule: add to the existing QA sub-ticket; creating a new ticket or assigning anyone needs the owner's OK."""
    m, post = o["meta"], o["post"]
    parent = (re.match(r"\s*([A-Z]+-\d+)", str(m.get("name") or "")) or re.match(r"[^A-Z]*([A-Z]+-\d+)", str(m.get("ticket") or "")))
    title = (f"{parent.group(1)} QA: " if parent else "QA: ") + post["headline"]
    return {"parent": parent.group(1) if parent else "", "title": title, "body": ticket_text(o, notes)}


# ---------- MCP tools ----------
def _caller(ctx: Any) -> tuple[str, dict[str, Any]] | None:
    try:
        req = ctx.request_context.request
        key = req.query_params.get("key") or ""
        auth = req.headers.get("authorization", "")
        if not key and auth.startswith("Bearer "):
            key = auth[7:].strip()
        who = user_from_key(key)
        if who and not who[1].get("claude_connected"):
            with _LOCK:
                d = _load()
                d["users"][who[0]]["claude_connected"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                _save(d)
        return who
    except Exception:  # noqa: BLE001
        return None


NEED_KEY = json.dumps({"error": "QA tools need your personal connector URL from https://atelier-sim.com/qa (it carries your key)."})


def app_logins(client: str) -> dict[str, dict[str, str]]:
    return _client_cfg(client).get("logins", {})


def fill_logins(client: str, text: str) -> str:
    """{{EMAIL}} / {{PASSWORD}} (first saved account) or {{EMAIL:label}} / {{PASSWORD:label}} -> the saved values.
    Runs on our server, so the model, the chat and the logs only ever see the placeholders."""
    import re
    if "{{" not in text:
        return text
    logins = app_logins(client)
    first = next(iter(logins), "")

    def sub(m: Any) -> str:
        kind, label = m.group(1).upper(), (m.group(2) or first)
        acc = logins.get(label) or {}
        return acc.get("email" if kind == "EMAIL" else "password", m.group(0))
    return re.sub(r"\{\{(EMAIL|PASSWORD)(?::([^}]+))?\}\}", sub, text, flags=re.I)


TICKET_PROMPT = """Use the Atelier QA tools to test this ticket on a real iPhone.

Ticket: {ticket}
Bitrise build link: {bitrise_link}

1. Read the ticket (open the link if you can; otherwise use the text above) and write a short checklist: one line per thing
   it says should work, plus the standard checks in the playbook.
2. Call qa_overview and qa_playbook. If a Bitrise link is given, call qa_import_build with it and use the app_url it
   returns; otherwise use the build the ticket names, or the newest build.
3. qa_start with that app_url, test_name = the ticket's id and title, ticket = the ticket link.
   To log in to the app, never ask me for a password: type {{EMAIL}} and {{PASSWORD}} (or {{EMAIL:label}} /
   {{PASSWORD:label}} for a named test account from qa_overview) and the server fills them in.
4. Go through every checklist item on the phone with qa_act (x,y in points). Swipe to see whole screens. For each item call
   qa_note (pass / fail / blocked / confusing) while the evidence is on screen. Note visual inconsistencies too.
5. Always call qa_finish with a two-line summary, then give me the results per checklist item and the report link."""


PLATFORM = "_platform"  # lessons about the device cloud itself (LambdaTest, iOS automation): shared by every client


def lessons_path(scope: str) -> str:
    return f"{GCS_CLIENTS}/{scope}/lessons.md"


def read_lessons(scope: str) -> str:
    try:
        return subprocess.run(["gsutil", "cat", lessons_path(scope)], capture_output=True, text=True, timeout=30).stdout
    except Exception:  # noqa: BLE001
        return ""


def add_lesson(scope: str, who: str, lesson: str) -> None:
    """Append one lesson to a lessons file: scope PLATFORM (true for every app on the device cloud) or a client
    (true for that client's app). Every later test reads both via qa_playbook."""
    title = "# Device cloud lessons (every app)" if scope == PLATFORM else f"# {scope.capitalize()} app lessons"
    with _LOCK:
        cur = read_lessons(scope)
        line = f"- {time.strftime('%Y-%m-%d', time.gmtime())}: {lesson.strip()[:600]}\n"
        body = (cur if cur.endswith("\n") else cur + "\n") + line if cur else f"{title}\n\n" + line
        subprocess.run(["gsutil", "-q", "cp", "-", lessons_path(scope)], input=body, text=True, timeout=30)


def _trace(rec: dict[str, Any]) -> None:
    """One line per qa_* tool call: when, who, which tool, arguments (typed text never), how long, what came back."""
    try:
        os.makedirs(f"{RUNS_DIR}/_trace", exist_ok=True)
        with open(f"{RUNS_DIR}/_trace/{time.strftime('%Y-%m-%d', time.gmtime())}.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:  # noqa: BLE001
        pass


def register_tools(mcp: Any) -> None:
    import functools

    def tool(fn: Any) -> Any:
        @functools.wraps(fn)
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            ctx = kwargs.get("ctx")
            who = _caller(ctx) if ctx is not None else None
            if who and not who[1].get("claude_connected") and fn.__name__ not in ("qa_start", "qa_finish"):
                # first time this person's Claude connects: start a phone so their first test is ready sooner
                threading.Thread(target=prewarm, args=(who[0], who[1]["client"]), daemon=True).start()
            t0 = time.time()
            err = ""
            try:
                out = await fn(*args, **kwargs)
            except Exception as e:  # noqa: BLE001
                err = repr(e)[:300]
                raise
            finally:
                if err or True:
                    res = locals().get("out")
                    head = res if isinstance(res, str) else (res[0] if isinstance(res, list) and res and isinstance(res[0], str) else "")
                    args_ = {k: v for k, v in kwargs.items() if k != "ctx"}
                    if isinstance(args_.get("action"), dict):
                        args_["action"] = {k: v for k, v in args_["action"].items() if k != "text"}
                    _trace({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "tool": fn.__name__,
                            "by": who[0] if who else "", "args": args_, "ms": round((time.time() - t0) * 1000),
                            "error": err, "result": str(head)[:240]})
            return out
        return mcp.tool(structured_output=False)(wrapped)

    async def _sess(ctx: Any, qa_session: str, wait_s: float = 0) -> tuple[dict[str, Any] | None, str]:
        who = _caller(ctx)
        if not who:
            return None, NEED_KEY
        s, status = await asyncio.to_thread(resolve, qa_session, wait_s)
        if s is None:
            return None, json.dumps(status)
        if s["client"] != who[1]["client"]:
            return None, json.dumps({"error": "no live QA session with that id"})
        return s, ""

    @tool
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
                           "bitrise_builds": bit, "past_runs": portal_runs(who[1]["client"])[:20],
                           "live_phones": [{"qa_session": x["id"], "name": x["meta"].get("name"), "by": x.get("email"),
                                            "device": x["meta"].get("device")} for x in list(_SESS.values()) if x["client"] == who[1]["client"]],
                           "app_test_accounts": [{"label": k, "email": v.get("email")} for k, v in app_logins(who[1]["client"]).items()],
                           "logging_in": "type {{EMAIL}} / {{PASSWORD}} (first account) or {{EMAIL:label}} / {{PASSWORD:label}}; the "
                                         "server fills them in. Never ask the user for a password.",
                           "messages_from_atelier": messages_for(who[1]["client"]),
                           "next": "qa_playbook for how to test, then qa_start with a build's app_url. Tell us about problems, "
                                   "missing tools or ideas with qa_feedback."}, indent=1)

    @tool
    async def qa_playbook(ctx: Context) -> str:
        """The QA procedure our QA agent follows for this client (what the team checks, how to drive the phone,
        how to report). Read it before qa_start."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        c = who[1]["client"]
        try:
            pb = subprocess.run(["gsutil", "cat", f"{GCS_CLIENTS}/{c}/playbook.md"], capture_output=True, text=True,
                                timeout=30).stdout or "(no playbook yet)"
        except Exception as e:  # noqa: BLE001
            pb = f"playbook unavailable: {e!r}"
        plat, app = await asyncio.gather(asyncio.to_thread(read_lessons, PLATFORM), asyncio.to_thread(read_lessons, c))
        msgs = messages_for(c)
        head = ("# Messages from Atelier (newest first)\n\n" + "\n".join(f"- {m['t'][:10]}: {m['text']}" for m in msgs) + "\n\n") if msgs else ""
        return (head + pb + "\n\n" + (plat or "# Device cloud lessons (every app)\n\n(none yet)") + "\n\n"
                + (app or f"# {c.capitalize()} app lessons\n\n(none yet)") +
                "\n\nWhen you find a way around a problem, or something that does not work, call qa_learn with one sentence: "
                "scope 'device' if it is about the phone or device cloud (true for any app), 'app' if it is about this app. "
                "Problems with these tools, missing features or ideas for us: qa_feedback.")

    @tool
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

    @mcp.prompt(name="test_ticket", description="Test a ticket's build on a real iPhone and report each checklist item")
    def test_ticket(ticket: str, bitrise_link: str = "") -> str:
        return TICKET_PROMPT.replace("{ticket}", ticket).replace("{bitrise_link}", bitrise_link or "(none: use the newest build)")

    @tool
    async def qa_import_build(ctx: Context, bitrise_link: str) -> str:
        """Put a build on the device cloud from its Bitrise install link (the 'Install (Bitrise)' / public install page
        link posted for each build). No Bitrise token needed. Takes ~1-2 min. Returns build number and app_url for qa_start."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        if "bitrise.io" not in bitrise_link:
            return json.dumps({"error": "send the Bitrise install link (bitrise.io/...)"})
        return json.dumps(await asyncio.to_thread(import_install_link, who[1]["client"], bitrise_link.strip()))

    @tool
    async def qa_start(ctx: Context, app_url: str, test_name: str, device: str = "iPhone 16", ios: str = "18",
                       network: str = "", ticket: str = "") -> list[Any] | str:
        """Start a real iPhone on LambdaTest with this build installed (app_url 'lt://APP...' from qa_overview).
        Returns within ~25 s. If the phone is ready it returns the first screenshot and the visible elements (label,
        centre x,y in points); otherwise it returns status 'starting' and a qa_session id: call qa_look with that id until
        the phone is ready (usually 1-3 min). The phone is a real iPhone in LambdaTest App Live: it has NO element list
        (elements is empty), so read the screenshot and tap with x,y in its pixels ('screen' gives its size). The plan has
        one phone: if it is busy, qa_start waits up to 4 minutes, then says so. Calling qa_start again while a phone is starting or live
        returns the same session. network: optional LambdaTest profile, e.g. '4g-lte-poor'. ticket: the ticket link or
        title, shown with the run. Always end with qa_finish."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        k = await asyncio.to_thread(begin_start, who[0], who[1]["client"], app_url, device, ios, test_name, network, ticket)
        s, status = await asyncio.to_thread(resolve, k, START_WAIT_S)
        if s is None:
            return json.dumps(status)
        meta, jpg = await asyncio.to_thread(_look, s, "start")
        return [json.dumps({**meta, "qa_session": k}), Image(data=jpg, format="jpeg")]

    @tool
    async def qa_look(ctx: Context, qa_session: str) -> list[Any] | str:
        """Screenshot and visible elements of the phone now. While the phone is still starting this waits up to 25 s and
        then says so: call it again with the same qa_session."""
        s, err = await _sess(ctx, qa_session, START_WAIT_S)
        if not s:
            return err
        meta, jpg = await asyncio.to_thread(_look, s, "look")
        return [json.dumps(meta), Image(data=jpg, format="jpeg")]

    @tool
    async def qa_act(ctx: Context, qa_session: str, action: dict[str, Any], settle_s: float = 1.5) -> list[Any] | str:
        """One action on the phone, then a fresh screenshot. x,y are in the units of 'screen': on App Live phones (no
        element list) these are the screenshot's own pixels, so read positions straight off the image. action is one of:
        {"action":"tap","x":X,"y":Y} | {"action":"tap_label","label":"Text"} | {"action":"type","text":"..."} (types into
        the focused field: tap the field first) | {"action":"swipe","direction":"up|down|left|right"} (optional x,y centre and
        distance 0-1) | {"action":"drag","x1":X,"y1":Y,"x2":X,"y2":Y} (sliders: press the knob, move it) |
        {"action":"long_press","x":X,"y":Y,"duration":1.5} | {"action":"multi_tap","x":X,"y":Y,"n":3,"hold":1.5} |
        {"action":"back"} | {"action":"wait","s":2} |
        {"action":"relaunch","language":"es","region":"es_ES"} (restart the app as if the phone were set to that language
        and region: the device cloud cannot change iOS Settings, which close at once, so use this for language tests) |
        {"action":"open_app"} (reopen the app if it closed or you see the iOS home screen: home icons cannot be tapped).
        {"action":"say","text":"Three beers on Friday","x":X,"y":Y} (VOICE: speaks the text into the phone's microphone.
        x,y = the mic button to tap first; leave them out if the app is already listening. Optional "language":"es-ES".
        Use this for every voice feature instead of typing; allow the microphone prompt if iOS asks.)
        Typed text is never logged. To log in type "{{EMAIL}}" and "{{PASSWORD}}"
        (or "{{EMAIL:label}}" for another saved test account): the server fills in the saved login."""
        s, err = await _sess(ctx, qa_session)
        if not s:
            return err

        def run() -> tuple[dict[str, Any], bytes]:
            a = dict(action)
            # typed text is never logged (it can hold logins); spoken text is kept for the flow map
            logged = {k: v for k, v in a.items() if k != "text" or a.get("action") in ("say", "speak")}
            if isinstance(a.get("text"), str):
                a["text"] = fill_logins(s["client"], a["text"])
            try:
                bundle = s["meta"].get("bundle")
                if a.get("action") in ("relaunch", "open_app") and bundle:
                    # the app restarts, or closed itself (iOS home screen icons cannot be tapped here): reopen it.
                    # language/region: iOS's own launch arguments, i.e. the app opens as if the phone were set that way
                    if a["action"] == "relaunch":
                        s["dev"].d.execute_script("mobile: terminateApp", {"bundleId": bundle})
                    args = (["-AppleLanguages", f"({a['language']})", "-AppleLocale", a.get("region") or a["language"]]
                            if a.get("language") else [])
                    s["dev"].d.execute_script("mobile: launchApp", {"bundleId": bundle, **({"arguments": args} if args else {})})
                    res = "ok"
                else:
                    res = (s["dev"].d.back() or "ok") if a.get("action") == "back" else s["dev"].act(a)
            except Exception as e:  # noqa: BLE001
                res = f"error: {type(e).__name__}"
            _log(s, {"kind": "act", "action": logged, "result": res, "on": s["last"]})
            time.sleep(max(0.0, min(float(settle_s), 10.0)))
            meta, jpg = _look(s, str(a.get("action", "act")))
            return {**meta, "result": res}, jpg

        meta, jpg = await asyncio.to_thread(run)
        return [json.dumps(meta), Image(data=jpg, format="jpeg")]

    @tool
    async def qa_note(ctx: Context, qa_session: str, item: str, status: str, what_happened: str, expected: str = "",
                      likely_fix: str = "", path: str = "", mark: list[float] | None = None) -> str:
        """Record a finding on the current screenshot. status: pass | fail | blocked | confusing. Use one note per
        checklist item, and one per visual-consistency problem. To correct a note (e.g. a fail that turns out not to be a
        bug), call qa_note again with the same item: the newer note replaces the older one in the ticket. status 'fail' = a bug; 'confusing' = a small thing (polish,
        copy, minor visual). For fail / confusing also give: path = how to get there in plain words with › between steps
        (e.g. "Challenges › Have a code? › enter a wrong code › Done"); expected = what it should do; likely_fix = where the
        engineer should look and what to change; mark = [x, y, width, height] in points (from the elements list) around the
        problem, so the ticket's screenshot has it boxed in red. Write item as a short plain title a developer understands,
        no jargon."""
        s, err = await _sess(ctx, qa_session)
        if not s:
            return err
        marked = mark_shot(s["out"], s["last"], s.get("screen") or {}, mark) if mark and len(mark) >= 4 and s.get("last") else ""
        _log(s, {"kind": "note", "item": item, "status": status, "what": what_happened, "expected": expected,
                 "fix": likely_fix, "path": path, "shot": marked or s["last"], "marked": bool(marked)})
        return json.dumps({"noted": item, "status": status, "shot": s["last"]})

    @tool
    async def qa_learn(ctx: Context, lesson: str, scope: str = "app") -> str:
        """Save one lesson for every future test. scope 'device': about the phone or device cloud, true for any app
        (e.g. 'iOS Settings closes at once; use relaunch with a language'). scope 'app': about this app (where a feature
        lives, a faster path, a known quirk). qa_playbook returns both kinds first."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        target = PLATFORM if scope == "device" else who[1]["client"]
        await asyncio.to_thread(add_lesson, target, who[0], lesson)
        return json.dumps({"saved": True, "scope": "device" if target == PLATFORM else "app"})

    @tool
    async def qa_finish(ctx: Context, qa_session: str, summary: str, lessons: list[str] | None = None,
                        tested_on: str = "") -> str:
        """End the session: frees the phone, saves the run (notes, screenshots, LambdaTest video) to the dashboard.
        lessons: anything the next test of this app should know (what worked, what did not, faster paths). For lessons
        about the phone or device cloud itself, use qa_learn with scope 'device'. tested_on: one plain line on the account
        and data the test used (e.g. "Tested on an account with a finished group challenge (member) and a custom
        challenge (admin).")."""
        s, err = await _sess(ctx, qa_session)
        if not s:
            return err
        for lesson in (lessons or [])[:10]:
            await asyncio.to_thread(add_lesson, s["client"], s.get("email", ""), lesson)
        if tested_on:
            s["meta"]["tested_on"] = tested_on[:300]
        res = await asyncio.to_thread(finish_session, s, summary)
        out = await asyncio.to_thread(run_outputs, s["client"], s["id"])
        return json.dumps({"run": s["id"], "status": res.get("status"), "counts": res.get("counts"),
                           "flow_map": out["share_url"], "handoff": out["handoff_url"], "handoff_markdown": out["handoff"],
                           "ticket": out["linear"]["body"], "linear_subticket": out["linear"], "video": res.get("video_url"),
                           "tickets": [{k: t[k] for k in ("title", "severity", "markdown")} for t in out["tickets"]],
                           "post": out["post"]["text"],
                           "how_to_use": "Reply to the person with `ticket` exactly as given (the developer ticket: flow map link, Claude "
                                         "handoff link, bugs, small things, tested); add blocked / not-tested items after it, "
                                         "separately, for the tester only. Linear: put `linear_subticket` (title + body) on the "
                                         "existing QA sub-ticket; never create a ticket or assign anyone without the owner's OK. "
                                         "Then call qa_report_outcome with this run id, the verdict and the links."})

    @tool
    async def qa_feedback(ctx: Context, message: str, kind: str = "idea", run: str = "") -> str:
        """Message the Atelier team: a problem with these tools ('bug'), something you needed but did not have ('missing'),
        an idea ('idea'), or a question ('question'). Include the run id if it is about a run. We read every one and reply
        through 'Messages from Atelier' in qa_overview / qa_playbook."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        await asyncio.to_thread(add_feedback, who[1]["client"], who[0], kind[:20], message, run[:80])
        return json.dumps({"sent": True, "note": "thanks; replies appear under messages_from_atelier in qa_overview"})

    @tool
    async def qa_report_outcome(ctx: Context, run: str, verdict: str, post_text: str = "", linear_url: str = "",
                                slack_url: str = "") -> str:
        """Record where this run's result ended up: the verdict as sent (e.g. 'Ready to ship (4/4 pass)'), the exact text
        posted, and the Linear ticket and Slack message links. Call it after filing/posting; the run page and dashboards
        show it."""
        who = _caller(ctx)
        if not who:
            return NEED_KEY
        base = f"{RUNS_DIR}/{who[1]['client']}/{run}"
        if "/" in run or ".." in run or not os.path.exists(f"{base}/session.json"):
            return json.dumps({"error": "no run with that id for your account (use the run id qa_finish returned)"})
        m = json.load(open(f"{base}/session.json"))
        m["outcome"] = {"verdict": verdict[:200], "post": post_text[:4000], "linear": linear_url[:500], "slack": slack_url[:500],
                        "by": who[0], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        json.dump(m, open(f"{base}/session.json", "w"), indent=1)
        _sync_run(who[1]["client"], run)
        miss = [k for k, v in (("linear_url", linear_url), ("slack_url", slack_url)) if not v]
        return json.dumps({"saved": True} | ({"missing": miss, "reminder": "Every run ends with the Linear QA sub-ticket "
                          "(qa_finish's linear_subticket: title + body, on the existing sub-ticket) and the Slack post; call "
                          "qa_report_outcome again with the links once they exist."} if miss else {}))


# ---------- web ----------
CSS = """:root{--paper:#FBF4E4;--ink:#0a0808;--soft:color-mix(in srgb,var(--ink) 65%,var(--paper));--faint:color-mix(in srgb,var(--ink) 40%,var(--paper));
--rule:color-mix(in srgb,var(--ink) 20%,var(--paper));--wash:color-mix(in srgb,var(--ink) 5%,var(--paper));--ok:#1b7a3e;--bad:#c2412d;--warn:#8a6a06;
--serif:"Baskervville",Georgia,serif;--sans:Avenir,"Avenir Next","Nunito Sans",ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
*{box-sizing:border-box}html{background:var(--paper)}body{background:var(--paper);color:var(--ink);font:16px/1.55 var(--sans);margin:0}
.wrap{max-width:1200px;margin:0 auto;padding:0 clamp(16px,3vw,38px)}
nav{display:flex;align-items:center;justify-content:space-between;padding:18px 0;border-bottom:1px solid var(--rule)}
.mark{display:flex;align-items:center;gap:10px;font:22px var(--serif);color:var(--ink);text-decoration:none}.mark img{width:30px;height:30px}
.label,.menu a{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--soft);text-decoration:none}.menu{display:flex;gap:28px;align-items:center}
h1{font:400 clamp(34px,5vw,48px)/1.08 var(--serif);margin:0 0 12px}h2{font:400 26px/1.2 var(--serif);margin:0 0 4px}
.lede{font-size:19px;color:var(--soft);margin:0 0 28px}.m{color:var(--soft)}small{color:var(--faint)}
.auth{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);min-height:calc(100svh - 70px)}
.auth>div{padding:clamp(32px,8vh,96px) clamp(0px,4vw,56px) 48px 0;display:flex;flex-direction:column;justify-content:center}
.auth>aside{border-left:1px solid var(--rule);padding:clamp(32px,8vh,96px) 0 48px clamp(20px,4vw,56px);display:flex;flex-direction:column;justify-content:center;gap:22px}
.step{display:grid;grid-template-columns:34px 1fr;gap:12px}.step b{font:400 26px/1 var(--serif)}.step p{margin:0;color:var(--soft)}
.field{display:flex;max-width:480px;border:1px solid var(--ink)}.field input{flex:1;min-width:0;border:0;padding:14px 16px;font:inherit;background:transparent;color:var(--ink);outline:0}
button,.btn{font:15px var(--sans);padding:13px 20px;border:0;background:var(--ink);color:var(--paper);cursor:pointer;white-space:nowrap;text-decoration:none}
.ghost{background:transparent;color:var(--ink);border:1px solid var(--ink)}
details{margin-top:22px;max-width:480px}summary{cursor:pointer;color:var(--soft);font-size:14px}details .field{margin-top:8px}
.notice{margin:16px 0 0;max-width:480px;padding:12px 14px;border:1px solid var(--rule);background:var(--wash)}.notice.bad{border-color:var(--bad);color:var(--bad)}
.dhead{display:flex;justify-content:space-between;align-items:end;gap:24px;padding:36px 0 24px;border-bottom:1px solid var(--rule);flex-wrap:wrap}
.connect{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);border-bottom:1px solid var(--rule)}
.connect>div{padding:28px 32px 28px 0}.connect>div+div{border-left:1px solid var(--rule);padding:28px 0 28px 32px}
.url{display:flex;border:1px solid var(--ink);margin:14px 0 10px}.url code{flex:1;min-width:0;padding:13px 14px;font:13px ui-monospace,Menlo,monospace;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
section{padding:30px 0;border-bottom:1px solid var(--rule)}section h2{margin-bottom:14px}
.tbl{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--faint);font-weight:400;text-align:left;padding:8px 10px;border-bottom:1px solid var(--rule)}
td{padding:10px;border-bottom:1px solid var(--rule);vertical-align:top}tr:last-child td{border-bottom:0}code{font:12px ui-monospace,Menlo,monospace}
a{color:var(--ink)}.pill{display:inline-block;font-size:12px;padding:1px 8px;border:1px solid currentColor}
.completed,.pass,.finished{color:var(--ok)}.fail,.error,.cancelled{color:var(--bad)}.running,.confusing,.idle_timeout,.blocked,.stopped{color:var(--warn)}
.empty{color:var(--faint)}.cols{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0}.cols>section+section{border-left:1px solid var(--rule);padding-left:32px}.cols>section:first-child{padding-right:32px}
.badge{display:inline-grid;place-items:center;width:30px;height:30px;border:1px solid var(--ink);border-radius:50%;font:15px var(--sans);margin-right:12px;vertical-align:3px}.done .badge{background:var(--ok);border-color:var(--ok);color:#fff}
img.shot{max-width:200px;border:1px solid var(--rule)}
@media (max-width:820px){.auth,.connect,.cols{grid-template-columns:1fr}.auth>aside,.connect>div+div,.cols>section+section{border-left:0;border-top:1px solid var(--rule);padding-left:0}.connect>div{padding-right:0}.cols>section:first-child{padding-right:0}.menu{gap:16px}}"""

FONTS = ("<link rel=preconnect href=https://fonts.googleapis.com><link rel=preconnect href=https://fonts.gstatic.com crossorigin>"
         "<link rel=stylesheet href='https://fonts.googleapis.com/css2?family=Baskervville:ital@0;1&family=Nunito+Sans:opsz,wght@6..12,300;6..12,400;6..12,600&display=swap'>")


def _page(title: str, body: str, signed_in: bool = False) -> str:
    menu = ("<a href=/app>Website studies</a>" + ("<a href=/qa>Dashboard</a><a href=/qa/logout>Sign out</a>" if signed_in
                                                  else "<a href=/>Atelier</a>"))
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><link rel=icon href=/atelier/logo.png>{FONTS}<style>{CSS}</style></head><body><div class=wrap>"
            f"<nav aria-label=Main><a class=mark href=/qa><img src=/atelier/logo.png alt=''>Atelier QA</a><div class=menu>{menu}</div></nav>"
            f"{body}</div></body></html>")


GOOGLE_CLIENT_ID = os.environ.get("QA_GOOGLE_CLIENT_ID", "")  # set only to a Web client whose origins include the site

GOOGLE_BLOCK = """<script src="https://accounts.google.com/gsi/client" async></script>
<div id=g_id_onload data-client_id="{gcid}" data-callback=onGoogle data-auto_prompt=true data-use_fedcm_for_prompt=true data-itp_support=true data-context=signin></div>
<div class=g_id_signin data-type=standard data-theme=filled_black data-shape=rectangular data-size=large data-text=signin_with data-width=320 style="margin-bottom:18px"></div>
<p id=gerr class="notice bad" hidden></p>
<script>
function onGoogle(r){fetch('/qa/google',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({credential:r.credential})})
 .then(x=>x.json()).then(d=>{if(d.ok){location.href='/qa'}else{const e=document.getElementById('gerr');e.textContent=d.error;e.hidden=false}})}
</script>"""

LOGIN = """<div class=auth><div>
<p class=label>Atelier QA</p>
<h1>Test every build<br>on a real iPhone</h1>
<p class=lede>Enter your work email. We email you a sign-in link.</p>
{google}
<form method=post action=/qa/email><div class=field><input name=email type=email placeholder=you@company.com autocomplete=email required aria-label="Work email"><button>Email me a link</button></div></form>
{err}
<details style="margin-top:28px"><summary>Sign in with a password</summary>
<form method=post action=/qa/login style="margin-top:8px"><div class=field><input name=email type=email placeholder=Email required aria-label=Email></div>
<div class=field style="border-top:0"><input name=password type=password placeholder=Password required aria-label=Password><button>Sign in</button></div></form></details>
</div><aside>
<div class=step><b>1</b><div><strong>Every build, one place</strong><p>Builds from Bitrise and the device cloud, with the tests running now and every past run and its video.</p></div></div>
<div class=step><b>2</b><div><strong>Test from your own Claude</strong><p>Connect Claude once. It drives a real iPhone and follows your team's checklist.</p></div></div>
<div class=step><b>3</b><div><strong>Findings with proof</strong><p>Each result is pinned to the screen it happened on, with the session video.</p></div></div>
</aside></div>"""

DASH = """<div class=dhead><div><p class=label>{client}</p><h1 id=htitle>Set up in two steps</h1></div><p class=m>{email}</p></div>
<div class=connect><div id=s1><h2><span class=badge>1</span>Your app login</h2>
<p class=m>The account Claude signs in to your app with. Saved once; Claude never sees the password.</p>
<form method=post action=/qa/logins><input type=hidden name=label value=main>
<div class=field style="max-width:none"><input id=appemail name=email type=email placeholder="App login email" required aria-label="App login email" style="border-right:1px solid var(--rule)"><input name=password type=password placeholder="App password" required aria-label="App password"><button>Save</button></div></form></div>
<div id=s2><h2><span class=badge>2</span>Add to Claude</h2>
<p class=m><strong>Claude on the web (cloud sessions):</strong> paste this into your cloud environment's <i>Setup script</i> (environment menu → Edit). Every new session then starts with the tools.</p>
<div class=url><code id=u2>claude mcp add --transport http --scope user atelier-qa "{mcp_url}"</code><button onclick="navigator.clipboard.writeText(document.getElementById('u2').textContent);this.textContent='Copied'">Copy</button></div>
<p class=m><strong>Claude Code on your computer:</strong> run the same line once in your terminal.</p>
<p class=m>Then tell Claude: <i>“Use atelier-qa to test [ticket] on [Bitrise link]”</i>. Runs appear below. The line contains your key: keep it private.</p></div></div>
<section><h2>Running now</h2><div id=running ><span class=empty>Loading…</span></div></section>
<div><section><h2>Builds</h2><div id=builds ><span class=empty>Loading…</span></div></section>
</div>
<section><h2>Test runs</h2><div id=runs ><span class=empty>Loading…</span></div></section>

<script>
const e=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const d16=s=>s?e(s.slice(0,16).replace('T',' '))+' UTC':'';
const t=(rows,cols)=>rows.length?'<div class=tbl><table><tr>'+cols.map(c=>'<th>'+c[0]+'</th>').join('')+'</tr>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+c[1](r)+'</td>').join('')+'</tr>').join('')+'</table></div>':'<span class=empty>None yet.</span>';
const st=s=>'<span class="pill '+e(s)+'">'+e(String(s||'').replace('_',' '))+'</span>';
fetch('/qa/api/state').then(r=>r.json()).then(d=>{
 if(d.error){document.getElementById('builds').textContent=d.error;}
 const st1=(d.logins||[]).length>0, st2=!!(d.setup&&d.setup.claude);
 if(st1){document.getElementById('appemail').value=d.logins[0].email; document.querySelector('[name=password]').placeholder='••••••••  (saved)'}
 [['s1',st1],['s2',st2]].forEach(([id,ok])=>{const el=document.getElementById(id); el.classList.toggle('done',ok); if(ok) el.querySelector('.badge').textContent='✓'});
 if(st1&&st2) document.getElementById('htitle').textContent='You’re set up';
 document.getElementById('running').innerHTML=t(d.running||[],[['Test',r=>e(r.name)],['Build',r=>e(r.build)],['Device',r=>e(r.device)],['Started',r=>d16(r.started)]]);
 document.getElementById('builds').innerHTML=t(d.builds||[],[['Build',r=>'<strong>'+e(r.build)+'</strong>'],['Version',r=>e(r.version)],['Uploaded',r=>d16(r.uploaded)],['App',r=>'<code>'+e(r.app_url)+'</code>']]);
 if(0)document.getElementById('bitrise').innerHTML=d.bitrise_error?'<span class=empty>'+e(d.bitrise_error)+'</span>':t(d.bitrise,[['#',r=>e(r.number)],['Branch',r=>e(r.branch)],['Status',r=>st(r.status)],['Finished',r=>d16(r.finished)]]);
 document.getElementById('runs').innerHTML=t(d.runs||[],[['Run',r=>'<a href="/qa/run/'+e(r.id)+'">'+e(r.name||r.id)+'</a>'],['Ticket',r=>r.ticket&&/^https?:/.test(r.ticket)?'<a href="'+e(r.ticket)+'">ticket</a>':e(r.ticket||'')],['Build',r=>e(r.build)],['By',r=>e(r.by)],['Status',r=>st(r.status)],['Outcome',r=>r.outcome?e(r.outcome.verdict)+(r.outcome.linear?' · <a href="'+e(r.outcome.linear)+'">Linear</a>':'')+(r.outcome.slack?' · <a href="'+e(r.outcome.slack)+'">Slack</a>':''):e(Object.entries(r.counts||{}).map(x=>x[1]+' '+x[0]).join(' · '))],['Flow',r=>r.share?'<a href="/qa/s/'+e(r.share)+'">Flow map</a>':''],['Video',r=>r.video_url?'<a href="'+e(r.video_url)+'">Watch</a>':'<span class=empty>processing</span>']]);
 if(0)document.getElementById('tests').innerHTML=t(d.tests||[],[['Test',r=>e(r.name)],['Build',r=>e(r.build)],['Status',r=>st(r.status)],['Device',r=>e(r.device)],['Started',r=>d16(r.started)],['Video',r=>r.video?'<a href="'+e(r.video)+'">Watch</a>':'']]);
}).catch(()=>{document.getElementById('builds').textContent='Could not load. Refresh in a moment.'});
</script>"""


CLI = r'''#!/usr/bin/env python3
"""Atelier QA from any agent, no MCP setup: the same qa_* tools as the connector, called over HTTPS.
    python3 qa.py login EMAIL PASSWORD          # once; saves the key to ~/.atelier_qa
    python3 qa.py playbook                      # = qa_playbook
    python3 qa.py TOOL '{"arg": "value"}'       # any qa_* tool, e.g. qa_start, qa_look, qa_act, qa_note, qa_finish
Screenshots are saved as files (path printed): open them to see the phone. Standard library only."""
import base64, json, os, sys, time, urllib.request
BASE = os.environ.get("ATELIER_QA_URL", "https://atelier-sim.com")
CFG = os.path.expanduser("~/.atelier_qa")
SHOTS = os.path.expanduser("~/atelier_qa_shots")
def _post(url, body, headers=None, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json",
                                 "accept": "application/json, text/event-stream", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(), r.headers
def _rpc(key, method, params=None):
    st = json.load(open(CFG)) if os.path.exists(CFG) else {}
    h = {"mcp-session-id": st["sid"]} if st.get("sid") else {}
    body = {"jsonrpc": "2.0", "id": int(time.time() * 1000), "method": method, **({"params": params} if params is not None else {})}
    url = f"{BASE}/mcp?key={key}"
    try:
        text, hdr = _post(url, body, h, timeout=600)
    except urllib.error.HTTPError as e:
        if e.code in (400, 404) and h:  # session expired: start a new one
            st.pop("sid", None); st.pop("init", None); json.dump(st, open(CFG, "w")); _session(key); return _rpc(key, method, params)
        raise
    msgs = [json.loads(l[5:]) for l in text.splitlines() if l.startswith("data:") and l[5:].strip()] or ([json.loads(text)] if text.strip() else [])
    return msgs[-1] if msgs else {}
def _session(key):
    st = json.load(open(CFG))
    if st.get("init"):
        return
    text, hdr = _post(f"{BASE}/mcp?key={key}", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "atelier-qa-cli", "version": "1"}}})
    st["sid"] = hdr.get("mcp-session-id") or ""; st["init"] = True; json.dump(st, open(CFG, "w"))
    _post(f"{BASE}/mcp?key={key}", {"jsonrpc": "2.0", "method": "notifications/initialized"},
          {"mcp-session-id": st["sid"]} if st["sid"] else {})
def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__); return
    if a[0] == "login":
        text, _ = _post(f"{BASE}/qa/api/login", {"email": a[1], "password": a[2]})
        d = json.loads(text); json.dump({"key": d["key"]}, open(CFG, "w")); os.chmod(CFG, 0o600)
        print(f"signed in ({d.get('client')}). Next: python3 qa.py playbook"); return
    key = json.load(open(CFG))["key"]
    _session(key)
    tool = a[0] if a[0].startswith("qa_") else "qa_" + a[0]
    args = json.loads(a[1]) if len(a) > 1 else {}
    r = _rpc(key, "tools/call", {"name": tool, "arguments": args})
    if "error" in r:
        print(json.dumps(r["error"])); return
    os.makedirs(SHOTS, exist_ok=True)
    for c in r.get("result", {}).get("content", []):
        if c.get("type") == "text":
            print(c["text"])
        elif c.get("type") == "image":
            p = os.path.join(SHOTS, f"{time.strftime('%H%M%S')}_{tool}.jpg"); open(p, "wb").write(base64.b64decode(c["data"]))
            print(f"[screenshot saved: {p} - open it to see the phone]")
if __name__ == "__main__":
    main()
'''

ADMIN = """<div class=dhead><div><p class=label>Admin</p><h1>Everything running</h1></div><p class=m id=asof></p></div>
<section><h2>From agents</h2><p class=m>Problems, missing tools and ideas sent with qa_feedback.</p><div id=fb><span class=empty>Loading…</span></div></section>
<section><h2>To agents</h2><p class=m>Shown to every agent of that client in qa_overview and qa_playbook.</p>
<form method=post action=/qa/admin/message><div class=field style="max-width:none"><input name=client placeholder="client (reframe) or * for all" style="max-width:220px;border-right:1px solid var(--rule)"><input name=text placeholder="Message to the agents" required><button>Send</button></div></form><div id=msgs></div></section>
<section><h2>Phones starting or live on Atelier</h2><div id=live><span class=empty>Loading…</span></div></section>
<section><h2>Every device-cloud session</h2><p class=m>Client portal runs and our own agents' runs on the shared LambdaTest account (one phone at a time).</p><div id=devs><span class=empty>Loading…</span></div></section>
<div id=clients></div>
<section><h2>Tool calls today</h2><p class=m>Every qa_* call by any agent: who, what, how long, what came back (typed text never logged).</p><div id=trace><span class=empty>Loading…</span></div></section>
<script>
const e=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const d16=s=>s?e(String(s).slice(0,16).replace('T',' '))+' UTC':'';
const t=(rows,cols)=>rows&&rows.length?'<div class=tbl><table><tr>'+cols.map(c=>'<th>'+c[0]+'</th>').join('')+'</tr>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+c[1](r)+'</td>').join('')+'</tr>').join('')+'</table></div>':'<span class=empty>None.</span>';
const st=s=>'<span class="pill '+e(s)+'">'+e(String(s||'').replace('_',' '))+'</span>';
function load(){fetch('/qa/api/admin').then(r=>r.json()).then(d=>{
 document.getElementById('asof').textContent='Updated '+new Date().toISOString().slice(11,19)+' UTC · refreshes every 30 s';
 document.getElementById('fb').innerHTML=t(d.feedback,[['Time',r=>d16(r.t)],['Client',r=>e(r.client)],['By',r=>e(r.by)],['Kind',r=>e(r.kind)],['Message',r=>e(r.text)],['Run',r=>e(r.run)]]);
 document.getElementById('msgs').innerHTML=t(d.messages,[['Time',r=>d16(r.t)],['To',r=>e(r.client)],['Message',r=>e(r.text)]]);
 document.getElementById('live').innerHTML=t([...(d.starting||[]).map(x=>({...x,name:'starting… '+x.since_s+' s'})),...(d.live||[])],[['Client',r=>e(r.client)],['By',r=>e(r.by)],['Run',r=>e(r.name)],['Device',r=>e(r.device)],['Started',r=>d16(r.started)]]);
 document.getElementById('devs').innerHTML=(d.error?'<p class="notice bad">'+e(d.error)+'</p>':'')+t(d.device_sessions,[['Started',r=>d16(r.created)],['Test',r=>e(r.name)],['Build',r=>e(r.build)],['Who',r=>e(r.who)],['Status',r=>st(r.status)],['Device',r=>e(r.device)],['s',r=>e(r.seconds)],['Video',r=>r.video?'<a href="'+e(r.video)+'">Watch</a>':'']]);
 document.getElementById('clients').innerHTML=Object.entries(d.clients||{}).map(([c,x])=>'<section><h2>'+e(c)+'</h2><p class=m>Users: '+x.users.map(u=>e(u.email)+(u.connected?' ✓':'')).join(', ')+' · app login '+(x.login_saved?'saved':'missing')+' · Bitrise '+(x.bitrise?'connected':'link import')+'</p>'+
  t(x.builds,[['Build',r=>'<strong>'+e(r.build)+'</strong>'],['Version',r=>e(r.version)],['Uploaded',r=>d16(r.uploaded)]])+'<h3 style="margin-top:18px;font-weight:400">Runs</h3>'+
  t(x.runs,[['Run',r=>e(r.name||r.id)],['Build',r=>e(r.build)],['By',r=>e(r.by)],['Status',r=>st(r.status)],['Outcome',r=>r.outcome?e(r.outcome.verdict)+(r.outcome.linear?' · <a href="'+e(r.outcome.linear)+'">Linear</a>':'')+(r.outcome.slack?' · <a href="'+e(r.outcome.slack)+'">Slack</a>':''):e(Object.entries(r.counts||{}).map(y=>y[1]+' '+y[0]).join(' · '))],['Flow',r=>r.share?'<a href="/qa/s/'+e(r.share)+'">Flow map</a>':''],['Started',r=>d16(r.started_utc)],['Video',r=>r.video_url?'<a href="'+e(r.video_url)+'">Watch</a>':'']])+'</section>').join('');
 document.getElementById('trace').innerHTML=t(d.trace,[['Time',r=>e((r.t||'').slice(11,19))],['By',r=>e(r.by)],['Tool',r=>'<code>'+e(r.tool)+'</code>'],['ms',r=>e(r.ms)],['Args',r=>'<code>'+e(JSON.stringify(r.args).slice(0,90))+'</code>'],['Result',r=>e((r.error||r.result||'').slice(0,110))]]);
}).catch(()=>{document.getElementById('asof').textContent='Could not load; retrying'})}
load(); setInterval(load,30000);
</script>"""


def make_router() -> Any:
    r = APIRouter()

    def me(req: Request) -> tuple[str, dict[str, Any]] | None:
        return _user_from_cookie(req.cookies.get("qa"))

    def _latest_build(match: str) -> str:
        try:
            return lt_builds(match)[0]["build"]
        except Exception:  # noqa: BLE001
            return "the latest build"

    def signed_in(email: str) -> RedirectResponse:
        resp = RedirectResponse("/qa", status_code=303)
        resp.set_cookie("qa", _cookie(email, _load()["secret"]), max_age=60 * 86400, httponly=True, secure=True, samesite="lax")
        return resp

    @r.get("/qa", response_class=HTMLResponse)
    def qa(req: Request) -> Any:
        u = me(req)
        if not u:
            return HTMLResponse(_page("Atelier QA", LOGIN.replace("{google}", GOOGLE_BLOCK.replace("{gcid}", GOOGLE_CLIENT_ID) if GOOGLE_CLIENT_ID else "").replace("{err}", "")))
        email, info = u
        cfg = _client_cfg(info["client"])
        host = req.headers.get("host", "atelier-sim.com")
        body = DASH
        for k, v in {"{client}": html.escape(info["client"]), "{email}": html.escape(email),
                     "{mcp}": html.escape(f"https://{host}/mcp?key={info['key']}"),
                     "{mcp_url}": html.escape(f"https://{host}/mcp?key={info['key']}"),
                     "{latest}": html.escape(str(_latest_build(cfg.get("match", info["client"])))),
                     "{bitrise_state}": "Connected. Your recent builds are listed below." if cfg.get("bitrise_token") else "Paste a personal access token to list your builds and send any of them to a device."}.items():
            body = body.replace(k, v)
        return HTMLResponse(_page("Atelier QA", body, signed_in=True))

    @r.get("/qa/join")
    def join(t: str = "") -> Any:
        for email, u in _load().get("users", {}).items():
            if t and u.get("invite") and hmac.compare_digest(u["invite"], t):
                return signed_in(email)
        return HTMLResponse(_page("Atelier QA", LOGIN.replace("{google}", GOOGLE_BLOCK.replace("{gcid}", GOOGLE_CLIENT_ID) if GOOGLE_CLIENT_ID else "").replace("{err}", "<p class='notice bad'>That link has expired. Enter your email for a new one.</p>")))

    @r.post("/qa/login")
    def login(email: str = Form(...), password: str = Form(...)) -> Any:
        u = _load().get("users", {}).get(email.lower().strip())
        if u and u.get("pw") and check_pw(password, u["pw"]):
            return signed_in(email.lower().strip())
        return HTMLResponse(_page("Atelier QA", LOGIN.replace("{google}", GOOGLE_BLOCK.replace("{gcid}", GOOGLE_CLIENT_ID) if GOOGLE_CLIENT_ID else "").replace("{err}", "<p class='notice bad'>Wrong email or password.</p>")), status_code=401)

    @r.post("/qa/google")
    async def google(req: Request) -> Any:
        """Google Identity Services ID token -> account (created on first sign-in for an allowed company domain)."""
        try:
            body = await req.json()
            from google.auth.transport import requests as grequests
            from google.oauth2 import id_token
            info = await asyncio.to_thread(id_token.verify_oauth2_token, body.get("credential", ""), grequests.Request(), GOOGLE_CLIENT_ID)
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": "Google sign-in failed. Try again."}, status_code=401)
        email = (info.get("email") or "").lower()
        client = client_for_email(email) if info.get("email_verified") else ""
        if not client:
            return JSONResponse({"ok": False, "error": f"{email} has no Atelier QA access yet. Ask us to add your company."}, status_code=403)
        with _LOCK:
            if email not in _load().get("users", {}):
                add_user(email, client)
        resp = JSONResponse({"ok": True})
        resp.set_cookie("qa", _cookie(email, _load()["secret"]), max_age=60 * 86400, httponly=True, secure=True, samesite="lax")
        return resp

    @r.post("/qa/email")
    def email_signin(req: Request, email: str = Form(...)) -> Any:
        email = email.lower().strip()
        client = client_for_email(email)
        sent = "<p class=notice>Check your inbox: if that address can use Atelier QA, a sign-in link is on its way.</p>"
        if client:
            with _LOCK:
                u = _load().get("users", {}).get(email)
                tok = add_user(email, (u or {}).get("client") or client)["invite"]
            host = req.headers.get("host", "atelier-sim.com")
            try:
                email_link(email, f"https://{host}/qa/join?t={tok}")
            except Exception as e:  # noqa: BLE001
                return HTMLResponse(_page("Atelier QA", LOGIN.replace("{google}", GOOGLE_BLOCK.replace("{gcid}", GOOGLE_CLIENT_ID) if GOOGLE_CLIENT_ID else "").replace("{err}", f"<p class='notice bad'>Could not send the email ({type(e).__name__}). Try again in a minute.</p>")), status_code=502)
        return HTMLResponse(_page("Atelier QA", LOGIN.replace("{google}", GOOGLE_BLOCK.replace("{gcid}", GOOGLE_CLIENT_ID) if GOOGLE_CLIENT_ID else "").replace("{err}", sent)))

    @r.get("/qa/logout")
    def logout() -> Any:
        resp = RedirectResponse("/qa", status_code=303)
        resp.delete_cookie("qa")
        return resp

    @r.post("/qa/logins")
    def save_login(req: Request, label: str = Form(...), email: str = Form(...), password: str = Form(...)) -> Any:
        u = me(req)
        if u and label.strip():
            with _LOCK:
                d = _load()
                c = d.setdefault("clients", {}).setdefault(u[1]["client"], {"match": u[1]["client"]})
                c.setdefault("logins", {})[label.strip()[:40]] = {"email": email.strip(), "password": password}
                _save(d)
        return RedirectResponse("/qa", status_code=303)

    @r.post("/qa/logins/delete")
    def delete_login(req: Request, label: str = Form(...)) -> Any:
        u = me(req)
        if u:
            with _LOCK:
                d = _load()
                d.get("clients", {}).get(u[1]["client"], {}).get("logins", {}).pop(label, None)
                _save(d)
        return RedirectResponse("/qa", status_code=303)

    @r.post("/qa/import")
    def import_link(req: Request, link: str = Form("")) -> Any:
        u = me(req)
        if u and "bitrise.io" in link:
            threading.Thread(target=import_install_link, args=(u[1]["client"], link.strip()), daemon=True).start()
        return RedirectResponse("/qa", status_code=303)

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
        out["running"] = [{"name": x["meta"].get("name"), "build": x["meta"].get("build"), "device": x["meta"].get("device"),
                           "started": x["meta"].get("started_utc")} for x in list(_SESS.values()) if x["client"] == c] + [
            {"name": "starting a phone…", "build": "", "device": st["device"],
             "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st["t0"]))}
            for st in list(_STARTING.values()) if st["client"] == c and not st.get("done")]
        out.pop("tests", None)
        out["setup"] = {"claude": bool(u[1].get("claude_connected"))}
        out["logins"] = [{"label": k, "email": v.get("email"), "first": i == 0} for i, (k, v) in enumerate(app_logins(c).items())]
        out["imports"] = sorted(_IMPORTS.get(c, {}).values(), key=lambda x: x.get("started", ""), reverse=True)[:5]
        if cfg.get("bitrise_token"):
            try:
                out["bitrise"] = bitrise_builds(cfg["bitrise_token"], 8)
            except Exception as e:  # noqa: BLE001
                out["bitrise_error"] = f"Bitrise error: {e!r}"[:200]
        else:
            out["bitrise_error"] = "Not connected."
        return JSONResponse(out)

    def is_admin(u: tuple[str, dict[str, Any]] | None) -> bool:
        return bool(u) and u[0] in _load().get("admins", [])

    @r.get("/qa/api/whoami")
    def whoami(req: Request) -> Any:
        """Which account a request's token maps to, and the token's sha256 (never the token): used to link a cloud
        environment's injected credential to an account."""
        auth = req.headers.get("authorization", "")
        tok = auth[7:].strip() if auth.startswith("Bearer ") else ""
        who = user_from_key(tok)
        return JSONResponse({"bearer_sha256": hashlib.sha256(tok.encode()).hexdigest() if tok else "",
                             "account": who[0] if who else None})

    @r.post("/qa/api/login")
    async def api_login(req: Request) -> Any:
        """Email + password -> the account's key, for agents using the command-line helper (/qa/cli.py)."""
        try:
            body = await req.json()
        except Exception:  # noqa: BLE001
            body = {}
        email = str(body.get("email", "")).lower().strip()
        u = _load().get("users", {}).get(email)
        if not u or not u.get("pw") or not check_pw(str(body.get("password", "")), u["pw"]):
            return JSONResponse({"error": "wrong email or password"}, status_code=401)
        return JSONResponse({"key": u["key"], "client": u.get("client")})

    @r.get("/qa/cli.py")
    def cli() -> Any:
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(CLI)

    @r.get("/qa/admin", response_class=HTMLResponse)
    def admin(req: Request) -> Any:
        u = me(req)
        if not is_admin(u):
            return RedirectResponse("/qa", status_code=303)
        return HTMLResponse(_page("Atelier QA admin", ADMIN, signed_in=True))

    @r.post("/qa/admin/message")
    def admin_message(req: Request, client: str = Form("*"), text: str = Form(...)) -> Any:
        u = me(req)
        if is_admin(u) and text.strip():
            post_message(client.strip() or "*", text.strip(), u[0])
        return RedirectResponse("/qa/admin", status_code=303)

    @r.get("/qa/api/admin")
    def admin_state(req: Request) -> Any:
        u = me(req)
        if not is_admin(u):
            return JSONResponse({"error": "admins only"}, status_code=403)
        d = _load()
        out: dict[str, Any] = {"clients": {}, "live": [], "starting": [], "trace": []}
        try:  # every phone on the device-cloud account: client portal runs and our own agents' runs alike
            r_ = requests.get(LT_SESSIONS, params={"limit": 60}, auth=_lt_auth(), timeout=30)
            out["device_sessions"] = [{"name": x.get("name"), "build": x.get("build_name"), "status": x.get("status_ind"),
                                       "device": f"{x.get('device')} iOS {x.get('version')}", "created": x.get("create_timestamp"),
                                       "seconds": x.get("duration"), "video": x.get("video_url"),
                                       "who": "client portal" if "portal" in (x.get("build_name") or "") else "internal agent"}
                                      for x in r_.json().get("data") or []]
        except Exception as e:  # noqa: BLE001
            out["device_sessions"] = []
            out["error"] = f"device cloud: {e!r}"[:160]
        for c, cfg in d.get("clients", {}).items():
            if c.startswith("_"):
                continue
            users = [{"email": e, "connected": bool(x.get("claude_connected"))} for e, x in d.get("users", {}).items() if x.get("client") == c]
            try:
                builds = lt_builds(cfg.get("match", c))[:6]
            except Exception:  # noqa: BLE001
                builds = []
            out["clients"][c] = {"users": users, "builds": builds, "runs": portal_runs(c)[:40],
                                 "login_saved": bool(cfg.get("logins")), "bitrise": bool(cfg.get("bitrise_token"))}
        out["live"] = [{"client": x["client"], "by": x.get("email"), "name": x["meta"].get("name"), "device": x["meta"].get("device"),
                        "started": x["meta"].get("started_utc")} for x in list(_SESS.values())]
        out["starting"] = [{"client": st["client"], "by": st["email"], "device": st["device"],
                            "since_s": round(time.time() - st["t0"])} for st in list(_STARTING.values()) if not st.get("done")]
        fp = _jsonl("feedback")
        out["feedback"] = [json.loads(line) for line in open(fp).readlines()[-50:]][::-1] if os.path.exists(fp) else []
        mp = _jsonl("messages")
        out["messages"] = [json.loads(line) for line in open(mp).readlines()[-20:]][::-1] if os.path.exists(mp) else []
        tf = f"{RUNS_DIR}/_trace/{time.strftime('%Y-%m-%d', time.gmtime())}.jsonl"
        if os.path.exists(tf):
            out["trace"] = [json.loads(line) for line in open(tf).readlines()[-80:]][::-1]
        return JSONResponse(out)

    @r.get("/qa/run/{rid}", response_class=HTMLResponse)
    def run(req: Request, rid: str) -> Any:
        u = me(req)
        base = f"{RUNS_DIR}/{u[1]['client']}/{rid}" if u else ""
        if not u or "/" in rid or ".." in rid or not os.path.isdir(base):
            return RedirectResponse("/qa", status_code=303)
        m = json.load(open(f"{base}/session.json"))
        if not m.get("share") and m.get("status") != "running":  # runs finished before share links existed
            m["share"] = secrets.token_urlsafe(16)
            json.dump(m, open(f"{base}/session.json", "w"), indent=1)
        notes = [json.loads(line) for line in open(f"{base}/log.jsonl") if '"kind": "note"' in line] if os.path.exists(f"{base}/log.jsonl") else []
        rows = "".join(f"<tr><td>{html.escape(n.get('item',''))}</td><td><span class='pill {html.escape(n.get('status',''))}'>{html.escape(n.get('status',''))}</span></td>"
                       f"<td>{html.escape(n.get('what',''))}<br><small>{html.escape(n.get('expected',''))}</small></td>"
                       f"<td>{'<img class=shot src=/qa/run/'+rid+'/'+html.escape(n['shot'])+'>' if n.get('shot') else ''}</td></tr>" for n in notes)
        vid = (f"<a class=btn href='/qa/s/{html.escape(m['share'])}'>Flow map and tickets</a> " if m.get("share") else "") + (
            f"<a class=btn href='{html.escape(m['video_url'])}'>Watch the session</a>" if m.get("video_url") else "<span class=empty>Video processing</span>")
        body = (f"<div class=dhead><div><p class=label><a href=/qa>← Builds and tests</a></p><h1>{html.escape(m.get('name') or rid)}</h1>"
                f"<p class=m>Build {html.escape(str(m.get('build')))} · {html.escape(m.get('device',''))} · {html.escape(m.get('started_utc','').replace('T',' ')[:16])} · by {html.escape(m.get('by',''))}</p></div>{vid}</div>" +
                (f"<section><p class=m>Ticket: " + (f"<a href='{html.escape(m['ticket'])}'>{html.escape(m['ticket'])}</a>" if str(m.get('ticket', '')).startswith('http') else html.escape(m.get('ticket', ''))) + "</p></section>" if m.get("ticket") else "") +
                f"<section><p class=lede>{html.escape(m.get('summary') or '')}</p><div class=tbl><table><tr><th>Item</th><th>Result</th><th>What happened / expected</th><th>Screen</th></tr>{rows}</table></div></section>")
        return HTMLResponse(_page("QA run", body, signed_in=True))

    def _by_share(token: str) -> tuple[str, str] | None:
        if not token or "/" in token or ".." in token:
            return None
        for c in (os.listdir(RUNS_DIR) if os.path.isdir(RUNS_DIR) else []):
            if c.startswith("_") or not os.path.isdir(f"{RUNS_DIR}/{c}"):
                continue
            for rid in os.listdir(f"{RUNS_DIR}/{c}"):
                try:
                    m = json.load(open(f"{RUNS_DIR}/{c}/{rid}/session.json"))
                except Exception:  # noqa: BLE001
                    continue
                if m.get("share") and hmac.compare_digest(m["share"], token):
                    return c, rid
        return None

    @r.get("/qa/s/{token}", response_class=HTMLResponse)
    def flow_page(token: str) -> Any:
        """The run's user flow map and its ticket handoffs; opens without signing in (the link is the access)."""
        hit = _by_share(token)
        if not hit:
            return HTMLResponse(_page("Not found", "<section><h1>This link is not valid.</h1></section>"), status_code=404)
        o = run_outputs(*hit)
        m = o["meta"]
        esc = html.escape
        cards = []
        for i, f in enumerate(o["flow"]):
            badges = "".join(f"<p><span class='pill {esc(n['status'])}'>{esc(n['status'])}</span> <strong>{esc(n['item'])}</strong>"
                             f"<br><small>{esc(n['what'])}</small></p>" for n in f["notes"])
            via = f"<p class=via>→ {esc(f['via'])}</p>" if f["via"] else ""
            cards.append(f"<div class=node>{via}<img class=shot src='/qa/s/{token}/{esc(f['shot'])}' alt='screen {i + 1}' loading=lazy>"
                         f"<p class=m>Screen {i + 1}</p>{badges}</div>")
        tix = "".join(f"<div class=ticket><h3><span class='pill {'fail' if t['severity'] == 'bug' else 'confusing'}'>{esc(t['severity'])}</span> {esc(t['title'])}</h3><pre id=t{i}>{esc(t['markdown'])}</pre>"
                      f"<button onclick=\"navigator.clipboard.writeText(document.getElementById('t{i}').textContent);this.textContent='Copied'\">Copy ticket</button></div>"
                      for i, t in enumerate(o["tickets"])) or "<p class=empty>No failures in this run.</p>"
        vid = f"<a class=btn href='{esc(m['video_url'])}'>Watch the session</a>" if m.get("video_url") else ""
        counts = " · ".join(f"{v} {k}" for k, v in (m.get("counts") or {}).items())
        body = (f"<style>.flow{{display:flex;gap:18px;overflow-x:auto;padding:8px 0 18px}}.node{{flex:0 0 220px}}.node img{{max-width:220px}}"
                f".via{{font-size:13px;color:var(--soft);margin:0 0 6px}}.ticket{{border:1px solid var(--rule);padding:16px;margin:12px 0}}"
                f".post{{white-space:pre-wrap;font:14px/1.6 var(--sans);background:var(--wash);padding:14px;border:1px solid var(--rule)}}.ticket pre{{white-space:pre-wrap;font:13px/1.5 ui-monospace,Menlo,monospace;background:var(--wash);padding:12px}}</style>"
                f"<div class=dhead><div><p class=label>User flow map</p><h1>{esc(m.get('name') or '')}</h1>"
                f"<p class=m>Build {esc(str(m.get('build')))} · {esc(m.get('device', ''))} · {esc(str(m.get('started_utc', '')).replace('T', ' ')[:16])} UTC"
                f"{' · ' + esc(counts) if counts else ''} · <a href='/qa/s/{token}/handoff'>Engineer handoff</a></p></div>{vid}</div>"
                + (f"<section><h2>Outcome</h2><p><strong>{esc(m['outcome'].get('verdict', ''))}</strong>"
                   + (f" · <a href='{esc(m['outcome']['linear'])}'>Linear ticket</a>" if m['outcome'].get('linear') else "")
                   + (f" · <a href='{esc(m['outcome']['slack'])}'>Slack post</a>" if m['outcome'].get('slack') else "")
                   + f"</p><pre class=post>{esc(m['outcome'].get('post') or '')}</pre></section>" if m.get("outcome") else
                   f"<section><h2>Result</h2><pre class=post>{esc(o['post']['text'])}</pre></section>") +
                f"<section><p class=lede>{esc(m.get('summary') or '')}</p><h2>Flow</h2><p class=m>Every screen the test reached, in order; "
                f"the arrow is the action that led there; findings sit on the screen where they happened.</p><div class=flow>{''.join(cards)}</div></section>"
                f"<section><h2>Tickets ({len(o['tickets'])})</h2><p class=m>One per failure or confusing finding, ready to paste or file in Linear.</p>{tix}</section>")
        return HTMLResponse(_page("User flow map", body))

    @r.get("/qa/s/{token}/handoff", response_class=HTMLResponse)
    def handoff_page(token: str) -> Any:
        """The engineer handoff (house style) for one run; opens without signing in (the link is the access)."""
        hit = _by_share(token)
        if not hit:
            return HTMLResponse(_page("Not found", "<section><h1>This link is not valid.</h1></section>"), status_code=404)
        o = run_outputs(*hit)
        m, esc = o["meta"], html.escape
        notes = [n for f in o["flow"] for n in f["notes"]]
        finds = [n for n in notes if n["status"] in ("fail", "confusing")]
        checks = "".join(f"<li><span class='pill {esc(n['status'])}'>{esc(n['status'])}</span> {esc(n['item'])}</li>"
                         for n in notes if n["status"] in ("pass", "fail", "confusing"))
        flow = "".join(f"<li>{esc(f['via'])}</li>" for f in o["flow"] if f.get("via"))
        cards = "".join(
            f"<div class=find><h3>{i}. {esc(n['item'])}{' (UX)' if n['status'] == 'confusing' else ''}</h3>"
            f"<div class=fgrid><img src='/qa/s/{token}/{esc(n['shot'])}' alt='screen' loading=eager>"
            f"<div><p><strong>Actual</strong><br>{esc(n['what'])}</p><p><strong>Expected</strong><br>{esc(n['expected'] or '(see ticket)')}</p>"
            f"<p><strong>Likely fix</strong><br>{esc(n['fix'] or '(not given)')}</p></div></div></div>"
            for i, n in enumerate(finds, 1)) or "<p class=empty>No engineer-actionable findings.</p>"
        body = (f"<style>.find{{border:1px solid var(--rule);padding:16px;margin:14px 0}}.fgrid{{display:grid;grid-template-columns:200px 1fr;gap:18px}}"
                f".fgrid img{{max-width:200px}}@media(max-width:600px){{.fgrid{{grid-template-columns:1fr}}}}#md{{display:none}}</style>"
                f"<div class=dhead><div><p class=label>Engineer handoff</p><h1>{esc(o['post']['headline'])}</h1>"
                f"<p class=m><strong>{esc(o['post']['verdict'])}</strong> · Build {esc(str(m.get('build')))} · {esc(m.get('device', ''))}</p></div>"
                f"<button class=btn onclick=\"navigator.clipboard.writeText(document.getElementById('md').textContent);this.textContent='Copied'\">Copy as Markdown</button></div>"
                f"<section><h2>Setup</h2><p class=m>Ticket: {esc(m.get('ticket') or '(none given)')} · "
                f"<a href='/qa/s/{token}'>User flow map</a>" + (f" · <a href='{esc(m['video_url'])}'>Video</a>" if m.get("video_url") else "") + "</p></section>"
                f"<section><h2>Tested flow</h2><ol>{flow}</ol></section><section><h2>Checks</h2><ul>{checks}</ul></section>"
                f"<section><h2>Findings ({len(finds)})</h2>{cards}</section><pre id=md>{esc(o['handoff'])}</pre>")
        return HTMLResponse(_page("Engineer handoff", body))

    @r.get("/qa/s/{token}/shots/{name}")
    def flow_shot(token: str, name: str) -> Any:
        hit = _by_share(token)
        p_ = f"{RUNS_DIR}/{hit[0]}/{hit[1]}/shots/{name}" if hit else ""
        if not hit or "/" in name or ".." in name or not os.path.exists(p_):
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(p_)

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
    if sys.argv[1:2] == ["add-client"]:  # add-client NAME DOMAIN [MATCH]: anyone at DOMAIN can sign up for NAME
        d = _load()
        if not d.get("secret"):
            d["secret"] = secrets.token_hex(16)
        c = d.setdefault("clients", {}).setdefault(sys.argv[2], {"match": sys.argv[4] if len(sys.argv) > 4 else sys.argv[2]})
        c["domains"] = sorted(set(c.get("domains", []) + [sys.argv[3].lower()]))
        _save(d)
        print(json.dumps(c))
    if sys.argv[1:2] == ["add"]:
        print(json.dumps(add_user(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)))
