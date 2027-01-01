# 1:43 PM ET — REPAIR_LIST `1820Z` · stall-wake (`23041908305871794`)

## REPAIR_LIST `20270101T1820Z`
Applied ~1:32 PM ET; population ACK **`23041912509074252`**. See `2027-01-01T18_32Z_repair_1820.md`.

## Stall-wake (1:32 PM ET alert)
Pre: refresh **~4.00**, **dead=5**, **stale=1** (**26**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~1:37 PM ET): **cppm=0** · refresh **~2.93** · **3** active (**9**, **27**; **39** live) · **stale=1** (**26** unchanged); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`PENDING`** (`in_reply_to=23041908305871794`).