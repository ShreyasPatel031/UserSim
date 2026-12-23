# Coalesced fleet check (REPAIR_LIST 20261223T0120Z + 0050Z) — 01:20–02:00Z

**One line:** fleet **cppm=0** **apm=5.87** (5 active / 15 cold); **slot28** **cppm=0** **apm=0.07** proxy **84.55.18.50** port 12323 — was **cf_wall** on **31.169.69.93**; **REPAIR_LIST** applied **5974** queue lines; **ACK** population **messageId=22972879283676920**; **fix_tick** autoscale **FROZEN NO_SHED**; **pilot28_care** + supervisor **ONLY_SLOTS=28**; mailbox **status.json** @ **02:00Z**.

## Population REPAIR_LIST

| Field | Value |
|-------|--------|
| Tag | **20261223T0120Z** (+ stamp **20261223T0050Z**) |
| Requeue → `fleet_work_queue` | **5974** lines |
| FORCE refill | complete **93,637**, work **5369** |
| ACK flags | `vm_after_block` provenance_only, no rotate-from-flag; **0** whole saves held per Population |

Pub/Sub relay: `ACK REPAIR_LIST tag=20261223T0120Z` (repair_list script).

## Slot 28

| | Before care | Post measure @ **02:02Z** |
|---|--:|--:|
| State | **cf_wall** (walls on **31.169.69.93**) | **active** |
| Proxy | 31.169.69.93 | **84.55.18.50** (off **31.169.0.0/16**) |
| 15m apm / cppm | — | **0.07** / **0** |

Interventions: `IPROYAL_QUARANTINE_SUBNETS` **31.169.*** /16 in assignments state → `ph_iproyal_rotate_slot.sh 28 cf_wall` → `ph_fleet_pilot28_care.sh` → `ONLY_SLOTS=28` `ph_fleet_roll_supervisor_only.sh`.

## Tick actions

- `ads` pulled; **bootstrap** (gcloud SDK + `pace.env`).
- `ph_fleet_population_repair_list.sh` + `ensure_cq` (`completion_queue_20261201T0901Z.txt`).
- Full **fix_tick** with **FLEET_AUTOSCALE_FROZEN=1** / **NO_SHED** (shed blocked in `autoscale_tick.log`).
- **Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **02:00Z**.