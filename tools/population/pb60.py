#!/usr/bin/env python3
"""POST_BLOCK_IP_CHANGE_60M for one audit stamp: saves landing within 60 min after a slot's post-block IP change.
Usage: pb60.py W STAMP  -> one counts-only line (also appended to W/pb60.log)"""
import datetime as dt, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apply_audit as A
W, stamp = sys.argv[1], sys.argv[2]; SC = f"{W}/cursor_audit_cache/status"
rows = [l.split("\t") for l in A.sh("gsutil", "cat", f"{A.CUR}/audit_{stamp}.tsv").stdout.splitlines() if l.strip() and not l.startswith("#")]
rows = [r for r in rows if len(r) >= 5 and r[2] in ("merge", "replace", "held_gate", "fail")]
p = lambda s: dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
ev, t, f, per = {}, 0, 0, {}
for r in rows:
    vm = r[4]
    if vm not in ev: ev[vm] = A.vm_evidence(SC, vm)
    held = ev[vm][1]
    try: hit = bool(held) and 0 <= (p(r[1]) - p(held)).total_seconds() <= 3600
    except Exception: hit = False
    if hit: t += 1; per[vm] = per.get(vm, 0) + 1
    else: f += 1
vms = ",".join(f"{k}:{v}" for k, v in sorted(per.items()))
line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} POST_BLOCK_IP_CHANGE_60M {stamp}: true={t} false={f} unknown=0 vms={vms}"
print(line); open(f"{W}/pb60.log", "a").write(line + "\n")
