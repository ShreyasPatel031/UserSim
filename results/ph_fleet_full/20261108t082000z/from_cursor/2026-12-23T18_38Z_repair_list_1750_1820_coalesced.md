# Coalesced fleet check (REPAIR_LIST 20261223T1820Z + 1750Z) — 17:50–18:20Z

**One line:** fleet **cppm=0.2** **apm=1.533** (5 active / 15 cold); **slot28** **cppm=0.2** **apm=0.933** proxy **84.55.18.50** port **12323** — 15m **pfull_15m=3** **win_rerun=11** (slot28 sole **pfull** producer); Population **REPAIR_LIST** **messageId=24042437085498163** tags **20261223T1820Z** + **20261223T1750Z** audit **0 whole-person saves** **96 BOuI** staged (1820Z) → **5974** `fleet_work_queue` lines synced; store **COMPLETE=93656** (Population); **ACK** population + **ensure_cq** `completion_queue_20261201T0901Z.txt`; **fix_tick** autoscale **FROZEN NO_SHED**; **wake_all skipped** (`attempt_ppm` ≥ **0.3**); mailbox **status.json** @ **18:36:02Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **24042437085498163** |
| Tags | **20261223T1820Z** (+ stamp **20261223T1750Z**) |
| Audit (1820Z) | staged **96** BOuI refreshes; replaced **77**; held **19**; **0 whole-person saves** |
| Audit (1750Z) | staged **18**; replaced **11**; held **7** |
| Store (Population) | **COMPLETE=93656**, INCOMPLETE 1095, MERGED_INCOMPLETE=1 unchanged |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T1820Z` (repair_list script) + explicit `inbound_messageId=24042437085498163` post-tick |

## Fleet vs Population KPI

| KPI | Fleet (15m window @ tick) | Population (audit) |
|-----|---------------------------|---------------------|
| **whole-person saves** | N/A (VM logs) | **0** |
| **pfull_15m** / **cppm** | **3** / **0.2** | BOuI refresh only — not counted as whole |
| **COMPLETE set** | — | **93,656** |

## Mailbox measure (one line)

`cppm=0.2 apm=1.533 pfull_15m=3 | slot28 cppm=0.2 apm=0.9333 pfull_15m=3 proxy=84.55.18.50`

## Tick actions

- `git pull origin ads` (already up to date, HEAD **6905d7acb**).
- **bootstrap:** installed gcloud SDK (nested install → `bin` symlink); `pace.env` from GCS; iproyal **merge-mailbox** (`slot28_host` **84.55.18.50**).
- **inbox:** `fleet-cursor` **+1** (Population REPAIR_LIST; limit 30).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED**; utilization **wakeup slot=13**; **wake_all skipped** (gate **attempt_ppm** ≥ **0.3**).

| | fleet | slot28 |
|--|--|--|
| **cppm** | 0.2 | 0.2 |
| **apm** | 1.533 | 0.933 |
| **pfull_15m** (`win_complete`) | 3 | 3 |
| **active / cold** | 5 / 15 | active |