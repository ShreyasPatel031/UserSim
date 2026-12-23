# Fleet check 07:45–08:00 PT (coalesced catch-up)

**One line:** cppm=0 apm=0.333 pfull_15m=0 dead=14 productive=4 — slots13_26 **slot13** `cf_wall` apm=0.133 win_r=2 | **slot26** `cf_wall` apm=0.067 win_r=1; **slot28** cppm=0 apm=0.133 proxy **84.55.18.50** — 15m pfull=0 person_err fleet-wide win_r=5; pre-tick apm=0.667 → **no wake_all** (gate apm<0.2); utilization cold **CF_COOLDOWN** batch; **ads** @ **cc904e166**; bootstrap gcloud SDK + **pace.env** + merge-mailbox; inbox **+2** (stall-wake ACK, not Population REPAIR_LIST); **fix_tick** autoscale **FROZEN NO_SHED** (shed + scale-down blocked) → mailbox **status.json** @ **16:14:30Z**; Pub/Sub relay.

## Mailbox measure (one line)

`cppm=0 apm=0.333 pfull_15m=0 dead=14 productive=4 slots13_26=13:cf_wall/0.133/2r 26:cf_wall/0.067/1r`

## Tick actions (fix_tick)

- `git pull origin ads` (already up to date, HEAD **cc904e166**).
- **bootstrap:** installed gcloud SDK (symlink fix); `pace.env` from GCS; iproyal **merge-mailbox** (`slot28_host` **84.55.18.50**).
- **inbox:** `fleet-cursor` **+2** (tag `fleet-0745-0800pt`; fleet-stall-wake throughput-flat @ 15:46Z + self-ACK @ 15:57Z).
- **fix_tick:** measure → refill → utilization (**CF_COOLDOWN** on cold wake attempts; **fleet_wakeup n=0**) → **wake_all skipped** (`attempt_ppm` 0.667 > **0.2**; no `fleet_wake_all.log`) → autoscale **FROZEN** + **NO_SHED** → mailbox upload + **ph_fleet_tick_relay.sh** (`EXIT:0`).

| | fleet | slot28 |
|--|--|--|
| **cppm** | 0 | 0 |
| **apm** | 0.333 | 0.133 |
| **pfull_15m** (`win_complete`) | 0 | 0 |
| **active / cold** | 4 / 16 | active |