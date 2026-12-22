#!/usr/bin/env bash
# One fleet-fix timer tick: measure, proxies, recover, mailbox status (orchestrator contract).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
chmod +x "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_bootstrap_agent_env.sh" || true
export PACE_ENV_FILE="${PACE_ENV_FILE:-$ROOT/results/ph_fleet_full/20261108t082000z/pace.env}"
export PACE_FLEET_RUN_ID="${PACE_FLEET_RUN_ID:-20261108t082000z}"
# shellcheck source=/dev/null
set -a
source "$PACE_ENV_FILE"
set +a
if [[ -z "${PACE_ZONE:-}" ]]; then
  export PACE_ZONE="$(gcloud compute instances list --filter="name~'^feeder-fleet-${PACE_FLEET_RUN_ID}-' AND status=RUNNING" --format='value(zone)' 2>/dev/null | head -1)"
fi
POSTURE="${PACE_ENV_FILE%.env}/fleet_posture.env"
[[ -f "$POSTURE" ]] && source "$POSTURE"
export FLEET_KEEPER_DISABLED="${FLEET_KEEPER_DISABLED:-0}"
export FLEET_HISTORICAL_PULL_PAUSE="${FLEET_HISTORICAL_PULL_PAUSE:-0}"
export FLEET_HOLD_UNHANG="${FLEET_HOLD_UNHANG:-0}"
export FLEET_WAKEUP_MAX="${FLEET_WAKEUP_MAX:-12}"
unset PACE_SERVICE_ACCOUNT
# Hung slots recover one at a time (cooldown + per-tick cap in recover), never as a fleet-wide restart.
export FLEET_HOLD_UNHANG="${FLEET_HOLD_UNHANG:-0}"
export FLEET_STALE_UNHANG_MIN_COMPLETE_PPM="${FLEET_STALE_UNHANG_MIN_COMPLETE_PPM:-0}"
export FLEET_STALE_UNHANG_MAX="${FLEET_STALE_UNHANG_MAX:-3}"
export FLEET_WAKEUP_MAX="${FLEET_WAKEUP_MAX:-12}"
export FLEET_REFILL_JOB_SPLIT="${FLEET_REFILL_JOB_SPLIT:-1}"
export FLEET_REFILL_SKIP_COMPLETE_QUEUED="${FLEET_REFILL_SKIP_COMPLETE_QUEUED:-1}"
export FLEET_STALE_UNHANG_WRITE_GO="${FLEET_STALE_UNHANG_WRITE_GO:-1}"
python3 "$ROOT/scripts/vm/ph_fleet_measure.py"
bash "$ROOT/scripts/vm/ph_fleet_agent_stall_wake.sh" || true
ART="$ROOT/results/ph_fleet_full/${PACE_FLEET_RUN_ID,,}"
if [[ "${FLEET_HISTORICAL_PULL_PAUSE:-0}" == 1 && -x "$ROOT/scripts/vm/ph_fleet_pilot28_care.sh" ]]; then
  _p28="$(python3 - "$ART/fleet_measure.json" <<'PY' 2>/dev/null || echo skip
import json, sys
m = json.load(open(sys.argv[1]))
for s in m.get("slots") or []:
    if s.get("slot") != 28:
        continue
    st = s.get("state") or ""
    age = s.get("age") or 0
    if st == "dead":
        print("care")
    elif st == "stale" and age > 1800 and (s.get("ppm_complete") or 0) < 0.05:
        print("care")
    break
else:
    print("skip")
PY
)"
  if [[ "$_p28" == care ]]; then
    bash "$ROOT/scripts/vm/ph_fleet_pilot28_care.sh" || true
    python3 "$ROOT/scripts/vm/ph_fleet_measure.py"
  fi
fi
# Dedicated upvote refresh (Pool A): 15m tick must fix dead/missing slots, not only report refresh_ppm=0.
if [[ -x "$ROOT/scripts/vm/ph_fleet_ensure_upvote_slots.sh" ]]; then
  _upvote="$(python3 - "$ART/fleet_measure.json" "$ART/last_upvote_recover.utc" <<'PY' 2>/dev/null || echo skip
import json, sys
from datetime import datetime, timezone
from pathlib import Path

m = json.loads(Path(sys.argv[1]).read_text())
stamp = Path(sys.argv[2])
cooldown = int(__import__("os").environ.get("FLEET_UPVOTE_RECOVER_COOLDOWN_SEC", "1200"))
up = [int(x) for x in (__import__("os").environ.get("FLEET_UPVOTE_SLOTS", "9 27 38").split()) if x.strip().isdigit()]
by = {int(s.get("slot") or 0): s for s in m.get("slots") or []}
refresh = float(m.get("upvote_refresh_ppm_15m") or 0)
dead_up = [sl for sl in up if (by.get(sl) or {}).get("state") == "dead"]
if refresh >= 0.2 and not dead_up:
    sys.exit(0)
if not dead_up and refresh >= 0.05:
    sys.exit(0)
now = datetime.now(timezone.utc)
if stamp.is_file():
    try:
        t0 = datetime.fromisoformat(stamp.read_text().strip().replace("Z", "+00:00"))
        if (now - t0).total_seconds() < cooldown:
            sys.exit(0)
    except Exception:
        pass
print("recover")
PY
)"
  if [[ "$_upvote" == recover ]]; then
    date -u +%Y-%m-%dT%H:%M:%SZ >"$ART/last_upvote_recover.utc"
    bash "$ROOT/scripts/vm/ph_fleet_ensure_upvote_slots.sh" >>"$ART/upvote_recover.log" 2>&1 || true
    bash "$ROOT/scripts/vm/ph_fleet_start_upvote_refresh.sh" >>"$ART/upvote_recover.log" 2>&1 || true
    chmod +x "$ROOT/scripts/vm/ph_fleet_inplace_restart_slots.sh" 2>/dev/null || true
    PACE_FLEET_RUN_ID="${PACE_FLEET_RUN_ID}" bash "$ROOT/scripts/vm/ph_fleet_inplace_restart_slots.sh" \
      ${FLEET_UPVOTE_SLOTS:-9 27 38} >>"$ART/upvote_recover.log" 2>&1 || true
    python3 "$ROOT/scripts/vm/ph_fleet_measure.py"
  fi
fi
chmod +x "$ROOT/scripts/vm/ph_fleet_ensure_latest_completion_queue.sh" 2>/dev/null || true
if [[ -x "$ROOT/scripts/vm/ph_fleet_ensure_latest_completion_queue.sh" ]]; then
  bash "$ROOT/scripts/vm/ph_fleet_ensure_latest_completion_queue.sh" >>"$ART/ensure_completion_queue.log" 2>&1 || true
fi
if [[ -f "$ART/completion_queue_active.json" ]]; then
  export FLEET_COMPLETION_QUEUE="$(python3 -c "import json; print(json.load(open('$ART/completion_queue_active.json')).get('queue',''))" 2>/dev/null || true)"
fi
python3 "$ROOT/scripts/vm/ph_fleet_refill_lists.py" || true
if [[ -f "$ART/agent_inbox/fleet-cursor.jsonl" ]]; then
  _repair="$(python3 - "$ART/agent_inbox/fleet-cursor.jsonl" <<'PY' 2>/dev/null || true
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
for ln in reversed(p.read_text().splitlines()[-40:]):
    try:
        j = json.loads(ln)
    except Exception:
        continue
    data = (j.get("data") or j.get("message") or "")
    if (j.get("from") or "").startswith("population") and "REPAIR_LIST" in data:
        print(data[:500])
        break
PY
)"
  if [[ -n "${_repair:-}" ]]; then
    chmod +x "$ROOT/scripts/vm/ph_fleet_population_repair_list.sh" 2>/dev/null || true
    read -r _tag _also <<<"$(echo "$_repair" | python3 -c "
import re, sys
t = sys.stdin.read()
m = re.search(r'REPAIR_LIST\\s+(\\S+)', t)
tag = m.group(1) if m else ''
also = ' '.join(re.findall(r'20\\d{6}T\\d{4}Z', t))
also = ' '.join(x for x in also.split() if x != tag)
print(tag, also)
" 2>/dev/null || echo ' repair_list')"
    [[ -z "$_tag" ]] && _tag="repair_list"
    _audit="usersim_sim/raw/_cursor/audit_${_tag}.tsv"
    bash "$ROOT/scripts/vm/ph_fleet_population_repair_list.sh" \
      usersim_sim/raw/_cursor/requeue.txt "${_audit}" "${_tag}" "${_also}" \
      >>"$ART/repair_list_apply.log" 2>&1 || true
  fi
fi
_attempt="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('attempt_ppm',0))" 2>/dev/null || echo 0)"
if python3 -c "exit(0 if float('${_attempt}') < 1.0 else 1)" 2>/dev/null; then
  python3 "$ROOT/scripts/vm/ph_fleet_release_queue_claims.py" 2>/dev/null | tail -1 || true
fi
python3 "$ROOT/scripts/vm/ph_fleet_stacks_pull_hour.py" >/dev/null 2>&1 || true
python3 "$ROOT/scripts/vm/ph_fleet_refresh_end_reasons.py" >/dev/null 2>&1 || true
python3 "$ROOT/scripts/vm/ph_fleet_tab_failure_counts.py" >/dev/null 2>&1 || true
bash "$ROOT/scripts/vm/ph_iproyal_ensure_slot_proxies.sh" >/dev/null 2>&1 || true
chmod +x "$ROOT/scripts/vm/ph_iproyal_block_rotate.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_iproyal_block_rotate.sh" >>"$ART/iproyal_block_rotate_tick.log" 2>&1 || true
bash "$ROOT/scripts/vm/ph_fleet_utilization_recover.sh"
_complete_ppm="$(python3 -c "import json; print(json.load(open('$ART/fleet_measure.json')).get('complete_ppm',0))" 2>/dev/null || echo 0)"
if python3 -c "exit(0 if float('${_complete_ppm}') < 1.0 else 1)" 2>/dev/null; then
  chmod +x "$ROOT/scripts/vm/ph_fleet_wake_all.sh" 2>/dev/null || true
  bash "$ROOT/scripts/vm/ph_fleet_wake_all.sh" >>"$ART/fleet_wake_all.log" 2>&1 || true
  python3 "$ROOT/scripts/vm/ph_fleet_measure.py"
fi
_live_crit="$(bash "$ROOT/scripts/vm/ph_fleet_live_priority.sh" critical_stale 2>/dev/null || echo false)"
if python3 -c "exit(0 if float('${_complete_ppm}') < 1.0 else 1)" 2>/dev/null; then
  export FLEET_AUTOSCALE_NO_SHED=1
  export FLEET_AUTOSCALE_FROZEN=1
  echo "$(date -u +%FT%TZ) fix_tick autoscale frozen complete_ppm=${_complete_ppm} FLEET_AUTOSCALE_FROZEN=1 FLEET_AUTOSCALE_NO_SHED=1" >>"$ART/autoscale_tick.log"
fi
if [[ "$_live_crit" != "true" ]] && [[ -x "$ROOT/scripts/vm/ph_fleet_autoscale.sh" ]]; then
  bash "$ROOT/scripts/vm/ph_fleet_autoscale.sh" once >>"$ART/autoscale_tick.log" 2>&1 || true
  python3 "$ROOT/scripts/vm/ph_fleet_measure.py"
fi
chmod +x "$ROOT/scripts/vm/ph_fleet_restart_pool_a_dead.sh" "$ROOT/scripts/vm/ph_fleet_stop_poolb_phsuper.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_restart_pool_a_dead.sh" >>"$ART/pool_a_restart.log" 2>&1 || true
bash "$ROOT/scripts/vm/ph_fleet_stop_poolb_phsuper.sh" >>"$ART/pool_b_stop.log" 2>&1 || true
chmod +x "$ROOT/scripts/vm/ph_fleet_ack_population_rca.sh" 2>/dev/null || true
if [[ -f "$ART/population_rca_ack.utc" ]]; then
  _ack_age="$(python3 -c "
from datetime import datetime, timezone
from pathlib import Path
t = Path('$ART/population_rca_ack.utc').read_text().strip()
d = datetime.fromisoformat(t.replace('Z', '+00:00'))
print(int((datetime.now(timezone.utc) - d).total_seconds()))
" 2>/dev/null || echo 99999)"
else
  _ack_age=99999
fi
if [[ "$_ack_age" -gt 3600 ]]; then
  bash "$ROOT/scripts/vm/ph_fleet_ack_population_rca.sh" >>"$ART/population_relay.log" 2>&1 || true
  date -u +%Y-%m-%dT%H:%M:%SZ >"$ART/population_rca_ack.utc"
fi
chmod +x "$ROOT/scripts/vm/ph_fleet_cursor_mailbox_status.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_cursor_mailbox_status.sh"
chmod +x "$ROOT/scripts/vm/ph_fleet_upload_iproyal_mailbox.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_upload_iproyal_mailbox.sh" || true
chmod +x "$ROOT/scripts/vm/ph_fleet_tick_relay.sh" 2>/dev/null || true
bash "$ROOT/scripts/vm/ph_fleet_tick_relay.sh" >>"$ART/tick_relay.log" 2>&1 || true