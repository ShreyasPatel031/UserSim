#!/bin/bash
# One person-pull merge cycle. Usage: hourly.sh W   (W holds raw/, salt; state is mirrored to the bucket by state_backup.sh)
W=${1:-${W:?work dir}}; REPO=$(cd "$(dirname "$0")/../.." && pwd); P=$REPO/tools/population; T0=$(date +%s)
mkdir -p $W/inbox $W/raw
OUT=$(python3 $P/cursor_audit.py $W --merge-vm-held 2>&1); echo "$OUT" | tail -40
STAMP=$(echo "$OUT" | grep -o 'AUDIT [0-9]*T[0-9]*Z' | head -1 | cut -d' ' -f2)
NEWAUDIT=1
[ -z "$STAMP" ] && { NEWAUDIT=0; STAMP=$(gsutil ls gs://usersim-bakeoff-347838016394/usersim_sim/raw/_cursor/audit_*.tsv | sort | tail -1 | sed 's/.*audit_//;s/\.tsv//'); }
# Dec 21: nothing new staged and this stamp already applied+verified -> do not re-copy its files (it rewrote the same 41 vm/ objects every cycle and made their mtimes look like fresh pulls).
# Resumable: the marker is written only after apply+verify succeed, so a crashed apply is retried next cycle.
if [ "$NEWAUDIT" = 0 ] && [ "$(cat $W/last_applied_stamp 2>/dev/null)" = "$STAMP" ]; then
  echo "APPLY_SKIPPED $STAMP: nothing new staged; already applied and verified"
else
  python3 $P/apply_audit.py $W $STAMP && python3 $P/merge_verify.py $W $STAMP && echo "$STAMP" > $W/last_applied_stamp
fi
python3 $P/pb60.py $W $STAMP
if [ $(( $(date +%s) - T0 )) -gt 400 ]; then echo "QUALITY_DEFERRED (merges took $(( $(date +%s) - T0 ))s; quality runs next cycle)"; else $P/quality_run.sh $W | tail -4; fi
bash $P/queue_hold.sh $W
bash $P/state_backup.sh $W
echo "DONE $(date -u +%FT%TZ)"
