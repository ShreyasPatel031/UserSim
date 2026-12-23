# Coalesced fleet check (REPAIR_LIST 20261223T1621Z + 1550Z) — 15:50–16:21Z

**One line:** fleet **cppm=0.067** **apm=1.0** (4 active / 16 cold); **slot28** **cppm=0.067** **apm=0.933** proxy **84.55.18.50** port 12323 — 15m **pfull_15m=1** **win_rerun=14** (slot28 sole **pfull** producer); Population **REPAIR_LIST** **messageId=22975133366486300** tags **20261223T1621Z** + **20261223T1550Z** audit **0 whole-person saves** **73 BOuI** staged → **5974** `fleet_work_queue` lines synced; store **COMPLETE=93653** (Population); **fleet pfull ≠ Population whole** (rolling VM `pfull_*` vs merge/audit BOuI); **ACK** population + **ensure_cq** `completion_queue_20261201T0901Z.txt`; **fix_tick** autoscale **FROZEN NO_SHED**; **FLEET_SKIP_WAKEUP_SLOTS=28**; mailbox **status.json** @ **16:37:29Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **22975133366486300** |
| Tags | **20261223T1621Z** (+ stamp **20261223T1550Z**) |
| Audit (1621Z) | staged **73** BOuI refreshes; replaced **58**; held **15**; **0 whole-person saves** |
| Audit (1550Z) | staged **21**; replaced **14**; held **7** |
| Store (Population) | **COMPLETE=93653**, INCOMPLETE 1097, MERGED_INCOMPLETE=1 unchanged |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T1621Z` (repair_list script) + explicit `inbound_messageId=22975133366486300` post-tick |

## Fleet vs Population KPI

| KPI | Fleet (15m window @ tick) | Population (audit) |
|-----|---------------------------|---------------------|
| **whole-person saves** | N/A (VM logs) | **0** |
| **pfull_15m** / **cppm** | **1** / **0.067** | BOuI refresh only — not counted as whole |
| **COMPLETE set** | — | **93,653** |

## Tick actions

- `ads` pulled (already up to date); **bootstrap** (installed gcloud SDK symlink fix; `pace.env` from GCS; iproyal **merge-mailbox**, `slot28_host` **84.55.18.50**).
- **inbox** `fleet-cursor` **+1** (Population REPAIR_LIST; limit 30).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED**; utilization wake **n=0** (cold batch **CF_COOLDOWN**); **slot28** excluded via **`FLEET_SKIP_WAKEUP_SLOTS`** in `fleet_posture.env`.

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **16:37:29Z**; `iproyal_assignments.json` uploaded.