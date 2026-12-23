# Coalesced fleet check (REPAIR_LIST 20261223T0420Z + 0350Z) — 03:50–04:20Z

**One line:** fleet **cppm=0** **apm=7.333** (6 active / 14 cold); **slot28** **cppm=0.0** **apm=3.8** proxy **84.55.18.50** port 12323 — 15m **pfull=0** **person_error=57** (`win_rerun`; state=active); Population **REPAIR_LIST** **messageId=24045226710999807** tags **20261223T0420Z** + **20261223T0350Z** → **5974** `fleet_work_queue` lines synced; **ACK** population + **ensure_cq** `completion_queue_20261201T0901Z.txt`; **fix_tick** autoscale **FROZEN NO_SHED**; mailbox **status.json** @ **04:42Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Inbound `messageId` | **24045226710999807** |
| Tags | **20261223T0420Z** (+ stamp **20261223T0350Z**) |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5,369** |
| Pub/Sub relay | `ACK REPAIR_LIST tag=20261223T0420Z` + explicit `inbound_messageId=24045226710999807` |

## Tick actions

- `ads` pulled; **bootstrap** (gcloud SDK + `pace.env` from GCS; `merge-mailbox` **slot28_host=84.55.18.50**).
- `ph_fleet_population_repair_list.sh` + **ensure_cq** (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED** (`SHED skipped`, scale-down blocked in `autoscale_tick.log`); wake **slot26** + **slot28**.

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **04:42Z**; `iproyal_assignments.json` uploaded.