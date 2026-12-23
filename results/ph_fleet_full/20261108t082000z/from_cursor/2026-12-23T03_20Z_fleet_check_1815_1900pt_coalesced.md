# Coalesced fleet check (6:15–7:00 PM PT) — 02:15–03:00Z

**One line:** fleet **cppm=0** **apm=0** (1 active / 19 cold+stale); **slot28** **cppm=0** **apm=0** proxy **84.55.18.50** port 12323 — 15m **pfull=0** **person_error=0** (`win_rerun`; **cf_wall**, walls=5); **ads** pulled; cherry-picked **`quarantine_prefix16`** (`cursor/slot28-repin-1650`); bootstrap **`merge-mailbox`** keeps slot28 off **31.169/16** (assignments **84.55.18.50**, `quarantine_prefix16.31.169`); **fix_tick** autoscale **FROZEN NO_SHED**; mailbox **status.json** + **iproyal_assignments.json** @ **03:19Z**.

## Code / bootstrap

| Item | Action |
|------|--------|
| Branch | `cursor/slot28-repin-1650` → cherry-pick **`quarantine_prefix16`** onto `cursor/slot28-bootstrap-repin-e6ee` |
| Bootstrap | `ph_iproyal_assignments.py merge-mailbox` — reject **31.169** on pinned slot **28**; repin from pool when GCS stale |
| Assignments @ tick | slot **28** host **84.55.18.50** (not **31.169.x**) |

## Slot 28 (84.55.18.50)

| Metric | 15m window |
|--------|------------|
| **pfull** (`win_complete`) | 0 |
| **person_error** (`win_rerun`) | 0 |
| State | **cf_wall** (egress/account walls; ledger IP correct) |

## Tick actions

- `ads` pulled (up to date); gcloud SDK + **bootstrap** (`pace.env`, assignments merge).
- Full **fix_tick** (measure → refill → wake/utilization → autoscale **NO_SHED** → mailbox + Pub/Sub relay).
- **Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` and **iproyal_assignments.json** updated **03:19Z**.