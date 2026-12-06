"""One simulated user on one product, in one browser on our seed VMs (or Browserbase, see browser_backend).

The MCP client decides each action; this module opens the browser, runs the
action on the real page, and records every step into a normal StudyState so
the website's live page, report, and e2e2 gates read it unchanged.
"""

from __future__ import annotations

import asyncio
import re
import io
import ipaddress
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mvp.paths import MVP_RUNS_DIR

VIEWPORT = {"width": 1280, "height": 800}
# Whatever MCP client drives the session; no model is hardcoded.
DRIVER = os.environ.get("MVP_MCP_DRIVER", "mcp_client")
AGENT_ID = "t1__p1__product"
SITE_KEY = "product"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def max_steps() -> int:
    from mvp.sim_mcp import limits

    return int(limits.get("max_steps"))


def budget_s() -> int:
    from mvp.sim_mcp import limits

    return int(limits.get("budget_s"))


def idle_s() -> int:
    from mvp.sim_mcp import limits

    return int(limits.get("idle_s"))


def max_active() -> int:
    from mvp.sim_mcp import limits  # limits.json on main; env MVP_MCP_MAX_SESSIONS still overrides

    return int(limits.get("max_sessions"))


def max_per_client() -> int:
    from mvp.sim_mcp import limits  # env MVP_MCP_MAX_PER_CLIENT still overrides

    return int(limits.get("max_per_client"))


def is_anon(owner: str) -> bool:
    """Owner key of a caller that sent no bearer token (server._owner): 'anon:' + hash of its IP."""
    return str(owner or "").startswith("anon:")


# Final-page text kept for the judge. 1500 cut Tally's GDPR page just before "based in Belgium (EU)" (study
# f80f043a): on "find out X" tasks the answer is usually below the fold.
FINAL_DOM_CHARS = 8000


# A study cell whose browser failed to open (before any agent action) can be started this many times.
START_TRIES = 3


def max_cells() -> int:
    """Runs per study. 108 = the website's usual 6 personas x 6 tasks x 3 sites."""
    from mvp.sim_mcp import limits

    return int(limits.get("max_cells"))


class SessionError(Exception):
    """A request the client can fix (bad URL, unknown session, cap reached)."""


# ---------------------------------------------------------------- URL guard

# Social sign-in the simulated user must never use (signups are email only).
BLOCKED_SIGNIN_HOSTS = ("accounts.google.com", "github.com")


def blocked_signin(url: str, google_ok: bool = False) -> bool:
    """google_ok: this session may use the signups Google account (token callers only, see google_signin.py)."""
    host = (urlsplit(url or "").hostname or "").lower()
    if google_ok:
        from mvp.sim_mcp.google_signin import is_google_signin

        if is_google_signin(host):
            return False
    return any(host == h or host.endswith("." + h) for h in BLOCKED_SIGNIN_HOSTS)


# Webmail and third-party account sites a product's "open your inbox" buttons
# lead to. The simulated user must never sign in or create accounts there
# (Loop 12/13: UptimeRobot's "Open Yahoo Mail" button led the driver into
# Yahoo's account-creation form, typing the signup password).
BLOCKED_OFFSITE_HOSTS = (
    "mail.yahoo.com", "login.yahoo.com", "mail.google.com", "outlook.live.com",
    "login.live.com", "outlook.office.com", "outlook.office365.com", "mail.proton.me",
    "account.proton.me", "icloud.com", "mail.aol.com", "login.aol.com", "mail.zoho.com",
    "facebook.com", "twitter.com", "x.com", "linkedin.com",
    # The signups Google account's settings: no signup needs them, and an anonymous session must not be able to
    # change the password or second factor. Sign-in (accounts.google.com), Drive, Docs etc. stay open.
    "myaccount.google.com", "security.google.com", "passwords.google.com", "takeout.google.com",
    "payments.google.com", "pay.google.com", "admin.google.com",
)


def blocked_offsite(url: str, product_url: str = "") -> bool:
    host = (urlsplit(url or "").hostname or "").lower()
    if not host or (product_url and same_site(url, product_url)):
        return False
    return any(host == h or host.endswith("." + h) for h in BLOCKED_OFFSITE_HOSTS)


# Sign-in providers a product may hand the user to mid-task.
AUTH_HOSTS = (
    "login.microsoftonline.com",
    "appleid.apple.com",
    "auth0.com",
    "okta.com",
    "clerk.com",
    "clerk.accounts.dev",
)

_TWO_LEVEL_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "com.au", "net.au", "co.in", "co.jp", "com.br",
    "co.nz", "com.sg", "com.mx", "co.za", "vercel.app", "netlify.app", "github.io",
    "pages.dev", "web.app", "firebaseapp.com", "herokuapp.com", "onrender.com",
}


def registrable_domain(host: str) -> str:
    host = (host or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if ".".join(parts[-2:]) in _TWO_LEVEL_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def normalize_public_url(raw: str) -> str:
    """https URL on a public host. localhost / private IPs are unreachable from Browserbase."""
    url = (raw or "").strip()
    if not url:
        raise SessionError("product_url is required")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise SessionError("product_url must be http(s)")
    host = (parts.hostname or "").lower()
    if not host or "." not in host or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise SessionError(
            "product_url must be a public URL (the browser runs in the cloud and cannot reach localhost). "
            "Use a preview / staging deploy."
        )
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and _non_public_ip(ip):
        raise SessionError("product_url must be a public URL, not a private IP")
    if ip is None and resolves_non_public(host):
        raise SessionError("product_url must be a public URL; its hostname resolves to a private address")
    return url


def _non_public_ip(ip: Any) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified)


def resolves_non_public(host: str) -> bool:
    """True when the hostname resolves to any private / loopback / link-local address (unresolvable = False)."""
    import socket

    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return False
    for info in infos:
        try:
            if _non_public_ip(ipaddress.ip_address(str(info[4][0]).split("%")[0])):
                return True
        except ValueError:
            continue
    return False


def probe_reachable(url: str) -> None:
    """Refuse a site whose HTTPS certificate is invalid or whose host does not resolve.

    harmonizely.com serves a certificate for another name (study 008b395c); all 36 of its cells failed to open.
    Only TLS and DNS failures count: an HTTP error code from this server's network says little about a browser.
    """
    import httpx

    from mvp.sim_mcp import limits

    if not bool(limits.get("probe_sites")):
        return
    try:
        httpx.get(url, timeout=10, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 UserSim"})
    except httpx.ConnectError as exc:
        text = str(exc)
        if any(k in text for k in ("CERTIFICATE_VERIFY_FAILED", "certificate", "Name or service not known",
                                   "nodename nor servname", "getaddrinfo failed", "No address associated")):
            raise SessionError(f"{url} cannot be opened: {text.splitlines()[0][:160]}") from exc
    except Exception:  # noqa: BLE001  (timeouts, 4xx/5xx, odd servers: let the browser try)
        return


def same_site(url: str, product_url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if not host:
        return False
    if registrable_domain(host) == registrable_domain(urlsplit(product_url).hostname or ""):
        return True
    return any(host == h or host.endswith("." + h) for h in AUTH_HOSTS)


# ---------------------------------------------------------------- sessions


@dataclass
class SimSession:
    id: str
    study: Any
    product_url: str
    task: str
    persona: str
    client: str = ""
    # Fingerprint of the bearer token that started the session; only that caller may drive it.
    owner: str = ""
    bb: Any = None
    browser: Any = None
    context: Any = None
    page: Any = None
    new_page: Any = None
    step: int = 0
    started: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)
    closed: bool = False
    close_reason: str = ""
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # One cell (persona x task x site) of a multi-run study; "" = the one-run study.
    cell_id: str = ""
    # Signup state: one fresh alias inbox per session (mvp.signup_tools).
    inbox: Any = None
    identity: dict = field(default_factory=dict)
    mail_since: float = 0.0
    mail_seen: set = field(default_factory=set)
    mail_links: list = field(default_factory=list)
    mail_link_texts: dict = field(default_factory=dict)  # link -> anchor text in the mail
    signup_codes: list = field(default_factory=list)  # codes handed to the client; "used" once typed on the page
    typed_chars: str = ""  # alphanumerics typed since the first code arrived (split one-character boxes)
    sms_number: Any = None
    verify_nudged: bool = False  # usersim_finish already asked once to open the verification mail
    page_errors: list = field(default_factory=list)  # uncaught JS errors / console errors, newest last
    watched_pages: set = field(default_factory=set)
    # seed_vm: last good cookies/localStorage + URL, restored if the CDP connection to the seed drops mid-session.
    saved_state: Any = None
    last_url: str = ""
    reconnects: int = 0

    @property
    def agent_id(self) -> str:
        return self.cell_id or AGENT_ID

    @property
    def matrix(self) -> bool:
        return bool(self.cell_id)

    @property
    def row(self) -> dict[str, Any]:
        return self.study.live_sessions[self.agent_id]

    def rules(self) -> dict[str, Any]:
        return {
            "max_steps": max_steps(),
            "budget_s": budget_s(),
            "idle_timeout_s": idle_s(),
            "viewport": dict(VIEWPORT),
            "navigate_scope": f"{registrable_domain(urlsplit(self.product_url).hostname or '')} + sign-in providers",
        }

    def steps_left(self) -> int:
        return max(0, max_steps() - self.step)

    def seconds_left(self) -> int:
        return max(0, int(budget_s() - (time.time() - self.started)))


SESSIONS: dict[str, SimSession] = {}
_PW: Any = None
_PW_STARTED = 0.0
_PW_LOCK = asyncio.Lock()
# A dead driver fails every open session at once; each of them asks for a reset. One that started less than this many
# seconds ago is the replacement another session just made: keep it.
PW_FRESH_S = 10.0


async def _playwright() -> Any:
    global _PW, _PW_STARTED
    async with _PW_LOCK:
        if _PW is None:
            from playwright.async_api import async_playwright

            _PW = await async_playwright().start()
            _PW_STARTED = time.time()
        return _PW


async def _reset_playwright(*, keep_fresh: bool = False) -> None:
    """Drop the cached Playwright driver. If its node process dies, every connect_over_cdp fails with "the handler is
    closed" until the server restarts (Oct 23: all new sessions failed after a deploy). The next _playwright() starts a
    fresh driver. keep_fresh: leave a driver started in the last PW_FRESH_S seconds alone (another session's restart)."""
    global _PW
    async with _PW_LOCK:
        if keep_fresh and _PW is not None and time.time() - _PW_STARTED < PW_FRESH_S:
            return
        old, _PW = _PW, None
    if old is not None:
        try:
            await asyncio.wait_for(old.stop(), timeout=10)
        except Exception:  # noqa: BLE001
            pass


def _driver_dead(exc: BaseException) -> bool:
    text = repr(exc).lower()
    return any(k in text for k in ("handler is closed", "writeunixtransport", "connection closed", "target closed",
                                   "driver", "broken pipe", "browser has been closed"))


def same_owner(have: str | None, caller: str) -> bool:
    """Is the caller allowed to use what `have` created? Token callers: the same token fingerprint. Callers without
    a token: any caller without a token. Their key is a hash of the client IP, and many real clients (Cloudflare
    WARP, iCloud Private Relay, mobile carrier NAT, cloud agent egress pools) send consecutive requests from
    different IPs, so an exact-IP match made a study or session vanish one call after it was created (Oct 18 e2e:
    start_study from 104.28.217.48, start_session from 104.28.249.47 -> "unknown study_id"). For sessions the
    session_id itself is the credential: a random 128-bit id returned only to its creator. The per-IP caps still
    use the exact IP key."""
    if have is None:
        return False
    return have == caller or (is_anon(have) and is_anon(caller))


def get_session(session_id: str, owner: str | None = None) -> SimSession:
    """owner: the caller's owner key (see same_owner). Another caller's session looks unknown."""
    sim = SESSIONS.get(session_id or "")
    if sim is None or (owner is not None and not same_owner(sim.owner, owner)):
        raise SessionError(f"unknown session_id {session_id!r}")
    return sim


# Outside the app directory: each deploy replaces /opt/usersim/app (and its mvp/runs), so accounts saved there were
# lost on the next deploy. Falls back to the runs dir where /var/lib is not writable (dev boxes, tests).
ACCOUNTS_DIR: Path | None = None
ACCOUNT_TTL_S = 30 * 86400


def _accounts_dir() -> Path:
    global ACCOUNTS_DIR
    if ACCOUNTS_DIR is None:
        for cand in (Path(os.environ.get("MVP_MCP_ACCOUNTS_DIR") or "/var/lib/usersim/mcp_accounts"), MVP_RUNS_DIR / "_mcp_accounts"):
            try:
                cand.mkdir(parents=True, exist_ok=True)
                os.chmod(cand, 0o700)
                ACCOUNTS_DIR = cand
                break
            except OSError:
                continue
        else:
            ACCOUNTS_DIR = MVP_RUNS_DIR / "_mcp_accounts"
    return ACCOUNTS_DIR


def _account_file(session_id: str) -> Path:
    import hashlib

    return _accounts_dir() / (hashlib.sha256((session_id or "").encode()).hexdigest()[:40] + ".json")


def save_account(sim: "SimSession") -> None:
    """Keep the account a session signed up with, so same_account_as still works after a server restart.

    Oct 18: sessions live in memory, so a deploy between a signup cell and its later cells lost the account
    (KanbanFlow rerun). Stored on the server's own disk only, keyed by a hash of the session id (the credential),
    mode 600, never served; expires after 30 days.
    """
    import json as _json

    if sim.inbox is None or not sim.identity:
        return
    try:
        _accounts_dir().mkdir(parents=True, exist_ok=True)
        path = _account_file(sim.id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(_json.dumps({"address": sim.inbox.address, "identity": dict(sim.identity), "owner": sim.owner,
                                    "host": urlsplit(sim.product_url).hostname or "", "agent_id": sim.agent_id,
                                    "ts": time.time()}))
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    except OSError as exc:
        print(f"[sim_mcp] could not save account for reuse: {exc!r}", flush=True)


def _host_account_file(host: str) -> Path:
    import hashlib

    return _accounts_dir() / ("host_" + hashlib.sha256(registrable_domain(host).encode()).hexdigest()[:32] + ".json")


def save_host_account(sim: "SimSession") -> None:
    """Remember the verified account a no-plus (dot-variant) signup created on this site.

    Gmail delivers every dot-variant to one inbox and many sites treat them as ONE address, so the site can only ever hold
    one account for it: Oct 23 Smartsheet answered later signups with 500 / "already exists" and never mailed again
    (the first account lives in its EU data region). Later no_plus requests for the site get this account to log in to.
    Same disk, mode 600 and 30-day expiry as save_account; keyed by site, not by session id."""
    import json as _json

    if sim.inbox is None or not sim.identity or "+" in sim.inbox.address:
        return
    try:
        _accounts_dir().mkdir(parents=True, exist_ok=True)
        path = _host_account_file(urlsplit(sim.product_url).hostname or "")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(_json.dumps({"address": sim.inbox.address, "identity": dict(sim.identity), "owner": sim.owner,
                                    "host": urlsplit(sim.product_url).hostname or "", "ts": time.time()}))
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    except OSError as exc:
        print(f"[sim_mcp] could not save host account: {exc!r}", flush=True)


def load_host_account(host: str) -> dict[str, Any] | None:
    import json as _json

    try:
        data = _json.loads(_host_account_file(host).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or time.time() - float(data.get("ts") or 0) > ACCOUNT_TTL_S:
        return None
    return data


def load_account(session_id: str, owner: str | None) -> dict[str, Any] | None:
    """The saved account of an earlier (possibly pre-restart) session, or None. Same owner rule as get_session."""
    import json as _json

    try:
        data = _json.loads(_account_file(session_id).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or time.time() - float(data.get("ts") or 0) > ACCOUNT_TTL_S:
        return None
    if owner is not None and not same_owner(str(data.get("owner") or ""), owner):
        return None
    return data


def study_owner(study: Any) -> str | None:
    """Token fingerprint of the caller that created an MCP study (StudyState or its dict); None if not recorded."""
    rows = study.get("live_sessions") if isinstance(study, dict) else getattr(study, "live_sessions", None)
    # StudyState keeps live_sessions as a dict; a study loaded back from disk or GCS has it as a list.
    for row in (rows.values() if isinstance(rows, dict) else rows or []):
        if isinstance(row, dict) and "mcp_owner" in row:
            return str(row["mcp_owner"])
    return None


def owns_study(study: Any, owner: str) -> bool:
    backend = study.get("backend") if isinstance(study, dict) else getattr(study, "backend", "")
    return backend == "mcp" and same_owner(study_owner(study), owner)


def _active() -> list[SimSession]:
    return [s for s in SESSIONS.values() if not s.closed]


def _now() -> str:
    from mvp.study import _now as study_now

    return study_now()


def _new_study(product_url: str, task: str, persona: str) -> Any:
    from mvp.study import create_study

    host = registrable_domain(urlsplit(product_url).hostname or "") or product_url
    study = create_study(product_url, persona)
    study.driver = DRIVER
    study.backend = "mcp"
    study.skip_competitors = True
    study.study_mode = "single"
    study.product_name = host
    study.status = "running"
    study.phase = "Opening the live page"
    study.personas = [{"id": "p1", "name": "Simulated user", "bio": persona}]
    study.tasks = [
        {
            "id": AGENT_ID,
            "persona_id": "p1",
            "title": task[:80],
            "prompt": task,
            "site_url": product_url,
            "site_key": SITE_KEY,
            "site_label": host,
        }
    ]
    created = time.time()
    study.live_sessions[AGENT_ID] = {
        "agent_id": AGENT_ID,
        "persona_id": "p1",
        "persona_name": "Simulated user",
        "persona_bio": persona,
        "task_id": AGENT_ID,
        "task_title": task[:80],
        "task_prompt": task,
        "site_key": SITE_KEY,
        "site_url": product_url,
        "site_label": host,
        "status": "starting",
        "trace": [],
        "num_steps": 0,
        "live_active": False,
        "created_at": _now(),
        "created_at_ts": created,
        "live_thoughts": [{"at": _now(), "text": f"Opening {host}…", "kind": "status"}],
        "last_action": f"Opening {product_url}…",
        "driver": DRIVER,
    }
    from mvp.study import log_activity

    log_activity(study, "agents", f"MCP simulated user ({DRIVER}) opening {product_url}")
    return study


# ---------------------------------------------------------------- multi-run studies

def _site_name(url: str) -> str:
    host = registrable_domain(urlsplit(url).hostname or "") or url
    return host.split(".")[0].capitalize()


def _resolve_favors(raw: Any, sites: list[str]) -> str:
    """Which site a persona/task is aimed at: a URL, a host or a name -> that site's URL (or "")."""
    want = str(raw or "").strip().lower()
    if not want:
        return ""
    for url in sites:
        host = registrable_domain(urlsplit(url).hostname or "")
        if want in {url.lower(), host, _site_name(url).lower()} or registrable_domain(urlsplit(want if "://" in want else "https://" + want).hostname or "") == host:
            return url
    return ""


def create_matrix_study(
    *,
    product_url: str,
    competitors: list[str],
    personas: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    owner: str = "",
    _skip_e2e_check: bool = False,
) -> Any:
    """One website-shaped study: every persona x every task on the product and each competitor.

    Each cell is run later by its own MCP session (start_session with study_id + cell_id).
    When the last cell ends, the website's own end-of-study pipeline writes the report.
    """
    from mvp.e2e_study import E2E_DOC
    from mvp.fast_plan import PERSONA_COUNT, RIVAL_COUNT, TASK_COUNT
    from mvp.study import create_study, expand_full_matrix, log_activity

    url = normalize_public_url(product_url)
    if not _skip_e2e_check:
        if len(competitors or []) != RIVAL_COUNT:
            raise SessionError(
                f"need exactly {RIVAL_COUNT} competitors (3 products total); got {len(competitors or [])}. See {E2E_DOC}."
            )
        if len(personas or []) != PERSONA_COUNT:
            raise SessionError(
                f"need exactly {PERSONA_COUNT} personas; got {len(personas or [])}. See {E2E_DOC}."
            )
        if len(tasks or []) != TASK_COUNT:
            raise SessionError(f"need exactly {TASK_COUNT} tasks; got {len(tasks or [])}. See {E2E_DOC}.")
    rivals: list[str] = []
    for raw in competitors or []:
        c = normalize_public_url(str(raw))
        if registrable_domain(urlsplit(c).hostname or "") == registrable_domain(urlsplit(url).hostname or ""):
            raise SessionError(f"competitor {c} is the same site as the product")
        if c not in rivals:
            rivals.append(c)
    sites = [url, *rivals]
    for site in sites:
        probe_reachable(site)
    people: list[dict[str, Any]] = []
    for i, p in enumerate(personas or [], start=1):
        p = p if isinstance(p, dict) else {"bio": str(p)}
        bio = " ".join(str(p.get("bio") or p.get("persona") or "").split())[:600]
        name = " ".join(str(p.get("name") or f"User {i}").split())[:40]
        if not bio:
            raise SessionError(f"persona {i} needs a bio")
        people.append({"id": f"p{i}", "name": name, "role": str(p.get("role") or "")[:80], "bio": bio, "favors": _resolve_favors(p.get("favors"), sites)})
    jobs: list[dict[str, Any]] = []
    for i, t in enumerate(tasks or [], start=1):
        t = t if isinstance(t, dict) else {"prompt": str(t)}
        prompt = " ".join(str(t.get("prompt") or t.get("task") or "").split())[:600]
        if not prompt:
            raise SessionError(f"task {i} needs a prompt")
        jobs.append({"id": f"t{i}", "title": str(t.get("title") or prompt)[:80], "prompt": prompt, "favors": _resolve_favors(t.get("favors"), sites)})
    if not people or not jobs:
        raise SessionError(f"a study needs {PERSONA_COUNT} personas and {TASK_COUNT} tasks. See {E2E_DOC}.")
    n = len(people) * len(jobs) * len(sites)
    if n > max_cells():
        raise SessionError(f"{n} runs is over the {max_cells()}-run limit for one study")
    if is_anon(owner):
        from mvp.sim_mcp import limits

        cap = int(limits.get("anon_max_cells_per_study"))
        if n > cap:
            raise SessionError(f"cap anon_max_cells_per_study: {n} runs is over the {cap}-run limit for one study without a "
                               "token; use fewer personas, tasks or competitors")

    study = create_study(url, people[0]["bio"])
    study.driver = DRIVER
    study.backend = "mcp"
    if not rivals:
        raise SessionError(f"comparison studies need {RIVAL_COUNT} competitors. See {E2E_DOC}.")
    study.study_mode = "compare"
    study.product_name = _site_name(url)
    study.competitors = rivals
    study.competitor_names = {c: _site_name(c) for c in rivals}
    study.personas = people
    study.plan_personas = [dict(p) for p in people]
    study.task_specs = [{"prompt": t["prompt"], "favors": t["favors"]} for t in jobs]
    study.tasks = expand_full_matrix(jobs, people, product_url=url, competitors=rivals)
    for t in study.tasks:
        if t["site_key"] != "product":
            t["site_label"] = _site_name(t["site_url"])
    study.status = "running"
    study.phase = f"Waiting for {len(study.tasks)} simulated users"
    by_id = {p["id"]: p for p in people}
    created = time.time()
    for t in study.tasks:
        who = by_id[t["persona_id"]]
        study.live_sessions[t["id"]] = {
            "agent_id": t["id"],
            "persona_id": who["id"],
            "persona_name": who["name"],
            "persona_bio": who["bio"],
            "task_id": t["id"],
            "task_title": t.get("title") or t["prompt"][:80],
            "task_prompt": t["prompt"],
            "site_key": t["site_key"],
            "site_url": t["site_url"],
            "site_label": t.get("site_label") or "Product",
            "status": "queued",
            "trace": [],
            "num_steps": 0,
            "live_active": False,
            "created_at": _now(),
            "created_at_ts": created,
            "live_thoughts": [],
            "last_action": "Waiting for a simulated user",
            "driver": DRIVER,
            "mcp_owner": owner,
        }
    log_activity(
        study,
        "plan",
        f"MCP study: {len(people)} users × {len(jobs)} tasks × {len(sites)} sites = {len(study.tasks)} runs",
    )
    return study


def matrix_phase(study: Any) -> str:
    rows = list(study.live_sessions.values())
    done = sum(1 for r in rows if r.get("status") in {"complete", "done", "error", "skipped"})
    running = sum(1 for r in rows if r.get("status") in {"starting", "running"})
    return f"{done}/{len(rows)} runs done · {running} simulated users working"


def cells_of(study: Any) -> list[dict[str, Any]]:
    """What a client needs to start each cell."""
    out = []
    for t in study.tasks:
        row = study.live_sessions.get(t["id"]) or {}
        out.append(
            {
                "cell_id": t["id"],
                "site": t["site_url"],
                "site_name": row.get("site_label") or "",
                "persona_name": row.get("persona_name"),
                "persona": row.get("persona_bio"),
                "task": t["prompt"],
                "status": row.get("status"),
            }
        )
    return out


def browser_backend() -> str:
    """limits.json browser_backend: "seed_vm" (default) or "browserbase" (fallback only)."""
    from mvp.sim_mcp import limits

    val = str(limits.get("browser_backend") or "seed_vm").strip().lower()
    return "browserbase" if val == "browserbase" else "seed_vm"


def _create_seed(study_id: str, prefer: str = "", engine: str = "") -> Any:
    from mvp.sim_mcp import seed_backend

    if engine:
        try:
            return seed_backend.acquire(prefer=prefer, engine=engine, wait_s=20)
        except (seed_backend.NoSeeds, seed_backend.SeedsBusy) as exc:
            print(f"[seed] {engine} unavailable for this session ({exc}); using the default engine", flush=True)
            prefer = ""
    return seed_backend.acquire(prefer=prefer)


def _saved_account_for(sim: SimSession) -> tuple[dict[str, Any] | None, str]:
    """(saved signed-in entry for this cell's site, preferred seed endpoint). None when the feature is off, the task is
    the signup itself, or there is no live saved state. Blocking (GCS): call in a thread."""
    from mvp.sim_mcp import site_states

    from_gate = (getattr(sim, "row", None) or {}).get("gate") == "signed_in" if getattr(sim, "matrix", False) else False
    if not site_states.enabled() or not (from_gate or site_states.eligible(sim.task)):
        return None, ""
    domain = site_states.domain_of(sim.product_url)
    entry = site_states.load(domain)
    if not entry:
        return None, ""
    from mvp.sim_mcp import limits

    from mvp.sim_mcp import seed_backend

    return entry, site_states.seed_endpoint(str(entry.get("seed") or ""), seed_backend.endpoints())


def _google_state_for(sim: SimSession) -> dict[str, Any] | None:
    """The signups Google session for this cell, or None (anonymous caller, feature off, no state). Blocking (GCS)."""
    from mvp.sim_mcp import google_signin

    if not google_signin.allowed_for(getattr(sim, "owner", "")):
        return None
    return google_signin.load()


def _create_bb(study_id: str) -> Any:
    from capability.browserbase_client import create_session, study_session_owner

    # Same Browserbase flags as the website's signup sessions (browser_agent._product_session_call_kwargs):
    # residential proxies + Browserbase's built-in captcha solving. create_session walks down the ladder.
    from mvp.sim_mcp import limits

    on = bool(limits.get("bb_proxies"))
    return create_session(
        proxies=on,
        keep_alive=False,
        solve_captchas=on,
        advanced_stealth=False,
        owner=study_session_owner(),
        study_id=study_id,
        priority=0,
        wait_s=60,
    )


def _check_capacity(client: str, owner: str = "") -> None:
    active = _active()
    if len(active) >= max_active():
        raise SessionError("UserSim is at its simulated-user limit right now; try again in a few minutes")
    if is_anon(owner):
        from mvp.sim_mcp import limits

        cap = int(limits.get("anon_max_concurrent_sessions_per_ip"))
        if sum(1 for s in active if s.owner == owner) >= cap:
            raise SessionError(f"cap anon_max_concurrent_sessions_per_ip: this client IP already has {cap} open browser "
                               "sessions (the limit without a token); finish one with usersim_finish first")
        return
    if client and sum(1 for s in active if s.client == client) >= max_per_client():
        raise SessionError("this client already has the maximum number of open sessions; finish one first")


def _cell_session(study_id: str, cell_id: str, client: str, owner: str = "") -> SimSession:
    from mvp.study import STUDIES

    study = STUDIES.get(study_id or "")
    if study is None or not owns_study(study, owner):
        raise SessionError(f"unknown study_id {study_id!r}")
    row = study.live_sessions.get(cell_id or "")
    if row is None:
        raise SessionError(f"unknown cell_id {cell_id!r} for this study")
    if row.get("blocked_at_signup"):
        raise SessionError(f"not run: {row['blocked_at_signup']}. This is a finding about the site, recorded in the "
                           "report; do not retry this cell")
    if row.get("status") != "queued":
        raise SessionError(f"cell {cell_id} was already run (status {row.get('status')})")
    if study.status != "running":
        raise SessionError(f"study is {study.status}")
    from mvp.sim_mcp import signup_gate

    try:
        signup_gate.admit(study, row)
    except signup_gate.Held as exc:
        # 'busy' + 'retry': clients (scripts/mcp_study_runner.py) wait and call again; the cell stays queued.
        raise SessionError(f"busy: {exc}. The cell is still queued: call usersim_start_session again in "
                           f"~{signup_gate.HOLD_RETRY_S} s") from None
    except signup_gate.Blocked as exc:
        raise SessionError(f"not run: {exc}. This is a finding about the site, recorded in the report") from None
    _check_capacity(client, owner)
    row["status"] = "starting"
    row["live_thoughts"] = [{"at": _now(), "text": f"Opening {row['site_label']}…", "kind": "status"}]
    persona = f"{row['persona_name']}: {row['persona_bio']}"
    return SimSession(
        id=uuid.uuid4().hex,
        study=study,
        product_url=row["site_url"],
        task=row["task_prompt"],
        persona=persona,
        client=client,
        owner=owner,
        cell_id=cell_id,
    )


async def start_session(
    *,
    product_url: str = "",
    task: str = "",
    persona: str = "",
    client: str = "",
    study_id: str = "",
    cell_id: str = "",
    owner: str = "",
) -> SimSession:
    """One simulated user. With study_id + cell_id it runs that cell of a multi-run study;
    otherwise it creates a one-run study from product_url, task and persona."""
    if study_id or cell_id:
        sim = _cell_session(study_id, cell_id, client, owner)
        url = sim.product_url
    else:
        url = normalize_public_url(product_url)
        task = (task or "").strip()
        persona = (persona or "").strip()
        if not task:
            raise SessionError("task is required")
        if not persona:
            raise SessionError("persona is required")
        _check_capacity(client, owner)
        study = _new_study(url, task[:2000], persona[:2000])
        study.live_sessions[AGENT_ID]["mcp_owner"] = owner
        sim = SimSession(id=uuid.uuid4().hex, study=study, product_url=url, task=task, persona=persona, client=client,
                         owner=owner)
    if browser_backend() == "seed_vm" and seed_forbidden_host(urlsplit(url).hostname or ""):
        if sim.matrix:
            sim.row.update(status="queued")
        raise SessionError(f"{urlsplit(url).hostname} cannot be opened from UserSim's browsers")
    SESSIONS[sim.id] = sim
    try:
        await _open_browser_retrying_dead_driver(sim)
        await _wait_rendered(sim.page)
        await record_step(sim, kind="open", action_text=f"Opened {url}", args={"url": url}, thought="")
        await save_seed_state(sim)
    except Exception as exc:
        from mvp.sim_mcp.seed_backend import SeedsBusy

        if isinstance(exc, SeedsBusy):
            # Not a failure of the cell: every seed slot is taken. Free nothing-yet-opened state and queue it again.
            if sim.matrix:
                await close(sim, reason="All seed browsers busy")
                sim.row.update(status="queued", live_active=False, trace=[], num_steps=0, error="")
            else:
                await close(sim, reason="All seed browsers busy", status="error")
            raise SessionError(f"all UserSim browsers are busy ({exc}). "
                               + ("The cell is still queued: " if sim.matrix else "")
                               + "call usersim_start_session again in ~30 s") from exc
        if getattr(sim.bb, "backend", "") == "seed_vm":
            from mvp.sim_mcp.seed_backend import mark_unhealthy

            mark_unhealthy(sim.bb.endpoint)  # re-probe this seed before the next user is sent there
        if sim.matrix:
            row = sim.row
            fails = int(row.get("start_failures") or 0) + 1
            row["start_failures"] = fails
            row["last_start_error"] = f"{exc!r}"[:300]
            if fails < START_TRIES:
                # Nothing ran yet: free the browser and put the cell back in the queue so it can be retried
                # (it used to stay 'error' and every retry said "already run"; study 008b395c).
                await close(sim, reason=f"Browser failed to open: {exc!r}"[:300])
                row.update(status="queued", live_active=False, trace=[], num_steps=0, error="")
                raise SessionError(f"could not open {url}: {str(exc).splitlines()[0][:160]}. The cell is still queued: "
                                   f"call usersim_start_session again in ~30 s (attempt {fails} of {START_TRIES})") from exc
        await close(sim, reason=f"Browser failed to open: {exc!r}"[:300], status="error")
        raise
    asyncio.get_running_loop().create_task(_reaper(sim))
    return sim


async def _connect(pw: Any, slot: Any, url: str = "") -> Any:
    """Connect to the slot's browser: Camoufox seeds are Playwright servers (firefox.connect over ws://; the client
    and server Playwright versions must match), Chromium seeds and Browserbase speak CDP."""
    url = url or slot.connect_url
    if getattr(slot, "engine", "chromium") == "camoufox":
        return await pw.firefox.connect(url, timeout=30000)
    return await pw.chromium.connect_over_cdp(url, timeout=30000)


def _is_chromium(page: Any) -> bool:
    try:
        return page.context.browser.browser_type.name == "chromium"
    except Exception:  # noqa: BLE001
        return False


async def _discard_browser(sim: SimSession) -> None:
    """Drop a half-opened browser (and its seed slot) without touching the cell's state, so the open can be retried."""
    for obj in (sim.context, sim.browser):
        try:
            if obj is not None:
                await asyncio.wait_for(obj.close(), timeout=5)
        except Exception:  # noqa: BLE001
            pass
    if getattr(sim.bb, "backend", "") == "seed_vm":
        from mvp.sim_mcp import seed_backend

        seed_backend.release(sim.bb)
    sim.bb = sim.browser = sim.context = sim.page = sim.new_page = None
    sim.watched_pages = set()


async def _open_browser_retrying_dead_driver(sim: SimSession) -> None:
    """The Playwright driver is one node process shared by every session. When it dies ("Connection closed while
    reading from the driver"; Nov 17 Asana study 42a925dd: an assertion in _CRBrowser._onAttachedToTarget on a Chrome
    extension service_worker) every open fails until it is restarted. Restart it and retry the open once instead of
    failing the cell."""
    try:
        await _open_browser(sim)
    except Exception as exc:  # noqa: BLE001
        if not _driver_dead(exc):
            raise
        print(f"[mcp {sim.id[:8]}] playwright driver died while opening ({exc!r}"[:200] + "); restarting it and retrying",
              flush=True)
        await _discard_browser(sim)
        await _reset_playwright(keep_fresh=True)
        sim.row["driver_restarts"] = int(sim.row.get("driver_restarts") or 0) + 1
        await _open_browser(sim)


V3_ACTION_HOOK = """(() => {
  if (window.top !== window) return;
  const seen = (o) => { try { if (o && o.action) Object.defineProperty(window, '__usersimV3Action', {value: String(o.action), configurable: true}); } catch (e) {} };
  const wrapExec = (g) => {
    for (const t of [g, g && g.enterprise]) {
      if (t && typeof t.execute === 'function' && !t.execute.__usersim) {
        const e = t.execute; const w = function (k, o) { seen(o); return e.apply(this, arguments); }; w.__usersim = true; t.execute = w;
      }
    }
  };
  const wrapReady = (g) => {
    if (!g || typeof g.ready !== 'function' || g.ready.__usersim) return;
    const r = g.ready; const w = function (fn) { return r.call(this, function () { wrapExec(window.grecaptcha); return fn.apply(this, arguments); }); };
    w.__usersim = true; g.ready = w;
  };
  let cur;
  try {
    Object.defineProperty(window, 'grecaptcha', {configurable: true, enumerable: true,
      get() { return cur; }, set(v) { cur = v; wrapReady(v); wrapExec(v); }});
  } catch (e) {}
  const t = setInterval(() => { if (cur) { wrapReady(cur); wrapExec(cur); } }, 25);
  setTimeout(() => clearInterval(t), 30000);
})();"""


async def _open_browser(sim: SimSession) -> None:
    from mvp.a11y_agent import apply_gate_fields

    t0 = time.time()
    seed = browser_backend() == "seed_vm"
    saved, prefer = (await asyncio.to_thread(_saved_account_for, sim)) if seed else (None, "")
    from mvp.sim_mcp import google_signin as _gs

    google_allowed = seed and _gs.allowed_for(getattr(sim, "owner", ""))
    google = (await asyncio.to_thread(_google_state_for, sim)) if google_allowed and _gs.state_uri() else None
    engine = ""
    if google_allowed:
        from mvp.sim_mcp import limits as _L, seed_backend, site_states

        # Google challenges Camoufox (Firefox) on datacenter IPs with a reCAPTCHA it won't accept; real Chrome signs in.
        engine = str(_L.get("google_signin_engine") or "").strip().lower()
        if engine not in ("chromium", "camoufox") or engine == seed_backend.browser_engine():
            engine = ""
        if google and not prefer:
            prefer = site_states.seed_endpoint(str(google.get("seed") or ""), seed_backend.endpoints(engine))
    if seed:
        sim.bb = await asyncio.to_thread(_create_seed, sim.study.id, prefer, engine)
    else:
        sim.bb = await asyncio.to_thread(_create_bb, sim.study.id)
    ready = time.time()
    pw = await _playwright()
    try:
        sim.browser = await _connect(pw, sim.bb)
    except Exception as exc:  # noqa: BLE001
        if not _driver_dead(exc):
            raise
        print(f"[mcp {sim.id[:8]}] playwright driver is dead ({exc!r}); restarting it", flush=True)
        await _reset_playwright(keep_fresh=True)
        pw = await _playwright()
        sim.browser = await _connect(pw, sim.bb)
    if seed:
        state = (saved or {}).get("storage_state")
        if google_allowed:
            sim.row["google_signin"] = {"seed": (google or {}).get("seed"), "saved_at": (google or {}).get("saved_at"),
                                        "state": bool(google), "on_its_seed": bool(prefer) and sim.bb.endpoint == prefer}
        if google:
            state = _gs.merge(state, google["storage_state"])
        await _new_seed_context(sim, storage_state=state)
        sim.row["browser_backend"] = "seed_vm"
        sim.row["seed"] = sim.bb.seed_label
        sim.row["browser_engine"] = sim.bb.engine
        if state:
            sim.saved_state = state  # a dropped connection restores the signed-in state too
        if saved:
            sim.row["saved_account"] = {"domain": saved.get("domain"), "seed": saved.get("seed"),
                                        "saved_at": saved.get("saved_at"), "source": saved.get("source"),
                                        "address": saved.get("address"), "study_id": saved.get("study_id"),
                                        "on_saving_seed": bool(prefer) and sim.bb.endpoint == prefer}
    else:
        sim.context = sim.browser.contexts[0] if sim.browser.contexts else await sim.browser.new_context()
        sim.page = sim.context.pages[0] if sim.context.pages else await sim.context.new_page()
        await _wire_context(sim)
    await _publish_live_view(sim)
    start_url = sim.product_url
    if sim.row.get("saved_account"):
        from mvp.sim_mcp import site_states

        start_url = site_states.app_url_for(saved, site_states.domain_of(sim.product_url)) or sim.product_url
        sim.row["saved_account"]["start_url"] = start_url
    try:
        await sim.page.goto(start_url, wait_until="domcontentloaded", timeout=25000)
    except Exception as exc:  # noqa: BLE001
        # A slow page that committed is still usable; nothing at all is not.
        if not (sim.page.url or "").startswith("http"):
            raise
        print(f"[mcp {sim.id[:8]}] goto slow: {exc!r}", flush=True)
    await _settle(sim.page)
    if sim.row.get("saved_account"):
        await _check_saved_session(sim)
    opened = time.time()
    row = sim.row
    row["status"] = "running"
    if registrable_domain(urlsplit(sim.page.url or "").hostname or "") != registrable_domain(urlsplit(sim.product_url).hostname or ""):
        # The site itself redirected the server's first load before any agent action (teable.io -> teable.ai,
        # study e7c5d942). Proof treats that landing page as the product.
        row["opening_redirect"] = sim.page.url
    apply_gate_fields(
        row,
        session_ready_at_ts=ready,
        page_open_at_ts=opened,
        page_url=sim.page.url,
        phase_ms={"session_ready": int((ready - t0) * 1000), "page_open": int((opened - t0) * 1000)},
    )
    sim.study.phase = matrix_phase(sim.study) if sim.matrix else "Simulated user is working"


async def _wire_context(sim: SimSession) -> None:
    sim.context.on("page", lambda p: setattr(sim, "new_page", p))
    _watch_page(sim, sim.page)
    try:  # record the action a reCAPTCHA v3 site passes to grecaptcha.execute (its inline script is gone afterwards)
        await sim.context.add_init_script(V3_ACTION_HOOK)
    except Exception:  # noqa: BLE001
        pass
    await ensure_viewport(sim.page)
    sim.page.set_default_timeout(10000)


CHECK_POLLS = 4  # x 1.5 s: an app shell can take a few seconds to show its account menu or its sign-in form


async def _check_saved_session(sim: SimSession) -> None:
    """The cell started from a saved signed-in state on the app URL. If the site still shows a login / signup page the
    state is dead: flag it in the bucket, drop its cookies and start this cell like any other (marketing homepage,
    sign up). Check studies Nov 17: Sep-Oct states were loaded but never tested.
    An email-only sign-in form (magic link: no password box, the app's own root URL) is a login page too (study
    5dbe7b5f). In a study the result goes to the signup gate: a state that does not sign in makes this cell the site's
    one sign-in, and the other cells wait for its state."""
    from mvp.sim_mcp import site_states

    url, pw_box, signals = "", False, {}
    for i in range(CHECK_POLLS):
        await asyncio.sleep(1.5)  # app shells redirect to /login a moment after domcontentloaded
        try:
            pw_box = await sim.page.locator("input[type=password]:visible").count() > 0
        except Exception:  # noqa: BLE001
            pw_box = False
        url = sim.page.url or ""
        if site_states.looks_signed_out(url, pw_box):
            break
        try:
            signals = await sim.page.evaluate(site_states.SIGNED_IN_JS) or {}
        except Exception:  # noqa: BLE001
            signals = {}
        if site_states.signed_in_signals(signals) or site_states.signed_out_signals(signals):
            break
    info = sim.row["saved_account"]
    if not site_states.looks_signed_out(url, pw_box) and not site_states.signed_out_signals(signals):
        info["signals"] = signals
        # no signed-out evidence: keep the state; signed_in records whether the page also showed an account control
        info["signed_in"] = site_states.signed_in_signals(signals)
        host = (urlsplit(url).hostname or "").lower()
        domain = site_states.domain_of(sim.product_url)
        if info["signed_in"] or host not in (domain, "www." + domain):
            if sim.matrix:
                from mvp.sim_mcp import signup_gate

                signup_gate.state_checked(sim.study, sim.row, signed_in=bool(info["signed_in"]))
            return
        # Landed on the bare marketing site with no sign of an account: the state does not sign in (38eb4d03 fillout).
        info["landed"] = url[:200]
    if signals:
        info["signals"] = signals
    info.update(signed_in=False, dead=True, landed=url[:200])
    await asyncio.to_thread(site_states.mark_dead, site_states.domain_of(sim.product_url), f"opened {url[:150]}")
    if sim.matrix:
        from mvp.sim_mcp import signup_gate

        # the site needs its sign-in again: this cell does it, the others wait for its state
        signup_gate.state_checked(sim.study, sim.row, signed_in=False, dead=True)
    sim.saved_state = None
    try:
        await sim.context.clear_cookies()
        await sim.page.evaluate("try { localStorage.clear(); sessionStorage.clear(); } catch (e) {}")
    except Exception:  # noqa: BLE001
        pass
    try:
        await sim.page.goto(sim.product_url, wait_until="domcontentloaded", timeout=25000)
    except Exception:  # noqa: BLE001
        if not (sim.page.url or "").startswith("http"):
            raise
    await _settle(sim.page)


async def adopt_site_state(sim: SimSession) -> bool:
    """A running study cell that is not signed in moves onto the site's saved state once another cell of the study
    saved it (signup_gate.ready_state): a fresh context from that state, opened on the app URL and checked like a
    start. Instead of asking the site for another emailed link to the study's one address (study 5dbe7b5f: every
    request voided the previous link). True when the cell is now signed in. Call under sim.lock."""
    from mvp.sim_mcp import site_states

    if getattr(sim.bb, "backend", "") != "seed_vm" or sim.browser is None or not site_states.enabled():
        return False
    domain = site_states.domain_of(sim.product_url)
    entry = await asyncio.to_thread(site_states.load, domain)
    if not entry:
        return False
    old = sim.context
    await _new_seed_context(sim, storage_state=entry["storage_state"])
    try:
        await asyncio.wait_for(old.close(), timeout=5)
    except Exception:  # noqa: BLE001
        pass
    sim.saved_state = entry["storage_state"]
    start_url = site_states.app_url_for(entry, domain) or sim.product_url
    sim.row["saved_account"] = {"domain": entry.get("domain"), "seed": entry.get("seed"), "saved_at": entry.get("saved_at"),
                                "source": entry.get("source"), "address": entry.get("address"),
                                "study_id": entry.get("study_id"), "start_url": start_url, "adopted_mid_run": True}
    try:
        await sim.page.goto(start_url, wait_until="domcontentloaded", timeout=25000)
    except Exception:  # noqa: BLE001
        if not (sim.page.url or "").startswith("http"):
            raise
    await _settle(sim.page)
    await _check_saved_session(sim)
    return saved_session_active(sim)


def saved_session_active(sim: Any) -> bool:
    """Only a CONFIRMED signed-in start (account / avatar / workspace / log-out on the page) is announced to the model.
    Study 38eb4d03: a state that only held marketing cookies was announced as signed in to 35 fillout cells."""
    info = (getattr(sim, "row", None) or {}).get("saved_account") or {}
    return bool(info) and not info.get("dead") and info.get("signed_in") is True


async def _new_seed_context(sim: SimSession, storage_state: Any = None) -> None:
    """One seed Chromium hosts several simulated users: each gets its own isolated context (own cookies and storage),
    closed with the session. The seed's static egress IP is the network identity."""
    kwargs: dict[str, Any] = {"viewport": dict(VIEWPORT), "locale": "en-US"}
    if storage_state:
        kwargs["storage_state"] = storage_state
    sim.context = await sim.browser.new_context(**kwargs)
    await _block_forbidden_hosts(sim.context)
    sim.page = await sim.context.new_page()
    sim.new_page = None
    await _wire_context(sim)


MAX_RECONNECTS = 3


def _browser_dropped(sim: SimSession) -> bool:
    if getattr(sim.bb, "backend", "") != "seed_vm" or sim.browser is None:
        return False
    try:
        if not sim.browser.is_connected():
            return True
        return sim.page is None or sim.page.is_closed()
    except Exception:  # noqa: BLE001
        return True


async def save_seed_state(sim: SimSession) -> None:
    """Remember cookies/localStorage and the URL after a good step, so a dropped seed connection can resume here."""
    if getattr(sim.bb, "backend", "") != "seed_vm" or sim.context is None or _browser_dropped(sim):
        return
    try:
        sim.saved_state = await asyncio.wait_for(sim.context.storage_state(), timeout=5)
        sim.last_url = sim.page.url or sim.last_url
    except Exception as exc:  # noqa: BLE001
        print(f"[mcp {sim.id[:8]}] storage_state failed: {exc!r}"[:200], flush=True)


async def revive(sim: SimSession) -> bool:
    """seed_vm: if the CDP connection to the seed dropped (IAP tunnel blip), reconnect to the same seed, rebuild the
    user's context from the last saved cookies/localStorage and reload the last URL. Chromium disposes a context when
    the connection that made it drops, so the old page cannot be reattached; unsaved form input is lost. Returns True
    if it reconnected. Call under sim.lock."""
    if sim.closed or not _browser_dropped(sim):
        return False
    from mvp.sim_mcp import seed_backend

    if sim.reconnects >= MAX_RECONNECTS:
        raise SessionError(f"the browser connection dropped {sim.reconnects} times; call usersim_finish")
    sim.reconnects += 1
    old = sim.browser
    try:
        await asyncio.wait_for(old.close(), timeout=5)
    except Exception:  # noqa: BLE001
        pass
    url = sim.last_url or sim.product_url
    try:
        ws = await asyncio.to_thread(seed_backend.probe_ws, sim.bb.endpoint)
        pw = await _playwright()
        try:
            sim.browser = await _connect(pw, sim.bb, ws)
        except Exception as exc:  # noqa: BLE001
            if not _driver_dead(exc):
                raise
            await _reset_playwright(keep_fresh=True)  # the shared driver died (drops every session at once): new one
            pw = await _playwright()
            sim.browser = await _connect(pw, sim.bb, ws)
        await _new_seed_context(sim, storage_state=sim.saved_state)
        try:
            await sim.page.goto(url, wait_until="domcontentloaded", timeout=25000)
        except Exception:  # noqa: BLE001
            if not (sim.page.url or "").startswith("http"):
                raise
        await _settle(sim.page)
    except Exception as exc:  # noqa: BLE001
        raise SessionError(f"the browser connection dropped and could not be restored ({str(exc).splitlines()[0][:120]}); "
                           "call usersim_finish") from exc
    row = sim.row
    row["reconnects"] = sim.reconnects
    row.setdefault("live_thoughts", []).append(
        {"at": _now(), "text": f"Browser connection dropped; reconnected and reloaded {redact_url(url)}", "kind": "status"})
    print(f"[mcp {sim.id[:8]}] seed connection dropped; reconnected ({sim.reconnects}) at {url[:80]}", flush=True)
    return True


RECONNECTED_NOTE = ("The browser connection dropped and was restored: same account cookies, reloaded the last page. "
                    "Anything typed into a form since the last step may be gone; check the screenshot.")


def seed_forbidden_host(host: str) -> bool:
    """Hosts a seed browser must not reach: the never-load list (producthunt.com), and anything inside our own
    network (the seed sits in our VPC: metadata server, private / link-local IPs, *.internal), which Browserbase
    never could reach."""
    from mvp.sim_mcp.seed_backend import blocked_host

    host = (host or "").lower().rstrip(".").strip("[]")
    if not host or blocked_host(host):
        return bool(host)
    if host == "localhost" or host.endswith((".internal", ".local", ".localhost")) or host.startswith("metadata."):
        return True
    try:
        return _non_public_ip(ipaddress.ip_address(host))
    except ValueError:
        return False


async def _block_forbidden_hosts(context: Any) -> None:
    async def handle(route: Any) -> None:
        url = route.request.url
        if url.startswith(("http:", "https:", "ws:", "wss:")) and seed_forbidden_host(urlsplit(url).hostname or ""):
            await route.abort("blockedbyclient")
        else:
            await route.fallback()

    await context.route("**/*", handle)


async def _publish_live_view(sim: SimSession) -> None:
    if getattr(sim.bb, "backend", "") == "seed_vm":
        return  # no hosted live view on seeds; the live page shows the recorded screenshots
    from capability.browserbase_client import session_live_view_url

    sid = str(getattr(sim.bb, "id", "") or "")
    row = sim.row
    row["browserbase_session_id"] = sid
    sim.study.browserbase_session_url = getattr(sim.bb, "session_url", None)
    try:
        live = await asyncio.wait_for(asyncio.to_thread(session_live_view_url, sid), timeout=15)
    except Exception as exc:  # noqa: BLE001
        print(f"[mcp {sim.id[:8]}] live view lookup failed: {exc!r}", flush=True)
        live = None
    if live:
        row["live_view_url"] = live
        row["live_active"] = True


async def _settle(page: Any) -> None:
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=5000)
    except Exception:  # noqa: BLE001
        pass
    await asyncio.sleep(0.6)


def _follow_new_tab(sim: SimSession) -> None:
    page = sim.new_page
    if page is not None and not page.is_closed():
        sim.page = page
        _watch_page(sim, page)
        try:
            page.set_default_timeout(10000)
        except Exception:  # noqa: BLE001
            pass
    sim.new_page = None


def _watch_page(sim: SimSession, page: Any) -> None:
    """Collect uncaught JS errors and console errors (a stuck SPA usually logs why)."""
    if page is None or id(page) in sim.watched_pages:
        return
    sim.watched_pages.add(id(page))

    def note(text: str) -> None:
        text = " ".join(str(text).split())[:200]
        if text and (not sim.page_errors or sim.page_errors[-1] != text):
            sim.page_errors.append(text)
            del sim.page_errors[:-8]

    try:
        page.on("pageerror", lambda exc: note(f"uncaught: {exc}"))
        page.on("console", lambda msg: note(f"console.error: {msg.text}") if msg.type == "error" else None)
    except Exception:  # noqa: BLE001
        pass


async def ensure_viewport(page: Any) -> None:
    """Keep every page at 1280x800 CSS px (app subdomains / new tabs came up at 2560x1440)."""
    try:
        size = await asyncio.wait_for(page.evaluate("() => [innerWidth, innerHeight]"), timeout=3)
    except Exception:  # noqa: BLE001
        size = None
    if size == [VIEWPORT["width"], VIEWPORT["height"]]:
        return
    try:
        await page.set_viewport_size(VIEWPORT)
        size = await asyncio.wait_for(page.evaluate("() => [innerWidth, innerHeight]"), timeout=3)
    except Exception:  # noqa: BLE001
        pass
    if size != [VIEWPORT["width"], VIEWPORT["height"]] and _is_chromium(page):
        try:  # the CDP override wins over whatever the remote browser window imposes (Chromium only)
            cdp = await page.context.new_cdp_session(page)
            await cdp.send("Emulation.setDeviceMetricsOverride", {"width": VIEWPORT["width"], "height": VIEWPORT["height"],
                                                                   "deviceScaleFactor": 1, "mobile": False})
            await cdp.detach()
        except Exception:  # noqa: BLE001
            pass


def fit_frame(png: bytes) -> bytes:
    """Last line of defence: the screenshot handed to clients and judge is always 1280x800."""
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(png))
    except Exception:  # noqa: BLE001
        return png
    w, h = VIEWPORT["width"], VIEWPORT["height"]
    if im.size == (w, h):
        return png
    sw, sh = im.size
    scale = sw / w  # device-pixel ratio, or a wider-than-asked viewport
    crop_h = min(sh, int(round(h * scale)))
    im = im.crop((0, 0, sw, crop_h)).resize((w, int(round(crop_h / scale))) if scale else (w, h))
    if im.size != (w, h):
        canvas = Image.new("RGB", (w, h), "white")
        canvas.paste(im.convert("RGB"), (0, 0))
        im = canvas
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


# ---------------------------------------------------------------- actions

# Key names models send that Playwright does not know (Haiku sent "BackSpace", study f80f043a).
_KEY_ALIASES = {"backspace": "Backspace", "back_space": "Backspace", "return": "Enter", "enter": "Enter", "esc": "Escape",
                "escape": "Escape", "del": "Delete", "delete": "Delete", "ctrl": "Control", "control": "Control",
                "cmd": "Meta", "command": "Meta", "meta": "Meta", "option": "Alt", "alt": "Alt", "shift": "Shift",
                "tab": "Tab", "space": "Space", "spacebar": "Space", "up": "ArrowUp", "down": "ArrowDown",
                "left": "ArrowLeft", "right": "ArrowRight", "pgup": "PageUp", "pageup": "PageUp", "pgdn": "PageDown",
                "pagedown": "PageDown", "home": "Home", "end": "End"}


def norm_keys(keys: str) -> str:
    """'ctrl+a' -> 'Control+a', 'BackSpace' -> 'Backspace'; unknown parts pass through unchanged."""
    parts = [p.strip() for p in str(keys).split("+")]
    return "+".join(_KEY_ALIASES.get(p.lower().replace(" ", ""), p) if len(p) > 1 else p for p in parts if p) or keys


ACTION_TYPES = ("click", "double_click", "right_click", "hover", "type", "key", "scroll", "back", "wait", "navigate",
                "press_and_hold", "drag", "triple_click", "select", "reload", "clear_cookies")


def _xy(action: dict[str, Any]) -> tuple[int, int]:
    try:
        x, y = int(action["x"]), int(action["y"])
    except (KeyError, TypeError, ValueError):
        raise SessionError("this action needs integer x and y (screenshot pixel coordinates)") from None
    if not (0 <= x < VIEWPORT["width"] and 0 <= y < VIEWPORT["height"]):
        raise SessionError(f"x,y must be inside the {VIEWPORT['width']}x{VIEWPORT['height']} screenshot")
    return x, y


def describe_action(action: dict[str, Any]) -> str:
    """Trace text. The verb before '—' is what e2e2_gates counts as a real action."""
    kind = str(action.get("type") or "")
    if kind in {"click", "double_click", "right_click"}:
        mode = {"click": "", "double_click": "double ", "right_click": "right "}[kind]
        return f"click — {mode}({action.get('x')}, {action.get('y')})"
    if kind == "hover":
        return f"hover — ({action.get('x')}, {action.get('y')})"
    if kind == "type":
        text = str(action.get("text") or "")
        tail = " + Enter" if action.get("submit") else ""
        return f"type — {text[:120]!r}{tail}"
    if kind == "key":
        return f"key — {action.get('keys')}"
    if kind == "scroll":
        return f"scroll — dy={action.get('dy')} at ({action.get('x')}, {action.get('y')})"
    if kind == "navigate":
        return f"navigate — {action.get('url')}"
    if kind == "wait":
        return f"wait — {action.get('ms')}ms"
    if kind == "select":
        field = f" in {str(action.get('field'))[:40]!r}" if action.get("field") else ""
        return f"select — {str(action.get('option') or '')[:60]!r}{field}"
    if kind == "drag":
        return f"drag — ({action.get('x')}, {action.get('y')}) to ({action.get('to_x')}, {action.get('to_y')})"
    return kind


def _normalize_action(action: dict[str, Any]) -> dict[str, Any]:
    """Field names and value types models send instead of the schema (Haiku: deltaY, delta_y, direction+amount,
    "x": "640"; studies 2e8d7db5 / 5638b2a8)."""
    a = dict(action)
    if a.get("type") == "scroll" and a.get("dy") is None:
        amount = next((a.get(k) for k in ("deltaY", "delta_y", "amount", "pixels", "distance") if a.get(k) is not None), None)
        if amount is None and a.get("direction"):
            amount = 600
        if amount is not None:
            try:
                n = abs(int(float(amount)))
            except (TypeError, ValueError):
                n = 600
            a["dy"] = -n if str(a.get("direction") or "").lower() == "up" else (int(float(amount)) if not a.get("direction") else n)
    for k in ("x", "y", "dy", "to_x", "to_y", "ms"):
        v = a.get(k)
        if isinstance(v, str):
            try:
                a[k] = int(float(v.strip()))
            except ValueError:
                pass
        elif isinstance(v, float):
            a[k] = int(v)
    return a


def validate_action(action: dict[str, Any], product_url: str, google_ok: bool = False) -> dict[str, Any]:
    if not isinstance(action, dict):
        raise SessionError("action must be an object with a 'type'")
    action = _normalize_action(action)
    kind = str(action.get("type") or "")
    if kind not in ACTION_TYPES:
        raise SessionError(f"action.type must be one of {', '.join(ACTION_TYPES)}")
    if (kind == "click" and str(action.get("text") or "").strip()
            and (action.get("x") is None or action.get("y") is None)):
        # Oct 14 Reframe: the quiz's Continue button sat below the fold and outside the field list, so the model never
        # had a point for it. {"type":"click","text":"Continue"} finds a visible button/link by its text instead.
        if len(str(action["text"])) > 80:
            raise SessionError("click text is limited to 80 characters")
        action["by_text"] = True
    elif kind in {"click", "double_click", "right_click", "hover", "triple_click"}:
        _xy(action)
    elif kind == "type":
        if not isinstance(action.get("text"), str) or not action["text"]:
            raise SessionError("type needs non-empty 'text'")
        if len(action["text"]) > 2000:
            raise SessionError("type text is limited to 2000 characters")
        from mvp.signup_tools import inbox_allowed

        for addr in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", action["text"]):
            if not inbox_allowed(addr):
                raise SessionError(
                    "refused: only the email from usersim_signup_identity may be typed "
                    "(a made-up or third-party address creates an account nobody can verify). "
                    "Call usersim_signup_identity and type its email."
                )
    elif kind == "key":
        keys = str(action.get("keys") or "")
        if not keys or len(keys) > 40:
            raise SessionError("key needs 'keys', e.g. 'Enter', 'Tab', 'Control+A'")
    elif kind == "scroll":
        try:
            int(action.get("dy"))
        except (TypeError, ValueError):
            raise SessionError("scroll needs integer 'dy' (positive = down)") from None
        action.setdefault("x", VIEWPORT["width"] // 2)
        action.setdefault("y", VIEWPORT["height"] // 2)
        _xy(action)
    elif kind == "select":
        if str(action.get("field") or "").strip() and (action.get("x") is None or action.get("y") is None):
            # Oct 11 Smartlook: the model named the dropdown but sent no point; find the box from its label.
            action["x"], action["y"] = VIEWPORT["width"] // 2, VIEWPORT["height"] // 2
            action["by_field"] = True
        _xy(action)
        if not str(action.get("option") or ""):
            raise SessionError("select needs x, y of the dropdown and 'option' (visible text); 'field' (its label) is optional")
        if action.get("field") is not None:
            action["field"] = str(action["field"])[:80]
    elif kind == "press_and_hold":
        _xy(action)
        action["ms"] = max(500, min(int(action.get("ms") or 4000), 15000))
    elif kind == "drag":
        _xy(action)
        for k in ("to_x", "to_y"):
            try:
                int(action[k])
            except (KeyError, TypeError, ValueError):
                raise SessionError("drag needs x, y, to_x, to_y") from None
    elif kind == "navigate":
        target = str(action.get("url") or "")
        if blocked_signin(target, google_ok=bool(google_ok)):
            raise SessionError("Google/GitHub sign-in is not allowed; use the email signup")
        if not target.startswith(("http://", "https://")) or not same_site(target, product_url):
            raise SessionError("navigate is limited to the product's own site (and sign-in providers)")
        if resolves_non_public(urlsplit(target).hostname or ""):
            raise SessionError("navigate target resolves to a private address")
    elif kind == "wait":
        try:
            ms = int(action.get("ms") or 1000)
        except (TypeError, ValueError):
            ms = 1000
        action["ms"] = max(100, min(ms, 5000))
    return action


async def click_by_text(page: Any, text: str) -> None:
    """Click the first visible button / link / submit whose accessible name or text is `text` (case-insensitive)."""
    want = text.strip()
    exact = re.compile(rf"^\s*{re.escape(want)}\s*$", re.I)
    candidates = [page.get_by_role("button", name=exact), page.get_by_role("link", name=exact),
                  page.locator("input[type=submit], input[type=button]").filter(has_text=exact),
                  page.get_by_text(exact)]
    for loc in candidates:
        try:
            n = await loc.count()
        except Exception:  # noqa: BLE001
            continue
        for i in range(min(n, 5)):
            el = loc.nth(i)
            try:
                if not await el.is_visible():
                    continue
                await el.scroll_into_view_if_needed(timeout=3000)
                await el.click(timeout=5000)
                return
            except Exception:  # noqa: BLE001
                continue
    raise SessionError(f"no visible button or link with the text {want!r}; use x,y from the screenshot")


async def _execute(page: Any, action: dict[str, Any]) -> None:
    kind = action["type"]
    if kind == "click" and action.get("by_text"):
        await click_by_text(page, str(action["text"]))
        return
    if kind in {"click", "double_click", "right_click"}:
        x, y = _xy(action)
        await page.mouse.click(
            x,
            y,
            button="right" if kind == "right_click" else "left",
            click_count=2 if kind == "double_click" else 1,
        )
    elif kind == "select":
        x, y = _xy(action)
        want = str(action["option"]).strip()
        fld = str(action.get("field") or "").strip()
        if fld:
            # Oct 11 Smartlook 19-21: custom dropdowns carry no combobox markup, so _DROPDOWNS_JS missed them and the
            # model's point opened Country. Find the field-shaped box around the visible label text itself.
            lb = await page.evaluate(_LABEL_BOX_JS, fld)
            if lb:
                x, y = lb["x"], lb["y"]
            elif action.get("by_field"):
                raise SessionError(f"no dropdown labelled {fld!r} is visible; scroll to it or pass its x, y")
        # Oct 11 Pingdom onboarding: the form may live in an iframe, where page-level lookups see no select at all.
        # Work inside the frame under the point (coordinates translated); mouse clicks stay page-level.
        fr, ox, oy = await _frame_at(page, x, y)
        lx, ly = x - ox, y - oy
        # the <select> at (x, y), or the nearest one within 80px (styled selects often sit under an overlay)
        res = await fr.evaluate(_SELECT_JS, [lx, ly, want])
        if res.get("ok"):
            # Playwright's select_option fires the events React/Vue-controlled selects listen for
            await fr.locator('[data-usersim-select="1"]').first.select_option(index=int(res["index"]), timeout=5000)
        elif res.get("options") is not None:
            raise SessionError(f"no option matching {want!r}; options: {res['options'][:40]}")
        else:  # custom dropdown: open it, then click the option (Oct 11 Smartlook: role/org-size pickers)
            boxes = await fr.evaluate(_DROPDOWNS_JS)
            field = str(action.get("field") or "").strip()
            named = _box_for_field(field, boxes) if field else None
            near = [b for b in boxes if abs(b["x"] - lx) <= 260 and abs(b["y"] - ly) <= 90]
            if named:
                # Oct 11 Smartlook: the model's point kept opening Country / role instead of the field it meant.
                # A named field wins over the point.
                lx, ly = named["x"], named["y"]
                near = [named]
            elif near:  # the model's y is often one field off (Smartlook: it aimed at Full name / Company name)
                tgt = min(near, key=lambda b: abs(b["y"] - ly) * 3 + abs(b["x"] - lx))
                lx, ly = tgt["x"], tgt["y"]
            else:  # unrecognised box markup (Pingdom 'State': a plain styled div): snap to the field-shaped box nearby
                box = await fr.evaluate(_BOX_NEAR_JS, [lx, ly])
                if box:
                    lx, ly = box["x"], box["y"]
            # Oct 11 Pingdom retest: the page had scrolled and the model's State point hit Time Zone, whose list has
            # nothing like the wanted option. Then close it and try the field-shaped boxes just above / below.
            tried: list = []
            cands = [(lx, ly)]
            # Oct 11 Smartlook retest: the model clicked 'Organization size' open, then sent select; clicking the
            # box again closed the open list, and the retries opened 'Your role'. When the wanted option already
            # shows (a near-exact match that is really on top at its point), pick it without touching the box.
            pre = _best_option(want, await fr.evaluate(_LEAVES_JS))
            if (pre and _option_score(want, pre["t"]) >= 0.95
                    and await fr.evaluate(_HIT_OK_JS, [pre["x"], pre["y"], pre["t"]])):
                cands = []
                picked = {"ok": True, "x": pre["x"], "y": pre["y"]}
                new = []
                typed = False
            while cands:
                lx, ly = cands.pop(0)
                tried.append(ly)
                before = await fr.evaluate(_LEAVES_JS)
                await page.mouse.click(lx + ox, ly + oy)
                await asyncio.sleep(0.6)
                picked = await fr.evaluate(_CUSTOM_OPTION_JS, want)
                new: list = []
                typed = False
                if not picked.get("ok"):
                    # Oct 11 Pingdom 'State' / Smartlook 'Your role': the open list matched none of the option selectors.
                    # Whatever short text became visible after the click is the list; pick from that, whatever its markup.
                    after = await fr.evaluate(_LEAVES_JS)
                    seen = {b["t"] for b in before}  # by text: a layout shift moves every label (Smartlook)
                    new = [a for a in after if a["t"] not in seen]
                    w = want.strip().lower()
                    if len(new) < 2 and await fr.evaluate(_FOCUSED_INPUT_JS, [lx, ly]):
                        # searchable combobox: typing filters the list
                        await page.keyboard.type(want, delay=30)
                        typed = True
                        await asyncio.sleep(0.6)
                        after = await fr.evaluate(_LEAVES_JS)
                        new = [a for a in after if a["t"] not in seen]
                    hit = _best_option(want, new)
                    if hit and not await fr.evaluate(_HIT_OK_JS, [hit["x"], hit["y"], hit["t"]]):
                        # listed but clipped by the list's scroll box (the point hits something else): scroll it in first
                        await fr.evaluate(_LIST_ALL_JS, [a["t"] for a in new][:60])
                        hit = await fr.evaluate(_SCROLL_PICK_JS, hit["t"])
                        await asyncio.sleep(0.3)
                    if not hit and len(new) >= 2:
                        # Oct 11 Pingdom 'State': 'Texas' sat below the visible part of the scrolled list.
                        # Read every item of the list's scroll container, pick, scroll it into view.
                        texts = await fr.evaluate(_LIST_ALL_JS, [a["t"] for a in new][:60])
                        best = _best_option(want, [{"t": t} for t in texts or []])
                        if best:
                            hit = await fr.evaluate(_SCROLL_PICK_JS, best["t"])
                            await asyncio.sleep(0.3)
                        elif not texts and not typed and not await fr.evaluate(_FOREIGN_FOCUS_JS, [lx, ly]):
                            # no scroll container (virtualised list): type-ahead, then look again
                            await page.keyboard.type(want, delay=30)
                            typed = True
                            await asyncio.sleep(0.6)
                            after = await fr.evaluate(_LEAVES_JS)
                            new = [a for a in after if a["t"] not in seen] or new
                            hit = _best_option(want, new)
                        if texts and not hit:
                            new = new + [{"t": t} for t in texts]
                    if hit:
                        picked = {"ok": True, "x": hit["x"], "y": hit["y"]}
                    elif len(new) >= 2:
                        picked = {"ok": False, "options": _nearest_first(want, [a["t"] for a in new])}
                if picked.get("ok") or len(tried) >= 4:
                    break
                opts = [a["t"] for a in new] or list(picked.get("options") or [])
                if opts and max(_option_score(want, t) for t in opts) >= 0.5:
                    break  # the right list, just no close match: report it
                if typed:
                    await page.keyboard.press("Control+A")
                    await page.keyboard.press("Backspace")
                    typed = False
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.3)
                if len(tried) == 1:
                    # Smartlook retest: the role box was not one row away; also try the nearest known dropdowns
                    for b in sorted(boxes, key=lambda b: abs(b["y"] - ly) * 3 + abs(b["x"] - lx))[:3]:
                        if all(abs(b["y"] - t) > 12 or abs(b["x"] - lx) > 40 for t in tried):
                            cands.append((b["x"], b["y"]))
                    for dy in (-42, 42):
                        nb = await fr.evaluate(_BOX_NEAR_JS, [lx, ly + dy])
                        if (nb and all(abs(nb["y"] - t) > 12 for t in tried) and all(abs(nb["y"] - c[1]) > 12 for c in cands)
                                and not await fr.evaluate(_TEXT_FIELD_AT_JS, [nb["x"], nb["y"]])):
                            cands.append((nb["x"], nb["y"]))
            if picked.get("ok"):
                await page.mouse.click(picked["x"] + ox, picked["y"] + oy)
            elif picked.get("options"):
                if typed:  # Smartlook retest: the leftover filter text made the next try show only 'No options'
                    await page.keyboard.press("Control+A")
                    await page.keyboard.press("Backspace")
                    await page.keyboard.press("Escape")
                # tell the model what the list offers instead of failing blind (it kept re-clicking the box)
                raise SessionError(f"no option matching {want!r} in the open list; nearest first: {picked['options'][:30]}")
            elif not near:
                listed = [f"{b['label'][:40]!r} at ({b['x'] + ox},{b['y'] + oy})" for b in boxes[:12]]
                under = await fr.evaluate(_UNDER_JS, [lx, ly])
                raise SessionError(f"no dropdown at ({x},{y}); clicked {under or 'nothing'} at ({lx + ox},{ly + oy}) "
                                   f"and no list appeared ({len(new)} new texts); dropdowns on this page: {listed or 'none found'}")
            else:
                await fr.get_by_text(want, exact=False).first.click(timeout=5000)
    elif kind == "reload":
        await page.reload(wait_until="domcontentloaded", timeout=20000)
    elif kind == "clear_cookies":  # log out the hard way: cookies + this origin's storage, then reload
        await page.context.clear_cookies()
        try:
            await page.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} }")
        except Exception:  # noqa: BLE001
            pass
        await page.reload(wait_until="domcontentloaded", timeout=20000)
    elif kind == "triple_click":
        x, y = _xy(action)
        await page.mouse.click(x, y, click_count=3)
    elif kind == "hover":
        await page.mouse.move(*_xy(action))
    elif kind == "type":
        if "x" in action and "y" in action:
            await _ready_for_input(page)
            await _focus_and_clear(page, action)
        await _type_checked(page, action)
        if action.get("submit"):
            await page.keyboard.press("Enter")
    elif kind == "key":
        await page.keyboard.press(norm_keys(str(action["keys"])))
    elif kind == "scroll":
        await page.mouse.move(*_xy(action))
        await page.mouse.wheel(0, int(action["dy"]))
    elif kind == "back":
        try:
            await page.go_back(wait_until="domcontentloaded", timeout=10000)
        except Exception:  # noqa: BLE001
            pass
    elif kind == "wait":
        await asyncio.sleep(int(action["ms"]) / 1000)
    elif kind == "press_and_hold":
        await page.mouse.move(*_xy(action))
        await page.mouse.down()
        await asyncio.sleep(int(action["ms"]) / 1000)
        await page.mouse.up()
    elif kind == "drag":
        import random

        x, y = _xy(action)
        tx, ty = int(action["to_x"]), int(action["to_y"])
        await page.mouse.move(x, y)
        await page.mouse.down()
        n = 18
        for i in range(1, n + 1):  # eased, slightly jittered, like a hand
            t = i / n
            e = t * t * (3 - 2 * t)
            await page.mouse.move(x + (tx - x) * e, y + (ty - y) * e + random.uniform(-1.5, 1.5))
            await asyncio.sleep(random.uniform(0.015, 0.05))
        await page.mouse.move(tx, ty)
        await page.mouse.up()
    elif kind == "navigate":
        await page.goto(action["url"], wait_until="domcontentloaded", timeout=20000)


async def _frame_at(page: Any, x: float, y: float) -> tuple[Any, float, float]:
    """The iframe under page point (x, y) and its page offset; the page itself when not over an iframe."""
    try:
        tag = await page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return e ? e.tagName : ''; }", [x, y])
    except Exception:  # noqa: BLE001
        return page, 0, 0
    if tag not in ("IFRAME", "FRAME"):
        return page, 0, 0
    for fr in page.frames[1:]:
        try:
            if fr.parent_frame is not page.main_frame:
                continue
            bb = await (await fr.frame_element()).bounding_box()
        except Exception:  # noqa: BLE001
            continue
        if bb and bb["x"] <= x <= bb["x"] + bb["width"] and bb["y"] <= y <= bb["y"] + bb["height"]:
            return fr, bb["x"], bb["y"]
    return page, 0, 0


_UNDER_JS = """([x, y]) => { const e = document.elementFromPoint(x, y); if (!e) return '';
  const c = (typeof e.className === 'string' ? e.className : '').trim().split(/\\s+/).slice(0, 2).join('.');
  return '<' + e.tagName.toLowerCase() + (c ? '.' + c : '') + '>'; }"""


def _norm_opt(t: str) -> str:
    return " ".join(str(t or "").lower().split())


def _stem_eq(a: str, b: str) -> bool:
    if a == b:
        return True
    n = len(os.path.commonprefix([a, b]))
    return n >= 4 and n >= 0.75 * min(len(a), len(b))


OPTION_MATCH_MIN = 0.8  # below this an option is not taken; the error lists the nearest instead


def _option_score(want: str, opt: str) -> float:
    """1.0 exact, .95 prefix, .9 substring, .85 every wanted word stem-matches ('Product Manager' ~
    'Product Management'), else the difflib ratio (typos)."""
    import difflib
    import re as _re

    w, o = _norm_opt(want), _norm_opt(opt)
    if not w or not o:
        return 0.0
    if w == o:
        return 1.0
    if o.startswith(w) or (w.startswith(o) and len(o) >= 0.6 * len(w)):
        return 0.95
    if w in o:
        return 0.9
    ww, ow = _re.findall(r"[a-z0-9]+", w), _re.findall(r"[a-z0-9]+", o)
    if ww and all(any(_stem_eq(a, b) for b in ow) for a in ww):
        return 0.85
    return difflib.SequenceMatcher(None, w, o).ratio()


def _best_option(want: str, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The best option at or above OPTION_MATCH_MIN; None when nothing clears it or the best is a tie below .95."""
    scored = sorted(((_option_score(want, it.get("t", "")), i, it) for i, it in enumerate(items)), key=lambda r: (-r[0], r[1]))
    if not scored or scored[0][0] < OPTION_MATCH_MIN:
        return None
    top = scored[0]
    if top[0] < 0.95 and len(scored) > 1 and scored[1][0] == top[0] and _norm_opt(scored[1][2]["t"]) != _norm_opt(top[2]["t"]):
        return None  # ambiguous fuzzy match: let the model choose from the list
    return top[2]


def _box_for_field(field: str, boxes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The dropdown whose label starts like / matches the named field ('Organization size' ~ 'Organization size* ...')."""
    best, best_s = None, 0.0
    for b in boxes or []:
        lab = _norm_opt(b.get("label", "")).replace("*", "")
        sc = max(_option_score(field, lab), _option_score(field, lab[: len(field) + 2]))
        if sc > best_s:
            best, best_s = b, sc
    return best if best_s >= OPTION_MATCH_MIN else None


def _nearest_first(want: str, texts: list[str]) -> list[str]:
    uniq = list(dict.fromkeys(t for t in texts if t))
    return sorted(uniq, key=lambda t: -_option_score(want, t))


_HIT_OK_JS = """([x, y, t]) => {
  const h = document.elementFromPoint(x, y);
  return !!h && (h.textContent || '').replace(/\\s+/g, ' ').trim() === t;
}"""


_LIST_ALL_JS = """(shown) => {
  // the scroll container holding the newly shown items; return all its item texts (also those scrolled out of view)
  const set = new Set(shown);
  document.querySelectorAll('[data-usersim-list]').forEach(o => o.removeAttribute('data-usersim-list'));
  const leaves = [...document.querySelectorAll('body *')].filter(e => e.children.length <= 1 && set.has((e.innerText || '').replace(/\\s+/g, ' ').trim()));
  for (const e of leaves) {
    let p = e.parentElement;
    while (p && p !== document.body) {
      const cs = getComputedStyle(p);
      if (/(auto|scroll)/.test(cs.overflowY) && p.scrollHeight > p.clientHeight + 4) {
        document.querySelectorAll('[data-usersim-list]').forEach(o => o.removeAttribute('data-usersim-list'));
        p.setAttribute('data-usersim-list', '1');
        const out = [];
        for (const c of p.querySelectorAll('*')) {
          if (c.children.length > 1) continue;
          const t = (c.textContent || '').replace(/\\s+/g, ' ').trim();
          if (!t || t.length > 60) continue;
          if (c.children.length === 1 && (c.children[0].textContent || '').replace(/\\s+/g, ' ').trim() === t) continue;
          out.push(t);
          if (out.length > 600) break;
        }
        return out;
      }
      p = p.parentElement;
    }
  }
  return [];
}"""


_SCROLL_PICK_JS = """(t) => {
  const box = document.querySelector('[data-usersim-list]') || document.body;
  for (const c of box.querySelectorAll('*')) {
    if (c.children.length > 1) continue;
    if ((c.textContent || '').replace(/\\s+/g, ' ').trim() !== t) continue;
    if (c.children.length === 1 && (c.children[0].textContent || '').replace(/\\s+/g, ' ').trim() === t) continue;
    c.scrollIntoView({block: 'center'});
    const r = c.getBoundingClientRect();
    return {t, x: Math.round(r.left + Math.min(r.width / 2, 80)), y: Math.round(r.top + r.height / 2)};
  }
  return null;
}"""


_LABEL_BOX_JS = """(field) => {
  const norm = (t) => (t || '').replace(/[*:]/g, '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const f = norm(field);
  if (!f) return null;
  const vis = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && r.bottom > 0 && r.top < innerHeight && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const leaves = [...document.querySelectorAll('body *')].filter(e => e.children.length === 0 && vis(e) &&
    !['SCRIPT', 'STYLE', 'OPTION'].includes(e.tagName) && !e.closest('[role=listbox], [role=option], ul, ol'));
  const hits = leaves.filter(e => norm(e.innerText) === f).concat(
    leaves.filter(e => { const t = norm(e.innerText); return t !== f && t.startsWith(f) && t.length <= f.length + 3; }));
  for (const h of hits) {
    let el = h.parentElement;
    while (el && el !== document.body) {
      const r = el.getBoundingClientRect();
      if (r.width >= 120 && r.width <= 760 && r.height >= 30 && r.height <= 96) {
        return {x: Math.round(r.left + Math.min(r.width / 2, 120)), y: Math.round(r.top + r.height / 2)};
      }
      el = el.parentElement;
    }
  }
  return null;
}"""


_BOX_NEAR_JS = """([x, y]) => {
  for (const dy of [0, -8, 8, -16, 16, -24, 24, -32, 32]) {
    let el = document.elementFromPoint(x, y + dy);
    while (el && el !== document.body) {
      const r = el.getBoundingClientRect();
      if (r.width >= 80 && r.width <= 760 && r.height >= 22 && r.height <= 64) {
        return {x: Math.round(r.left + Math.min(r.width / 2, 120)), y: Math.round(r.top + r.height / 2)};
      }
      el = el.parentElement;
    }
  }
  return null;
}"""

_FOCUSED_INPUT_JS = """([x, y]) => {
  // Oct 11 Smartlook: a dropdown's mousedown kept focus in 'Full name', and the filter text was typed there.
  // Only an input at the clicked box counts (the clicked point is on it), never some other field.
  const a = document.activeElement;
  if (!a || !(a.tagName === "INPUT" || a.isContentEditable) || a.readOnly || a.disabled) return false;
  const r = a.getBoundingClientRect();
  return x >= r.left - 6 && x <= r.right + 6 && y >= r.top - 6 && y <= r.bottom + 6;
}"""

_TEXT_FIELD_AT_JS = """([x, y]) => {
  // a plain text field (not a combobox): never a dropdown to retry on (it would get typed into / cleared)
  const e = document.elementFromPoint(x, y);
  const f = e && e.closest && e.closest('input, textarea');
  if (!f) return false;
  if (f.tagName === 'TEXTAREA') return true;
  const role = (f.getAttribute('role') || '') + ' ' + (f.getAttribute('aria-autocomplete') || '') + ' ' + (f.getAttribute('aria-haspopup') || '');
  return !f.readOnly && !/combobox|list|true/.test(role) && ['text', 'email', 'password', 'tel', 'url', 'number', ''].includes((f.type || '').toLowerCase());
}"""

_FOREIGN_FOCUS_JS = """([x, y]) => {
  // a text field elsewhere has focus: type-ahead would type into it
  const a = document.activeElement;
  if (!a || !(a.tagName === "INPUT" || a.tagName === "TEXTAREA" || a.isContentEditable)) return false;
  const r = a.getBoundingClientRect();
  return !(x >= r.left - 6 && x <= r.right + 6 && y >= r.top - 6 && y <= r.bottom + 6);
}"""

_LEAVES_JS = """() => {
  const out = [];
  for (const e of document.querySelectorAll('body *')) {
    if (e.children.length > 1 || ['SCRIPT','STYLE','svg','path','INPUT','TEXTAREA','SELECT','OPTION'].includes(e.tagName)) continue;
    const t = (e.innerText || '').replace(/\\s+/g, ' ').trim();
    if (!t || t.length > 60) continue;
    // a row whose only child carries the same text: keep the inner element (its centre is on the text)
    if (e.children.length === 1 && (e.children[0].innerText || '').replace(/\\s+/g, ' ').trim() === t) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 4 || r.height < 6 || r.bottom < 0 || r.top > innerHeight) continue;
    const cs = getComputedStyle(e);
    if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    out.push({t, x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)});
    if (out.length > 1500) break;
  }
  return out;
}"""


_DROPDOWNS_JS = """() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 20 && r.height > 12 && r.bottom > 0 && r.top < innerHeight && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const sel = '[role="combobox"], [aria-haspopup="listbox"], [aria-haspopup="true"]:not(a), [class*="select__control" i], [class*="Select-control"], [class*="dropdown-toggle" i], [class*="select" i][class*="trigger" i], [class*="MuiSelect" i]';
  const els = [...document.querySelectorAll(sel)].filter(vis).filter(e => e.tagName !== 'SELECT');
  const top = els.filter(e => !els.some(o => o !== e && o.contains(e)));
  return top.slice(0, 20).map(e => { const r = e.getBoundingClientRect();
    const lab = e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('placeholder') || e.innerText || '';
    return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), label: lab.replace(/\\s+/g, ' ').trim()}; });
}"""


_CUSTOM_OPTION_JS = """(want) => {
  const norm = (t) => (t || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const w = norm(want);
  const vis = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && r.bottom > 0 && r.top < innerHeight && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const sel = '[role="option"], [role="menuitem"], [role="listbox"] li, ul[class*="option" i] li, [class*="option" i]:not(select):not(option), [class*="menu" i] li, [class*="dropdown" i] li';
  const opts = [...document.querySelectorAll(sel)].filter(vis).filter(e => norm(e.innerText) && norm(e.innerText).length < 80);
  const leaves = opts.filter(e => !opts.some(o => o !== e && e.contains(o)));
  const hit = leaves.find(e => norm(e.innerText) === w) || leaves.find(e => norm(e.innerText).startsWith(w)) || leaves.find(e => norm(e.innerText).includes(w));
  if (hit) { const r = hit.getBoundingClientRect(); return {ok: true, x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)}; }
  return {ok: false, options: [...new Set(leaves.map(e => (e.innerText || '').replace(/\\s+/g, ' ').trim()))]};
}"""


NAVIGATING_ACTIONS = {"click", "double_click", "key", "select"}


_ACTIVE_VALUE_JS = """([x, y]) => {
  let e = document.activeElement;
  // Split one-character code boxes (Loop 14 Featurebase): typing auto-advanced focus to another box, so the
  // focused box holds one character. That is not a wiped field; retyping from the first box garbles the code.
  const hit = document.elementFromPoint(x, y);
  const under = hit && hit.closest && hit.closest('input, textarea');
  if (e && under && e !== under && e.tagName === 'INPUT' && under.tagName === 'INPUT') return null;
  if (e && e.tagName === 'INPUT' && e.maxLength > 0 && e.maxLength <= 2) return null;
  if (!e || e === document.body || !(('value' in e) || e.isContentEditable)) {
    // a re-render that wiped the field usually also dropped focus: read the field under the click point
    const t = document.elementFromPoint(x, y);
    e = t && (t.closest('input, textarea, [contenteditable=""], [contenteditable=true]') || (t.querySelector && t.querySelector('input, textarea')));
  }
  if (!e) return null;
  if (e.isContentEditable) return e.innerText || '';
  if (e.tagName === 'INPUT' && !['text', 'email', 'password', 'search', 'tel', 'url'].includes((e.type || 'text').toLowerCase())) return null;
  if (e.tagName !== 'INPUT' && e.tagName !== 'TEXTAREA') return null;
  return ('value' in e && typeof e.value === 'string') ? e.value : null; }"""


async def _ready_for_input(page: Any) -> None:
    """Typing into a page that is still loading/hydrating gets wiped when the SPA mounts (Loop 6:
    formbold/fabform/litlyx lost the first field typed after a navigation)."""
    try:
        await page.wait_for_load_state("load", timeout=10000)
    except Exception:  # noqa: BLE001
        pass


async def _focus_and_clear(page: Any, action: dict[str, Any]) -> None:
    await page.mouse.click(*_xy(action))
    await asyncio.sleep(0.15)
    if action.get("clear", True):
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")


async def _type_checked(page: Any, action: dict[str, Any]) -> None:
    """Type, then confirm the focused field kept the text; retype once if a late re-render wiped it."""
    text = action["text"]
    await page.keyboard.type(text, delay=15)
    if "x" not in action or "y" not in action:
        return
    for attempt in range(2):
        await asyncio.sleep(0.8)
        try:
            value = await page.evaluate(_ACTIVE_VALUE_JS, list(_xy(action)))
        except Exception:  # noqa: BLE001
            return
        if value is None or text in value or attempt == 1:
            return
        if value and not action.get("clear", True):
            return  # appended into existing content we cannot compare reliably
        await asyncio.sleep(1.5)
        await _focus_and_clear(page, action)
        await page.keyboard.type(text, delay=15)


async def _await_navigation(page: Any, url_before: str, nav_started: list | None = None,
                            sim: SimSession | None = None) -> None:
    """A click that navigates used to return the pre-navigation frame: give it up to ~3 s to commit
    (proxied sessions are slow to commit), then let it load. A click that opens a new tab
    (target=_blank, e.g. Litlyx 'Start Free') switches the session to that newest tab."""
    new_tab = False
    for _ in range(15):
        if sim is not None and sim.new_page is not None:
            _follow_new_tab(sim)
            page, new_tab = sim.page, True
            break
        if page.url != url_before:
            break
        if not nav_started and _ >= 5:
            break  # no main-frame navigation request / new tab after 1.2 s: this click did not navigate
        await asyncio.sleep(0.2)
    if page.url == url_before and not nav_started and not new_tab:
        return
    if new_tab:
        await ensure_viewport(page)
    try:
        await page.wait_for_load_state("load", timeout=12000)
    except Exception:  # noqa: BLE001
        pass
    try:
        await page.wait_for_load_state("networkidle", timeout=2500)
    except Exception:  # noqa: BLE001
        pass


def mask_secrets(sim: SimSession, action: dict[str, Any]) -> dict[str, Any]:
    """Never write the signup password into traces, reports or observations."""
    pw = str((sim.identity or {}).get("password") or "")
    if pw and isinstance(action.get("text"), str) and pw in action["text"]:
        action["text"] = action["text"].replace(pw, "•" * 8)
    return action


_SECRET_PARAM_RE = re.compile(r"token|code|key|secret|otp|auth|session|jwt|exchange|sig|hash|ticket|nonce|password|pwd", re.I)
_JWT_RE = re.compile(r"^eyJ[\w-]{8,}\.[\w-]{8,}\.")


def redact_url(url: str) -> str:
    """The URL with secret-looking query values replaced, for traces and reports that the public website shows.
    Oct 18 Clockify: right after the email code the app sits on /memberships?cakeExchangeToken=<signed login JWT>,
    and that URL went into the public report. Host and path stay, so proof and judge checks still work."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return str(url or "")
    if not parts.query and not parts.fragment:
        return str(url or "")

    def clean(q: str) -> str:
        pairs = parse_qsl(q, keep_blank_values=True)
        if not pairs:
            return q
        out = [(k, "REDACTED" if v and (_SECRET_PARAM_RE.search(k) or _JWT_RE.match(v) or (len(v) >= 32 and re.fullmatch(r"[\w.~-]+", v))) else v)
               for k, v in pairs]
        return urlencode(out, safe="@:/")

    frag = clean(parts.fragment) if "=" in parts.fragment else parts.fragment
    return urlunsplit((parts.scheme, parts.netloc, parts.path, clean(parts.query), frag))


def scrub(sim: SimSession, value: Any) -> Any:
    pw = str((sim.identity or {}).get("password") or "")
    if not pw:
        return value
    if isinstance(value, str):
        return value.replace(pw, "•" * 8)
    if isinstance(value, list):
        return [scrub(sim, v) for v in value]
    if isinstance(value, dict):
        return {k: scrub(sim, v) for k, v in value.items()}
    return value


def _alnum(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


def note_code_typed(sim: SimSession, action: dict[str, Any]) -> None:
    """signup_code_used only once a received code was really typed on the page (whole, or box by box)."""
    if not sim.signup_codes or sim.row.get("signup_code_used"):
        return
    if action.get("type") == "type":
        piece = str(action.get("text") or "")
    elif action.get("type") == "key" and len(str(action.get("keys") or "")) == 1:
        piece = str(action["keys"])
    else:
        return
    sim.typed_chars = (sim.typed_chars + _alnum(piece))[-200:]
    if any(_alnum(c) and _alnum(c) in sim.typed_chars for c in sim.signup_codes):
        sim.row["signup_code_used"] = True


def _check_open(sim: SimSession) -> None:
    if sim.closed:
        raise SessionError(f"session is closed ({sim.close_reason or 'finished'}); call usersim_get_report")
    if sim.steps_left() <= 0:
        raise SessionError("step limit reached; call usersim_finish")
    if sim.seconds_left() <= 0:
        raise SessionError("time budget used up; call usersim_finish")


async def act(sim: SimSession, action: dict[str, Any], thought: str) -> dict[str, Any]:
    async with sim.lock:
        _check_open(sim)
        action = validate_action(dict(action or {}), sim.product_url, google_ok=bool(sim.row.get("google_signin")))
        sim.last_used = time.time()
        error = ""
        revived = await revive(sim)
        url_before = sim.page.url
        nav_started: list = []

        def _on_request(req: Any) -> None:
            try:
                if req.is_navigation_request() and req.frame == sim.page.main_frame:
                    nav_started.append(req.url)
            except Exception:  # noqa: BLE001
                pass

        watched = sim.page
        try:
            watched.on("request", _on_request)
        except Exception:  # noqa: BLE001
            watched = None
        if blocked_offsite(sim.page.url, sim.product_url):
            # Already on a webmail / third-party account page: do not type there.
            await sim.page.goto(sim.product_url, timeout=20000)
            await _settle(sim.page)
            action = {"type": "wait", "ms": 0}
            error = "Was on a mail provider / third-party account site; went back to the product instead of acting there"
        try:
            await _execute(sim.page, action)
        except SessionError:
            raise
        except Exception as exc:  # noqa: BLE001
            # The page refused the action (element gone, navigation failed).
            # Record it: a failed click is part of what the user experienced.
            error = str(exc).splitlines()[0][:200]
            if await revive(sim):
                revived = True
                url_before = sim.page.url
                watched = None
                error = "The browser connection dropped during this action; reconnected and reloaded the last page"
        if not error:
            note_code_typed(sim, action)
        _follow_new_tab(sim)
        await _settle(sim.page)
        if action["type"] in NAVIGATING_ACTIONS or action.get("submit"):
            await _await_navigation(sim.page, url_before, nav_started, sim=sim)
        if action["type"] in {"click", "key"} or action.get("submit"):
            await _await_recaptcha_challenge(sim.page, url_before)
        if watched is not None:
            try:
                watched.remove_listener("request", _on_request)
            except Exception:  # noqa: BLE001
                pass
        if blocked_signin(sim.page.url, google_ok=bool(sim.row.get("google_signin"))):
            error = "Google/GitHub sign-in is not allowed; use the email signup (went back)"
            try:
                await sim.page.go_back(timeout=10000)
            except Exception:  # noqa: BLE001
                await sim.page.goto(sim.product_url, timeout=20000)
            await _settle(sim.page)
        elif blocked_offsite(sim.page.url, sim.product_url):
            error = (
                "That opened a mail provider / third-party account site, not the product. "
                "Never sign in or create accounts there; use usersim_wait_for_verification_link/_code (went back)"
            )
            try:
                await sim.page.goto(url_before if not blocked_offsite(url_before, sim.product_url) else sim.product_url, timeout=20000)
            except Exception:  # noqa: BLE001
                await sim.page.goto(sim.product_url, timeout=20000)
            await _settle(sim.page)
        shown = mask_secrets(sim, dict(action))
        obs = await record_step(
            sim,
            kind=action["type"],
            action_text=describe_action(shown),
            args={k: v for k, v in shown.items() if k != "type"},
            thought=thought,
            error=error,
        )
        await save_seed_state(sim)
        if revived:
            obs["note"] = RECONNECTED_NOTE
        if action["type"] == "click" and not error and _in_page_jump(url_before, sim.page.url):
            # Oct 11 OpenReplay: 'Start 7-day trial' on the pricing page only jumped to #dedicated; the model clicked it
            # again and again until the driver gave up. Say so, and where signups usually start.
            obs["note"] = IN_PAGE_JUMP_NOTE.format(frag=urlsplit(sim.page.url).fragment[:40])
        return obs


IN_PAGE_JUMP_NOTE = ("That click only jumped within the same page (#{frag}); it did not open a signup form. Clicking it again "
                     "will do the same. Look for the header's 'Sign up' / 'Try cloud' / 'Get started' / 'Start free' button "
                     "or link instead.")


def _in_page_jump(before: str, after: str) -> bool:
    """True when a click changed only the URL fragment (an in-page anchor), e.g. /pricing -> /pricing#dedicated."""
    from urllib.parse import urldefrag

    if not before or not after or before == after:
        return False
    return urldefrag(before)[0] == urldefrag(after)[0] and bool(urldefrag(after)[1])


async def observe(sim: SimSession) -> dict[str, Any]:
    async with sim.lock:
        if sim.closed:
            raise SessionError(f"session is closed ({sim.close_reason or 'finished'})")
        sim.last_used = time.time()
        revived = await revive(sim)
        if sim.new_page is not None:  # a tab opened after the last action returned
            _follow_new_tab(sim)
            await _settle(sim.page)
        await ensure_viewport(sim.page)
        png = fit_frame(await _screenshot(sim.page, timeout_ms=10000))
        obs = await _observation(sim, png)
        if revived:
            obs["note"] = RECONNECTED_NOTE
        return obs


async def _wait_rendered(page: Any, *, budget_s: float = 10.0) -> None:
    """Give a client-rendered app time to paint before the opening screenshot.

    Loop 13 LogSnag: app.logsnag.com was still a white frame when step 0 was
    captured, so proof failed screenshots_real at step 0 although every later
    step rendered. Polls until the frame is no longer blank (or the budget runs out).
    """
    from mvp.sim_mcp.report import frame_unrendered

    deadline = time.time() + budget_s
    while time.time() < deadline:
        try:
            if not frame_unrendered(fit_frame(await _screenshot(page, timeout_ms=5000))):
                return
        except Exception:  # noqa: BLE001
            return
        await asyncio.sleep(1.0)


async def _screenshot(page: Any, *, timeout_ms: int) -> bytes:
    """Playwright's screenshot waits for web fonts; heavy pages (ClickUp) can stall it.
    Fall back to a raw CDP capture, which does not wait."""
    try:
        return await page.screenshot(type="png", timeout=timeout_ms)
    except Exception as exc:  # noqa: BLE001
        if not _is_chromium(page):
            # Firefox (Camoufox) has no CDP capture: one more try without waiting on animations, then give up.
            print(f"[mcp] screenshot slow on firefox, retrying: {exc!r}"[:200], flush=True)
            return await page.screenshot(type="png", timeout=timeout_ms, animations="disabled", caret="initial")
        print(f"[mcp] screenshot slow, using CDP capture: {exc!r}"[:200], flush=True)
    import base64

    cdp = await page.context.new_cdp_session(page)
    try:
        res = await asyncio.wait_for(cdp.send("Page.captureScreenshot", {"format": "png"}), timeout=15)
    finally:
        try:
            await cdp.detach()
        except Exception:  # noqa: BLE001
            pass
    return base64.b64decode(res["data"])


# ---------------------------------------------------------------- recording


async def _page_text(page: Any) -> str:
    try:
        return str(
            await page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 8000)")
        )
    except Exception:  # noqa: BLE001
        return ""


_MARKS_JS = """() => {
  // Done / checked state that innerText drops: struck-through text, ticked checkboxes (Oct 18 Dynalist "Check off").
  const out = [], seen = new Set();
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight; };
  const add = (kind, t) => { t = (t || '').replace(/\\s+/g, ' ').trim().slice(0, 60); const k = kind + t;
    if (t && !seen.has(k) && out.length < 25) { seen.add(k); out.push(kind + ': ' + JSON.stringify(t)); } };
  // text-decoration is not inherited in computed style: the struck element is often a wrapper whose text sits in
  // children (Dynalist rerun 6782d34e saw no mark for "Research"), so take the wrapper's innerText.
  const done = /(^|[-_\\s])(checked|completed?|is-?done|done|finished|strike)([-_\\s]|$)/i;
  const taken = [];
  for (const el of document.querySelectorAll('body *')) {
    if (out.length >= 25) break;
    if (!vis(el) || taken.some(t => t.contains(el))) continue;
    const txt = (el.innerText || '').trim();
    if (!txt || txt.length > 120) continue;
    const cs = getComputedStyle(el);
    if ((cs.textDecorationLine || '').includes('line-through')) { add('struck through', txt); taken.push(el); continue; }
    const cls = typeof el.className === 'string' ? el.className : '';
    if (cls && done.test(cls) && !el.matches('input, button, a, label') && el.children.length <= 8) {
      add('marked done by its class (' + cls.slice(0, 40) + ')', txt); taken.push(el);
    }
  }
  for (const el of document.querySelectorAll('input[type=checkbox]:checked, [role=checkbox][aria-checked=true]')) {
    if (!vis(el)) continue;
    const lab = el.closest('label') || el.parentElement;
    add('checked', el.getAttribute('aria-label') || (lab && lab.innerText) || '');
  }
  return out;
}"""


async def _page_marks(page: Any) -> list[str]:
    try:
        got = await page.evaluate(_MARKS_JS)
        return [str(x)[:90] for x in got][:25] if isinstance(got, list) else []
    except Exception:  # noqa: BLE001
        return []


async def _title(page: Any) -> str:
    try:
        return str(await page.title())[:200]
    except Exception:  # noqa: BLE001
        return ""


def jpeg(png: bytes, quality: int = 75) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(out, format="JPEG", quality=quality)
    return out.getvalue()


_SELECT_JS = """([x, y, want]) => {
  let el = document.elementFromPoint(x, y);
  if (el && el.tagName !== 'SELECT') el = el.closest('select') || el.querySelector?.('select') || null;
  if (!el) {
    let best = null, bd = 1e9;
    for (const s of document.querySelectorAll('select')) {
      const r = s.getBoundingClientRect(); if (!r.width && !r.height) continue;
      const d = Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom));
      if (d < bd) { bd = d; best = s; }
    }
    if (best && bd <= 80) el = best;
  }
  if (!el || el.tagName !== 'SELECT') return {ok: false};
  const norm = t => (t || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const w = norm(want), opts = [...el.options];
  const hit = opts.find(o => norm(o.text) === w || norm(o.value) === w) || opts.find(o => o.index > 0 && (norm(o.text).includes(w) || (w && w.includes(norm(o.text)) && norm(o.text))))
    || opts.find(o => o.index > 0 && w.split(' ').some(p => p.length > 3 && norm(o.text).includes(p)));
  if (!hit) return {ok: false, options: opts.map(o => o.text.trim()).filter(Boolean)};
  document.querySelectorAll('[data-usersim-select]').forEach(e => e.removeAttribute('data-usersim-select'));
  el.setAttribute('data-usersim-select', '1');
  return {ok: true, index: hit.index, chosen: hit.text.trim()};
}"""


_FIELDS_JS = """() => {
  const out = [], hidden = [];
  const els = document.querySelectorAll('input:not([type=hidden]), textarea, select, button, [role=button], [role=checkbox], a[href]');
  // Loop 6 (Databuddy): an invisible checkbox (bot trap?) and a field below the fold were listed as clickable.
  // A control is listed only if it is painted, inside the 1280x800 frame at its centre, and is what a click there hits.
  const transparent = (e) => { for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const st = getComputedStyle(n);
      if (+st.opacity < 0.05 || st.visibility === 'hidden' || st.display === 'none') return true;
      if (n.getAttribute('aria-hidden') === 'true' && n !== e) return true;
    } return false; };
  const shown = (e) => {
    const r = e.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return null;
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx > innerWidth || cy > innerHeight) return null;
    if (transparent(e)) return null;
    const st = getComputedStyle(e);
    if (st.clipPath && st.clipPath.startsWith('inset(50%')) return null;
    if (/rect\\(0(px)?,? 0(px)?,? 0(px)?,? 0(px)?\\)/.test(st.clip || '')) return null;
    return r;
  };
  const hits = (e, r, alsoOk) => {  // the topmost element at the centre must be the control (or its own label/contents)
    const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!t) return false;
    return t === e || e.contains(t) || t.contains(e) || (alsoOk && (alsoOk === t || alsoOk.contains(t) || t.contains(alsoOk)));
  };
  const labelOf = (e) => (e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]')) || e.closest('label');
  const trapName = (e) => /honeypot|hpot|(^|[^a-z0-9])hp([^a-z0-9]|$)|bot[_-]?(field|check|trap)|leave.?(this|it)?.?blank|do.?not.?fill/i.test(
    [e.name, e.id, e.className && e.className.baseVal === undefined ? e.className : '', e.getAttribute('autocomplete')].join(' '));
  for (const el of els) {
    let r = shown(el);
    const box = el.type === 'checkbox' || el.type === 'radio' || el.getAttribute('role') === 'checkbox';
    let label0 = null;
    if (!r && box) {  // custom-styled checkbox: the real input is hidden, its visible text label is what people click
      const l = labelOf(el);
      const lr = l && (l.innerText || '').trim() && shown(l);
      if (lr && hits(l, lr, null)) { r = {left: lr.left, top: lr.top, width: Math.min(lr.width, 24), height: lr.height}; label0 = l; }
    }
    let coveredBy = '';
    if (r && !label0 && !hits(el, r, labelOf(el))) {
      // covered by another element (chat widget, cookie banner, modal) or a decoy stacked underneath
      const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      let sig = '';
      for (let n = t; n && n !== document.body; n = n.parentElement) sig += ' ' + (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '');
      sig = sig.toLowerCase();
      coveredBy = /crisp|intercom|drift|tawk|hubspot|zendesk|chat|messenger|livechat/.test(sig) ? 'a chat widget'
        : /cookie|consent|gdpr|onetrust|cky/.test(sig) ? 'a cookie banner' : 'another element (modal/overlay)';
      r = null;
    }
    const isInput = ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName);
    if (r && isInput && trapName(el)) r = null;
    if (!r) {
      const text = (el.getAttribute('aria-label') || el.innerText || el.value || '').trim();
      if (coveredBy && !isInput && text && hidden.length < 6) {
        hidden.push({kind: el.tagName.toLowerCase(), hidden: true, label: text.slice(0, 40),
                     reason: 'covered by ' + coveredBy + ': close or scroll it away first'});
      } else if (isInput && hidden.length < 6) {
        const br = el.getBoundingClientRect();
        hidden.push({kind: el.tagName === 'INPUT' ? (el.type || 'text') : el.tagName.toLowerCase(), hidden: true,
                     label: (el.getAttribute('aria-label') || el.placeholder || el.name || el.id || '').slice(0, 40),
                     reason: trapName(el) ? 'looks like a bot trap' : coveredBy ? 'covered by ' + coveredBy + ': close it first'
                       : (br.top + br.height / 2 > innerHeight ? 'below the fold: scroll first' : 'not visible / not clickable')});
      }
      continue;
    }
    let label = el.getAttribute('aria-label') || el.placeholder || '';
    if (!label) { const l = labelOf(el); if (l) label = l.innerText; }
    // never echo what was typed: a password field's value used to show up as its label
    const valueOk = el.tagName === 'BUTTON' || ['submit', 'button', 'reset'].includes(el.type);
    if (!label) label = ((el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') ? (valueOk ? el.value : '') || el.name || el.type || ''
                         : (el.innerText || el.name || '')).trim();
    if (el.type === 'password') label = (el.getAttribute('aria-label') || el.placeholder || (labelOf(el) || {}).innerText || el.name || 'password').trim();
    const tag = el.tagName.toLowerCase();
    const kind = tag === 'input' ? (el.type || 'text') : tag;
    const row = {kind, label: label.trim().slice(0, 60), x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)};
    if (tag === 'input' && !['checkbox','radio','submit','button'].includes(el.type)) row.filled = !!el.value;
    if (el.type === 'checkbox' || el.type === 'radio') row.checked = el.checked;
    if (tag === 'select') {  // native popups never show in screenshots: list the options so the client can use select
      const opts = [...el.options].filter(o => o.value !== '' || o.index > 0).map(o => o.text.trim()).filter(Boolean);
      row.label = (el.getAttribute('aria-label') || (el.id && document.querySelector('label[for="' + el.id + '"]') || {}).innerText || el.name || 'select').trim().slice(0, 60);
      row.options = opts.slice(0, 40); row.selected = el.selectedIndex > 0 ? (el.options[el.selectedIndex].text || '').trim() : '';
    } else if (tag === 'input' && el.list) {
      row.options = [...el.list.options].map(o => (o.value || o.text || '').trim()).filter(Boolean).slice(0, 40);
    }
    if (el.disabled || el.getAttribute('aria-disabled') === 'true' || el.getAttribute('aria-busy') === 'true') row.disabled = true;
    out.push(row);
    if (out.length >= 40) break;
  }
  return out.concat(hidden);
}"""


_ERRORS_JS = """() => {
  const out = [], seen = new Set();
  const push = (t) => { t = (t || '').replace(/\\s+/g, ' ').trim(); if (t && t.length <= 200 && !seen.has(t)) { seen.add(t); out.push(t); } };
  const vis = (e) => { const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && st.visibility !== 'hidden' && st.display !== 'none'; };
  const sel = '[role=alert], [aria-live=assertive], .error, .errors, .invalid-feedback, .field-error, .form-error, .help-block.error, '
    + '[class*="error" i]:not(html):not(body), [class*="invalid" i]:not(input), [data-error], [id*="error" i]';
  // Loop 6 (Litlyx): utility classes such as "aria-invalid:ring-destructive" or "hover:text-error" on ordinary
  // buttons/menu items are not errors. Only plain class/id tokens that name an error count, and never controls.
  const errTok = (t) => !t.includes(':') && /(^|[-_])(error|errors|invalid|danger)([-_]|$)/i.test(t)
    && !/(^|[-_])(no|without|hide|hidden)[-_]/i.test(t) && !/boundary/i.test(t);
  const controls = 'button, a, input, select, textarea, option, label, nav, menu, [role=button], [role=menu], [role=menuitem], '
    + '[role=menubar], [role=tab], [role=link], [role=option], [role=navigation], [role=listbox]';
  for (const e of document.querySelectorAll(sel)) {
    if (out.length >= 6) break;
    if (e.matches(controls) || e.closest(controls) || e.querySelector('button, a, input, select, textarea')) continue;
    if (/route-announcer/i.test(e.id || '')) continue;
    const strong = e.matches('[role=alert], [aria-live=assertive], [data-error]');
    const named = [...e.classList].some(errTok) || (e.id && errTok(e.id));
    if (!strong && !named) continue;
    const text = (e.innerText || '').trim();
    if (text.length < 3) continue;
    if (e.children.length <= 3 && vis(e)) push(text);
  }
  for (const e of document.querySelectorAll('input, textarea, select')) {
    let bad = e.getAttribute('aria-invalid') === 'true';
    try { bad = bad || e.matches(':user-invalid'); } catch (x) {}
    if (bad && e.validationMessage && out.length < 8) push((e.getAttribute('aria-label') || e.name || e.type) + ': ' + e.validationMessage);
  }
  return out;
}"""


_CAPTCHA_JS = """() => {
  const f = [...document.querySelectorAll('iframe')].map(i => i.src || '');
  const scripts = [...document.scripts].map(x => x.src || '');
  const kind = f.some(u => u.includes('challenges.cloudflare.com')) || scripts.some(u => u.includes('turnstile')) || document.querySelector('.cf-turnstile, [name="cf-turnstile-response"]') ? 'turnstile'
    : f.some(u => u.includes('hcaptcha.com')) ? 'hcaptcha'
    : f.some(u => u.includes('/recaptcha/')) ? 'recaptcha' : '';
  if (!kind) return null;
  const tokens = [...document.querySelectorAll('[name="cf-turnstile-response"], [name="captcha"], [name="g-recaptcha-response"], [name="h-captcha-response"]')];
  const ready = tokens.some(t => (t.value || '').length > 20);
  // invisible / score reCAPTCHA (v3 badge, size=invisible) has nothing to click: it runs on submit
  // reCAPTCHA keeps its challenge iframe full-size in the DOM and hides it with visibility:hidden on a wrapper,
  // so a bounding box alone says "open" before the first submit and after the challenge is passed.
  const shown = el => {
    if (el.checkVisibility) return el.checkVisibility({opacityProperty: true, visibilityProperty: true});
    for (let e = el; e; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return false;
    }
    return true;
  };
  const challenge = kind === 'recaptcha' && [...document.querySelectorAll('iframe[src*="/recaptcha/"][src*="bframe"]')].some(i => {
    const r = i.getBoundingClientRect(); return r.width > 100 && r.height > 100 && r.top < innerHeight && r.bottom > 0 && shown(i); });
  const invisible = kind === 'recaptcha' && !f.some(u => u.includes('/recaptcha/') && !u.includes('size=invisible') && !u.includes('/bframe'))
    && !challenge;
  if (invisible) return {kind, token_ready: ready, invisible: true};
  return challenge ? {kind, token_ready: ready, challenge_open: true} : {kind, token_ready: ready};
}"""


_FOCUS_IS_TEXT_JS = """() => {
  const a = document.activeElement;
  if (!a) return false;
  if (a.isContentEditable || a.tagName === 'TEXTAREA' || a.tagName === 'SELECT') return true;
  return a.tagName === 'INPUT' && !['submit', 'button', 'checkbox', 'radio', 'image'].includes((a.type || '').toLowerCase());
}"""


async def _await_recaptcha_challenge(page: Any, url_before: str, budget_s: float = 10.0) -> None:
    """After a submit on a page with invisible reCAPTCHA, wait for its challenge before the screenshot.

    Loop 14 Featurebase: Continue runs grecaptcha.execute(); the image grid opens a few seconds later. The
    screenshot was taken first (spinner only), so the model clicked Continue again, which landed outside the grid,
    dismissed the challenge, and left the button spinning for the rest of the run.
    """
    st = await captcha_state(page) or {}
    if st.get("kind") != "recaptcha" or not st.get("invisible") or st.get("token_ready"):
        return
    try:  # a click that only focused a text field is not a submit
        typing = await page.evaluate(_FOCUS_IS_TEXT_JS)
    except Exception:  # noqa: BLE001
        typing = False
    if typing:
        return
    deadline = time.monotonic() + budget_s
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        try:
            if page.url != url_before:
                return
        except Exception:  # noqa: BLE001
            return
        st = await captcha_state(page) or {}
        if st.get("challenge_open") or st.get("token_ready") or not st:
            return


async def recaptcha_challenge_open(page: Any) -> bool:
    """True while a reCAPTCHA image/audio challenge is actually on screen."""
    st = await captcha_state(page) or {}
    return bool(st.get("challenge_open"))


# Loop 14 Appwrite: "... email address ... in its canonical form" (a toast) also means '+' aliases are refused.
_ALIAS_RE = __import__("re").compile(r"(?i)(alias|\+|plus)[^.]{0,60}(not allowed|not supported|isn.t allowed|invalid)|(not allowed|cannot)[^.]{0,40}(alias|\+)"
                                     r"|(e-?mail|address)[^.]{0,60}canonical|canonical (form|e-?mail|address)")


# The site refuses free-mail domains (Formbricks, study f80f043a: "Please sign up with your company email address.").
# Matched on inline form errors only: placeholders like "work@email.com" must not trigger it.
_WORK_EMAIL_RE = __import__("re").compile(
    r"(?i)(company|work|business|corporate|professional) e-?mail|free e-?mail|personal e-?mail|"
    r"(gmail|public|consumer) (e-?mail )?(addresses|domains?|providers?)[^.]{0,40}(not|aren.t)")


def work_email_required(inline_errors: list[str] | None) -> bool:
    return any(_WORK_EMAIL_RE.search(str(e)) for e in inline_errors or [])


async def _alias_rejected(page: Any) -> bool:
    try:
        text = await asyncio.wait_for(page.inner_text("body"), timeout=3)
    except Exception:  # noqa: BLE001
        return False
    return bool(_ALIAS_RE.search(text or ""))


async def captcha_state(page: Any) -> dict[str, Any] | None:
    try:
        return await asyncio.wait_for(page.evaluate(_CAPTCHA_JS), timeout=3)
    except Exception:  # noqa: BLE001
        return None


async def _fields(page: Any) -> list[dict[str, Any]]:
    """Visible controls with their exact centre (the website driver's element list, for the MCP client).

    Oct 11 Pingdom: the onboarding form sits in an iframe, so its controls (State, 'Start using Pingdom')
    were never listed and the model guessed coordinates outside the frame 27 times. Child iframes' controls
    are listed too, translated to page coordinates, if their centre is inside the 1280x800 frame."""
    try:
        rows = await asyncio.wait_for(page.evaluate(_FIELDS_JS), timeout=4)
    except Exception:  # noqa: BLE001
        rows = []
    for fr in list(getattr(page, "frames", []) or [])[1:8]:
        try:
            if fr.parent_frame is not page.main_frame:
                continue
            bb = await asyncio.wait_for((await fr.frame_element()).bounding_box(), timeout=2)
            if not bb or bb["width"] < 200 or bb["height"] < 100:
                continue  # captcha widgets, trackers
            sub = await asyncio.wait_for(fr.evaluate(_FIELDS_JS), timeout=4)
        except Exception:  # noqa: BLE001
            continue
        for r in sub or []:
            if r.get("hidden") or "x" not in r or "y" not in r:
                continue
            x, y = int(r["x"] + bb["x"]), int(r["y"] + bb["y"])
            if 0 <= x < VIEWPORT["width"] and 0 <= y < VIEWPORT["height"] and bb["y"] <= y <= bb["y"] + bb["height"]:
                rows.append({**r, "x": x, "y": y, "in_iframe": True})
    return rows


def _split_fields(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Clickable controls go in `fields`; hidden/off-screen/trap inputs are named apart, without coordinates."""
    rows = rows or []
    out: dict[str, Any] = {"fields": [r for r in rows if not r.get("hidden")]}
    hidden = [r for r in rows if r.get("hidden")]
    if hidden:
        out["hidden_fields"] = hidden
    return out


async def _inline_errors(page: Any) -> list[str]:
    try:
        return await asyncio.wait_for(page.evaluate(_ERRORS_JS), timeout=3)
    except Exception:  # noqa: BLE001
        return []


async def _observation(sim: SimSession, png: bytes, error: str = "") -> dict[str, Any]:
    errors = {"inline": await _inline_errors(sim.page), "console": list(sim.page_errors[-4:])}
    sim.page_errors.clear()
    return scrub(sim, {
        "page_errors": errors if (errors["inline"] or errors["console"]) else None,
        **_split_fields(await _fields(sim.page)),
        "captcha": await captcha_state(sim.page),
        "alias_rejected": await _alias_rejected(sim.page),
        "work_email_required": work_email_required(errors["inline"]),
        "png": png,
        "url": sim.page.url,
        "title": await _title(sim.page),
        "step": sim.step - 1,
        "steps_left": sim.steps_left(),
        "seconds_left": sim.seconds_left(),
        "error": error,
    })


async def record_step(
    sim: SimSession,
    *,
    kind: str,
    action_text: str,
    args: dict[str, Any],
    thought: str,
    error: str = "",
) -> dict[str, Any]:
    from mvp.a11y_agent import apply_gate_fields
    from mvp.opening_shot import upload_screenshot
    from mvp.study import note_first_value, schedule_persist

    page = sim.page
    await ensure_viewport(page)
    png = fit_frame(await _screenshot(page, timeout_ms=15000))
    from mvp.sim_mcp.report import frame_unrendered

    # A click that navigates often lands on the white frame / spinner before the next page paints.
    # Loop 13 Fider: 3 s was not enough for one mid-run navigation (blank step 8); allow up to 8 s.
    for _ in range(8):
        if not frame_unrendered(png):
            break
        await asyncio.sleep(1.0)
        png = fit_frame(await _screenshot(page, timeout_ms=15000))
    n = sim.step
    sim.step += 1
    study = sim.study
    shots = MVP_RUNS_DIR / study.id / sim.agent_id / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    name = f"step_{n}.png"
    (shots / name).write_bytes(png)
    (shots / "final.png").write_bytes(png)
    for f in (name, "final.png"):
        asyncio.get_running_loop().create_task(upload_screenshot(study.id, sim.agent_id, shots / f))
    url = page.url
    title = await _title(page)
    text = await _page_text(page)
    shot_url = f"/api/studies/{study.id}/agents/{sim.agent_id}/screenshots/{name}"
    step = {
        "step": n,
        "at": _now(),
        "action": action_text,
        "action_kind": kind,
        "action_args": args,
        "thought": scrub(sim, (thought or "").strip())[:1000],
        "thought_detail": {},
        "observation": title,
        "url": redact_url(url),
        "screenshot_url": shot_url,
        "final_screenshot_url": shot_url,
        "boxes": [],
        "outcome": "error" if error else "neutral",
        "error": scrub(sim, error),
        "state_sig": {"text": text[:1500], "canvas": "", "shapes": 0},
    }
    if n == 0:
        step["evidence_label"] = "Opening frame · before agent steps"
        step["opening_placeholder"] = False
        step["opening_blankish"] = False
    row = sim.row
    row["trace"] = [*row.get("trace", []), step]
    row["num_steps"] = len(row["trace"])
    row["last_action"] = action_text
    row["final_url"] = redact_url(url)
    row["final_dom"] = text[:FINAL_DOM_CHARS]
    row["final_marks"] = await _page_marks(page)
    row["final_screenshot_url"] = f"/api/studies/{study.id}/agents/{sim.agent_id}/screenshots/final.png"
    row["final_screenshot"] = row["final_screenshot_url"]
    row["page_url"] = row.get("page_url") or redact_url(url)
    if step["thought"]:
        thoughts = [*row.get("live_thoughts", []), {"at": _now(), "text": step["thought"][:400], "kind": "thinking"}]
        row["live_thoughts"] = thoughts[-24:]
    if kind in {"click", "double_click", "right_click", "type", "scroll"} and not row.get("first_action_at_ts"):
        apply_gate_fields(row, first_action_at_ts=time.time(), phase_ms={"first_action": int((time.time() - sim.started) * 1000)})
        note_first_value(study, row)
    study.phase = matrix_phase(study) if sim.matrix else f"Simulated user is working — step {n}"
    study.updated_at = _now()
    schedule_persist(study)
    return await _observation(sim, png, scrub(sim, error))


# ---------------------------------------------------------------- end


async def settle_final(sim: SimSession, max_s: float = 12.0) -> bool:
    """Before judging: if the last frame is a blank/spinner page (the client finished right after a click,
    e.g. FormBold 'Go to dashboard'), give the page up to max_s to paint and use that as final.png.
    A page still unrendered after that really is stuck, and the judge's hard rule fails it. Returns True if replaced."""
    from mvp.opening_shot import upload_screenshot
    from mvp.sim_mcp.report import frame_unrendered

    if sim.closed or sim.page is None or sim.study is None:
        return False
    shots = MVP_RUNS_DIR / sim.study.id / sim.agent_id / "screenshots"
    try:
        last = (shots / "final.png").read_bytes()
    except OSError:
        return False
    if not frame_unrendered(last):
        return False
    deadline = time.time() + max_s
    png = last
    while time.time() < deadline:
        await asyncio.sleep(1.5)
        try:
            if sim.new_page is not None:
                _follow_new_tab(sim)
            await ensure_viewport(sim.page)
            png = fit_frame(await _screenshot(sim.page, timeout_ms=8000))
        except Exception:  # noqa: BLE001
            continue
        if not frame_unrendered(png):
            break
    if png is last or frame_unrendered(png):
        sim.row["final_settle"] = f"still blank/spinner after {max_s:.0f}s"
        return False
    (shots / "final.png").write_bytes(png)
    asyncio.get_running_loop().create_task(upload_screenshot(sim.study.id, sim.agent_id, shots / "final.png"))
    sim.row["final_url"] = redact_url(sim.page.url)
    sim.row["final_dom"] = (await _page_text(sim.page))[:FINAL_DOM_CHARS]
    sim.row["final_marks"] = await _page_marks(sim.page)
    sim.row["final_settle"] = "final frame re-taken after the page finished loading"
    return True


async def close(sim: SimSession, *, reason: str, status: str = "") -> None:
    """Release the browser. status='' leaves the study state to the caller."""
    try:
        from mvp.sim_mcp import sms_lease

        sms_lease.release(sim.id)  # the shared SMS number is free again
    except Exception:  # noqa: BLE001
        pass
    if sim.closed:
        return
    sim.closed = True
    sim.close_reason = reason
    row = sim.row
    row["live_active"] = False
    if status and sim.matrix:
        row["status"] = "error" if status == "error" else "done"
        row["error"] = reason[:500] if status == "error" else ""
    elif status:
        row["status"] = "error" if status == "error" else "done"
        sim.study.status = status
        sim.study.phase = reason[:200]
        if status == "error":
            sim.study.error = reason[:500]
    seed = getattr(sim.bb, "backend", "") == "seed_vm"
    if seed and sim.context is not None:
        try:  # close only this user's context; the seed's Chromium stays up for the next one
            await asyncio.wait_for(sim.context.close(), timeout=15)
        except Exception:  # noqa: BLE001
            pass
    try:
        if sim.browser is not None:
            await sim.browser.close()
    except Exception:  # noqa: BLE001
        pass
    if seed:
        from mvp.sim_mcp import seed_backend

        seed_backend.release(sim.bb)
    sid = "" if seed else str(getattr(sim.bb, "id", "") or "")
    if sid:
        from capability.browserbase_client import close_session

        await asyncio.to_thread(close_session, sid)
    from mvp.study import persist_study

    if status and not sim.matrix:
        from mvp.study import finish_clocks

        finish_clocks(sim.study)
        await asyncio.to_thread(persist_study, sim.study)
    elif status:
        from mvp.sim_mcp import signup_gate
        from mvp.sim_mcp.report import maybe_finish_study

        if status == "error":
            signup_gate.cell_ended(sim.study, sim.row, signed_in_saved=False)
        await maybe_finish_study(sim.study)


async def _reaper(sim: SimSession) -> None:
    """Idle or over-budget sessions are closed so our Browserbase seats come back."""
    while not sim.closed:
        await asyncio.sleep(10)
        if sim.closed:
            return
        idle = time.time() - sim.last_used
        over = time.time() - sim.started > budget_s() + 60
        if idle > idle_s() or over:
            why = "Timed out (no action from the client)" if idle > idle_s() else "Time budget used up"
            async with sim.lock:
                if not sim.closed:
                    from mvp.sim_mcp.report import finalize

                    await finalize(sim, outcome="abandoned", notes=why)
            return
