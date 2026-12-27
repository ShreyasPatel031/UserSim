#!/bin/bash
# Run by the cloud environment's SessionStart hook (see the environment's setup script).
# Logs gcloud in with the environment's service account key, so every new container can reach GCP.
# Prints no secret values.
set -u
key="$HOME/.config/usersim/gcp_key.json"
if [ -n "${GOOGLE_APPLICATION_CREDENTIALS_B64:-}" ]; then
  mkdir -p "$(dirname "$key")"; (umask 077; printf '%s' "$GOOGLE_APPLICATION_CREDENTIALS_B64" | base64 -d > "$key") || exit 0
elif [ -f "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]; then
  key="$GOOGLE_APPLICATION_CREDENTIALS"
else
  echo "agent_env: no GCP key in the environment; gcloud stays logged out"; exit 0
fi
command -v gcloud >/dev/null || { echo "agent_env: gcloud not installed"; exit 0; }
if gcloud auth activate-service-account --key-file="$key" --quiet >/dev/null 2>&1; then
  proj="${CLOUDSDK_CORE_PROJECT:-${GOOGLE_CLOUD_PROJECT:-${GCP_PROJECT:-}}}"
  [ -n "$proj" ] && gcloud config set project "$proj" --quiet >/dev/null 2>&1
  echo "agent_env: gcloud logged in as $(gcloud config get-value account 2>/dev/null), project ${proj:-unset}"
else
  echo "agent_env: gcloud login with the environment key failed"
fi
command -v ssh >/dev/null || echo "agent_env: no ssh client (apt-get install -y openssh-client) for gcloud compute ssh"
exit 0
