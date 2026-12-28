# 7:45 PM ET — tick + stall-wake (`23021043196394100`)

## Timer tick (~3.6m, overlapped stall)
Pre (00:45Z alert): **apm=0** · **cppm=0** · refresh **~2.1** · **3** productive · **stale=2** · **dead=8**.

`cppm<1` wakes **13/26/30/31/32/33/40/42**; tick fired `agent_stall_wake` for same messageId. Refill unchanged (**5369** work). **`status.json`** uploaded.

## Stall-wake (cursor)
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28** stale/cf) · `wake_all` · `ensure_upvote` (+ inplace **38**).

Post (~7:52 PM ET): **apm=0** · **cppm=0** · refresh **~2.6** · **2** productive (**9/27** refresh-active).

ACK relay (`23021586105824503` for stall `23021043196394100`). Frozen scale.