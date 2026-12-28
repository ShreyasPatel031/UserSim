# 8:26 AM ET — REPAIR_LIST 1321Z · tick · stall-wake (`23024199263885244`)

## REPAIR_LIST `20261228T1321Z` (+1250Z)
BOuI refresh (**108** @1321Z, **62** @1250Z). Store **93707 / 1044 / 91281** unchanged since 08:20Z.

Population note: audits see **30–46** distinct VM slots vs check-ins **active_vms 2–4** (mostly refresh/cf/dead pool).

Applied **5974** requeue → **5369** work. ACK **population** (`23023999651267191`). No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick
Catch-up **13:37Z**: **cppm=0** · refresh **~3.2** · **3** active (**9/27** refresh + **39** live; **40** stale). Refill **5369** unchanged. Wakes **13/29/30/31/33/34/35/42**. **`status.json`** uploaded.

## Stall-wake
GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28** cf/stale/dead.

Post (~8:43 AM ET): **cppm=0** · refresh **~2.0** · **2** active.

ACK relay (`23023634068643257`). No scale-up.