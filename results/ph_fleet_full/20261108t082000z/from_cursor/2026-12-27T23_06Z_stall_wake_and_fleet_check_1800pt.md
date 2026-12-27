# 6:00 PM ET — tick + stall-wake (`23021450148545580`)

## Timer tick
`fix_tick` (~4.0m, overlapped stall). Pre-alert (23:00Z): **apm=0.067** · **cppm=0** · refresh **~1.9** · **3** productive · **dead=7** · **stale=2**.

`cppm<1` wake: **13/26/31/32/35/40/42/43**.

## Stall-wake
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28** when stale/cf_wall) · `wake_all` + `ensure_upvote`.

Post (~6:06 PM ET): **apm=0.133** · **cppm=0** · refresh **~2.9** · **4** productive · **4** active.

ACK relay (`23021356894975515` for stall `23021450148545580`). Tick relay. Frozen scale.