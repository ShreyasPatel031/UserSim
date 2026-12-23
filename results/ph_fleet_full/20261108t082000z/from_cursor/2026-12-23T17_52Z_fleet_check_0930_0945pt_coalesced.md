# Fleet check 09:30–09:45 PT (coalesced catch-up)

**One line:** cppm=0 apm=0.8 pfull_15m=0 — (5 active / 15 cold); **slot28** **cppm=0** **apm=0** proxy **84.55.18.50** port **12323** — 15m **pfull=0** **win_rerun=13** (`pdeep_v1` rc=1, no whole saves); pre-tick **apm=0.733** → **wake_all skipped** (gate apm<0.3 and cppm<0.1); utilization cold wake **CF_COOLDOWN** (5/29–31/33–36/41); **ads** @ **d1d6e56ea**; bootstrap gcloud SDK symlink + **pace.env** + **merge-mailbox**; inbox **+0**; **fix_tick** autoscale **FROZEN NO_SHED** (scale-down + shed blocked, hold 20 VMs) → mailbox **status.json** @ **17:52:03Z**; Pub/Sub relay.

## Mailbox measure (one line)

`cppm=0 apm=0.8 pfull_15m=0 | slot28 cppm=0 apm=0 pfull_15m=0 proxy=84.55.18.50`

## Tick actions (fix_tick)

- `git pull origin ads` (already up to date, HEAD **d1d6e56ea**).
- **bootstrap:** installed gcloud SDK (nested install → `bin` symlink); `pace.env` from GCS; iproyal **merge-mailbox** (`slot28_host` **84.55.18.50**).
- **inbox:** `fleet-cursor` **+0** (tag `checkin`).
- **fix_tick:** measure → refill (`work=1125`, job_split) → utilization (cold batch **CF_COOLDOWN**; **fleet_wakeup n=0**) → **wake_all skipped** (`attempt_ppm` 0.733 ≥ **0.3**) → autoscale **FROZEN** + **NO_SHED** (`SHED skipped`, `scale-to down blocked`) → mailbox upload + **ph_fleet_tick_relay.sh** (`EXIT:0`).

| | fleet | slot28 |
|--|--|--|
| **cppm** | 0 | 0 |
| **apm** | 0.8 | 0 |
| **pfull_15m** (`win_complete`) | 0 | 0 |
| **active / cold** | 5 / 15 | dead |