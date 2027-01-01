# 4:44 PM ET — REPAIR_LIST `2120Z` · stall-wake (`23042277603852927`)

## REPAIR_LIST `20270101T2120Z`
Applied ~4:33 PM ET; population ACK **`23042292871432086`**. See `2027-01-01T21_34Z_repair_2120.md`.

## Stall-wake (4:33 PM ET alert)
Pre: refresh **~4.13**, **dead=6**, **stale=1** (**26**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~4:39 PM ET): **cppm=0** · refresh **~3.07** · **3** active (**9**, **27**; **39** live) · **stale=0** (**26** `cf_wall`); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`PENDING`** (`in_reply_to=23042277603852927`).