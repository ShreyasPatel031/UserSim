# 6:42 AM ET — REPAIR_LIST 1120Z (+ `1100Z`) · stall-wake (`23040299168154506`)

## REPAIR_LIST `20270101T1120Z` (+ `1100Z`)
Population note: **10:50Z** merge first run timed out (rc=124, empty log); rerun completed as **`1100Z**, nothing dropped.

BOuI refresh (**77** @1120Z; **84** @1100Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23040864505224322`, inbound `24192316152733339`) with **tag=`20270101T1120Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T1120Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~6:31–6:36 AM ET)
**cppm=0** · refresh **~4.00** (repair) · **3** active (**9** + **27**; **39** live). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall recovery.

## Stall-wake
Pre-action refresh ~**4.00** (**stale=1**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~6:37 AM ET): **cppm=0** · refresh **~2.80** · **3** active · **stale=1** (**13**) · **9+27** dual refresh (+ **39** live); **26** **cf_wall**; **32/40/42/38** **dead** (restart lag).

ACK relay (`PENDING`, `in_reply_to=23040299168154506`). No scale-up.