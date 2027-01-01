# 3:44 PM ET — REPAIR_LIST `2020Z` · stall-wake (`23041916060137808`)

## REPAIR_LIST `20270101T2020Z`
Applied ~3:34 PM ET; population ACK **`23042216809385908`**. See `2027-01-01T20_34Z_repair_2020.md`.

## Stall-wake (3:34 PM ET alert)
Pre: refresh **~4.13**, **dead=5**, **stale=1** (**26**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~3:40 PM ET): **cppm=0** · refresh **~2.67** · **3** active (**9**, **27**; **39** live) · **stale=0** (**26**/**13** dead, not inplace-restarted); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`23042286275822434`** (`in_reply_to=23041916060137808`).