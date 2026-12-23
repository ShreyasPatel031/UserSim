# Fleet check 3:30 AM PT — 11:38–11:44Z

**One line:** cppm=0.067 apm=0.2 pfull_15m=1 population_whole_audit_15m_unknown=0 person_err=2 — (4 active / 16 cold); **jay_kwik RCA:** fleet **cppm** is a rolling **15m** `pfull_*` window on VM status logs; Population **whole** is merge/audit on staged JSON (0820Z–1120Z audits: **0 whole-person saves** despite **jay_kwik** `pfull_v1 rc=0` @ 09:04Z slot32 — aged out of fleet window @ tick close, not merged as Population whole); **ads** @ **f72a15acc**; bootstrap + inbox **REPAIR_LIST** `20261223T1120Z`; **fix_tick** autoscale **FROZEN NO_SHED** → mailbox **status.json** @ **11:44:11Z**; Pub/Sub relay.

## Report (tick close @ 11:43:48Z measure / 11:44:11Z mailbox)

| Field | Value |
|-------|------:|
| **cppm** (`complete_ppm`) | 0.067 |
| **apm** (`attempt_ppm`) | 0.2 |
| **pfull_15m** (`win_complete`) | 1 (slot **26**) |
| **person_err** (`win_rerun`) | 2 (slots **26**, **28**) |
| **population_whole_audit_15m_unknown** | 0 (no `audit_*.tsv` rows with `staged_utc` in last 15m; Population **1120Z** batch: **0** whole-person merges, **1** held `vm_evasion_or_unknown` outside rolling 15m) |

**jay_kwik RCA (Population vs fleet KPI):** Fleet counts `method=pfull_*` + `header_pct≥98` in the last 15 minutes per slot (`ph_fleet_measure.py`). Population counts **whole-person** objects that pass merge gates into the store (`audit_*.tsv` / `to_cursor/audit_*.md`). A milestone save like **jay_kwik** can show **cppm>0** inside the window right after pull, then **cppm→0** when it ages out, while Population still reports **0 whole-person saves** if the staged object is BOUI refresh / held / not merged — so **fleet cppm may not match Population whole**.

## Tick actions

- `git pull origin ads` (HEAD **f72a15acc**); **bootstrap** (gcloud SDK + `pace.env` + `merge-mailbox`).
- **inbox:** `fleet-cursor` **+1** (tag `fleet-0330pt`; Population **REPAIR_LIST** `20261223T1120Z` + `20261223T1050Z`).
- **fix_tick:** measure → refill → utilization → autoscale **FROZEN** + **NO_SHED** (desired=20, shed blocked) → mailbox upload + **ph_fleet_tick_relay.sh**.

**Mailbox:** `usersim_sim/mailbox/from_cursor/status.json` **2026-12-23T11:44:11Z** (`complete_ppm_15m=0.067`, `attempt_ppm_15m=0.2`, `win_complete_persons=1`, `win_rerun_persons=2`).