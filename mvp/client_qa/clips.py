"""Short video clips for findings a still screenshot can't show (freezes, crashes, things only visible across steps,
animations, scroll jumps), cut from the run's own LambdaTest session recording.

    python -m mvp.client_qa.clips RUN_DIR [RUN_DIR ...] [--bucket gs://.../runs/<build>] [--all]

For each fail/confusing note in RUN_DIR/log.jsonl that asks for a clip (`note ... --clip [BEFORE AFTER]`) or whose text
describes something a still can't show (freeze, crash, hang, toast, animation, scroll, keyboard, stays on, only after
...), cut [t - BEFORE, t + AFTER] around the note (default 12 s before, 4 s after; 5-20 s), where t maps the note's log
time onto the recording through the test-start mark. Writes RUN_DIR/marked/auto/<key>.mp4 and <key>.jpg (poster frame at
the note) and RUN_DIR/clips.json; --bucket also copies them to <bucket>/marked/auto/. key = shard + sha1(what +
" Expected: " + expected)[:10], the same key automark uses.

Privacy: a clip never starts before the test-start mark (login, sign-up and setup happen before it and are never cut),
and is cut from video only (no audio).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess

STILL_CANT_SHOW = re.compile(r"\b(freez|froze|hang|hung|crash|closed|home screen|spinner|toast|animat|scroll|jump|flicker|keyboard|"
                             r"stays? on|still selected|until (you )?(leave|go back|reopen)|after (sending|leaving)|disappear|"
                             r"reorder|loading)", re.I)
BEFORE, AFTER, MIN_LEN, MAX_LEN = 12.0, 4.0, 5.0, 20.0


def key_of(shard: str, note: dict) -> str:
    text = note.get("what", "") + (f" Expected: {note['expected']}" if note.get("expected") else "")
    return f"{shard}-" + hashlib.sha1(text.encode()).hexdigest()[:10]


def wants_clip(note: dict, everything: bool = False) -> bool:
    if note.get("status") not in ("fail", "confusing", "blocked"):
        return False
    return everything or bool(note.get("clip")) or bool(STILL_CANT_SHOW.search(note.get("what", "")))


def recording(run: str) -> str | None:
    """The full session recording, fetched once (LambdaTest links expire; ask for a fresh one)."""
    full = os.path.join(run, "full.mp4")
    if os.path.exists(full) and os.path.getsize(full) > 100_000:
        return full
    import requests
    sid = json.load(open(os.path.join(run, "session.json"))).get("session_id")
    r = requests.get(f"https://mobile-api.lambdatest.com/mobile-automation/api/v1/sessions/{sid}",
                     auth=(os.environ.get("LT_USERNAME", "proxy-injected"), os.environ.get("LT_ACCESS_KEY", "proxy-injected")), timeout=60)
    url = ((r.json() if r.ok else {}).get("data") or {}).get("video_url")
    if not url:
        return None
    with requests.get(url, stream=True, timeout=600) as v:
        v.raise_for_status()
        with open(full, "wb") as f:
            for chunk in v.iter_content(1 << 20):
                f.write(chunk)
    return full


def duration(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()
    return float(out or 0)


def cut_run(run: str, everything: bool = False) -> list[dict]:
    shard = os.path.basename(run.rstrip("/"))
    meta = json.load(open(os.path.join(run, "session.json")))
    log = [json.loads(l) for l in open(os.path.join(run, "log.jsonl"))]
    mark = next((x for x in log if x["kind"] == "mark"), None)
    if mark is None or meta.get("test_start_video_s") is None:
        print(f"{shard}: no test-start mark, no clips (a clip must never reach back into the login)")
        return []
    notes = [x for x in log if x["kind"] == "note" and wants_clip(x, everything)]
    hides = []   # login done after the mark, bracketed by HIDE/SHOW notes: no clip may overlap it
    for x in log:
        if x["kind"] == "note" and x.get("item") == "HIDE":
            hides.append([x["t"], None])
        elif x["kind"] == "note" and x.get("item") == "SHOW" and hides and hides[-1][1] is None:
            hides[-1][1] = x["t"]
    if not notes:
        return []
    full = recording(run)
    if not full:
        print(f"{shard}: recording not available yet")
        return []
    end, start_ok = duration(full), float(meta["test_start_video_s"])
    odir = os.path.join(run, "marked", "auto"); os.makedirs(odir, exist_ok=True)
    out = []
    for n in notes:
        at = start_ok + (n["t"] - mark["t"])                       # this note's moment in the recording
        b, a = (n.get("clip") or [BEFORE, AFTER]) if isinstance(n.get("clip"), list) else (BEFORE, AFTER)
        s, e = max(start_ok, at - float(b)), min(end, at + float(a))
        if e - s < MIN_LEN:
            s = max(start_ok, e - MIN_LEN)
        e = min(e, s + MAX_LEN)
        if e - s < 1:
            continue
        if any(start_ok + (h0 - mark["t"]) < e and start_ok + ((h1 or 1e9) - mark["t"]) > s for h0, h1 in hides):
            continue   # would show the login
        k = key_of(shard, n)
        mp4, jpg = os.path.join(odir, k + ".mp4"), os.path.join(odir, k + ".jpg")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s:.2f}", "-i", full, "-t", f"{e - s:.2f}", "-an",
                        "-vf", "scale=540:-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", mp4], check=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{min(max(at, s), e - 0.1):.2f}", "-i", full, "-frames:v", "1",
                        "-vf", "scale=540:-2", "-q:v", "4", jpg], check=True)
        out.append({"key": key_of(shard, n), "what": n["what"], "clip": os.path.relpath(mp4, run), "poster": os.path.relpath(jpg, run),
                    "start_s": round(s - start_ok, 1), "seconds": round(e - s, 1)})
    json.dump(out, open(os.path.join(run, "clips.json"), "w"), indent=1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(); ap.add_argument("runs", nargs="+"); ap.add_argument("--bucket", default="")
    ap.add_argument("--all", action="store_true", help="clip every fail/confusing note, not only those a still can't show")
    a = ap.parse_args()
    for run in a.runs:
        got = cut_run(run, a.all)
        print(f"{os.path.basename(run.rstrip('/'))}: {len(got)} clips")
        for c in got:
            print(f"  {c['seconds']:5.1f}s  {c['what'][:90]}")
        if got and a.bucket:
            subprocess.run(["gsutil", "-q", "-m", "cp"] + [os.path.join(run, c[x]) for c in got for x in ("clip", "poster")] +
                           [a.bucket.rstrip("/") + "/marked/auto/"], check=True)


if __name__ == "__main__":
    main()
