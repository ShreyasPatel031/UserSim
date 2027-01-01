# 5:42 AM ET — REPAIR_LIST 1020Z (+ `0950Z`) · stall-wake (`23040367386377403`)

## REPAIR_LIST `20270101T1020Z` (+ `0950Z`)
BOuI refresh (**109** @1020Z; **84** @0950Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23040696340681893`, inbound `24188020979022143`) with **tag=`20270101T1020Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T1020Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~5:31–5:36 AM ET)
**cppm=0** · refresh **~3.47** (repair) · **3** active (**9** + **27**; **39** live). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall recovery.

## Stall-wake
Pre-action refresh ~**3.47** (**stale=1**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~5:39 AM ET): **cppm=0** · refresh **~2.13** · **3** active · **stale=0** · **9+27** dual refresh (+ **39** live); **13/26** **cf_wall**; **32/40/42/38** **dead** (restart lag).

ACK relay (`PENDING`, `in_reply_to=23040367386377403`). No scale-up.