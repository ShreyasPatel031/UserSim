# 5:00 PM ET — tick + stall-wake (`23017094675151806`)

## Timer tick
`fix_tick` (~3.3m, overlapped stall page). Pre-recovery: **cppm=0** · **apm=0** · refresh **~2.4** · **13** stale · **26/28** **cf_wall** · **32/40/42** dead.

## Stall-wake actions
`republish_stacks_pgql_hash` · `inplace_restart` **13/32/38/40/42** (not **26/28** cf_wall) · `wake_all` + `ensure_upvote`. No historical scale-up.

Post (~5:11 PM ET): **apm≈0.27** · **cppm≈0.067** (1 on **26**) · **28** **active** **wr=3** · **26** **active** · **9/27** refresh **~3.1**. **13** back **cf_wall** after restart.

ACK + tick relay. Frozen scale.