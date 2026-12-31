# 1:42 AM ET — REPAIR_LIST 0620Z (+ `0551Z`) · stall-wake (`23035292041145246`)

## REPAIR_LIST `20261231T0620Z` (+ `0551Z`)
BOuI refresh (**89** @0620Z; **57** @0551Z — still below typical :20 ~115 after 0520Z dip). Store **93707 / 1044 / 91281** unchanged.

Applied **5974** requeue → **5369** work. ACK **population** (`23035323770265972`) with **tag=`20261231T0620Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T0620Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~1:30 AM ET)
**cppm=0** · refresh **~4.0** (recovered from 0520Z weak band) · **3** active (**9** + **27** dual refresh w/ GraphQL; **39** live; **13/26/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.00** (**stale=3**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~1:36 AM ET): **cppm=0** · refresh **~2.67** · **3** active · **stale=2** (**13/28**) · **9+27** dual refresh (**26** **cf_wall**; **32/40/42** **dead**).

ACK relay (`23035627577165911`). No scale-up.