# 9:42 AM ET — REPAIR_LIST 1420Z (+ `1351Z`) · stall-wake (`23036385503567128`)

## REPAIR_LIST `20261231T1420Z` (+ `1351Z`)
BOuI refresh (**117** @1420Z; **93** @1351Z). Store **93707 / 1044 / 91281** unchanged. **PB60** post-apply recheck **true=5** from **slot 28** (first status **14:09:25Z** ET) — first non-zero since **20261222T1550Z**; Population reported to orchestrator (nothing held).

Applied **5974** requeue → **5369** work. ACK **population** (`23037079389358375`, inbound `24175357659798961`) with **tag=`20261231T1420Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T1420Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~9:33 AM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **28** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=1**, **dead=6**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~9:39 AM ET): **cppm=0** · refresh **~2.67** · **2** active (rollup; **27** **dead** after recovery) · **stale=0** · **9** sole historical refresh lane (+ **39** live); **13/26** **dead**; **28** **cf_wall**; **32/40/42** **dead**.

ACK relay (`23037128240809426`). No scale-up.