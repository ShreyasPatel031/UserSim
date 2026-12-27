# 4:00 PM ET — tick + stall-wake (`23020752051026045`)

## Timer tick
`fix_tick` (~3.7m, overlapped stall). Pre-alert: **apm=0.067** · **cppm=0** · refresh **~1.9** · **4** productive · **28** cf_wall · **26** stale.

`cppm<1` wake: **26/36/40/41/42/43**.

## Stall-wake
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **26/28** stale/cf_wall) · `wake_all` + `ensure_upvote` (inplace **38**). No historical scale-up.

Post (~4:06 PM ET): **apm=0.067** · **cppm=0** · refresh **~2.0** · **4** productive · **9/13/27** active · **28** stale · **26** cf_wall.

ACK relay (`23021359750942396` for stall `23020752051026045`). Tick relay. Frozen scale.