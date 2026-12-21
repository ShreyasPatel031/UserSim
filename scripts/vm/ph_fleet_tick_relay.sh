#!/usr/bin/env bash
# Short Pub/Sub check-in after fix_tick (15m timer contract).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=/dev/null
source "${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
export AGENT_MSGS_PROJECT="${AGENT_MSGS_PROJECT:-${GCP_PROJECT:?}}"
RUN_ID="${PACE_FLEET_RUN_ID:-20261108t082000z}"
RUN_ID="${RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
M="$ART/fleet_measure.json"
[[ -f "$M" ]] || exit 0
read -r ppm_c ppm_a act vms gce <<<"$(python3 -c "
import json
m=json.load(open('$M'))
print(m.get('complete_ppm',0), m.get('attempt_ppm',0), m.get('active_vms',0),
      m.get('vms',0), m.get('gce_running', m.get('vms',0)))
")"
ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
pop="fleet-cursor fix_tick run=${RUN_ID} utc=${ts} complete_ppm=${ppm_c} attempt_ppm=${ppm_a} active_vms=${act} vms=${vms} gce_running=${gce}. status=gs://${MVP_GCS_BUCKET}/usersim_sim/mailbox/from_cursor/status.json"
orch="fleet-cursor run=${RUN_ID} complete_ppm=${ppm_c} attempt_ppm=${ppm_a} active_vms=${act} fix_tick 15m."
bash "$ROOT/scripts/vm/ph_fleet_agent_relay.sh" population fleet-cursor "$pop"
bash "$ROOT/scripts/vm/ph_fleet_agent_relay.sh" orchestrator fleet-cursor "$orch"