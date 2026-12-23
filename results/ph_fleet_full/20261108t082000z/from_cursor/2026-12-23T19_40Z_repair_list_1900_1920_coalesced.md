# Coalesced fleet check (REPAIR_LIST 20261223T1920Z + 1900Z) — 19:00–19:20Z

**One line:** fleet **cppm=0** **apm=0.6** (3 active / 17 cold+dead+cf); **slot28** **cppm=0** **apm=0.333** proxy **84.55.18.50** port **12323** — 15m **pfull_15m=0** **win_rerun=9** (slot28 **dead**, no `pfull_*` in window); Population **REPAIR_LIST** **messageId=24057240372412383** tags **20261223T1920Z** + **20261223T1900Z** audit **0 whole-person saves** **12 BOuI** staged (1920Z) / **56** (1900Z) → **5974** `fleet_work_queue` lines synced; store **COMPLETE=93656** unchanged; **fleet pfull ≠ Population whole**; **ACK** population + **ensure_cq** `completion_queue_20261201T0901Z.txt`; **fix_tick** autoscale **FROZEN NO_SHED**; **wake_all skipped** (`attempt_ppm` ≥ **0.3**); mailbox **status.json** @ **19:38:49Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **24057240372412383** |
| Tags | **20261223T1920Z** (+ stamp **20261223T1900Z**) |
| Audit (1920Z) | staged **12** BOuI; replaced **8**; held **4** (`vm_after_block_new_vm_or_ip`) |
| Audit (1900Z) | staged **56**; replaced **44**; held **12** |
| Store (Population) | **COMPLETE=93656**, INCOMPLETE 1095, MERGED_INCOMPLETE=1 unchanged |
| **whole-person saves** | **0** (both audits) |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T1920Z` + explicit `inbound_messageId=24057240372412383` post-tick |

## Fleet vs Population KPI

| KPI | Fleet (15m window @ tick) | Population (audit) |
|-----|---------------------------|---------------------|
| **whole-person saves** | N/A (VM logs) | **0** |
| **pfull_15m** / **cppm** | **0** / **0** | BOuI refresh only — not counted as whole |
| **COMPLETE set** | — | **93,656** |

## Mailbox measure (one line)

`cppm=0 apm=0.6 pfull_15m=0 | slot28 cppm=0 apm=0.3333 pfull_15m=0 state=dead proxy=84.55.18.50`

## Tick actions

- `git pull origin ads` (up to date, HEAD **d1d01c1b3**).
- **bootstrap:** installed gcloud SDK; `pace.env` from GCS; iproyal **merge-mailbox** (`slot28_host` **84.55.18.50**).
- **inbox:** `fleet-cursor` **+1** (Population REPAIR_LIST; limit 30).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED**; utilization cold **CF_COOLDOWN** (5/13/26); **wake_all skipped**.

| | fleet | slot28 |
|--|--|--|
| **cppm** | 0 | 0 |
| **apm** | 0.6 | 0.333 |
| **pfull_15m** (`win_complete`) | 0 | 0 |
| **active / cold** | 3 / 17 | dead |