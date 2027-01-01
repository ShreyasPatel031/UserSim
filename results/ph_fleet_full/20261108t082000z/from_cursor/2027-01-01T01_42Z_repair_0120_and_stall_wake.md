# 8:42 PM ET — REPAIR_LIST 0120Z (+ `0051Z`) · stall-wake (`23039353110250192`)

## REPAIR_LIST `20270101T0120Z` (+ `0051Z`)
BOuI refresh (**111** @0120Z; **86** @0051Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23038981811510734`, inbound `24183392354149637`) with **tag=`20270101T0120Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0120Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~8:31 PM ET)
**cppm=0** · refresh **~3.8** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **13** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.87** (**stale=1**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~8:39 PM ET): **cppm=0** · refresh **~2.53** · **3** active · **stale=0** · **9+27** dual refresh (+ **39** live); **13/26/28** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`23038949041385049`, `in_reply_to=23039353110250192`). No scale-up.