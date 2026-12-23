# Fleet check 11:45–12:00 PT (coalesced catch-up)

**One line:** cppm=0 apm=0.067 pfull_15m=0 dead=15 — (3 active / 17 cold); **slot28** **cppm=0** **apm=0** proxy **84.55.18.50** port **12323** — post-util cold batch → **dead=15**; **wake_all skipped** (gate **apm&lt;0.15** and **dead&gt;10**: pre-util **apm=0** **dead=7**); utilization **wakeup slot=5** + **CF_COOLDOWN** (**fleet_wakeup n=0**); **ads** + **fix_tick wake gate** (`FLEET_WAKE_MAX_ATTEMPT_PPM=0.15`, `FLEET_WAKE_MIN_DEAD=10`); bootstrap gcloud SDK nested symlink + **`pace.env`** + **merge-mailbox**; inbox **+1** (stall-wake ACK `fleet-1145-1200pt`); **fix_tick** autoscale **FROZEN NO_SHED** (shed + scale-down blocked) → mailbox **status.json** @ **20:06:45Z**; Pub/Sub relay.

## Mailbox measure (one line)

`cppm=0 apm=0.067 pfull_15m=0 dead=15`

## Tick actions (fix_tick)

- `git pull origin ads` (already up to date, base **6b6f5d4aa**); **wake gate** in `ph_fleet_fix_tick.sh`: **wake_all** only when `attempt_ppm < 0.15` **and** `dead > 10`.
- **bootstrap:** installed gcloud SDK (nested install → `bin` symlink); `pace.env` from GCS; iproyal **merge-mailbox** (`slot28_host` **84.55.18.50**).
- **inbox:** `fleet-cursor` **+1** (tag `fleet-1145-1200pt`; stall-wake ACK @ 19:58Z).
- **fix_tick:** measure → stall_wake → refill (`work=1126`, job_split) → utilization (**wakeup slot=5**, **CF_COOLDOWN**) → **wake_all skipped** (pre-util **dead=7** ≤ **10**) → autoscale **FROZEN** + **NO_SHED** → mailbox upload + **ph_fleet_tick_relay.sh** (`EXIT:0`).