# 2:42 AM ET — REPAIR_LIST 0720Z (+ `0651Z`) · stall-wake (`23039394726288703`)

## REPAIR_LIST `20270101T0720Z` (+ `0651Z`)
BOuI refresh (**89** @0720Z; **99** @0651Z). Store **93707 / 1044 / 91281** unchanged. **PB60 true=0**.

Applied **5974** requeue → **5369** work. ACK **population** (`23039724889671027`, inbound `24189303259342557`) with **tag=`20270101T0720Z`` and **audit** `gs://…/usersim_sim/raw/_cursor/audit_20270101T0720Z.tsv`. No scale-up (`LIVE_PRIORITY_HOLD`).

## Tick (~2:32–2:37 AM ET)
**cppm=0** · refresh **~4.00** (repair) · **3** active (**9** + **27**; **39** live; **13** stale). Fix tick finished (**`status.json`** + iproyal mailbox), overlapped stall.

## Stall-wake
Pre-action refresh ~**3.93** (**stale=1**, **dead=4**); stall on **cppm=0**.

GQL republish · claims (**no bucket**) · inplace **9/32/40/42** · `wake_all` · `ensure_upvote` (inplace **38**). Not inplace **13/26/28**.

Post (~2:38 AM ET): **cppm=0** · refresh **~2.93** · **3** active · **stale=1** (**13**) · **9+27** dual refresh (+ **39** live); **26/28** **cf_wall**; **32/40/42/38** **dead** (restart lag).

ACK relay (`23039756176145354`, `in_reply_to=23039394726288703`). No scale-up.