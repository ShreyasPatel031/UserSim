# 10:43 AM ET — REPAIR_LIST `1520Z` · stall-wake (`23040770057117337`)

## REPAIR_LIST `20270101T1520Z`
Applied ~10:32 AM ET; population ACK **`23040640422648234`**. See `2027-01-01T15_33Z_repair_1520.md`.

## Stall-wake (10:32 AM ET alert)
Pre: refresh **~4.07**, **dead=6**, **stale=1** (**26**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~10:38 AM ET): **cppm=0** · refresh **~2.67** · **3** active (**9**, **27**; **39** live) · **stale=0** (**26** now dead); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`PENDING`** (`in_reply_to=23040770057117337`).