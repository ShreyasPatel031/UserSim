# 8:42 PM ET — REPAIR_LIST 0120Z (+ `0050Z`) · stall-wake (`23034818343829553`)

## REPAIR_LIST `20261231T0120Z` (+ `0050Z`)
BOuI refresh (**119** @0120Z; **96** @0050Z). Store **93707 / 1044 / 91281** unchanged.

Applied **5974** requeue → **5369** work. ACK **population** (`23034550862797877`) with **tag=`20261231T0120Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T0120Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Population note (0020Z ACK)
Prior cycle used default repair script args → **tag=`20261231T0027Z`` and **audit** bucket root. **Fixed** `ph_fleet_population_repair_list.sh` audit URI construction; repair calls now pass Population tag + audit path (same as fix_tick inbox parser).

## Tick (~8:30 PM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual refresh w/ GraphQL; **39** live; **13/28** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=2**, **dead=5**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~8:36 PM ET): **cppm=0** · refresh **~2.87** · **3** active · **stale=1** (**28**) · **9+27** dual refresh (**13** **dead**, **32/40/42** **dead** post-restart).

ACK relay (`23034698685883182`). No scale-up.