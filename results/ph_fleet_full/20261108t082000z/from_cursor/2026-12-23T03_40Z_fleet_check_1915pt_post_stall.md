# Post-stall fleet check (7:15 PM PT) — 03:15–03:40Z

**One line:** fleet **cppm=0** **apm=17.53** (4 active / 16 cold); **slot28** **cppm=0** **apm=5.2** proxy **84.55.18.50** port 12323 — 15m **pfull=0** **person_error=78** (`win_rerun`; `pdeep_v1` rc=1, no whole saves); **ads** @ **6992c05d0**; bootstrap **`merge-mailbox`** (`slot28_host` **84.55.18.50**, `quarantine_prefix16` **31.169**); full **fix_tick** (wake 29–43, autoscale **NO_SHED** shed blocked) → mailbox **status.json** + **iproyal_assignments.json** @ **03:37Z**; Pub/Sub relay.

## Slot 28 (84.55.18.50)

| 15m window | count |
|------------|------:|
| **pfull** (`win_complete`) | 0 |
| **person_error** (`win_rerun`) | 78 |

Source: `fleet_measure.json` @ **2026-12-23T03:37:05Z**; slot **active** `batch=true`, **walls=0** (pulling; errors dominate completes).

## Tick actions

- `git pull origin ads` (HEAD **6992c05d0**); gcloud SDK installed on agent VM; **bootstrap** `pace.env` + **`ph_iproyal_assignments.py merge-mailbox`**.
- **fix_tick:** measure → refill (`work=1126`, job_split) → dead-slot wake → utilization/autoscale → mailbox upload + **ph_fleet_tick_relay.sh**.
- Fleet historical **0 cppm**; upvote refresh **~2.2 ppm** (slots 9/27; several refresh VMs cold/dead post-wake).