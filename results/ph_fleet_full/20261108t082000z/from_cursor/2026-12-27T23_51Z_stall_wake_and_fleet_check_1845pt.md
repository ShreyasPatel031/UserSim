# 6:45 PM ET — tick + stall-wake (`23021711254693498`)

## Timer tick
`fix_tick` (~3.7m, overlapped stall). Pre-alert (23:45Z): **apm=0.067** · **cppm=0** · refresh **~2.1** · **3** productive · **stale=3** · **dead=6**.

`cppm<1` wake: **5/13/26/30/31/32/40/42**; `agent_stall_wake` fired for same messageId.

## Stall-wake (cursor)
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28** when stale) · `wake_all` + `ensure_upvote`.

Post (~6:51 PM ET): **apm=0** · **cppm=0** · refresh **~2.7** · **3** productive · **9/27** refresh lanes.

ACK relay (`23021835894834954` for stall `23021711254693498`). Tick relay. Frozen scale.