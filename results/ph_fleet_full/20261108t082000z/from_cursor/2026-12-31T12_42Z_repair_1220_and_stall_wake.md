# 7:42 AM ET — REPAIR_LIST 1220Z (+ `1200Z` / 11:50 rerun) · stall-wake (`23036080426322997`)

## REPAIR_LIST `20261231T1220Z` (+ `1200Z`)
BOuI refresh (**77** @1220Z — below typical :20; **`1200Z`** rerun carries **131** from 11:50Z after first `hourly.sh` timeout rc=124). Store **93707 / 1044 / 91281** unchanged.

Applied **5974** requeue → **5369** work. ACK **population** (`23036340074149282`, inbound `24173773262317147`) with **tag=`20261231T1220Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T1220Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~7:31 AM ET)
**cppm=0** · refresh **~3.93** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; rollup **stale=0**). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=0**, **dead=6**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~7:40 AM ET): **cppm=0** · refresh **~2.53** · **3** active · **stale=1** (**28**) · **9+27** refresh (GraphQL logs quiet post-restart) · **13/26** **cf_wall** (+ **39** live); **32/40/42** **dead**.

ACK relay (`PLACEHOLDER`). No scale-up.