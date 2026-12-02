"""PANEL-CAL-2: Reusable Calibrated Held-Voter Panel (`usersim_core/calibrated_panel.py`).

Fixes the two `store_v3` bugs discovered in `PANEL-CAL-1`:
  1. `ts_lo` is `NaT` on 93.05% of `events.parquet` (`3,050,534 / 3,278,538` upvote rows).
     Every voter's pre-`D` history & rhythm is dated strictly causally via:
       `launch_day(target_id) < D` AND `first_seen_at < midnight_PT(D)` (`0` post-`D` leakage).
  2. Right-censoring (`obs_until(p) < EOD_UTC(D)`) when `store_v3` has not yet re-scraped a voter after day `D`.
     Panels are sampled strictly `< D`; calibration parameters are fit ONLY on Train (`Nov 4 – Nov 15`)
     uncensored `(person, day)` pairs, frozen into `calibration_v2.json`, and verified out-of-sample on
     Held-Out (`Nov 16 – Dec 1`).

Provides three strictly leak-free calibrated modes from one frozen calibration artifact:
  - `blind` (`Arm A2`): Pure `00:05 PT` blind product/pitch/guardrail resonance (exposure-neutral, for copy/product counterfactuals).
  - `0005_calibrated` (`Arm B`): `Presence × <D Exposure (arm3 + <D empirical Bayes hunter×maker-bucket) × Blind Resonance`.
  - `0345_prereveal` (`Arm C`): Adds order-free `<= 03:45 PT` community comment/reply turnout & Bayesian surprise (zero votes/ranks).

CLI Usage:
  1. Full 25-day calibration + held-out gate verification:
       .venv/bin/python -m usersim_core.calibrated_panel build-and-eval
  2. Reproducible single-day / product / counterfactual inspection on ANY product & day:
       .venv/bin/python -m usersim_core.calibrated_panel inspect --day 2026-12-01 --target-id 1331190
       .venv/bin/python -m usersim_core.calibrated_panel inspect --day 2026-12-01 --target-id 1331190 \
         --counterfactual-tagline "Live paper-traded prediction-market & equity agents with hard daily loss caps" \
         --counterfactual-pitch "Pick from 4 audited live paper-traded agents with fee+slippage history, mandatory daily spend & drawdown kill-switch, and 1-tap trade approval."
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import concurrent.futures as cf
import datetime as dt
import glob
import json
import math
import os
import random
import subprocess
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.special import expit, logit
from scipy.stats import spearmanr
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import roc_auc_score

from usersim_core.blind_card_a2 import _strip_html, load_day_blind_slate


BUCKET = "usersim-bakeoff-347838016394"
GCS_V2_PREFIX = f"gs://{BUCKET}/usersim_sim/results/calibration/panel_cal/v2"
ALL_25_DAYS = [
    "2026-11-04",
    "2026-11-08", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-14", "2026-11-15",
    "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22", "2026-11-23",
    "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01",
]
TRAIN_DAYS = [d for d in ALL_25_DAYS if d <= "2026-11-15"]
TEST_DAYS = [d for d in ALL_25_DAYS if d >= "2026-11-16"]

N_PANEL_DEFAULT = 80
N_BASE_DEFAULT = 10


def _gcs_cp(src: str, dst: str, quiet: bool = True) -> bool:
    cmd = ["gcloud", "storage", "cp"] + (["-q"] if quiet else []) + [src, dst]
    return subprocess.run(cmd, check=False).returncode == 0


def _gcs_cat(uri: str) -> str:
    res = subprocess.run(["gcloud", "storage", "cat", uri], capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else ""


def _gcs_ls(prefix: str) -> list[str]:
    res = subprocess.run(["gcloud", "storage", "ls", prefix], capture_output=True, text=True)
    if res.returncode != 0:
        return []
    return sorted([line.strip() for line in res.stdout.splitlines() if line.strip()])


def _midnight_pt_utc(day: str) -> pd.Timestamp:
    return pd.Timestamp(f"{day}T08:00:00Z")


def _is_weekend(day: str) -> float:
    return 1.0 if dt.date.fromisoformat(day).weekday() >= 5 else 0.0


def _maker_bucket(max_mfol: int) -> str:
    if max_mfol <= 10:
        return "m_le10"
    if max_mfol <= 100:
        return "m_11_100"
    return "m_gt100"


class HeldVoterStoreV2:
    """Memory-safe (`< 450 MB` RSS) loader for `store_v3` with leak-free `launch_day < D & first_seen_at < D` indexing."""

    def __init__(self, cache_dir: str = "/tmp/panel_cal_v2_work") -> None:
        self.cache_dir = cache_dir
        os.makedirs(f"{cache_dir}/store", exist_ok=True)
        os.makedirs(f"{cache_dir}/store_days", exist_ok=True)
        os.makedirs(f"{cache_dir}/daily05", exist_ok=True)
        os.makedirs(f"{cache_dir}/comments0345", exist_ok=True)

        v1_store = "/tmp/panel_cal_v1/store"
        v1_sdays = "/tmp/panel_cal_v1/store_days"

        per_p = f"{v1_store}/persons.parquet" if os.path.exists(f"{v1_store}/persons.parquet") else f"{cache_dir}/store/persons.parquet"
        ev_p = f"{v1_store}/events.parquet" if os.path.exists(f"{v1_store}/events.parquet") else f"{cache_dir}/store/events.parquet"
        sdays_dir = v1_sdays if glob.glob(f"{v1_sdays}/2026-*.json") else f"{cache_dir}/store_days"

        if not os.path.exists(per_p):
            _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/population/store_v3/persons.parquet", per_p)
        if not os.path.exists(ev_p):
            _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/population/store_v3/events.parquet", ev_p)
        if not glob.glob(f"{sdays_dir}/2026-*.json"):
            _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/store/days/2026-*.json", f"{sdays_dir}/")

        # 1. Build 2026 catalog + strictly <D historical hunter×maker-bucket outcome table
        self.launch_day: dict[str, str] = {}
        self.catalog: dict[str, dict[str, Any]] = {}
        self.topic_doc_freq: Counter = Counter()
        self.hist_launches: list[dict[str, Any]] = []
        total_cat = 0

        day_hunter_counts: dict[tuple[str, str], int] = Counter()
        raw_sday_records: list[tuple[str, dict[str, Any]]] = []
        for f in sorted(glob.glob(f"{sdays_dir}/2026-*.json")):
            d = os.path.basename(f)[:10]
            for x in json.load(open(f)):
                raw_sday_records.append((d, x))
                hid = str((x.get("user") or {}).get("id") or "")
                if hid:
                    day_hunter_counts[(d, hid)] += 1

        for d, x in raw_sday_records:
            lid = str(x["id"])
            topics = [
                str((e.get("node") or {}).get("name") or "")
                for e in ((x.get("topics") or {}).get("edges") or [])
                if (e.get("node") or {}).get("name")
            ]
            nm = str(x.get("name") or "").strip()
            tg = str(x.get("tagline") or "").strip()
            desc = str(x.get("description") or "").strip()
            self.launch_day[lid] = d
            self.catalog[lid] = {
                "day": d,
                "name": nm,
                "tagline": tg,
                "topics": topics,
                "text": f"{tg}. {desc[:280]}",
            }
            total_cat += 1
            for t in set(topics):
                self.topic_doc_freq[t] += 1

            hid = str((x.get("user") or {}).get("id") or "")
            hfol = int((x.get("user") or {}).get("followersCount") or 0)
            makers = x.get("makers") or []
            max_mfol = max([int(m.get("followersCount") or 0) for m in makers if isinstance(m, dict)] + [0])
            votes = int(x.get("votesCount") or 0)
            rk = int(x.get("dailyRank") or 99)
            self.hist_launches.append({
                "day": d,
                "id": lid,
                "hunter_id": hid,
                "hunter_fol": hfol,
                "max_mfol": max_mfol,
                "mbucket": _maker_bucket(max_mfol),
                "multi_hunt": day_hunter_counts[(d, hid)] >= 2 if hid else False,
                "log_votes": math.log1p(max(votes, 0)),
                "is_top10": 1.0 if rk <= 10 else 0.0,
            })
        self.total_cat_items = max(total_cat, 1)

        # Ensure `today_0005.json` cached for all 25 days
        missing_05 = [d for d in ALL_25_DAYS if not os.path.exists(f"{cache_dir}/daily05/{d}_today.json")]
        if missing_05:
            with cf.ThreadPoolExecutor(16) as ex:
                list(ex.map(
                    lambda d: _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/daily/{d}/today_0005.json", f"{cache_dir}/daily05/{d}_today.json"),
                    missing_05,
                ))
        for d in ALL_25_DAYS:
            p05 = f"{cache_dir}/daily05/{d}_today.json"
            if os.path.exists(p05):
                tj = json.load(open(p05))
                rows = tj if isinstance(tj, list) else (tj.get("nodes") or tj.get("launches") or [])
                for x in rows:
                    lid = str(x["id"])
                    self.launch_day.setdefault(lid, d)
                    if lid not in self.catalog:
                        t_raw = x.get("topics") or {}
                        topics = (
                            [str((e.get("node") or {}).get("name") or "") for e in t_raw.get("edges", [])]
                            if "edges" in t_raw
                            else [str(n.get("name") or "") for n in t_raw.get("nodes", [])]
                        )
                        topics = [t for t in topics if t]
                        self.catalog[lid] = {
                            "day": d,
                            "name": str(x.get("name") or "").strip(),
                            "tagline": str(x.get("tagline") or "").strip(),
                            "topics": topics,
                            "text": f"{x.get('tagline') or ''}. {str(x.get('description') or '')[:280]}",
                        }

        # 2. Load complete persons & right-censoring horizon `obs_until`
        per_df = pq.read_table(per_p, columns=["person_id", "complete", "headline", "pull_finished_utc"]).to_pandas()
        per_df = per_df[per_df["complete"] == True].copy()
        self.complete_ids = set(per_df["person_id"].astype(str))
        self.headlines = dict(zip(per_df["person_id"].astype(str), per_df["headline"].fillna("")))
        pull_ts = pd.to_datetime(per_df["pull_finished_utc"], utc=True, errors="coerce")
        pull_map = dict(zip(per_df["person_id"].astype(str), pull_ts))
        del per_df

        # 3. Stream 2026 upvote events for complete persons
        pf = pq.ParquetFile(ev_p)
        chunks = []
        for batch in pf.iter_batches(batch_size=600_000, columns=["person_id", "kind", "target_id", "first_seen_at", "ts_hi"]):
            bdf = batch.to_pandas()
            bdf = bdf[(bdf["kind"] == "upvote") & (bdf["person_id"].isin(self.complete_ids))]
            bdf["ld"] = bdf["target_id"].map(self.launch_day)
            bdf = bdf[bdf["ld"].notna()]
            if not bdf.empty:
                chunks.append(bdf[["person_id", "target_id", "ld", "first_seen_at", "ts_hi"]])
        ev = pd.concat(chunks, ignore_index=True)
        ev.sort_values("first_seen_at", inplace=True)
        ev.drop_duplicates(subset=["person_id", "target_id"], keep="first", inplace=True)

        max_tshi = ev.groupby("person_id")["ts_hi"].max().to_dict()
        self.obs_until: dict[str, pd.Timestamp] = {}
        for pid in self.complete_ids:
            t1 = pull_map.get(pid, pd.NaT)
            t2 = max_tshi.get(pid, pd.NaT)
            cands = [t for t in (t1, t2) if pd.notna(t)]
            self.obs_until[pid] = max(cands) if cands else pd.NaT

        self.events_by_person: dict[str, list[tuple[str, pd.Timestamp, str]]] = defaultdict(list)
        self.real_votes_by_day_person: dict[tuple[str, str], set[str]] = defaultdict(set)
        for pid, tid, ld, fs in zip(ev["person_id"], ev["target_id"], ev["ld"], ev["first_seen_at"]):
            fs_clean = fs if pd.notna(fs) else pd.Timestamp("2026-01-01T00:00:00Z")
            self.events_by_person[pid].append((ld, fs_clean, tid))
            self.real_votes_by_day_person[(ld, pid)].add(tid)
        for pid in self.events_by_person:
            self.events_by_person[pid].sort(key=lambda x: x[0], reverse=True)

        pre_nov_texts = [v["text"] for v in self.catalog.values() if v["day"] <= "2026-10-31" and v["text"].strip()]
        self.tfidf = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), max_features=4096, min_df=3, stop_words="english")
        self.tfidf.fit(pre_nov_texts)
        cat_ids = list(self.catalog.keys())
        self.cat_id_to_row = {cid: idx for idx, cid in enumerate(cat_ids)}
        self.cat_tfidf_mat = self.tfidf.transform([self.catalog[cid]["text"] for cid in cat_ids])

    def hunter_conditional_shift_lt_d(self, day: str, hunter_id: str, hunter_fol: int, max_mfol: int, is_multi_hunt: bool) -> float:
        """Strictly `< D` empirical Bayes log-vote shift of `(hunter, maker_bucket, multi_hunt)` vs hunter's unconditional mean."""
        if not hunter_id:
            return 0.0
        mb = _maker_bucket(max_mfol)
        h_all = [r["log_votes"] for r in self.hist_launches if r["day"] < day and r["hunter_id"] == hunter_id]
        if len(h_all) < 5:
            # Fallback to global mega-hunter (>50k) x maker-bucket shift strictly < D
            if hunter_fol >= 50000:
                g_all = [r["log_votes"] for r in self.hist_launches if r["day"] < day and r["hunter_fol"] >= 50000]
                g_cell = [r["log_votes"] for r in self.hist_launches if r["day"] < day and r["hunter_fol"] >= 50000 and r["mbucket"] == mb]
                if g_all and g_cell:
                    base_m = float(np.mean(g_all))
                    return float(sum(x - base_m for x in g_cell) / (len(g_cell) + 5.0))
            return 0.0
        h_mean = float(np.mean(h_all))
        h_cell = [
            r["log_votes"] for r in self.hist_launches
            if r["day"] < day and r["hunter_id"] == hunter_id and r["mbucket"] == mb and (not is_multi_hunt or r["multi_hunt"])
        ]
        if not h_cell:
            h_cell = [r["log_votes"] for r in self.hist_launches if r["day"] < day and r["hunter_id"] == hunter_id and r["mbucket"] == mb]
        if not h_cell:
            return 0.0
        return float(sum(x - h_mean for x in h_cell) / (len(h_cell) + 3.0))

    def is_uncensored_on_day(self, person_id: str, day: str) -> bool:
        eod_utc = _midnight_pt_utc(day) + pd.Timedelta(hours=24)
        obs = self.obs_until.get(person_id, pd.NaT)
        return bool(pd.notna(obs) and obs >= eod_utc)

    def sample_day_panel(self, day: str, n_panel: int = N_PANEL_DEFAULT) -> list[dict[str, Any]]:
        cut_utc = _midnight_pt_utc(day)
        d_dt = dt.date.fromisoformat(day)
        d30_str = (d_dt - dt.timedelta(days=30)).isoformat()
        d7_str = (d_dt - dt.timedelta(days=7)).isoformat()

        cands, raw_weights = [], []
        for pid, evs in self.events_by_person.items():
            pre = [(ld, tid) for ld, fs, tid in evs if ld < day and fs < cut_utc]
            if not pre:
                continue
            win30 = [(ld, tid) for ld, tid in pre if ld >= d30_str]
            if not win30:
                continue
            votes30 = len(win30)
            days30 = len({ld for ld, _ in win30})
            days7 = len({ld for ld, _ in win30 if ld >= d7_str})
            gap_days = max(1, (d_dt - dt.date.fromisoformat(pre[0][0])).days)
            mu_cond = votes30 / max(days30, 1)
            k_p = max(1, min(6, int(round(mu_cond))))
            k_ask = max(8, min(12, int(round(2.0 * mu_cond))))
            w_raw = (days30 / 30.0) ** 0.75
            cands.append({
                "person_id": pid,
                "votes30": votes30,
                "days30": days30,
                "days7": days7,
                "gap_days": gap_days,
                "mu_cond": round(mu_cond, 4),
                "k_p": k_p,
                "k_ask": k_ask,
                "pre_tids": [tid for _, tid in pre[:60]],
                "w_raw": w_raw,
            })
            raw_weights.append(w_raw)

        tot_w = sum(raw_weights)
        rng = np.random.default_rng(int(day.replace("-", "")) + 202602)
        probs = np.array(raw_weights, dtype=float) / max(tot_w, 1e-9)
        k_take = min(n_panel, len(cands))
        chosen_idx = rng.choice(len(cands), size=k_take, replace=False, p=probs)

        panel = []
        for idx in chosen_idx:
            row = cands[int(idx)]
            pi_incl = min(0.99, float(k_take * probs[int(idx)]))
            row["pi_incl"] = round(pi_incl, 6)
            row["ht_weight"] = round(1.0 / max(pi_incl, 1e-4), 3)
            hist_lines = [
                f"- {self.catalog[tid]['name']}: {self.catalog[tid]['tagline']}"
                for tid in row["pre_tids"][:38] if tid in self.catalog
            ]
            hl = self.headlines.get(row["person_id"]) or "(tech builder / Product Hunt voter)"
            row["persona_prompt"] = (
                f"Voter headline: {hl}\n"
                f"Active days in last 30d: {row['days30']}/30 | Typical upvotes when visiting: {row['k_p']}\n"
                f"Recent Product Hunt launches this person upvoted before today (newest first):\n"
                + ("\n".join(hist_lines) if hist_lines else "- (general tech products)")
            )
            panel.append(row)
        return panel

    def compute_person_slate_affinities(
        self,
        pre_tids: list[str],
        slate_cards: dict[str, dict[str, Any]],
    ) -> dict[str, tuple[float, float]]:
        topic_counts: Counter = Counter()
        valid_rows = []
        for tid in pre_tids:
            cinfo = self.catalog.get(tid)
            if not cinfo:
                continue
            for t in set(cinfo.get("topics") or []):
                topic_counts[t] += 1
            if tid in self.cat_id_to_row:
                valid_rows.append(self.cat_id_to_row[tid])

        n_hist = max(len(pre_tids), 1)
        slate_ids = sorted(slate_cards.keys())
        slate_mat = self.tfidf.transform([slate_cards[sid]["card_a1"] for sid in slate_ids])

        if valid_rows:
            centroid = np.asarray(self.cat_tfidf_mat[valid_rows].mean(axis=0))
            norm = float(np.linalg.norm(centroid))
            if norm > 1e-9:
                centroid = centroid / norm
            cos_vals = np.asarray(slate_mat.dot(centroid.T)).ravel()
        else:
            cos_vals = np.zeros(len(slate_ids), dtype=float)

        out: dict[str, tuple[float, float]] = {}
        for idx, sid in enumerate(slate_ids):
            item_topics = slate_cards[sid].get("topics") or []
            if item_topics:
                lifts = [
                    math.log(((topic_counts[t] + 0.5) / (n_hist + 2.0)) / max((self.topic_doc_freq[t] + 5.0) / (self.total_cat_items + 20.0), 1e-4))
                    for t in item_topics[:4]
                ]
                t_lift = float(np.mean(lifts))
            else:
                t_lift = 0.0
            out[sid] = (t_lift, float(cos_vals[idx]))
        return out


class VertexFlashRunner:
    def __init__(self) -> None:
        self.bearer = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
        self.ts_token = dt.datetime.now(dt.timezone.utc)
        self.endpoint = (
            "https://us-central1-aiplatform.googleapis.com/v1/projects/project-amer-scs-sandbox/"
            "locations/us-central1/publishers/google/models/gemini-2.5-flash:generateContent"
        )
        self.tok = {"in": 0, "out": 0, "think": 0, "calls": 0, "errors": 0}

    def _get_bearer(self) -> str:
        now = dt.datetime.now(dt.timezone.utc)
        if (now - self.ts_token).total_seconds() > 1800:
            self.bearer = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
            self.ts_token = now
        return self.bearer

    def ask_ranked_picks(
        self,
        persona_prompt: str,
        slate_cards: dict[str, dict[str, Any]],
        k_ask: int,
        seed_str: str,
        card_key: str = "card_a2",
    ) -> list[str]:
        import urllib.request

        ids = sorted(slate_cards.keys())
        rng = random.Random(seed_str)
        rng.shuffle(ids)
        body = "\n\n".join(f"[{idx}]\n{slate_cards[pid][card_key]}" for idx, pid in enumerate(ids))
        prompt = (
            f"{persona_prompt}\n\n"
            f"Below are today's {len(ids)} Product Hunt launches in random order (names removed).\n"
            f"Rank the TOP {k_ask} launches (ordered #1 best match to #{k_ask}) that this specific voter is most likely "
            f"to upvote if they visit Product Hunt today, matching their demonstrated domain/product taste and checking "
            f"product clarity, proof, and guardrails.\n"
            f"Return ONLY JSON: {{\"ranked_picks\": [int, ...]}} with indices in 0..{len(ids)-1}.\n\n{body}"
        )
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
                    self.endpoint,
                    data=payload,
                    headers={"Authorization": f"Bearer {self._get_bearer()}", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                u = raw.get("usageMetadata") or {}
                self.tok["in"] += int(u.get("promptTokenCount") or 0)
                self.tok["out"] += int(u.get("candidatesTokenCount") or 0)
                self.tok["think"] += int(u.get("thoughtsTokenCount") or 0)
                self.tok["calls"] += 1
                parsed = json.loads(raw["candidates"][0]["content"]["parts"][0]["text"])
                arr = parsed.get("ranked_picks") or parsed.get("picks") or []
                out = []
                for x in arr:
                    if isinstance(x, (int, str)) and str(x).isdigit() and 0 <= int(x) < len(ids):
                        pid = ids[int(x)]
                        if pid not in out:
                            out.append(pid)
                return out[:k_ask]
            except Exception:
                self.tok["errors"] += 1
        return []


def rank_utility(ranked_picks: list[str], item_id: str) -> float:
    if item_id not in ranked_picks:
        return 0.0
    r = ranked_picks.index(item_id) + 1
    return 1.0 / (1.0 + 0.35 * (r - 1))


def load_day_truth_and_arm3(day: str, cache_dir: str) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    os.makedirs(f"{cache_dir}/truth", exist_ok=True)
    truth: dict[str, dict[str, Any]] = {}
    for sd_p in (f"/tmp/panel_cal_v1/store_days/{day}.json", f"{cache_dir}/store_days/{day}.json"):
        if os.path.exists(sd_p):
            for x in json.load(open(sd_p)):
                truth[str(x["id"])] = {
                    "rank": int(x.get("dailyRank") or 99),
                    "votes": int(x.get("votesCount") or 0),
                    "name": str(x.get("name") or ""),
                }
            break
    snap_p = f"{cache_dir}/truth/{day}_2315.jsonl"
    if not os.path.exists(snap_p) and day >= "2026-11-28":
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/ph_at_launch/{day}/snapshots/{day.replace('-', '')}T2315PT_api.jsonl", snap_p)
    if os.path.exists(snap_p):
        srows = [json.loads(line) for line in open(snap_p) if line.strip()]
        srows.sort(key=lambda r: -(r.get("votesCount") or 0))
        for pos, r in enumerate(srows, 1):
            lid = str(r["id"])
            if lid not in truth:
                truth[lid] = {
                    "rank": int(r.get("dailyRank") or pos),
                    "votes": int(r.get("votesCount") or 0),
                    "name": str(r.get("name") or ""),
                }

    arm3_p = f"{cache_dir}/truth/forecast_{day}.parquet"
    if not os.path.exists(arm3_p):
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/daily/{day}/forecast_{day}.parquet", arm3_p)
    arm3: dict[str, float] = {}
    if os.path.exists(arm3_p):
        df = pd.read_parquet(arm3_p)
        col = "pred_arm3" if "pred_arm3" in df.columns else "pred"
        for row in df.itertuples(index=False):
            arm3[str(row.id)] = float(getattr(row, col))
    return truth, arm3


def load_day_order_free_0345_counts(day: str, slate_ids: list[str], cache_dir: str) -> dict[str, tuple[int, int]]:
    """Return strictly order-free `(n_community_comments_0345, n_replies_0345)` from `<= 03:45 PT` snapshots ONLY."""
    c_path = f"{cache_dir}/comments0345/{day}_counts.json"
    if os.path.exists(c_path):
        raw = json.load(open(c_path))
        return {sid: (int(raw.get(sid, [0, 0])[0]), int(raw.get(sid, [0, 0])[1])) for sid in slate_ids}

    cfiles = [
        f for f in _gcs_ls(f"gs://{BUCKET}/usersim_sim/raw/ph_at_launch/{day}/api_comments/")
        if any(tag in f for tag in ["T00", "T01", "T02", "T03"])
    ]
    rfiles = [
        f for f in _gcs_ls(f"gs://{BUCKET}/usersim_sim/raw/ph_at_launch/{day}/api_replies/")
        if any(tag in f for tag in ["T00", "T01", "T02", "T03"])
    ]
    cut_0020 = f"{day}T08:20:00Z"
    cut_0345 = f"{day}T11:45:00Z"
    intro_cids: set[str] = set()
    by_cid: dict[str, dict[str, Any]] = {}
    for cf_uri in cfiles[-3:]:  # latest 3 <=03:45 dumps contain cumulative post comments
        for line in _gcs_cat(cf_uri).splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            ca = str(c.get("createdAt") or "")
            if ca > cut_0345:
                continue
            cid = str(c.get("comment_id") or "")
            by_cid[cid] = c
            if c.get("parentId") is None and ca <= cut_0020 and len(_strip_html(str(c.get("body") or ""))) >= 180:
                intro_cids.add(cid)

    rep_cnt: Counter = Counter()
    seen_rids: set[str] = set()
    for rf_uri in rfiles[-3:]:
        for line in _gcs_cat(rf_uri).splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if str(r.get("createdAt") or "") > cut_0345:
                continue
            rid = str(r.get("reply_id") or r.get("comment_id") or "")
            if rid and rid not in seen_rids:
                seen_rids.add(rid)
                rep_cnt[str(r.get("post_id") or "")] += 1

    com_cnt: Counter = Counter()
    for cid, c in by_cid.items():
        pid = str(c.get("post_id") or "")
        if cid not in intro_cids:
            com_cnt[pid] += 1
        rep_cnt[pid] = max(rep_cnt[pid], int(c.get("repliesCount") or 0))

    out = {sid: [int(com_cnt[sid]), int(rep_cnt[sid])] for sid in slate_ids}
    with open(c_path, "w") as f:
        json.dump(out, f)
    return {sid: (out[sid][0], out[sid][1]) for sid in slate_ids}


def extract_card_meta_features(card_a2: str) -> tuple[float, float]:
    gal = 0
    for line in card_a2.splitlines():
        if "Gallery items:" in line:
            try:
                gal = int(line.split("Gallery items:")[1].strip().split()[0])
            except Exception:
                gal = 0
    has_pitch = 0.0 if "(no maker pitch details posted)" in card_a2 else 1.0
    return math.log1p(max(gal, 0)), has_pitch


def run_or_load_day_raw_panel(
    day: str,
    store: HeldVoterStoreV2,
    runner: VertexFlashRunner,
    out_dir: str,
    n_panel: int = N_PANEL_DEFAULT,
    n_base: int = N_BASE_DEFAULT,
) -> dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    day_file = f"{out_dir}/{day}.json"
    if os.path.exists(day_file):
        return json.load(open(day_file))

    slate = load_day_blind_slate(day, include_0345_comments=False)
    panel = store.sample_day_panel(day, n_panel=n_panel)
    for p in panel:
        aff = store.compute_person_slate_affinities(p["pre_tids"], slate)
        p["affinities"] = {sid: [round(v[0], 4), round(v[1], 4)] for sid, v in aff.items()}

    jobs = [("panel", p["person_id"], p["persona_prompt"], p["k_ask"], f"v2|{day}|{p['person_id']}") for p in panel]
    for b_idx in range(n_base):
        jobs.append((
            "base",
            f"base_{b_idx}",
            "Voter headline: Typical active Product Hunt user.\nActive days in last 30d: 8/30 | Typical upvotes when visiting: 3",
            8,
            f"v2|{day}|base_{b_idx}",
        ))

    picks_panel: dict[str, list[str]] = {}
    picks_base: dict[str, list[str]] = {}
    with cf.ThreadPoolExecutor(32) as ex:
        futs = {
            ex.submit(runner.ask_ranked_picks, prompt, slate, k_ask, sd): (kind, pid)
            for kind, pid, prompt, k_ask, sd in jobs
        }
        for f in cf.as_completed(futs):
            kind, pid = futs[f]
            res = f.result()
            if kind == "panel":
                picks_panel[pid] = res
            else:
                picks_base[pid] = res

    card_meta = {sid: list(extract_card_meta_features(slate[sid]["card_a2"])) for sid in slate}
    payload = {
        "day": day,
        "slate_ids": sorted(slate.keys()),
        "card_meta": card_meta,
        "panel": [
            {
                "person_id": p["person_id"],
                "votes30": p["votes30"],
                "days30": p["days30"],
                "days7": p["days7"],
                "gap_days": p["gap_days"],
                "mu_cond": p["mu_cond"],
                "k_p": p["k_p"],
                "k_ask": p["k_ask"],
                "pi_incl": p["pi_incl"],
                "ht_weight": p["ht_weight"],
                "affinities": p["affinities"],
                "ranked_picks": picks_panel.get(p["person_id"], []),
            }
            for p in panel
        ],
        "base_ranked_picks": picks_base,
    }
    with open(day_file, "w") as f:
        json.dump(payload, f)
    return payload


def build_stage1_features(p: dict[str, Any], day: str, slate_n: int) -> list[float]:
    return [
        math.log1p(float(p["days30"])),
        math.log1p(float(p["days7"])),
        math.log1p(float(p["votes30"])),
        math.log1p(float(p["gap_days"])),
        _is_weekend(day),
        math.log1p(float(slate_n)),
    ]


def build_item_exposure_and_0345_features(
    day: str,
    slate_ids: list[str],
    store: HeldVoterStoreV2,
    cache_dir: str,
) -> dict[str, dict[str, float]]:
    """Build strictly `< D` `00:05 PT` exposure features (`Arm B`) and order-free `<= 03:45 PT` turnout features (`Arm C`)."""
    p05 = f"{cache_dir}/daily05/{day}_today.json"
    tj = json.load(open(p05))
    rows = tj if isinstance(tj, list) else (tj.get("nodes") or tj.get("launches") or [])
    meta = {str(r["id"]): r for r in rows}
    _, arm3 = load_day_truth_and_arm3(day, cache_dir)

    hunter_cnt = Counter(
        str((r.get("user") or {}).get("id") or r.get("userId") or "")
        for r in rows
        if (r.get("user") or {}).get("id") or r.get("userId")
    )

    # Compute `< D`-adjusted structural score: arm3 + empirical Bayes `< D` (hunter x maker_bucket x multi_hunt) shift
    adj_struct: dict[str, float] = {}
    eb_shifts: dict[str, float] = {}
    mfol_logs: dict[str, float] = {}
    for sid in slate_ids:
        r = meta.get(sid, {})
        h_obj = r.get("user") or {}
        hid = str(h_obj.get("id") or r.get("userId") or "")
        hfol = int(h_obj.get("followersCount") or 0)
        makers = r.get("makers") or []
        max_mfol = max([int(m.get("followersCount") or 0) for m in makers if isinstance(m, dict)] + [0])
        is_multi = hunter_cnt.get(hid, 1) >= 2
        eb_shift = store.hunter_conditional_shift_lt_d(day, hid, hfol, max_mfol, is_multi)
        multi_pen = -0.18 * math.log2(max(hunter_cnt.get(hid, 1), 1)) if is_multi else 0.0
        base_a3 = arm3.get(sid, 4.2)
        adj_struct[sid] = base_a3 + eb_shift + multi_pen
        eb_shifts[sid] = eb_shift + multi_pen
        mfol_logs[sid] = math.log1p(max_mfol)

    vals = [adj_struct[sid] for sid in slate_ids]
    v_mean, v_std = float(np.mean(vals)), float(np.std(vals) + 1e-6)

    c0345 = load_day_order_free_0345_counts(day, slate_ids, cache_dir)
    com_logs = [math.log1p(c0345[sid][0] + 0.5 * c0345[sid][1]) for sid in slate_ids]
    c_mean, c_std = float(np.mean(com_logs)), float(np.std(com_logs) + 1e-6)

    out: dict[str, dict[str, float]] = {}
    for idx, sid in enumerate(slate_ids):
        a3_adj_z = (adj_struct[sid] - v_mean) / v_std
        com_z = (com_logs[idx] - c_mean) / c_std
        # Bayesian turnout surprise: order-free 03:45 comment/reply activity z-score minus expected structural z-score
        turnout_surprise_z = com_z - 0.65 * a3_adj_z
        out[sid] = {
            "arm3_raw": arm3.get(sid, 4.2),
            "eb_hunter_maker_shift": eb_shifts[sid],
            "arm3_eb_adj": adj_struct[sid],
            "arm3_eb_adj_z": a3_adj_z,
            "mfol_log1p": mfol_logs[sid],
            "com0345_z": com_z,
            "turnout_surprise_0345_z": turnout_surprise_z,
        }
    return out


def build_stage2_features_for_day(
    day_data: dict[str, Any],
    item_ext: dict[str, dict[str, float]] | None = None,
    mode: str = "blind",
) -> dict[tuple[str, str], list[float]]:
    sids = day_data["slate_ids"]
    slate_n = len(sids)
    panel = day_data["panel"]
    n_p = max(len(panel), 1)

    tot_u = Counter()
    for p in panel:
        rp = p["ranked_picks"]
        for sid in sids:
            tot_u[sid] += rank_utility(rp, sid)

    feats: dict[tuple[str, str], list[float]] = {}
    neg_log_n = -math.log(max(slate_n, 1))
    for p in panel:
        pid = p["person_id"]
        rp = p["ranked_picks"]
        kp_set = set(rp[: int(p["k_p"])])
        log_mu = math.log(max(float(p["mu_cond"]), 0.5))
        aff = p["affinities"]
        for sid in sids:
            u_own = rank_utility(rp, sid)
            in_kp = 1.0 if sid in kp_set else 0.0
            u_loo = (tot_u[sid] - u_own) / max(n_p - 1, 1)
            t_lift, tf_cos = aff.get(sid, [0.0, 0.0])
            gal_log, has_pitch = day_data["card_meta"].get(sid, [0.0, 0.0])
            base_vec = [
                u_own,
                in_kp,
                u_loo,
                float(t_lift),
                float(tf_cos),
                float(gal_log),
                float(has_pitch),
                log_mu,
                neg_log_n,
            ]
            if mode == "0005_calibrated" and item_ext is not None:
                ie = item_ext[sid]
                base_vec.extend([ie["arm3_eb_adj_z"], ie["mfol_log1p"]])
            elif mode == "0345_prereveal" and item_ext is not None:
                ie = item_ext[sid]
                base_vec.extend([ie["arm3_eb_adj_z"], ie["mfol_log1p"], ie["com0345_z"], ie["turnout_surprise_0345_z"]])
            feats[(pid, sid)] = base_vec
    return feats


def fit_all_modes_on_train(
    days_data: dict[str, dict[str, Any]],
    item_ext_by_day: dict[str, dict[str, dict[str, float]]],
    store: HeldVoterStoreV2,
    train_days: list[str],
) -> dict[str, Any]:
    # Fit shared Stage-1 Presence strictly on Train uncensored (person, day) pairs
    X1, y1 = [], []
    for d in train_days:
        dd = days_data[d]
        sids_set = set(dd["slate_ids"])
        for p in dd["panel"]:
            pid = p["person_id"]
            if not store.is_uncensored_on_day(pid, d):
                continue
            real_set = store.real_votes_by_day_person.get((d, pid), set()) & sids_set
            X1.append(build_stage1_features(p, d, len(sids_set)))
            y1.append(1 if len(real_set) > 0 else 0)

    X1_arr, y1_arr = np.array(X1, dtype=float), np.array(y1, dtype=int)
    clf1 = LogisticRegression(C=1.0, max_iter=500).fit(X1_arr, y1_arr)

    modes_cfg: dict[str, Any] = {}
    base_names = [
        "u_llm_own", "in_kp", "u_llm_peer_loo", "topic_affinity_lt_d",
        "tfidf_cos_lt_d", "gallery_log1p", "has_maker_pitch", "log_mu_cond", "neg_log_slate_n",
    ]
    mode_extra_names = {
        "blind": [],
        "0005_calibrated": ["arm3_eb_adj_z", "mfol_log1p"],
        "0345_prereveal": ["arm3_eb_adj_z", "mfol_log1p", "com0345_z", "turnout_surprise_0345_z"],
    }

    for mode in ("blind", "0005_calibrated", "0345_prereveal"):
        X2, y2 = [], []
        for d in train_days:
            dd = days_data[d]
            sids = dd["slate_ids"]
            sids_set = set(sids)
            s2_map = build_stage2_features_for_day(dd, item_ext_by_day[d], mode=mode)
            for p in dd["panel"]:
                pid = p["person_id"]
                if not store.is_uncensored_on_day(pid, d):
                    continue
                real_set = store.real_votes_by_day_person.get((d, pid), set()) & sids_set
                if len(real_set) > 0:
                    for sid in sids:
                        X2.append(s2_map[(pid, sid)])
                        y2.append(1 if sid in real_set else 0)

        clf2 = LogisticRegression(C=0.5, max_iter=500).fit(np.array(X2, dtype=float), np.array(y2, dtype=int))

        raw_probs, real_labels = [], []
        for d in train_days:
            dd = days_data[d]
            sids = dd["slate_ids"]
            sids_set = set(sids)
            s2_map = build_stage2_features_for_day(dd, item_ext_by_day[d], mode=mode)
            for p in dd["panel"]:
                pid = p["person_id"]
                if not store.is_uncensored_on_day(pid, d):
                    continue
                real_set = store.real_votes_by_day_person.get((d, pid), set()) & sids_set
                p_pres = float(clf1.predict_proba([build_stage1_features(p, d, len(sids))])[0, 1])
                x2_mat = np.array([s2_map[(pid, sid)] for sid in sids], dtype=float)
                p_cond = clf2.predict_proba(x2_mat)[:, 1]
                for idx in range(len(sids)):
                    raw_probs.append(np.clip(p_pres * float(p_cond[idx]), 1e-6, 1.0 - 1e-6))
                    real_labels.append(1.0 if sids[idx] in real_set else 0.0)

        raw_arr = np.array(raw_probs, dtype=float)
        real_arr = np.array(real_labels, dtype=float)
        target_mean = float(real_arr.mean())
        raw_logits = logit(raw_arr)
        lo, hi = -4.0, 4.0
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            if float(expit(raw_logits + mid).mean()) < target_mean:
                lo = mid
            else:
                hi = mid

        modes_cfg[mode] = {
            "feature_names": base_names + mode_extra_names[mode],
            "coef": [round(float(x), 6) for x in clf2.coef_[0]],
            "intercept": round(float(clf2.intercept_[0]), 6),
            "rate_logit_offset": round(0.5 * (lo + hi), 6),
        }

    return {
        "version": "panel_cal_v2",
        "trained_on_days": train_days,
        "train_uncensored_person_days": int(len(y1_arr)),
        "train_present_person_days": int(y1_arr.sum()),
        "train_presence_rate": round(float(y1_arr.mean()), 4),
        "stage1_feature_names": ["log1p_days30", "log1p_days7", "log1p_votes30", "log1p_gap_days", "is_weekend", "log1p_slate_n"],
        "stage1_coef": [round(float(x), 6) for x in clf1.coef_[0]],
        "stage1_intercept": round(float(clf1.intercept_[0]), 6),
        "modes": modes_cfg,
    }


def predict_calibrated_day(
    day_data: dict[str, Any],
    cal: dict[str, Any],
    item_ext: dict[str, dict[str, float]] | None = None,
    mode: str = "blind",
) -> dict[str, Any]:
    sids = day_data["slate_ids"]
    s2_map = build_stage2_features_for_day(day_data, item_ext, mode=mode)
    w1 = np.array(cal["stage1_coef"], dtype=float)
    b1 = float(cal["stage1_intercept"])
    mcfg = cal["modes"][mode]
    w2 = np.array(mcfg["coef"], dtype=float)
    b2 = float(mcfg["intercept"])
    d_off = float(mcfg["rate_logit_offset"])

    person_probs: dict[str, dict[str, float]] = {}
    person_pres: dict[str, float] = {}
    ht_expected_votes: dict[str, float] = {sid: 0.0 for sid in sids}
    panel_sum_probs: dict[str, float] = {sid: 0.0 for sid in sids}

    for p in day_data["panel"]:
        pid = p["person_id"]
        x1 = np.array(build_stage1_features(p, day_data["day"], len(sids)), dtype=float)
        p_pres = float(expit(np.dot(w1, x1) + b1))
        person_pres[pid] = p_pres
        x2_mat = np.array([s2_map[(pid, sid)] for sid in sids], dtype=float)
        p_cond = expit(x2_mat.dot(w2) + b2)
        raw_p = np.clip(p_pres * p_cond, 1e-6, 1.0 - 1e-6)
        cal_p = expit(logit(raw_p) + d_off)
        person_probs[pid] = {sid: float(cal_p[i]) for i, sid in enumerate(sids)}
        ht_w = float(p["ht_weight"])
        for i, sid in enumerate(sids):
            ht_expected_votes[sid] += ht_w * float(cal_p[i])
            panel_sum_probs[sid] += float(cal_p[i])

    base_scores = {sid: 0.0 for sid in sids}
    for _, rp in (day_data.get("base_ranked_picks") or {}).items():
        for sid in sids:
            base_scores[sid] += rank_utility(rp, sid)

    return {
        "person_presence": person_pres,
        "person_probs": person_probs,
        "ht_expected_votes": ht_expected_votes,
        "panel_sum_probs": panel_sum_probs,
        "base_scores": base_scores,
    }


def evaluate_mode(
    days_data: dict[str, dict[str, Any]],
    item_ext_by_day: dict[str, dict[str, dict[str, float]]],
    store: HeldVoterStoreV2,
    cal: dict[str, Any],
    eval_days: list[str],
    cache_dir: str,
    mode: str,
) -> dict[str, Any]:
    day_rows = []
    all_y_true_unc: list[int] = []
    all_p_pred_unc: list[float] = []
    person_aucs: list[float] = []
    recalls_kp: list[float] = []
    random_recalls: list[float] = []
    target_traces: dict[str, Any] = {}

    for d in eval_days:
        dd = days_data[d]
        sids = dd["slate_ids"]
        sids_set = set(sids)
        pred = predict_calibrated_day(dd, cal, item_ext_by_day[d], mode=mode)
        truth, arm3 = load_day_truth_and_arm3(d, cache_dir)

        eval_ids = [sid for sid in sids if sid in truth]
        true_top = {
            k: set(sorted(eval_ids, key=lambda x: (truth[x]["rank"], -truth[x]["votes"]))[:k])
            for k in (3, 5, 10)
        }
        p_order = sorted(eval_ids, key=lambda x: (-pred["ht_expected_votes"][x], x))
        b_order = sorted(eval_ids, key=lambda x: (-pred["base_scores"][x], x))
        a3_order = sorted(eval_ids, key=lambda x: (-arm3.get(x, -999.0), x)) if arm3 else []

        y_votes = np.array([truth[x]["votes"] for x in eval_ids], dtype=float)
        rho_p = float(spearmanr([pred["ht_expected_votes"][x] for x in eval_ids], y_votes).correlation)
        rho_b = float(spearmanr([pred["base_scores"][x] for x in eval_ids], y_votes).correlation)
        rho_a3 = float(spearmanr([arm3.get(x, 0.0) for x in eval_ids], y_votes).correlation) if arm3 else float("nan")

        day_rows.append({
            "day": d,
            "slate_n": len(sids),
            "P_top3": len(set(p_order[:3]) & true_top[3]) / 3.0,
            "P_top5": len(set(p_order[:5]) & true_top[5]) / 5.0,
            "P_top10": len(set(p_order[:10]) & true_top[10]) / 10.0,
            "B_top10": len(set(b_order[:10]) & true_top[10]) / 10.0,
            "A3_top3": (len(set(a3_order[:3]) & true_top[3]) / 3.0) if a3_order else None,
            "A3_top10": (len(set(a3_order[:10]) & true_top[10]) / 10.0) if a3_order else None,
            "rho_P": 0.0 if math.isnan(rho_p) else rho_p,
            "rho_B": 0.0 if math.isnan(rho_b) else rho_b,
            "rho_A3": None if math.isnan(rho_a3) else rho_a3,
        })

        for check_d, check_id in (("2026-11-24", "1322364"), ("2026-11-30", "1331236"), ("2026-12-01", "1331190")):
            if d == check_d and check_id in p_order:
                pos = p_order.index(check_id) + 1
                a3_pos = a3_order.index(check_id) + 1 if check_id in a3_order else -1
                target_traces[d] = {
                    "target_id": check_id,
                    "target_name": truth[check_id]["name"],
                    "actual_final_rank": truth[check_id]["rank"],
                    "arm3_0005_rank": f"{a3_pos}/{len(p_order)}",
                    "panel_v2_rank": f"{pos}/{len(p_order)}",
                    "expected_held_pool_votes": round(pred["ht_expected_votes"][check_id], 2),
                }

        for p in dd["panel"]:
            pid = p["person_id"]
            if not store.is_uncensored_on_day(pid, d):
                continue
            real_set = store.real_votes_by_day_person.get((d, pid), set()) & sids_set
            p_vec = [pred["person_probs"][pid][sid] for sid in sids]
            y_vec = [1 if sid in real_set else 0 for sid in sids]
            all_p_pred_unc.extend(p_vec)
            all_y_true_unc.extend(y_vec)
            if 0 < len(real_set) < len(sids):
                person_aucs.append(float(roc_auc_score(y_vec, p_vec)))
                k_p = int(p["k_p"])
                top_kp = set(sorted(sids, key=lambda s: -pred["person_probs"][pid][s])[:k_p])
                recalls_kp.append(len(top_kp & real_set) / len(real_set))
                random_recalls.append(k_p / len(sids))

    df = pd.DataFrame(day_rows)
    rng = np.random.default_rng(20261202)

    def _boot_diff(col_a: str, col_b: str) -> dict[str, Any]:
        diff = (df[col_a] - df[col_b]).dropna().to_numpy(dtype=float)
        boots = [float(diff[rng.integers(0, len(diff), len(diff))].mean()) for _ in range(5000)]
        ci = np.percentile(boots, [2.5, 97.5])
        return {"mean_diff": round(float(diff.mean()), 4), "ci95": [round(float(ci[0]), 4), round(float(ci[1]), 4)]}

    def _boot_vec(vals: list[float]) -> dict[str, Any]:
        arr = np.array(vals, dtype=float)
        boots = [float(arr[rng.integers(0, len(arr), len(arr))].mean()) for _ in range(5000)]
        ci = np.percentile(boots, [2.5, 97.5])
        return {"mean": round(float(arr.mean()), 4), "ci95": [round(float(ci[0]), 4), round(float(ci[1]), 4)], "n": int(len(arr))}

    global_auc = float(roc_auc_score(all_y_true_unc, all_p_pred_unc)) if len(set(all_y_true_unc)) > 1 else 0.5
    mean_pred = float(np.mean(all_p_pred_unc)) if all_p_pred_unc else 0.0
    mean_real = float(np.mean(all_y_true_unc)) if all_y_true_unc else 0.0
    rate_ratio = mean_pred / max(mean_real, 1e-9)
    mean_rec = float(np.mean(recalls_kp)) if recalls_kp else 0.0
    mean_rnd = float(np.mean(random_recalls)) if random_recalls else 1e-6
    rec_lift = mean_rec / max(mean_rnd, 1e-9)
    per_person_auc = _boot_vec(person_aucs) if person_aucs else {"mean": 0.5, "ci95": [0.5, 0.5], "n": 0}

    top10_vs_b = _boot_diff("P_top10", "B_top10")
    rho_vs_b = _boot_diff("rho_P", "rho_B")
    top10_vs_a3 = _boot_diff("P_top10", "A3_top10")

    gates = {
        "gate1_day_vs_B_top10_and_spearman_ci_gt_0": bool(top10_vs_b["ci95"][0] > 0 and rho_vs_b["ci95"][0] > 0),
        "gate2_person_auc_ge_062_ci_gt_058": bool(per_person_auc["mean"] >= 0.62 and per_person_auc["ci95"][0] > 0.58),
        "gate2b_person_recall_ge_2_5x_random": bool(rec_lift >= 2.5),
        "gate3_rate_ratio_within_0_80_to_1_25": bool(0.80 <= rate_ratio <= 1.25),
    }
    gates["ALL_GATES_PASSED"] = all(gates.values())

    return {
        "mode": mode,
        "n_eval_days": len(eval_days),
        "gates": gates,
        "day_level_means": {
            "P_top3": round(float(df["P_top3"].mean()), 4),
            "P_top5": round(float(df["P_top5"].mean()), 4),
            "P_top10": round(float(df["P_top10"].mean()), 4),
            "B_top10": round(float(df["B_top10"].mean()), 4),
            "A3_top3": round(float(df["A3_top3"].dropna().mean()), 4),
            "A3_top10": round(float(df["A3_top10"].dropna().mean()), 4),
            "rho_P": round(float(df["rho_P"].mean()), 4),
            "rho_B": round(float(df["rho_B"].mean()), 4),
            "rho_A3": round(float(df["rho_A3"].dropna().mean()), 4),
        },
        "paired_bootstrap": {
            "P_minus_B_top10": top10_vs_b,
            "P_minus_B_spearman": rho_vs_b,
            "P_minus_A3_top10": top10_vs_a3,
        },
        "person_level_uncensored": {
            "global_pair_roc_auc": round(global_auc, 4),
            "within_voter_roc_auc": per_person_auc,
            "recall_at_kp": round(mean_rec, 4),
            "random_recall_at_kp": round(mean_rnd, 4),
            "recall_lift_over_random_x": round(rec_lift, 2),
        },
        "rate_calibration_uncensored": {
            "n_uncensored_person_item_pairs": len(all_y_true_unc),
            "predicted_mean_share": round(mean_pred, 5),
            "actual_mean_share": round(mean_real, 5),
            "pred_over_actual_ratio": round(rate_ratio, 4),
        },
        "case_study_traces": target_traces,
    }


def inspect_product_and_counterfactual(
    day: str,
    target_id: str,
    cal_path: str,
    day_panel_dir: str,
    work_dir: str = "/tmp/panel_cal_v2_work",
    cf_tagline: str | None = None,
    cf_pitch: str | None = None,
) -> dict[str, Any]:
    """Reproducible single-product & counterfactual evaluator across all 3 calibrated modes."""
    cal = json.load(open(cal_path))
    store = HeldVoterStoreV2(cache_dir=work_dir)
    runner = VertexFlashRunner()
    dd = run_or_load_day_raw_panel(day, store, runner, day_panel_dir)
    sids = dd["slate_ids"]
    if target_id not in sids:
        raise ValueError(f"Target {target_id} not in {day} 00:05 slate ({len(sids)} launches)")

    item_ext = build_item_exposure_and_0345_features(day, sids, store, work_dir)
    slate = load_day_blind_slate(day, include_0345_comments=False)
    truth, arm3 = load_day_truth_and_arm3(day, work_dir)
    a3_order = sorted(sids, key=lambda x: -arm3.get(x, -999.0))

    mode_summaries = {}
    base_preds = {}
    for m in ("blind", "0005_calibrated", "0345_prereveal"):
        pr = predict_calibrated_day(dd, cal, item_ext, mode=m)
        base_preds[m] = pr
        ord_m = sorted(sids, key=lambda x: (-pr["ht_expected_votes"][x], x))
        mode_summaries[m] = {
            "slate_rank": f"{ord_m.index(target_id) + 1}/{len(sids)}",
            "expected_held_pool_votes": round(pr["ht_expected_votes"][target_id], 2),
            "panel_mean_prob_pct": round(100.0 * pr["panel_sum_probs"][target_id] / len(dd["panel"]), 2),
        }

    result: dict[str, Any] = {
        "day": day,
        "target_id": target_id,
        "target_name": slate[target_id]["true_name_for_eval_only"],
        "actual_final_rank": truth.get(target_id, {}).get("rank"),
        "actual_final_votes": truth.get(target_id, {}).get("votes"),
        "arm3_0005_rank": f"{a3_order.index(target_id) + 1}/{len(sids)}" if target_id in a3_order else None,
        "structural_diagnostics": {
            "eb_hunter_maker_shift_lt_d": round(item_ext[target_id]["eb_hunter_maker_shift"], 3),
            "turnout_surprise_0345_z": round(item_ext[target_id]["turnout_surprise_0345_z"], 3),
        },
        "calibrated_panel_modes": mode_summaries,
    }

    if cf_tagline or cf_pitch:
        cf_slate = {k: dict(v) for k, v in slate.items()}
        orig = cf_slate[target_id]
        tg = cf_tagline if cf_tagline else orig["card_a1"].split(".")[0]
        topic_str = ", ".join(orig["topics"][:4]) if orig["topics"] else "General"
        gal_log, _ = dd["card_meta"][target_id]
        gal_n = int(round(math.expm1(gal_log)))
        pitch_txt = cf_pitch if cf_pitch else orig["card_a2"]
        cf_slate[target_id]["card_a1"] = f"{tg}. {pitch_txt[:260]}"
        cf_slate[target_id]["card_a2"] = (
            f"Tagline: {tg}\n"
            f"Topics: {topic_str} | Gallery items: {gal_n}\n"
            f"Summary: {pitch_txt[:360]}\n"
            f"Product & Guardrail Details: {pitch_txt}"
        )

        cf_dd = json.loads(json.dumps(dd))
        cf_dd["card_meta"][target_id] = list(extract_card_meta_features(cf_slate[target_id]["card_a2"]))
        panel_full = store.sample_day_panel(day, n_panel=len(dd["panel"]))
        prompt_map = {p["person_id"]: p["persona_prompt"] for p in panel_full}
        pre_map = {p["person_id"]: p["pre_tids"] for p in panel_full}

        for p in cf_dd["panel"]:
            aff = store.compute_person_slate_affinities(pre_map[p["person_id"]], cf_slate)
            p["affinities"][target_id] = [round(aff[target_id][0], 4), round(aff[target_id][1], 4)]

        with cf.ThreadPoolExecutor(32) as ex:
            futs = {
                ex.submit(
                    runner.ask_ranked_picks,
                    prompt_map[p["person_id"]],
                    cf_slate,
                    int(p["k_ask"]),
                    f"v2|{day}|{p['person_id']}",
                ): p
                for p in cf_dd["panel"]
            }
            for f in cf.as_completed(futs):
                futs[f]["ranked_picks"] = f.result()

        cf_out = {}
        rng = np.random.default_rng(42)
        for m in ("blind", "0005_calibrated"):
            cpr = predict_calibrated_day(cf_dd, cal, item_ext, mode=m)
            bpr = base_preds[m]
            b_ord = sorted(sids, key=lambda x: (-bpr["ht_expected_votes"][x], x))
            c_ord = sorted(sids, key=lambda x: (-cpr["ht_expected_votes"][x], x))
            b_rk, c_rk = b_ord.index(target_id) + 1, c_ord.index(target_id) + 1
            bv, cv = bpr["ht_expected_votes"][target_id], cpr["ht_expected_votes"][target_id]
            diffs = np.array([
                float(p["ht_weight"]) * (cpr["person_probs"][p["person_id"]][target_id] - bpr["person_probs"][p["person_id"]][target_id])
                for p in dd["panel"]
            ])
            boots = [float(diffs[rng.integers(0, len(diffs), len(diffs))].sum()) for _ in range(4000)]
            ci = np.percentile(boots, [2.5, 97.5])
            cf_out[m] = {
                "slate_rank_before": f"{b_rk}/{len(sids)}",
                "slate_rank_after": f"{c_rk}/{len(sids)}",
                "rank_improvement": b_rk - c_rk,
                "expected_held_votes_before": round(bv, 2),
                "expected_held_votes_after": round(cv, 2),
                "paired_vote_lift": round(cv - bv, 2),
                "paired_vote_lift_pct": round(100.0 * (cv - bv) / max(bv, 1e-6), 1),
                "paired_vote_lift_ci95": [round(float(ci[0]), 2), round(float(ci[1]), 2)],
            }
        result["counterfactual_results"] = cf_out
        result["counterfactual_cost_usd"] = round((runner.tok["in"] * 0.30 + (runner.tok["out"] + runner.tok["think"]) * 2.50) / 1e6, 4)
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build-and-eval")
    p_build.add_argument("--n-panel", type=int, default=N_PANEL_DEFAULT)
    p_build.add_argument("--n-base", type=int, default=N_BASE_DEFAULT)
    p_build.add_argument("--work-dir", default="/tmp/panel_cal_v2_work")

    p_insp = sub.add_parser("inspect")
    p_insp.add_argument("--day", required=True)
    p_insp.add_argument("--target-id", required=True)
    p_insp.add_argument("--work-dir", default="/tmp/panel_cal_v2_work")
    p_insp.add_argument("--cal-path", default="/tmp/panel_cal_v2_work/out/calibration_v2.json")
    p_insp.add_argument("--day-panel-dir", default="/tmp/panel_cal_v2_work/out/days")
    p_insp.add_argument("--counterfactual-tagline", default=None)
    p_insp.add_argument("--counterfactual-pitch", default=None)

    args = ap.parse_args()

    if args.cmd == "build-and-eval":
        wdir = args.work_dir
        out_dir = f"{wdir}/out"
        days_dir = f"{out_dir}/days"
        os.makedirs(days_dir, exist_ok=True)

        store = HeldVoterStoreV2(cache_dir=wdir)
        runner = VertexFlashRunner()

        days_data: dict[str, dict[str, Any]] = {}
        item_ext_by_day: dict[str, dict[str, dict[str, float]]] = {}
        print("1. Loading cached 25-day blind panels & computing <D exposure + <=03:45 order-free turnout features...")
        for d in ALL_25_DAYS:
            days_data[d] = run_or_load_day_raw_panel(d, store, runner, days_dir, n_panel=args.n_panel, n_base=args.n_base)
        with cf.ThreadPoolExecutor(12) as ex:
            futs = {ex.submit(build_item_exposure_and_0345_features, d, days_data[d]["slate_ids"], store, wdir): d for d in ALL_25_DAYS}
            for f in cf.as_completed(futs):
                item_ext_by_day[futs[f]] = f.result()

        print("2. Fitting frozen calibration_v2 (blind, 0005_calibrated, 0345_prereveal) strictly on Train (Nov 4-15)...")
        cal = fit_all_modes_on_train(days_data, item_ext_by_day, store, TRAIN_DAYS)
        cal_path = f"{out_dir}/calibration_v2.json"
        with open(cal_path, "w") as f:
            json.dump(cal, f, indent=2)

        print("3. Evaluating all 3 frozen modes out-of-sample on Held-Out (Nov 16 - Dec 1, 16d)...")
        held_out = {
            m: evaluate_mode(days_data, item_ext_by_day, store, cal, TEST_DAYS, wdir, mode=m)
            for m in ("blind", "0005_calibrated", "0345_prereveal")
        }
        cost_usd = round((runner.tok["in"] * 0.30 + (runner.tok["out"] + runner.tok["think"]) * 2.50) / 1e6, 4)
        scorecard = {
            "experiment_id": "PANEL-CAL-2",
            "calibration": cal,
            "new_llm_calls_in_pass": runner.tok,
            "held_out_modes": held_out,
        }
        sc_path = f"{out_dir}/scorecard_v2.json"
        with open(sc_path, "w") as f:
            json.dump(scorecard, f, indent=2)

        _gcs_cp(cal_path, f"{GCS_V2_PREFIX}/calibration_v2.json", quiet=False)
        _gcs_cp(sc_path, f"{GCS_V2_PREFIX}/scorecard_v2.json", quiet=False)
        _gcs_cp("/home/shreyaspatel/UserSim/usersim_core/calibrated_panel.py", f"{GCS_V2_PREFIX}/calibrated_panel.py", quiet=False)

        print("=== HELD-OUT SUMMARY ACROSS ALL 3 CALIBRATED MODES ===")
        print(json.dumps(held_out, indent=2))
    elif args.cmd == "inspect":
        if not os.path.exists(args.cal_path):
            os.makedirs(os.path.dirname(args.cal_path), exist_ok=True)
            _gcs_cp(f"{GCS_V2_PREFIX}/calibration_v2.json", args.cal_path)
        res = inspect_product_and_counterfactual(
            day=args.day,
            target_id=args.target_id,
            cal_path=args.cal_path,
            day_panel_dir=args.day_panel_dir,
            work_dir=args.work_dir,
            cf_tagline=args.counterfactual_tagline,
            cf_pitch=args.counterfactual_pitch,
        )
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
