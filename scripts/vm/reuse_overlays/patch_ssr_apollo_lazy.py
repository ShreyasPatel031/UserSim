#!/usr/bin/env python3
"""APOLLO_LAZY_SSR_PATCH: Product Hunt SSR transport pushes lazy functions, not raw JSON.

PH now uses:
  .push(function(s){return{"rehydrate":{...},"events":[...]}})
Legacy ssr_results assumed `.push({...})` and JSON-decoded the whole chunk, so profile SSR
never parsed and pdeep reported person_error at secs=0 for every handle.

Fix: for lazy pushes, bracket-extract the "events" array and feed existing ph_batch merge logic.
"""
from __future__ import annotations

import pathlib
import sys

SSR = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "/opt/ph/reuse") / "ssr.py"
if SSR.exists() and "APOLLO_LAZY_SSR_PATCH" in SSR.read_text():
    print("ssr_apollo_lazy already patched")
    sys.exit(0)

CONTENT = """import json,re
# APOLLO_LAZY_SSR_PATCH
PUSH='ApolloSSRDataTransport")] ??= []).push('
_UD=re.compile(r'(?<=[:\\[,])undefined(?=[,\\]}])')

def _events_array(chunk):
    m=re.search(r'"events"\\s*:\\s*\\[', chunk)
    if not m: return None
    i,depth=m.end()-1,0
    for j in range(i,len(chunk)):
        c=chunk[j]
        if c=='[': depth+=1
        elif c==']':
            depth-=1
            if depth==0:
                return json.loads(_UD.sub('null', chunk[i:j+1]))
    return None

def _parse_chunk(chunk):
    chunk=chunk.strip()
    if chunk.startswith('function'):
        ev=_events_array(chunk)
        if ev is not None:
            return {'events':ev}
        return {'_err':'lazy Apollo push without parseable events'}
    chunk=_UD.sub('null', chunk)
    o,_=json.JSONDecoder().raw_decode(chunk)
    return o

def ssr_results(s):
    out=[]; i=0
    while True:
        i=s.find(PUSH,i)
        if i<0: break
        i+=len(PUSH); chunk=s[i:s.find('</script>',i)]
        try: out.append(_parse_chunk(chunk))
        except Exception as e: out.append({'_err':str(e)})
    return out

def walk(o,fn):
    fn(o)
    if isinstance(o,dict): [walk(v,fn) for v in o.values()]
    elif isinstance(o,list): [walk(v,fn) for v in o]

if __name__=='__main__':
    import sys
    for f in sys.argv[1:]:
        r=ssr_results(open(f).read()); print(f,len(r))
        for o in r:
            if '_err' in o: print(' ERR',o); continue
            print(' keys',list(o.keys()))
            for ev in o.get('events') or []:
                print('  ev',json.dumps(ev)[:300])
"""

SSR.write_text(CONTENT)
print("patched ssr_apollo_lazy")