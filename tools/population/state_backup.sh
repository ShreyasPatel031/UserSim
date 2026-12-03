#!/bin/bash
# Mirror the small state files to the bucket so a fresh container can restore them. Counts-only/non-secret files only (salt already lives in raw/population/_salt).
W=${1:?}; D=gs://usersim-bakeoff-347838016394/usersim_sim/raw/_babysitter/population_agent_state
for f in msg_state.json freshness_state.json pb60.log pool_pid_handle.json lineup_priority_20261129.txt; do [ -s $W/$f ] && gsutil -q cp $W/$f $D/$f; done; echo STATE_BACKED_UP
