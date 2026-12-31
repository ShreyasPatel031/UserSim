# 3:42 AM ET — REPAIR_LIST 0820Z (+ `0751Z`) · stall-wake (`23036048845315724`)

## REPAIR_LIST `20261231T0820Z` (+ `0751Z`)
BOuI refresh (**117** @0820Z; **57** @0751Z). Store **93707 / 1044 / 91281** unchanged.

Applied **5974** requeue → **5369** work. ACK **population** (`23035953899308597`) with **tag=`20261231T0820Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T0820Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~3:30 AM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual refresh w/ GraphQL; **39** live; **13/32/40** stale in slot view). Fix tick finished (~3:35 AM ET; **`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**4.13** (**stale=4**, **dead=3**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~3:37 AM ET): **cppm=0** · refresh **~2.73** · **3** active · **stale=0** (rollup) · **9+27** dual refresh (+ **39** live); **13/26/28** **cf_wall**; **32/40/42** **dead** after restarts.

ACK relay (`23036128531757588`). No scale-up.