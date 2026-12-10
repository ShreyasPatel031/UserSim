#!/usr/bin/env bash
# One-shot: live slot + missing VMs + historical boot + upvote (no operator prompts).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export PACE_ENV_FILE="${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
# shellcheck source=/dev/null
source "$PACE_ENV_FILE"
ART="$ROOT/results/ph_fleet_full/${PACE_FLEET_RUN_ID,,}"
# shellcheck source=/dev/null
[[ -f "$ART/fleet_posture.env" ]] && source "$ART/fleet_posture.env"
export FLEET_ART="$ART" PACE_FLEET_RUN_ID="${PACE_FLEET_RUN_ID,,}"
export PACE_ZONE="${PACE_ZONE:-$(gcloud compute instances list --filter="name~'^feeder-fleet-${PACE_FLEET_RUN_ID}-' AND status=RUNNING" --format='value(zone)' 2>/dev/null | head -1)}"

for slot in 38; do
  grep -q "^${slot}[[:space:]]" "$ART/slots.tsv" 2>/dev/null || echo -e "${slot}\t10046" >>"$ART/slots.tsv"
done
sort -n -t$'\t' -k1,1 -o "$ART/slots.tsv" "$ART/slots.tsv"

bash "$ROOT/scripts/vm/ph_fleet_autoscale.sh" ensure-missing
bash "$ROOT/scripts/vm/ph_fleet_ensure_live_slot.sh"
bash "$ROOT/scripts/vm/ph_fleet_boot_historical_slots.sh"
bash "$ROOT/scripts/vm/ph_fleet_ensure_upvote_slots.sh"
bash "$ROOT/scripts/vm/ph_fleet_start_upvote_refresh.sh"
_crit="$(bash "$ROOT/scripts/vm/ph_fleet_live_priority.sh" 2>/dev/null | python3 -c "import json,sys; print(json.load(sys.stdin).get('critical_stale'))" || echo false)"
if [[ "$_crit" != "true" ]]; then
  bash "$ROOT/scripts/vm/ph_fleet_autoscale.sh" once || true
fi
python3 "$ROOT/scripts/vm/ph_fleet_measure.py" | tail -1
echo FLEET_WAKE_ALL_DONE