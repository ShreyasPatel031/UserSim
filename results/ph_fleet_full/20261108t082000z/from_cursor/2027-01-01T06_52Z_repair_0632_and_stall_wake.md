# 1:52 AM ET — REPAIR_LIST 0632Z (+ `0550Z`) · stall-wake (`23040195398698519`)

## REPAIR_LIST `20270101T0632Z` (+ `0550Z`)
Population note: session moved to new container **06:20Z**; first run **`20270101T0621Z`** lacked store-complete set (held all **121** saves) — **superseded** by **`0632Z`** with store-complete **93707** restored. Nothing dropped; a run timed out at end (rc=124) after audit/quality files written.

BOuI refresh (**121** @0632Z; **53** @0550Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23040051202574451`, inbound `24188268098820941`) with **tag=`20270101T0632Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0632Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~1:44–1:48 AM ET)
**cppm=0** · refresh **~4.07** (repair) · **3** active (**9** + **27**; **39** live; **13/26/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall.

## Stall-wake
Pre-action refresh ~**4.00** (**stale=3**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~1:50 AM ET): **cppm=0** · refresh **~3.00** · **3** active · **stale=2** (**26**, **28**) · **9+27** dual refresh (+ **39** live); **13** **cf_wall**; **32/40/42/38** **dead** (restart lag).

ACK relay (`23040029641914905`, `in_reply_to=23040195398698519`). No scale-up.