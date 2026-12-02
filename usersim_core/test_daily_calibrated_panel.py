"""Unit tests for `usersim_core/daily_calibrated_panel.py` (budget guard, <D competitor matching, privacy, isolation)."""
from __future__ import annotations

import json
import pytest

from usersim_core.daily_calibrated_panel import (
    CompactCalibratedStore,
    _DailyBudgetGuard,
    _score_panel_modes,
)
from usersim_core.why_cards_v5 import WHY_MIN_GROUP, assert_why_card_privacy


class _DummyRunner:
    def __init__(self, endpoint: str = "https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/us-central1/publishers/google/models/gemini-2.5-flash:generateContent"):
        self.endpoint = endpoint
        self.tok = {"in": 0, "out": 0, "think": 0, "calls": 0, "errors": 0}


def test_budget_guard_enforces_single_region_flash_and_hard_cap(tmp_path, monkeypatch):
    import usersim_core.daily_calibrated_panel as dcp

    monkeypatch.setattr(dcp, "_gcs_cp", lambda src, dst, quiet=True: False)

    # Reject multi-region or Haiku endpoints
    with pytest.raises(AssertionError):
        _DailyBudgetGuard("2026-12-02", _DummyRunner("https://europe-west4-aiplatform.googleapis.com/v1/gemini-2.5-flash"), str(tmp_path))
    with pytest.raises(AssertionError):
        _DailyBudgetGuard("2026-12-02", _DummyRunner("https://us-central1-aiplatform.googleapis.com/v1/claude-haiku-4-5"), str(tmp_path))

    runner = _DummyRunner()
    guard = _DailyBudgetGuard("2026-12-02", runner, str(tmp_path), max_daily_usd=0.25)
    assert guard.allow_call(0.01) is True
    assert guard.tripped is False

    # Simulate $0.245 spent (`in=500_000` -> $0.15 + `out=38_000` -> $0.095 = $0.245)
    runner.tok["in"] = 500_000
    runner.tok["out"] = 38_000
    assert abs(guard.session_usd() - 0.245) < 1e-6
    assert guard.allow_call(0.01) is False
    assert guard.tripped is True

    # Zero-LLM mode blocks all calls immediately
    zero_guard = _DailyBudgetGuard("2026-12-02", _DummyRunner(), str(tmp_path), max_daily_usd=0.0)
    assert zero_guard.allow_call(0.0001) is False
    assert zero_guard.tripped is True


def test_past_competitor_matching_prevents_buzzword_mismatch_and_future_leak(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    cal = {
        "version": "panel_cal_v2_test",
        "stage1_coef": [0.1, 0.1, 0.1, -0.1, -0.1, -0.05],
        "stage1_intercept": -1.5,
        "modes": {
            "blind": {"coef": [0.5] + [0.0] * 8, "intercept": -2.0, "rate_logit_offset": 0.0},
            "0005_calibrated": {"coef": [0.5] + [0.0] * 10, "intercept": -2.0, "rate_logit_offset": 0.0},
            "0345_prereveal": {"coef": [0.5] + [0.0] * 12, "intercept": -2.0, "rate_logit_offset": 0.0},
        },
    }
    catalog = {
        "openmarket": {
            "id": "openmarket",
            "day": "2026-09-10",
            "name": "OpenMarket",
            "slug": "openmarket",
            "tagline": "Let AI agents negotiate e-commerce shopping deals for consumer electronics",
            "description": "AI agents compare retail product specs and shopping prices across merchants.",
            "topics": ["Artificial Intelligence", "E-Commerce"],
            "dailyRank": 4,
            "votesCount": 285,
            "reviewsCount": 12,
        },
        "fere2": {
            "id": "fere2",
            "day": "2026-11-30",
            "name": "Fere AI 2.0",
            "slug": "fere-ai-2-0",
            "tagline": "Autonomous AI market research and trading strategy execution agents",
            "description": "Backtest market theses, paper trade crypto and equities, and execute with risk guardrails.",
            "topics": ["Artificial Intelligence", "Fintech", "Investing"],
            "dailyRank": 1,
            "votesCount": 318,
            "reviewsCount": 24,
        },
        "mobius": {
            "id": "mobius",
            "day": "2026-05-14",
            "name": "Mobius",
            "slug": "mobius",
            "tagline": "Describe plain-English trading ideas, backtest stocks and prediction markets",
            "description": "Turn market hypotheses and political odds into automated backtested trading strategies.",
            "topics": ["Artificial Intelligence", "Fintech", "Investing"],
            "dailyRank": 16,
            "votesCount": 87,
            "reviewsCount": 5,
        },
        "future_trade": {
            "id": "future_trade",
            "day": "2026-12-05",
            "name": "FutureTrade",
            "slug": "futuretrade",
            "tagline": "Describe a market idea, backtest it, let AI agents trade stocks and options",
            "description": "Identical text on a future day that must never leak into < D competitors.",
            "topics": ["Artificial Intelligence", "Fintech", "Investing"],
            "dailyRank": 1,
            "votesCount": 500,
            "reviewsCount": 30,
        },
        "fill1": {
            "id": "fill1",
            "day": "2026-08-01",
            "name": "Fill1",
            "slug": "fill1",
            "tagline": "AI agents backtest trading strategies for stocks and market ideas",
            "description": "Market strategy backtest engine with trading execution.",
            "topics": ["Developer Tools"],
            "dailyRank": 20,
            "votesCount": 40,
            "reviewsCount": 0,
        },
    }
    (tmp_path / "calibration_v2.json").write_text(json.dumps(cal))
    (tmp_path / "catalog_2026.json").write_text(json.dumps(catalog))
    pq.write_table(pa.table({"person_id": ["p_111111111111"], "headline": ["quant builder"]}), tmp_path / "persons_compact.parquet")
    pq.write_table(
        pa.table({
            "person_id": ["p_111111111111"],
            "target_id": ["fere2"],
            "ld": ["2026-11-30"],
            "first_seen_at": ["2026-11-30T12:00:00Z"],
        }),
        tmp_path / "events_2026_compact.parquet",
    )

    store = CompactCalibratedStore(str(tmp_path))
    matched = store.match_past_competitors_lt_d(
        day="2026-12-01",
        item_topics=["Artificial Intelligence", "Fintech", "Investing"],
        item_blind_text="Describe a market idea, backtest it, let AI agents trade stocks, options, and prediction markets.",
    )
    assert matched["past_winner"] is not None
    assert matched["past_winner"]["id"] == "fere2"
    assert matched["past_twin"] is not None
    assert matched["past_twin"]["id"] == "mobius"

    # Strict < D check: evaluating on 2026-11-30 must NOT match fere2 (same day) or future_trade (> D)
    matched_nov30 = store.match_past_competitors_lt_d(
        day="2026-11-30",
        item_topics=["Artificial Intelligence", "Fintech", "Investing"],
        item_blind_text="Describe a market idea, backtest it, let AI agents trade stocks and market strategies.",
    )
    assert matched_nov30["past_winner"] is None
    assert matched_nov30["past_twin"] is not None
    assert matched_nov30["past_twin"]["id"] == "mobius"

    # Verify _score_panel_modes comment isolation == 0.0 and permutation invariance == 0.0
    panel = [{
        "person_id": "p_111111111111",
        "days30": 10,
        "days7": 3,
        "votes30": 20,
        "gap_days": 2,
        "mu_cond": 2.0,
        "k_p": 2,
        "ht_weight": 10.0,
        "tier_90d": "10-99",
        "ranked_picks": ["a", "b"],
        "affinities": {"a": [0.2, 0.3], "b": [-0.1, 0.1]},
    }]
    card_meta = {"a": [1.0, 1.0], "b": [0.0, 1.0]}
    arm3 = {"a": 5.1, "b": 4.7}
    tmeta = {"a": {"user": {"id": "h1", "followersCount": 500}, "makers": [{"followersCount": 200}]}, "b": {}}

    m_with_comm = _score_panel_modes("2026-12-01", ["a", "b"], card_meta, panel, store, arm3, tmeta, {"a": (18, 9), "b": (0, 0)})
    m_zero_comm = _score_panel_modes("2026-12-01", ["b", "a"], card_meta, panel, store, arm3, tmeta, {})
    for sid in ("a", "b"):
        assert abs(m_with_comm["0005_calibrated"]["ht_expected_votes"][sid] - m_zero_comm["0005_calibrated"]["ht_expected_votes"][sid]) == 0.0


def test_panel_daily_doc_privacy_floor():
    clean_doc = {
        "schema_version": "panel_cal_v2_daily_top_x",
        "min_group": WHY_MIN_GROUP,
        "top_x_launches": [
            {
                "id": "1",
                "name": "Alpha",
                "vs_past_competitors_lt_d": [{"name": "Beta", "cohort_n": 30, "hist_endorsements_lt_d": None}],
                "vs_today_top_contenders": [{"rival_name": "Gamma", "cohort_n": 30}],
            }
        ],
    }
    assert_why_card_privacy(clean_doc)

    leaky_doc = json.loads(json.dumps(clean_doc))
    leaky_doc["top_x_launches"][0]["vs_today_top_contenders"][0]["cohort_n"] = 12
    with pytest.raises(AssertionError):
        assert_why_card_privacy(leaky_doc)
