#!/usr/bin/env bash
# Cloud-agent bootstrap: gcloud auth, pace.env, and proxy file for VM create / fleet scripts.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RUN_ID="${PACE_FLEET_RUN_ID:-$(cat "$ROOT/results/ph_fleet_full/latest_run.txt" 2>/dev/null || echo 20261108t082000z)}"
RUN_ID="${RUN_ID,,}"
ART="$ROOT/results/ph_fleet_full/${RUN_ID}"
PACE_ENV_FILE="${PACE_ENV_FILE:-$ART/pace.env}"
export PACE_ENV_FILE

if [[ -d /home/ubuntu/google-cloud-sdk/bin ]]; then
  export PATH="/home/ubuntu/google-cloud-sdk/bin:$PATH"
fi

if ! command -v gcloud >/dev/null 2>&1; then
  exit 0
fi

if [[ -n "${GOOGLE_APPLICATION_CREDENTIALS_B64:-}" && ! -f "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]]; then
  cred_dir="${GOOGLE_APPLICATION_CREDENTIALS:-/home/ubuntu/.config/gcloud-fleet/sa.json}"
  mkdir -p "$(dirname "$cred_dir")"
  cred_dir="$cred_dir" GOOGLE_APPLICATION_CREDENTIALS_B64="$GOOGLE_APPLICATION_CREDENTIALS_B64" python3 -c '
import base64, os, pathlib
p = pathlib.Path(os.environ["cred_dir"])
p.write_bytes(base64.b64decode(os.environ["GOOGLE_APPLICATION_CREDENTIALS_B64"]))
'
  export GOOGLE_APPLICATION_CREDENTIALS="$cred_dir"
  gcloud auth activate-service-account --key-file="$cred_dir" --quiet 2>/dev/null || true
fi

if [[ ! -f "$PACE_ENV_FILE" ]]; then
  mkdir -p "$ART"
  project="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
  bucket="${MVP_GCS_BUCKET:-}"
  if [[ -z "$bucket" && -n "$project" ]]; then
    bucket="$(gcloud storage buckets list --project="$project" --format='value(name)' 2>/dev/null | grep -m1 -E 'usersim|bakeoff' || true)"
  fi
  [[ -n "$bucket" ]] || {
    echo "ph_fleet_bootstrap_agent_env: set MVP_GCS_BUCKET or GCP project with a usersim bucket" >&2
    bucket="__UNSET__"
  }
  zone="${PACE_ZONE:-$(gcloud compute instances list --project="$project" --filter="name~'^feeder-fleet-${RUN_ID}-' AND status=RUNNING" --format='value(zone)' 2>/dev/null | head -1)}"
  sa="${PACE_SERVICE_ACCOUNT:-$(gcloud config get-value account 2>/dev/null || true)}"
  if [[ "$bucket" == "__UNSET__" ]]; then
    exit 1
  fi
  vm_gcs="gs://${bucket}/usersim_sim/raw/ph_population/people_live/vm"
  gcloud storage cp "${vm_gcs}/_code/pace.env" "$PACE_ENV_FILE" 2>/dev/null \
    || gcloud storage cp "gs://${bucket}/usersim_sim/mailbox/fleet_operator/pace.env" "$PACE_ENV_FILE" 2>/dev/null \
    || cat >"$PACE_ENV_FILE" <<EOF
GCP_PROJECT=${project}
MVP_GCS_BUCKET=${bucket}
PACE_ZONE=${zone}
PACE_FLEET_RUN_ID=${RUN_ID}
PACE_GCS_VM_ROOT=${vm_gcs}
PACE_SERVICE_ACCOUNT=${sa}
AGENT_MSGS_PROJECT=${project}
EOF
fi

# shellcheck source=/dev/null
set -a
source "$PACE_ENV_FILE"
set +a

ref_slot="${FLEET_BOOTSTRAP_REF_SLOT:-30}"
name="feeder-fleet-${RUN_ID}-${ref_slot}"
proxy_out="${PACE_PROXY_FILE:-$ROOT/.purl}"
if [[ ! -f "$proxy_out" ]]; then
  pool="${PACE_IPROYAL_POOL:-$ROOT/secrets/iproyal.pool}"
  if [[ -f "$pool" ]]; then
    line="$(awk 'NF && $0 !~ /^#/ {print; exit}' "$pool")"
    if [[ -n "$line" ]]; then
      src="$line"
      [[ "$src" != /* ]] && src="$ROOT/$src"
      [[ -f "$src" ]] && cp "$src" "$proxy_out"
    fi
  fi
fi
if [[ ! -f "$proxy_out" ]] && [[ -n "${PACE_ZONE:-}" ]]; then
  gcloud compute ssh "$name" --zone="$PACE_ZONE" --project="${GCP_PROJECT}" --tunnel-through-iap --quiet \
    --ssh-flag=-oConnectTimeout=20 </dev/null \
    --command='curl -sf -H Metadata-Flavor:Google http://metadata.google.internal/computeMetadata/v1/instance/attributes/proxy-url' \
    >"$proxy_out" 2>/dev/null || true
fi
chmod 600 "$proxy_out" 2>/dev/null || true
export PACE_PROXY_FILE="$proxy_out"

normalize_pace_exports() {
  local f="$1"
  [[ -f "$f" ]] || return 0
  python3 - "$f" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
out = []
for ln in p.read_text().splitlines():
    s = ln.strip()
    if not s or s.startswith("#"):
        out.append(ln)
        continue
    if s.startswith("export "):
        out.append(s)
    elif "=" in s and not s.startswith("export"):
        out.append("export " + s)
    else:
        out.append(ln)
p.write_text("\n".join(out) + ("\n" if out else ""))
PY
}
normalize_pace_exports "$PACE_ENV_FILE"
if [[ ! -f "$ART/pace.env" ]]; then
  cp -f "$PACE_ENV_FILE" "$ART/pace.env"
elif [[ "$PACE_ENV_FILE" != "$ART/pace.env" ]]; then
  cp -f "$PACE_ENV_FILE" "$ART/pace.env"
fi
normalize_pace_exports "$ART/pace.env"

ensure_iproyal_agent_secrets() {
  mkdir -p "$ROOT/secrets"
  local b="${MVP_GCS_BUCKET:-}"
  [[ -n "$b" ]] || return 0
  local op="gs://${b}/usersim_sim/mailbox/fleet_operator"
  gcloud storage cp "${op}/iproyal.pool" "$ROOT/secrets/iproyal.pool" 2>/dev/null \
    || gcloud storage cp "${op}/secrets/iproyal.pool" "$ROOT/secrets/iproyal.pool" 2>/dev/null \
    || true
  gcloud storage cp "${op}/iproyal.env" "$ROOT/secrets/iproyal.env" 2>/dev/null \
    || gcloud storage cp "${op}/secrets/iproyal.env" "$ROOT/secrets/iproyal.env" 2>/dev/null \
    || true
  if [[ ! -f "$ROOT/secrets/iproyal.env" ]]; then
    tok="$(gcloud secrets versions access latest --secret="${IPROYAL_TOKEN_SECRET:-IPROYAL_API_TOKEN}" \
      ${GCP_PROJECT:+--project="$GCP_PROJECT"} 2>/dev/null || true)"
    if [[ -n "$tok" ]]; then
      umask 077
      printf 'IPROYAL_API_TOKEN=%s\n' "$tok" >"$ROOT/secrets/iproyal.env"
      umask 022
    fi
  fi
  if [[ -f "$ROOT/secrets/iproyal.env" && -x "$ROOT/scripts/vm/ph_iproyal_sync_pool.sh" ]]; then
    (cd "$ROOT" && bash scripts/vm/ph_iproyal_sync_pool.sh) >>"$ART/bootstrap_iproyal.log" 2>&1 || true
  fi
  export PACE_IPROYAL_POOL="${PACE_IPROYAL_POOL:-$ROOT/secrets/iproyal.pool}"
  if [[ ! -f "$ROOT/secrets/iproyal.pool" ]]; then
    echo "bootstrap: no iproyal.pool — run scripts/vm/ph_fleet_publish_operator_iproyal.sh from operator host or set Secret Manager IPROYAL_API_TOKEN" >>"$ART/bootstrap_iproyal.log" 2>&1 || true
  fi
  local _assign="$ART/iproyal_assignments.json"
  local _mbox
  _mbox="$(mktemp)"
  if gcloud storage cp "gs://${b}/usersim_sim/mailbox/from_cursor/iproyal_assignments.json" \
    "$_mbox" 2>/dev/null; then
    PACE_REPO_ROOT="$ROOT" PACE_FLEET_RUN_ID="$RUN_ID" python3 "$ROOT/scripts/vm/ph_iproyal_assignments.py" \
      merge-mailbox "$_assign" "$_mbox" >>"$ART/bootstrap_iproyal.log" 2>&1 \
      || cp -f "$_mbox" "$_assign" 2>/dev/null || true
  fi
  rm -f "$_mbox"
}
ensure_iproyal_agent_secrets