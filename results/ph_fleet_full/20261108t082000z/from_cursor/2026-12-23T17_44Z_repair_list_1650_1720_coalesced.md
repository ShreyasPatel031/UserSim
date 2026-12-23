# Coalesced fleet check (REPAIR_LIST 20261223T1720Z + 1650Z) — 16:50–17:20Z

**One line:** fleet **cppm=0** **apm=0.6** (6 active / 14 cold); **slot28** **cppm=0** **apm=0** proxy **84.55.18.50** port 12323 — 15m **pfull_15m=0** **win_rerun=9** (dead, **walls=9**); Population **REPAIR_LIST** **messageId=24054046052327934** tags **20261223T1720Z** + **20261223T1650Z** audit **0 whole-person saves** (BOuI refresh only) → **5974** `fleet_work_queue` lines synced; store **COMPLETE=93656** (Population); **ACK** population (script + explicit **inbound_messageId** post-tick) + **ensure_cq** `completion_queue_20261201T0901Z.txt`; **fix_tick** autoscale **FROZEN NO_SHED**; **FLEET_SKIP_WAKEUP_SLOTS=28**; mailbox **status.json** **437** lines @ **17:43:51Z** (**83** GCS objects under `from_cursor/`).

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **24054046052327934** |
| Tags | **20261223T1720Z** (+ stamp **20261223T1650Z**) |
| Audit (1720Z) | staged **23** BOuI; replaced **16**; held **7** |
| Audit (1650Z) | staged **82**; replaced **64**; held **18** |
| Whole-person saves | **0** (both audits; BOuI refresh only) |
| Store (Population) | **COMPLETE=93656**, INCOMPLETE 1095, MERGED_INCOMPLETE=1 unchanged |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T1720Z` (repair_list script) + explicit `inbound_messageId=24054046052327934` post-tick |

## Fleet vs Population KPI

| KPI | Fleet (15m window @ tick) | Population (audit) |
|-----|---------------------------|---------------------|
| **whole-person saves** | N/A (VM logs) | **0** |
| **pfull_15m** / **cppm** | **0** / **0** | BOuI refresh only — not counted as whole |
| **COMPLETE set** | — | **93,656** |

## Tick actions

- `ads` pulled (**d1d6e56ea**); **bootstrap** (nested gcloud SDK symlink → `/home/ubuntu/google-cloud-sdk/bin`; `pace.env` from GCS; iproyal **merge-mailbox**, `slot28_host` **84.55.18.50**).
- **inbox** `fleet-cursor` **+1** (Population REPAIR_LIST; limit **30**).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED**; utilization wake **n=0** (cold batch **CF_COOLDOWN**); post-wake **apm=0.6**.

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **17:43:51Z** (**437** lines); `iproyal_assignments.json` uploaded.