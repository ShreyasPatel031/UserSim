# 6:42 PM ET — REPAIR_LIST 2320Z (+ `2250Z`) · stall-wake (`23038952307000691`)

## REPAIR_LIST `20261231T2320Z` (+ `2250Z`)
BOuI refresh (**119** @2320Z; **88** @2250Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23038460833778261`, inbound `24182638941442975`) with **tag=`20261231T2320Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T2320Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~6:31 PM ET)
**cppm=0** · refresh **~4.07** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **13** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.13** (**stale=1**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~6:37 PM ET): **cppm=0** · refresh **~2.93** · **3** active · **stale=1** (**13**) · **9+27** dual refresh (+ **39** live); **26** **dead**→**cf_wall**; **28** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`23038552568381906`, `in_reply_to=23038952307000691`). No scale-up.