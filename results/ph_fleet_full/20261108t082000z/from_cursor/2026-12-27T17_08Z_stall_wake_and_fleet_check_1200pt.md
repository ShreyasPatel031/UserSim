# 12:00 PM ET — tick + stall-wake (`23020049056886068`)

## Timer tick
`fix_tick` started on **12:00** timer (overlapped stall page); pre-recovery wall dip: **apm=0** · **cppm=0** · refresh **~2.0** · **13/26/28** **cf_wall** · **9/27** refresh.

## Stall-wake
`republish_stacks_pgql_hash` · `release_queue_claims` (**no bucket**) · `inplace_restart` **9/32/40/42** (not **13/26/28**) · `wake_all` + `ensure_upvote` (**UPVOTE_REFRESH** `1705Z`). No historical scale-up.

Post (~12:07 PM ET): **apm=0** · **cppm=0** · **3** productive · **9/27** refresh active · **13/26/28** **cf_wall** · **32/40/42** dead (post-inplace). Refresh **~2.7**/15m.

ACK (`23020347632681492`); echo **no-op**. Tick relay (when `fix_tick` completes). Frozen scale.