#!/usr/bin/env python3
"""Verify one apply_audit run: every merged/replaced person's store copy must equal the audited local copy.
Differing copies are re-copied from the audited copy. Counts only to stdout.
Usage: merge_verify.py W STAMP"""
import filecmp, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
G = "gs://usersim-bakeoff-347838016394/usersim_sim"; VM = f"{G}/raw/ph_population/people_live/vm"; CUR = f"{G}/raw/_cursor"
sh = lambda *a, **k: subprocess.run(a, capture_output=True, text=True, **k)
W, stamp = sys.argv[1], sys.argv[2]
D = f"{W}/cursor_audit/people_live/vm"; S = f"{W}/merge_verify_store"
subprocess.run(["rm", "-rf", S]); os.makedirs(S)
rows = [l.split("\t") for l in sh("gsutil", "cat", f"{CUR}/audit_{stamp}.tsv").stdout.splitlines() if l.strip() and not l.startswith("#")]
names = [r[0] for r in rows if len(r) >= 5 and r[2] in ("merge", "replace")]
local = [n for n in names if os.path.exists(f"{D}/{n}.json")]
nolocal = len(names) - len(local)
batches = [local[i:i + 1000] for i in range(0, len(local), 1000)]
with ThreadPoolExecutor(4) as ex:
    list(ex.map(lambda b: sh("gcloud", "storage", "cp", "-I", S + "/", input="".join(f"{VM}/{n}.json\n" for n in b)), batches))
same, bad = 0, []
for n in local:
    if os.path.exists(f"{S}/{n}.json") and filecmp.cmp(f"{S}/{n}.json", f"{D}/{n}.json", shallow=False): same += 1
    else: bad.append(n)
for i in range(0, len(bad), 1000):
    sh("gcloud", "storage", "cp", "-I", f"{VM}/", input="".join(f"{D}/{n}.json\n" for n in bad[i:i + 1000]))
print(f"MERGE_VERIFY {stamp}: merged {len(names)}, same {same}, differed {len(bad)} (re-copied from the audited copy), no local copy {nolocal}")
