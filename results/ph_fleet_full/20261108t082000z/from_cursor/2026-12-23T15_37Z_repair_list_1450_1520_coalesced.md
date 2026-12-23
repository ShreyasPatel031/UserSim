# Coalesced fleet check (REPAIR_LIST 20261223T1520Z + 1450Z) — 14:50–15:20Z

**One line:** fleet **cppm=0** **apm=0.2** (3 active / 16 cold); **slot28** **cppm=0** **apm=0.133** proxy **84.55.18.50** port 12323 — 15m **pfull=0** **person_error=3** (`win_rerun`; state=active); Population **REPAIR_LIST** **messageId=24054112996671474** tags **20261223T1520Z** + **20261223T1450Z** audits **0 whole-person saves** (BOUI refresh only); store **COMPLETE 93,653**; → **5974** `fleet_work_queue` lines synced; **ACK** population (fleet **pfull_15m** ≠ Population **whole**); **fix_tick** autoscale **FROZEN NO_SHED**; mailbox **status.json** @ **15:37:10Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **24054112996671474** |
| Tags | **20261223T1520Z** (+ stamp **20261223T1450Z**) |
| Population audits | **1520Z:** staged 25 BOUI upvote refreshes, replaced 18, held 7; **1450Z:** staged 61, replaced 47, held 14; **0 new people, 0 whole-person saves** |
| Store (Population) | **COMPLETE 93,653**, INCOMPLETE 1,098, MERGED_INCOMPLETE=1 unchanged |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T1520Z` + explicit inbound_messageId ACK **15:37Z** |

**Fleet vs Population KPI:** Fleet **cppm** / **pfull_15m** count rolling 15m `pfull_*` saves on VM status logs (`ph_fleet_measure.py`). Population **whole** is merge into the store from `audit_*.tsv`. This batch was **BOUI refresh only** — fleet can show transient `pfull_*` on VMs while Population reports **0 whole-person** merges.

## Report (tick close @ 15:36:47Z measure / 15:37:10Z mailbox)

| Field | Value |
|-------|------:|
| **cppm** (`complete_ppm`) | 0 |
| **apm** (`attempt_ppm`) | 0.2 |
| **pfull_15m** (`win_complete`) | 0 |
| **person_err** (`win_rerun`) | 3 (slots **9**, **28** + fleet sum) |
| **upvote_refresh_ppm_15m** | 0.467 |

## Tick actions

- `git pull origin ads` (HEAD **186762402**); **bootstrap** (installed gcloud SDK on agent VM, `pace.env` from GCS, `merge-mailbox`).
- **inbox:** `fleet-cursor` **+1** (limit 30; tag `fleet-1529pt`; Population **REPAIR_LIST** `20261223T1520Z` + `20261223T1450Z`).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED**; utilization recover + wake_all pass.

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` **2026-12-23T15:37:10Z** (`complete_ppm_15m=0`, `attempt_ppm_15m=0.2`, `upvote_refresh_ppm_15m=0.467`).