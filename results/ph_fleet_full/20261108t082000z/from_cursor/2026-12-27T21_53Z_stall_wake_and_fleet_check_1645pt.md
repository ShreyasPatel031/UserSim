# 4:45 PM ET — tick + stall-wake (`23021222195606237`)

## Timer tick
`fix_tick` (~5.1m, overlapped stall). Pre-alert (21:45Z): **apm=0.133** · **cppm=0** · refresh **~0.4** · **2** productive · post-burst **28** stale · **dead=9**.

Tick triggered `agent_stall_wake` for same messageId; manual recovery stacked.

## Stall-wake
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28** stale during post-burst) · `wake_all` + `ensure_upvote`.

Post (~4:53 PM ET): **apm=0** (15m window) · **cppm=0** · refresh **~1.1** · **2** productive · **9/27** refresh-active · burst lanes stale/cf_wall.

ACK relay (`23021094609637623` for stall `23021222195606237`). Tick relay. Frozen scale (**LIVE_PRIORITY_HOLD**).