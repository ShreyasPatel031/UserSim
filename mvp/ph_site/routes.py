"""Routes for /ph and /try (additive; mounted by mvp.server)."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

router = APIRouter()
STATIC = Path(__file__).resolve().parents[1] / "static"
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _client_ip(request: Request) -> str:
    """Rate-limit key. On Vercel the platform sets x-vercel-forwarded-for / x-real-ip (clients cannot spoof them);
    elsewhere use the socket peer. IPv6 is keyed per /64 so one allocation can't rotate addresses past the caps."""
    import ipaddress
    import os

    raw = ""
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
        raw = (request.headers.get("x-vercel-forwarded-for") or request.headers.get("x-real-ip") or "").split(",")[0]
    raw = raw.strip() or (request.client.host if request.client else "unknown")
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


async def _body(request: Request) -> dict:
    try:
        j = await request.json()
    except Exception:  # noqa: BLE001
        j = None
    if not isinstance(j, dict):
        raise HTTPException(400, "Send a JSON object.")
    return j


def _json(data, max_age: int = 60, cdn: int | None = None) -> JSONResponse:
    cc = f"public, max-age={max_age}"
    if cdn:   # let Vercel's edge keep it too, and serve the old copy while it refreshes
        cc += f", s-maxage={cdn}, stale-while-revalidate={cdn * 24}"
    headers = {"Cache-Control": cc}
    if cdn:   # Vercel's edge reads this one first
        headers["Vercel-CDN-Cache-Control"] = f"max-age={cdn}, stale-while-revalidate={cdn * 24}"
    return JSONResponse(data, headers=headers)


def _past_day(d: str) -> bool:
    """A Pacific day before yesterday: its board, forecast and explanations no longer change."""
    from datetime import date, timedelta

    from mvp.ph_site import live

    try:
        return date.fromisoformat(d) < date.fromisoformat(live.today_pt()) - timedelta(days=1)
    except Exception:  # noqa: BLE001
        return False


@router.get("/ph")
async def ph_page() -> FileResponse:
    return FileResponse(STATIC / "ph.html")


@router.get("/try")
async def try_page() -> FileResponse:
    return FileResponse(STATIC / "try.html")


def _data_down(exc: Exception) -> JSONResponse:
    print(f"[ph] data read failed: {exc!r}", flush=True)   # detail stays in server logs, never in the browser
    return JSONResponse({"error": "forecast data is unavailable right now"}, status_code=503,
                        headers={"Cache-Control": "no-store"})


# Last good no-day answer, kept in memory and refreshed in the background every 60 s, so a visitor never waits on
# storage reads (the first request after a restart is the only one that computes in line).
_TODAY = {"resp": None, "at": 0.0, "task": None}
_TODAY_REFRESH_S, _TODAY_MAX_AGE_S = 60, 900


async def _refresh_today():
    import time

    try:
        r = await _ph_today(None)
        if getattr(r, "status_code", 500) == 200:
            _TODAY["resp"], _TODAY["at"] = r, time.time()
    except Exception as exc:  # noqa: BLE001 - keep serving the last good answer
        print(f"[ph] today refresh failed: {exc!r}", flush=True)


async def _today_loop():
    while True:
        await asyncio.sleep(_TODAY_REFRESH_S)
        await _refresh_today()


@router.get("/api/ph/today")
async def ph_today(day: str | None = None):
    import time

    try:
        if day:
            return await _ph_today(day)
        if _TODAY["task"] is None:
            _TODAY["task"] = asyncio.create_task(_today_loop())
        if _TODAY["resp"] is None or time.time() - _TODAY["at"] > _TODAY_MAX_AGE_S:
            await _refresh_today()
        if _TODAY["resp"] is not None:
            r = _TODAY["resp"]
            return Response(content=r.body, status_code=200, media_type="application/json", headers={k: v for k, v in r.headers.items() if k.lower() not in ("content-length", "content-type")})
        return await _ph_today(None)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return _data_down(exc)


async def _ph_today(day: str | None):
    from mvp.ph_site import live

    if day and not DAY.match(day):
        raise HTTPException(400, "day must be YYYY-MM-DD")
    try:
        days = await asyncio.to_thread(live.available_days)
    except Exception:  # noqa: BLE001 - storage listing down: today and the requested day still work
        days = []
    today = live.today_pt()
    if today not in days:
        days = [today] + days            # today always exists: its board comes live from Product Hunt's API
    if day and day not in days and day < today:
        days = sorted(set(days) | {day}, reverse=True)
    # Never show another day's picks under today's date: no day given means today, forecasts or not.
    d = day if day in days else today
    try:
        view = await asyncio.to_thread(live.day_view, d)
    except Exception as exc:  # noqa: BLE001 - last resort: the live board alone, never a blank page
        print(f"[ph] day view failed: {exc!r}", flush=True)
        view = await asyncio.to_thread(live.board_only_view, d)
    view["days"] = days
    # Public pages show the 00:05 PT forecast only (Shreyas, Nov 22): every later read sees Product Hunt's own
    # hidden-vote order, so its score measures PH's order, not our model.
    # Two published forecasts (Shreyas, Nov 26): Product only (00:05) and Product + comments (order-free usersim_core,
    # read only from results/web/forecast_pre/; never the old 03:45 hybrid, which read PH's hidden vote order).
    view["points"] = [p for p in view.get("points") or [] if p.get("key") in ("0005", "PRE")]
    view["why"] = {k: v for k, v in (view.get("why") or {}).items() if k in ("0005", "after")}
    keys = {p["key"] for p in view["points"]}
    pre_live = any(p["key"] == "PRE" and not p.get("replay") for p in view["points"])
    view["lead_point"] = "PRE" if pre_live else ("0005" if "0005" in keys else ("PRE" if "PRE" in keys else None))
    try:
        view["pre_days"] = await asyncio.to_thread(live.pre_days)
    except Exception:  # noqa: BLE001 - optional
        view["pre_days"] = []
    try:
        view["accuracy"] = await asyncio.to_thread(live.accuracy)
        agg = await asyncio.to_thread(live.live_aggregate, view)
        for tab, row in agg.items():   # the live row = every live day so far, today included while it runs
            rows = [r for r in view["accuracy"].get(tab, []) if r.get("flag") != "live"]
            view["accuracy"][tab] = [row] + rows
        # Product + comments: only its own order-free live record (from live_aggregate); never the old 03:45 rows.
        pre_rows = [r for r in view["accuracy"].get("pre", []) if r.get("flag") == "live" and "settled" in r]
        bt = await asyncio.to_thread(live.pre_backtest)     # labelled backtest (replayed), never the headline
        view["accuracy"]["pre"] = pre_rows + ([bt] if bt else [])
    except Exception:  # noqa: BLE001 - the accuracy line is optional
        view["accuracy"] = {}
    try:
        view["input_flag"] = await asyncio.to_thread(live.input_flag, d)
    except Exception:  # noqa: BLE001 - the input warning is optional
        view["input_flag"] = None
    if _past_day(d):
        return _json(view, 600, 3600)
    if not day:
        await asyncio.to_thread(save_boot, view)
    return _json(view, 30, 30)


BOOT_PATH = "site/boot/today.json"
_boot_saved = [0.0]


def save_boot(view: dict) -> None:
    """Keep the last good 'today' answer in storage (at most once a minute), so the landing page can ship it inline
    and every visitor sees a score and a board at once, even on a cold server; the page then refreshes it."""
    import json
    import time

    from mvp.ph_site import gcs

    if time.time() - _boot_saved[0] < 60 or not view.get("launches"):
        return
    _boot_saved[0] = time.time()
    try:
        gcs._bucket().blob(f"{gcs.ROOT}/{BOOT_PATH}").upload_from_string(
            json.dumps(view, separators=(",", ":")), content_type="application/json")
    except Exception as exc:  # noqa: BLE001 - the snapshot is a speed-up, never a reason to fail the request
        print(f"[ph] boot snapshot not saved: {exc!r}", flush=True)


def boot_html(page: str) -> str:
    """The landing page with the last good board inlined (a JSON script tag the page draws before fetching)."""
    from mvp.ph_site import gcs

    try:
        raw = gcs.read_bytes(BOOT_PATH, ttl=20)
    except Exception as exc:  # noqa: BLE001
        print(f"[ph] boot snapshot not read: {exc!r}", flush=True)
        raw = None
    if not raw:
        return page
    tag = '<script id="boot" type="application/json">' + raw.decode().replace("</", "<\\/") + "</script>"
    return page.replace("</head>", tag + "\n</head>", 1)


@router.api_route("/api/ph/cron/snapshot", methods=["GET", "POST"])
async def ph_cron_snapshot(request: Request):
    """Scheduler entry point (every 15 min on the clock PT, and 23:50 PT): append this slot's leaderboard snapshot.
    Needs `Authorization: Bearer <CRON_SECRET>` (Vercel Cron sends exactly this)."""
    import hmac
    import os

    from mvp.ph_site import ph_live

    secret = os.environ.get("CRON_SECRET", "")
    if len(secret) < 16:
        return JSONResponse({"error": "CRON_SECRET is not set on this server"}, status_code=503)
    if not hmac.compare_digest(request.headers.get("authorization", ""), f"Bearer {secret}"):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        return JSONResponse(await asyncio.to_thread(ph_live.append_slot), headers={"Cache-Control": "no-store"})
    except Exception as exc:  # noqa: BLE001
        print(f"[ph_live] cron failed: {exc!r}", flush=True)
        return JSONResponse({"error": "snapshot failed", "kind": type(exc).__name__}, status_code=500)


@router.get("/api/ph/health")
async def ph_health():
    """Which data reads work on this deployment and how long they take (no secrets, no data values)."""
    import os
    import time

    from mvp.ph_site import gcs, live

    def probe():
        out = {}
        for name, fn in (("list_days", live.available_days),
                         ("scoreboard", lambda: bool(gcs.read_json("results/web/scoreboard.json", ttl=0))),
                         ("forecast_0005", lambda: bool(live.forecasts(live.available_days()[0]))),
                         ("person_index", lambda: gcs.read_bytes("site/person_index_v1.npz", ttl=0) is not None)):
            t = time.time()
            try:
                v = fn()
                out[name] = {"ok": bool(v), "ms": int((time.time() - t) * 1000)}
            except Exception as exc:  # noqa: BLE001
                out[name] = {"ok": False, "ms": int((time.time() - t) * 1000), "error": type(exc).__name__}
        return out

    checks = await asyncio.to_thread(probe)
    from mvp.ph_site import ph_live
    try:
        await asyncio.to_thread(lambda: ph_live.board(live.today_pt()))  # refreshes it if older than a minute
    except Exception:  # noqa: BLE001 - reported through health() below
        pass
    lb = await asyncio.to_thread(ph_live.health)
    checks["live_board"] = {"ok": bool(lb["configured"] and lb["age_s"] is not None and lb["age_s"] < 600), "ms": 0,
                            **{k: lb[k] for k in ("configured", "age_s", "launches", "last_ok_at", "last_error", "last_error_at")}}
    ts = await asyncio.to_thread(ph_live.ts_health, live.today_pt())
    checks["live_record"] = {"ok": "error" not in ts, "ms": 0, **ts}
    try:                                   # /try needs its code and numpy to import on this server
        from mvp.ph_site import person_e5, try_sim  # noqa: F401
        checks["try_imports"] = {"ok": True, "ms": 0}
    except Exception as exc:  # noqa: BLE001
        checks["try_imports"] = {"ok": False, "ms": 0, "error": type(exc).__name__}
    return JSONResponse({"ok": all(c["ok"] for c in checks.values()), "checks": checks,
                         "try_configured": len(os.environ.get("TRY_SIGNING_KEY", "")) >= 32,
                         "on_vercel": bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))},
                        headers={"Cache-Control": "no-store"})


@router.get("/api/ph/explain")
async def ph_explain(day: str = ""):
    from mvp.ph_site import live
    d = day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or "") else live.today_pt()
    try:
        lu = await asyncio.to_thread(live._lineup, d)
        ids = {str(k) for k in lu}
        out = await asyncio.to_thread(live.explain, d, ids) or {"launches": {}}
        return _json(out, 600, 3600) if _past_day(d) else _json(out, 120, 120)
    except Exception as exc:  # noqa: BLE001 - optional panel, never a blank page
        print(f"[ph] explain failed: {exc!r}", flush=True)
        return _json({"launches": {}}, 30)


@router.get("/api/ph/weekly")
async def ph_weekly():
    from mvp.ph_site import live

    try:
        return _json(await asyncio.to_thread(live.weekly) or {}, 300)
    except Exception as exc:  # noqa: BLE001
        return _data_down(exc)


def _err(exc: Exception) -> JSONResponse:
    from mvp.ph_site.safe_fetch import FetchError

    from mvp.ph_site.try_sim import BadToken, NotConfigured

    if isinstance(exc, NotConfigured):
        return JSONResponse({"error": str(exc)}, status_code=503)
    if isinstance(exc, BadToken):
        return JSONResponse({"error": str(exc)}, status_code=403)
    if isinstance(exc, PermissionError):
        return JSONResponse({"error": str(exc)}, status_code=429)
    if isinstance(exc, (FetchError, ValueError)):
        return JSONResponse({"error": str(exc)}, status_code=422)
    print(f"[try] error {exc!r}", flush=True)
    return JSONResponse({"error": "Something went wrong on our side. Try again in a minute."}, status_code=500)


def _load_try():
    """Import the simulator; a missing dependency is a clean 503, never a raw server error."""
    try:
        from mvp.ph_site import try_sim
        return try_sim
    except ImportError as exc:
        print(f"[try] import failed: {exc!r}", flush=True)
        raise HTTPException(503, "The simulator is unavailable on this server right now.") from None


@router.post("/api/try/page")
async def try_page_step(request: Request):
    try_sim = _load_try()
    body = await _body(request)
    url = str(body.get("url") or "")[:2000]
    try:
        return JSONResponse(await asyncio.wait_for(try_sim.step_page(url, _client_ip(request)), timeout=45))
    except asyncio.TimeoutError:
        return JSONResponse({"error": "Reading the page took too long."}, status_code=504)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@router.post("/api/try/text")
async def try_text_step(request: Request):
    try_sim = _load_try()
    body = await _body(request)
    try:
        return JSONResponse(await asyncio.wait_for(try_sim.step_text(
            str(body.get("name") or "")[:200], str(body.get("tagline") or "")[:300],
            str(body.get("description") or "")[:4000], _client_ip(request)), timeout=45))
    except asyncio.TimeoutError:
        return JSONResponse({"error": "Reading the description took too long."}, status_code=504)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@router.post("/api/try/{step}")
async def try_step(step: str, request: Request):
    try_sim = _load_try()
    body = await _body(request)
    tok = str(body.get("token") or "")[:2000]
    try:
        if step == "people":
            return JSONResponse(await asyncio.wait_for(try_sim.step_people(tok), timeout=30))
        if step == "launch":
            return JSONResponse(await asyncio.to_thread(try_sim.step_launch, tok))
        if step == "reactions":
            return JSONResponse(await asyncio.wait_for(try_sim.step_reactions(tok), timeout=45))
        if step == "asks":
            return JSONResponse(await asyncio.wait_for(try_sim.step_asks(tok), timeout=50))
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    raise HTTPException(404, "unknown step")

