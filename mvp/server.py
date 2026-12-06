"""UserSim MVP — local API + frontpage."""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any
import os
import re
import sys
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import json
from datetime import datetime, timezone

from mvp.paths import MVP_RUNS_DIR
from mvp.secrets_store import install as _install_secrets

_install_secrets()

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

STATIC = Path(__file__).resolve().parent / "static"
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))

app = FastAPI(title="UserSim MVP", version="0.1.0")

# MCP endpoint (/mcp): a coding agent drives one simulated user on our seed VM browsers.
if os.environ.get("MVP_MCP", "1").lower() not in {"0", "false", "no"}:
    from mvp.sim_mcp.server import mount as _mount_mcp

    _mount_mcp(app)

# Client QA portal (/qa): sign-in, builds and tests from LambdaTest/Bitrise, per-user MCP key for the client's Claude.
from mvp.qa_portal import make_router as _qa_router  # noqa: E402

app.include_router(_qa_router())


@app.on_event("startup")
async def _prime_browser_sessions() -> None:
    """Have a Browserbase session ready before the Run click."""
    if os.environ.get("MVP_A11Y_LOOP", "1").lower() in {"0", "false", "no"}:
        return
    from mvp.a11y_agent import prime_sessions

    # Idle primes sit inside the 25-session cap. A 24-agent study reuses any
    # primed session as one of the 24, so the default is zero extra sessions.
    raw = (os.environ.get("MVP_PRIME_SESSIONS") or "0").strip()
    try:
        prime_n = max(0, int(raw))
    except ValueError:
        prime_n = 0
    prime_sessions(prime_n)


@app.on_event("startup")
async def _check_signup_inbox() -> None:
    """Signup uses Gmail plus-aliases only; say so loudly at boot if creds are missing."""
    from mvp.signup_inbox import GMAIL_MISSING_MSG, gmail_available

    if not gmail_available():
        print(f"ERROR {GMAIL_MISSING_MSG}. Every in-run signup will fail with gmail_inbox_missing.", flush=True)


@app.on_event("startup")
async def _recover_interrupted() -> None:
    """Studies a previous process left running are marked interrupted, and their browsers released."""
    from mvp.study import recover_interrupted_studies

    async def _run() -> None:
        # Wait past the quiet window so a study still live in another process
        # on this disk has rewritten its snapshot and is left alone.
        await asyncio.sleep(float(os.environ.get("MVP_RECOVER_DELAY_S") or "100"))
        try:
            fixed = await asyncio.to_thread(recover_interrupted_studies)
            if fixed:
                print(f"marked {len(fixed)} interrupted studies: {', '.join(f[:8] for f in fixed)}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"interrupted-study recovery failed: {exc!r}", flush=True)

    asyncio.get_running_loop().create_task(_run())

@app.on_event("startup")
async def _big_thread_pool() -> None:
    """Size the default thread pool for 100+ agents (see mvp/executor.py)."""
    from mvp.executor import ensure_default_executor

    ensure_default_executor()


@app.on_event("startup")
async def _warm_study_list() -> None:
    """Build the /live study list once in the background so the first list call is not a cold GCS pass."""
    if os.environ.get("MVP_WARM_STUDY_LIST", "1").lower() in {"0", "false", "no"}:
        return

    async def _run() -> None:
        await asyncio.sleep(2)
        try:
            from mvp.gcs_store import list_mvp_studies

            await asyncio.to_thread(list_mvp_studies, limit=200)
        except Exception as exc:  # noqa: BLE001
            print(f"study list warm failed: {exc!r}", flush=True)

    asyncio.get_running_loop().create_task(_run())


if STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
# Logo, hero video and poster. They live under mvp/static/atelier (the VM's pull-deploy copies mvp/, not public/)
# and keep their public URL /atelier/<file>.
_ATELIER_PUBLIC = STATIC / "atelier"
if _ATELIER_PUBLIC.is_dir():
    app.mount("/atelier", StaticFiles(directory=_ATELIER_PUBLIC), name="atelier")
_TRACE_PUBLIC = ROOT / "public" / "bakeoff-traces"
if _TRACE_PUBLIC.is_dir() and not IS_VERCEL:
    app.mount(
        "/bakeoff-traces",
        StaticFiles(directory=_TRACE_PUBLIC),
        name="bakeoff_traces",
    )


@app.exception_handler(Exception)
async def unhandled_exception(_request, exc: Exception):
    return JSONResponse(
        {"detail": str(exc) or repr(exc), "status": "error"},
        status_code=500,
    )


class StudyRequest(BaseModel):
    url: str = Field(min_length=3, max_length=2000)
    email: str | None = Field(default=None, max_length=200)
    segment: str | None = Field(default=None, max_length=2000)
    customers: str | None = Field(default=None, max_length=2000)
    competitors: list[str] = Field(default_factory=list)
    tasks: list[str | dict[str, Any]] = Field(default_factory=list)
    personas: list[dict[str, Any]] = Field(default_factory=list)  # 6 x {name, bio}; empty = planned from the page
    test_mode: bool = False  # rejected — see docs/E2E_TEST.md
    skip_competitors: bool = False  # rejected — see docs/E2E_TEST.md
    max_agents: int | None = Field(default=None, ge=1, le=75)
    backend: str = Field(default="default", pattern="^(default)$")


def _normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Product URL is required")
    if not re.match(r"^https?://", url, flags=re.I):
        url = "https://" + url
    return url


async def _landing_url(url: str) -> str:
    """Where the product URL really lands (notion.so -> www.notion.com).

    Agents end on the redirected host. Keeping the pre-redirect host made
    every product run look like it had wandered to another site.
    """
    from urllib.parse import urlsplit

    import httpx

    try:
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=True, headers={"user-agent": "Mozilla/5.0"}) as client:
            resp = await client.get(url)
            final = str(resp.url)
            # A "Redirecting..." page (drift.com) moves with a meta refresh that httpx does not follow.
            m = re.search(r'http-equiv=["\']?refresh["\']?[^>]*url=([^"\'>\s]+)', resp.text[:4000], re.I)
            if m and m.group(1).startswith("http"):
                final = str((await client.get(m.group(1))).url)
    except Exception:
        return url
    a = (urlsplit(url).hostname or "").removeprefix("www.")
    b = (urlsplit(final).hostname or "").removeprefix("www.")
    if not b or a == b:
        return url
    # Follow a redirect to a different host to the page it lands on: keeping the typed path on the new
    # host sent anthropic.com/api to claude.com/api (a 404) instead of claude.com/platform/api.
    parts = urlsplit(final)
    return f"https://{parts.hostname}{parts.path or '/'}"


def _study_list_key(url: str | None, study_id: str | None = None) -> str:
    """One sidebar row per product URL (host + path), not per historical run id."""
    from urllib.parse import urlparse

    raw = (url or "").strip()
    if not raw:
        return f"id:{(study_id or '').strip()}"
    try:
        p = urlparse(raw if re.match(r"^https?://", raw, flags=re.I) else "https://" + raw)
    except Exception:
        return f"id:{(study_id or raw).strip()}"
    host = (p.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (p.path or "/").rstrip("/") or "/"
    return f"{host}{path}"


def _dedupe_studies_one_per_url(rows: list[dict]) -> list[dict]:
    """Keep a single latest run per product URL for /live."""
    rank = {
        "running": 0,
        "pending": 1,
        "queued": 2,
        "complete": 3,
        "error": 4,
        "abandoned": 5,
    }
    best: dict[str, dict] = {}
    for row in rows:
        key = _study_list_key(row.get("url"), str(row.get("id") or ""))
        cur = best.get(key)
        if cur is None:
            best[key] = row
            continue
        r_new = rank.get(str(row.get("status") or ""), 9)
        r_old = rank.get(str(cur.get("status") or ""), 9)
        if r_new < r_old:
            best[key] = row
            continue
        if r_new > r_old:
            continue
        if str(row.get("updated_at") or "") >= str(cur.get("updated_at") or ""):
            best[key] = row
    out = list(best.values())
    out.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return out


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    # Browsers ask for /favicon.ico on their own (tabs, history, bookmarks): answer with the Atelier logo.
    return FileResponse(STATIC / "atelier" / "logo.png", media_type="image/png",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/")
async def landing(request: Request) -> FileResponse:
    # Atelier landing page; the simulator itself lives at /app.
    # Old watch links (/?study=<id>) still open the live stage.
    page = STATIC / "landing.html"
    if request.query_params.get("study"):
        page = STATIC / "index.html"
    if not page.is_file():
        page = STATIC / "index.html"
    if not page.is_file():
        raise HTTPException(status_code=503, detail="Frontend not bundled")
    if page.name == "landing.html":   # ship the last good board inline: a score and a leaderboard on first paint
        from mvp.ph_site.routes import boot_html
        html = await asyncio.to_thread(boot_html, page.read_text())
        return HTMLResponse(html, headers={"Cache-Control": "public, max-age=0, must-revalidate"})
    return FileResponse(page)


@app.get("/app")
async def index() -> FileResponse:
    if not (STATIC / "index.html").is_file():
        raise HTTPException(status_code=503, detail="Frontend not bundled")
    return FileResponse(STATIC / "index.html")


from mvp.ph_site.routes import router as _ph_site_router  # noqa: E402  /ph and /try (Product Hunt pages)

app.include_router(_ph_site_router)


@app.get("/live")
async def live_page() -> FileResponse:
    path = STATIC / "live.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Live dashboard not bundled")
    return FileResponse(path)


def _escape_html(value: object) -> str:
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _trace_anchor(agent_id: object, step: object) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "-", str(agent_id or "agent"))
    return f"trace-{safe}-{step}"


def _metrics_html(metrics: object) -> str:
    if not isinstance(metrics, dict) or not metrics.get("n"):
        return ""
    steps = metrics.get("median_steps")
    steps_txt = "—" if steps is None else f"{float(steps):.1f}"

    def _sec(value: object) -> str:
        if not isinstance(value, (int, float)):
            return "—"
        return f"{float(value):.1f}s"

    model = metrics.get("model") or ""
    provider = metrics.get("model_provider") or ""
    model_txt = " ".join(part for part in (str(model), str(provider)) if part).strip()
    model_html = f"<span>{_escape_html(model_txt)}</span>" if model_txt else ""
    changed_n = metrics.get("changed_page_n", metrics.get("left_start_n", 0))
    changed_pct = metrics.get("changed_page_pct", metrics.get("left_start_pct", 0))
    return (
        '<p class="stat-strip" id="work-metrics">'
        f"<span><strong>{steps_txt}</strong> median steps</span>"
        f"<span><strong>{changed_pct}%</strong> changed page state "
        f"({changed_n}/{metrics.get('n')})</span>"
        f"<span><strong>{metrics.get('task_success_rate', 0)}%</strong> task success on the final state "
        f"({metrics.get('task_success_n', 0)}/{metrics.get('n')})</span>"
        f"<span><strong>{_sec(metrics.get('step_latency_p50'))}</strong> step p50 / "
        f"<strong>{_sec(metrics.get('step_latency_p95'))}</strong> p95</span>"
        f"{model_html}"
        "</p>"
    )


def _render_report_html(data: dict) -> str:
    """Server-rendered report. Claims cite a real step screenshot and final URL."""
    data = _with_report_insights(data)
    summary = data.get("summary") or {}
    insights = summary.get("insights") if isinstance(summary, dict) else None
    if not isinstance(insights, dict) or not insights.get("headline"):
        study_id = _escape_html(data.get("id"))
        return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>UserSim — Report</title>
<link rel="stylesheet" href="/static/styles.css?v=65" /></head><body>
<header class="site-header"><a class="logo" href="/">UserSim</a>
<a class="header-back" href="/">← Back to simulation</a></header>
<main class="main-url-first report-main"><p class="brief-empty">No summary on this study yet.
<a href="/live?study={study_id}">Open live view</a></p></main></body></html>"""

    runs = {
        str(r.get("agent_id")): r
        for r in (data.get("agent_results") or [])
        if isinstance(r, dict) and r.get("agent_id")
    }

    def claim_cards(claims: object, kind: str) -> str:
        rows = claims if isinstance(claims, list) else []
        if not rows:
            label = "strength" if kind == "strength" else "weakness"
            return f'<p class="empty-claim">None. The traces do not support a specific {label}.</p>'
        cards = []
        for claim in rows:
            if not isinstance(claim, dict):
                continue
            cites = []
            for ev in claim.get("evidence") or []:
                if not isinstance(ev, dict):
                    continue
                anchor = _trace_anchor(ev.get("agent_id"), ev.get("step"))
                shot = ev.get("screenshot_url") or ""
                img = (
                    f'<a class="shot" href="#{anchor}"><img src="{_escape_html(shot)}" alt="Step { _escape_html(ev.get("step")) } screenshot" /></a>'
                    if shot
                    else ""
                )
                final = ev.get("final_url") or ""
                final_html = (
                    f'<a href="{_escape_html(final)}" target="_blank" rel="noopener">final URL</a>'
                    if final
                    else ""
                )
                cites.append(
                    '<div class="cite">'
                    f"{img}<div>"
                    f'<p class="who">{_escape_html(ev.get("persona_name"))} · {_escape_html(ev.get("task_title"))}</p>'
                    f'<p class="detail">{_escape_html(ev.get("detail") or ev.get("action"))}</p>'
                    f'<p class="links"><a href="#{anchor}">Open trace · step {_escape_html(ev.get("step"))}</a> {final_html}</p>'
                    "</div></div>"
                )
            cards.append(
                f'<article class="claim-card {kind}"><p>{_escape_html(claim.get("claim"))}</p>{"".join(cites)}</article>'
            )
        return "".join(cards)

    rows = insights.get("comparisons") or []
    body_rows = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        time = "—" if row.get("median_time_s") is None else f'{row.get("median_time_s")}s'
        steps = "—" if row.get("median_steps") is None else f'{float(row["median_steps"]):.1f}'
        pct = int(round(float(row.get("success_rate") or 0) * 100))
        p50 = "—" if row.get("step_latency_p50") is None else f'{row.get("step_latency_p50")}s'
        p95 = "—" if row.get("step_latency_p95") is None else f'{row.get("step_latency_p95")}s'
        changed = row.get("changed_page_pct", row.get("left_start_pct", 0))
        body_rows.append(
            "<tr>"
            f"<td>{_escape_html(row.get('site_label') or row.get('site_key'))}</td>"
            f"<td>{row.get('ok')}/{row.get('n')} ({pct}%)</td>"
            f"<td>{changed}%</td>"
            f"<td>{steps}</td><td>{p50}</td><td>{p95}</td><td>{time}</td>"
            f"<td>{row.get('friction_n') or 0}</td></tr>"
        )
    if insights.get("tie_note"):
        tie_html = f'<p id="tie-note" class="tie-note">{_escape_html(insights.get("tie_note"))}</p>'
    elif body_rows:
        tie_html = (
            '<p id="tie-note" class="tie-note">Task-success rates differ, so steps, time, and friction '
            "are listed beside the rates and are not used to break a tie.</p>"
        )
    else:
        tie_html = '<p id="tie-note" class="tie-note">No site comparison — the study has no finished runs.</p>'
    table = ""
    if body_rows:
        table = (
            '<div class="compare-wrap"><table id="compare-table"><thead><tr>'
            "<th>Site</th><th>Task success</th><th>Changed page</th><th>Median steps</th><th>Step p50</th><th>Step p95</th><th>Median time</th><th>Friction notes</th>"
            f"</tr></thead><tbody>{''.join(body_rows)}</tbody></table></div>"
        )

    # One trace section per cited agent step that has a screenshot.
    cited: list[tuple[str, int]] = []
    for bucket in ("strengths", "weaknesses"):
        for claim in insights.get(bucket) or []:
            if not isinstance(claim, dict):
                continue
            for ev in claim.get("evidence") or []:
                if isinstance(ev, dict) and ev.get("agent_id") is not None:
                    cited.append((str(ev["agent_id"]), int(ev.get("step") or 0)))
    traces = []
    seen_agents: set[str] = set()
    for agent_id, _step in cited:
        if agent_id in seen_agents:
            continue
        seen_agents.add(agent_id)
        run = runs.get(agent_id) or {}
        shots = [
            s
            for s in (run.get("trace") or [])
            if isinstance(s, dict) and s.get("screenshot_url") and isinstance(s.get("step"), int)
        ]
        if not shots:
            continue
        nav = " ".join(
            f'<a href="#{_trace_anchor(agent_id, s.get("step"))}">step {s.get("step")}</a>'
            for s in shots
        )
        final = run.get("final_url") or ""
        final_html = (
            f' · <a href="{_escape_html(final)}" target="_blank" rel="noopener">{_escape_html(final)}</a>'
            if final
            else ""
        )
        for shot in shots:
            anchor = _trace_anchor(agent_id, shot.get("step"))
            traces.append(
                f'<section id="{anchor}" class="panel trace-target">'
                f"<h2>Trace</h2>"
                f'<p class="section-sub">{_escape_html(run.get("persona_name"))} — '
                f'{_escape_html(run.get("task_title"))}{final_html}</p>'
                f'<p class="step-nav">{nav}</p>'
                f'<figure class="trace-shot"><img src="{_escape_html(shot.get("screenshot_url"))}" '
                f'alt="Step {shot.get("step")}" /></figure>'
                f'<p class="trace-action"><strong>Step {shot.get("step")}.</strong> '
                f'{_escape_html(shot.get("action"))}</p></section>'
            )

    note = insights.get("evidence_note") or ""
    note_html = f'<p id="evidence-note" class="evidence-note">{_escape_html(note)}</p>' if note else ""
    title = _escape_html(data.get("url") or "Study report")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>UserSim — Report</title>
<link rel="stylesheet" href="/static/styles.css?v=65" />
<style>.trace-target{{display:none}}.trace-target:target{{display:block}}.cite a.shot{{display:block;padding:0;border:1px solid var(--border);border-radius:6px;background:#111;overflow:hidden}}.cite a.shot img{{width:112px;height:72px;object-fit:cover;object-position:top;display:block}}</style>
</head><body>
<header class="site-header"><a class="logo" href="/">UserSim</a>
<a class="header-back" href="/">← Back to simulation</a></header>
<main class="main-url-first report-main">
<section id="results" class="results">
<section class="panel summary-panel">
<h2 id="report-title">{title}</h2>
<p id="headline" class="headline">{_escape_html(insights.get("headline"))}</p>
{note_html}
{_metrics_html(insights.get("work_metrics"))}
<div class="insight-grid">
<div><h4>Strengths</h4>{claim_cards(insights.get("strengths"), "strength")}</div>
<div><h4>Weaknesses</h4>{claim_cards(insights.get("weaknesses"), "weakness")}</div>
</div>
<div id="compare-block"><h4>Site comparison</h4>{tie_html}{table}</div>
</section>
{"".join(traces)}
</section>
</main>
<footer><p>UserSim runs synthetic user simulations — a complement to, not a replacement for, real interviews.</p></footer>
</body></html>"""


@app.get("/report")
async def report_page(request: Request):
    """Generic study report. The page shell matches /blandai; data comes from the study API."""
    del request
    path = STATIC / "report.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Report page not bundled")
    return FileResponse(path)


@app.get("/api/studies")
async def list_studies(limit: int = 40):
    """List recent studies (in-memory first, then GCS) for the live dashboard."""
    from mvp.gcs_store import list_mvp_studies
    from mvp.study import STUDIES

    rows: list[dict] = []
    seen: set[str] = set()
    # Local / current process runs first — /live should show what's actually running.
    for study in sorted(
        list(STUDIES.values()),
        key=lambda s: s.updated_at or s.created_at or "",
        reverse=True,
    ):
        # Count straight off the in-memory rows. study_to_dict here copied every
        # step's accessibility tree for every study this process ever ran.
        live = study.live_sessions or {}
        live_items = list(live.values()) if isinstance(live, dict) else list(live or [])
        rows.append(
            {
                "id": study.id,
                "url": study.url,
                "segment": study.segment,
                "status": study.status,
                "phase": study.phase,
                "updated_at": study.updated_at,
                "agents": len(live_items) or len(study.tasks or []),
                "steps": sum(len(s.get("trace") or []) for s in live_items if isinstance(s, dict)),
                "running_agents": sum(
                    1
                    for s in live_items
                    if isinstance(s, dict) and s.get("status") in {"running", "starting"}
                ),
                "persona_count": len(study.personas or []),
                "task_count": len(study.tasks or []),
                "has_done": study.status == "complete",
                "source": "memory",
            }
        )
        seen.add(study.id)

    # Pull enough GCS history that dedupe-by-URL still surfaces recent products
    # (mass kill rewrites many study.json blobs and can bury a fresh run).
    try:
        remote = await asyncio.wait_for(
            asyncio.to_thread(list_mvp_studies, limit=max(limit * 5, 100)),
            timeout=8.0,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"list_mvp_studies failed/timeout: {exc!r}", flush=True)
        remote = []
    for s in remote or []:
        sid = str((s or {}).get("id") or "")
        if not sid or sid in seen:
            continue
        s = dict(s)
        s.setdefault("source", "gcs")
        rows.append(s)
        seen.add(sid)

    rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    # /live should show one row per product, not every historical GCS run.
    rows = _dedupe_studies_one_per_url(rows)
    return {"studies": rows[: max(1, min(limit, 100))]}


_SEED_RUNNERS: dict[str, Any] = {}  # study id -> runner process (kept so it is not garbage-collected)


async def _start_seed_study(body: StudyRequest) -> dict[str, Any]:
    """Run a website full study on our seed VMs: the same 108-cell MCP study clients run (docs/E2E_TEST.md).

    Starts scripts/mcp_study_runner.py against this server's /mcp (usersim_start_study plans the competitors,
    personas and tasks with the website's planner; every cell runs on a seed browser) and returns the study id as
    soon as the runner prints it. The report is the usual /report?study=<id>.
    """
    import sys
    import tempfile

    from mvp.e2e_study import E2EStudyRejected, reject_disallowed_flags, validate_supplied_counts

    try:
        reject_disallowed_flags(test_mode=body.test_mode, skip_competitors=body.skip_competitors)
        validate_supplied_counts(body.competitors, body.personas, body.tasks)
        if bool(body.personas) != bool(body.tasks):
            raise E2EStudyRejected("Give both 6 personas and 6 tasks, or neither (then they are planned from the page).")
        for p in body.personas:
            if not str((p or {}).get("bio") or "").strip():
                raise E2EStudyRejected("Every persona needs a bio.")
    except E2EStudyRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    url = await _landing_url(_normalize_url(body.url))
    root = Path(os.environ.get("MVP_RUNNER_ROOT") or (Path(tempfile.gettempdir()) / "usersim_runner"))
    root.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": f"{ROOT / 'src'}:{ROOT}"}
    if os.environ.get("MVP_RUNNER_MCP_URL"):
        env["USERSIM_MCP_URL"] = os.environ["MVP_RUNNER_MCP_URL"]
    token = ""
    try:
        from mvp.sim_mcp.server import current_tokens

        token = next((t for t, role in current_tokens() if role in {"user", "admin"}), "")
    except Exception:  # noqa: BLE001 - no tokens configured: anonymous caps apply
        token = ""
    if token:
        env["MCP_CLIENT_TOKEN"] = token
    args = [sys.executable, os.environ.get("MVP_RUNNER_SCRIPT") or str(ROOT / "scripts" / "mcp_study_runner.py"), url, "--out", str(root),
            "--parallel", os.environ.get("MVP_RUNNER_PARALLEL") or ("12" if token else "5")]
    comps = [c.strip() for c in body.competitors if c and c.strip()]
    if comps:
        args += ["--competitors", ",".join(comps)]
    if body.personas:
        plan_path = root / f"plan_{int(time.time())}_{secrets.token_hex(3)}.json"
        tasks = [t if isinstance(t, dict) else {"prompt": str(t)} for t in body.tasks]
        plan_path.write_text(json.dumps({"personas": body.personas, "tasks": tasks}))
        args += ["--plan", str(plan_path)]
    log_path = root / f"runner_{int(time.time())}_{secrets.token_hex(3)}.log"
    logf = open(log_path, "w", buffering=1)  # noqa: SIM115 - closed by the drain task
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(ROOT), env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        start_new_session=True)
    study_id, tail = "", []
    deadline = time.monotonic() + float(os.environ.get("MVP_RUNNER_START_S") or 300)
    while not study_id and time.monotonic() < deadline:
        try:
            raw = await asyncio.wait_for(proc.stdout.readline(), timeout=max(1.0, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            break
        if not raw:
            break
        line = raw.decode("utf-8", "replace")
        logf.write(line)
        tail = (tail + [line.strip()])[-6:]
        m = re.search(r"\] study ([0-9a-f-]{8,}) ", line)
        if m:
            study_id = m.group(1)

    async def _drain() -> None:
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                logf.write(raw.decode("utf-8", "replace"))
            await proc.wait()
        finally:
            logf.close()
            _SEED_RUNNERS.pop(study_id, None)

    if not study_id:
        if proc.returncode is None:
            proc.kill()
        await _drain()
        print(f"seed study runner failed for {url}: {' | '.join(tail)}", flush=True)
        raise HTTPException(status_code=502, detail="Couldn't start the study: " + (" ".join(tail)[-300:] or "no answer"))
    _SEED_RUNNERS[study_id] = (proc, asyncio.create_task(_drain()))
    print(f"seed study {study_id} for {url}: runner pid {proc.pid}, log {log_path}", flush=True)
    return {"study_id": study_id, "status": "running", "engine": "seed_vm"}


@app.post("/api/studies")
async def start_study(body: StudyRequest, background: BackgroundTasks, request: Request):
    if os.environ.get("MVP_WEBSITE_STUDY_ENGINE", "seed_vm") != "legacy":
        return await _start_seed_study(body)
    from mvp.e2e_study import E2EStudyRejected, reject_disallowed_flags, validate_supplied_counts

    try:
        reject_disallowed_flags(test_mode=body.test_mode, skip_competitors=body.skip_competitors)
        validate_supplied_counts(body.competitors, None, body.tasks)
    except E2EStudyRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from mvp.study import STUDIES, create_study, run_study, study_to_dict

    url = await _landing_url(_normalize_url(body.url))
    segment = (body.segment or body.customers or "").strip()
    if not segment:
        segment = (
            "Auto-research target customers from the product URL "
            "and invent a mixed panel of directed simulated users."
        )
    study = create_study(url, segment)
    # Count busy Browserbase sessions while the plan is written, so the
    # queue check before agents start costs nothing on a free project.
    from mvp.browser_slots import prefetch_count

    prefetch_count()
    # Stash optional inputs for the upcoming agent-loop planner.
    study.email = body.email
    study.customers = body.customers
    study.test_mode = False
    # Browser agents use Gemini on Vertex (GCP). Live Chromium is Browserbase
    # when available; serverless falls back to grounded Vertex snapshots.
    study.backend = body.backend or "default"
    # Keep user-pinned competitors even in quick preview.
    study.competitors = [c.strip() for c in body.competitors if c and c.strip()]
    # Default: invent ~2 rivals when the box is blank (product + rivals in Products).
    # Only skip when the client explicitly opts out.
    study.skip_competitors = False
    study.max_agents = int(body.max_agents or 0)
    study.tasks_override = [str(t.get("prompt") if isinstance(t, dict) else t).strip() for t in body.tasks if t]
    # Create and navigate the product agents' browsers while the plan is written.
    try:
        from mvp.preopen import start_preopen

        start_preopen(study, url)
    except Exception as exc:  # noqa: BLE001
        print(f"preopen start failed: {exc!r}", flush=True)
    pending_plan = None
    if not study.tasks_override and os.environ.get("MVP_FAST_PLAN", "1") != "0":
        # A bare URL: one quick model call picks the tasks, rivals, and segment
        # so agents open pages within seconds instead of after ~20s of research.
        from mvp.fast_plan import compare_mode, plan_from_url

        _push_ref: dict = {"fn": None}

        def _show_competitors(urls: list, names: dict) -> None:
            """Put the rivals on the page as soon as the planner picks them.

            The tasks/personas call runs for seconds after this, so without it
            the products panel sits on "Searching competitors…" the whole time.
            """
            if not urls or study.competitors or study.skip_competitors:
                return
            study.competitors = list(urls)
            try:
                study.competitor_names = dict(names or {})
            except Exception:
                pass
            # The stream is already open by the time the planner answers, so the
            # rivals reach the page now instead of with the finished plan.
            fn = _push_ref.get("fn")
            if fn is not None:
                try:
                    fn(study, "brief")
                except Exception:
                    pass

        def _show_personas(rows: list) -> None:
            """Put the buyers on the page as soon as the planner writes them.

            The jobs call is still running at this point, so the brief reveals
            users and tasks as separate steps instead of one combined frame.
            """
            # The early-start agent seeds one buyer and one job so it can act
            # immediately. The planner's full set must still replace it here,
            # ahead of the jobs call, or users and tasks both jump from 1 to N
            # in the same frame.
            if not rows or len(study.personas or []) >= len(rows):
                return
            people = []
            for i, row in enumerate(rows, start=1):
                if not isinstance(row, dict):
                    continue
                people.append(
                    {
                        "id": f"p{i}",
                        "name": str(row.get("name") or f"Persona {i}"),
                        "bio": str(row.get("bio") or ""),
                        "occupation": str(row.get("role") or ""),
                        "age_range": "",
                        "location": "Remote",
                        "goals": ["Decide which product fits", "Notice what is confusing"],
                    }
                )
            if not people:
                return
            study.plan_personas = [dict(r) for r in rows if isinstance(r, dict)]
            study.personas = people
            fn = _push_ref.get("fn")
            if fn is not None:
                try:
                    fn(study, "brief")
                except Exception:
                    pass

        plan_task = asyncio.create_task(
            plan_from_url(url, on_competitors=_show_competitors, on_personas=_show_personas)
        )

        async def _finish_plan() -> None:
            """Apply the plan. Runs after the stream opens so its frames reach the page."""
            starter = None
            if compare_mode():
                from mvp import early_start

                if early_start.enabled():
                    # The first buyer starts on the product while the full plan is written.
                    starter = await early_start.starter_plan(url)
                    if starter and not plan_task.done():
                        try:
                            early_start.start_early_agent(study, url, starter)
                        except Exception as exc:  # noqa: BLE001
                            print(f"[early] start failed: {exc!r}", flush=True)
                            starter = None
                    else:
                        starter = None
            plan = await plan_task
            if plan and starter and plan.get("mode") == "compare":
                plan = early_start.splice_plan(plan, starter)
            if plan and plan.get("mode") == "compare":
                from mvp.fast_plan import competitor_cells

                # The splice reorders buyers and jobs: recompute any rival slice ({} = full matrix) on the final order.
                plan["competitor_cells"] = competitor_cells(
                    list(plan.get("personas") or []), list(plan.get("task_specs") or []), list(plan.get("competitors") or [])
                )
            elif starter and not (plan and plan.get("mode") == "compare"):
                # No comparison plan: stop the early agent rather than run it outside the study.
                for t in (getattr(study, "early_runs", None) or {}).values():
                    t.cancel()
                study.early_runs = {}
            if plan:
                study.tasks_override = list(plan["tasks"])
                if not study.competitors and not study.skip_competitors:
                    study.competitors = list(plan["competitors"])
                if plan.get("mode") == "compare":
                    study.study_mode = "compare"
                    study.product_name = str(plan.get("product") or "")
                    study.competitor_names = dict(plan.get("competitor_names") or {})
                    study.task_specs = list(plan.get("task_specs") or [])
                    study.plan_personas = list(plan.get("personas") or [])
                    cells = dict(plan.get("competitor_cells") or {})
                    study.competitor_cells = [cells.get(c) or {} for c in (plan.get("competitors") or [])]
                if not (body.segment or body.customers) and plan.get("segment"):
                    study.segment = plan["segment"]

        pending_plan = _finish_plan

    want_stream = "text/event-stream" in (request.headers.get("accept") or "") or (
        "application/x-ndjson" in (request.headers.get("accept") or "")
    ) or (request.headers.get("x-usersim-stream") == "1")
    # Vercel serverless freezes the isolate when the HTTP handler returns, so a
    # fire-and-forget asyncio.create_task dies after ~seconds and leaves studies
    # stuck at "Writing tasks" with orphan Browserbase warms. Keep the study on
    # an open NDJSON stream whenever the client asks (the UI always does).
    # Local long-lived uvicorn can still use background+poll when the client
    # does not request a stream. Explicit MVP_ATTACH_STREAM=0/1 overrides.
    attach_env = (os.environ.get("MVP_ATTACH_STREAM") or "").strip().lower()
    if attach_env in {"0", "false", "no"}:
        attach_stream = False
    elif attach_env in {"1", "true", "yes"}:
        attach_stream = True
    else:
        attach_stream = bool(IS_VERCEL and want_stream)

    # Serverless: stream NDJSON so the brief (competitors / users / tasks) arrives
    # before browser agents finish — cuts perceived time-to-first-content.
    if attach_stream and (IS_VERCEL or want_stream):
        # One study budget. A full 24-agent Linear study finished in 128s.
        # The cap is 8 minutes.
        timeout_s = float(os.environ.get("MVP_STUDY_TIMEOUT_S", "480"))
        queue: asyncio.Queue[dict | None] = asyncio.Queue()

        def _push(study_obj, event: str = "progress") -> None:
            payload = study_to_dict(study_obj)
            payload["stream_event"] = event
            queue.put_nowait(payload)

        # Planning now happens with the stream open, so the rivals the planner
        # picks are pushed the moment they exist instead of arriving with the
        # finished plan in one frame.
        try:
            _push_ref["fn"] = _push
        except NameError:
            pass

        async def _abandon_timeout(study_obj, timeout_s: float) -> dict:
            """Persist abandoned state, kill zombie Browserbase, clear live UI."""
            from mvp.study import persist_study

            study_obj.kill_requested = True
            study_obj.status = "abandoned"
            study_obj.error = (
                f"Study timed out after {int(timeout_s)}s on Vercel — "
                "agents stopped and browsers released."
            )
            study_obj.phase = "Timed out"
            study_obj.updated_at = datetime.now(timezone.utc).isoformat()
            for sess in (study_obj.live_sessions or {}).values():
                if not isinstance(sess, dict):
                    continue
                if sess.get("status") in {
                    "running",
                    "starting",
                    "pending",
                    "summarizing",
                }:
                    sess["status"] = "killed"
                sess["live_active"] = False
                thoughts = list(sess.get("live_thoughts") or [])
                thoughts.append(
                    {
                        "at": study_obj.updated_at,
                        "text": "Timed out — live browser closed.",
                        "kind": "status",
                    }
                )
                sess["live_thoughts"] = thoughts[-24:]
                sess["last_action"] = "Timed out — browser closed"
            try:
                persist_study(study_obj)
            except Exception as persist_exc:  # noqa: BLE001
                print(f"timeout persist failed: {persist_exc!r}", flush=True)
            try:
                from mvp.kill_switch import kill_now_async

                await kill_now_async(
                    agents=True, vms=False, seeds=False, study_id=study_obj.id
                )
            except Exception as kill_exc:  # noqa: BLE001
                print(f"timeout kill failed: {kill_exc!r}", flush=True)
            # Re-persist after kill so GCS shows abandoned, not running.
            try:
                persist_study(study_obj)
            except Exception:
                pass
            payload = study_to_dict(study_obj)
            payload["stream_event"] = "error"
            return payload

        async def _plan_then_run(study_id: str, push) -> Any:
            if pending_plan is not None:
                try:
                    await pending_plan()
                except Exception as exc:  # noqa: BLE001
                    print(f"plan failed: {exc!r}", flush=True)
                try:
                    push(study, "brief")
                except Exception:
                    pass
            return await run_study(study_id, on_update=push)

        async def _runner() -> None:
            try:
                await asyncio.wait_for(
                    _plan_then_run(study.id, _push),
                    timeout=timeout_s,
                )
                final = study_to_dict(STUDIES[study.id])
                # GCP fleet may return early while Spot workers keep running.
                # Do NOT mark stream "complete" — client must poll until done.
                if final.get("status") in {"running", "starting", "pending"}:
                    final["stream_event"] = "detached"
                else:
                    final["stream_event"] = "complete"
                await queue.put(final)
            except asyncio.TimeoutError:
                study_obj = STUDIES[study.id]
                payload = await _abandon_timeout(study_obj, timeout_s)
                await queue.put(payload)
            except asyncio.CancelledError:
                # Should be rare — runner is detached from the HTTP stream.
                raise
            except Exception as exc:  # noqa: BLE001
                study_obj = STUDIES[study.id]
                study_obj.status = "error"
                study_obj.error = (str(exc) or repr(exc))[:500]
                study_obj.phase = "Failed"
                try:
                    from mvp.study import persist_study

                    persist_study(study_obj)
                except Exception:
                    pass
                payload = study_to_dict(study_obj)
                payload["stream_event"] = "error"
                await queue.put(payload)
            finally:
                await queue.put(None)
                STUDY_TASKS.pop(study.id, None)

        from mvp.study import STUDY_TASKS

        # Detach the runner from the HTTP request BEFORE streaming. Playwright /
        # browser fetch aborts were cancelling the request-scoped generator and
        # taking the study with it ("Killed by operator" at ~30s).
        task = asyncio.create_task(_runner(), name=f"study-{study.id}")
        STUDY_TASKS[study.id] = task

        async def _gen():
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    try:
                        yield json.dumps(item, default=str) + "\n"
                    except Exception:
                        # Never kill the study because one frame failed to encode.
                        continue
            except asyncio.CancelledError:
                # Client disconnected — study keeps running in STUDY_TASKS.
                return
            finally:
                # Do not cancel `task`. Agents must outlive the NDJSON stream.
                pass

        return StreamingResponse(
            _gen(),
            media_type="application/x-ndjson",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    from mvp.study import STUDY_TASKS

    async def _bg() -> None:
        try:
            if pending_plan is not None:
                try:
                    await pending_plan()
                except Exception as exc:  # noqa: BLE001
                    print(f"plan failed: {exc!r}", flush=True)
            await run_study(study.id)
        finally:
            STUDY_TASKS.pop(study.id, None)

    STUDY_TASKS[study.id] = asyncio.create_task(_bg())
    return {"study_id": study.id, "status": study.status}


class KillRequest(BaseModel):
    agents: bool = True
    vms: bool = False
    seeds: bool = False
    study_id: str | None = None


@app.get("/api/runtime/status")
async def runtime_status():
    from mvp.kill_switch import runtime_status as _status

    return await asyncio.to_thread(_status)


@app.get("/api/runtime/queue")
async def runtime_queue():
    """Studies holding or waiting for this server's Browserbase turn."""
    from mvp.browser_slots import queue_snapshot

    return queue_snapshot()


@app.post("/api/runtime/kill")
async def runtime_kill(body: KillRequest | None = None):
    """Kill Browserbase agents and/or UserSim VMs immediately."""
    from mvp.kill_switch import kill_now_async

    req = body or KillRequest()
    return await kill_now_async(
        agents=bool(req.agents),
        vms=bool(req.vms),
        seeds=bool(req.seeds),
        study_id=req.study_id,
    )


@app.get("/api/studies/{study_id}/live")
async def get_study_live(study_id: str, since: int = 0):
    """Cursor delta for the home-page poll: small fields plus only the agents changed after ``since``.

    Studies not running in this process answer ``final: true`` and the client
    reads the full ``/api/studies/<id>`` instead.
    """
    from mvp.live_delta import live_view
    from mvp.study import STUDIES

    study = STUDIES.get(study_id)
    if study is None:
        return JSONResponse(
            {"id": study_id, "delta": True, "final": True, "missing": True},
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(live_view(study, since), headers={"Cache-Control": "no-store"})


class ReportEmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)


@app.post("/api/studies/{study_id}/email")
async def set_report_email(study_id: str, body: ReportEmailRequest):
    """Register where to send the report when the study finishes.

    The waiting screen captured an address but only kept it in the browser, so
    the promised mail was never sent.
    """
    from types import SimpleNamespace

    from mvp.report_email import email_configured, send_report_email
    from mvp.study import STUDIES, load_local_study, load_study_from_gcs, persist_study

    email = (body.email or "").strip()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="A valid email is required")
    study = STUDIES.get(study_id)
    if study is not None:
        study.email = email
        try:
            persist_study(study)
        except Exception:
            pass
        # A finished study has nothing left to wait for: send it now.
        sent = False
        if str(getattr(study, "status", "")) == "complete":
            sent = await asyncio.to_thread(send_report_email, study)
        return {"ok": True, "email": email, "sent": sent, "configured": email_configured()}

    # After a restart the study may only live in GCS / local snapshots.
    saved = load_local_study(study_id) or await asyncio.to_thread(load_study_from_gcs, study_id)
    if not isinstance(saved, dict):
        raise HTTPException(status_code=404, detail="Study not found")
    status = str(saved.get("status") or "")
    sent = False
    if status == "complete":
        proxy = SimpleNamespace(
            id=saved.get("id") or study_id,
            url=saved.get("url") or "",
            summary=saved.get("summary"),
            email=email,
        )
        sent = await asyncio.to_thread(send_report_email, proxy, email)
    return {"ok": True, "email": email, "sent": sent, "configured": email_configured()}


class StudyContactRequest(BaseModel):
    contact: str = Field(min_length=2, max_length=200)


def classify_contact(raw: str) -> tuple[str, str] | None:
    """('email'|'linkedin'|'x', normalized value) for an email, a LinkedIn profile URL or an X handle/URL."""
    v = (raw or "").strip()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", v):
        return "email", v
    m = re.fullmatch(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/(in|company)/([A-Za-z0-9_%.-]{2,100})/?(?:\?.*)?", v, flags=re.I)
    if m:
        return "linkedin", f"https://www.linkedin.com/{m.group(1).lower()}/{m.group(2)}"
    m = re.fullmatch(r"(?:https?://)?(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/?(?:\?.*)?", v, flags=re.I) or re.fullmatch(
        r"@?([A-Za-z0-9_]{1,15})", v
    )
    if m:
        return "x", "@" + m.group(1)
    return None


@app.get("/api/studies/{study_id}/progress")
async def get_study_progress(study_id: str):
    """Status and phase only, for the try page's running indicator (the full study JSON is large)."""
    from mvp.study import STUDIES

    study = STUDIES.get(study_id)
    if study is None:
        return JSONResponse({"id": study_id, "status": "unknown"}, headers={"Cache-Control": "no-store"})
    return JSONResponse(
        {"id": study_id, "status": str(study.status or ""), "phase": str(getattr(study, "phase", "") or "")[:200]},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/studies/{study_id}/contact")
async def set_study_contact(study_id: str, body: StudyContactRequest):
    """Where to send the finished report: an email (mailed by report_email) or a LinkedIn / X handle (sent by hand).

    Every contact is also appended to site/study_contacts/<day>.json so a handle is never only in the browser.
    """
    if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", study_id or ""):
        raise HTTPException(status_code=400, detail="Unknown study")
    got = classify_contact(body.contact)
    if got is None:
        raise HTTPException(status_code=400, detail="Enter an email, a LinkedIn profile link or an X handle")
    kind, value = got
    from mvp.study import STUDIES

    study = STUDIES.get(study_id)
    row = {"study_id": study_id, "url": getattr(study, "url", None), "kind": kind, "value": value,
           "at": datetime.now(timezone.utc).isoformat()}
    try:
        from mvp.ph_site import gcs as _site_gcs

        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        await asyncio.to_thread(_site_gcs.write_json_cas, f"site/study_contacts/{day}.json",
                                lambda cur: {"rows": [*(cur or {}).get("rows", []), row][-5000:]})
    except Exception as exc:  # noqa: BLE001
        print(f"study contact log failed: {exc!r}", flush=True)
    if kind == "email":
        return await set_report_email(study_id, ReportEmailRequest(email=value))
    return {"ok": True, "kind": kind, "value": value}


@app.get("/api/studies/{study_id}/insight-layer")
async def get_insight_layer(study_id: str):
    """Buyer and task groups, 3-line summary and 3 recommendations for a comparison study (cached)."""
    from mvp.insight_layer import cached_layer, insight_layer_for
    from mvp.study import STUDIES

    # A finished study does not change: serve the saved layer without the ~20s
    # study load. Only a study running again in this process is rebuilt.
    live = STUDIES.get(study_id)
    rerunning = bool(live) and str(getattr(live, "status", "")) in {"queued", "running", "pending", "starting"}
    saved = cached_layer(study_id)
    if saved and saved.get("status") == "complete" and not rerunning:
        return saved
    data = await get_study(study_id)
    comp = ((data or {}).get("summary") or {}).get("comparison")
    if not comp:
        raise HTTPException(status_code=404, detail="No comparison on this study")
    try:
        return await insight_layer_for(study_id, comp, status=str(data.get("status") or ""))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Insight layer failed: {exc!r}"[:200]) from exc


@app.get("/api/studies/{study_id}")
async def get_study(study_id: str):
    from mvp.gcs_store import hydrate_live_sessions_from_gcs
    from mvp.study import STUDIES, load_local_study, load_study_from_gcs, study_to_dict

    study = STUDIES.get(study_id)
    if study:
        data = study_to_dict(study)
        # A running study is served from memory. A GCS hydrate here holds the
        # request until the poll that should see the first click has already
        # missed the 10s clock.
        if data.get("status") in {"running", "pending", "starting"}:
            # Serve the stamps recorded when the page opened. Rewriting them
            # to this poll's time made page-open look ~10s after creation
            # once a finished agent row was merged back onto the live session,
            # and the harness aborted 23/24 studies that had already clicked.
            return data
        # In-memory live studies: return immediately. Hydrating GCS on every UI
        # poll while 6 Browserbase agents are writing was starving the event
        # loop (study GET timeouts / list 503s under parallel load).
        live = data.get("live_sessions") or {}
        if data.get("status") in {"running", "pending"} and live and _live_step_count(live) > 0:
            return data
        if data.get("status") in {"running", "pending"} and live:
            data["live_sessions"] = await asyncio.to_thread(
                hydrate_live_sessions_from_gcs, study_id, live
            )
            if _live_step_count(data.get("live_sessions")) > 0:
                return data
        # Merge fresher GCS state when fleet finished off-box / no local frames.
        if data.get("status") in {"running", "pending"} or not data.get("summary"):
            remote = await asyncio.to_thread(load_study_from_gcs, study_id)
            if remote:
                local_live = data.get("live_sessions")
                # Never let a stale GCS kill flag clobber a healthy in-memory run
                # (async abandon-all used to race newly started studies).
                if data.get("status") in {"running", "pending"} and not data.get(
                    "kill_requested"
                ):
                    remote = {
                        **remote,
                        "status": data.get("status"),
                        "phase": data.get("phase"),
                        "error": data.get("error"),
                        "kill_requested": False,
                    }
                data = {**data, **remote, "id": study_id}
                remote_live = data.get("live_sessions")
                local_steps = _live_step_count(local_live)
                remote_steps = _live_step_count(remote_live)
                if local_steps > remote_steps:
                    data["live_sessions"] = local_live
        data["live_sessions"] = await asyncio.to_thread(
            hydrate_live_sessions_from_gcs, study_id, data.get("live_sessions")
        )
        return _with_report_insights(data)
    remote = await asyncio.to_thread(load_study_from_gcs, study_id)
    if not remote:
        remote = load_local_study(study_id)
        if remote:
            return _with_report_insights(_interrupted_if_stale(remote))
    if remote:
        remote = _interrupted_if_stale(remote)
        remote["live_sessions"] = await asyncio.to_thread(
            hydrate_live_sessions_from_gcs, study_id, remote.get("live_sessions")
        )
        return _with_report_insights(remote)
    raise HTTPException(status_code=404, detail="Study not found")


def _interrupted_if_stale(data: dict) -> dict:
    """A saved study still marked running that no process is updating is shown as interrupted."""
    from mvp.study import looks_interrupted, mark_interrupted

    if looks_interrupted(data):
        return mark_interrupted(data)
    return data


def _with_report_insights(data: dict) -> dict:
    """Attach trace-cited insights whenever the study has runs.

    A finished study with no summary used to return one empty sentence.
    Partial runs still draw completion, steps, and time.
    """
    runs = [r for r in (data.get("agent_results") or []) if isinstance(r, dict)]
    if data.get("status") != "complete" and not runs:
        return data
    try:
        from mvp.report_insights import build_report_insights

        insights = build_report_insights(data)
    except Exception:
        return data
    summary = dict(data.get("summary") or {})
    summary["insights"] = insights
    try:
        from mvp.comparison import build_comparison

        comparison = build_comparison(data)
        if comparison:
            summary["comparison"] = comparison
    except Exception as exc:  # noqa: BLE001
        print(f"comparison build failed: {exc!r}", flush=True)
    if insights.get("headline"):
        summary["headline"] = insights["headline"]
    return {**data, "summary": summary}


def _live_step_count(live_sessions: object) -> int:
    if isinstance(live_sessions, dict):
        items = live_sessions.values()
    elif isinstance(live_sessions, list):
        items = live_sessions
    else:
        return 0
    total = 0
    for sess in items:
        if isinstance(sess, dict):
            total += len(sess.get("trace") or [])
    return total


@app.get("/api/studies/{study_id}/agents/{agent_id}/screenshots/{filename}")
async def get_agent_screenshot(study_id: str, agent_id: str, filename: str):
    if not re.fullmatch(r"(?:step|bbox)_\d+\.png|final\.png|step_\d+(?:_signup)?\.jpg", filename):
        raise HTTPException(status_code=400, detail="Invalid screenshot name")
    media = "image/jpeg" if filename.endswith(".jpg") else "image/png"
    names = [filename]
    m = re.fullmatch(r"(step|bbox)_(\d+)\.png", filename)
    if m:
        kind, num = m.group(1), m.group(2)
        names.append(("bbox" if kind == "step" else "step") + f"_{num}.png")
    from fastapi.responses import Response

    from mvp.gcs_store import gcs_download_bytes, screenshot_gcs_uri

    for name in names:
        path = MVP_RUNS_DIR / study_id / agent_id / "screenshots" / name
        if path.is_file() and path.stat().st_size > 200:
            resp = FileResponse(path, media_type=media)
            resp.headers["Cache-Control"] = "public, max-age=3600"
            return resp
        try:
            raw = gcs_download_bytes(screenshot_gcs_uri(study_id, agent_id, name))
        except Exception:
            raw = None
        if raw and len(raw) > 200:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            except Exception:
                pass
            return Response(
                content=raw,
                media_type=media,
                headers={"Cache-Control": "public, max-age=3600"},
            )
    raise HTTPException(status_code=404, detail="Screenshot not found")


@app.post("/api/internal/live-frame")
async def post_live_frame(request: Request):
    """Seed → UI critical path. GCS archival happens on the seed in the background."""
    from mvp.live_frames import check_live_token, publish_live_frame

    form = await request.form()
    study_id = str(form.get("study_id") or "")
    agent_id = str(form.get("agent_id") or "")
    token = str(
        form.get("token")
        or request.headers.get("x-usersim-live-token")
        or ""
    )
    if not study_id or not agent_id:
        raise HTTPException(status_code=400, detail="study_id and agent_id required")
    if not check_live_token(study_id, token):
        raise HTTPException(status_code=401, detail="Invalid live token")

    step: dict = {}
    raw_step = form.get("step_json")
    if raw_step:
        try:
            step = json.loads(str(raw_step))
        except json.JSONDecodeError:
            step = {}
    png_bytes: bytes | None = None
    upload = form.get("png")
    if upload is not None and hasattr(upload, "read"):
        png_bytes = await upload.read()  # type: ignore[misc]
    elif isinstance(upload, (bytes, bytearray)):
        png_bytes = bytes(upload)

    if not png_bytes:
        raise HTTPException(status_code=400, detail="png required")

    step.setdefault("step", 0)
    step.setdefault("action", "Live frame")
    published = publish_live_frame(
        study_id=study_id, agent_id=agent_id, step=step, png=png_bytes
    )
    return {"ok": True, "screenshot_url": published.get("screenshot_url")}


_DISCOVERY_DIR = MVP_RUNS_DIR / "discovery"
_DISCOVERIES: dict = {}
_DISCOVERY_TASKS: set = set()  # strong refs so running discoveries are not garbage-collected


class DiscoveryRequest(BaseModel):
    url: str = Field(..., min_length=3)
    max_competitors: int = 2
    task_count: int = 6
    scrape_reviews: bool = True
    # Optional per-run keys (used for this run only, never stored or echoed); the server's own secrets otherwise.
    apify_token: str = ""
    ph_token: str = ""
    ph_client_id: str = ""
    ph_client_secret: str = ""


def _save_discovery(run) -> None:
    try:
        _DISCOVERY_DIR.mkdir(parents=True, exist_ok=True)
        (_DISCOVERY_DIR / f"{run.id}.json").write_text(json.dumps(run.to_dict(), default=str))
    except OSError:
        pass


@app.get("/discovery")
async def discovery_page() -> FileResponse:
    """Part 1 of a study: product URL -> competitors, real users, comparison tasks (with the agent's trace)."""
    path = STATIC / "discovery.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Discovery page not bundled")
    return FileResponse(path)


@app.post("/api/discovery")
async def start_discovery(body: DiscoveryRequest):
    from mvp import discovery

    run = discovery.new_run(body.url, max_competitors=body.max_competitors, task_count=body.task_count,
                            scrape_reviews=body.scrape_reviews)
    _DISCOVERIES[run.id] = run
    agent = discovery.DiscoveryAgent(run, on_change=_save_discovery, credentials={
        "APIFY_TOKEN": body.apify_token, "PH_TOKEN": body.ph_token,
        "PH_CLIENT_ID": body.ph_client_id, "PH_CLIENT_SECRET": body.ph_client_secret})
    task = asyncio.create_task(agent.go())
    _DISCOVERY_TASKS.add(task)
    task.add_done_callback(_DISCOVERY_TASKS.discard)
    return {"id": run.id}


class DiscoveryKeys(BaseModel):
    apify_token: str = ""
    ph_token: str = ""
    ph_client_id: str = ""
    ph_client_secret: str = ""
    proxy_url: str = ""
    current_apify_token: str = ""


@app.get("/api/discovery/keys")
async def discovery_keys_status():
    """Which data source keys discovery runs use, and from where. Never the values."""
    from mvp import discovery

    return {"keys": discovery.keys_status()}


@app.post("/api/discovery/keys")
async def save_discovery_keys(body: DiscoveryKeys):
    from mvp import discovery

    ok, msg = discovery.save_keys({"APIFY_TOKEN": body.apify_token, "PH_TOKEN": body.ph_token,
                                   "PH_CLIENT_ID": body.ph_client_id, "PH_CLIENT_SECRET": body.ph_client_secret,
                                   "PROXY_URL": body.proxy_url},
                                  body.current_apify_token)
    if not ok:
        raise HTTPException(status_code=403, detail=msg)
    return {"ok": True, "keys": discovery.keys_status()}


class ReviewProbe(BaseModel):
    url: str
    # saved = the saved PROXY_URL; apify_unblocker / apify_residential = Apify Proxy groups via the saved Apify token;
    # ladder = every review_fetch.TIERS route (VM, VM + Camoufox, residential, Unblocker, residential + Camoufox)
    proxy: str = "saved"
    browsers: bool = True


@app.post("/api/discovery/probe")
async def probe_review_page(body: ReviewProbe):
    """Can review pages be fetched in-house? Status / title / size / bot-challenge per method, for one G2, Capterra or
    Product Hunt URL, through the saved residential proxy. Never returns page content or the proxy."""
    from mvp import discovery, review_fetch

    if not review_fetch.allowed(body.url):
        raise HTTPException(status_code=400, detail="only https review pages on " + ", ".join(review_fetch.ALLOWED_HOSTS))
    def run():
        import time

        if body.proxy == "ladder":  # every fetch route, cheapest first: which passes, time, bytes, cost per page
            return review_fetch.ladder_probe(body.url, discovery.proxy_url() or None)
        if body.proxy == "own_unblocker":  # sticky DataImpulse IP + CapSolver (prototype)
            if not discovery.proxy_url():
                raise HTTPException(status_code=400, detail="no saved PROXY_URL")
            got = review_fetch.own_unblock(body.url, discovery.proxy_url())
            return {"url": body.url, "proxy_kind": body.proxy, "ok": got["ok"], "steps": got["steps"],
                    "final": review_fetch._summary(got["status"], got["html"], time.time()) if got["ok"] else None}
        proxy = {"apify_unblocker": lambda: review_fetch.apify_proxy("UNBLOCKER"),
                 "apify_residential": lambda: review_fetch.apify_proxy("RESIDENTIAL")}.get(
            body.proxy, lambda: discovery.proxy_url() or None)()
        return review_fetch.probe(body.url, proxy, browsers=body.browsers) | {"proxy_kind": body.proxy}
    return await asyncio.to_thread(run)


class ReviewSample(BaseModel):
    url: str
    proxy: str = "apify_unblocker"
    current_apify_token: str


@app.post("/api/discovery/sample")
async def sample_review_page(body: ReviewSample):
    """One review page's HTML (G2 / Capterra / Product Hunt only), for writing parsers against the real page. Needs
    the saved Apify token as proof: fetches through the paid proxies are not open to anyone."""
    import secrets as _secrets

    from mvp import discovery, review_fetch

    if not review_fetch.allowed(body.url):
        raise HTTPException(status_code=400, detail="only https review pages on " + ", ".join(review_fetch.ALLOWED_HOSTS))
    if not _secrets.compare_digest(body.current_apify_token or "", discovery.apify_token() or "\0"):
        raise HTTPException(status_code=403, detail="send the saved Apify token")

    def run():
        proxy = {"apify_unblocker": lambda: review_fetch.apify_proxy("UNBLOCKER")}.get(
            body.proxy, lambda: discovery.proxy_url() or None)()
        status, html = review_fetch.fetch_with_retries(body.url, proxy)
        return {"status": status, "html": html}
    return await asyncio.to_thread(run)


@app.get("/api/discovery")
async def list_discoveries():
    rows = []
    for f in sorted(_DISCOVERY_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:30] if _DISCOVERY_DIR.is_dir() else []:
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        rows.append({"id": d["id"], "url": d["url"], "status": d["status"], "created_at": d["created_at"]})
    return {"runs": rows}


@app.get("/api/discovery/{run_id}")
async def get_discovery(run_id: str):
    if run_id in _DISCOVERIES:
        return _DISCOVERIES[run_id].to_dict()
    if re.fullmatch(r"[a-f0-9]{12}", run_id) and (_DISCOVERY_DIR / f"{run_id}.json").is_file():
        return json.loads((_DISCOVERY_DIR / f"{run_id}.json").read_text())
    raise HTTPException(status_code=404, detail="discovery run not found")


@app.get("/health")
async def health():
    from mvp.version import stamp

    return {"ok": True, **stamp()}


@app.get("/recurse-study")
async def recurse_study_page() -> FileResponse:
    """Recurse.run competitive study — blandai-style dashboard (5x6x4 matrix)."""
    path = STATIC / "recurse_study.html"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="recurse_study.html missing")
    return FileResponse(path, media_type="text/html")


@app.get("/blandai")
async def blandai_page() -> FileResponse:
    path = STATIC / "bakeoff.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Bland AI study viewer not bundled")
    return FileResponse(path)


# Pretty share URL for the recurse.run full study (same pattern as /blandai).
_RECURSE_STUDY_ID = "e5daac85-b0f8-4425-a991-834d071ee823"


@app.get("/recurse")
async def recurse_page() -> FileResponse:
    path = STATIC / "recurse.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Recurse study viewer not bundled")
    return FileResponse(path)


@app.get("/api/recurse/analytics")
async def recurse_analytics():
    from mvp.recurse_study import analytics

    return analytics()


@app.get("/api/recurse/studies")
async def recurse_study_list():
    from mvp.recurse_study import studies

    return {"studies": studies()}


@app.get("/api/recurse/studies/{study_id}")
async def recurse_study_detail(study_id: str):
    from mvp.recurse_study import study

    if not re.fullmatch(r"p\d+", study_id):
        raise HTTPException(status_code=400, detail="Invalid study id")
    try:
        return study(study_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Study not found") from None


@app.get("/video-platforms")
async def video_platforms_page() -> FileResponse:
    path = STATIC / "video_platforms.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="Video platform study viewer not bundled")
    return FileResponse(path)


@app.get("/api/video-platforms/results")
async def video_platform_results() -> FileResponse:
    path = Path(__file__).resolve().parent / "video_data" / "all_90_results.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Video platform results not found")
    return FileResponse(path, media_type="application/json")


@app.get("/api/video-study/analytics")
async def video_study_analytics():
    from mvp.video_study import analytics
    return analytics()


@app.get("/api/video-study/studies")
async def video_study_list():
    from mvp.video_study import studies
    return {"studies": studies()}


@app.get("/api/video-study/studies/{study_id}")
async def video_study_detail(study_id: str):
    from mvp.video_study import study
    if not re.fullmatch(r"p\d+_[a-z]+", study_id):
        raise HTTPException(status_code=400, detail="Invalid study id")
    try:
        return study(study_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Study not found") from None


@app.get("/bakeoff")
async def bakeoff_page_redirect():
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/blandai", status_code=302)


@app.get("/api/bakeoff/studies")
async def list_bakeoff_studies():
    from mvp.bakeoff_view import list_studies

    return {"studies": list_studies()}


@app.get("/api/bakeoff/analytics")
async def get_bakeoff_analytics():
    from mvp.bakeoff_analytics import build_analytics

    return build_analytics()


@app.get("/api/bakeoff/studies/{study_id}")
async def get_bakeoff_study(study_id: str):
    from mvp.bakeoff_view import load_study

    if not re.fullmatch(r"[\w.-]+", study_id):
        raise HTTPException(status_code=400, detail="Invalid study id")
    try:
        return load_study(study_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Study not found") from None


@app.get("/api/bakeoff/traces/{trace_name}/final.png")
async def get_bakeoff_final_screenshot(trace_name: str):
    if not re.fullmatch(r"bu_\d+_[0-9a-f]+", trace_name):
        raise HTTPException(status_code=400, detail="Invalid trace id")
    path = _resolve_trace_asset(trace_name, "final.png")
    if not path:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(path, media_type="image/png")


@app.get("/api/bakeoff/traces/{trace_name}/screenshots/{filename}")
async def get_bakeoff_step_screenshot(trace_name: str, filename: str):
    if not re.fullmatch(r"bu_\d+_[0-9a-f]+", trace_name):
        raise HTTPException(status_code=400, detail="Invalid trace id")
    if not re.fullmatch(r"(?:step|bbox)_\d+\.png", filename):
        raise HTTPException(status_code=400, detail="Invalid screenshot name")
    path = _resolve_trace_asset(trace_name, f"screenshots/{filename}")
    if not path:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(path, media_type="image/png")


def _resolve_trace_asset(trace_name: str, rel: str) -> Path | None:
    candidates = [
        ROOT / "public" / "bakeoff-traces" / trace_name / rel,
        ROOT / "results" / "capability" / "traces" / trace_name / rel,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None
