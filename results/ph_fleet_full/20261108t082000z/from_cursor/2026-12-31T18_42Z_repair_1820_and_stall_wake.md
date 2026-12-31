# 1:42 PM ET — REPAIR_LIST 1820Z (+ `1750Z`) · stall-wake (`23038010308693609`)

## REPAIR_LIST `20261231T1820Z` (+ `1750Z`)
BOuI refresh (**118** @1820Z; **90** @1750Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23037675656278255`, inbound `24178010721813392`) with **tag=`20261231T1820Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T1820Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~1:31 PM ET)
**cppm=0** · refresh **~3.93** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26/28** stale; **13** cf_wall). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~1:37 PM ET): **cppm=0** · refresh **~2.93** · **3** active · **stale=0** · **9+27** dual refresh (+ **39** live); **13/26/28** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`23037906935019321`, `in_reply_to=23038010308693609`). No scale-up.