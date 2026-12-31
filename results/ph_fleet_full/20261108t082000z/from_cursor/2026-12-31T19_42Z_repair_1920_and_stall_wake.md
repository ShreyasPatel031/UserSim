# 2:42 PM ET — REPAIR_LIST 1920Z (+ `1851Z`) · stall-wake (`23038288481704650`)

## REPAIR_LIST `20261231T1920Z` (+ `1851Z`)
BOuI refresh (**113** @1920Z; **91** @1851Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23037893962007315`, inbound `24178813470377856`) with **tag=`20261231T1920Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T1920Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~2:31 PM ET)
**cppm=0** · refresh **~3.93** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **28** stale→cleared pre-stall). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=0**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~2:37 PM ET): **cppm=0** · refresh **~2.87** · **3** active · **stale=0** · **9+27** dual refresh (+ **39** live); **13/26/28** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`23038165575032546`, `in_reply_to=23038288481704650`). No scale-up.