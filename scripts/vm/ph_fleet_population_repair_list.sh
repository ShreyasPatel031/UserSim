#!/usr/bin/env bash
# Apply Population REPAIR_LIST: requeue.txt -> fleet_work_queue, audit TSV on record, refill, ACK.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
chmod +x "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh"
if [[ -d /home/ubuntu/google-cloud-sdk/google-cloud-sdk/bin ]]; then
  export PATH="/home/ubuntu/google-cloud-sdk/google-cloud-sdk/bin:$PATH"
fi
# shellcheck source=/dev/null
source "${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
export AGENT_MSGS_PROJECT="${AGENT_MSGS_PROJECT:-${GCP_PROJECT:?}}"
RUN_ID="${PACE_FLEET_RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
mkdir -p "$ART"

REQUEUE_REL="${1:?requeue gcs path e.g. usersim_sim/raw/_cursor/requeue.txt}"
AUDIT_REL="${2:?audit tsv path e.g. usersim_sim/raw/_cursor/audit_TAG.tsv}"
TAG="${3:?repair list tag e.g. 20261221T0720Z}"
B="${MVP_GCS_BUCKET:?}"
WORK_QUEUE_REL="usersim_sim/raw/_cursor/fleet_work_queue.txt"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

gcloud storage cp "gs://${B}/${REQUEUE_REL}" "$TMP/requeue.txt"
gcloud storage cp "gs://${B}/${AUDIT_REL}" "$TMP/audit.tsv"
cp "$TMP/audit.tsv" "$ART/repair_list_audit_${TAG}.tsv"

REQ_LINES="$(grep -cve '^[[:space:]]*$' "$TMP/requeue.txt" || true)"
# Upload Population requeue as fleet work authority (handle + optional reason per line).
gcloud storage cp "$TMP/requeue.txt" "gs://${B}/${WORK_QUEUE_REL}"

STAGED_NEW="$(python3 - "$TMP/audit.tsv" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
n = 0
for ln in p.read_text().splitlines():
    if not ln.strip() or ln.startswith("#"):
        continue
    n += 1
print(n)
PY
)"

COMPLETE_N=0
HAVE_INDEX="usersim_sim/raw/ph_population/people_live/have_index.jsonl"
if gcloud storage cp "gs://${B}/${HAVE_INDEX}" "$TMP/have_index.jsonl" 2>/dev/null; then
  COMPLETE_N="$(python3 - "$TMP/have_index.jsonl" <<'PY'
import json, sys
from pathlib import Path
n = 0
for ln in Path(sys.argv[1]).read_text().splitlines():
    try:
        j = json.loads(ln)
    except Exception:
        continue
    if j.get("complete"):
        n += 1
print(n)
PY
  )" || COMPLETE_N=0
fi

export PACE_FLEET_RUN_ID="$RUN_ID" FORCE=1 FLEET_WORK_QUEUE="$WORK_QUEUE_REL"
REFILL_JSON="$(python3 "$ROOT/scripts/vm/ph_fleet_refill_lists.py")"
echo "$REFILL_JSON" | tee "$ART/repair_list_refill_${TAG}.json"

if [[ -n "${PACE_ZONE:-}" ]]; then
  python3 "$ROOT/scripts/vm/ph_fleet_measure.py" 2>/dev/null || true
fi
COMPLETE_PPM="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('complete_ppm',0))" 2>/dev/null || \
  gcloud storage cat "gs://${B}/usersim_sim/mailbox/from_cursor/status.json" 2>/dev/null | \
  python3 -c "import json,sys; print(json.load(sys.stdin).get('complete_ppm_15m',0))" 2>/dev/null || echo 0)"

MSG="ACK REPAIR_LIST ${TAG} run=${RUN_ID} utc=$(date -u +%Y-%m-%dT%H:%M:%SZ). requeue_lines=${REQ_LINES} STAGED_NEW=${STAGED_NEW} COMPLETE=${COMPLETE_N}. audit=${AUDIT_REL}. fleet_work_queue=${WORK_QUEUE_REL}. refill=$(echo "$REFILL_JSON" | tr -d '\n' | head -c 1200). complete_ppm=${COMPLETE_PPM}."
bash "$ROOT/scripts/vm/ph_fleet_agent_relay.sh" population fleet-cursor "$MSG"

SUMMARY="$ART/repair_list_summary_${TAG}.json"
python3 - "$SUMMARY" "$REFILL_JSON" <<PY
import json, sys
from pathlib import Path
refill = json.loads(sys.argv[2])
summary = {
    "repair_list_tag": "${TAG}",
    "requeue_lines": int("${REQ_LINES}"),
    "staged_new_audit_rows": int("${STAGED_NEW}"),
    "complete_index": int("${COMPLETE_N}"),
    "complete_ppm": float("${COMPLETE_PPM}" or 0),
    "refill": refill,
    "population_ack": True,
}
Path(sys.argv[1]).write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary))
PY