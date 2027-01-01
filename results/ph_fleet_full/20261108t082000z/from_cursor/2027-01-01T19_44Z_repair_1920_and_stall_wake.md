# 2:44 PM ET — REPAIR_LIST `1920Z` · stall-wake (`23041818339915631`)

## REPAIR_LIST `20270101T1920Z`
Applied ~2:32 PM ET; population ACK **`23041978385827733`**. See `2027-01-01T19_33Z_repair_1920.md`.

## Stall-wake (2:32 PM ET alert)
Pre: refresh **~4.00**, **dead=6**, **stale=1** (**26**), **cppm=0**.

**Actions:** GQL republish · claims · inplace **9/32/40/42** · `wake_all` · inplace **38**. No inplace **13/26/28**.

Post (~2:40 PM ET): **cppm=0** · refresh **~2.73** · **3** active (**9**, **27**; **39** live) · **stale=0** (**26** `cf_wall`, **13** `cf_wall`/dead flip); **32/40/42/38** dead (restart lag). No scale-up.

ACK relay **`23041382518455262`** (`in_reply_to=23041818339915631`).