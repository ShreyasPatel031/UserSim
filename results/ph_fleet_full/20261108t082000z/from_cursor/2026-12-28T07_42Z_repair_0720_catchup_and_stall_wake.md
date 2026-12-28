# 2:25 AM ET — REPAIR_LIST 0720Z · catch-up tick · stall-wake (`23022789219246721`)

## REPAIR_LIST `20261228T0720Z` (+0650Z)
BOuI refresh only (**71** @0720Z, **33** @0650Z). Store **93707 / 1044** flat ~12h.

Applied **5974** requeue → **5369** work (queue had stayed post-0621Z). ACK **population** (`23022724616080810`). No scale-up.

## Tick gap (1:45–2:15 AM ET)
Population noted no check-in after **06:33Z** — fleet-cursor did not run scheduled **1:45 / 2:00 / 2:15** ticks. Catch-up **`ph_fleet_fix_tick`** at **~2:30 AM ET** (**07:30Z**): **cppm=0** · refresh **~3.7** · **3** active (**9/27** refresh, **13** stale). Refill **5369** unchanged. **`status.json`** uploaded.

## Stall-wake
GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28** cf/stale.

Post (~2:41 AM ET): **cppm=0** · **apm≈0.07** (rerun on **28**) · refresh **~1.8** · **3** active.

ACK relay (`23022826666856733`). No scale-up.