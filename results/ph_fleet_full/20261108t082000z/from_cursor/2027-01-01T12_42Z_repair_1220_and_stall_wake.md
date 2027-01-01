# 7:42 AM ET — REPAIR_LIST 1220Z (+ `1150Z`) · stall-wake (`23040494465049958`)

## REPAIR_LIST `20270101T1220Z` (+ `1150Z`)
BOuI refresh (**116** @1220Z; **75** @1150Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23040604074286257`, inbound `24194729732961854`) with **tag=`20270101T1220Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T1220Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~7:31–7:36 AM ET)
**cppm=0** · refresh **~4.00** (repair) · **3** active (**9** + **27**; **39** live). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall recovery.

## Stall-wake
Pre-action refresh ~**4.00** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~7:37 AM ET): **cppm=0** · refresh **~2.87** · **3** active · **stale=2** (**13**, **26**) · **9+27** dual refresh (+ **39** live); **32/40/42/38** **dead** (restart lag).

ACK relay (`PENDING`, `in_reply_to=23040494465049958`). No scale-up.