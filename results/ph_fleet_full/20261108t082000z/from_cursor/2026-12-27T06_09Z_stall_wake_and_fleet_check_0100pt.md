# 1:00 AM ET — tick + stall-wake (`23018538927141171`)

## Timer tick
`fix_tick` (~3.6m, overlapped stall). Pre-recovery: **apm=0** · **cppm=0** · refresh **~3.3** · **13/28** **cf_wall** · **26** stale · **7** dead.

## Stall-wake
`republish_stacks_pgql_hash` · `inplace_restart` **32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote`.

Post (~1:09 AM ET): **apm≈0.47** · refresh **~3.7** · **26** **active** **wr=1** · **28** **dead** · **9/27** refresh lanes.

ACK + tick relay. Frozen scale.