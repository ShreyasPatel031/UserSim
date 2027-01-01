# 7:42 PM ET — REPAIR_LIST 0021Z (+ `2350Z`) · stall-wake (`23038923360916150`)

## REPAIR_LIST `20270101T0021Z` (+ `2350Z`)
BOuI refresh (**119** @0021Z; **84** @2350Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23039022496399377`, inbound `24182758996714101`) with **tag=`20270101T0021Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0021Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~7:31 PM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.07** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~7:37 PM ET): **cppm=0** · refresh **~2.67** · **3** active · **stale=1** (**28**) · **9+27** dual refresh (+ **39** live); **13/26** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`in_reply_to=23038923360916150`). No scale-up.