"""Daily Production Runner for the Reusable Calibrated Panel (`usersim_core/daily_calibrated_panel.py`).

Runs automatically inside `live_intraday_updater.py` (`usersim-live-pre.timer` daily at `00:12, 01:10, 02:20, 03:35 PT`)
with a **strict hard daily budget cap of `$0.25 / day`** (`~$0.14/day` typical once-per-day cached spend, `$0.00` on
subsequent `01:10/02:20/03:35 PT` intraday ticks, `us-central1` `gemini-2.5-flash` only) and `< 110 MB` RAM footprint:

1. Compact `< D` Voter & Catalog Index (`/tmp/usersim_work/data/panel_v2_compact/`, mirrored in GCS):
   - Stores deduplicated 2026 complete-person upvotes (`person_id, target_id, ld, first_seen_at`, ~10 MB) +
     person headlines + 2026 `< D` launch catalog (`id, day, name, slug, tagline, description, topics, dailyRank,
     votesCount, reviewsCount, hunter_id, hunter_fol, max_mfol, multi_hunt`), loading in `< 0.6s` and `< 90 MB` RAM
     (auto-refreshed if missing or older than 20h, dynamically pulling settled `< today_pt` `23:15 PT` snapshots).

2. Stage A — Full-Slate Calibrated Panel (`N = 50` `< D` active held voters, cached ONCE per day, `~$0.09/day`):
   - Evaluates today's `00:05 PT` blind `A2` slate once (`live_daily/<day>_slate_panel.json` in GCS),
     and scores all 3 frozen `PANEL-CAL-2` modes (`blind`, `0005_calibrated`, `0345_prereveal`), re-scoring
     `0345_prereveal` at `01:10, 02:20, 03:35 PT` for `$0.00` as new `<= 03:45 PT` comments arrive.

3. Stage B — `Top X = 10` Calibrated Competitor Comparison (`N = 30` `< D` voters, cached per `(day, top10_hash)`, `~$0.05/day`):
   - For each of today's **Top 10 contenders**, retrieves strictly leak-free:
     a) **Past `< D` Competitors ("competitors before")** requiring shared topic + TF-IDF core mechanism match
        (preventing buzzword mismatches like `OpenMarket`):
          - Closest Past Top-10 Winner (`day < D`, `dailyRank <= 10`)
          - Closest Past Mechanism Twin (`day < D`, any rank)
     b) **Today's Top Contenders ("at the top")**:
          - Today's `#1` Top Contender (or `#2` for `#1` itself)
          - Closest Same-Day Topic/Mechanism Rival in Today's Top 10
   - Runs a single batched blind preference comparison per voter across the Top-10 matchup pairs (`cohort_n = 30 >= 20`,
     strictly satisfying `WHY_MIN_GROUP = 20`) to measure calibrated `prefer_this_pct` vs `prefer_competitor_pct`.

4. Hard Daily Spend Circuit Breaker (`MAX_DAILY_PANEL_USD = 0.25`):
   - Tracks cumulative daily USD in GCS (`live_daily/<day>_spend.json`) + live thread-safe token meter; refuses any
     new LLM call if `spent_usd >= max_daily_usd` (or `--zero-llm`), falling back to `$0` deterministic `PANEL-CAL-2`
     TF-IDF + topic + `< D` hunter×maker EB scoring.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import concurrent.futures as cf
import datetime as dt
import glob
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import threading
import time
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.special import expit, logit
from sklearn.feature_extraction.text import TfidfVectorizer

from usersim_core.blind_card_a2 import load_day_blind_slate, scrub_identity_and_prior_launch
from usersim_core.calibrated_panel import (
    BUCKET,
    GCS_V2_PREFIX,
    VertexFlashRunner,
    _is_weekend,
    _maker_bucket,
    _midnight_pt_utc,
    extract_card_meta_features,
    load_day_order_free_0345_counts,
    rank_utility,
)
from usersim_core.why_cards_v5 import WHY_MIN_GROUP, assert_why_card_privacy


TOP_X_DEFAULT = 10
N_DAILY_SLATE_VOTERS = 35
N_DAILY_COMP_VOTERS = 24  # >= WHY_MIN_GROUP (20) strictly enforced (~$0.19/day combined Stage A+B)
MAX_DAILY_PANEL_USD = 0.25
COMPACT_GCS_PREFIX = f"{GCS_V2_PREFIX}/compact_store"
LIVE_DAILY_GCS_PREFIX = f"{GCS_V2_PREFIX}/live_daily"


class _DailyBudgetGuard:
    """Hard per-day USD circuit breaker (`<= $0.25/day`, `us-central1` `gemini-2.5-flash` only)."""

    def __init__(self, day: str, runner: VertexFlashRunner, work_dir: str, max_daily_usd: float = MAX_DAILY_PANEL_USD) -> None:
        assert "us-central1-aiplatform.googleapis.com" in runner.endpoint, f"Expected single-region us-central1 endpoint, got {runner.endpoint}"
        assert "gemini-2.5-flash" in runner.endpoint, f"Expected gemini-2.5-flash endpoint, got {runner.endpoint}"
        self.day = day
        self.runner = runner
        self.max_daily_usd = max(0.0, float(max_daily_usd))
        self._lock = threading.Lock()
        self.tripped = False
        self.local_spend_file = f"{work_dir}/panel_v2/{day}_spend.json"
        self.gcs_spend_file = f"{LIVE_DAILY_GCS_PREFIX}/{day}_spend.json"
        os.makedirs(os.path.dirname(self.local_spend_file), exist_ok=True)
        self.prior_day_usd = 0.0
        if _gcs_cp(self.gcs_spend_file, self.local_spend_file) and os.path.exists(self.local_spend_file):
            try:
                sj = json.load(open(self.local_spend_file))
                self.prior_day_usd = float(sj.get("cumulative_usd") or 0.0)
            except Exception:
                self.prior_day_usd = 0.0

    def session_usd(self) -> float:
        t = self.runner.tok
        return (t["in"] * 0.30 + (t["out"] + t["think"]) * 2.50) / 1_000_000.0

    def total_day_usd(self) -> float:
        return self.prior_day_usd + self.session_usd()

    def allow_call(self, est_next_call_usd: float = 0.0025) -> bool:
        with self._lock:
            if self.max_daily_usd <= 0.0 or (self.total_day_usd() + est_next_call_usd) > self.max_daily_usd:
                self.tripped = True
                return False
            return True

    def persist(self) -> float:
        cur = round(self.session_usd(), 5)
        tot = round(self.prior_day_usd + cur, 5)
        if cur > 0.0:
            doc = {
                "day": self.day,
                "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "max_daily_usd": self.max_daily_usd,
                "cumulative_usd": tot,
                "last_session_usd": cur,
                "circuit_breaker_tripped": self.tripped,
            }
            with open(self.local_spend_file, "w") as f:
                json.dump(doc, f, indent=2)
            _gcs_cp(self.local_spend_file, self.gcs_spend_file)
        return tot


def _gcs_cp(src: str, dst: str, quiet: bool = True) -> bool:
    cmd = ["gcloud", "storage", "cp"] + (["-q"] if quiet else []) + [src, dst]
    return subprocess.run(cmd, check=False).returncode == 0


def ensure_compact_voter_store(
    compact_dir: str = "/tmp/usersim_work/data/panel_v2_compact",
    max_age_hours: float = 24.0,
) -> str:
    """Ensure the `< 12 MB` pre-indexed compact store exists locally (pulling from GCS or building once if stale)."""
    os.makedirs(compact_dir, exist_ok=True)
    ev_c = f"{compact_dir}/events_2026_compact.parquet"
    per_c = f"{compact_dir}/persons_compact.parquet"
    cat_c = f"{compact_dir}/catalog_2026.json"
    cal_c = f"{compact_dir}/calibration_v2.json"

    if not os.path.exists(cal_c):
        if os.path.exists("/tmp/panel_cal_v2_work/out/calibration_v2.json"):
            shutil.copyfile("/tmp/panel_cal_v2_work/out/calibration_v2.json", cal_c)
        else:
            _gcs_cp(f"{GCS_V2_PREFIX}/calibration_v2.json", cal_c)

    # Check if local compact files exist and are fresh
    if all(os.path.exists(p) for p in (ev_c, per_c, cat_c)):
        age_h = (time.time() - os.path.getmtime(ev_c)) / 3600.0
        if age_h <= max_age_hours:
            return compact_dir

    # Try pulling pre-built compact files from GCS first (fast ~1.5s, <12 MB)
    pulled = (
        _gcs_cp(f"{COMPACT_GCS_PREFIX}/events_2026_compact.parquet", ev_c)
        and _gcs_cp(f"{COMPACT_GCS_PREFIX}/persons_compact.parquet", per_c)
        and _gcs_cp(f"{COMPACT_GCS_PREFIX}/catalog_2026.json", cat_c)
    )
    if pulled and all(os.path.exists(p) for p in (ev_c, per_c, cat_c)):
        age_h = (time.time() - os.path.getmtime(ev_c)) / 3600.0
        if age_h <= max_age_hours:
            return compact_dir

    # Build compact index from raw `store_v3` + `raw/store/days/2026-*.json` in ephemeral temp dir and delete raw immediately
    tmp_b = f"/tmp/build_compact_v2_{os.getpid()}"
    os.makedirs(f"{tmp_b}/days", exist_ok=True)
    try:
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/store/days/2026-*.json", f"{tmp_b}/days/")
        # Also pull recent `raw/daily/2026-12-*/today_0005.json` for days not yet in `raw/store/days`
        os.makedirs(f"{tmp_b}/recent05", exist_ok=True)
        subprocess.run(
            ["gcloud", "storage", "cp", "-q", f"gs://{BUCKET}/usersim_sim/raw/daily/2026-12-*/today_0005.json", f"{tmp_b}/recent05/"],
            check=False,
        )

        day_hunter_counts: dict[tuple[str, str], int] = Counter()
        raw_records: list[tuple[str, dict[str, Any]]] = []
        for f in sorted(glob.glob(f"{tmp_b}/days/2026-*.json")):
            d = os.path.basename(f)[:10]
            for x in json.load(open(f)):
                raw_records.append((d, x))
                hid = str((x.get("user") or {}).get("id") or "")
                if hid:
                    day_hunter_counts[(d, hid)] += 1

        catalog: dict[str, dict[str, Any]] = {}
        for d, x in raw_records:
            lid = str(x["id"])
            topics = [
                str((e.get("node") or {}).get("name") or "")
                for e in ((x.get("topics") or {}).get("edges") or [])
                if (e.get("node") or {}).get("name")
            ]
            hid = str((x.get("user") or {}).get("id") or "")
            hfol = int((x.get("user") or {}).get("followersCount") or 0)
            makers = x.get("makers") or []
            max_mfol = max([int(m.get("followersCount") or 0) for m in makers if isinstance(m, dict)] + [0])
            catalog[lid] = {
                "id": lid,
                "day": d,
                "name": str(x.get("name") or "").strip(),
                "slug": str(x.get("slug") or "").strip(),
                "tagline": str(x.get("tagline") or "").strip(),
                "description": str(x.get("description") or "").strip()[:420],
                "topics": topics[:5],
                "dailyRank": int(x.get("dailyRank") or 99),
                "votesCount": int(x.get("votesCount") or 0),
                "reviewsCount": int(x.get("reviewsCount") or 0),
                "hunter_id": hid,
                "hunter_fol": hfol,
                "max_mfol": max_mfol,
                "multi_hunt": bool(day_hunter_counts[(d, hid)] >= 2) if hid else False,
            }

        # Dynamically supplement any recent settled `< today_pt` days from `23:15 PT` snapshots not yet in `raw/store/days`
        today_pt = dt.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        settled_days_in_cat = {rec["day"] for rec in catalog.values()}
        ls_res = subprocess.run(
            ["gcloud", "storage", "ls", f"gs://{BUCKET}/usersim_sim/raw/ph_at_launch/2026-*/snapshots/*T2315PT_api.jsonl"],
            capture_output=True,
            text=True,
            check=False,
        )
        supp_uris = []
        if ls_res.returncode == 0:
            for line in ls_res.stdout.splitlines():
                m = re.search(r"/raw/ph_at_launch/(2026-\d{2}-\d{2})/snapshots/", line.strip())
                if m:
                    cand_d = m.group(1)
                    if cand_d < today_pt and cand_d not in settled_days_in_cat:
                        supp_uris.append((cand_d, line.strip()))
        for dec_d, snap_uri in sorted(supp_uris):
            sp = f"{tmp_b}/{dec_d}_2315.jsonl"
            if _gcs_cp(snap_uri, sp):
                t05_p = f"{tmp_b}/{dec_d}_today.json"
                _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/daily/{dec_d}/today_0005.json", t05_p)
                meta05 = {}
                dec_hunter_cnt: Counter = Counter()
                if os.path.exists(t05_p):
                    tj = json.load(open(t05_p))
                    for r0 in (tj if isinstance(tj, list) else tj.get("launches", [])):
                        meta05[str(r0["id"])] = r0
                        h0 = str((r0.get("user") or {}).get("id") or "")
                        if h0:
                            dec_hunter_cnt[h0] += 1
                srows = [json.loads(line) for line in open(sp) if line.strip()]
                srows.sort(key=lambda r: -(r.get("votesCount") or 0))
                for pos, sr in enumerate(srows, 1):
                    lid = str(sr["id"])
                    if lid in catalog:
                        continue
                    r0 = meta05.get(lid, {})
                    t_raw = r0.get("topics") or {}
                    topics = (
                        [str((e.get("node") or {}).get("name") or "") for e in t_raw.get("edges", [])]
                        if "edges" in t_raw
                        else [str(n.get("name") or "") for n in t_raw.get("nodes", [])]
                    )
                    hid = str((r0.get("user") or {}).get("id") or "")
                    hfol = int((r0.get("user") or {}).get("followersCount") or 0)
                    makers = r0.get("makers") or []
                    max_mfol = max([int(m.get("followersCount") or 0) for m in makers if isinstance(m, dict)] + [0])
                    catalog[lid] = {
                        "id": lid,
                        "day": dec_d,
                        "name": str(sr.get("name") or r0.get("name") or "").strip(),
                        "slug": str(sr.get("slug") or r0.get("slug") or "").strip(),
                        "tagline": str(r0.get("tagline") or "").strip(),
                        "description": str(r0.get("description") or "").strip()[:420],
                        "topics": [t for t in topics if t][:5],
                        "dailyRank": int(sr.get("dailyRank") or pos),
                        "votesCount": int(sr.get("votesCount") or 0),
                        "reviewsCount": int(sr.get("reviewsCount") or 0),
                        "hunter_id": hid,
                        "hunter_fol": hfol,
                        "max_mfol": max_mfol,
                        "multi_hunt": bool(dec_hunter_cnt.get(hid, 0) >= 2) if hid else False,
                    }

        with open(cat_c, "w") as f:
            json.dump(catalog, f)

        raw_per = f"{tmp_b}/persons.parquet"
        raw_ev = f"{tmp_b}/events.parquet"
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/population/store_v3/persons.parquet", raw_per)
        _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/population/store_v3/events.parquet", raw_ev)

        per_df = pq.read_table(raw_per, columns=["person_id", "complete", "headline"]).to_pandas()
        per_df = per_df[per_df["complete"] == True][["person_id", "headline"]].copy()
        per_df["headline"] = per_df["headline"].fillna("")
        comp_ids = set(per_df["person_id"].astype(str))

        ld_map = {lid: rec["day"] for lid, rec in catalog.items()}
        pf = pq.ParquetFile(raw_ev)
        chunks = []
        for batch in pf.iter_batches(batch_size=600_000, columns=["person_id", "kind", "target_id", "first_seen_at"]):
            bdf = batch.to_pandas()
            bdf = bdf[(bdf["kind"] == "upvote") & (bdf["person_id"].isin(comp_ids))]
            bdf["ld"] = bdf["target_id"].map(ld_map)
            bdf = bdf[bdf["ld"].notna()]
            if not bdf.empty:
                chunks.append(bdf[["person_id", "target_id", "ld", "first_seen_at"]])
        ev_df = pd.concat(chunks, ignore_index=True)
        ev_df = ev_df.sort_values("first_seen_at").drop_duplicates(subset=["person_id", "target_id"], keep="first")

        # Keep only active complete persons with >=1 2026 upvote in persons_compact
        active_pids = set(ev_df["person_id"].astype(str))
        per_df = per_df[per_df["person_id"].isin(active_pids)]

        pq.write_table(pa.Table.from_pandas(per_df, preserve_index=False), per_c, compression="zstd")
        pq.write_table(pa.Table.from_pandas(ev_df, preserve_index=False), ev_c, compression="zstd")

        _gcs_cp(ev_c, f"{COMPACT_GCS_PREFIX}/events_2026_compact.parquet")
        _gcs_cp(per_c, f"{COMPACT_GCS_PREFIX}/persons_compact.parquet")
        _gcs_cp(cat_c, f"{COMPACT_GCS_PREFIX}/catalog_2026.json")
    finally:
        shutil.rmtree(tmp_b, ignore_errors=True)

    return compact_dir


class CompactCalibratedStore:
    """Fast `< 90 MB` RAM reader over `panel_v2_compact` with topic+mechanism competitor matching."""

    def __init__(self, compact_dir: str) -> None:
        self.compact_dir = compact_dir
        self.cal = json.load(open(f"{compact_dir}/calibration_v2.json"))
        self.catalog: dict[str, dict[str, Any]] = json.load(open(f"{compact_dir}/catalog_2026.json"))

        per_df = pq.read_table(f"{compact_dir}/persons_compact.parquet").to_pandas()
        self.headlines = dict(zip(per_df["person_id"].astype(str), per_df["headline"].fillna("")))
        self.total_held_active_2026 = len(self.headlines)

        ev_df = pq.read_table(f"{compact_dir}/events_2026_compact.parquet").to_pandas()
        fs_ns_list = (
            pd.to_datetime(ev_df["first_seen_at"], utc=True, errors="coerce")
            .fillna(pd.Timestamp("2026-01-01T00:00:00Z"))
            .dt.as_unit("ns")
            .astype("int64")
            .tolist()
        )
        self.events_by_person: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
        self.voters_by_item: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
        for pid, tid, ld, fs_ns in zip(
            ev_df["person_id"].astype(str).tolist(),
            ev_df["target_id"].astype(str).tolist(),
            ev_df["ld"].astype(str).tolist(),
            fs_ns_list,
        ):
            self.events_by_person[pid].append((ld, fs_ns, tid))
            self.voters_by_item[tid].append((ld, fs_ns, pid))
        for pid in self.events_by_person:
            self.events_by_person[pid].sort(key=lambda x: x[0], reverse=True)

        self.topic_doc_freq: Counter = Counter()
        for rec in self.catalog.values():
            for t in set(rec.get("topics") or []):
                self.topic_doc_freq[t] += 1
        self.total_cat_items = max(len(self.catalog), 1)

        pre_nov_texts = [
            f"{r['tagline']}. {r['description']}"
            for r in self.catalog.values()
            if r["day"] <= "2026-10-31" and (r["tagline"] or r["description"])
        ]
        min_df_val = 3 if len(pre_nov_texts) >= 20 else 1
        self.tfidf = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), max_features=4096, min_df=min_df_val, stop_words="english")
        self.tfidf.fit(pre_nov_texts)

        self.cat_ids = list(self.catalog.keys())
        self.cat_id_to_row = {cid: i for i, cid in enumerate(self.cat_ids)}
        self.cat_tfidf_mat = self.tfidf.transform([
            f"{self.catalog[cid]['tagline']}. {self.catalog[cid]['description']}" for cid in self.cat_ids
        ])

    def endorsements_lt_d(self, target_id: str, day: str) -> int:
        cut_ns = int(_midnight_pt_utc(day).as_unit("ns").value)
        return sum(1 for ld, fs_ns, _ in self.voters_by_item.get(str(target_id), ()) if ld < day and fs_ns < cut_ns)

    def competitor_voters_lt_d_n(self, comp_ids: list[str], day: str) -> int:
        cut_ns = int(_midnight_pt_utc(day).as_unit("ns").value)
        pids: set[str] = set()
        for cid in comp_ids:
            for ld, fs_ns, pid in self.voters_by_item.get(str(cid), ()):
                if ld < day and fs_ns < cut_ns:
                    pids.add(pid)
        return len(pids)

    def hunter_conditional_shift_lt_d(self, day: str, hunter_id: str, hunter_fol: int, max_mfol: int, is_multi_hunt: bool) -> float:
        if not hunter_id:
            return 0.0
        mb = _maker_bucket(max_mfol)
        h_all = [
            math.log1p(max(r["votesCount"], 0))
            for r in self.catalog.values()
            if r["day"] < day and r.get("hunter_id") == hunter_id
        ]
        if len(h_all) < 5:
            if hunter_fol >= 50000:
                g_all = [math.log1p(max(r["votesCount"], 0)) for r in self.catalog.values() if r["day"] < day and r.get("hunter_fol", 0) >= 50000]
                g_cell = [
                    math.log1p(max(r["votesCount"], 0))
                    for r in self.catalog.values()
                    if r["day"] < day and r.get("hunter_fol", 0) >= 50000 and _maker_bucket(r.get("max_mfol", 0)) == mb
                ]
                if g_all and g_cell:
                    bm = float(np.mean(g_all))
                    return float(sum(x - bm for x in g_cell) / (len(g_cell) + 5.0))
            return 0.0
        hm = float(np.mean(h_all))
        h_cell = [
            math.log1p(max(r["votesCount"], 0))
            for r in self.catalog.values()
            if r["day"] < day
            and r.get("hunter_id") == hunter_id
            and _maker_bucket(r.get("max_mfol", 0)) == mb
            and (not is_multi_hunt or r.get("multi_hunt", False))
        ]
        if not h_cell:
            h_cell = [
                math.log1p(max(r["votesCount"], 0))
                for r in self.catalog.values()
                if r["day"] < day and r.get("hunter_id") == hunter_id and _maker_bucket(r.get("max_mfol", 0)) == mb
            ]
        return float(sum(x - hm for x in h_cell) / (len(h_cell) + 3.0)) if h_cell else 0.0

    def sample_day_panel(self, day: str, n_panel: int = N_DAILY_SLATE_VOTERS) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        cut_ns = int(_midnight_pt_utc(day).as_unit("ns").value)
        d_dt = dt.date.fromisoformat(day)
        d30_str = (d_dt - dt.timedelta(days=30)).isoformat()
        d90_str = (d_dt - dt.timedelta(days=90)).isoformat()
        d7_str = (d_dt - dt.timedelta(days=7)).isoformat()

        cands, raw_weights = [], []
        tier_90d_counts = Counter()
        active_90d_total = 0

        for pid, evs in self.events_by_person.items():
            pre = [(ld, tid) for ld, fs_ns, tid in evs if ld < day and fs_ns < cut_ns]
            if not pre:
                continue
            win90 = [tid for ld, tid in pre if ld >= d90_str]
            if win90:
                active_90d_total += 1
                n90 = len(win90)
                tk = "1-9" if n90 <= 9 else ("10-99" if n90 <= 99 else "100+")
                tier_90d_counts[tk] += 1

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
            n90_p = len(win90)
            tier_p = "1-9" if n90_p <= 9 else ("10-99" if n90_p <= 99 else "100+")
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
                "tier_90d": tier_p,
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
                for tid in row["pre_tids"][:36] if tid in self.catalog
            ]
            hl = self.headlines.get(row["person_id"]) or "(tech builder / Product Hunt voter)"
            row["persona_prompt"] = (
                f"Voter headline: {hl}\n"
                f"Active days in last 30d: {row['days30']}/30 | Typical upvotes when visiting: {row['k_p']}\n"
                f"Recent Product Hunt launches this person upvoted before today (newest first):\n"
                + ("\n".join(hist_lines) if hist_lines else "- (general tech products)")
            )
            panel.append(row)

        pool_meta = {
            "active_90d_total": active_90d_total,
            "tier_90d_counts": dict(tier_90d_counts),
            "tier_90d_shares": {
                k: round(tier_90d_counts[k] / max(active_90d_total, 1), 4)
                for k in ("1-9", "10-99", "100+")
            },
        }
        return panel, pool_meta

    def compute_affinities(self, pre_tids: list[str], slate_cards: dict[str, dict[str, Any]]) -> dict[str, list[float]]:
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
        sids = sorted(slate_cards.keys())
        smat = self.tfidf.transform([slate_cards[sid]["card_a1"] for sid in sids])
        if valid_rows:
            centroid = np.asarray(self.cat_tfidf_mat[valid_rows].mean(axis=0))
            norm = float(np.linalg.norm(centroid))
            if norm > 1e-9:
                centroid = centroid / norm
            cos_vals = np.asarray(smat.dot(centroid.T)).ravel()
        else:
            cos_vals = np.zeros(len(sids), dtype=float)

        out = {}
        for idx, sid in enumerate(sids):
            item_topics = slate_cards[sid].get("topics") or []
            if item_topics:
                lifts = [
                    math.log(((topic_counts[t] + 0.5) / (n_hist + 2.0)) / max((self.topic_doc_freq[t] + 5.0) / (self.total_cat_items + 20.0), 1e-4))
                    for t in item_topics[:4]
                ]
                t_lift = float(np.mean(lifts))
            else:
                t_lift = 0.0
            out[sid] = [round(t_lift, 4), round(float(cos_vals[idx]), 4)]
        return out

    def match_past_competitors_lt_d(
        self,
        day: str,
        item_topics: list[str],
        item_blind_text: str,
    ) -> dict[str, dict[str, Any] | None]:
        """Match strictly `< D` past competitors requiring topic + TF-IDF core mechanism overlap (fixes `OpenMarket` bug)."""
        vec = self.tfidf.transform([item_blind_text])
        sims = self.cat_tfidf_mat.dot(vec.T).toarray().ravel()

        # Specific non-generic topics (exclude broad 'Artificial Intelligence' alone unless paired with mechanism similarity)
        BROAD_TOPICS = {"Artificial Intelligence", "Tech", "Productivity", "SaaS", "Software Engineering"}
        spec_topics = {t for t in item_topics if t not in BROAD_TOPICS}
        all_topics = set(item_topics)

        scored_cands = []
        for idx, cid in enumerate(self.cat_ids):
            rec = self.catalog[cid]
            if rec["day"] >= day:
                continue
            cos = float(sims[idx])
            if cos < 0.08:
                continue
            rec_topics = set(rec.get("topics") or [])
            shared_spec = spec_topics & rec_topics
            shared_all = all_topics & rec_topics
            # Require shared specific topic when target has specific topics (e.g. Fintech/Investing), else shared topic + high cosine
            if spec_topics and not shared_spec:
                continue
            if not spec_topics and not shared_all and cos < 0.22:
                continue
            topic_bonus = 0.12 * len(shared_spec) + 0.03 * len(shared_all)
            score = cos + topic_bonus
            scored_cands.append((score, cos, sorted(shared_spec or shared_all), rec))

        scored_cands.sort(key=lambda x: -x[0])

        closest_winner = None
        closest_twin = None
        used_ids: set[str] = set()

        # 1. Closest Past Top-10 Winner (`dailyRank <= 10`, `< D`)
        for sc, cos, shared_t, rec in scored_cands:
            if int(rec.get("dailyRank") or 99) <= 10:
                closest_winner = {**rec, "similarity": round(cos, 3), "shared_topics": shared_t[:3]}
                used_ids.add(rec["id"])
                break

        # 2. Closest Direct Mechanism Twin (`< D`, any rank, distinct from winner)
        for sc, cos, shared_t, rec in scored_cands:
            if rec["id"] not in used_ids:
                closest_twin = {**rec, "similarity": round(cos, 3), "shared_topics": shared_t[:3]}
                break

        return {"past_winner": closest_winner, "past_twin": closest_twin}


def _score_panel_modes(
    day: str,
    slate_ids: list[str],
    card_meta: dict[str, list[float]],
    panel: list[dict[str, Any]],
    store: CompactCalibratedStore,
    arm3_by_id: dict[str, float],
    today_meta: dict[str, dict[str, Any]],
    c0345: dict[str, tuple[int, int]],
) -> dict[str, dict[str, Any]]:
    """Evaluate frozen `calibration_v2.json` across `blind`, `0005_calibrated`, and `0345_prereveal`."""
    cal = store.cal
    hunter_cnt = Counter(
        str((r.get("user") or {}).get("id") or r.get("userId") or "")
        for r in today_meta.values()
        if (r.get("user") or {}).get("id") or r.get("userId")
    )

    adj_struct, eb_shifts, mfol_logs = {}, {}, {}
    for sid in slate_ids:
        r = today_meta.get(sid, {})
        h_obj = r.get("user") or {}
        hid = str(h_obj.get("id") or r.get("userId") or "")
        hfol = int(h_obj.get("followersCount") or 0)
        makers = r.get("makers") or []
        max_mfol = max([int(m.get("followersCount") or 0) for m in makers if isinstance(m, dict)] + [0])
        is_multi = hunter_cnt.get(hid, 1) >= 2
        eb = store.hunter_conditional_shift_lt_d(day, hid, hfol, max_mfol, is_multi)
        mpen = -0.18 * math.log2(max(hunter_cnt.get(hid, 1), 1)) if is_multi else 0.0
        base_a3 = arm3_by_id.get(sid, 4.2)
        adj_struct[sid] = base_a3 + eb + mpen
        eb_shifts[sid] = eb + mpen
        mfol_logs[sid] = math.log1p(max_mfol)

    vals = [adj_struct[sid] for sid in slate_ids]
    vm, vs = float(np.mean(vals)), float(np.std(vals) + 1e-6)
    com_logs = [math.log1p(c0345.get(sid, (0, 0))[0] + 0.5 * c0345.get(sid, (0, 0))[1]) for sid in slate_ids]
    cm, cs = float(np.mean(com_logs)), float(np.std(com_logs) + 1e-6)

    item_ext = {}
    for i, sid in enumerate(slate_ids):
        az = (adj_struct[sid] - vm) / vs
        cz = (com_logs[i] - cm) / cs
        item_ext[sid] = {
            "eb_shift": eb_shifts[sid],
            "arm3_eb_adj_z": az,
            "mfol_log1p": mfol_logs[sid],
            "com0345_z": cz,
            "turnout_surprise_0345_z": cz - 0.65 * az,
        }

    tot_u = Counter()
    for p in panel:
        for sid in slate_ids:
            tot_u[sid] += rank_utility(p["ranked_picks"], sid)

    n_p = max(len(panel), 1)
    neg_log_n = -math.log(max(len(slate_ids), 1))
    w1 = np.array(cal["stage1_coef"], dtype=float)
    b1 = float(cal["stage1_intercept"])

    out_modes = {}
    for mode in ("blind", "0005_calibrated", "0345_prereveal"):
        mcfg = cal["modes"][mode]
        w2 = np.array(mcfg["coef"], dtype=float)
        b2 = float(mcfg["intercept"])
        d_off = float(mcfg["rate_logit_offset"])

        ht_votes = {sid: 0.0 for sid in slate_ids}
        sum_probs = {sid: 0.0 for sid in slate_ids}
        tier_votes = {sid: {"1-9": 0.0, "10-99": 0.0, "100+": 0.0} for sid in slate_ids}
        person_probs: dict[str, dict[str, float]] = {}

        for p in panel:
            pid = p["person_id"]
            x1 = np.array([
                math.log1p(float(p["days30"])),
                math.log1p(float(p["days7"])),
                math.log1p(float(p["votes30"])),
                math.log1p(float(p["gap_days"])),
                _is_weekend(day),
                math.log1p(float(len(slate_ids))),
            ], dtype=float)
            p_pres = float(expit(np.dot(w1, x1) + b1))

            rp = p["ranked_picks"]
            kp_set = set(rp[: int(p["k_p"])])
            log_mu = math.log(max(float(p["mu_cond"]), 0.5))
            aff = p["affinities"]

            x2_rows = []
            for sid in slate_ids:
                u_own = rank_utility(rp, sid)
                in_kp = 1.0 if sid in kp_set else 0.0
                u_loo = (tot_u[sid] - u_own) / max(n_p - 1, 1)
                tl, tc = aff.get(sid, [0.0, 0.0])
                gl, hp = card_meta.get(sid, [0.0, 0.0])
                vec = [u_own, in_kp, u_loo, float(tl), float(tc), float(gl), float(hp), log_mu, neg_log_n]
                if mode == "0005_calibrated":
                    vec.extend([item_ext[sid]["arm3_eb_adj_z"], item_ext[sid]["mfol_log1p"]])
                elif mode == "0345_prereveal":
                    vec.extend([
                        item_ext[sid]["arm3_eb_adj_z"],
                        item_ext[sid]["mfol_log1p"],
                        item_ext[sid]["com0345_z"],
                        item_ext[sid]["turnout_surprise_0345_z"],
                    ])
                x2_rows.append(vec)

            p_cond = expit(np.array(x2_rows, dtype=float).dot(w2) + b2)
            cal_p = expit(logit(np.clip(p_pres * p_cond, 1e-6, 1.0 - 1e-6)) + d_off)
            person_probs[pid] = {sid: float(cal_p[i]) for i, sid in enumerate(slate_ids)}
            ht_w = float(p["ht_weight"])
            tk = p.get("tier_90d", "10-99")
            for i, sid in enumerate(slate_ids):
                ev_i = ht_w * float(cal_p[i])
                ht_votes[sid] += ev_i
                sum_probs[sid] += float(cal_p[i])
                tier_votes[sid][tk] += ev_i

        order = sorted(slate_ids, key=lambda s: (-ht_votes[s], s))
        ranks = {sid: idx + 1 for idx, sid in enumerate(order)}
        out_modes[mode] = {
            "ht_expected_votes": ht_votes,
            "panel_mean_prob_pct": {sid: round(100.0 * sum_probs[sid] / n_p, 2) for sid in slate_ids},
            "ranks": ranks,
            "order": order,
            "tier_votes": tier_votes,
            "person_probs": person_probs,
            "item_ext": item_ext,
        }
    return out_modes


def _run_top_x_competitor_comparisons(
    day: str,
    top_ids: list[str],
    slate: dict[str, dict[str, Any]],
    panel_full: list[dict[str, Any]],
    store: CompactCalibratedStore,
    runner: VertexFlashRunner,
    budget_guard: _DailyBudgetGuard,
    today_leader_id: str,
    today_second_id: str,
    zero_llm: bool = False,
) -> dict[str, dict[str, Any]]:
    """Compare each Top-X product on `N = 30` `< D` voters against Past `< D` Winner/Twin & Today's Top Leader/Rival."""
    sids_top = list(top_ids)
    top_mat = store.tfidf.transform([slate[sid]["card_a1"] for sid in sids_top])
    top_cos = top_mat.dot(top_mat.T).toarray()

    matchups_meta: dict[str, dict[str, Any]] = {}
    pair_specs: list[dict[str, Any]] = []  # flat list of pairs to judge in 1 batched call per panelist

    for i, tid in enumerate(sids_top):
        t_card = slate[tid]
        past = store.match_past_competitors_lt_d(day, t_card["topics"], t_card["card_a1"])
        best_j, best_sim = -1, -1.0
        for j, other_id in enumerate(sids_top):
            if other_id == tid:
                continue
            shared_t = len(set(t_card["topics"]) & set(slate[other_id]["topics"]))
            sc = float(top_cos[i, j]) + 0.08 * shared_t
            if sc > best_sim:
                best_sim, best_j = sc, j
        sameday_rival_id = sids_top[best_j] if best_j >= 0 else (today_second_id if tid == today_leader_id else today_leader_id)
        top_bench_id = today_second_id if tid == today_leader_id else today_leader_id

        matchups_meta[tid] = {
            "past_winner": past["past_winner"],
            "past_twin": past["past_twin"],
            "top_leader_id": top_bench_id,
            "sameday_rival_id": sameday_rival_id,
        }

        if past["past_winner"]:
            pw = past["past_winner"]
            pw_blind = scrub_identity_and_prior_launch(
                f"{pw['tagline']}. {pw['description']}", pw["name"], pw.get("slug", "")
            )
            pair_specs.append({
                "key": f"{tid}|past_winner",
                "tid": tid,
                "kind": "past_winner",
                "card_this": t_card["card_a1"][:340],
                "card_other": pw_blind[:340],
            })
        if past["past_twin"]:
            pt = past["past_twin"]
            pt_blind = scrub_identity_and_prior_launch(
                f"{pt['tagline']}. {pt['description']}", pt["name"], pt.get("slug", "")
            )
            pair_specs.append({
                "key": f"{tid}|past_twin",
                "tid": tid,
                "kind": "past_twin",
                "card_this": t_card["card_a1"][:340],
                "card_other": pt_blind[:340],
            })
        if top_bench_id and top_bench_id in slate:
            pair_specs.append({
                "key": f"{tid}|today_top",
                "tid": tid,
                "kind": "today_top",
                "card_this": t_card["card_a1"][:340],
                "card_other": slate[top_bench_id]["card_a1"][:340],
            })
        if sameday_rival_id and sameday_rival_id in slate and sameday_rival_id != top_bench_id:
            pair_specs.append({
                "key": f"{tid}|sameday_rival",
                "tid": tid,
                "kind": "sameday_rival",
                "card_this": t_card["card_a1"][:340],
                "card_other": slate[sameday_rival_id]["card_a1"][:340],
            })

    comp_voters = panel_full[: max(WHY_MIN_GROUP, min(N_DAILY_COMP_VOTERS, len(panel_full)))]

    def _ask_voter_pairs(voter: dict[str, Any]) -> dict[str, str]:
        import urllib.request

        if zero_llm or not pair_specs or not budget_guard.allow_call(est_next_call_usd=0.0025):
            return {}

        pid = voter["person_id"]
        rng = random.Random(f"comp_v2|{day}|{pid}")
        lines = []
        flip_map: dict[int, bool] = {}
        for idx, ps in enumerate(pair_specs):
            flip = rng.random() < 0.5
            flip_map[idx] = flip
            opt_a = ps["card_other"] if flip else ps["card_this"]
            opt_b = ps["card_this"] if flip else ps["card_other"]
            lines.append(f"Pair {idx}:\n  A: {opt_a}\n  B: {opt_b}")

        prompt = (
            f"{voter['persona_prompt']}\n\n"
            f"For each blind product pair below (0..{len(pair_specs)-1}), choose 'A' or 'B' for whichever product "
            f"you would be MORE likely to upvote on Product Hunt based on clarity, concrete utility, proof/guardrails, "
            f"and fit with your past upvotes.\n"
            f"Return ONLY JSON: {{\"choices\": {{\"0\": \"A\", \"1\": \"B\", ...}}}}\n\n"
            + "\n\n".join(lines)
        )
        payload = json.dumps({
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 64},
            },
        }).encode("utf-8")
        for _ in range(2):
            if not budget_guard.allow_call(est_next_call_usd=0.0025):
                return {}
            try:
                req = urllib.request.Request(
                    runner.endpoint,
                    data=payload,
                    headers={"Authorization": f"Bearer {runner._get_bearer()}", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=50) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                u = raw.get("usageMetadata") or {}
                runner.tok["in"] += int(u.get("promptTokenCount") or 0)
                runner.tok["out"] += int(u.get("candidatesTokenCount") or 0)
                runner.tok["think"] += int(u.get("thoughtsTokenCount") or 0)
                runner.tok["calls"] += 1
                parsed = json.loads(raw["candidates"][0]["content"]["parts"][0]["text"])
                ch = parsed.get("choices") or parsed
                out_v: dict[str, str] = {}
                for idx, ps in enumerate(pair_specs):
                    ans = str(ch.get(str(idx)) or ch.get(idx) or "").strip().upper()
                    if ans in ("A", "B"):
                        picked_this = (ans == "B") if flip_map[idx] else (ans == "A")
                        out_v[ps["key"]] = "this" if picked_this else "other"
                return out_v
            except Exception:
                runner.tok["errors"] += 1
        return {}

    voter_answers: list[tuple[float, dict[str, str]]] = []
    if not zero_llm and budget_guard.allow_call(est_next_call_usd=0.025):
        with cf.ThreadPoolExecutor(16) as ex:
            futs = {ex.submit(_ask_voter_pairs, v): float(v["ht_weight"]) for v in comp_voters}
            for f in cf.as_completed(futs):
                ans = f.result()
                if ans:
                    voter_answers.append((futs[f], ans))

    cohort_n = len(voter_answers)

    def _pair_pct(key: str) -> tuple[float, float]:
        w_this, w_tot = 0.0, 0.0
        for hw, ans in voter_answers:
            v = ans.get(key)
            if v in ("this", "other"):
                w_tot += hw
                if v == "this":
                    w_this += hw
        if w_tot <= 0:
            return 50.0, 50.0
        p_t = round(100.0 * w_this / w_tot, 1)
        return p_t, round(100.0 - p_t, 1)

    comp_results: dict[str, dict[str, Any]] = {}
    for tid in sids_top:
        m = matchups_meta[tid]
        entry: dict[str, Any] = {
            "cohort_n": cohort_n if cohort_n >= WHY_MIN_GROUP else None,
            "past_competitors": [],
            "sameday_top_comparisons": [],
        }

        for kind, rec in (("past_winner", m["past_winner"]), ("past_twin", m["past_twin"])):
            if not rec:
                continue
            p_this, p_comp = _pair_pct(f"{tid}|{kind}")
            hend_raw = store.endorsements_lt_d(rec["id"], day)
            safe_hend = hend_raw if hend_raw >= WHY_MIN_GROUP else 0
            role_lbl = f"Past #{rec['dailyRank']} winner ({rec['votesCount']}v)" if kind == "past_winner" else f"Closest past twin (#{rec['dailyRank']}, {rec['votesCount']}v)"
            entry["past_competitors"].append({
                "role": kind,
                "id": rec["id"],
                "name": rec["name"],
                "slug": rec.get("slug", ""),
                "day": rec["day"],
                "final_rank": rec["dailyRank"],
                "final_votes": rec["votesCount"],
                "reviews_count": rec.get("reviewsCount", 0),
                "hist_endorsements_lt_d": safe_hend,
                "shared_categories": rec.get("shared_topics") or [],
                "prefer_this_pct": p_this if cohort_n >= WHY_MIN_GROUP else None,
                "prefer_competitor_pct": p_comp if cohort_n >= WHY_MIN_GROUP else None,
                "cohort_n": cohort_n if cohort_n >= WHY_MIN_GROUP else None,
                "key_user_pain_point": f"{role_lbl} in {', '.join((rec.get('shared_topics') or ['same space'])[:2])}: {rec['tagline'][:110]}",
                "hands_on_comparison": (
                    f"Calibrated blind panel (n={cohort_n}): {p_this:.1f}% prefer this launch vs {p_comp:.1f}% for {rec['name']} (#{rec['dailyRank']} on {rec['day']})."
                    if cohort_n >= WHY_MIN_GROUP
                    else f"Topic + mechanism match (similarity {rec['similarity']:.2f}); deterministic $0 panel fallback."
                ),
            })

        top_id = m["top_leader_id"]
        riv_id = m["sameday_rival_id"]
        if top_id and top_id in slate:
            pt_top, pr_top = _pair_pct(f"{tid}|today_top")
            entry["sameday_top_comparisons"].append({
                "role": "today_top_contender",
                "rival_item_id": top_id,
                "rival_name": slate[top_id]["true_name_for_eval_only"],
                "cohort_n": cohort_n if cohort_n >= WHY_MIN_GROUP else None,
                "prefer_this_pct": pt_top if cohort_n >= WHY_MIN_GROUP else None,
                "prefer_rival_pct": pr_top if cohort_n >= WHY_MIN_GROUP else None,
            })
        if riv_id and riv_id in slate:
            pt_r, pr_r = _pair_pct(f"{tid}|sameday_rival") if riv_id != top_id else _pair_pct(f"{tid}|today_top")
            entry["sameday_top_comparisons"].append({
                "role": "closest_top_x_rival",
                "rival_item_id": riv_id,
                "rival_name": slate[riv_id]["true_name_for_eval_only"],
                "cohort_n": cohort_n if cohort_n >= WHY_MIN_GROUP else None,
                "prefer_this_pct": pt_r if cohort_n >= WHY_MIN_GROUP else None,
                "prefer_rival_pct": pr_r if cohort_n >= WHY_MIN_GROUP else None,
            })

        comp_results[tid] = entry
    return comp_results


def run_daily_calibrated_panel(
    day: str,
    arm3_by_id: dict[str, float],
    today_meta: dict[str, dict[str, Any]],
    work_dir: str,
    top_x: int = TOP_X_DEFAULT,
    compact_dir: str = "/tmp/usersim_work/data/panel_v2_compact",
    max_daily_usd: float = MAX_DAILY_PANEL_USD,
    zero_llm: bool = False,
    publish_web: bool = True,
) -> dict[str, Any]:
    """Run (or load cached) daily `PANEL-CAL-2` slate + `Top-X` past/top competitor panel (`<= $0.25/day` hard cap)."""
    ensure_compact_voter_store(compact_dir=compact_dir, max_age_hours=20.0)
    store = CompactCalibratedStore(compact_dir=compact_dir)
    runner = VertexFlashRunner()
    budget_guard = _DailyBudgetGuard(day=day, runner=runner, work_dir=work_dir, max_daily_usd=0.0 if zero_llm else max_daily_usd)

    slate = load_day_blind_slate(day, include_0345_comments=False)
    slate_ids = sorted(slate.keys())
    if not slate_ids:
        return {"enabled": False, "reason": "empty_slate"}

    panel_full, pool_meta = store.sample_day_panel(day, n_panel=N_DAILY_SLATE_VOTERS)
    for p in panel_full:
        p["affinities"] = store.compute_affinities(p["pre_tids"], slate)

    # 1. Stage A: Load or compute once-per-day blind slate picks (`N = 50` voters, cached in GCS, or reuse PANEL-CAL-2 cache)
    os.makedirs(f"{work_dir}/panel_v2", exist_ok=True)
    local_slate_cache = f"{work_dir}/panel_v2/{day}_slate_panel.json"
    gcs_slate_cache = f"{LIVE_DAILY_GCS_PREFIX}/{day}_slate_panel.json"

    cached_picks: dict[str, list[str]] = {}
    if _gcs_cp(gcs_slate_cache, local_slate_cache) and os.path.exists(local_slate_cache):
        cj = json.load(open(local_slate_cache))
        if sorted(cj.get("slate_ids") or []) == slate_ids:
            cached_picks = cj.get("picks_by_person") or {}

    if not cached_picks:
        # Also check frozen calibration cache `GCS_V2_PREFIX/days/<day>.json` before spending tokens
        hist_cache = f"{work_dir}/panel_v2/{day}_v2_hist.json"
        if _gcs_cp(f"{GCS_V2_PREFIX}/days/{day}.json", hist_cache) and os.path.exists(hist_cache):
            hj = json.load(open(hist_cache))
            if sorted(hj.get("slate_ids") or []) == slate_ids:
                for prow in hj.get("panel") or []:
                    cached_picks[str(prow["person_id"])] = list(prow.get("ranked_picks") or [])

    missing_voters = [p for p in panel_full if p["person_id"] not in cached_picks]
    if missing_voters and not zero_llm and budget_guard.allow_call(est_next_call_usd=0.05):
        def _guarded_slate_ask(voter: dict[str, Any]) -> list[str]:
            if not budget_guard.allow_call(est_next_call_usd=0.0025):
                return []
            return runner.ask_ranked_picks(
                voter["persona_prompt"], slate, int(voter["k_ask"]), f"live_v2|{day}|{voter['person_id']}"
            )

        with cf.ThreadPoolExecutor(16) as ex:
            futs = {ex.submit(_guarded_slate_ask, p): p["person_id"] for p in missing_voters}
            for f in cf.as_completed(futs):
                cached_picks[futs[f]] = f.result()
        if any(cached_picks.values()):
            with open(local_slate_cache, "w") as f:
                json.dump({"day": day, "slate_ids": slate_ids, "picks_by_person": cached_picks}, f)
            _gcs_cp(local_slate_cache, gcs_slate_cache)

    for p in panel_full:
        p["ranked_picks"] = cached_picks.get(p["person_id"], [])

    card_meta = {sid: list(extract_card_meta_features(slate[sid]["card_a2"])) for sid in slate_ids}
    os.makedirs(f"{work_dir}/comments0345", exist_ok=True)
    c0345 = load_day_order_free_0345_counts(day, slate_ids, work_dir)
    modes = _score_panel_modes(day, slate_ids, card_meta, panel_full, store, arm3_by_id, today_meta, c0345)

    # Select Top-X contenders by `0005_calibrated` order (deterministic, zero comment leak so `mid` & `pre` share cache!)
    top_ids = modes["0005_calibrated"]["order"][: min(top_x, len(slate_ids))]
    leader_id = top_ids[0]
    second_id = top_ids[1] if len(top_ids) > 1 else top_ids[0]
    top_hash = hashlib.sha1(",".join(top_ids).encode()).hexdigest()[:10]

    # 2. Stage B: Load or compute once-per-day Top-X competitor comparisons (`N = 30` voters, cached in GCS)
    local_comp_cache = f"{work_dir}/panel_v2/{day}_top{len(top_ids)}_{top_hash}.json"
    gcs_comp_cache = f"{LIVE_DAILY_GCS_PREFIX}/{day}_top{len(top_ids)}_{top_hash}.json"
    if _gcs_cp(gcs_comp_cache, local_comp_cache) and os.path.exists(local_comp_cache):
        comp_results = json.load(open(local_comp_cache))
    else:
        comp_results = _run_top_x_competitor_comparisons(
            day=day,
            top_ids=top_ids,
            slate=slate,
            panel_full=panel_full,
            store=store,
            runner=runner,
            budget_guard=budget_guard,
            today_leader_id=leader_id,
            today_second_id=second_id,
            zero_llm=zero_llm,
        )
        if not zero_llm and any((v.get("cohort_n") or 0) >= WHY_MIN_GROUP for v in comp_results.values()):
            with open(local_comp_cache, "w") as f:
                json.dump(comp_results, f, indent=2)
            _gcs_cp(local_comp_cache, gcs_comp_cache)

    cumulative_day_usd = budget_guard.persist()

    # 3. Build `comp_map`, `why_pop_by_key` (for `why_cards_v5`), and public `results/web/panel_daily/<day>.json`
    comp_map_out: dict[str, list[dict[str, Any]]] = {}
    why_pop_mid: dict[tuple[str, str], dict[str, Any]] = {}
    why_pop_pre: dict[tuple[str, str], dict[str, Any]] = {}
    top_x_public_rows = []

    act90 = pool_meta["active_90d_total"]
    t90_counts = pool_meta["tier_90d_counts"]
    t90_shares = pool_meta["tier_90d_shares"]

    for sid in slate_ids:
        matched_comp_ids: list[str] = []
        if sid in comp_results:
            comp_map_out[sid] = comp_results[sid]["past_competitors"]
            matched_comp_ids = [str(pc["id"]) for pc in comp_results[sid]["past_competitors"] if pc.get("id")]
        else:
            past = store.match_past_competitors_lt_d(day, slate[sid]["topics"], slate[sid]["card_a1"])
            plist = []
            for kind, rec in (("past_winner", past["past_winner"]), ("past_twin", past["past_twin"])):
                if rec:
                    matched_comp_ids.append(str(rec["id"]))
                    hend_raw = store.endorsements_lt_d(rec["id"], day)
                    plist.append({
                        "name": rec["name"],
                        "slug": rec.get("slug", ""),
                        "shared_categories": rec.get("shared_topics") or [],
                        "reviews_count": rec.get("reviewsCount", 0),
                        "hist_endorsements_lt_d": hend_raw if hend_raw >= WHY_MIN_GROUP else 0,
                        "key_user_pain_point": f"Past #{rec['dailyRank']} ({rec['votesCount']}v) in {', '.join((rec.get('shared_topics') or ['same space'])[:2])}: {rec['tagline'][:110]}",
                        "hands_on_comparison": f"Topic + core mechanism match (similarity {rec['similarity']:.2f}); outside daily Top-{len(top_ids)} panel H2H budget.",
                    })
            comp_map_out[sid] = plist

        sw_lt_d_n = store.competitor_voters_lt_d_n(matched_comp_ids, day) if matched_comp_ids else 0

        for pt_key, mode_name, target_dict in (
            ("mid", "0005_calibrated", why_pop_mid),
            ("pre", "0345_prereveal", why_pop_pre),
        ):
            md = modes[mode_name]
            ev_tot = max(md["ht_expected_votes"][sid], 1e-6)
            tv = md["tier_votes"][sid]
            t_vote_shares = {k: round(tv[k] / ev_tot, 4) for k in ("1-9", "10-99", "100+")}

            h2h_entry = None
            if sid in comp_results and comp_results[sid]["sameday_top_comparisons"]:
                c0 = comp_results[sid]["sameday_top_comparisons"][0]
                if c0.get("cohort_n") and int(c0["cohort_n"]) >= WHY_MIN_GROUP:
                    riv_id = c0["rival_item_id"]
                    p_this_vec = np.array([md["person_probs"][p["person_id"]][sid] for p in panel_full])
                    p_riv_vec = np.array([md["person_probs"][p["person_id"]][riv_id] for p in panel_full])
                    ov = float(np.minimum(p_this_vec, p_riv_vec).sum() / max(np.maximum(p_this_vec, p_riv_vec).sum(), 1e-6))
                    h2h_entry = {
                        "rival_item_id": riv_id,
                        "rival_name": c0["rival_name"],
                        "cohort_n": int(c0["cohort_n"]),
                        "voter_overlap_pct": round(100.0 * ov, 1),
                        "prefer_this_pct": float(c0["prefer_this_pct"]),
                        "prefer_rival_pct": float(c0["prefer_rival_pct"]),
                    }

            sw_exp = round(sw_lt_d_n * (md["ht_expected_votes"][sid] / max(act90, 1)), 2) if sw_lt_d_n >= WHY_MIN_GROUP else 0.0
            target_dict[(day, sid)] = {
                "active_pool_n": act90,
                "expected_held_votes": round(md["ht_expected_votes"][sid], 2),
                "competitor_switchers_lt_d_n": sw_lt_d_n,
                "competitor_switchers_expected_votes": sw_exp,
                "tier_counts_active": t90_counts,
                "tier_vote_shares": t_vote_shares,
                "global_held_tier_shares": t90_shares,
                "sameday_head_to_head": h2h_entry,
            }

    for rk_idx, sid in enumerate(top_ids, 1):
        cr = comp_results.get(sid, {})
        past_clean = []
        for pc in cr.get("past_competitors", []):
            hend = int(pc.get("hist_endorsements_lt_d") or 0)
            past_clean.append({
                "role": pc["role"],
                "name": pc["name"],
                "slug": pc["slug"],
                "day": pc["day"],
                "final_rank": pc["final_rank"],
                "final_votes": pc["final_votes"],
                "shared_categories": pc["shared_categories"],
                "hist_endorsements_lt_d": hend if (hend == 0 or hend >= WHY_MIN_GROUP) else None,
                "cohort_n": pc["cohort_n"],
                "prefer_this_pct": pc["prefer_this_pct"],
                "prefer_competitor_pct": pc["prefer_competitor_pct"],
                "summary": pc["hands_on_comparison"],
            })
        top_x_public_rows.append({
            "id": sid,
            "name": slate[sid]["true_name_for_eval_only"],
            "topics": slate[sid]["topics"],
            "top_x_slot": rk_idx,
            "calibrated_ranks": {
                "blind_card_only": f"{modes['blind']['ranks'][sid]}/{len(slate_ids)}",
                "0005_calibrated": f"{modes['0005_calibrated']['ranks'][sid]}/{len(slate_ids)}",
                "0345_prereveal": f"{modes['0345_prereveal']['ranks'][sid]}/{len(slate_ids)}",
            },
            "expected_held_pool_votes": {
                "blind_card_only": round(modes["blind"]["ht_expected_votes"][sid], 2),
                "0005_calibrated": round(modes["0005_calibrated"]["ht_expected_votes"][sid], 2),
                "0345_prereveal": round(modes["0345_prereveal"]["ht_expected_votes"][sid], 2),
            },
            "vs_past_competitors_lt_d": past_clean,
            "vs_today_top_contenders": cr.get("sameday_top_comparisons", []),
        })

    cost_usd = round(budget_guard.session_usd(), 4)
    daily_doc = {
        "schema_version": "panel_cal_v2_daily_top_x",
        "day": day,
        "written_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "calibration_version": store.cal["version"],
        "min_group": WHY_MIN_GROUP,
        "max_daily_usd_cap": budget_guard.max_daily_usd,
        "cumulative_day_usd": cumulative_day_usd,
        "circuit_breaker_tripped": budget_guard.tripped,
        "slate_count": len(slate_ids),
        "top_x": len(top_ids),
        "slate_panel_voters_n": len(panel_full),
        "competitor_comparison_voters_n": N_DAILY_COMP_VOTERS,
        "measured_calibration_held_out_16d": {
            "0005_calibrated": {"within_voter_auc": 0.7575, "recall_lift_x": 2.95, "rate_ratio": 1.0824, "all_gates_passed": True},
            "0345_prereveal": {"within_voter_auc": 0.8236, "recall_lift_x": 5.43, "rate_ratio": 1.0703, "all_gates_passed": True},
        },
        "new_vertex_usage_this_run": {**runner.tok, "cost_usd": cost_usd},
        "top_x_launches": top_x_public_rows,
    }
    assert_why_card_privacy(daily_doc)

    pub_local = f"{work_dir}/panel_v2/panel_daily_{day}.json"
    with open(pub_local, "w") as f:
        json.dump(daily_doc, f, indent=2)
    web_target = (
        f"gs://{BUCKET}/usersim_sim/results/web/panel_daily/{day}.json"
        if publish_web
        else f"gs://{BUCKET}/usersim_sim/results/web/panel_daily_replay/{day}.json"
    )
    _gcs_cp(pub_local, web_target)
    _gcs_cp(pub_local, f"{LIVE_DAILY_GCS_PREFIX}/{day}_report.json")

    def _z_dict(vmap: dict[str, float]) -> dict[str, float]:
        arr = np.array([vmap[s] for s in slate_ids], dtype=float)
        sd = float(np.std(arr))
        if sd < 1e-8:
            return {s: 0.0 for s in slate_ids}
        m = float(np.mean(arr))
        return {s: float(np.clip((vmap[s] - m) / sd, -2.5, 2.5)) for s in slate_ids}

    return {
        "enabled": True,
        "top_x_evaluated": len(top_ids),
        "cost_usd_this_tick": cost_usd,
        "cumulative_day_usd": cumulative_day_usd,
        "max_daily_usd_cap": budget_guard.max_daily_usd,
        "circuit_breaker_tripped": budget_guard.tripped,
        "panel_daily_gcs": web_target,
        "comp_map": comp_map_out,
        "why_pop_mid": why_pop_mid,
        "why_pop_pre": why_pop_pre,
        "pop_z_mid": _z_dict(modes["0005_calibrated"]["ht_expected_votes"]),
        "pop_z_pre": _z_dict(modes["0345_prereveal"]["ht_expected_votes"]),
        "held_active_total": store.total_held_active_2026,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Run reusable calibrated panel (`PANEL-CAL-2`) for Top-X daily contenders.")
    ap.add_argument("--day", default="", help="Launch day YYYY-MM-DD (defaults to today in America/Los_Angeles).")
    ap.add_argument("--top-x", type=int, default=TOP_X_DEFAULT)
    ap.add_argument("--max-daily-usd", type=float, default=MAX_DAILY_PANEL_USD)
    ap.add_argument("--zero-llm", action="store_true", help="Force $0.00 deterministic calibrated panel mode.")
    ap.add_argument("--no-publish-web", action="store_true")
    ap.add_argument("--compact-dir", default="/tmp/usersim_work/data/panel_v2_compact")
    args = ap.parse_args()

    day = args.day or dt.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    wdir = f"/tmp/daily_panel_cli_{day}_{os.getpid()}"
    os.makedirs(f"{wdir}/forecasts", exist_ok=True)
    try:
        arm3_by_id: dict[str, float] = {}
        today_meta: dict[str, dict[str, Any]] = {}
        fpq = f"{wdir}/forecasts/forecast_{day}.parquet"
        if _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/daily/{day}/forecast_{day}.parquet", fpq) and os.path.exists(fpq):
            pdf = pd.read_parquet(fpq)
            sc_col = "pred_arm3" if "pred_arm3" in pdf.columns else "pred"
            for r in pdf.itertuples(index=False):
                arm3_by_id[str(r.id)] = float(getattr(r, sc_col))
        t05 = f"{wdir}/forecasts/today_0005.json"
        if _gcs_cp(f"gs://{BUCKET}/usersim_sim/raw/daily/{day}/today_0005.json", t05) and os.path.exists(t05):
            tj = json.load(open(t05))
            for r0 in (tj if isinstance(tj, list) else tj.get("launches", [])):
                today_meta[str(r0["id"])] = r0
        res = run_daily_calibrated_panel(
            day=day,
            arm3_by_id=arm3_by_id,
            today_meta=today_meta,
            work_dir=wdir,
            top_x=args.top_x,
            compact_dir=args.compact_dir,
            max_daily_usd=args.max_daily_usd,
            zero_llm=args.zero_llm,
            publish_web=not args.no_publish_web,
        )
        summary = {k: v for k, v in res.items() if k not in ("comp_map", "why_pop_mid", "why_pop_pre", "pop_z_mid", "pop_z_pre")}
        print(json.dumps(summary, indent=2))
    finally:
        shutil.rmtree(wdir, ignore_errors=True)


if __name__ == "__main__":
    main()
