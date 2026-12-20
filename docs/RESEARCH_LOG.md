# Research log

Model switches, direction reviews and agenda changes, newest last.

- 2026-11-01: Orchestrator / PH agent split. PH ops + research agent created (session_01WkCrUNGGrvzNTXL69TVZ2w). Daily scheduled task moved to it. X go/no-go sample (400 pairs) sent to Grok Bot.
- 2026-11-01: User decisions: Grok Bot data budget $50/month; two domains only (PH, HN); Fable direction review every few hours (ad hoc), not weekly; Claude capacity at orchestrator discretion (decided: parallel experiment sessions where independent, plus the Fable reviews).
- 2026-11-01: HN agent status. Daily top 30 found 80.2% at 21:00 UTC, 86.0% end of day. Per-post AUC 0.796 at posting, 0.956 at 1 h. Vector twins 0.583, LLM twins 0.540 vs popularity 0.808. Cross-domain: content twins are weak on both PH and HN; popularity and ties dominate. Next on HN: tie strength (submitter's past commenters/repliers x presence at posting hour). Blocker: Grok Bot favorites re-fetch (pages 2-10 duplicated page 1 for 795 people).
- 2026-11-01 18:31 UTC: GCS mailbox set up (mailbox/to_grokbot, from_grokbot); hourly check scheduled in the orchestrator. First requests: PH agent gcloud sign-in (now), standing asks (today). mailbox checked 18:31.
- 2026-11-01 18:40 UTC: PH agent signed in (user approved in its session). Found: upvote pages 403 on all routes since Oct 30, people step reported ok with 0 upvotes; warehouse upvotes end Oct 29. Filed to Grok Bot (now). PH agent will make the step fail loudly and measure tie-strength loss with upvotes hidden 3/7/14 days.
- 2026-11-01 18:40 UTC: Direction review (Fable). Proposed: stop tuning daily top 3 for +-2; run the X test; add person-level and qualitative measures as supporting metrics. User (18:50): north stars stay exactly 90% top 3/5/10 and 80% top-30; no ceiling or limiting statements, ever; find the way (new data, new architectures).
- 2026-11-01 18:45 UTC: mailbox checked. Grok Bot replied: HN favorites re-fetch in progress on grokbot-favs-p2 (partial files in hn_jobs/cache/feeder/favs/, VERIFY_p2.md when done); VISION.md delivered and committed as docs/VISION.md. RESEARCH_PROGRAM.md realigned to VISION: north stars as agreed with the user; simulation-quality metrics (person level, qualitative, transfer) added as the research core; benchmark-first and trained-model proposal added.
- 2026-11-01 18:52 UTC: Program corrected to the user's two north stars; stance section added (no limiting statements). Person-level and qualitative metrics kept as supporting measures only.
- 2026-11-01 18:58 UTC: mailbox checked. Grok Bot: Data Feeder (its data teammate) checks the mailbox every 30 min. Leaderboard Nov 1 read ETA 19:30 UTC, then daily 00:20/23:50 PT; X follow checks (400 pairs) human-paced, ETA Nov 3; pipeline stop-check and Fable switches stay with Grok Bot; HN favorites on grokbot-favs-p2. Upvote pages: signed-in browser loads them normally; Apify spend passed to the user. Sign-in request closed (done).
- 2026-11-02 ~01:00 UTC: Direction review (Fable, in the PH agent session, at Shreyas's request): docs/reviews/2026-11-02_direction_review_ph.md. Reading: pool's real votes rank launches at ~91%, simulated at ~48%, and a better person model doesn't close it, consistent with a shared launch-level shock (makers' launch-day outreach) that no pre-launch input sees; daily top 3 (±2.6 on 116 days) can't detect single-input effects, so development metrics are person top-3 hit, pool Spearman and winner-of-3 by month; competitor grounding was tested where the line-up already masks it. Directions: (A) launch-day forecast with the simulation as the model of who hasn't voted yet; (B) pre-launch proxies for the shock (X, turnout as a launch-level input, promotion); (C) competitor grounding at person/pool level with PH Similar Products, and a T−7 forecast test. Experiments: E0 error decomposition + shock oracle, E1 launch-day backtest from comment trajectories, E2 PH-list competitor grounding, E3 T−7 design, E4 X go/no-go. Stop: panel reweighting, more tie extensions, competitor gaps as launch inputs.
- 2026-11-02 ~15:30 UTC: Direction review 2 (Fable, PH ops session, at Shreyas's request): `docs/reviews/2026-11-02_direction_review_ph_honest.md`. Honest baseline 64.4 / 70.4 / 76.9. Critique: model refits after E0 were predictably null; the leak audit came last, so the shock predictor's 0.50 rested on leaky groups; X as fetched was a weak proxy for outreach; gate candidates on within-day residual Spearman, report daily top-k second. Directions: A. the team's full PH launch history (API, backtestable); B. the team's audience as of day−1 (honest fol_, at-launch counts; accruing from Nov 3); C. dated user-base counts (GitHub stars at launch). Experiment zero first.
- 2026-11-02 ~16:20 UTC: Experiment zero done (PH ops, exp-1). Shock predictability from honest pre-launch inputs: within-day Spearman **0.395** vs 0.504 leaky, −0.109 (−0.142 to −0.078), lower in 5/5 months. hist_ and turnout gain weight once the leaky groups go. A1 needs the PH API (token only on usersim-pipeline); history request filed to Grok Bot. C1 waits for Data Feeder's raw/github_stargazers/ (expected 3:30–4:30 PM ET).

- 2026-11-03 — C2 domain Wayback (captures 90d/365d before launch, domain age; 65% coverage): gate fails (|rho| ≤ 0.015), daily top 3 −0.9 (−1.9 to 0.0) vs honest live set 62.7. Null; dropped. Details in simlab/reports/overnight_1030.md.

- 2026-11-16 ~03:50-04:25 UTC (Nov 15 19:50-20:25 PT): PH ops deploys of every rehearsed fix on DEPLOY_ORDER_20261114, under Shreyas's standing rule (orchestrator 03:39Z: deploy before 23:30 PT, in documented order). Step 7 (publish arm 3) NOT run: it follows the model rule. In order, each with its post-deploy check and rollback command:
  1. Step 1 today-rows fix: features.py 033d7bd7, marker ~/w/today_rows_fix.json (fixed_from 2026-11-16). Check: post-deploy build had 0 hunters with history and a null hist_hunter_rel. Rollback: `bash ~/w/today_rows.new/deploy_today_rows.sh rollback`.
  2. Next bundle deploy_h25 (h25_live 364b3b2a + rootlink 38e37fba). Check: live build llm_pitch/llm_brand null 0%, hist_hunter_rel null 0% among hunters with history. Rollback: `bash ~/w/stage/20261115_next_bundle/deploy_nb.sh rollback`.
  3. Step 2, 12a.2 (deploy_b12a.sh): "deploy ok", crontab 2bc580a7, tick 19:56 PT. Rollback: `bash ~/w/stage/b12a2/deploy_b12a.sh rollback` (first deploy: `... remove`).
  4. Step 3 fixed-prior weights (install_fixedprior_weights.sh 73911b63): tree tw12a.d/20261116T035724, weights b8a59cdd, pin b8a59cdd, two_predictions ccb316f9 (= deploy_b12a WANT), import gates ok, tick 19:58 PT. Rollback: `bash ~/w/stage/b12a5/deploy_b12a.sh rollback`.
  5. Step 4 arm-3 files, shadow only (deploy_arm3.sh 4731fe2e, `install ~/w/stage/arm3`): bge-small offline gate, E5 tests 6/6 PASS, shadow import gate 23 ok, prewarm through Nov 14 (12,281 rows embedded); PUBLISH not set. Rollback: `bash ~/w/stage/arm3/deploy_arm3.sh rollback`.
  6. Step 5 live-code 2 (deploy_livecode2.sh e49fdba6), as documented: nb rollback (h25_live back to e3af37b4) -> livecode2 check (dry trees A-D all rc 0: B arm2 = A top 10, C arm3 publishes when switched, D falls back to arm2 on forced arm-3 failure; real llm_* dirs modified 0) -> deploy (forecast 3c7da1b5, h25_live ff40d796, daily 54456921, input_guard 01547d5b, arm3_live e62eae24) -> nb deploy_h25 (h25_live 2f49972b, rootlink 38e37fba). Rollback: `bash ~/w/stage/20261115_next_bundle/deploy_nb.sh rollback` then `bash ~/w/livecode2.new/deploy_livecode2.sh rollback`.
  7. Step 6 bundle 12.8 (`deploy_b12.sh a6626fcf ee976fde`, 985c6ef8): all import gates ok (readable_shadow, vs_reconcile, E5 follow/team/why/vm_writers, arm-2 branch), crontab 1a16c865, tick12 20:18 PT. Rollback: `bash ~/w/stage/b12_8/deploy_b12.sh rollback`.
  8. Next bundle full `deploy` (deploy_nb.sh c53de6cc): installed ctrl b47fc28f, readable_shadow 2851a666, h25_shadow d215f867, history_retrain 4f3dbc1c, arm2_shap 92f9e80d, comment_forecast b17ce67a, rootlinks, tw.sh e1e6c8c1, arm3_live 52ba59d5; post-install gates all ok (0 failed). NOTE: the preceding `check` reported FAILED (comment_forecast: no module 'pipeline') and my command chain did not stop on it (exit code hidden by a pipe). Cause verified as a check-mode defect: with 12.8 installed, check mirrors only tw/experiments/ph_predict/*.py and omits tw/experiments/pipeline, which exists in the real tree; the real-tree import of comment_forecast + arm2_shap succeeds. Kept deployed. Fix for the next build of deploy_nb.sh: mirror tw/experiments whole. Rollback: `bash ~/w/stage/20261115_next_bundle/deploy_nb.sh rollback` (map f0-f9).
  9. 12a.6 writer (b12a6/deploy_b12a.sh 1706f343, two_predictions 06ad5350, arm2_backtest_nulls c9207a34, weights b8a59cdd = pin): "deploy ok", tree tw12a.d/20261116T041919, crontab efb469e7 (b12 + b12a ticks + @reboot all present); DRY midnight Nov 15: model arm2, fallback null, arm2_input_nulls present, inputs.missing []. Rollback: `bash ~/w/stage/20261115_next_bundle/b12a6/deploy_b12a.sh rollback` (back to the 12a.5 fixed-prior tree).
  Dry run of tonight's 00:05 arm-2 inputs (deployed h25_live, stopped before fitting, no sidecar written; latest line-up Nov 15, 15 launches, 40 inputs, 9 hunters with history): llm_pitch null 0.0 (backtest 0.001), llm_brand 0.0 (0.012), hist_hunter_rel 0.40 (0.529), hist_hunter_rel|has_history 0.0 (0.0); no input more than 10 points above its backtest null rate.
- 2026-11-16 ~09:10 UTC (01:09 PT): next bundle r3 deployed (dd3e7642; deploy_nb.sh 91544145, run_chain.sh 3dd99cc1). Fix: arm2_shap.py 71dbc3c5 sets shim.__version__ (live-code 2's h25_live reads lgb.__version__; 12.8's arm2_shap job for Nov 15 failed with AttributeError). Rehearsal from a scratch copy of ~/w/tw/experiments: arm2_shap 2026-11-15 rc 0, 15 launches, max |sum(shap) - pred| 0.0 (refit vs published pred_arm2 0.63: Nov 15 was published by the pre-fix h25_live with null llm inputs, expected). Deploy via `run_chain.sh deploy`: check passed (all), CHAIN OK; installed arm2_shap 71dbc3c5. r2 (7d09a9c3) carried the check-mode mirror fix (tw/experiments/pipeline) and run_chain.sh, which stops on a failed check (orchestrator 04:23Z). Rollback: `bash ~/w/stage/20261116_next_bundle_r3/deploy_nb.sh rollback` (shared ~/w/nb_backup map: restores the pre-bundle files).
- 2026-11-16 00:05 PT write (first night with everything new live): 12a.6 midnight rc 0 written 08:20:09Z; model arm2, fallback none, inputs.missing []; 38 launches, llm_pitch/brand null 0, hist_hunter_rel|has_history 0; website predictions/2026-11-16_0005.json updated 08:20Z.
- 2026-11-16 ~09:53 UTC (01:53 PT): next bundle r4 deployed. Fix: readable_shadow.py 75717237. Its "values" field read topic_prior_mean and txt_ridge from the raw 00:05 rows, but TW.prep builds those two, so 12.8's readable job for Nov 16 failed at 09:09Z with a KeyError. The r4 build takes them from the post-prep rows. Test: a full run from a scratch copy for Nov 16 (38 launches; both inputs present for 38/38) wrote results/shadow_readable/2026-11-16.json, uploaded 09:53Z because E5's explain job was waiting on it. Deployed via `run_chain.sh deploy`: check passed, CHAIN OK, installed 75717237. why_drivers re-run for Nov 16 (38 launches with drivers). Lesson: 2851a666 had passed the import gate only; next-bundle writers need an end-to-end run before deploy. Rollback: `bash ~/w/stage/20261116_next_bundle_r4/deploy_nb.sh rollback`.
- 2026-11-16 ~10:15 UTC: rehearsal standard (orchestrator 09:54Z: an import gate is not a rehearsal). The next bundle r5 (20261116_next_bundle_r5) adds rehearse.sh, which run_chain.sh runs between check and deploy. It runs every changed job end to end on a real day from scratch code trees: results/ is a copy, data/ is read-only, and a gsutil stub refuses every upload and rm. The jobs are arm2_live predict, readable_shadow, h25_shadow, arm2_shap, comment_forecast P030, arm3_shadow, plus a tw.sh syntax check. First full run (REHEARSE_ALL=1, Nov 16): 7/7 passed. The first attempt had failed on a harness gap (comment_forecast's frozen live model is read from results/; results is now copied, never symlinked). The r5 job code is identical to the deployed r4, so there is nothing to deploy. DEPLOY_ORDER_20261114.md has the standard and an entry template (rehearsal line before the deploy line). 09:57Z: the auto-mode classifier blocked a VM read command that also listed gcloud/boto credential files (my error, not needed); GROKBOT URGENT sent, no step needed from Shreyas.
- 2026-11-16 ~13:37 UTC (05:37 PT): E5 vm_writers bundle 12.9 deployed (tarball md5 1eb7d9d8…, manifest ok). The only code change is simlab/track_record.py c03a47f4, which reads Nov 13 from scoreboard_orders and groups the live lines by model. Rehearsal: `run.sh track_record` end to end from a scratch copy (scratch ASSETS without the salt, gsutil uploads stubbed) returned rc 0. Its live 00:05 rows were Nov 13 and Nov 14 clean_nosite plus Nov 15 arm2. Install: the tree was swapped in ~/w/tw/e5_vm_writers/vm_writers and the local reports/held_team_shadow/forward.jsonl was carried over; the installed manifest verifies. Rollback: `rm -rf ~/w/tw/e5_vm_writers/vm_writers && cp -a ~/w/backup_e5vw/vm_writers.20261116T1336Z ~/w/tw/e5_vm_writers/vm_writers`. north_star_table.json recomputed from the bucket's scoreboard_orders.json (Nov 11–15): clean_nosite live = 2 days (Nov 13–14) 66.7 / 80.0 / 70.0, arm2 live = 1 day (Nov 15) 66.7 / 40.0 / 80.0. Uploaded 13:36:58Z.
- 2026-11-17 ~02:25–02:45 UTC: arm-3 publish (orchestrator decision 02:25Z under AGENTS.md "how models are chosen" rule 5: top 5 +1.5 [+0.2, +2.8] in 2026, +1.8 [+0.4, +3.1] in 2025). Pre-publish checks all passed:
  (1) Nov 16 arm-3 inputs, rebuilt with the installed arm3_live 52ba59d5 through rootlink: llm_pitch, llm_brand and hist_hunter_rel|has_history are all 0% null; no input is >10 pt above its backtest rate.
  (2) End-to-end DRY rehearsal with the installed forecast.py on Nov 16. Without PUBLISH → arm2. With PUBLISH → arm3, ordered by arm 3, with pred_arm2 kept. With a broken arm 3 → "arm2 (arm3 failed)".
  (3) 12a.7 deployed 18:43 PT (two_predictions d5b4318c, arm3_backtest_label a111b90d): table_label prints ci95 and the paired rows. north_star_table.py now adds ci95 (day bootstrap, 10,000) to every absolute row. Rehearsed DRY on the rehearsal trees for midnight B/C/D and prereveal C. Rollback: `bash ~/w/stage/20261117_b12a7/deploy_b12a.sh rollback`.
  The publish step itself (`deploy_arm3.sh publish`) was BLOCKED by the auto-mode classifier ("Destructive or Unwanted Actions"). It was not retried, and GROKBOT URGENT was sent. Arm 2 stays published until Shreyas approves.
- 2026-11-17 ~05:05 UTC: Shreyas's word to publish arm 3 was relayed by the orchestrator, and AGENTS.md 527a1de2 now says better models deploy without waiting for him. One attempt at `deploy_arm3.sh publish` was BLOCKED again by the auto-mode classifier ("Destructive or Unwanted Actions"). It was not retried. Reported to the orchestrator (GROKBOT URGENT) and to Grok Bot (mailbox/to_grokbot/20261117T0505Z_arm3_publish_blocked.md). Arm 2 stays published until the command is allowed.
- 2026-11-17 05:07:51 UTC (21:07 PT): ARM 3 PUBLISHED as the 00:05 forecast (Shreyas's explicit go-ahead in the PH ops session; orchestrator decision under "how models are chosen" rule 5). Ran `deploy_arm3.sh publish`: import gate (arm 2 + arm 3 branches) 14 ok / 0 failed; ~/w/arm3_live/PUBLISH set; forecast.py 3c7da1b5, arm3_live 52ba59d5. Post-deploy check: the installed forecast.py ran on Nov 16 against the live ~/w/arm3_live (PUBLISH) and ~/w/arm2_live, with scratch results and uploads stubbed. Result: rc 0, published_model arm3, 38 launches, pred_arm3 filled, order = arm 3, pred_arm2 kept as the forward shadow. Site label (12a.7): 56.3 [52.9, 60.0] / 66.5 [63.8, 69.1] / 77.3 [75.5, 79.1], plus the paired intervals against arm 2. Rollback: `bash ~/w/stage/arm3/deploy_arm3.sh unpublish` (arm 2 publishes again at the next 00:05).
- 2026-11-17 ~05:45 UTC: sites feed (raw/sites_ph.jsonl), orchestrator ask. Cause: the DataImpulse proxy is refusing our session (every route-4 page raises "Failed to connect to proxy"). TCP to the gateway on ports 823 and 10000 connects, so this is an account problem (credit, plan or credentials), not code. It started around Nov 11; the last ok runs were Nov 10–11. The official PH API v2 `website` and `productLinks` give only producthunt.com/r/ redirects, and direct requests to those get 403 (5/5). So there is no fix without the proxy or evasion. Escalated to the orchestrator and filed with Grok Bot (mailbox/to_grokbot/20261117T0545Z_dataimpulse_proxy_refused.md). The sites_0005.json nightly writer and the Nov 11–16 backfill wait until proxy access is restored. Note: fetch.BrowserSession stores the raw exception text, which includes the proxy URL with credentials. sites.py does not write it out, but a redaction fix is to be staged.
- 2026-11-17 ~09:10 UTC (01:08 PT): early_shock hidden-votes fix DEPLOYED (orchestrator decision; Shreyas's go-ahead in the PH ops session after the classifier block at 09:07Z). Patch 8452809e / b481a4f1 over 1ebc2cd7 gives early_shock.py 240ddc43 (bundle experiments/pipeline_patches/20261117_early_shock, commit 2c2c4a53). It adds no writes and no network calls.
  Rehearsal: end-to-end DRY on the VM, from a scratch copy with real data read-only, --force and no --write; 9 clean days (Nov 3–15). Vote arms are n/a at hours 1–3, where PH hides votes. The new comment arms cover all 9 days: comment shock minus prior on top 3 is +14.8 [+3.7, +29.6], on 9 days only, and it decides nothing yet.
  Deploy: base-md5 gated, old file backed up to ~/w/backup_early_shock/early_shock.py.1ebc2cd7, parse check passed, and the post-deploy status run is ok (ready false, 9/14 clean days).
  Rollback: `bash ~/w/stage/20261117_early_shock/deploy_early_shock.sh rollback`.
- 2026-11-17 ~09:16 UTC (01:16 PT): fetch.py credential redaction DEPLOYED. Bundle 20261117_fetch_redact (commit 9841fcef): fetch.py 69771fca over ba8c96a5. Rehearsal: the real route-4 session ran end to end on one link from a scratch copy and returned status -2. The recorded body now reads "InvalidProxy: Failed to connect to proxy: http://<redacted>@…" with no credentials. Deploy: base-md5 gated, import check ok. Rollback: `bash ~/w/stage/20261117_fetch_redact/deploy_fetch_redact.sh rollback`.
- 2026-11-17 ~09:18 UTC: hunter_reach_0005 shadow file DEPLOYED. Bundle 20261117_hunter_reach (commit dd9dc920): e5_follow_run.sh f157fad4 over 6ca90ed5, plus hunter_reach.py 2cc5aac7; it runs as part of 12.8's nightly e5 job. Rehearsal: end-to-end DRY on Nov 16 from a scratch copy with uploads stubbed, verified nothing uploaded. Result: 38 launches, 50,888 eligible people (VM store copy), 21 hunters in the store, 21 with held followers. Tonight's file: raw/daily/2026-11-17/hunter_reach_0005.json written 09:18:03Z, 43 launches, 69,169 eligible, 21 in store, 25 with followers. It was run once by hand because the e5 job had already run before the deploy. Shadow only: no model reads it. Rollback: `bash ~/w/stage/20261117_hunter_reach/deploy_hunter_reach.sh rollback`.
- 2026-11-17: arm 3's first published 00:05 (Nov 17). 12a.7 midnight write: model arm3, fallback none, inputs.missing [], written 08:21:09Z. The website label shows arm 3's row with intervals. Nov 6 recorder check (orchestrator 07:52Z): the recorder is correct; rank_now ties are equal hidden scores, and the 30% top 10 is PH reordering late (one launch moved 52 → 6 after noon PT). No fix and no recompute.
- 2026-11-17 ~12:47 UTC (04:47 PT): next bundle r6 deployed via run_chain (check passed (all) → rehearsal passed on Nov 17 → deploy; CHAIN OK). Change: arm3_live.py e5751017 (over 52ba59d5) writes a parity sidecar right before the 5-seed fit: raw/daily/<d>/arm3_inputs_<d>.parquet (launch id + every input in te[cc]) and arm3_input_nulls_<d>.json. Best effort, never raises; the forecast is unchanged (orchestrator 12:44Z, E5 parity audit 2de15642). The local copy goes to data/arm3_inputs/ unless ARM3_INPUTS_DIR is set; the rehearsal sets it to scratch, and the real data dir was confirmed untouched. Rehearsal: arm3_shadow on Nov 17, 43 launches, rc 0; both sidecar files were written to scratch and the upload was refused by the stub. Rollback: `bash ~/w/stage/20261117_next_bundle_r6/deploy_nb.sh rollback`.
- 2026-11-18: frozen ph_n_makers forward line CLOSED, NOT ADOPTED (orchestrator 21:29Z Nov 18). After 21 scored days (Oct 25 – Nov 17) frozen minus stored = −3.2 / −1.0 / 0.0 (top 3 / 5 / 10), and no 95% interval clears 0. The direction is against it. results/nmakers_frozen.json is the final file. The nightly run stops.
- 2026-11-18: 03:45 before-reveal replay line fixed. hybrid_lodo.py looped only over Nov 2–13, so the _ku_0345 run could never find a 03:45 read. It now takes END_DAY from env (default 2026-11-13, so backtest rows are unchanged). It waits, writing "waiting" in the orders file, until there are 3 days with a read, which leave-one-day-out with inner day CV needs. On Nov 18 it found 2 days (Nov 16, 17). The nightly run passes END_DAY=<yesterday>. Report at 5 scored days with paired intervals vs the 00:05 arm 3.
- 2026-11-18: X pre-launch buzz vs the published 00:05 line CLOSED, no signal (orchestrator 21:59Z). Prereg 8e729093 + amendment 86e2f8ff; result 050fb3dd (8 days, top 3/5 diff 0.0 [0.0, 0.0]). Raw fields (log1p pre-launch posts, pre-announce) are now logged nightly by x_buzz_log.py to results/x_buzz_daily.jsonl, with no shadow line. Re-test at ~30 days.
- 2026-11-20: arm-3 miss anatomy closed (prereg 3776ca5d, result 6260cc5a; orchestrator 10:29Z).
  - 9 misses over Nov 16–19: (a) 8, (b) 1, (c) 0.
  - The chosen rule, promo_reactions re-weight, is CLOSED: flat on 183 days.
  - promo_posts at w = 0.1 is a FROZEN forward shadow, logged as POST-HOC (second look, no 2025 replication). Frozen file: results/frozen/promo_posts_w01_20261120.json. Script: promo_posts_shadow.py.
  - It is scored nightly against published arm 3 from Nov 20, with the decision at 25 scored days.
  - No new model-tweak experiment until one forward line reaches its decision point.
- 2026-11-21 ~09:20 UTC (01:20 PT): early_shock drop-out fix DEPLOYED (popscore commit e5240e4a, deployed under the rehearsed-fix rule). Bundle experiments/pipeline_patches/20261121_early_shock: early_shock.py 28866c64 over 240ddc43.
  - Change: a launch that is unranked and missing from the day's last vote snapshot (dropped from the featured list) no longer counts against "ranks final" or snapshot coverage. It stays in the line-up at rank 999 with no outcome, so it never fits the shock weight.
  - Rehearsal: end-to-end DRY on the VM from a scratch copy, real data read-only, --force, no --write. 13 clean days (Nov 19 and 20 now count; 11 before). Comment shock minus prior, top 3: +12.8 [+2.6, +25.6].
  - Deploy: base-md5 gated; old file backed up to ~/w/backup_early_shock/early_shock.py.240ddc43; parse check passed; post-deploy status run ok (ready false, 13/14 clean days).
  - Rollback: `bash ~/w/stage/20261121_early_shock/deploy_early_shock.sh rollback`.
- 2026-11-22 ~04:22 UTC (20:22 PT Nov 21): published 03:45 forecast REMOVED (Shreyas "remove it", via orchestrator 03:55Z Nov 22). Bundle experiments/pipeline_patches/20261122_remove_prereveal.
  - Change: on the VM, ~/w/tw12a/sched12a.txt goes 4cec4d5e → be17d0bd, dropping the 03:47 and 03:52 prereveal runs.
  - Kept: the 03:45 recorder read ("rec": PH's hidden order, as raw data, baseline and truth); the midnight and lineup runs are unchanged.
  - Rehearsal: the tick schedule was replayed for every minute in a scratch copy on the VM; only the prereveal entries were removed.
  - Rollback: `cp -p ~/w/backup_tw12a/sched12a.txt.4cec4d5e ~/w/tw12a/sched12a.txt`.
- 2026-11-22 ~18:36 UTC (10:36 PT): gemini_decisions_shadow INSTALLED on the pipeline VM (orchestrator 05:50Z Nov 22; recording only). Bundle experiments/pipeline_patches/20261122_gemini_decisions.
  - Change: tw12a run.sh 5cd8b9e5 → 208a1587 (job cases gdsw and gdss); sched12a.txt be17d0bd → 5dca79f9 (01:10 gdsw write, 09:30 gdss score); script c9bbb774.
  - Rehearsal on the VM: write gives "key missing" with rc 0; DRY rehearse of Nov 21 gives 2,190 people at about $0.24/day; a scratch run.sh gdsw run gives rc 0.
  - The secret gemini-decisions-key does not exist yet (NOT_FOUND), so the job skips cleanly until it does.
  - Rollback: restore ~/w/backup_tw12a/run.sh.5cd8b9e5 and sched12a.txt.be17d0bd into ~/w/tw12a/, and remove ~/w/experiments/ph_predict/gemini_decisions_shadow.py.
- 2026-11-23 ~09:52 UTC (01:52 PT): early_shock late-featured fix DEPLOYED (popscore commit 1e6cb510, under the rehearsed-fix rule). Bundle experiments/pipeline_patches/20261123_early_shock_late: early_shock.py af8f0b4b over 28866c64.
  - Change: a launch with no honest prior whose first vote snapshot is more than 0.5 h after the day's first (featured after the morning forecast) no longer counts against prior/popscore coverage, which is now checked on the forecast-time line-up only. It stays in the line-up with the day's 10th-percentile prior, is scored like the rest, and is never used to fit. Snapshot coverage counts only launches featured all day. Status line, outputs and backtests schema unchanged.
  - Why: the deployed step was stuck at 13 clean days (Nov 22 and 23 both items=13); Nov 11, 21 and 22 were excluded by late launches (10 of 26, 7 of 21, 7 of 24), some finishing high.
  - Rehearsal: end-to-end DRY on the VM from a scratch copy, real data read-only, --force, no --write: ready true, 16 clean days (Nov 3–22). Comment shock minus prior, top 3: +10.4 [−0.0, +22.9] (vote arms n/a in the forced run).
  - Deploy: base-md5 gated; old file backed up to ~/w/backup_early_shock/early_shock.py.28866c64; parse check passed. Expected first ready run Nov 24 ~08:05 UTC (backtests run_file early_shock_2026-11-24).
  - Rollback: `bash ~/w/stage/20261123_early_shock_late/deploy_early_shock.sh rollback`.
- 2026-11-23 ~10:10 UTC: PH-FWD12, paired forward scoring of every shadow line against published arm3 (orchestrator 09:45Z Nov 23). Script experiments/ph_predict/shadow_forward_paired.py; output results/shadow_forward_paired_v1.json.
  - Truth: truth_daily (first warehouse part after the PT day's close). Bootstrap: day-clustered, 10,000 draws, seed 0. Arm3 has a frozen 00:05 parquet on 6 days only (Nov 17–22), so every paired comparison has at most 6 days.
  - Write-time cut: 03:45 PT of the day, not 00:05 PT. The published arm3 parquet itself lands ~00:18 PT, so a literal 00:05 cut would drop the baseline.
  - Dropped as written after the cut: it8 Nov 10 (written Nov 11 02:16Z) and Nov 14 (13:34Z); arrivals Nov 14 (13:34Z); promo_posts Nov 21 and Nov 22 (21:26Z / 21:27Z, computed after the day from the frozen 00:05 parquet, dropped by rule).
  - No line reads the 03:45 hidden-order read. Grok's 00:30 file searches X up to ~00:18 PT (13 min after 00:05) and is written ~00:20 PT.

  | line | days | top 3 / 5 / 10 | Spearman | Δ top 3 vs arm3 [95% CI] | Δ top 5 | Δ top 10 | Δ Spearman | rule outcome |
  |---|---|---|---|---|---|---|---|---|
  | arm3 (published) | 6 | 50.0 / 70.0 / 66.7 | 0.622 | – | – | – | – | baseline |
  | arm2 | 7 (6 paired) | 57.1 / 68.6 / 67.1 | 0.592 | +11.1 [+0.0, +22.2] | −3.3 [−10.0, +0.0] | +0.0 [−5.0, +5.0] | −0.037 [−0.096, +0.007] | keep |
  | LM (pred) | 12 (6) | 55.6 / 66.7 / 65.0 | 0.642 | +5.6 [+0.0, +16.7] | −3.3 [−10.0, +0.0] | −5.0 [−8.3, −1.7] | −0.028 [−0.059, −0.0] | worse on top 10 (no compute to save: in the forecast parquet) |
  | it8 | 10 (6) | 33.3 / 50.0 / 57.0 | 0.454 | −16.7 [−33.3, +5.6] | −23.3 [−40.0, −10.0] | −16.7 [−28.3, −6.7] | −0.239 [−0.375, −0.135] | drop |
  | arrivals | 10 (6) | 50.0 / 50.0 / 61.0 | 0.388 | +5.6 [−22.2, +33.3] | −23.3 [−40.0, −6.7] | −13.3 [−16.7, −10.0] | −0.187 [−0.384, −0.0] | drop |
  | promo_posts | 1 (1) | 100 / 60 / 50 | 0.322 | – | – | – | – | keep (1 day; decision stays at 25) |
  | Grok X-buzz top 10 | 8 (6) | 20.8 / 30.0 / 51.2 | – | −27.8 [−55.6, +0.0] | −36.7 [−46.7, −26.7] | −15.0 [−28.3, −1.7] | – | drop |
  - No line is better than arm3 with its interval clear of zero. Days to clear zero at the observed effect: arm2 top 3 needs 8 days (6 so far); LM top 3 needs 20.
- 2026-11-23 ~10:45 UTC: PH-MISS1, anatomy of the 00:05 top-3 misses, Nov 10–22 (orchestrator 09:51Z Nov 23). Script experiments/ph_predict/miss_anatomy_fwd.py; output results/miss_anatomy_v1.json. (The older miss_anatomy.py, 239-day backtest, is unchanged.)
  - Forecast: frozen 00:05 parquets. Arm3 Nov 17–22, arm2 Nov 15–16, launch model `pred` Nov 10–14 (arm2 not yet filled). Truth: truth_daily.
  - 13 days, 39 true-top-3 slots: 21 hits (53.8%), 18 misses. 11 of the 18 misses sat at model rank 4–6.
  - Each miss gets the first cause that matches, in the orchestrator's order. Shares use a 95% day bootstrap (10,000 draws). Oracle = fixing every miss of that cause.

  | cause | misses | share of misses [95% CI] | oracle top-3 pts [95% CI] | data |
  |---|---|---|---|---|
  | (a) featured after the forecast | 0 | 0.0 | 0.0 | all 13 days |
  | (b) team network unseen (no complete team member and no complete follower) | 0 | 0.0 | 0.0 | Nov 14–22 (leak-free store copies; none before Nov 13 14:35Z) |
  | (c) votes from people we don't hold (E5 who_backs split: bottom third of the day's held-voter share) | 0 | 0.0 | 0.0 | Nov 10–21 (Nov 22 voters not yet in the store) |
  | (d) inputs right, model under-weighted (leave-day-out 15-NN on the 5 inputs frozen in the parquet puts it in the day's top 3) | 7 | 38.9 [12.5, 65.0] | 17.9 [5.1, 33.3] | all 13 days |
  | (e) unexplained | 11 | 61.1 [35.0, 87.5] | 28.2 [15.4, 43.6] | – |
  - Context: 7 of the 13 misses with store data had no complete team member, but all had held followers (52 to 16,293). The team-held test found no effect.
  - (d) uses only the 5 inputs frozen in the parquet; arm3 uses 40. It is a lower bound on under-weighting.
  - Leak checks: forecasts, line-ups and team/follower inputs are frozen pre-00:05 files written before 03:45 PT. The newest store and truth label causes only.
- 2026-11-23 ~10:20 UTC: PH-KNN1, does reweighting the inputs arm 3 already has beat arm 3? (orchestrator 10:01Z Nov 23). Scripts experiments/ph_predict/knn1_vm.py (VM, month-forward replica of live arm 3 plus monotone refits, on scratch copies) and knn1_score.py; output results/knn_reweight_v1.json. **Verdict: nothing to deploy.**
  - Replica: same frame, 62 inputs, params and 5 seeds as arm3_live.predict, refit month-forward (train < month). Spearman 0.995 against the stored arm-3 backtest. Truth: final daily rank, days with >= 10 ranked. Paired day bootstrap 10,000 against the replica.
  - Finding: of the five MISS1 inputs, only promo_posts is an arm-3 input. The other four are dropped by model.py HONEST, because for past launches they were read after launch day.

  | candidate (walk-forward) | 2026, 280 days: top 3 / 5 / 10 | Δ top 3 [95% CI] | Δ top 5 | Δ top 10 | 2025 replication, 151 days: Δ top 5 | near-miss (2026): moved in / hits dropped | admissible? |
  |---|---|---|---|---|---|---|---|
  | arm 3 replica | 55.7 / 66.0 / 77.7 | – | – | – | – | – | baseline |
  | (1) blend kNN on the 5 inputs, w = 0.3 | 55.7 / 65.5 / 78.1 | 0.0 [−1.2, +1.2] | −0.5 [−1.4, +0.4] | +0.4 [−0.2, +1.1] | +0.4 [−0.5, +1.5] | 20 / 20 | no (4 inputs post-launch reads in history) |
  | (1) blend kNN on all 62 inputs | = arm 3 | 0 | 0 | 0 | 0 | 0 / 0 | yes; walk-forward w = 0 every month |
  | (2a) monotone refit (promo_posts +1) | 55.7 / 65.6 / 77.6 | 0.0 [−0.6, +0.6] | −0.4 [−0.9, +0.1] | −0.1 [−0.3, +0.2] | −0.3 [−0.7, 0.0] | 6 / 6 | yes |
  | (2b) monotone refit + the 4 dropped inputs | 56.7 / 67.5 / 77.9 | +1.0 [−0.6, +2.5] | +1.5 [+0.6, +2.4] | +0.2 [−0.5, +0.9] | +1.5 [0.0, +2.9] | 34 / 27 | no (same leak; 2025 does not clear 0) |
  - Live, honest frozen values, Nov 10–22: blend kNN-5 moves 0 of MISS1's 11 rank-4–6 misses into the top 3 and drops 2 hits; top 3 goes from 53.8 to 48.7.
  - MISS1's (d) label therefore means "inputs arm 3 excludes as post-launch reads", not under-weighting. Their honest value can only be measured forward on frozen 00:05 values.
- 2026-11-23 ~10:25 UTC: four-inputs FROZEN forward shadow STARTED (orchestrator 10:13Z Nov 23; the PH ops session's one running line). Rule frozen a priori in experiments/ph_predict/results/frozen/four_inputs_w01_20261123.json; script four_inputs_shadow.py.
  - Rule: s = z(arm3) + 0.1 · z(mean within-day z of log1p) over hunter followers, maker X followers, company X followers and promo reactions. Values are as frozen in the published 00:05 parquet; nothing was fitted.
  - Rows written after 03:45 PT are flagged late and never scored.
  - Decision at 25 scored days, paired vs arm 3 (day bootstrap 95%).
  - Note: company X is empty on about 75% of launches at 00:05 (median fill), so the input mostly carries the other three.
  - First row: Nov 23, written 02:20 PT, on time.
- 2026-11-23 ~23:13 UTC (15:13 PT): tw-tree TODAY-ROWS fix DEPLOYED (orchestrator 22:42Z Nov 23; rehearsed-fix rule). Bundle experiments/pipeline_patches/20261123_tw_today_rows.
  - Cause of the live hist_hunter_rel nulls:
    - The tw tree (~/w/tw/experiments/ph_predict, cwd of every tw job) still ran features.py 981c5ded. That copy reads every data/today/*.json, so stale unlabelled rows enter add_history and leave hist_hunter_rel NaN for hunters with history.
    - The deployed pipeline has had the fix since Nov 15 (033d7bd7); the tw copy never got it.
    - arm2_shap.py (tw, 01:05 PT) refits arm 2 with that copy. Its h25_live.predict call re-uploaded raw/daily/<d>/arm2_input_nulls_<d>.json at ~09:15Z, overwriting the 00:05 forecast's own sidecar. That overwritten file is what the audit read.
    - The published 00:05 arm 2 and arm 3 runs use the deployed features.py and are not affected:
      - arm3_inputs show 0% null given history on every day;
      - a full scratch rerun of the installed forecast.py for Nov 23 gives 0%;
      - arm2_shap's own check shows its refit differs from the published pred_arm2 by up to 0.36 a day.
  - Change:
    - tw features.py 981c5ded → 033d7bd7. The diff is the TODAY-ROWS fix only.
    - tw arm2_shap.py 71dbc3c5 → 91f2fb15. Its refit's null sidecar now goes to a local results/shadow_arm2_shap/<d>_input_nulls.json, never the bucket.
    - From Nov 24 the other tw jobs that build features (makerfix / clean shadows, readable shadow and the like) also get correct hunter history: a change point for those shadow lines.
  - Check, rollback and rehearsal:
    - check: md5 gates passed.
    - selftest: deploy → rollback round-trip on scratch copies passed.
    - Rehearsal: end to end on Nov 23 from scratch copies, data read-only, uploads stubbed, sidecars captured.
      - Old code: 14 of 18 launches with history null (77.8%), refit vs published 0.210, exactly the live job's numbers.
      - New code: 0.0% null, refit vs published 0.070.
  - Rollback: `bash ~/w/stage/20261123_tw_today_rows/deploy_tw_today_rows.sh rollback`.
- 2026-11-23 ~23:20 UTC: STRUCT-SHORTLIST (orchestrator 23:02Z Nov 23; AGENTS.md "two models"; SOCIAL_SIM_PLAN Task R ceiling). Script experiments/ph_predict/structural_shortlist.py (derived outside the VM pipeline); output results/structural/ceiling_v1.json.
  - Day files: results/structural/backtest/<day>.json, 191 days (183 backtest + 8 live). Each holds every launch with id, name and structural score / rank (arm 3, with arm 2 alongside); truth (final rank, votes) is in a separate truth block. Also in the bucket under results/structural/.
  - Live: results/structural/<day>/shortlist.json from tonight, written at 02:21 PT by trig_01SFirgpcjTRDMAA19zRmp3h.
  - Share of the real top k inside the structural top m, with a 95% day bootstrap (10,000 draws). Backtest = stored 2026 month-forward (leak-free); live = frozen 00:05 parquets, where launches featured after 00:05 are in no shortlist.

  | set | arm | days | real top 3 in top 10 / 15 / 20 | real top 5 in top 10 / 15 / 20 | real top 10 in top 10 / 15 / 20 |
  |---|---|---|---|---|---|
  | backtest 2026 | arm 3 | 183 | 95.4 / 98.5 / 99.5 | 91.8 / 97.5 / 99.3 | 77.6 / 92.1 / 97.2 |
  | backtest 2026 | arm 2 | 183 | 94.5 / 98.4 / 99.1 | 91.0 / 96.6 / 98.7 | 76.6 / 90.7 / 95.3 |
  | backtest 2026 | arm 3 − arm 2 (paired) | 183 | +0.9 [−0.2, +2.2] / +0.2 / +0.4 [0.0, +0.9] | +0.8 / +0.9 [+0.2, +1.6] / +0.7 [+0.2, +1.2] | +1.0 [+0.1, +1.9] / +1.4 [+0.6, +2.3] / +1.9 [+1.1, +2.6] |
  | live Nov 17–22 | arm 3 | 6 | 94.4 / 94.4 / 94.4 | 90.0 / 93.3 / 93.3 | 66.7 / 83.3 / 85.0 |
  | live Nov 15–22 | arm 2 | 8 | 91.7 / 95.8 / 95.8 | 82.5 / 90.0 / 92.5 | 68.8 / 83.8 / 88.8 |
  - Reading:
    - The structural top 20 holds nearly the whole real top 3 / 5 (99%+ in backtest). The re-rank's room is ordering inside the shortlist, not recall.
    - Live, the cap is late-featured launches: Nov 21 and 22 added 7 each after 00:05.
    - Arm 3's shortlist is slightly wider-capturing than arm 2's on top 10 in backtest (+1.9 [+1.1, +2.6] inside the top 20).
- 2026-11-24 ~13:34 UTC (05:34 PT): structural shortlist moved onto the VM (orchestrator 13:30Z Nov 24; rehearsed-fix rule). Bundle experiments/pipeline_patches/20261124_structural_shortlist_vm (README has the cause and schema).
  - Cause: the 02:21 PT write ran from an agent-session scheduled task. The session's worker was down ~10:00–13:30Z Nov 24, so no file was written; E5's re-rank fell back to the 00:05 order.
  - Change: tw12a run.sh 208a1587 → 8f032a1c (job `shortlist`); sched12a.txt 5dca79f9 → 73c5b085 (01:20 PT, retry 02:40 PT); structural_shortlist.py cef1eb53 on the VM (adds frozen_at, model_version, backfill flag, skip-if-on-time).
  - Rehearsal: scratch run of the new job on Nov 24 (uploads refused): rc 0, 42 launches, frozen_at 08:23:22Z.
  - Nov 24 backfilled at 13:32Z from the same frozen scores (backfill true, on_time false).
  - The session task no longer writes the shortlist. The daily check now reports a missing or late shortlist the same morning.
  - Rollback: `bash ~/w/stage/20261124_structural_shortlist_vm/deploy_shortlist.sh rollback`.

### 2026-11-24 13:48Z — DEPLOY: promo_posts and four-inputs frozen rows are now written from code on the VM

Requested by the orchestrator at 13:35Z. This is a rehearsed fix and a timing-only change: inputs, features and scoring are unchanged.

- **What changed.** The tw12a job `frozen` freezes each line's row from the 00:05 parquet to `gs://…/results/frozen_rows/<line>/<d>.json`. It runs at 01:25 PT with a retry at 02:45 PT, and a frozen file is never rewritten.
- **Session side.** The session task (trig_01SFirgpcjTRDMAA19zRmp3h, now at 03:07 PT) only runs `pull` and commits. pull copies bucket rows into the repo jsonl files unchanged.
  - promo_posts skips late rows.
  - four_inputs late rows keep on_time false and are never scored.
- **Files.**
  - run.sh 8f032a1c → 8c4805e7
  - sched12a.txt 73c5b085 → 6d2dcc76
  - new ~/w/frozen_rows: promo_posts_shadow.py 38a0e7db, four_inputs_shadow.py f8375555, and the two frozen rule files copied unchanged
- **Checks.**
  - `check`: OK.
  - `selftest`: deploy and rollback round-trip OK, and rollback removes the new folder.
  - `rehearse 2026-11-24`: rc 0. The four_inputs order md5 5c40d6a6 equals the row already logged. A promo row rebuilt for Nov 23 equals the logged row on every field except written_at.
- **Deployed** at 05:48 PT.
- **Rollback:** `bash ~/w/stage/20261124_frozen_rows_vm/deploy_frozen.sh rollback`

### 2026-11-25 10:30Z — CORRECTION: the PH ops "last-week coverage" figure was a fixed, stale window

The orchestrator flagged at 10:26Z that the PH ops coverage figure did not match the population agent's ledger.

- **Cause.** pool_size.py's lastweek block defaults to LW_FROM=2026-10-29 and LW_TO=2026-11-04, a window Shreyas set on Nov 5. It was never moved forward, so the "last-week" numbers reported since then (e.g. 73.93 / 93.09 capped on Nov 25) described Oct 29–Nov 4.
- **Check.** Re-run on Nov 18–24 (255 launches) against the same store: 38.78 / 60.15 capped, which matches the ledger's 38.8 / 60.2.
- **Why uncapped exceeds 100%.** Listed upvoters outnumber PH's displayed vote count on many top launches (count-time discounting, votes_drift.md), and an old window has had longer for people's lists to fill.
- **From now on.** The population ledger is the official coverage number. PH ops reports coverage only if a same-window cross-check disagrees by more than 1 point; the 2-hourly routine was updated to do this.

### 2026-11-25 14:41Z — STRUCT-BT26: structural backtest for every 2026 day, with pred_votes

Requested by the orchestrator at 14:33Z, because TARGETS-0 could score only 24 weeks on the 191 non-contiguous structural days.

- **How it was built.**
  - struct_bt_vm.py is the PH-KNN1 arm-3 replica with arm3_ref only. It uses the same frame, 62 inputs, parameters and 5 seeds; test month m is trained on days before m; it ran in 304 s on the VM from scratch copies.
  - struct_bt_write.py writes results/structural/backtest/<day>.json for every day from Jan 1 to Nov 24: 328 days, no gaps, 7,422 launches, in the existing format plus `pred_votes`.
  - `pred_votes` = expm1(a + b·score) × Duan smearing. a and b are fitted month-forward on the out-of-sample rows of earlier months only.
- **Checks.**
  - Replica vs the stored arm-3 backtest: Spearman 0.995 on 5,034 rows.
  - Out-of-sample, on 282 days: the daily sum of pred_votes over the real sum has median 1.004 (p10–p90 0.88–1.16); median per-launch |log error| is 0.288.
- **Changes to existing files.**
  - On the 191 days that already had a file, arm 3 is now the replica, for one consistent series.
  - Where the old file had arm-2 scores, they are carried over; elsewhere arm 2 is null.
  - On Nov 10–22 the live frozen-00:05 scores were replaced by month-forward scores. The live record stays in raw/daily/<d>/forecast_<d>.parquet.
- **Summary file:** results/structural/backtest_v2.json.

### 2026-11-26 03:51Z — DEPLOY: the website forecast copy is now written once (heartbeat "late 236 min" fix)

Requested by the orchestrator at 03:48Z. This is a rehearsed fix and timing only: the file's content is unchanged.

- **Symptom.** On Nov 25 the heartbeat showed forecast_0005 written at 12:01Z against the 08:05Z cut, labelled "late" by 236 min.
- **Cause.**
  - tw.sh runs web_forecast_0005.py at 01:10 PT, in the catch-up slots, and after every pre-reveal point.
  - The script rewrote today's results/web/forecast_0005/<d>.json on every run and re-stamped the heartbeat each time.
  - So the last re-run (after P4, 12:01Z) became the recorded write time.
  - The first real write was 09:01Z, 56 min after the cut and inside the 90-min rule. The 00:05 forecast itself was on time: its parquet landed at 08:44Z.
- **Fix.** web_forecast_0005.py 7645b1eb → 0293f025 on the VM tw tree (~/w/tw/experiments/ph_predict). A file whose run_updated_at and forecast are unchanged is not rewritten, re-uploaded or re-stamped. A re-published forecast still rewrites it.
- **Checks.**
  - `check`: OK.
  - `selftest`: deploy and rollback round-trip OK.
  - `rehearse 2026-11-25`: with today's real file in place it skipped, with 0 uploads; without it, it wrote the identical forecast.
- **Deployed** at 19:51 PT. Ledger row D-WEB-FORECAST-ONCE was registered before the deploy.
- **Rollback:** `bash ~/w/stage/20261126_web_forecast_once/deploy_wf.sh rollback`

### 2026-11-26 11:46Z — DEPLOY: calibration truth.json written from code on the VM

Requested by the orchestrator at 11:39Z. This is a rehearsed fix.

- **Cause.** truth.json was written by a chain of one-shot agent-session reminders. The chain broke on Nov 24, while the session worker was down, so Nov 24 and 25 were missing until they were backfilled at 11:38Z (44 and 34 launches, 0 theme failures).
- **What changed.** The tw12a job `truth` runs at 01:45 PT, with a retry at 02:50 PT. It covers yesterday and the 2 days before, only where truth.json is missing, and never rewrites an existing file.
  - run.sh 8c4805e7 → 348ba755
  - sched12a.txt 6d2dcc76 → 20a890d5
  - new ~/w/calib_truth/calibration_truth.py 17029750 (the same code as the repo)
  - Gemini 2.5 flash runs on Vertex under the VM's own account; a test call returned HTTP 200.
- **Checks.**
  - `check`: OK.
  - `selftest`: round-trip OK, and rollback removes the new folder.
  - `rehearse 2026-11-26` (forced dry run, uploads refused): Nov 25 gave 34 launches and 33/0 themes, with the same launch set and final ranks as the bucket file and no handles.
- **Backup.** The session task trig_01XNNpeksYLkr6QfNSHdxmwT now runs at 03:15 PT and writes only if the VM missed.
- **Ledger:** D-CALIB-TRUTH-VM, registered before the deploy.
- **Rollback:** `bash ~/w/stage/20261126_calibration_truth_vm/deploy_truth.sh rollback`
- 2026-12-17: frozen promo_posts forward line CLOSED, NOT ADOPTED (orchestrator, Dec 17, on the same rule as ph_n_makers). After 25 scored on-time days (Nov 20 and Nov 23 – Dec 17), shadow minus arm 3 = −1.3 [−4.0, 0.0] / +0.8 [−1.6, +3.2] / 0.0 [−1.2, +1.2] (top 3 / 5 / 10, 95% day-bootstrap), and no interval clears 0. results/promo_posts_shadow.jsonl and results/promo_posts_shadow_scores.jsonl are the final files. The frozen rule file stays untouched. four_inputs keeps running to 25 scored days (22 of 25 on Dec 17).
- 2026-12-17: hybrid_lodo.py fix (orchestrator, Dec 17). main() now skips a day whose raw/vote_snapshots/<day>.jsonl is empty (`if V.empty: continue`), so that day has no replay row. Cause: raw/vote_snapshots/2026-12-09.jsonl is empty because the live capture was down that day; before the fix every _ku_0345 run with END_DAY >= Dec 9 failed with AttributeError ('DataFrame' has no 'launch_id'). Earlier JSONDecodeError (Dec 8 file, two truncated lines) was repaired by the orchestrator in the bucket (raw/vote_snapshots_bak/2026-12-08.truncated.jsonl holds the original).
- 2026-12-17: live-capture unread snapshots, correct reading (orchestrator, Dec 17). The writer reads ph_api_v2 only and the by-id fallback never runs (byid_rows = 0 every day), so a launch that drops out of the API ranking is unread for the rest of the day. Dec 16: 3 of 28 launches, 162 unread launch-snapshots at close. The fix belongs in the Data Feeder writer; live_capture_check.py stays as is. The nightly reports these as "N launches dropped from ranking, byid fallback not running".

- 2026-12-20: frozen four_inputs forward line CLOSED, NOT ADOPTED (orchestrator, Dec 20, same rule and handling as promo_posts). After 25 scored on-time days, shadow minus arm 3 = -2.7 [-8.0, +2.7] / +1.6 [-1.6, +4.8] / -0.8 [-2.8, +1.2] (top 3 / 5 / 10, 95% day-bootstrap); no interval clears 0. results/four_inputs_shadow.jsonl and results/four_inputs_shadow_scores.jsonl are the final files; four_inputs_shadow.py and the frozen rule file results/frozen/four_inputs_w01_20261123.json stay untouched. From Dec 21 the nightly no longer runs four_inputs_shadow.py score and the 03:07 PT task no longer runs four_inputs_shadow.py pull (the explain_pb_check part of that task stays). Arm 3 stays live, unchanged.
