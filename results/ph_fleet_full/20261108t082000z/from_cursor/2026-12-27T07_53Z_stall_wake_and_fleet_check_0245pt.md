# 2:45 AM ET — tick + stall-wake (`23018693235563130`)

## Timer tick
`fix_tick` (~3.4m, overlapped stall). Pre-recovery: post–**wr=11** wall — **apm≈0.07** · **cppm=0** · **9** dead · **26/28** stale · **13** **cf_wall**.

## Stall-wake
`republish_stacks_pgql_hash` · `inplace_restart` **32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote`. No historical scale-up.

Post (~2:52 AM ET): **apm=0** · **cppm=0** · **3** productive · **28/13** **cf_wall** · **26** stale · **9/27** refresh. Aux restarts still **dead** (immediate re-wall).

ACK (`23017861260366890`); follow-up echo **no-op** (no ACK loop). Tick relay. Frozen scale.