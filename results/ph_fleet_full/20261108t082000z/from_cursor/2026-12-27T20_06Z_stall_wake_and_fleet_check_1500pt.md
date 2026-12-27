# 3:00 PM ET — tick + stall-wake (`23020495448464525`)

## Timer tick
`fix_tick` (~3.7m). Pre-alert (20:00Z): **apm=0.133** · **cppm=0** · refresh **~1.4** · **3** productive · **dead=4** · flat completes.

`agent_stall_wake` fired inside tick for same messageId; manual recovery stacked on tick wake.

## Stall-wake (cursor)
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28** wall/stale) · `wake_all` + `ensure_upvote` (inplace **38**). No historical scale-up (**LIVE_PRIORITY_HOLD**).

Post (~3:06 PM ET): **apm=0.267** · **cppm=0** · refresh **~2.2** · **5** productive · **active=5** · **26** stale · **9/27/32/42** active · **13/28** cf_wall.

ACK relay (`23020701674642490` for stall `23020495448464525`). Tick relay. Frozen scale.