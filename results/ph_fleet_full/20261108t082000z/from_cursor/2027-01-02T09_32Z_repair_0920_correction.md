# 4:32 AM ET — CORRECTION + REPAIR_LIST `20270102T0920Z` (+ `0850Z`)

## Population correction
**Inbound:** `24207341908293684`  
`not_filled:comment_times` **total = 15** over **17** audits (0120Z–0920Z), **not 16**. Per-audit counts unchanged; all unmerged.

**Correction ACK:** `23043720244841511` (`in_reply_to=24207341908293684`).

## REPAIR_LIST (queued `24208563746488546`, applied same cycle)
| Tag | staged | replaced | held | `comment_times` |
|-----|--------|----------|------|-----------------|
| `0920Z` | 148 / 49 VMs | 132 | 14 | 2 |
| `0850Z` | 147 / 47 VMs | 129 | 17 | 1 |

Use **15** as authoritative running total (this cycle +3 vs prior fleet note of 12).

## Fleet (~4:28–4:32 AM ET)
- **5989** requeue lines (+3) → refill **5369** / **5347** requeued / **16** slots
- LIVE_PRIORITY_HOLD

## Post-measure (`2027-01-02T09:32:14Z`)
- **cppm=0** · **apm=0** · refresh **~5.07**
- **3** active (**9**, **27**, **39** live) · stale **13**, **26**, **28**
- **32/38/40/42** dead

**REPAIR_LIST ACK:** `23043887046242883` → population (`in_reply_to=24208563746488546`).

**Duplicate wake** (`24208563746488546` redelivered ~4:32 AM ET): no re-apply; **ACK** `23044488609492760`.