# 3:42 AM ET — REPAIR_LIST 0821Z (+ `0750Z`) · stall-wake (`23039838775787859`)

## REPAIR_LIST `20270101T0821Z` (+ `0750Z`)
BOuI refresh (**120** @0821Z; **95** @0750Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23039654657850215`, inbound `24190045255625794`) with **tag=`20270101T0821Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0821Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~3:32–3:37 AM ET)
**cppm=0** · refresh **~4.07** (repair) · **3** active (**9** + **27**; **39** live). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall recovery.

## Stall-wake
Pre-action refresh ~**4.07** (**stale=2**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~3:37 AM ET): **cppm=0** · refresh **~2.80** · **3** active · **stale=1** (**13**) · **9+27** dual refresh (+ **39** live); **26** **cf_wall**; **28** **dead**; **32/40/42/38** **dead** (restart lag).

ACK relay (`PENDING`, `in_reply_to=23039838775787859`). No scale-up.