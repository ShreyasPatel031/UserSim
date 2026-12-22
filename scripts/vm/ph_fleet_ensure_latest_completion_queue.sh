#!/usr/bin/env bash
# Repoint fleet RR when local completion_queue_active lags newest GCS completion_queue_*.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export PACE_ENV_FILE="${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
# shellcheck source=/dev/null
set -a
source "$PACE_ENV_FILE"
set +a
B="${MVP_GCS_BUCKET:?}"
RUN_ID="${PACE_FLEET_RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
mapfile -t queues < <(gcloud storage ls "gs://${B}/usersim_sim/raw/_cursor/completion_queue_"*.txt 2>/dev/null | sort || true)
[[ ${#queues[@]} -gt 0 ]] || {
  echo "ENSURE_CQ_SKIP no_queues"
  exit 0
}
latest="${queues[-1]}"
latest_rel="${latest#gs://${B}/}"
active_rel=""
if [[ -f "$ART/completion_queue_active.json" ]]; then
  active_rel="$(python3 -c "import json; print(json.load(open('$ART/completion_queue_active.json')).get('queue',''))" 2>/dev/null || true)"
fi
if [[ "$active_rel" == "$latest_rel" ]]; then
  echo "ENSURE_CQ_OK queue=$latest_rel"
  export FLEET_COMPLETION_QUEUE="$latest_rel"
  exit 0
fi
echo "ENSURE_CQ_REPOINT active=${active_rel:-none} latest=$latest_rel"
bash "$ROOT/scripts/vm/ph_fleet_repoint_latest_queue.sh"
chmod +x "$ROOT/scripts/vm/ph_fleet_roll_supervisor_only.sh" 2>/dev/null || true
if [[ -x "$ROOT/scripts/vm/ph_fleet_roll_supervisor_only.sh" ]]; then
  ROLL_PAR=4 bash "$ROOT/scripts/vm/ph_fleet_roll_supervisor_only.sh" >>"$ART/ensure_completion_queue.log" 2>&1 || true
fi
export FLEET_COMPLETION_QUEUE="$latest_rel"