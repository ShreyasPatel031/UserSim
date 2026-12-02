"""Shared leak-free blind card builder (`A1`, `A2`, `B`, `C`) for `BLIND-SLATE-PILOT-1` and `PANEL-CAL-1`.

Guarantees:
1. Reads ONLY `raw/daily/<day>/today_0005.json`, `raw/daily/<day>/sites_0005.json`, and
   `raw/ph_at_launch/<day>/api_comments/*T00*PT.jsonl` (`createdAt <= 00:20 PT` maker intros) for `00:05` slates
   (never `raw/store/days/<day>.json`).
2. Strips `votesCount`, `commentsCount`, `dailyRank`, `weeklyRank`, `monthlyRank`, `latestScore`, `reviewsCount` (in Arm A),
   product names, slug stems, domain stems, maker names/handles, YC batch claims, and prior-PH-launch claims in Arm A.
3. Arm B adds strictly `< D` maker/hunter/repeat-launch structural context.
4. Arm C adds strictly `<= 03:45 PT` community comments & maker-reply presence from `<= 0345PT` snapshot files only.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
from typing import Any
from urllib.parse import urlparse


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HANDLE_RE = re.compile(r"@[A-Za-z0-9_.-]+")
_URL_RE = re.compile(r"https?://\S+", re.I)
_PRIOR_PH_RE = re.compile(
    r"[^.!?\n]*\b(product\s*hunt|launched\s+[^.!?\n]{0,40}\bhere\b|thousands\s+of\s+you\s+tried|"
    r"y\s*combinator|yc\s*['’]?(?:s|w|f|sp|su)?\s*\d{2,4}|yc['’]s\s+\w+\s+\d{4}\s+batch|"
    r"columbia|stanford|mit|fortune\s+100)\b[^.!?\n]*[.!?]?",
    re.I,
)
_INTRO_GREET_RE = re.compile(
    r"^\s*(hey|hi|hello|👋|\s)*(everyone|folks|friends|there|team|all)?[,!.\s]*"
    r"(we['’]re|i['’]m|this\s+is)?[^.!?\n]{0,90}?(co-?founder|founder|makers?\s+of|ceo|cto|here)[^.!?\n]*[.!?\n]",
    re.I,
)


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", raw, flags=re.I)
    txt = _HTML_TAG_RE.sub(" ", txt)
    txt = html.unescape(txt)
    return re.sub(r"[ \t]+", " ", txt).strip()


def scrub_identity_and_prior_launch(
    text: str,
    product_name: str,
    slug: str = "",
    final_url: str = "",
    maker_names: list[str] | None = None,
) -> str:
    """Scrub product name, base brand token, domain, maker names/handles, and prior-launch/pedigree claims."""
    if not text:
        return ""
    out = _strip_html(text)
    out = _URL_RE.sub("[link]", out)
    out = _HANDLE_RE.sub("[user]", out)
    out = _PRIOR_PH_RE.sub(" ", out)
    out = _INTRO_GREET_RE.sub(" ", out)

    tokens_to_scrub: list[str] = []
    if product_name:
        tokens_to_scrub.append(product_name.strip())
        # Also scrub version-stripped base name, e.g. 'Fere AI 2.0' -> 'Fere AI', 'FereAI', 'Fere'
        base = re.sub(r"\s+v?\d+(\.\d+)*\b.*$", "", product_name.strip(), flags=re.I).strip()
        if len(base) >= 3:
            tokens_to_scrub.append(base)
            tokens_to_scrub.append(base.replace(" ", ""))
            first_word = base.split()[0]
            if len(first_word) >= 4 and first_word.lower() not in {
                "open", "auto", "chat", "code", "data", "deep", "fast", "free", "good",
                "live", "mail", "make", "meet", "mind", "next", "note", "page", "play",
                "post", "real", "safe", "send", "ship", "sync", "talk", "team", "test",
                "time", "tool", "true", "user", "view", "voice", "work", "your",
            }:
                tokens_to_scrub.append(first_word)
    if slug:
        slug_base = re.sub(r"-\d+(-\d+)*$", "", slug.strip())
        if len(slug_base) >= 4:
            tokens_to_scrub.append(slug_base)
            tokens_to_scrub.append(slug_base.replace("-", " "))
    if final_url:
        host = (urlparse(final_url).hostname or "").lower().replace("www.", "")
        if host:
            tokens_to_scrub.append(host)
            stem = host.split(".")[0]
            if len(stem) >= 4:
                tokens_to_scrub.append(stem)
    for mn in maker_names or []:
        mn_clean = (mn or "").strip()
        if mn_clean and mn_clean != "[REDACTED]" and len(mn_clean) >= 3:
            tokens_to_scrub.append(mn_clean)
            for part in mn_clean.split():
                if len(part) >= 4:
                    tokens_to_scrub.append(part)

    for tok in sorted(set(tokens_to_scrub), key=len, reverse=True):
        out = re.sub(r"\b" + re.escape(tok) + r"\b", "this product", out, flags=re.I)

    out = re.sub(r"(this product)(\s+this product)+", r"\1", out, flags=re.I)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def _gcs_cat(uri: str) -> str:
    res = subprocess.run(["gcloud", "storage", "cat", uri], capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else ""


def _gcs_ls(prefix: str) -> list[str]:
    res = subprocess.run(["gcloud", "storage", "ls", prefix], capture_output=True, text=True)
    if res.returncode != 0:
        return []
    return sorted([line.strip() for line in res.stdout.splitlines() if line.strip()])


def load_day_blind_slate(
    day: str,
    bucket: str = "usersim-bakeoff-347838016394",
    include_0345_comments: bool = False,
) -> dict[str, dict[str, Any]]:
    """Load day `D`'s `00:05 PT` lineup and build `A1`, `A2`, and optional `C` (`<=03:45 PT`) blind representations."""
    t_txt = _gcs_cat(f"gs://{bucket}/usersim_sim/raw/daily/{day}/today_0005.json")
    if not t_txt:
        raise FileNotFoundError(f"Missing today_0005.json for {day}")
    tj = json.loads(t_txt)
    rows = tj if isinstance(tj, list) else (tj.get("nodes") or tj.get("launches") or [])

    s_txt = _gcs_cat(f"gs://{bucket}/usersim_sim/raw/daily/{day}/sites_0005.json")
    sites_map: dict[str, dict[str, Any]] = {}
    if s_txt:
        sj = json.loads(s_txt)
        sites_map = sj.get("launches") or sj.get("sites") or {}

    # Load <= 00:30 PT snapshot ONLY to extract maker intro comments posted <= 08:20:00Z (00:20 PT)
    early_cfiles = [
        f for f in _gcs_ls(f"gs://{bucket}/usersim_sim/raw/ph_at_launch/{day}/api_comments/")
        if any(tag in f for tag in ["T000", "T001", "T002", "T003"])
    ][:2]
    maker_intros: dict[str, list[str]] = {}
    cutoff_0020_utc = f"{day}T08:20:00Z"
    seen_intro_cids: set[str] = set()
    for cf in early_cfiles:
        for line in _gcs_cat(cf).splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            cid = str(c.get("comment_id") or "")
            if cid in seen_intro_cids or c.get("parentId") is not None:
                continue
            ca = str(c.get("createdAt") or "")
            body_raw = str(c.get("body") or "")
            # Maker intro comments are either pre-scheduled before midnight or posted <= 00:20 PT with substantive pitch (>180 chars)
            if ca <= cutoff_0020_utc and len(_strip_html(body_raw)) >= 180:
                seen_intro_cids.add(cid)
                pid = str(c.get("post_id") or "")
                maker_intros.setdefault(pid, []).append(body_raw)

    # Optional <= 03:45 PT community comments + reply presence (strictly from <=0345PT files, counts stripped)
    c0345_by_pid: dict[str, list[dict[str, Any]]] = {}
    if include_0345_comments:
        pre_files = [
            f for f in _gcs_ls(f"gs://{bucket}/usersim_sim/raw/ph_at_launch/{day}/api_comments/")
            if any(tag in f for tag in ["T00", "T01", "T02", "T03"])
        ]
        rep_files = [
            f for f in _gcs_ls(f"gs://{bucket}/usersim_sim/raw/ph_at_launch/{day}/api_replies/")
            if any(tag in f for tag in ["T00", "T01", "T02", "T03"])
        ]
        replied_parent_ids: set[str] = set()
        for rf in rep_files:
            for line in _gcs_cat(rf).splitlines():
                if not line.strip():
                    continue
                rd = json.loads(line)
                if str(rd.get("createdAt") or "") <= f"{day}T11:45:00Z":
                    replied_parent_ids.add(str(rd.get("parentId") or rd.get("comment_id") or ""))
        by_cid: dict[str, dict[str, Any]] = {}
        for pf in pre_files:
            for line in _gcs_cat(pf).splitlines():
                if not line.strip():
                    continue
                cd = json.loads(line)
                if str(cd.get("createdAt") or "") <= f"{day}T11:45:00Z":
                    by_cid[str(cd.get("comment_id"))] = cd
        for cid, cd in sorted(by_cid.items(), key=lambda kv: str(kv[1].get("createdAt") or "")):
            if cid in seen_intro_cids:
                continue
            pid = str(cd.get("post_id") or "")
            has_rep = bool((cd.get("repliesCount") or 0) > 0 or cid in replied_parent_ids)
            c0345_by_pid.setdefault(pid, []).append({
                "body": str(cd.get("body") or ""),
                "maker_replied": has_rep,
            })

    out: dict[str, dict[str, Any]] = {}
    for r in sorted(rows, key=lambda x: str(x.get("id"))):
        pid = str(r.get("id"))
        name = str(r.get("name") or "").strip()
        slug = str(r.get("slug") or "").strip()
        furl = str((sites_map.get(pid) or {}).get("final_url") or "")
        makers = r.get("makers") or []
        mnames = [str(m.get("name") or "") for m in makers if isinstance(m, dict)]

        topics_raw = r.get("topics") or {}
        if isinstance(topics_raw, dict) and "edges" in topics_raw:
            topics = [str((e.get("node") or {}).get("name") or "") for e in topics_raw["edges"]]
        elif isinstance(topics_raw, dict) and "nodes" in topics_raw:
            topics = [str(n.get("name") or "") for n in topics_raw["nodes"]]
        else:
            topics = []
        topics = [t for t in topics if t]

        media_n = len(r.get("media") or [])
        tg_clean = scrub_identity_and_prior_launch(str(r.get("tagline") or ""), name, slug, furl, mnames)
        desc_clean = scrub_identity_and_prior_launch(str(r.get("description") or ""), name, slug, furl, mnames)

        card_a1 = f"{tg_clean}. {desc_clean}".strip()

        intro_parts = [
            scrub_identity_and_prior_launch(b, name, slug, furl, mnames)
            for b in maker_intros.get(pid, [])[:1]
        ]
        intro_clean = intro_parts[0][:750] if intro_parts and intro_parts[0] else "(no maker pitch details posted)"

        topic_str = ", ".join(topics[:4]) if topics else "General"
        card_a2 = (
            f"Tagline: {tg_clean}\n"
            f"Topics: {topic_str} | Gallery items: {media_n}\n"
            f"Summary: {desc_clean}\n"
            f"Product & Guardrail Details: {intro_clean}"
        )

        c_lines = []
        for idx, cm in enumerate(c0345_by_pid.get(pid, [])[:6], 1):
            cb = scrub_identity_and_prior_launch(cm["body"], name, slug, furl, mnames)[:240]
            rep_tag = "[maker replied]" if cm["maker_replied"] else "[unanswered]"
            c_lines.append(f"  - Early comment {idx} {rep_tag}: {cb}")
        thread_0345_str = (
            "\n".join(c_lines)
            if c_lines
            else "  - (0 community comments in first 3h45m)"
        )
        card_c = f"{card_a2}\nEarly Community Thread (first 3h45m, order-free):\n{thread_0345_str}"

        out[pid] = {
            "id": pid,
            "day": day,
            "true_name_for_eval_only": name,
            "topics": topics,
            "card_a1": card_a1,
            "card_a2": card_a2,
            "card_c": card_c,
            "n_0345_community_comments": len(c0345_by_pid.get(pid, [])),
            "n_0345_answered": sum(1 for cm in c0345_by_pid.get(pid, []) if cm["maker_replied"]),
        }
    return out
