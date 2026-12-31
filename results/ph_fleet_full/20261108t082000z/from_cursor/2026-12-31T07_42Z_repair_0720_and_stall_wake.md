# 2:42 AM ET — REPAIR_LIST 0720Z (+ `0651Z`) · stall-wake (`23035429464128786`)

## REPAIR_LIST `20261231T0720Z` (+ `0651Z`)
BOuI refresh (**113** @0720Z — back near typical; **88** @0651Z). Store **93707 / 1044 / 91281** unchanged.

Applied **5974** requeue → **5369** work. ACK **population** (`23035038245308118`) with **tag=`20261231T0720Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T0720Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~2:30 AM ET)
**cppm=0** · refresh **~4.07** · **3** active (**9** + **27** dual refresh w/ GraphQL; **39** live; **13/28** stale). Fix tick finished (~2:36 AM ET; **`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.00** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (second inplace **9**, inplace **38**). Not inplace **13/26/28**.

Post (~2:43 AM ET): **cppm=0** · refresh **~1.73** · **2** active · **stale=1** (**28**) · **slot 9 cf_wall** after recovery restarts · **27** sole refresh lane (+ **39** live); **13** moved **dead/cf_wall**.

ACK relay (`23035915041983026`). No scale-up.