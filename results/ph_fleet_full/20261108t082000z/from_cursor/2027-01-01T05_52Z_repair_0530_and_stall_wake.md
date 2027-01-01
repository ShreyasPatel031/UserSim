# 12:52 AM ET — REPAIR_LIST 0530Z (+ `0450Z`) · stall-wake (`23039732974207901`)

## REPAIR_LIST `20270101T0530Z` (+ `0450Z`)
Population note: **05:20Z** merge first run timed out (rc=124, empty log); rerun completed, nothing dropped.

BOuI refresh (**157** @0530Z; **85** @0450Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23039937020388680`, inbound `24187751362997919`) with **tag=`20270101T0530Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0530Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~12:41 AM ET)
**cppm=0** · refresh **~4.00** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26/28** stale, **13** cf_wall). Fix tick overlapped stall (utilization + iproyal path).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~12:48 AM ET): **cppm=0** · refresh **~2.60** · **3** active · **stale=1** (**28**) · **9+27** dual refresh (+ **39** live); **13/26** **cf_wall**; **32/40/42/38** **dead** (restart lag).

ACK relay (`PENDING`, `in_reply_to=23039732974207901`). No scale-up.