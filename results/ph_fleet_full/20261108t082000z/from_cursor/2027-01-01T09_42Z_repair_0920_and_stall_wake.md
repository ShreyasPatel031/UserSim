# 4:42 AM ET — REPAIR_LIST 0920Z (+ `0850Z`) · stall-wake (`23040328476964632`)

## REPAIR_LIST `20270101T0920Z` (+ `0850Z`)
BOuI refresh (**119** @0920Z; **92** @0850Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23040287200494274`, inbound `24192379126478586`) with **tag=`20270101T0920Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0920Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~4:31–4:36 AM ET)
**cppm=0** · refresh **~4.07** (repair) · **3** active (**9** + **27**; **39** live). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall recovery.

## Stall-wake
Pre-action refresh ~**4.00** (**stale=1**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~4:37 AM ET): **cppm=0** · refresh **~2.53** · **2** active (**9** only refreshing; **27** **dead** after restart; **39** live) · **stale=1** (**13**) · **26/28** **cf_wall**; **32/40/42/38** **dead** (restart lag).

ACK relay (`PENDING`, `in_reply_to=23040328476964632`). No scale-up.