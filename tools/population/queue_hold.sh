#!/bin/bash
# Publish the fleet work queue (lineup priority first). Counts only. Usage: queue_hold.sh W
W=${1:?}; B=gs://usersim-bakeoff-347838016394/usersim_sim; R=$B/raw; REPO=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p $W/hidx/out
gsutil -q cp $R/ph_population/people_live/need_list.jsonl $W/hidx/out/need_list.jsonl
gsutil -q cp $R/ph_population/people_live/completion_queue.txt $W/hidx/out/completion_queue.txt
gsutil -q cp $R/_babysitter/quality/latest_complete.txt $W/complete_latest.txt
gsutil -q cp $R/_cursor/lineup_priority_20261129.txt $W/lineup_priority_20261129.txt 2>/dev/null
PM=""; [ -s $W/pool_pid_handle.json ] && PM="--pid-map $W/pool_pid_handle.json"
PR=""; [ -s $W/lineup_priority_20261129.txt ] && PR="--priority $W/lineup_priority_20261129.txt"
python3 $REPO/tools/population/fleet_work_queue.py $W/hidx/out/completion_queue.txt $W/hidx/out/need_list.jsonl $W/complete_latest.txt $W/fleet_work_queue.txt $PM $PR \
  && gsutil -q cp $W/fleet_work_queue.txt $R/_cursor/fleet_work_queue.txt && echo "FLEET_WORK_QUEUE_OK" || echo "FLEET_WORK_QUEUE_FAIL"
