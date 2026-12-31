# 4:42 PM ET — REPAIR_LIST 2121Z (+ `2050Z`) · stall-wake (`23038046240808377`)

## REPAIR_LIST `20261231T2121Z` (+ `2050Z`)
BOuI refresh (**120** @2121Z; **82** @2050Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23038464221222870`, inbound `24180630755874895`) with **tag=`20261231T2121Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20261231T2121Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~4:31 PM ET)
**cppm=0** · refresh **~4.0** · **3** active (**9** + **27** dual GraphQL refresh; **39** live; **26** stale). Fix tick finished (**`status.json`** + iproyal mailbox).

## Stall-wake
Pre-action refresh ~**3.93** (**stale=1**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~4:40 PM ET): **cppm=0** · **apm≈0.2** (slot **26** rerun traffic) · refresh **~2.73** · **4** active (**9+27+26**; **26** woke without inplace restart) · **stale=0** (+ **39** live); **13/28** **cf_wall**; **32/40/42** **dead** (restart lag).

ACK relay (`23038565420401215`, `in_reply_to=23038046240808377`). No scale-up.