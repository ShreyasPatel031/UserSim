# Coalesced fleet check (3:30 + 3:45 PM PT) — 23:45–00:00Z

**One line:** fleet **cppm=0** **apm=5.93** (3 active / 17 cold); **slot28** **cppm=0** **apm=4.47** proxy **91.124.53.44** port 12323 — 15m **pfull=0** **person_error=67** (`win_rerun`; all `pdeep_v1` rc=1); run log **FINGERPRINT_REUSED** + phsuper **same_tok_retry** on boot GO after IPRoyal rotate 23:46Z; fix_tick complete → `status.json`.

## Slot 28 (91.124.53.44)

| 15m window | count |
|------------|------:|
| **pfull** (complete saves, `method` pfull*, rc=0, header≥98) | 0 |
| **person_error** (non-pfull person outcomes in window) | 67 |

Source: `status_feeder-fleet-20261108t082000z-28.jsonl` on VM; matches `fleet_measure.json` `win_complete` / `win_rerun` for slot 28 @ **00:10:47Z**.

## Tick actions (fix_tick)

- `ads` pulled (already up to date); bootstrap + full **fix_tick** (measure → refill → wake → utilization → autoscale blocked NO_SHED → mailbox + Pub/Sub relay).
- IPRoyal block rotate wave ~**23:46Z** reassigned slot 28 to **91.124.53.44** (`sustained_block`).
- Fleet historical throughput still **0 cppm**; upvote refresh **~0.4 ppm** (slot 27 primary).

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated this tick.