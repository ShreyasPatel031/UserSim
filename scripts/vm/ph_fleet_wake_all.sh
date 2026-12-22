#!/usr/bin/env bash
# One-shot: live slot + missing VMs + historical boot + upvote (no operator prompts).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
chmod +x "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" || true
export PACE_ENV_FILE="${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
# shellcheck source=/dev/null
set -a
source "$PACE_ENV_FILE"
set +a
ART="$ROOT/results/ph_fleet_full/${PACE_FLEET_RUN_ID,,}"
# shellcheck source=/dev/null
[[ -f "$ART/fleet_posture.env" ]] && source "$ART/fleet_posture.env"
export FLEET_ART="$ART" PACE_FLEET_RUN_ID="${PACE_FLEET_RUN_ID,,}"
export PACE_ZONE="${PACE_ZONE:-$(gcloud compute instances list --filter="name~'^feeder-fleet-${PACE_FLEET_RUN_ID}-' AND status=RUNNING" --format='value(zone)' 2>/dev/null | head -1)}"

ppm_c="$(python3 -c "
import json
from pathlib import Path
p = Path('$ART/fleet_measure.json')
print(json.load(open(p)).get('complete_ppm', 0) if p.is_file() else 0)
" 2>/dev/null || echo 0)"
if python3 -c "exit(0 if float('${ppm_c}') < 1.0 else 1)" 2>/dev/null; then
  cool="$ART/last_orch_clean_restart.utc"
  run_clean=0
  if [[ "${FLEET_FORCE_ORCH_CLEAN:-0}" == 1 ]]; then
    run_clean=1
  elif [[ ! -f "$cool" ]]; then
    run_clean=1
  else
    age="$(python3 -c "
from datetime import datetime, timezone
from pathlib import Path
t = Path('$cool').read_text().strip()
d = datetime.fromisoformat(t.replace('Z', '+00:00'))
print(int((datetime.now(timezone.utc) - d).total_seconds()))
" 2>/dev/null || echo 99999)"
    [[ "$age" -gt 14400 ]] && run_clean=1
  fi
  if [[ "$run_clean" == 1 ]]; then
    date -u +%Y-%m-%dT%H:%M:%SZ >"$cool"
    chmod +x "$ROOT/scripts/vm/ph_fleet_repoint_latest_queue.sh" 2>/dev/null || true
    if [[ -x "$ROOT/scripts/vm/ph_fleet_repoint_latest_queue.sh" ]]; then
      bash "$ROOT/scripts/vm/ph_fleet_repoint_latest_queue.sh" >>"$ART/orch_clean_restart.log" 2>&1 \
        || bash "$ROOT/scripts/vm/ph_fleet_orch_clean_restart.sh" >>"$ART/orch_clean_restart.log" 2>&1 || true
    else
      bash "$ROOT/scripts/vm/ph_fleet_orch_clean_restart.sh" >>"$ART/orch_clean_restart.log" 2>&1 || true
    fi
  fi
fi

for slot in 38; do
  grep -q "^${slot}[[:space:]]" "$ART/slots.tsv" 2>/dev/null || echo -e "${slot}\t10046" >>"$ART/slots.tsv"
done
sort -n -t$'\t' -k1,1 -o "$ART/slots.tsv" "$ART/slots.tsv"

bash "$ROOT/scripts/vm/ph_fleet_autoscale.sh" ensure-missing
bash "$ROOT/scripts/vm/ph_fleet_ensure_live_slot.sh"
bash "$ROOT/scripts/vm/ph_fleet_boot_historical_slots.sh"
bash "$ROOT/scripts/vm/ph_fleet_ensure_upvote_slots.sh"
bash "$ROOT/scripts/vm/ph_fleet_start_upvote_refresh.sh"
export FLEET_UPVOTE_SLOTS="${FLEET_UPVOTE_SLOTS:-9 27 38}"
export FLEET_LIVE_SLOTS="${FLEET_LIVE_SLOTS:-39}"
export FLEET_POOL_B_PINNED_SLOTS="${FLEET_POOL_B_PINNED_SLOTS:-32 40 42 44 45}"
_crit="$(bash "$ROOT/scripts/vm/ph_fleet_live_priority.sh" 2>/dev/null | python3 -c "import json,sys; print(json.load(sys.stdin).get('critical_stale'))" || echo false)"
if python3 -c "exit(0 if float('${ppm_c}') < 1.0 else 1)" 2>/dev/null; then
  export FLEET_AUTOSCALE_NO_SHED=1
fi
if [[ "$_crit" != "true" ]]; then
  bash "$ROOT/scripts/vm/ph_fleet_autoscale.sh" once || true
fi
bash "$ROOT/scripts/vm/ph_fleet_ensure_upvote_slots.sh" >>"$ART/upvote_recover.log" 2>&1 || true
python3 "$ROOT/scripts/vm/ph_fleet_measure.py" | tail -1
echo FLEET_WAKE_ALL_DONE