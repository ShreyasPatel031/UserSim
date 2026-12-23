# Coalesced fleet check (4:00 + 4:15 + 4:30 + 4:45 PM PT) — 00:15–00:45Z

**One line:** fleet **cppm=0** **apm=4.67** (4 active / 16 cold); **slot28** **cppm=0** **apm=4.67** proxy **31.169.69.93** port 12323 — 15m **pfull=0** **person_error=70** (`win_rerun`; all `pdeep_v1` rc=1 pre-care); run log **FINGERPRINT_REUSED** on **91.124.53.44** → **IPRoyal rotate + profile wipe** **01:15Z** + **pilot28_care** (`pdeep_test_list` **n=71** `skipped_done=0`, post-care **FINGERPRINT_NEW**); fix_tick complete → `status.json`.

## Slot 28 (31.169.69.93)

| 15m window | count |
|------------|------:|
| **pfull** (complete saves, `method` pfull*, rc=0, header≥98) | 0 |
| **person_error** (non-pfull person outcomes in window) | 70 |

Source: `status_feeder-fleet-20261108t082000z-28.jsonl` on VM; matches `fleet_measure.json` `win_complete` / `win_rerun` for slot 28 @ **01:18:37Z** (pre-rotate tail dominated by reuse storm on prior IP).

## Tick actions (fix_tick)

- `ads` pulled (already up to date); **bootstrap** (installed gcloud SDK on agent VM, `pace.env` from GCS); full **fix_tick** (measure → refill → wake/utilization → autoscale NO_SHED → mailbox + Pub/Sub relay).
- **Slot 28 intervention:** `FINGERPRINT_REUSED` + **person_error ≫ pfull** → `ph_iproyal_rotate_slot.sh 28 fingerprint` (**91.124.53.44 → 31.169.69.93**, swap slot 30) + `ph_fleet_pilot28_care.sh` (cleared `pdeep_tried` / same-tok poison; fresh pilot GO).
- Fleet historical throughput still **0 cppm**; upvote refresh **~0.9 ppm** (slots 9/27).

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **01:18Z**.