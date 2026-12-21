#!/usr/bin/env bash
# Repoint RR pulls at the newest completion_queue on GCS (Population authority).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export PACE_ENV_FILE="${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
# shellcheck source=/dev/null
source "$PACE_ENV_FILE"
B="${MVP_GCS_BUCKET:?}"
mapfile -t queues < <(gcloud storage ls "gs://${B}/usersim_sim/raw/_cursor/completion_queue_"*.txt 2>/dev/null | sort || true)
[[ ${#queues[@]} -gt 0 ]] || {
  echo "no completion_queue on GCS" >&2
  exit 1
}
latest="${queues[-1]}"
rel="${latest#gs://${B}/}"
echo "repoint latest queue=$rel"
bash "$ROOT/scripts/vm/ph_fleet_repoint_completion_queue.sh" "$rel"