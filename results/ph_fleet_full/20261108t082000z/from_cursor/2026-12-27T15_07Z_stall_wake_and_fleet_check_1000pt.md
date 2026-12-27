# 10:00 AM ET — tick + stall-wake (`23019418115146419`)

## Timer tick
`fix_tick` (~5.1m, overlapped stall). Pre-recovery: **apm=0** · **cppm=0** · refresh **~2.3** · **28** dead · **13/26** **cf_wall**.

## Stall-wake
`republish_stacks_pgql_hash` · `inplace_restart` **9/32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote`. No historical scale-up.

Post (~10:06 AM ET): **apm≈0.27** · **cppm=0** · **5** productive · **42** **wr=3** · **13** **wr=1** · **28** **cf_wall**.

ACK (`23019555974754544`); echo **no-op**. Tick relay. Frozen scale.
