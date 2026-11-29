"""Score a QA run against what the client's own testers found on the same build (the answer key).

    python -m mvp.client_qa.score --key ANSWER_KEY.json --runs RUN_DIR [RUN_DIR ...] [--findings OUT/findings.json] [--out score.json]

answer key: [{"id", "who", "kind", "text"}] written from the team's testing thread (kept private).
Ours: every fail/confusing/blocked note in the runs (what the testers saw) and, if given, the published cards (what reached
people). One judge call per key item says whether any of ours describes the same problem. Reports recall twice:
seen (in any note) and reported (on a published card), plus our published cards the team did not report.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os

SCH = {"type": "object", "properties": {"match": {"type": "array", "items": {"type": "integer"}}, "why": {"type": "string"}},
       "required": ["match", "why"]}


def ours(runs: list[str]) -> list[dict]:
    out = []
    for r in runs:
        for l in open(os.path.join(r, "log.jsonl")):
            x = json.loads(l)
            if x.get("kind") == "note" and x.get("status") in ("fail", "confusing", "blocked") and x.get("item") != "FTUE":
                out.append({"run": os.path.basename(r.rstrip("/")), "status": x["status"], "text": x["what"]})
    return out


def judge(cl, d, item: dict, cands: list[str]) -> dict:
    listing = "\n".join(f"{i}: {c[:300]}" for i, c in enumerate(cands)) or "(none)"
    r, _ = d.call_json(cl, SCH, "You match QA findings. Be strict: same underlying problem on the same feature, not just the same area.",
                       [{"type": "text", "text": f"Team finding: {item['text']}\n\nOur findings:\n{listing}\n\n"
                         "match = indexes of our findings that describe the same problem (empty if none). why = one sentence."}],
                       effort="low", max_tokens=3000)
    return r or {"match": [], "why": "no answer"}


def main() -> None:
    ap = argparse.ArgumentParser(); ap.add_argument("--key", required=True); ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--findings", default=""); ap.add_argument("--out", default="")
    a = ap.parse_args()
    import mvp.client_qa.detect_eval as d
    key = json.load(open(a.key)); notes = ours(a.runs)
    cards = json.load(open(a.findings)) if a.findings else []
    cl = d.client()
    with cf.ThreadPoolExecutor(8) as ex:
        seen = list(ex.map(lambda k: judge(cl, d, k, [n["text"] for n in notes]), key))
        rep = list(ex.map(lambda k: judge(cl, d, k, [c["title"] + ". " + c.get("detail", "") for c in cards]), key)) if cards else [{"match": []}] * len(key)
    rows = [{"id": k["id"], "team": k["text"], "seen": bool(s["match"]), "reported": bool(r["match"]),
             "ours": [notes[i]["text"][:160] for i in s["match"] if i < len(notes)], "why": s["why"]} for k, s, r in zip(key, seen, rep)]
    used = {i for r in rep for i in r["match"]}
    extra = [c["title"] for i, c in enumerate(cards) if i not in used]
    res = {"key_items": len(key), "seen": sum(r["seen"] for r in rows), "reported": sum(r["reported"] for r in rows),
           "cards": len(cards), "cards_not_in_key": extra, "rows": rows}
    print(f"seen {res['seen']}/{len(key)}, reported {res['reported']}/{len(key)}; {len(extra)} of {len(cards)} cards not in the team's list")
    for r in rows:
        print(f"  {r['id']:4} {'SEEN' if r['seen'] else '----'} {'REPORTED' if r['reported'] else '--------'}  {r['team'][:90]}")
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
