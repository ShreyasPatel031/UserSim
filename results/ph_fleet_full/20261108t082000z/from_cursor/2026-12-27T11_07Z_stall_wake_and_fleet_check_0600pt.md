# 6:00 AM ET — tick + stall-wake (`23019520557333117`)

## Timer tick
`fix_tick` (~3.7m, overlapped stall). Pre-recovery: post–**wr=16** wall — **apm=0** · **cppm=0** · refresh **~2.4** · **28/13** **cf_wall** · **26** stale.

## Stall-wake
`republish_stacks_pgql_hash` · `inplace_restart` **32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote` (long-running). No historical scale-up.

Post (~6:05 AM ET): **apm=0** · **cppm=0** · **2** productive · **28/26** **cf_wall** · **32/42** stale after restart · **9** refresh only.

ACK + tick relay. Frozen scale.