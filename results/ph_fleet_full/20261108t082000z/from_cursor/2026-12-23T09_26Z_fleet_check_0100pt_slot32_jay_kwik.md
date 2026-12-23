# Fleet check 1:00 AM PT — 09:10–09:26Z (post first pfull **jay_kwik** slot32)

**One line:** fleet **cppm=0** **apm=1.067** (5 active / 15 cold); **slot32** **cppm=0** **apm=0.067** proxy **31.169.69.93** port **12323** — milestone **jay_kwik** **pfull_v1 rc=0** @ **09:04:31Z** (header **99%**); 15m **pfull=0** at tick close (`win_complete`; jay_kwik aged out); **win_rerun=1** (`jakecrump` HTTP 429); **ads** @ **fd5261493**; bootstrap **gcloud SDK** + **pace.env**; **fix_tick** autoscale **FROZEN NO_SHED** (scale-down blocked) → mailbox **status.json** + **iproyal_assignments.json** @ **09:25:48Z**; Pub/Sub relay.

## Report (tick close)

| Field | Fleet | Slot 32 |
|-------|------:|--------:|
| **cppm** (`complete_ppm`) | 0 | 0 |
| **apm** (`attempt_ppm`) | 1.067 | 0.0667 |
| **pfull_15m** (`win_complete`) | 0 | 0 |
| **productive_vms** | 5 | — |
| **state** | — | `active` |
| **pdeep_list** (handles, n) | work **1126** / queue **1128** | **70** |

**rc=0 pfull handles (15m window @ 09:25Z):** _(none — prior save **jay_kwik** @ 09:04Z outside window)_

**Milestone (pre-tick / window edge):** `jay_kwik` **rc=0** `method=pfull_v1` **bytes=159404069** **gql=15** **port=12323** on **feeder-fleet-20261108t082000z-32**.

**Slot32 pdeep_list head:** `alchemist_studio`, `jakecrump`, `realvladgolub`, `fmerian`, `orchyan`, `alex_egorov`, `aaronoleary`, `stanislasw` (70 total).

## Tick actions

- `git pull origin ads` (HEAD **fd5261493**); **bootstrap** `pace.env` from GCS.
- **inbox:** `fleet-cursor` **0** new (tag `fleet-0100pt`).
- **fix_tick:** measure (09:15Z saw slot32 **win_complete=1** from jay_kwik) → refill → utilization → **wake_all** (**slot32 ok**) → autoscale **FROZEN** + **NO_SHED** → mailbox upload + **ph_fleet_tick_relay.sh**.

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` **2026-12-23T09:25:48Z** (`complete_ppm_15m=0`, `attempt_ppm_15m=1.067`).