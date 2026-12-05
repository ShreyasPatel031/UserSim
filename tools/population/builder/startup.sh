#!/bin/bash
# pop-store-builder: on every boot, rebuild store_v3 once, then power off (daily start by instance schedule).
B=gs://usersim-bakeoff-347838016394/usersim_sim; H=/opt/pop; W=$H/W; LOG=$H/boot_$(date -u +%Y%m%dT%H%MZ).log
mkdir -p $H $W; exec > >(tee -a $LOG) 2>&1
[ -f $H/skip_shutdown ] && NOSTOP=1
if [ ! -x $H/venv/bin/python3 ]; then apt-get update -q && apt-get install -y -q python3-venv; python3 -m venv $H/venv && $H/venv/bin/pip -q install pandas pyarrow numpy; fi
export PATH=$H/venv/bin:$PATH
rm -rf $H/repo && mkdir -p $H/repo && gsutil -q cp $B/raw/population/_builder/code.tgz $H/code.tgz && tar xzf $H/code.tgz -C $H/repo
cd $H/repo && bash tools/population/restore_state.sh $W
R=$W/raw; mkdir -p $R/up $R/daily $R/ph_followers $R/people_v3g
gsutil -q -m rsync -r $B/raw/ph_upvotes_full/ $R/up/
gsutil -q -m rsync -r $B/raw/ph_people_daily/ $R/daily/
gsutil -q -m rsync -r $B/raw/ph_followers/ $R/ph_followers/
gsutil -q -m rsync -r $B/raw/people_v3g/ $R/people_v3g/
BUILD_TIMEOUT=3600 bash tools/population/hourly_rebuild.sh $W
gsutil -q cp $LOG $B/raw/population/_builder/logs/
[ -z "$NOSTOP" ] && shutdown -h now
