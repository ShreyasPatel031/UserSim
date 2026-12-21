#!/usr/bin/env bash
# Apply Population REPAIR_LIST: sync requeue → fleet_work_queue, refill pdeep lists, wake pullers.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
chmod +x "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" || true
# shellcheck source=/dev/null
source "${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
RUN_ID="${PACE_FLEET_RUN_ID:-20261108t082000z}"
RUN_ID="${RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
export FLEET_ART="$ART" PACE_FLEET_RUN_ID="$RUN_ID"
B="${MVP_GCS_BUCKET:?}"
REQUEUE_REL="${1:-usersim_sim/raw/_cursor/requeue.txt}"
AUDIT_REL="${2:-}"
TAG="${3:-repair_list}"
WORK_Q="usersim_sim/raw/_cursor/fleet_work_queue.txt"
echo "$(date -u +%FT%TZ) REPAIR_LIST tag=$TAG requeue=$REQUEUE_REL"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
gcloud storage cp "gs://${B}/${REQUEUE_REL}" "$tmp" 2>/dev/null || {
  echo "WARN no requeue at gs://${B}/${REQUEUE_REL}" >&2
  : >"$tmp"
}
lines="$(grep -cv '^[[:space:]]*$' "$tmp" 2>/dev/null || echo 0)"
if [[ "$lines" -gt 0 ]]; then
  gcloud storage cp "$tmp" "gs://${B}/${WORK_Q}"
  echo "synced fleet_work_queue lines=$lines"
fi
export FLEET_WORK_QUEUE="gs://${B}/${WORK_Q}"
FORCE=1 python3 "$ROOT/scripts/vm/ph_fleet_refill_lists.py" | tail -1
python3 "$ROOT/scripts/vm/ph_fleet_release_queue_claims.py" 2>/dev/null | tail -1 || true
_live_crit="$(bash "$ROOT/scripts/vm/ph_fleet_live_priority.sh" critical_stale 2>/dev/null || echo false)"
chmod +x "$ROOT/scripts/vm/ph_fleet_boot_historical_slots.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_boot_historical_slots.sh" >>"$ART/repair_list_boot.log" 2>&1 || true
if [[ "$_live_crit" != "true" ]] && [[ -x "$ROOT/scripts/vm/ph_fleet_autoscale.sh" ]]; then
  export FLEET_UPVOTE_SLOTS="${FLEET_UPVOTE_SLOTS:-9 27 38}" FLEET_LIVE_SLOTS="${FLEET_LIVE_SLOTS:-39}"
  export FLEET_POOL_B_PINNED_SLOTS="${FLEET_POOL_B_PINNED_SLOTS:-32 40 42 44 45}"
  bash "$ROOT/scripts/vm/ph_fleet_autoscale.sh" once >>"$ART/repair_list_autoscale.log" 2>&1 || true
fi
python3 "$ROOT/scripts/vm/ph_fleet_measure.py" | tail -1
ppm="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('complete_ppm',0))" 2>/dev/null || echo 0)"
attempt="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('attempt_ppm',0))" 2>/dev/null || echo 0)"
msg="ACK REPAIR_LIST tag=${TAG} run=${RUN_ID} utc=$(date -u +%Y-%m-%dT%H:%M:%SZ). STAGED_NEW18_noted. Applied requeue lines=${lines} → fleet_work_queue; FORCE refill + release_claims + historical_boot. live_critical_stale=${_live_crit}. complete_ppm=${ppm} attempt_ppm=${attempt}. Audit=${AUDIT_REL:-gs://${B}/usersim_sim/raw/_cursor/audit_20261221T0720Z.tsv}. vm_flag provenance noted — no evasion rotate from flags alone."
bash "$ROOT/scripts/vm/ph_fleet_agent_relay.sh" population fleet-cursor "$msg"
echo "REPAIR_LIST_DONE lines=$lines complete_ppm=$ppm"