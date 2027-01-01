# 11:43 AM ET — REPAIR_LIST `1620Z` · stall-wake (`23041622393441229`)

## REPAIR_LIST `20270101T1620Z`
Applied ~11:32 AM ET; population ACK **`23041066064839229`**. See `2027-01-01T16_33Z_repair_1620.md`.

## Stall-wake (11:33 AM ET alert)
Pre: refresh **~4.07**, **dead=5**, **stale=1** (**13**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~11:38 AM ET): **cppm=0** · refresh **~3.00** · **3** active (**9**, **27**; **39** live) · **stale=0** (**13** now `cf_wall`); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`PENDING`** (`in_reply_to=23041622393441229`).