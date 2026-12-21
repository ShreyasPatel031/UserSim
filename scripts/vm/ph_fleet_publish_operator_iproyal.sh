#!/usr/bin/env bash
# Operator-only: copy local IPRoyal pool/env to GCS so cloud fleet agents can block_rotate.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=/dev/null
source "${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
B="${MVP_GCS_BUCKET:?}"
DEST="gs://${B}/usersim_sim/mailbox/fleet_operator"
pool="${PACE_IPROYAL_POOL:-$ROOT/secrets/iproyal.pool}"
envf="${ROOT}/secrets/iproyal.env"
[[ -f "$pool" ]] || {
  echo "missing pool: $pool" >&2
  exit 1
}
[[ -f "$envf" ]] || {
  echo "missing iproyal.env (needs IPROYAL_API_TOKEN)" >&2
  exit 1
}
gcloud storage cp "$pool" "${DEST}/iproyal.pool"
gcloud storage cp "$envf" "${DEST}/iproyal.env"
echo "published ${DEST}/iproyal.pool and iproyal.env"