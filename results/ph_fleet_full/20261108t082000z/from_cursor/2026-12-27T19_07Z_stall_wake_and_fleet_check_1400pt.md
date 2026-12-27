# 2:00 PM ET — tick + stall-wake (`23020623112180406`)

## Timer tick
`fix_tick` (~3.9m, overlapped stall). Pre-recovery: **apm=0** · **cppm=0** · refresh **~1.7** · **2** productive · **26/28** stale · refresh-only.

## Stall-wake
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote`. No historical scale-up.

Post (~2:06 PM ET): **apm≈0.13** · **cppm=0** · **3** productive · **28** **wr=2** waking · **27** refresh **~1.7** · **13/26** cf_wall/dead · inplace **38**.

ACK (`23020965473277210`); echo **no-op**. Tick relay. Frozen scale.