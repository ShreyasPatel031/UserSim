# 3:42 PM ET — REPAIR_LIST 2020Z (+ `1950Z`) · stall-wake (`23038024801142830`)

## REPAIR_LIST `20261231T2020Z` (+ `1950Z`)
BOuI refresh (**115** @2020Z; **75** @1950Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23038494791479370`, inbound `24179288047089046`) with **tag=`20261231T2020Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T2020Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~3:31 PM ET)
**cppm=0** · refresh **~4.13** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.07** (**stale=2**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~3:37 PM ET): **cppm=0** · refresh **~2.93** · **3** active · **stale=2** (**26/28**) · **9+27** dual refresh (+ **39** live); **13** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`in_reply_to=23038024801142830`). No scale-up.