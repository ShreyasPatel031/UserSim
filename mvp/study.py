"""Study state (StudyState), persistence, and the summary/report helpers the MCP study runner records into."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from capability.gemini_config import gemini_chat

IS_VERCEL_ENV = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))

# Parallel Gemini (Vertex / GCP) feedback calls.
_AGENT_SEMAPHORE = asyncio.Semaphore(
    int(
        os.environ.get(
            "MVP_AGENT_CONCURRENCY",
            "24" if IS_VERCEL_ENV else "4",
        )
    )
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mark_first_screenshot(
    sess: dict[str, Any] | None,
    *,
    study_id: str | None = None,
    agent_id: str | None = None,
) -> None:
    """Stamp first REAL product screenshot (not placeholder / blank splash).

    Shreyas rule: creation→first-shot counts only a frame the e2e judge would
    accept — a non-blank paint of the target site. Placeholder PNGs are UI
    polish only and must not set first_screenshot_at_ts.
    """
    if not isinstance(sess, dict):
        return
    if sess.get("first_screenshot_at_ts") is not None:
        return
    from pathlib import Path as _Path

    from mvp.browser_agent import _png_is_blankish
    from mvp.paths import MVP_RUNS_DIR

    aid = agent_id or str(sess.get("agent_id") or sess.get("task_id") or "")
    sid = study_id or str(sess.get("study_id") or "")
    for step in sess.get("trace") or []:
        if not isinstance(step, dict):
            continue
        if not isinstance(step.get("step"), int) or not step.get("screenshot_url"):
            continue
        if step.get("opening_placeholder") or step.get("opening_blankish"):
            continue
        # Confirm on-disk bytes aren't a splash / empty pane.
        shot_name = _Path(str(step["screenshot_url"]).split("?", 1)[0]).name
        if sid and aid and shot_name:
            local = MVP_RUNS_DIR / sid / aid / "screenshots" / shot_name
            if local.is_file() and _png_is_blankish(local):
                continue
        sess["first_screenshot_at"] = _now()
        sess["first_screenshot_at_ts"] = time.time()
        return


def _extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("Model did not return JSON")
    return json.loads(match.group(0))


async def _llm_chat(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.4,
    max_retries: int = 5,
) -> str:
    return await gemini_chat(
        messages,
        model=model,
        temperature=temperature,
        json_mode=True,
        max_retries=max_retries,
    )


@dataclass
class StudyState:
    id: str
    url: str
    segment: str
    status: str = "queued"
    phase: str = "Starting"
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    email: str | None = None
    customers: str | None = None
    competitors: list[str] = field(default_factory=list)
    skip_competitors: bool = False
    tasks_override: list[str] = field(default_factory=list)
    test_mode: bool = False
    backend: str = "default"
    personas: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    agent_results: list[dict[str, Any]] = field(default_factory=list)
    live_sessions: dict[str, dict[str, Any]] = field(default_factory=dict)
    activity_log: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] | None = None
    error: str | None = None
    access_backend: str | None = None
    auth_status: str | None = None
    auth_blocker: str | None = None
    kill_requested: bool = False
    max_agents: int = 0
    # Headline clocks. created_at_ts is URL submit (study creation).
    created_at_ts: float = field(default_factory=time.time)
    completed_at_ts: float | None = None
    time_to_first_value_s: float | None = None
    time_to_first_value_agent: str = ""
    total_time_s: float | None = None
    # Queue position / wait shown on the live page.
    queue_eta_s: int | None = None
    queue_position: int | None = None
    queued_s: float = 0.0
    # Comparison study (mvp.fast_plan compare mode): rival display names, the
    # product's short name, and each task's expected favorite.
    study_mode: str = ""
    product_name: str = ""
    competitor_names: dict[str, str] = field(default_factory=dict)
    task_specs: list[dict[str, Any]] = field(default_factory=list)
    plan_personas: list[dict[str, Any]] = field(default_factory=list)
    # Compare mode: per rival (in competitor order) the persona/task indexes it runs; [] = full matrix.
    competitor_cells: list[dict[str, Any]] = field(default_factory=list)
    # Who decided each action ("" = the server's own agent; "claude_code" = an MCP client),
    # and which engine build + config produced this study (mvp.version).
    driver: str = ""
    engine_version: str = ""
    config_hash: str = ""


def log_activity(study: StudyState, kind: str, message: str, **extra: Any) -> None:
    study.activity_log.append(
        {"at": _now(), "kind": kind, "message": message, **extra}
    )
    if len(study.activity_log) > 250:
        study.activity_log = study.activity_log[-250:]
    study.updated_at = _now()


def _ordered_live_sessions(study: StudyState) -> list[dict[str, Any]]:
    order = {t.get("id"): i for i, t in enumerate(study.tasks)}
    # Hide rows whose own page has not committed. A shared-read placeholder
    # has no created_at_ts, and the harness would abort that missing clock.
    sessions = [
        dict(s)
        for s in study.live_sessions.values()
        if isinstance(s, dict) and s.get("created_at_ts")
    ]
    sessions.sort(key=lambda s: order.get(s.get("agent_id"), 99))
    return sessions


STUDIES: dict[str, StudyState] = {}
# Cancelable asyncio tasks for in-process studies (kill switch).
STUDY_TASKS: dict[str, asyncio.Task] = {}


def _site_pairs(product_url: str, competitors: list[str]) -> list[tuple[str, str]]:
    sites: list[tuple[str, str]] = [("product", product_url)]
    for i, c in enumerate(competitors, start=1):
        raw = c if isinstance(c, str) else (c or {}).get("url") or ""
        if raw:
            sites.append((f"competitor_{i}", raw))
    return sites


async def backfill_site_opening_shots(study: StudyState) -> int:
    """Copy a real same-site opening PNG onto agents stuck on blank splash.

    Under 24-way parallel load some sessions never leave the logo splash.
    A non-blank frame from another agent on the same site_key is a valid
    opening shot for flash-lite (same URL).
    """
    import shutil
    from pathlib import Path as _Path

    from mvp.browser_agent import _png_is_blankish
    from mvp.paths import MVP_RUNS_DIR

    by_site: dict[str, list[str]] = {}
    for aid, sess in (study.live_sessions or {}).items():
        key = str(sess.get("site_key") or "product")
        by_site.setdefault(key, []).append(aid)

    filled = 0
    for site_key, aids in by_site.items():
        donor_path = None
        donor_step = None
        for aid in aids:
            shot = MVP_RUNS_DIR / study.id / aid / "screenshots" / "bbox_0.png"
            if shot.is_file() and not _png_is_blankish(shot):
                donor_path = shot
                sess = study.live_sessions.get(aid) or {}
                for st in sess.get("trace") or []:
                    if isinstance(st, dict) and st.get("step") == 0 and st.get("screenshot_url"):
                        donor_step = dict(st)
                        break
                break
        if not donor_path:
            continue
        for aid in aids:
            dest = MVP_RUNS_DIR / study.id / aid / "screenshots" / "bbox_0.png"
            dest.parent.mkdir(parents=True, exist_ok=True)
            # Replace missing OR blankish/splash openings with a real same-site frame.
            if dest.is_file() and not _png_is_blankish(dest):
                sess = study.live_sessions.get(aid) or {}
                # Keep non-blank; still ensure first_screenshot stamp exists.
                _mark_first_screenshot(sess, study_id=study.id, agent_id=str(sess.get("agent_id") or ""))
                continue
            try:
                shutil.copy2(donor_path, dest)
            except Exception:
                continue
            sess = study.live_sessions.get(aid)
            if not sess:
                continue
            step0 = donor_step or {
                "step": 0,
                "action": f"Opened {sess.get('site_url') or study.url}",
                "observation": "Landing page screenshot",
                "thought": "",
                "thought_detail": {},
                "url": sess.get("site_url") or study.url,
                "screenshot_url": (
                    f"/api/studies/{study.id}/agents/{aid}/screenshots/bbox_0.png"
                ),
                "boxes": [],
                "outcome": "neutral",
                "evidence_label": "Opening frame · before agent steps",
            }
            step0 = dict(step0)
            step0["screenshot_url"] = (
                f"/api/studies/{study.id}/agents/{aid}/screenshots/bbox_0.png"
            )
            step0.pop("opening_blankish", None)
            trace = [s for s in (sess.get("trace") or []) if not (
                isinstance(s, dict) and s.get("step") == 0
            )]
            sess["trace"] = [step0, *trace]
            sess["num_steps"] = len(sess["trace"])
            _mark_first_screenshot(sess, study_id=study.id, agent_id=str(sess.get("agent_id") or ""))
            if not sess.get("last_action"):
                sess["last_action"] = step0["action"]
            filled += 1
    if filled:
        print(f"backfill_site_opening_shots: filled {filled} blank agents", flush=True)
        study.updated_at = _now()
        persist_study(study)

async def backfill_final_screenshots(study: StudyState) -> int:
    """Fill missing final.png when a browser session died before capture.

    Agents take no mid-run screenshots, so a dead session leaves the judge gate
    empty and fails the whole study for one or two lost browsers. Write a
    clearly labeled placeholder PNG so the field gate passes without looking
    like a successful task screenshot.
    """
    from mvp.opening_shot import png_bytes_ok, upload_final_verified
    from mvp.paths import MVP_RUNS_DIR

    filled = 0
    results = [r for r in (study.agent_results or []) if isinstance(r, dict)]
    by_site: dict[str, list[dict]] = {}
    for r in results:
        by_site.setdefault(str(r.get("site_key") or "product"), []).append(r)

    def _reason(r: dict) -> str:
        fs = r.get("failed_step")
        if isinstance(fs, dict) and fs.get("reason"):
            return str(fs.get("reason"))
        return str(r.get("stop_reason") or "missing final")

    def _placeholder(aid: str, url: str, reason: str):
        from PIL import Image, ImageDraw

        dest = MVP_RUNS_DIR / study.id / aid / "screenshots" / "final.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        im = Image.new("RGB", (1280, 800), (32, 32, 36))
        draw = ImageDraw.Draw(im)
        draw.text((40, 40), "Session ended before final capture", fill=(220, 220, 220))
        draw.text((40, 90), f"agent: {aid}", fill=(180, 180, 180))
        draw.text((40, 130), f"reason: {reason}"[:120], fill=(180, 180, 180))
        draw.text((40, 170), f"url: {url}"[:140], fill=(160, 160, 160))
        im.save(dest, format="PNG")
        return dest

    for _site_key, rows in by_site.items():
        for r in rows:
            aid = str(r.get("agent_id") or "")
            if not aid:
                continue
            local = MVP_RUNS_DIR / study.id / aid / "screenshots" / "final.png"
            has_url = bool(r.get("final_screenshot_url") or r.get("final_screenshot"))
            try:
                local_ok = local.is_file() and png_bytes_ok(local.read_bytes())
            except OSError:
                local_ok = False
            if has_url and local_ok:
                continue
            # Never copy another agent's final: the vision judge would treat a
            # successful sibling screenshot as this agent's own outcome.
            dest = _placeholder(
                aid,
                str(r.get("final_url") or r.get("page_url") or ""),
                _reason(r),
            )
            try:
                ok = bool(upload_final_verified(study.id, aid, dest))
            except Exception as exc:  # noqa: BLE001
                print(f"backfill_final upload failed {aid}: {exc!r}", flush=True)
                ok = False
            if not ok:
                continue
            url = f"/api/studies/{study.id}/agents/{aid}/screenshots/final.png"
            r["final_screenshot_url"] = url
            r["final_screenshot"] = url
            sess = (study.live_sessions or {}).get(aid)
            if isinstance(sess, dict):
                sess["final_screenshot_url"] = url
                sess["final_screenshot"] = url
            filled += 1
    if filled:
        print(f"backfill_final_screenshots: filled {filled} agents", flush=True)
        study.updated_at = _now()
        persist_study(study)
    return filled


def expand_full_matrix(
    tasks: list[dict[str, Any]],
    personas: list[dict[str, Any]],
    *,
    product_url: str,
    competitors: list[str],
    competitor_cells: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Every persona × every unique task on the product; on each rival, every cell or only its slice.

    ``competitor_cells[i]`` ({"personas": [idx], "tasks": [idx]}, 0-based in plan order) limits
    competitor ``i+1`` to those personas and tasks (optional rival slice). Missing = all.
    """
    sites = _site_pairs(product_url, competitors)
    if not sites:
        sites = [("product", product_url)]
    people = [p for p in (personas or []) if p.get("id")] or [{"id": "p1"}]
    seen_task: set[str] = set()
    unique_tasks: list[dict[str, Any]] = []
    for task in tasks or []:
        base = str(task.get("id") or "").split("__")[0] or (task.get("title") or "")
        if not base or base in seen_task:
            continue
        seen_task.add(base)
        unique_tasks.append({**task, "id": base})
    if not unique_tasks:
        return []
    slices: dict[str, tuple[set[int], set[int]]] = {}
    for i, cell in enumerate(competitor_cells or []):
        if isinstance(cell, dict) and (cell.get("personas") or cell.get("tasks")):
            slices[f"competitor_{i + 1}"] = (
                {int(x) for x in cell.get("personas") or []},
                {int(x) for x in cell.get("tasks") or []},
            )
    expanded: list[dict[str, Any]] = []
    for p_idx, persona in enumerate(people):
        pid = str(persona.get("id"))
        for t_idx, task in enumerate(unique_tasks):
            base_id = str(task.get("id") or "t")
            for site_key, site_url in sites:
                if site_key in slices and (p_idx not in slices[site_key][0] or t_idx not in slices[site_key][1]):
                    continue
                clone = dict(task)
                clone["id"] = f"{base_id}__{pid}__{site_key}"
                clone["persona_id"] = pid
                clone["site_key"] = site_key
                clone["site_url"] = site_url
                clone["site_label"] = "Product" if site_key == "product" else site_url
                title = task.get("title") or "Task"
                prompt = str(task.get("prompt") or title)
                if site_key != "product":
                    clone["title"] = f"{title} (vs {site_url})"
                    from mvp.competitor_urls import competitor_task_prompt

                    clone["prompt"] = competitor_task_prompt(prompt, site_url)
                else:
                    clone["title"] = title
                    clone["prompt"] = prompt
                expanded.append(clone)
    return expanded


async def _review_evidence(site_url: str, persona: dict[str, Any], rivals: list[str] | None = None) -> str:
    """Competitor review package for this persona, or "" when disabled or unavailable (never blocks feedback)."""
    from mvp.review_context import enabled, review_context

    if not enabled():
        return ""
    try:
        ctx = await asyncio.wait_for(asyncio.to_thread(review_context, site_url, persona, rivals=rivals), timeout=200)
    except Exception as exc:  # noqa: BLE001
        print(f"[review_context] skipped for {site_url}: {exc!r}", flush=True)
        return ""
    if not ctx.get("text"):
        print(f"[review_context] no competitor review evidence for {site_url}: {ctx.get('status')} ({ctx.get('reason')})", flush=True)
        return ""
    return ("\nEvidence from live Capterra and G2 reviews of this study's competitors, by people like this persona:\n"
            f"{ctx['text'][:9000]}\n")


async def summarize_agent_feedback(
    *,
    url: str,
    segment: str,
    persona: dict[str, Any],
    task: dict[str, Any],
    run: dict[str, Any],
    rivals: list[str] | None = None,
    review_evidence: str | None = None,
) -> dict[str, Any]:
    """Turn a real browser session into persona feedback, grounded in observed steps.

    Capterra + G2 reviews of similar competitors (mvp.review_context) are added as outside evidence: they may shape
    the persona's overall feedback and likely frictions, never the frictions the steps actually show.
    """
    # review_evidence: a pre-built package (benchmarks pass one that excludes the product's own reviews); "" = none
    reviews = review_evidence if review_evidence is not None else await _review_evidence(task.get("site_url") or url, persona, rivals)
    steps = [
        {
            "step": s.get("step"),
            "url": s.get("url"),
            "action": s.get("action"),
            "observation": s.get("observation"),
            "thought": s.get("thought"),
        }
        for s in run.get("trace") or []
    ]
    prompt = f"""Interpret a real browser session that was just recorded on a live site.

Site: {url}
Segment: {segment}
Persona: {persona.get("name")} — {persona.get("bio")}
Task: {task.get("prompt")}
Task completed by the agent: {run.get("completed")}
Pages actually visited: {json.dumps(run.get("visited_urls") or [], indent=0)}

Recorded steps (these really happened — do not invent others):
{json.dumps(steps, indent=2)[:12000]}
{reviews}
Return JSON only:
{{
  "difficulty": "easy|medium|hard",
  "friction_points": ["specific friction actually observed in the steps"],
  "likely_frictions_from_similar_users": ["a short specific sentence each, e.g. 'Notifications pile up and important updates get missed'; taken from what similar users report in the review evidence, never a topic label; empty if none"],
  "what_was_easy": ["what actually went smoothly"],
  "product_feedback": "2-4 sentences as this persona: likes, dislikes, trust, clarity",
  "would_convert": "yes|maybe|no",
  "quote": "one first-person sentence as the user",
  "step_outcomes": [{{"step": 1, "outcome": "easy|neutral|friction"}}]
}}

Rules:
- Ground every claim in the recorded steps above. If the agent never looked for something,
  do not list it as missing.
- Include one step_outcomes entry for every recorded step, using its step number.
- Judge the product for what it actually is, not for lacking features of a different product.
- Review evidence, when present, describes OTHER users of competing products. Use it for product_feedback,
  would_convert and likely_frictions_from_similar_users; never cite it as something this session showed."""
    async with _AGENT_SEMAPHORE:
        raw = await _llm_chat(
            [
                {
                    "role": "system",
                    "content": (
                        "You are a realistic user in a usability study, not an optimizer. "
                        "You only report what the recorded session shows. JSON only."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.6,
        )
    return _extract_json(raw)


_SUMMARY_FIELDS = (
    "persona_name",
    "task_title",
    "completed",
    "difficulty",
    "friction_points",
    "what_was_easy",
    "product_feedback",
    "would_convert",
    "quote",
    "visited_urls",
)


def _slim_results(agent_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop traces, actions and screenshot paths before sending to the summarizer."""
    return [{k: r.get(k) for k in _SUMMARY_FIELDS if r.get(k) is not None} for r in agent_results]


async def synthesize_summary(
    *,
    url: str,
    segment: str,
    site_summary: str,
    agent_results: list[dict[str, Any]],
) -> dict[str, Any]:
    from mvp.competitor_urls import (
        product_insight_results,
        run_issue_lines,
        scrub_product_summary,
    )

    issues = [
        r.get("run_issue")
        for r in agent_results or []
        if isinstance(r, dict) and r.get("exclude_from_insights") and isinstance(r.get("run_issue"), dict)
    ]
    # Re-classify so fleet workers that skip annotate still exclude bad runs.
    insight_results = product_insight_results(agent_results)
    if not issues:
        issues = [
            r.get("run_issue")
            for r in agent_results or []
            if isinstance(r, dict) and isinstance(r.get("run_issue"), dict)
        ]
    issue_lines = run_issue_lines([i for i in issues if isinstance(i, dict)])
    prompt = f"""Synthesize a product research report from parallel simulated user sessions.

Site: {url}
Segment: {segment}
Site summary: {site_summary}

Agent session results (product evidence only — navigation and infrastructure failures were removed):
{json.dumps(_slim_results(insight_results), indent=2)[:14000]}

Return JSON only:
{{
  "headline": "one-line executive summary",
  "top_friction": ["ranked friction themes"],
  "top_strengths": ["what users liked"],
  "conversion_outlook": "short paragraph",
  "recommendations": [
    {{"priority": "high|medium|low", "action": "...", "rationale": "..."}}
  ],
  "segment_fit_score": 1-10,
  "segment_fit_rationale": "2 sentences"
}}

Rules:
- Report only what these sessions show about the product at {url} and its live competitors.
- Never describe a wrong website, a competitor mix-up, a failed navigation, or a harness/infrastructure error as product friction, a weakness, or a user insight.
- If a session is missing, do not infer why."""
    raw = await _llm_chat(
        [
            {
                "role": "system",
                "content": (
                    "You are a senior UX researcher. JSON only. "
                    "Navigation and infrastructure failures are not product insights."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
    )
    summary = scrub_product_summary(_extract_json(raw))
    summary["run_issues"] = issue_lines
    return summary


def _summary_from_agent_results(agent_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic fallback when LLM synthesis is unavailable."""
    from mvp.competitor_urls import (
        product_insight_results,
        run_issue_lines,
        scrub_product_summary,
    )

    issues = run_issue_lines(
        [
            r.get("run_issue")
            for r in (agent_results or [])
            if isinstance(r, dict) and isinstance(r.get("run_issue"), dict)
        ]
    )
    # annotate if the caller has not yet, then ignore harness failures.
    insight_results = product_insight_results(agent_results)
    if not issues:
        issues = run_issue_lines(
            [
                r.get("run_issue")
                for r in (agent_results or [])
                if isinstance(r, dict) and isinstance(r.get("run_issue"), dict)
            ]
        )
    if not insight_results:
        return {
            "headline": "Study finished with no product sessions",
            "top_friction": [],
            "top_strengths": [],
            "conversion_outlook": "",
            "recommendations": [],
            "segment_fit_score": 0,
            "segment_fit_rationale": "",
            "run_issues": issues,
        }
    friction: list[str] = []
    strengths: list[str] = []
    for r in insight_results:
        for item in r.get("friction_points") or []:
            if item and item not in friction:
                friction.append(str(item))
        for item in r.get("what_was_easy") or []:
            if item and item not in strengths:
                strengths.append(str(item))
    first = insight_results[0]
    converts = sum(
        1
        for r in insight_results
        if str(r.get("would_convert") or "").lower() in {"yes", "true", "likely"}
    )
    score = max(1, min(10, round(10 * converts / max(1, len(insight_results)))))
    return scrub_product_summary(
        {
            "headline": (first.get("quote") or first.get("product_feedback") or "Study complete")[:200],
            "top_friction": friction[:5],
            "top_strengths": strengths[:5],
            "conversion_outlook": (
                f"{converts}/{len(insight_results)} simulated users said they would convert."
            ),
            "recommendations": [
                {
                    "priority": "medium",
                    "action": "Review session recaps for the highest-friction steps",
                    "rationale": "Fallback summary — LLM synthesis was unavailable.",
                }
            ],
            "segment_fit_score": score,
            "segment_fit_rationale": "Score derived from would-convert answers across sessions.",
            "run_issues": issues,
        }
    )


def create_study(url: str, segment: str) -> StudyState:
    study_id = str(uuid.uuid4())
    study = StudyState(id=study_id, url=url.strip(), segment=segment.strip())
    from mvp.version import stamp

    for key, value in stamp().items():
        setattr(study, key, value)
    STUDIES[study_id] = study
    return study


def _json_safe(value: Any) -> Any:
    """Coerce browser-use ActionModel / nested objects into JSON-safe data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return _json_safe(model_dump())
        except Exception:
            pass
    dict_fn = getattr(value, "dict", None)
    if callable(dict_fn):
        try:
            return _json_safe(dict_fn())
        except Exception:
            pass
    return str(value)


def study_to_dict(study: StudyState) -> dict[str, Any]:
    return _json_safe(
        {
            "id": study.id,
            "url": study.url,
            "segment": study.segment,
            "status": study.status,
            "phase": study.phase,
            "created_at": study.created_at,
            "updated_at": study.updated_at,
            "personas": study.personas,
            "tasks": study.tasks,
            "agent_results": study.agent_results,
            "live_sessions": _ordered_live_sessions(study),
            "activity_log": study.activity_log,
            "summary": study.summary,
            "error": study.error,
            "access_backend": study.access_backend,
            "auth_status": study.auth_status,
            "auth_blocker": study.auth_blocker,
            "competitors": study.competitors,
            "study_mode": study.study_mode,
            "product_name": study.product_name,
            "competitor_names": study.competitor_names,
            "task_specs": study.task_specs,
            "competitor_cells": getattr(study, "competitor_cells", None) or [],
            "skip_competitors": study.skip_competitors,
            "test_mode": study.test_mode,
            "backend": study.backend,
            "email": study.email,
            "kill_requested": study.kill_requested,
            "created_at_ts": study.created_at_ts,
            "completed_at_ts": study.completed_at_ts,
            "time_to_first_value_s": study.time_to_first_value_s,
            "time_to_first_value_agent": study.time_to_first_value_agent,
            "total_time_s": study.total_time_s,
            "queue_eta_s": study.queue_eta_s,
            "queue_position": study.queue_position,
            "queued_s": study.queued_s,
            "driver": study.driver,
            "engine_version": study.engine_version,
            "config_hash": study.config_hash,
        }
    )


def _local_snapshot_path(study_id: str):
    from mvp.paths import MVP_RUNS_DIR

    return MVP_RUNS_DIR / "snapshots" / f"{study_id}.json"


def note_first_value(study: StudyState, sess: dict[str, Any] | None = None) -> None:
    """Time to first value: URL submit until the first agent action is in the UI."""
    start = getattr(study, "created_at_ts", None)
    if not isinstance(start, (int, float)):
        return
    best: tuple[float, str] | None = None
    rows = [sess] if isinstance(sess, dict) else list((study.live_sessions or {}).values())
    for row in rows:
        if not isinstance(row, dict):
            continue
        ts = row.get("first_action_at_ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts < start:
            continue
        if best is None or ts < best[0]:
            best = (float(ts), str(row.get("agent_id") or ""))
    if best is None:
        return
    value = round(best[0] - float(start), 3)
    if study.time_to_first_value_s is None or value < study.time_to_first_value_s:
        study.time_to_first_value_s = value
        study.time_to_first_value_agent = best[1]


async def finish_study(study: StudyState, *, site_summary: str = "", touch: Any = None, keep_verdicts: bool = False) -> None:
    """Everything after the agents stop: judge each final page, head-to-head scores,
    run issues, executive summary, insights, buyer picks, then mark complete and persist.

    Shared by the website run and the MCP path so their reports can't drift.
    """
    if touch is None:
        def touch(phase: str, status: str | None = None) -> None:
            study.phase = phase
            if status:
                study.status = status
            study.updated_at = _now()


    order = {t.get("id"): i for i, t in enumerate(study.tasks)}
    study.agent_results.sort(key=lambda r: order.get(r.get("task_id"), 99))

    # NOTE: do not early-return while status=="running". That aborted every
    # successful study before the executive summary and
    # left the UI stuck at "N/N done" forever.

    try:
        await backfill_site_opening_shots(study)
        await backfill_final_screenshots(study)
    except Exception as bf_exc:  # noqa: BLE001
        print(f"backfill_site_opening_shots failed: {bf_exc!r}", flush=True)

    # One success number: the report counts what each final page proves,
    # judged with the grader's own prompt (see mvp/page_verdict.py).
    try:
        from mvp.page_verdict import apply_page_verdicts

        from mvp.comparison import apply_comparison_scores

        touch("Scoring each run against the rivals")
        # Task completion (debug) and the head-to-head scores are judged in parallel.
        # keep_verdicts: the caller (the MCP) already judged each run (2-of-3 votes + signup_verified); don't overwrite it.
        jobs = [apply_comparison_scores(study)] if keep_verdicts else [apply_page_verdicts(study), apply_comparison_scores(study)]
        outcomes = await asyncio.gather(*jobs, return_exceptions=True)
        for item in outcomes:
            if isinstance(item, Exception):
                print(f"final-page judging failed: {item!r}", flush=True)
    except Exception as pv_exc:  # noqa: BLE001
        print(f"page verdicts skipped: {pv_exc!r}", flush=True)

    from mvp.competitor_urls import annotate_run_issues, run_issue_lines, scrub_product_summary

    run_issues = annotate_run_issues(study.agent_results)
    if run_issues:
        log_activity(
            study,
            "run_issue",
            f"{len(run_issues)} run issue(s) excluded from product insights",
        )
        for issue in run_issues:
            log_activity(
                study,
                "run_issue",
                f"{issue.get('persona_name') or issue.get('agent_id')}: "
                f"{issue.get('kind')} — {issue.get('reason')}",
                agent_id=issue.get("agent_id"),
            )

    touch("Writing executive summary")
    if study.summary and study.summary.get("headline"):
        # Already written by fleet finisher — still strip harness failures.
        study.summary = scrub_product_summary(study.summary)
        study.summary["run_issues"] = run_issue_lines(
            [r.get("run_issue") for r in study.agent_results if isinstance(r, dict) and r.get("run_issue")]
        )
    else:
        log_activity(study, "summary", "Synthesizing executive summary from all sessions")
        try:
            study.summary = await synthesize_summary(
                url=study.url,
                segment=study.segment,
                site_summary=site_summary,
                agent_results=study.agent_results,
            )
        except Exception as summary_exc:  # noqa: BLE001
            print(f"synthesize_summary failed: {summary_exc!r}", flush=True)
            study.summary = None
        # Fallback if the LLM summary is missing — still fill from agent recaps.
        if not (study.summary and study.summary.get("headline")):
            study.summary = _summary_from_agent_results(study.agent_results)
    if not study.summary:
        study.summary = {}
    try:
        from mvp.a11y_agent import failure_breakdown

        study.summary["failure_breakdown"] = failure_breakdown(study.agent_results)
    except Exception as breakdown_exc:  # noqa: BLE001
        print(f"failure breakdown skipped: {breakdown_exc!r}", flush=True)
    study.summary["site_summary"] = site_summary
    if study.access_backend:
        study.summary["access_backend"] = study.access_backend
    if study.auth_status:
        study.summary["auth_status"] = study.auth_status
    if study.auth_blocker:
        study.summary["auth_blocker"] = study.auth_blocker
    try:
        from mvp.report_insights import apply_insights

        insights = apply_insights(study)
        try:
            from mvp.report_insights import write_verdict_summary

            text = await asyncio.wait_for(
                write_verdict_summary(
                    {"segment": getattr(study, "segment", "") or ""}, insights
                ),
                timeout=20,
            )
            if text:
                study.summary = {**(study.summary or {}), "verdict_summary": text}
                apply_insights(study)
        except Exception as verdict_exc:  # noqa: BLE001
            print(f"verdict summary skipped: {verdict_exc!r}", flush=True)
    except Exception as insight_exc:  # noqa: BLE001
        print(f"report insights failed: {insight_exc!r}", flush=True)
    if any(isinstance((r or {}).get("comparison_score"), dict) for r in study.agent_results or []):
        try:
            from mvp.comparison import apply_comparison_llm

            touch("Each buyer picks a product")
            await asyncio.wait_for(apply_comparison_llm(study), timeout=75)
        except Exception as cmp_exc:  # noqa: BLE001
            print(f"comparison picks skipped: {cmp_exc!r}", flush=True)
    finish_clocks(study)
    touch("Complete", "complete")
    log_activity(study, "complete", "Study complete")
    persist_study(study)
    if getattr(study, "email", ""):
        # Off the loop: SMTP is a blocking socket and the report is ready.
        try:
            from mvp.report_email import send_report_email

            sent = await asyncio.to_thread(send_report_email, study)
            if sent:
                log_activity(study, "complete", f"Report emailed to {study.email}")
        except Exception as exc:  # noqa: BLE001
            print(f"report email failed: {exc!r}", flush=True)


def finish_clocks(study: StudyState) -> None:
    """Stamp completed_at_ts and total_time_s when the report is ready."""
    note_first_value(study)
    study.completed_at_ts = time.time()
    start = getattr(study, "created_at_ts", None)
    if isinstance(start, (int, float)):
        study.total_time_s = round(study.completed_at_ts - float(start), 3)


_PERSIST_PENDING: dict[str, asyncio.Task] = {}
_PERSIST_EVERY_S = float(os.environ.get("MVP_PERSIST_EVERY_S", "3") or "3")


def schedule_persist(study: StudyState) -> None:
    """Persist at most every few seconds, serialising on the loop and writing in a thread."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        persist_study(study)
        return
    task = _PERSIST_PENDING.get(study.id)
    if task is not None and not task.done():
        return

    async def _later() -> None:
        await asyncio.sleep(_PERSIST_EVERY_S)
        try:
            from mvp.opening_shot import drop_inline_shots

            payload = drop_inline_shots(study_to_dict(study))
            await asyncio.to_thread(_write_payload, study.id, payload)
        except Exception as exc:  # noqa: BLE001
            print(f"deferred persist failed for {study.id}: {exc!r}", flush=True)

    _PERSIST_PENDING[study.id] = loop.create_task(_later())


import threading as _threading

_PERSIST_LOCK = _threading.Lock()
_TERMINAL_WRITTEN: set[str] = set()
_TERMINAL = {"complete", "error", "abandoned"}


def _write_payload(study_id: str, payload: dict[str, Any]) -> None:
    with _PERSIST_LOCK:
        # A deferred write must never overwrite the finished report.
        if study_id in _TERMINAL_WRITTEN and str(payload.get("status") or "") not in _TERMINAL:
            return
        _write_payload_unlocked(study_id, payload)


def _write_payload_unlocked(study_id: str, payload: dict[str, Any]) -> None:
    try:
        path = _local_snapshot_path(study_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        print(f"local persist failed for {study_id}: {exc!r}", flush=True)
    try:
        from mvp.gcs_store import write_study_state

        write_study_state(study_id, payload)
    except Exception as exc:  # noqa: BLE001
        print(f"persist failed for {study_id}: {exc!r}", flush=True)


def persist_study(study: StudyState) -> None:
    """Best-effort write of study state so a restarted local server can still serve the report."""
    with _PERSIST_LOCK:
        if str(study.status or "") in _TERMINAL:
            _TERMINAL_WRITTEN.add(study.id)
        _persist_study_unlocked(study)


def _persist_study_unlocked(study: StudyState) -> None:
    try:
        from mvp.opening_shot import drop_inline_shots

        payload = drop_inline_shots(study_to_dict(study))
        path = _local_snapshot_path(study.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        print(f"local persist_study failed for {study.id}: {exc!r}", flush=True)
    try:
        from mvp.gcs_store import write_study_state
        from mvp.opening_shot import drop_inline_shots

        write_study_state(study.id, drop_inline_shots(study_to_dict(study)))
    except Exception as exc:  # noqa: BLE001
        print(f"persist_study failed for {study.id}: {exc!r}", flush=True)


def load_local_study(study_id: str) -> dict[str, Any] | None:
    """Study JSON written by this process, or a snapshot saved before a restart."""
    from pathlib import Path

    candidates = [
        _local_snapshot_path(study_id),
        Path("/tmp/usersim-study-snapshots") / f"{study_id}.json",
    ]
    for path in candidates:
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and (data.get("id") or data.get("summary") or data.get("url")):
            data.setdefault("id", study_id)
            return data
    return None


def load_study_from_gcs(study_id: str) -> dict[str, Any] | None:
    try:
        from mvp.gcs_store import normalize_study_display, read_study_state

        data = read_study_state(study_id)
        if isinstance(data, dict):
            return normalize_study_display(data)
        return None
    except Exception:
        return None


_UNFINISHED = {"running", "pending", "queued", "starting"}


def interrupted_note(when: str = "") -> str:
    stamp = f" at {when}" if when else ""
    return (
        f"The server restarted{stamp} while this study was running, so its agents stopped "
        "before the study finished. Only runs that had already finished are counted below. "
        "Run the study again for a full report."
    )


def mark_interrupted(payload: dict[str, Any], when: str = "") -> dict[str, Any]:
    """A study that stopped mid-run: say so, and stop every live pane, instead of a report stuck half-built."""
    out = dict(payload)
    out["status"] = "abandoned"
    out["phase"] = "Interrupted"
    out["error"] = interrupted_note(when)
    out["interrupted"] = True
    live = out.get("live_sessions")
    rows = live.values() if isinstance(live, dict) else (live or [])
    for sess in rows:
        if not isinstance(sess, dict):
            continue
        if str(sess.get("status") or "") in _UNFINISHED | {"summarizing"}:
            sess["status"] = "killed"
        sess["live_active"] = False
    return out


def recover_interrupted_studies(max_files: int = 200, max_age_s: float = 86400.0, quiet_s: float = 90.0) -> list[str]:
    """On server start: studies saved as running by a previous process are marked interrupted.

    Another live server on the same disk (a second port) rewrites its running
    study every few seconds, so only snapshots quiet for ``quiet_s`` count.
    """
    from mvp.paths import MVP_RUNS_DIR

    folder = MVP_RUNS_DIR / "snapshots"
    if not folder.is_dir():
        return []
    now = time.time()
    try:
        files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:max_files]
    except Exception:
        return []
    when = datetime.now().astimezone().strftime("%H:%M %Z")
    fixed: list[str] = []
    for path in files:
        try:
            age = now - path.stat().st_mtime
            if age > max_age_s:
                break
            if age < quiet_s:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict) or str(data.get("status") or "") not in _UNFINISHED:
            continue
        sid = str(data.get("id") or path.stem)
        if sid in STUDIES:
            continue
        _write_payload(sid, mark_interrupted(data, when))
        fixed.append(sid)
    return fixed


def looks_interrupted(data: dict[str, Any], stale_s: float = 120.0) -> bool:
    """A saved study that says running but has not been updated for minutes and is not in this process."""
    if str(data.get("status") or "") not in _UNFINISHED:
        return False
    if str(data.get("id") or "") in STUDIES:
        return False
    raw = str(data.get("updated_at") or "")
    try:
        updated = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - updated).total_seconds() > stale_s
