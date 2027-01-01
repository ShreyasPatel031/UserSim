# 5:44 PM ET — REPAIR_LIST `2220Z` · stall-wake (`23042238476933194`)

## REPAIR_LIST `20270101T2220Z`
Applied ~5:33 PM ET; population ACK **`23042370453015831`**. See `2027-01-01T22_34Z_repair_2220.md`.

## Stall-wake (5:33 PM ET alert)
Pre: refresh **~3.93**, **dead=6**, **stale=1** (**26**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~5:39 PM ET): **cppm=0** · refresh **~2.93** · **3** active (**9**, **27**; **39** live) · **stale=0** (**26** `cf_wall`); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`23041986085358370`** (`in_reply_to=23042238476933194`).