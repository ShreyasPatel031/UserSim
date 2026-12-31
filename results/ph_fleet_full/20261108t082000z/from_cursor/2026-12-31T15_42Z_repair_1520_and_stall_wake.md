# 10:42 AM ET — REPAIR_LIST 1520Z (+ `1450Z`) · stall-wake (`23037360587569838`)

## REPAIR_LIST `20261231T1520Z` (+ `1450Z`)
BOuI refresh (**115** @1520Z; **82** @1450Z). Store **93707 / 1044 / 91281** unchanged. **PB60** post-apply still **slot 28** only (**1450Z** true=5, **1520Z** true=7; window ends ~**10:09 AM ET**); 24h audit check **true=0** — nothing held.

Applied **5974** requeue → **5369** work. ACK **population** (`23036982738885144`, inbound `24173331928979845`) with **tag=`20261231T1520Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T1520Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~10:32 AM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox). **27** recovered vs 1420Z post-stall dead.

## Stall-wake
Pre-action refresh ~**3.93** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~10:38 AM ET): **cppm=0** · refresh **~3.07** · **3** active · **stale=1** (**28**) · **9+27** dual refresh (+ **39** live); **13/26** **cf_wall**; **32/40/42** **dead**.

ACK relay (`23037300403521401`). No scale-up.