#!/bin/bash
# 30-min person-pull quality check (population agent). Sync -> quality.py -> rows to GCS (handles stay there) -> counts-only
# report committed to docs/population/quality/<UTC>.md on claude/population-data. Prints FLAGS=<n>.
set -uo pipefail
W=${1:?work dir}; R=$W/raw; B=gs://usersim-bakeoff-347838016394/usersim_sim
REPO=$(cd "$(dirname "$0")/../.." && pwd); TS=$(date -u +%Y%m%dT%H%MZ); SINCE=${2:-2026-11-04T21:00:00Z}
exec 8>"$W/.quality.lock"; flock -n 8 || { echo "quality run already active"; exit 0; }
mkdir -p $R/people_live/vm $R/people_live/vm_pgql
# 05:5xZ Nov 13: gcloud storage rsync (gsutil rsync over ~75k objects outlived the container's ~30-min restarts)
gcloud storage rsync --delete-unmatched-destination-objects --exclude '.*(_code|logs|status|heartbeat|deep_list|claims)/.*|heartbeat.*' $B/raw/ph_population/people_live/vm/ $R/people_live/vm/ >/dev/null 2>&1
gcloud storage rsync -r --exclude '.*\.log$' $B/raw/ph_population/people_live/vm_pgql/ $R/people_live/vm_pgql/ >/dev/null 2>&1
mkdir -p $R/people_live/deep_list && gcloud storage rsync --delete-unmatched-destination-objects $B/raw/ph_population/people_live/vm/deep_list/ $R/people_live/deep_list/ >/dev/null 2>&1
mkdir -p $R/signedin_upvotes && gcloud storage rsync $B/raw/_babysitter/signedin_upvotes/ $R/signedin_upvotes/ >/dev/null 2>&1
gcloud storage rsync $B/raw/_pacetest/shared/_signedin_upvotes/ $R/signedin_upvotes/ >/dev/null 2>&1  # staged signed-in queue (Cursor fleet, merged via cursor_audit)
gsutil -q cp $B/raw/_pacetest/merged_ledger.txt $R/merged_ledger.txt 2>/dev/null || rm -f $R/merged_ledger.txt
gsutil -q cp $B/raw/population/requests/deep_list_latest.tsv $R/deep_list_latest.tsv 2>/dev/null
python3 "$REPO/tools/population/quality.py" $R "$SINCE" $W/quality_$TS.md $W/quality_$TS.jsonl > $W/quality_$TS.out
# pace-test output (raw/_pacetest/<vm>/<h>.json, not the store): scored with the same person definition, appended to the report
# 05:5xZ Nov 13: opt-in (QUALITY_PACE=1). It re-copies every staged save (~60k files, over an hour); staged saves now reach
# the store through cursor_audit, so the appendix is no longer needed on every run
if [ "${QUALITY_PACE:-0}" = 1 ] && gsutil -q ls $B/raw/_pacetest/ >/dev/null 2>&1; then
  rm -rf $W/pace; mkdir -p $W/pace/people_live/vm $W/pace/people_live/deep_list $W/pace/signedin_upvotes
  gsutil -q -m cp "$B/raw/_pacetest/*/*.json" $W/pace/people_live/vm/ 2>/dev/null
  gsutil -q -m cp "$B/raw/_pacetest/*/_signedin_upvotes/*.json" $W/pace/signedin_upvotes/ 2>/dev/null
  { echo; echo "# PACE TEST (raw/_pacetest/, not in the store)"; python3 "$REPO/tools/population/quality.py" $W/pace "$SINCE" /dev/null /dev/null | sed -n '/PERSON-LEVEL/,$p'; } >> $W/quality_$TS.md
fi
gsutil -q cp $W/quality_$TS.jsonl $B/raw/_babysitter/quality/$TS.jsonl
# COMPLETE set for other agents (PH agent coverage check): stamped copy plus a fixed "latest" name
[ -f $W/quality_${TS}_complete.txt ] && gsutil -q cp $W/quality_${TS}_complete.txt $B/raw/_babysitter/quality/${TS}_complete.txt && gsutil -q cp $W/quality_${TS}_complete.txt $B/raw/_babysitter/quality/latest_complete.txt
# follow-list status per person (hashed ids, no handles) for the Data Feeder master (merge_daily.py reads follows_whole/latest.jsonl)
gsutil -q cp $B/raw/population/_salt $W/_salt_fs && python3 -I "$REPO/tools/population/follows_summary.py" $W/_salt_fs $W/quality_$TS.jsonl $R/people_live/vm $W/follows_whole_$TS.jsonl \
  && gsutil -q cp $W/follows_whole_$TS.jsonl $B/raw/population/follows_whole/latest.jsonl \
  && gzip -c $W/follows_whole_$TS.jsonl | gsutil -q cp - $B/raw/population/follows_whole/_hist/follows_whole_$TS.jsonl.gz; rm -f $W/_salt_fs
# 07:5xZ Nov 18: every run's snapshot is kept in GCS (_hist/, gzip); the local copies are pruned to the newest 6 by the caller
gsutil -q cp $W/quality_$TS.md $B/raw/_babysitter/quality/$TS.md  # per-cycle report goes to the bucket, not git (Nov 15: no commit per cycle)
cat $W/quality_$TS.out | tail -20
# Dec 14: every quality_*.jsonl/follows_whole_*.jsonl is already in GCS; keep only the newest few locally (539 copies filled the disk, 28G)
( cd $W && ls -t quality_*.jsonl 2>/dev/null | tail -n +5 | xargs -r rm -f; ls -t follows_whole_*.jsonl 2>/dev/null | tail -n +3 | xargs -r rm -f )
