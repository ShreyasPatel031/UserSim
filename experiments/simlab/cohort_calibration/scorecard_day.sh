#!/bin/bash
# Daily cohort scorecard for PT day D (live day L of the 7-day revert rule). Runs from experiments/simlab.
#   bash cohort_calibration/scorecard_day.sh D L SP
set -u; D=$1; L=$2; SP=$3; B=gs://usersim-bakeoff-347838016394/usersim_sim; cd "$(dirname "$0")/.."
gsutil -q cp "$B/results/calibration/forward_says/forward_says_$D.v*.json" reports/forward_sim/ || { echo "MISSING forward_says $D"; exit 2; }
gsutil -q cp $B/raw/population/store_v3/persons.parquet $B/raw/population/store_v3/events.parquet $SP/store_live/
DAYS=$(python3 -c "import pandas as pd;print(' '.join(str(d.date()) for d in pd.date_range('2026-11-17','$D')))")
(cd cohort_calibration && HF_HUB_OFFLINE=1 timeout 2400 python3 who_daily.py $SP/store_live results/who_daily_nov17_$(date -d $D +%d).json 20 $DAYS > $SP/who_$D.log 2>&1) &
WP=$!
mkdir -p $SP/cal_$D cohort_calibration/results/$D && gsutil -q cp $B/results/calibration/$D/truth.json $SP/cal_$D/ && \
  HF_HUB_OFFLINE=1 timeout 1800 python3 cohort_calibration/sentiment_day.py $D $SP $SP/cal_$D/truth.json cohort_calibration/results/$D/sentiment.json > /dev/null 2>&1 || echo "WARN sentiment $D"
HF_HUB_OFFLINE=1 timeout 2400 python3 cohort_calibration/agents_what.py $D $SP cohort_calibration/results/$D/agents_what.json 2>&1 | grep AGENTS | cut -c1-300
for x in backer_pred_stack_v2:forward_stack_v2 backer_pred_stack:forward_stack_1b; do STACK_LISTS=${x%%:*} STACK_SCORE_NAME=${x##*:} timeout 1800 python3 stack/stack_score.py $SP/store_live 2026-11-27 $D > /dev/null 2>&1; done
wait $WP
for f in product_use/outputs.json product_use/score.json; do (gsutil cat $B/results/calibration/$D/$f 2>/dev/null || echo '{}') > $SP/sc_$(basename $f); done
for f in forward_stack_v2 forward_stack_1b; do gsutil cat $B/results/calibration/stack_fwd/$f.json > $SP/sc_$f.json; done
python3 - "$D" "$L" "$SP" <<'P'
import json, sys, datetime as dt
D, L, SP = sys.argv[1], int(sys.argv[2]), sys.argv[3]; os_d = dt.date.fromisoformat(D)
prevd = str(os_d - dt.timedelta(days=1)); r = lambda p: json.load(open(p))
WHO = r(f"cohort_calibration/results/who_daily_nov17_{os_d.day:02d}.json"); F = r(f"reports/forward_sim/forward_says_{D}.v1.json")
A = r(f"cohort_calibration/results/{D}/agents_what.json"); import os; sp = f"cohort_calibration/results/{D}/sentiment.json"
S = r(sp) if os.path.exists(sp) else {"status": "unavailable (sentiment inputs bt1/ and sent_labels.json were lost with the old scratchpad)"}
O, PS = r(f"{SP}/sc_outputs.json"), r(f"{SP}/sc_score.json"); S2, S1 = r(f"{SP}/sc_forward_stack_v2.json"), r(f"{SP}/sc_forward_stack_1b.json")
k = F.get; m = k("merged minus persona-only (paired)"); pb = k("merged (with launch block) minus merged no-block shadow (paired; POINT-1)")
prev = r(f"cohort_calibration/results/{prevd}/cohort_scorecard.v1.json")["7-day revert rule"]["merged minus persona-only"]
prev[f"day {L} ({D})"] = {x: m[x] for x in ("recall", "precision", "complaint_recall")}
bl = lambda s: {kk: s.get(kk) for kk in ("launches", "scored_days", "observed_backers", "recall_at_N", "stack_minus_backer_v2", "rule5", "days")}
sc = {"scorecard": "cohort", "day": D, "version": "v1", "written_at": dt.date.today().isoformat(),
      "WHO": {"pooled": {"launches": WHO["launches_scored"], "JSD base (published)": WHO["JSD base (shadow)"], "JSD P3 (shadow)": WHO["JSD P3 (published)"], "P3 minus base": WHO["P3 minus base (paired)"]}, "coverage": WHO["coverage"]},
      "WHAT": {"themes": {"launches": k("launches_scored (>= 5 non-team comments)"), "merged recall": k("recall [95% launch bootstrap]"), "merged precision": k("precision"), "merged complaint recall": k("complaint_recall"),
                          "plain recall": k("plain_recall"), "plain precision": k("plain_precision"), "plain complaint recall": k("plain_complaint_recall")},
               "persona-only shadow": k("shadow persona-only (launches with a person-built panel)"), "merged minus persona-only (paired)": m,
               "merged with launch block minus no-block shadow (paired; POINT-1)": pb, "sentiment (reactions only)": S},
      "agents (Stage B)": {"comments vs real comment themes": A["summary"]},
      "backer lines (PREREG 15a/15b, forward)": {"STACK-v2 (published from Nov 28) vs live BACKER-v2": bl(S2), "STACK-1b (shadow) vs live BACKER-v2": bl(S1)},
      "PRODUCT-USE-1": {kk: O.get(kk) for kk in ("clean_session_rate", "clean_session_rate_launch", "n_sessions_excluded_access", "model_usd_measured_total")} | {"score (not reported until 7 scored days)": {"residual": PS.get("residual"), "reaction": PS.get("reaction")}},
      "7-day revert rule": {"scored live days": L, "merged minus persona-only": prev}}
json.dump(sc, open(f"cohort_calibration/results/{D}/cohort_scorecard.v1.json", "w"), indent=1)
open("cohort_calibration/results/history.jsonl", "a").write(json.dumps({"version": "v1", "day": D, "file": f"{D}/cohort_scorecard.v1.json", "live_day": L, "themes_recall": k("recall [95% launch bootstrap]")[0],
   "merged_minus_persona_recall": m["recall"][0], "merged_minus_persona_complaint_recall": m["complaint_recall"][0], "block_minus_noblock_recall": pb["recall"][0],
   "sentiment_rx_minus_base": S.get("reactions minus base [mean, launch-boot 95%]"), "pu1_clean": O.get("clean_session_rate"), "stack1b_minus_v2": S1.get("stack_minus_backer_v2"), "stack_v2_minus_v2": S2.get("stack_minus_backer_v2"), "who_p3_minus_base": WHO["P3 minus base (paired)"]}) + "\n")
print("SUMMARY", json.dumps({"n": k("launches_scored (>= 5 non-team comments)"), "merged": [k("recall [95% launch bootstrap]"), k("precision"), k("complaint_recall")], "plain": [k("plain_recall"), k("plain_precision"), k("plain_complaint_recall")],
   "m": m, "pb": pb, "sent": S.get("reactions minus base [mean, launch-boot 95%]"), "who": [WHO["launches_scored"], WHO["P3 minus base (paired)"]], "agents": A["summary"],
   "stack_v2": bl(S2), "stack_1b": {kk: S1.get(kk) for kk in ("launches", "scored_days", "recall_at_N", "stack_minus_backer_v2", "rule5")}, "pu": {kk: O.get(kk) for kk in ("clean_session_rate", "clean_session_rate_launch", "n_sessions_excluded_access", "model_usd_measured_total")}}))
P
gsutil -q cp cohort_calibration/results/$D/cohort_scorecard.v1.json $B/results/calibration/$D/ && gsutil -q cp cohort_calibration/results/history.jsonl $B/results/calibration/cohort_history.jsonl && echo UPLOADED
