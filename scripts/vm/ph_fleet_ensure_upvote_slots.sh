#!/usr/bin/env bash
# Recreate dedicated upvote-refresh VMs (slots 9, 27, 38) when GCE instances are missing.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
export PACE_FLEET_RUN_ID="${PACE_FLEET_RUN_ID:-20261108t082000z}"
RUN_ID="${PACE_FLEET_RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
export FLEET_ART="$ART"
# shellcheck source=/dev/null
source "$ROOT/scripts/vm/ph_fleet_frozen_guard.sh"
# Only FLEET_UPVOTE_SLOTS (not UPVOTE_SLOTS — often narrowed to ONLY_SLOTS in subshells).
UPVOTE_SLOTS="${FLEET_UPVOTE_SLOTS:-9 27 38}"
export PH_FLEET_STRATEGY="${PH_FLEET_STRATEGY:-$ROOT/scripts/vm/ph_strategies/fleet_upvote_refresh.env}"
# Re-use autoscale create_one (sticky port from slots.tsv, upvote GO token).
# shellcheck source=/dev/null
source "$ROOT/scripts/vm/ph_fleet_autoscale.sh"

for slot in $UPVOTE_SLOTS; do
  if fleet_slot_is_frozen "$slot"; then
    echo "skip frozen slot=$slot"
    continue
  fi
  name="$(vm_name "$slot")"
  st="$("${GC[@]}" compute instances describe "$name" --zone="$ZONE" --format='value(status)' 2>/dev/null || echo MISSING)"
  if [[ "$st" == RUNNING ]]; then
    dead="$(python3 - "$ART/fleet_measure.json" "$slot" <<'PY' 2>/dev/null || echo 0
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
sl = int(sys.argv[2])
if not p.is_file():
    print(0)
    raise SystemExit
st = (rows.get(sl) or {}).get("state") if (rows := {int(s.get("slot") or 0): s for s in json.loads(p.read_text()).get("slots") or []}) else ""
print(1 if st in ("dead", "cf_wall") else 0)
PY
)"
    if [[ "$dead" == 1 ]] && [[ -x "$ROOT/scripts/vm/ph_fleet_inplace_restart_slots.sh" ]]; then
      echo "nudge slot=$slot RUNNING but measure=dead|cf_wall"
      PACE_FLEET_RUN_ID="$RUN_ID" bash "$ROOT/scripts/vm/ph_fleet_inplace_restart_slots.sh" "$slot" || true
    else
      echo "ok slot=$slot RUNNING"
    fi
    continue
  fi
  port="$(awk -F'\t' -v s="$slot" '$1==s{print $2;exit}' "$ART/slots.tsv")"
  [[ -n "$port" ]] || { echo "no port in slots.tsv for slot=$slot" >&2; exit 1; }
  if [[ "$st" != MISSING && "$st" != "" ]]; then
  echo "slot=$slot status=$st (not creating; terminate/recreate manually if needed)"
  continue
  fi
  echo "==> create missing upvote slot=$slot port=$port"
  create_one "$slot" "$port"
done
echo ENSURE_UPVOTE_SLOTS_DONE