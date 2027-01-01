# 10:42 PM ET — REPAIR_LIST 0320Z (+ `0250Z`) · stall-wake (`23039693469880725`)

## REPAIR_LIST `20270101T0320Z` (+ `0250Z`)
BOuI refresh (**119** @0320Z; **94** @0250Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23039814066830864`, inbound `24187389855029714`) with **tag=`20270101T0320Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0320Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~10:35 PM ET)
**cppm=0** · refresh **~4.07** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **13/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=2**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~10:37 PM ET): **cppm=0** · refresh **~2.80** · **3** active · **stale=2** (**13**, **28**) · **9+27** dual refresh (+ **39** live); **26** **cf_wall**; **32/40/42** **dead** (restart lag); **38** **dead** after nudge restart.

ACK relay (`…`, `in_reply_to=23039693469880725`). No scale-up.