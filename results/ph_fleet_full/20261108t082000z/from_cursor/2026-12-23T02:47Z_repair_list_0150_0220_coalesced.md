# Coalesced fleet check (REPAIR_LIST 20261223T0220Z + 0150Z) — 01:50–02:20Z

**One line:** fleet **cppm=0** **apm=8.8** (4 active / 16 cold); **slot28** **cppm=0** **apm=2.0** proxy **31.169.69.93** port 12323 — 15m **pfull=0** **person_error=30** (`win_rerun`; all `pdeep_v1` rc=1); Population **REPAIR_LIST** **messageId=24040494220997385** tags **20261223T0220Z** + **20261223T0150Z** audit **staged=58** **whole=0** → **5974** `fleet_work_queue` lines synced; **ACK** population + **ensure_cq** `completion_queue_20261201T0901Z.txt`; **fix_tick** autoscale **FROZEN NO_SHED**; mailbox **status.json** @ **02:47Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **24040494220997385** |
| Tags | **20261223T0220Z** (+ stamp **20261223T0150Z**) |
| Audit (Population) | **58** staged, **0** whole held |
| Requeue → `fleet_work_queue` | **5974** lines (canonical `requeue.txt`) |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T0220Z` (+ explicit inbound_messageId ACK post-tick) |

## Tick actions

- `ads` pulled; **bootstrap** (gcloud SDK + `pace.env` from GCS).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (repoint **20261117T1919Z → 20261201T0901Z**, seed pdeep lists; supervisor roll SSH_FAIL — CQ fix blob written).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED** (`SHED skipped (FLEET_AUTOSCALE_NO_SHED=1)` in `autoscale_tick.log`).
- **Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **02:47Z**.