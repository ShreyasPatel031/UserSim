#!/bin/bash
# Rebuild the population agent's working dir on a fresh container. Usage: restore_state.sh W
# Needs: gcloud login (GOOGLE_APPLICATION_CREDENTIALS_B64 -> activated below if no account) and the repo on claude/population-data.
W=${1:?work dir}; B=gs://usersim-bakeoff-347838016394/usersim_sim
mkdir -p $W/inbox $W/raw $W/hidx/out
if ! gcloud auth list --format='value(account)' 2>/dev/null | grep -q .; then
  [ -n "$GOOGLE_APPLICATION_CREDENTIALS_B64" ] || { echo "RESTORE_FAIL no gcloud account and no GOOGLE_APPLICATION_CREDENTIALS_B64"; exit 1; }
  ( umask 077; printf %s "$GOOGLE_APPLICATION_CREDENTIALS_B64" | base64 -d > $W/.sa.json ); gcloud auth activate-service-account --key-file=$W/.sa.json -q; rm -f $W/.sa.json
fi
gsutil -q cp $B/raw/population/_salt $W/salt && chmod 600 $W/salt || { echo "RESTORE_FAIL salt"; exit 1; }
for f in msg_state.json freshness_state.json pb60.log pool_pid_handle.json lineup_priority_20261129.txt; do gsutil -q cp $B/raw/_babysitter/population_agent_state/$f $W/$f 2>/dev/null; done
echo "RESTORED salt + $(ls $W | grep -cE 'msg_state|freshness_state|pb60|pool_pid|lineup') state files; next: bash tools/population/hourly.sh $W"
