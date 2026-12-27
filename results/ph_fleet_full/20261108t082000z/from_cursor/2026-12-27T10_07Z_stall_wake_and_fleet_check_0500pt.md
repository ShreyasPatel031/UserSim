# 5:00 AM ET — tick + stall-wake (`23018782848263175`)

## Timer tick
`fix_tick` (~5.4m, overlapped stall). Pre-recovery: **apm≈0.07** · **cppm=0** · refresh **~2.8** · **13** **cf_wall** · **26** stale · **32/40/42** dead · **28** **wr=1**.

## Stall-wake
`republish_stacks_pgql_hash` · `inplace_restart` **9/32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote`. No historical scale-up.

Post (~5:06 AM ET): **apm=0** · **cppm=0** · **3** productive · **28/26** **cf_wall** · **13** dead · **9/27** refresh · aux restarts **dead** again.

ACK (`23018910820156353`); echo **no-op**. Tick relay. Frozen scale.