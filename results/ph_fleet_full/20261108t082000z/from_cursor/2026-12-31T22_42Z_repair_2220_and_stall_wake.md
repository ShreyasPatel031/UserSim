# 5:42 PM ET — REPAIR_LIST 2220Z (+ `2150Z`) · stall-wake (`23038396944808079`)

## REPAIR_LIST `20261231T2220Z` (+ `2150Z`)
BOuI refresh (**115** @2220Z; **81** @2150Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23037947415771336`, inbound `24177772737598962`) with **tag=`20261231T2220Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T2220Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~5:31 PM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26** **dead** after brief post-2121Z rerun). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.00** (**stale=0**, **dead=6**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (**38** RUNNING). Not inplace **13/26/28**.

Post (~5:37 PM ET): **cppm=0** · refresh **~2.73** · **3** active · **stale=1** (**28**) · **9+27** refresh (+ **39** live); **13/26** **cf_wall**; **32/40/42** **dead** (restart lag); slot **26** not recovered (no inplace).

ACK relay (`in_reply_to=23038396944808079`). No scale-up.