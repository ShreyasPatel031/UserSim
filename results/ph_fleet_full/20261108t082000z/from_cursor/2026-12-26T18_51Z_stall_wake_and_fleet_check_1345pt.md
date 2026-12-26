# 1:45 PM ET — tick + stall-wake (`23017198608265235`)

## Timer tick
`fix_tick` (~4.2m). **cppm=0** · **apm=0** · refresh **~1.6** · **13/26/28** walled or stale (**28** stale pre-act).

## Stall-wake
1. `republish_stacks_pgql_hash`
2. `inplace_restart` **27/32/38** — **no** inplace on **13/26/28** (cf_wall/stale burst)
3. `wake_all` + `ensure_upvote` (frozen)

Post (~1:51 PM ET): **apm still 0** · **28** → **cf_wall** (9 walls) · **13/26** cf_wall · **9** refresh **~1.3** · **27** refresh lane active.

ACK relayed. Tick relay. Post-**1820Z** refresh-only stall persists until VM rotate clears **28**.