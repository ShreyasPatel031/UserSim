# 11:42 PM ET — REPAIR_LIST 0420Z (+ `0350Z`) · stall-wake (`23039343755601356`)

## REPAIR_LIST `20270101T0420Z` (+ `0350Z`)
BOuI refresh (**120** @0420Z; **83** @0350Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23039709187729991`, inbound `24179767843815858`) with **tag=`20270101T0420Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0420Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~11:31 PM ET)
**cppm=0** · refresh **~4.00** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26/28** stale, **13** cf_wall). Fix tick in flight during stall (iproyal/utilization path).

## Stall-wake
Pre-action refresh ~**4.07** (**stale=2**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~11:36 PM ET): **cppm=0** · refresh **~2.87** · **3** active · **stale=0** · **9+27** dual refresh (+ **39** live); **13/26** **cf_wall**; **28** **dead**; **32/40/42/38** **dead** (restart lag).

ACK relay (`23039523543858774`, `in_reply_to=23039343755601356`). No scale-up.