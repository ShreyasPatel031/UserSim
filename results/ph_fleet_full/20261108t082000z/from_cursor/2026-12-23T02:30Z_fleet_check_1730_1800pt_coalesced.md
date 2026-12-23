# Coalesced fleet check (5:30 + 6:00 PM PT) — post-stall — 01:30–02:00Z

**One line:** fleet **cppm=0** **apm=11.13** (5 active / 15 cold); **slot28** **cppm=0** **apm=6.93** proxy **84.55.18.50** port 12323 — 15m **pfull=0** **person_error=104** (`win_rerun`; `pdeep_v1` rc=1, no whole saves); **slot13** **cppm=0** **apm=0** was **dead** on **108.165.9.124** → **IPRoyal rotate `dead`** **02:14Z** to **95.173.52.69** (swap **29**); post-rotate **cf_wall**; fix_tick complete → `status.json` **02:29Z**.

## Slot 28 (84.55.18.50)

| 15m window | count |
|------------|------:|
| **pfull** (complete saves, `method` pfull*, rc=0, header≥98) | 0 |
| **person_error** (non-pfull person outcomes in window) | 104 |

Source: `fleet_measure.json` @ **02:28:38Z**; VM metadata confirms sticky **84.55.18.50** (post–**REPAIR_LIST** / **cf_wall** care from prior window).

## Slot 13 (108.165.9.124 → 95.173.52.69)

| | Pre-tick | Post rotate + fix_tick @ **02:28Z** |
|---|--:|--:|
| State | **dead** (`batch=false`, age ~2.5h) | **cf_wall** (fresh walls in 15m window after phsuper restart) |
| Proxy | **108.165.9.124** | **95.173.52.69** (`ph_iproyal_rotate_slot.sh 13 dead`, swapped **29**) |
| 15m pfull / person_error | 0 / 0 | 0 / 0 |

## Tick actions (fix_tick)

- `ads` pulled (already up to date); **bootstrap** (gcloud SDK on agent VM, `pace.env` from GCS; scraped live `iproyal.pool` for rotate).
- **Slot 13:** rotate off dead **108.165.9.124** before tick (cooldown ok).
- Full **fix_tick** (measure → refill → wake → utilization → autoscale **FROZEN NO_SHED** → mailbox + Pub/Sub relay).
- Fleet historical throughput still **0 cppm**; upvote refresh **~3.6 ppm** (slots **9/27**).

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` updated **02:29:01Z**.