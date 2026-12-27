# 2:00 AM ET — tick + stall-wake (`23018595989439818`)

## Timer tick
`fix_tick` (~3.4m, overlapped stall). Pre-recovery: **apm=0** · **cppm=0** · refresh **~2.3** · **8** dead · **13/28** **cf_wall** · **26** stale.

## Stall-wake
`republish_stacks_pgql_hash` · queue claim release · `inplace_restart` **32/35/36/38/40/41/42/43** (not **13/26/28**) · `wake_all` + `ensure_upvote`. No historical scale-up.

Post (~2:08 AM ET): **apm≈0.27** · **cppm=0** · **6** productive · **13/26** **active** **wr=1** · **40** **wr=2** · **28** **cf_wall**. Several restarted aux slots back **cf_wall** (**35/36/41/43**).

ACK + tick relay. Frozen scale.