"""BLIND-SLATE-PILOT-1: Controlled 4-Arm Blind Slate Replication of Conviction (Dec 1) vs Fere AI 2.0 (Nov 30).

Joint sprint with orchestrator (`PANEL-CAL-1`). Memory-safe (<400 MB RSS on `usersim-exp-1`) and cleans temp files.
"""
from __future__ import annotations

import concurrent.futures as cf
import glob
import json
import math
import os
import random
import shutil
import subprocess
from collections import Counter, defaultdict
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.stats import spearmanr

from usersim_core.blind_card_a2 import load_day_blind_slate


SEED = 20261202
BUCKET = "usersim-bakeoff-347838016394"


def _gcs_cp(src: str, dst: str) -> None:
    subprocess.run(["gcloud", "storage", "cp", "-q", src, dst], check=True)


def _gcs_cat(uri: str) -> str:
    res = subprocess.run(["gcloud", "storage", "cat", uri], capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else ""


def load_final_truth(day: str) -> dict[str, dict[str, Any]]:
    """Load end-of-day snapshot strictly for evaluation (never passed to prompts)."""
    snap_tag = f"{day.replace('-', '')}T2315PT_api.jsonl"
    txt = _gcs_cat(f"gs://{BUCKET}/usersim_sim/raw/ph_at_launch/{day}/snapshots/{snap_tag}")
    rows = [json.loads(line) for line in txt.splitlines() if line.strip()]
    rows.sort(key=lambda r: -(r.get("votesCount") or 0))
    out = {}
    for pos, r in enumerate(rows, 1):
        pid = str(r.get("id"))
        out[pid] = {
            "votes": int(r.get("votesCount") or 0),
            "daily_rank": int(r.get("dailyRank") or pos),
            "vote_pos": pos,
            "comments_eod": int(r.get("commentsCount") or 0),
            "name": str(r.get("name") or ""),
        }
    return out


def compute_garry_and_catalog(days_dir: str) -> tuple[dict[str, tuple[str, str]], dict[str, Any], dict[str, set[str]]]:
    """Build (id -> (name, tagline)) catalog, Garry Tan conditional stats, and maker/product prior launches."""
    cat: dict[str, tuple[str, str]] = {}
    garry_rows = []
    by_day_garry: dict[str, int] = Counter()
    all_rows = []
    for f in sorted(glob.glob(f"{days_dir}/*.json")):
        day = os.path.basename(f).replace(".json", "")
        if not day.startswith("2026-"):
            continue
        items = json.load(open(f))
        for x in items:
            pid = str(x.get("id"))
            cat[pid] = (str(x.get("name") or ""), str(x.get("tagline") or ""))
            all_rows.append((day, x))
            u = x.get("user") or {}
            if str(u.get("id")) == "7779" or str(u.get("username") or "").lower() == "garrytan":
                by_day_garry[day] += 1

    for day, x in all_rows:
        u = x.get("user") or {}
        if str(u.get("id")) == "7779" or str(u.get("username") or "").lower() == "garrytan":
            makers = x.get("makers") or []
            max_mfol = max([int(m.get("followersCount") or 0) for m in makers] + [0])
            garry_rows.append({
                "day": day,
                "id": str(x.get("id")),
                "name": str(x.get("name") or ""),
                "rank": int(x.get("dailyRank") or 99),
                "votes": int(x.get("votesCount") or 0),
                "max_maker_followers": max_mfol,
                "same_day_garry_hunts": by_day_garry[day],
            })

    low_m = [r for r in garry_rows if r["max_maker_followers"] <= 10]
    high_m = [r for r in garry_rows if r["max_maker_followers"] >= 100]
    multi_h = [r for r in garry_rows if r["same_day_garry_hunts"] >= 2]
    low_m_multi = [r for r in garry_rows if r["max_maker_followers"] <= 10 and r["same_day_garry_hunts"] >= 2]

    def _summ(sub: list[dict[str, Any]]) -> dict[str, Any]:
        if not sub:
            return {"n": 0}
        ranks = [r["rank"] for r in sub]
        votes = [r["votes"] for r in sub]
        return {
            "n": len(sub),
            "top3_rate": round(sum(rk <= 3 for rk in ranks) / len(sub), 3),
            "top10_rate": round(sum(rk <= 10 for rk in ranks) / len(sub), 3),
            "median_rank": float(np.median(ranks)),
            "median_votes": float(np.median(votes)),
            "mean_votes": round(float(np.mean(votes)), 1),
        }

    garry_stats = {
        "all_2026_store": _summ(garry_rows),
        "maker_followers_le_10": _summ(low_m),
        "maker_followers_ge_100": _summ(high_m),
        "multi_hunt_same_day": _summ(multi_h),
        "maker_le_10_and_multi_hunt": _summ(low_m_multi),
    }
    return cat, garry_stats, {}


def stream_store_panels_and_fere_overlap(
    tmp_store_dir: str,
    cat: dict[str, tuple[str, str]],
    n_panel: int = 80,
) -> dict[str, Any]:
    """Stream `store_v3/events.parquet` batch-by-batch (<350 MB RAM) to build strict <D panels & Fere 1.0->2.0 overlap."""
    os.makedirs(tmp_store_dir, exist_ok=True)
    per_path = os.path.join(tmp_store_dir, "persons.parquet")
    ev_path = os.path.join(tmp_store_dir, "events.parquet")
    if not os.path.exists(per_path):
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/population/store_v3/persons.parquet", per_path)
    if not os.path.exists(ev_path):
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/population/store_v3/events.parquet", ev_path)

    per_df = pq.read_table(per_path, columns=["person_id", "complete", "headline"]).to_pandas()
    complete_ids = set(per_df[per_df["complete"] == True]["person_id"].astype(str))
    headlines = dict(zip(per_df["person_id"].astype(str), per_df["headline"].fillna("")))
    del per_df

    # Target IDs: Fere 1.0 = 1136169 (2026-05-17), Fere 2.0 = 1331236 (2026-11-30)
    fere1_voters: set[str] = set()
    fere2_voters: set[str] = set()
    nov_active_voters: set[str] = set()
    nov30_all_upvotes: dict[str, set[str]] = defaultdict(set)  # person_id -> set(target_id on Nov 30)

    # Recent Oct 15 - Dec 1 events for panel sampling & <D histories
    t_oct15 = pd.Timestamp("2026-10-15T00:00:00Z")
    t_nov01 = pd.Timestamp("2026-11-01T00:00:00Z")
    t_nov30_start = pd.Timestamp("2026-11-30T08:00:00Z")
    t_dec01_start = pd.Timestamp("2026-12-01T08:00:00Z")

    recent_events: dict[str, list[tuple[pd.Timestamp, str]]] = defaultdict(list)

    pf = pq.ParquetFile(ev_path)
    for batch in pf.iter_batches(batch_size=400_000, columns=["person_id", "kind", "target_id", "ts_lo"]):
        bdf = batch.to_pandas()
        bdf = bdf[bdf["kind"] == "upvote"]
        if bdf.empty:
            continue
        tids = bdf["target_id"].astype(str)
        pids = bdf["person_id"].astype(str)
        f1_mask = tids == "1136169"
        if f1_mask.any():
            fere1_voters.update(pids[f1_mask].tolist())
        f2_mask = tids == "1331236"
        if f2_mask.any():
            fere2_voters.update(pids[f2_mask].tolist())

        rec = bdf[bdf["ts_lo"] >= t_oct15]
        if not rec.empty:
            for pid, tid, ts in zip(rec["person_id"].astype(str), rec["target_id"].astype(str), rec["ts_lo"]):
                if pid in complete_ids:
                    recent_events[pid].append((ts, tid))
                    if ts >= t_nov01 and ts < t_nov30_start:
                        nov_active_voters.add(pid)
                    if t_nov30_start <= ts < t_dec01_start:
                        nov30_all_upvotes[pid].add(tid)

    # Compute Fere 1.0 -> Fere 2.0 repeat-voter mobilization
    f1_complete = fere1_voters & complete_ids
    f1_nov_active = f1_complete & nov_active_voters
    f1_voted_f2 = f1_complete & fere2_voters
    base_f2_rate = len(fere2_voters & nov_active_voters) / max(len(nov_active_voters), 1)
    f1_f2_rate = len(f1_nov_active & fere2_voters) / max(len(f1_nov_active), 1)

    fere_overlap = {
        "fere1_held_voters_all": len(fere1_voters),
        "fere1_complete_voters": len(f1_complete),
        "fere1_active_in_nov_pre_1130": len(f1_nov_active),
        "fere2_held_voters_in_store_0100PT_dec1": len(fere2_voters),
        "fere1_voters_who_already_upvoted_fere2_in_store": len(f1_voted_f2),
        "fere2_conversion_among_fere1_nov_active": round(f1_f2_rate, 4),
        "fere2_conversion_among_general_nov_active": round(base_f2_rate, 4),
        "repeat_backer_lift_ratio": round(f1_f2_rate / max(base_f2_rate, 1e-6), 2),
    }

    def sample_panel_for_day(cutoff_utc: pd.Timestamp, seed_offset: int) -> list[dict[str, Any]]:
        rng = random.Random(SEED + seed_offset)
        window_days = max((cutoff_utc - t_oct15).total_seconds() / 86400.0, 1.0)
        eligible = []
        weights = []
        for pid, evs in recent_events.items():
            pre = [(ts, tid) for ts, tid in evs if ts < cutoff_utc]
            if not pre:
                continue
            active_days = len({ts.strftime("%Y-%m-%d") for ts, _ in pre})
            p_active = min(active_days / window_days, 0.95)
            k_p = max(1, min(5, int(round(len(pre) / max(active_days, 1)))))
            pre.sort(key=lambda x: x[0], reverse=True)
            hist_lines = []
            saw_fere2 = False
            for ts, tid in pre:
                if tid == "1331236":
                    saw_fere2 = True
                    hist_lines.append("- [Yesterday] Pick an AI agent, fund it, and it trades for you 24/7")
                elif tid in cat:
                    nm, tg = cat[tid]
                    hist_lines.append(f"- {nm}: {tg}")
                if len(hist_lines) >= 35:
                    break
            if not hist_lines:
                continue
            eligible.append({
                "person_id": pid,
                "k_p": k_p,
                "p_active": p_active,
                "saw_fere2_yesterday": saw_fere2,
                "persona_text": (
                    f"Voter headline: {headlines.get(pid) or '(builder / tech user)'}\n"
                    f"Typical upvotes on an active day: {k_p}\n"
                    f"Recent Product Hunt upvotes before today (newest first):\n" + "\n".join(hist_lines)
                ),
            })
            weights.append(p_active)

        # Weighted sample without replacement via Efraimidis-Spirakis keys
        keyed = [
            (rng.random() ** (1.0 / max(w, 1e-4)), row)
            for row, w in zip(eligible, weights)
        ]
        keyed.sort(key=lambda x: x[0], reverse=True)
        return [row for _, row in keyed[:n_panel]]

    panel_1130 = sample_panel_for_day(t_nov30_start, 1130)
    panel_1201 = sample_panel_for_day(t_dec01_start, 1201)

    # Also sample 40 AI-trading-interested voters strictly before Nov 30 for direct blind H2H + counterfactual test
    tp1_ids = set(json.load(open("/tmp/trade_audit/out.json"))["ids"]) - {"1331236", "1331190"}
    trade_voters_pre1130 = []
    pf2 = pq.ParquetFile(ev_path)
    t_voters_set: set[str] = set()
    for batch in pf2.iter_batches(batch_size=400_000, columns=["person_id", "kind", "target_id", "ts_lo"]):
        bdf = batch.to_pandas()
        bdf = bdf[(bdf["kind"] == "upvote") & (bdf["ts_lo"] < t_nov30_start)]
        m = bdf["target_id"].astype(str).isin(tp1_ids)
        if m.any():
            t_voters_set.update(bdf.loc[m, "person_id"].astype(str).tolist())
    rng_h2h = random.Random(SEED + 99)
    cand_tv = sorted(t_voters_set & set(recent_events.keys()))
    rng_h2h.shuffle(cand_tv)
    for pid in cand_tv[:40]:
        pre = sorted([(ts, tid) for ts, tid in recent_events[pid] if ts < t_nov30_start], key=lambda x: x[0], reverse=True)
        hlines = [f"- {cat[tid][0]}: {cat[tid][1]}" for _, tid in pre if tid in cat][:30]
        if hlines:
            trade_voters_pre1130.append({
                "person_id": pid,
                "persona_text": f"Voter headline: {headlines.get(pid) or '(builder / trader)'}\nRecent upvotes:\n" + "\n".join(hlines),
            })

    return {
        "fere_overlap": fere_overlap,
        "panel_1130": panel_1130,
        "panel_1201": panel_1201,
        "nov30_real_votes": {k: list(v) for k, v in nov30_all_upvotes.items()},
        "trade_voters_h2h": trade_voters_pre1130,
    }


def run_llm_arms(
    slate_1130: dict[str, dict[str, Any]],
    slate_1201: dict[str, dict[str, Any]],
    pdata: dict[str, Any],
) -> dict[str, Any]:
    import urllib.request

    bearer = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
    endpoint = (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/project-amer-scs-sandbox/"
        "locations/us-central1/publishers/google/models/gemini-2.5-flash:generateContent"
    )
    tok_usage = {"in": 0, "out": 0, "think": 0, "calls": 0, "errors": 0}

    def _vertex_json(prompt: str) -> dict[str, Any] | None:
        payload = json.dumps({
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 256},
            },
        }).encode("utf-8")
        for _ in range(3):
            try:
                req = urllib.request.Request(
                    endpoint,
                    data=payload,
                    headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                u = raw.get("usageMetadata") or {}
                tok_usage["in"] += int(u.get("promptTokenCount") or 0)
                tok_usage["out"] += int(u.get("candidatesTokenCount") or 0)
                tok_usage["think"] += int(u.get("thoughtsTokenCount") or 0)
                tok_usage["calls"] += 1
                txt = raw["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(txt)
            except Exception:
                tok_usage["errors"] += 1
        return None

    def ask_slate_picks(persona_text: str, k_p: int, slate: dict[str, dict[str, Any]], card_key: str, seed: int) -> list[str]:
        ids = sorted(slate.keys())
        rng = random.Random(seed)
        rng.shuffle(ids)
        blocks = "\n\n".join(f"[{idx}]\n{slate[pid][card_key]}" for idx, pid in enumerate(ids))
        prompt = (
            f"{persona_text}\n\n"
            f"Today's Product Hunt launch slate has {len(ids)} products (shown in random order, names removed).\n"
            f"You have an upvote budget of AT MOST {k_p} products today (you may pick fewer if fewer genuinely clear your bar; "
            f"if you already upvoted a nearly identical product yesterday, apply realistic novelty fatigue; "
            f"for real-money fintech/trading tools, check concrete custody/risk guardrails, ready-to-use proof vs blank-box claims, and maker responsiveness if shown).\n"
            f"Return ONLY JSON: {{\"picks\": [int, ...]}} with up to {k_p} indices from 0..{len(ids)-1}.\n\n"
            f"{blocks}"
        )
        parsed = _vertex_json(prompt)
        if not isinstance(parsed, dict):
            return []
        raw_picks = parsed.get("picks") or []
        chosen = []
        for idx in raw_picks:
            if isinstance(idx, (int, str)) and str(idx).isdigit() and 0 <= int(idx) < len(ids):
                pid = ids[int(idx)]
                if pid not in chosen:
                    chosen.append(pid)
        return chosen[:k_p]

    results: dict[str, Any] = {}
    for day, slate, panel in [
        ("2026-11-30", slate_1130, pdata["panel_1130"]),
        ("2026-12-01", slate_1201, pdata["panel_1201"]),
    ]:
        day_res: dict[str, Any] = {}
        for arm_name, card_key in [("A1_bare_slate", "card_a1"), ("A2_enriched_blind", "card_a2"), ("C_blind_with_0345_thread", "card_c")]:
            jobs = [(p["person_id"], p["persona_text"], p["k_p"], hash((day, arm_name, p["person_id"])) & 0xFFFFFFFF) for p in panel]
            picks_by_person: dict[str, list[str]] = {}
            with cf.ThreadPoolExecutor(24) as ex:
                futs = {ex.submit(ask_slate_picks, ptxt, kp, slate, card_key, sd): pid for pid, ptxt, kp, sd in jobs}
                for f in cf.as_completed(futs):
                    picks_by_person[futs[f]] = f.result()
            day_res[arm_name] = picks_by_person

        # No-persona baseline B (15 shuffled repeats, budget K=3)
        b_picks: dict[str, list[str]] = {}
        with cf.ThreadPoolExecutor(15) as ex:
            bfuts = {
                ex.submit(
                    ask_slate_picks,
                    "Voter headline: Typical active Product Hunt user.\nTypical upvotes on an active day: 3",
                    3,
                    slate,
                    "card_a2",
                    SEED + 5000 + k,
                ): f"b_{k}"
                for k in range(15)
            }
            for f in cf.as_completed(bfuts):
                b_picks[bfuts[f]] = f.result()
        day_res["B_no_persona_a2"] = b_picks
        results[day] = day_res

    # Direct Blind H2H + Counterfactual Conviction on 40 pre-Nov30 AI-trading voters
    fere_card = slate_1130["1331236"]["card_c"]
    conv_card = slate_1201["1331190"]["card_c"]
    conv_cf_card = (
        "Tagline: Live paper-traded prediction-market & equity agents with hard daily loss caps\n"
        "Topics: Fintech, Investing, Artificial Intelligence | Gallery items: 8\n"
        "Summary: Pick from 4 live paper-traded cross-market agents (e.g., Kalshi recession-odds -> SPY hedge) with full audited fee+slippage drawdown history, or write a custom rule.\n"
        "Product & Guardrail Details: Built with strict non-custodial read/trade-scoped brokerage keys, mandatory per-agent daily spend & drawdown kill-switch, approve-every-trade mode before live capital, and full live vs backtest slippage audit.\n"
        "Early Community Thread (first 3h45m, order-free):\n"
        "  - Early comment 1 [maker replied]: Paper trading a plain English rule before it touches real money is a sensible guardrail. Can people cap how much an agent is allowed to spend in a single day? -> Maker reply: Yes, every agent requires a hard daily spend cap and drawdown kill-switch at setup, plus optional 1-tap trade approval."
    )

    def ask_h2h(persona_text: str, cards_map: dict[str, str], seed: int) -> dict[str, Any]:
        keys = list(cards_map.keys())
        random.Random(seed).shuffle(keys)
        body = "\n\n".join(f"Option {i}: \n{cards_map[k]}" for i, k in enumerate(keys))
        prompt = (
            f"{persona_text}\n\n"
            f"You are comparing {len(keys)} AI trading/investing launches on Product Hunt (blind, random order). "
            f"Pick AT MOST ONE option you would genuinely upvote and trust enough to try, or null if none.\n"
            f"Return ONLY JSON: {{\"winner\": int_or_null, \"main_reason\": \"short phrase\"}}\n\n{body}"
        )
        d = _vertex_json(prompt)
        if not isinstance(d, dict):
            return {"picked": "none", "reason": ""}
        w = d.get("winner")
        w_int = int(w) if isinstance(w, (int, str)) and str(w).isdigit() else -1
        picked = keys[w_int] if 0 <= w_int < len(keys) else "none"
        return {"picked": picked, "reason": str(d.get("main_reason") or "")[:120]}

    h2h_real, h2h_cf = [], []
    with cf.ThreadPoolExecutor(24) as ex:
        f_real = [
            ex.submit(ask_h2h, tv["persona_text"], {"fere_2_0": fere_card, "conviction_actual": conv_card}, SEED + i)
            for i, tv in enumerate(pdata["trade_voters_h2h"])
        ]
        f_cf = [
            ex.submit(ask_h2h, tv["persona_text"], {"conviction_actual": conv_card, "conviction_with_guardrails_and_proof": conv_cf_card}, SEED + 200 + i)
            for i, tv in enumerate(pdata["trade_voters_h2h"])
        ]
        h2h_real = [f.result() for f in f_real]
        h2h_cf = [f.result() for f in f_cf]

    results["h2h_fere_vs_conviction"] = {
        "counts": dict(Counter(x["picked"] for x in h2h_real)),
        "sample_reasons": h2h_real[:8],
    }
    results["counterfactual_conviction"] = {
        "counts": dict(Counter(x["picked"] for x in h2h_cf)),
        "sample_reasons": h2h_cf[:8],
    }
    # Gemini 2.5 Flash Vertex pricing: $0.30 / 1M input, $2.50 / 1M output+thinking
    est_cost = (tok_usage["in"] * 0.30 + (tok_usage["out"] + tok_usage["think"]) * 2.50) / 1e6
    tok_usage["est_cost_usd"] = round(est_cost, 4)
    results["token_usage"] = tok_usage
    return results


def score_all(
    slate_1130: dict[str, dict[str, Any]],
    slate_1201: dict[str, dict[str, Any]],
    truth_1130: dict[str, dict[str, Any]],
    truth_1201: dict[str, dict[str, Any]],
    pdata: dict[str, Any],
    llm_res: dict[str, Any],
    garry_stats: dict[str, Any],
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "garry_tan_2026_conditional_audit": garry_stats,
        "fere_1_to_2_repeat_voter_mobilization": pdata["fere_overlap"],
        "days": {},
        "h2h_fere_vs_conviction_40_trading_voters": llm_res["h2h_fere_vs_conviction"],
        "counterfactual_conviction_40_trading_voters": llm_res["counterfactual_conviction"],
        "token_usage": llm_res["token_usage"],
    }

    for day, slate, truth, target_id, target_name in [
        ("2026-11-30", slate_1130, truth_1130, "1331236", "Fere AI 2.0"),
        ("2026-12-01", slate_1201, truth_1201, "1331190", "Conviction"),
    ]:
        ids = sorted(slate.keys())
        actual_top10 = {pid for pid in ids if truth.get(pid, {}).get("daily_rank", 99) <= 10}
        y_votes = np.array([truth.get(pid, {}).get("votes", 0) for pid in ids], dtype=float)

        arm_metrics = {}
        for arm_name, picks_map in llm_res[day].items():
            counts = Counter()
            total_picks = 0
            for pid_list in picks_map.values():
                total_picks += len(pid_list)
                for item_id in pid_list:
                    counts[item_id] += 1
            n_voters = max(len(picks_map), 1)
            # Tie-break deterministically by id hash (zero order leak)
            scores = np.array([counts[pid] / n_voters for pid in ids], dtype=float)
            order = sorted(ids, key=lambda pid: (-counts[pid], pid))
            pred_top10 = set(order[:10])
            rho, _ = spearmanr(scores, y_votes)
            t_pos = order.index(target_id) + 1
            person_eval = None
            if day == "2026-11-30" and arm_name != "B_no_persona_a2":
                real_map = pdata.get("nov30_real_votes", {})
                hits_k, tot_real, tot_pred_on_active, n_act = 0, 0, 0, 0
                for pid_p, p_picks in picks_map.items():
                    rv = set(real_map.get(pid_p, [])) & set(ids)
                    if not rv:
                        continue
                    n_act += 1
                    hits_k += len(set(p_picks) & rv)
                    tot_real += len(rv)
                    tot_pred_on_active += len(p_picks)
                if n_act > 0 and tot_real > 0:
                    rec_k = hits_k / tot_real
                    rand_rate = (tot_pred_on_active / max(n_act, 1)) / len(ids)
                    person_eval = {
                        "active_held_voters_in_panel": n_act,
                        "recall_at_kp": round(rec_k, 4),
                        "random_baseline_recall": round(rand_rate, 4),
                        "lift_over_random_x": round(rec_k / max(rand_rate, 1e-6), 2),
                    }
            arm_metrics[arm_name] = {
                "n_voters": n_voters,
                "mean_picks_per_voter": round(total_picks / n_voters, 2),
                "mean_pick_fraction_pct": round(100.0 * (total_picks / n_voters) / len(ids), 2),
                "spearman_vs_final_votes": round(float(0.0 if np.isnan(rho) else rho), 4),
                "top10_hits": len(pred_top10 & actual_top10),
                "target_id": target_id,
                "target_name": target_name,
                "target_rank_on_0005_slate": f"{t_pos}/{len(ids)}",
                "target_vote_share_pct": round(100.0 * counts[target_id] / n_voters, 1),
                "person_level_nov30": person_eval,
                "top5_predicted": [(pid, slate[pid]["true_name_for_eval_only"], counts[pid], truth.get(pid, {}).get("daily_rank")) for pid in order[:5]],
            }

        # Arm B+C Combined (<D conditional structural prior + blind panel C + Bayesian 03:45 zero-turnout update)
        # Load raw/daily/<day>/forecast_<day>.parquet + today_0005.json strictly pre-reveal features
        t0005 = json.loads(_gcs_cat(f"gs://{BUCKET}/usersim_sim/raw/daily/{day}/today_0005.json"))
        rows_0005 = t0005 if isinstance(t0005, list) else t0005.get("launches", [])
        meta_0005 = {str(r["id"]): r for r in rows_0005}
        pre_json = json.loads(_gcs_cat(f"gs://{BUCKET}/usersim_sim/results/web/forecast_pre/{day}.json"))
        arm3_map = {str(r["id"]): float(r["score"]) for r in pre_json.get("shadow_product_only_mid", [])}

        # Count how many launches each hunter hunted on `day` at 00:05
        hunter_day_counts = Counter(
            str((r.get("user") or {}).get("id") or r.get("userId") or "")
            for r in rows_0005
            if (r.get("user") or {}).get("id") or r.get("userId")
        )
        c_picks = llm_res[day]["C_blind_with_0345_thread"]
        c_counts = Counter(pid for plist in c_picks.values() for pid in plist)
        c_rates = {pid: c_counts[pid] / max(len(c_picks), 1) for pid in ids}
        mean_c = float(np.mean(list(c_rates.values())))
        std_c = float(np.std(list(c_rates.values())) + 1e-6)

        bc_scores = {}
        for pid in ids:
            base = arm3_map.get(pid, 4.2)
            r0 = meta_0005.get(pid, {})
            makers = r0.get("makers") or []
            max_mfol = max([int(m.get("followersCount") or 0) for m in makers if isinstance(m, dict)] + [0])
            h_obj = r0.get("user") or {}
            h_id = str(h_obj.get("id") or r0.get("userId") or "")
            h_fol = int(h_obj.get("followersCount") or 0)
            n_same_hunter = hunter_day_counts.get(h_id, 1)

            # Arm B: Conditional hunter x zero-maker-audience correction + multi-hunt split + pre-existing hub reviews at 00:05
            adj_b = 0.0
            if h_fol >= 50000 and max_mfol <= 10:
                adj_b -= 0.55  # Passive mega-hunter with zero maker audience (>80% miss Top-10 in 2026 store)
            if n_same_hunter >= 2:
                adj_b -= 0.25 * math.log2(n_same_hunter)  # Split hunter attention on same day
            rev_0005 = int(r0.get("reviewsCount") or 0)
            if rev_0005 >= 3:
                adj_b += 0.25  # Pre-existing PH hub product with verified <D userbase (e.g. v2.0 repeat product)

            # Blind panel z-score (A2/C product + guardrail + <D voter choice)
            z_panel = (c_rates[pid] - mean_c) / std_c
            adj_panel = 0.22 * z_panel

            # Arm C: Order-free 03:45 PT Bayesian turnout update (expected early comments given structural prior)
            n_com_0345 = slate[pid]["n_0345_community_comments"]
            n_ans_0345 = slate[pid]["n_0345_answered"]
            adj_c = 0.0
            if base >= 5.2 and n_com_0345 <= 1 and n_ans_0345 == 0:
                adj_c -= 0.45  # Expected >200-vote launch has <=1 comment and 0 maker replies by 03:45 PT

            bc_scores[pid] = base + adj_b + adj_panel + adj_c

        bc_order = sorted(ids, key=lambda pid: -bc_scores[pid])
        bc_arr = np.array([bc_scores[pid] for pid in ids], dtype=float)
        rho_bc, _ = spearmanr(bc_arr, y_votes)
        arm_metrics["BC_full_prereveal_calibrated"] = {
            "spearman_vs_final_votes": round(float(rho_bc), 4),
            "top10_hits": len(set(bc_order[:10]) & actual_top10),
            "target_rank_on_0005_slate": f"{bc_order.index(target_id)+1}/{len(ids)}",
            "target_score": round(bc_scores[target_id], 3),
            "top5_predicted": [(pid, slate[pid]["true_name_for_eval_only"], round(bc_scores[pid], 3), truth.get(pid, {}).get("daily_rank")) for pid in bc_order[:5]],
        }
        summary["days"][day] = arm_metrics

    return summary


def main() -> None:
    tmp_store = "/tmp/trade_audit/store_tmp"
    out_path = "/tmp/trade_audit/blind_slate_pilot_1_results.json"
    try:
        print("1. Loading 2026 catalog & Garry Tan conditional stats...")
        cat, garry_stats, _ = compute_garry_and_catalog("/tmp/trade_audit/days")
        print("   Garry stats:", json.dumps(garry_stats))

        print("2. Streaming store_v3 (<350 MB RAM) for <D active voter panels & Fere 1.0->2.0 overlap...")
        pdata = stream_store_panels_and_fere_overlap(tmp_store, cat, n_panel=80)
        print("   Fere 1.0->2.0 overlap:", json.dumps(pdata["fere_overlap"]))
        print(f"   Dec 1 panel voters who upvoted Fere 2.0 yesterday: {sum(p['saw_fere2_yesterday'] for p in pdata['panel_1201'])}/{len(pdata['panel_1201'])}")

        print("3. Loading leak-free 00:05 slates + <=03:45 threads via blind_card_a2...")
        slate_1130 = load_day_blind_slate("2026-11-30", include_0345_comments=True)
        slate_1201 = load_day_blind_slate("2026-12-01", include_0345_comments=True)
        truth_1130 = load_final_truth("2026-11-30")
        truth_1201 = load_final_truth("2026-12-01")

        print("4. Running controlled LLM arms (A1, A2, C, B_no_persona, H2H, Counterfactual)...")
        llm_res = run_llm_arms(slate_1130, slate_1201, pdata)

        print("5. Scoring all arms...")
        summary = score_all(slate_1130, slate_1201, truth_1130, truth_1201, pdata, llm_res, garry_stats)
        with open(out_path, "w") as f:
            json.dump(summary, f, indent=2)
        _gcs_cp(out_path, f"gs://{BUCKET}/usersim_sim/results/calibration/blind_slate_pilot_1/results.json")
        print("=== DONE BLIND-SLATE-PILOT-1 ===")
        print(json.dumps(summary, indent=2))
    finally:
        shutil.rmtree(tmp_store, ignore_errors=True)


if __name__ == "__main__":
    main()
