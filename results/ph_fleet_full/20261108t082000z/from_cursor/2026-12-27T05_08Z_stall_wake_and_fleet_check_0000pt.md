# 12:00 AM ET — tick + stall-wake (`23017541799219036`)

## Timer tick
`fix_tick` (long, overlapped stall). Pre-recovery: **apm=0** · **cppm=0** · refresh **~2.6** · **13/28** **cf_wall** · **26** stale · **7** dead.

## Stall-wake
`republish_stacks_pgql_hash` · `inplace_restart` **32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote`.

Post (~12:08 AM ET): **apm≈1.0** · refresh **~1.3** · **28** **active** **wr=6** · **26** **dead**/warming **wr=1**.

ACK + tick relay. Frozen scale.