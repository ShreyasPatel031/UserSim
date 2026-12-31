# 5:42 AM ET — REPAIR_LIST 1020Z (+ `0950Z`) · stall-wake (`23036418454806023`)

## REPAIR_LIST `20261231T1020Z` (+ `0950Z`)
BOuI refresh (**118** @1020Z; **86** @0950Z). Store **93707 / 1044 / 91281** unchanged. Population retracted prior Pub/Sub delay note for **0820Z** / **0920Z** ACKs (both arrived with correct tags).

Applied **5974** requeue → **5369** work. ACK **population** (`23036423263947659`, inbound `23036110485287525`) with **tag=`20261231T1020Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T1020Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~5:32 AM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **13** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.07** (**stale=1**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~5:38 AM ET): **cppm=0** · refresh **~2.87** · **3** active · **stale=0** (rollup) · **9+27** dual refresh (+ **39** live); **13** → **dead** after restart; **26/28** **cf_wall**; **32/40/42** **dead**.

ACK relay (`23035306724217142`). No scale-up.