#!/usr/bin/env bash
# Boot every Pool-A historical slot: fresh list on VM, clear CF backoff, GO, restart phsuper.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
RUN_ID="${PACE_FLEET_RUN_ID:-20261108t082000z}"
RUN_ID="${RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
export PACE_FLEET_RUN_ID="$RUN_ID" FLEET_ART="$ART"
[[ -f "$ART/fleet_posture.env" ]] && source "$ART/fleet_posture.env"
[[ -z "${PACE_ZONE:-}" ]] && export PACE_ZONE="$(gcloud compute instances list --filter="name~'^feeder-fleet-${RUN_ID}-' AND status=RUNNING" --format='value(zone)' 2>/dev/null | head -1)"
ZONE="${PACE_ZONE:?}"
SA="${PACE_SERVICE_ACCOUNT:-usersim-cloud-agent@${GCP_PROJECT}.iam.gserviceaccount.com}"
GC=(gcloud --account="$SA")
VM_GCS="${PACE_GCS_VM_ROOT:?}"
UPVOTE="${FLEET_UPVOTE_SLOTS:-9 27 38}"
LIVE="${FLEET_LIVE_SLOTS:-39}"
POOL_B="${FLEET_POOL_B_PINNED_SLOTS:-32 40 42 44 45}"
SKIP_WAKE="${FLEET_SKIP_WAKEUP_SLOTS:-}"
TS="$(date -u +%Y%m%dT%H%M%SZ)"

FORCE=1 python3 "$ROOT/scripts/vm/ph_fleet_refill_lists.py" >/dev/null

mapfile -t SLOTS < <(awk -F'\t' 'NF && $1!~/^#/ {print $1}' "$ART/slots.tsv" | while read -r s; do
  [[ -z "$s" ]] && continue
  [[ " $UPVOTE " == *" $s "* ]] && continue
  [[ " $LIVE " == *" $s "* ]] && continue
  [[ " $POOL_B " == *" $s "* ]] && continue
  [[ -n "$SKIP_WAKE" && " $SKIP_WAKE " == *" $s "* ]] && continue
  echo "$s"
done)

read -r -d '' REMOTE <<'EOS' || true
set -e
sudo rm -f /opt/ph/reuse/cf_cooldown_until /opt/ph/reuse/cf_backoff_n /opt/ph/reuse/same_tok_retry_at \
  /opt/ph/reuse/iproyal_rotate_request /opt/ph/reuse/last_token /opt/ph/reuse/pdeep_tried.json /opt/ph/reuse/KICK /opt/ph/reuse/port_override 2>/dev/null || true
B=$(grep PACE_GCS_VM_ROOT /opt/ph/pace.env | cut -d= -f2-)
VM=$(hostname)
sudo gcloud storage cp -q "$B/pdeep_list.${VM}.txt" /opt/ph/reuse/ 2>/dev/null || true
sudo systemctl stop phsuper 2>/dev/null || true
sudo pkill -TERM -f '[p]deep.py|[p]h_batch.py|[c]amoufox' 2>/dev/null || true
sleep 2
EA=""; [[ -f /opt/ph/pace.env ]] && EA="$EA -p EnvironmentFile=/opt/ph/pace.env"
[[ -f /opt/ph/strategy.env ]] && EA="$EA -p EnvironmentFile=/opt/ph/strategy.env"
sudo systemd-run --unit=phsuper --collect -p WorkingDirectory=/opt/ph/reuse $EA \
  /bin/bash -c "bash /opt/ph/overlays/supervisor_strat.sh >> /opt/ph/reuse/supervisor.log 2>&1" >/dev/null 2>&1
sleep 2
pgrep -f '[p]deep.py|[p]h_batch.py' >/dev/null && echo BOOT_OK || echo BOOT_STARTING
EOS

n=0
for slot in "${SLOTS[@]}"; do
  name="feeder-fleet-${RUN_ID}-${slot}"
  st="$("${GC[@]}" compute instances describe "$name" --zone="$ZONE" --format='value(status)' 2>/dev/null || echo MISSING)"
  [[ "$st" == RUNNING ]] || { echo "skip slot=$slot status=$st"; continue; }
  go="pdeep:fleet-${RUN_ID}-boot-${TS}-${slot}"
  echo "$go" | "${GC[@]}" storage cp - "${VM_GCS}/GO.${name}" >/dev/null 2>&1 || true
  out="$("${GC[@]}" compute ssh "$name" --zone="$ZONE" --tunnel-through-iap --quiet --ssh-flag=-oConnectTimeout=25 </dev/null \
    --command="$REMOTE" 2>/dev/null | tail -1 || echo SSH_FAIL)"
  echo "boot slot=$slot $out"
  n=$((n + 1))
done
date -u +%Y-%m-%dT%H:%M:%SZ >"$ART/last_historical_boot.utc"
echo "HISTORICAL_BOOT_DONE slots=$n"