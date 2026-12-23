# Coalesced fleet check (7:30 + 7:45 PM PT) — 03:30–04:06Z

**One line:** fleet **cppm=0** **apm=17.47** (4 active / 16 cold); **slot28** **cppm=0** **apm=4.67** proxy **84.55.18.50** port 12323 — 15m **pfull=0** **person_error=70** (`win_rerun`; all `pdeep_v1` rc=1, no whole saves); **ads** @ **33c0be0f3**; bootstrap **merge-mailbox** (`slot28_host` **84.55.18.50**); full **fix_tick** (wake incl. slot28 → **dead** post-boot, autoscale **FROZEN NO_SHED**) + post-tick **pilot28_care** (`pdeep_test_list` **n=71** `skipped_done=0` @ **04:08Z**; remeasure **cf_wall**, walls=5); mailbox **status.json** + **iproyal_assignments.json** @ **04:09Z**; Pub/Sub relay.

## Slot 28 (84.55.18.50)

| 15m window (@ fix_tick end **04:05:54Z**) | count |
|-------------------------------------------|------:|
| **pfull** (`win_complete`) | 0 |
| **person_error** (`win_rerun`) | 70 |

Post-**pilot28_care** remeasure (**04:09:16Z**): **cf_wall**, **pfull=0**, **person_error=20** (window rolls during care).

## Tick actions (fix_tick)

- `git pull origin ads` (already up to date); gcloud SDK installed on agent VM; **bootstrap** `pace.env` + **`ph_iproyal_assignments.py merge-mailbox`**.
- **fix_tick:** measure → refill → upvote recover → dead-slot **wake_all** (slot28 booted then marked **dead** age ~640s) → utilization → autoscale **NO_SHED** (`SHED skipped` in `autoscale_tick.log`) → mailbox + **ph_fleet_tick_relay.sh**.
- **Slot 28:** **person_error ≫ pfull** + dead after wake → **pilot28_care** (cleared `pdeep_tried` / same-tok; fresh pilot GO on **84.55.18.50**).
- Fleet historical **0 cppm**; upvote refresh **~0.33–1.0 ppm** (slots 9/27).

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **04:09Z**.