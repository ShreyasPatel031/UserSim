#!/usr/bin/env bash
# Standard fleet reply after Population RCA / stall diagnosis.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export AGENT_MSGS_PROJECT="${AGENT_MSGS_PROJECT:-${GCP_PROJECT:?}}"
export PACE_ENV_FILE="${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
# shellcheck source=/dev/null
source "$PACE_ENV_FILE"
RUN_ID="${PACE_FLEET_RUN_ID:-20261108t082000z}"
RUN_ID="${RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
ppm="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('complete_ppm',0))" 2>/dev/null || echo 0)"
vms="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('running_vms',0))" 2>/dev/null || echo 0)"
msg="ACK POPULATION_RCA run=$RUN_ID utc=$(date -u +%Y-%m-%dT%H:%M:%SZ). Fleet confirms: merge OK; fault is RR-only pdeep spinning on drained/stale PH_RR_FILES (~103) + proxy CF blocks since Dec-03 VM recreate. Actions: repoint_latest completion_queue, orch_clean_restart, wake_all, clear pdeep_tried/GO, iproyal block_rotate. complete_ppm=$ppm running_vms=$vms. Will wire Population builder claude/population-data@9859790c7 on next roll when artifact path agreed. First complete expected <=30m after proxies clear."
bash "$ROOT/scripts/vm/ph_fleet_agent_relay.sh" population fleet-cursor "$msg"
bash "$ROOT/scripts/vm/ph_fleet_agent_relay.sh" orchestrator fleet-cursor "fleet-cursor POPULATION_RCA_ACK complete_ppm=$ppm vms=$vms repoint+orch_clean+wake_all run=$RUN_ID"