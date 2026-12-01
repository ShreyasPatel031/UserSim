"""Hand-driven real-iPhone sessions on LambdaTest: the QA agent (Claude in the session) looks at each screenshot and
decides every action itself. No model sits in this loop.

Start one device server per variation (each holds its own LambdaTest session, so variations run on separate phones):

    python -m mvp.client_qa.drive serve --app lt://APP... --port 8801 --out mvp/client_qa/private/runs/<build>/<var> \
        --name "ENG-814 A build 4244" --build reframe-4244 [--device "iPhone 15" --os 17]

Then drive it (each command prints a compact element list and saves a screenshot under <out>/shots/):

    python -m mvp.client_qa.drive 8801 look [tag]
    Logins: type "{{EMAIL}}" / "{{PASSWORD}}"; real values come from QA_LOGIN_ENV (mvp.device.ios_lambdatest.fill_secrets).
    Do real swipes wherever a screen has more below: the client wants to see scrolling.
    python -m mvp.client_qa.drive 8801 typeinto FIELD TEXT | multitap X Y N [HOLD_S]
    Before every run read, and after every run add to, the private client knowledge file (Reframe:
    gs://usersim-bakeoff-347838016394/usersim_sim/client_qa/reframe/knowledge.md). Test only the build the brief names.
    python -m mvp.client_qa.drive 8801 tap X Y | label "Text" | type "text" | swipe up|down|left|right | back | wait S
    python -m mvp.client_qa.drive 8801 note ITEM pass|fail|blocked|confusing "what happened" ["expected"] [--on "Label" ...] [--box X1 Y1 X2 Y2]
        a fail/confusing note pen-marks the CURRENT screenshot at once: --on circles the element with that label in this screen's
        page source, --box circles a rectangle in points; a fail/confusing note without a mark is refused
    python -m mvp.client_qa.drive 8801 mark          -> "the test starts here" (first screen after login); the client
                                                        video starts at this point, so log in before marking
    python -m mvp.client_qa.drive 8801 quit          -> closes the session, writes session.json with the video link

Every action and note is appended to <out>/log.jsonl with a timestamp and the screenshot it was taken on, so
mvp.client_qa.report can build the per-checklist report. Credentials: LT_USERNAME / LT_ACCESS_KEY (dummy values are
fine where the proxy injects the real ones); nothing secret is written to disk.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

NOISE = ("scroll bar", "Screen Recording", "Key '")


def _shrink(png: bytes, width: int = 430) -> bytes:
    """Smaller copy for the agent to read (full-size kept for the report)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(png))
        if im.width > width:
            im = im.resize((width, int(im.height * width / im.width)))
        b = io.BytesIO(); im.convert("RGB").save(b, "JPEG", quality=70)
        return b.getvalue()
    except Exception:  # noqa: BLE001
        return png


def serve(a) -> None:
    os.environ.setdefault("LT_USERNAME", "proxy-injected")
    os.environ.setdefault("LT_ACCESS_KEY", "proxy-injected")
    from mvp.device.ios_lambdatest import LTDevice, fill_secrets, session_info
    os.makedirs(f"{a.out}/shots", exist_ok=True)
    t0 = time.time()
    # The plan has one device slot: a session request waits in LambdaTest's queue and the proxy may cut the long
    # request ("upstream request failed"). Keep asking until a phone is free.
    while True:
        try:
            dev = LTDevice(a.app, a.device, a.os, name=a.name, build=a.build, network=getattr(a, "network", ""), language=getattr(a, "language", ""), locale=getattr(a, "locale", ""), app_lang=getattr(a, "app_lang", ""), app_locale=getattr(a, "app_locale", ""))
            break
        except Exception as e:  # noqa: BLE001
            if time.time() - t0 > a.queue_max:
                raise
            print(f"waiting for a device: {repr(e)[:120]}", flush=True)
            time.sleep(20)
    log = open(f"{a.out}/log.jsonl", "a")
    actions = open(f"{a.out}/actions.jsonl", "a")  # mvp.device.touch_overlay format, t = seconds into the recording
    state = {"n": 0, "last": None}
    meta = {"session_id": dev.session_id, "app": a.app, "device": a.device, "os": a.os, "name": a.name,
            "items": [i.strip() for i in getattr(a, "items", "").split(",") if i.strip()], "network": getattr(a, "network", ""),
            "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
            "connect_s": round(time.time() - t0, 1)}
    json.dump(meta, open(f"{a.out}/session.json", "w"), indent=1)
    print(json.dumps(meta), flush=True)

    def write(rec):
        rec["t"] = round(time.time() - t0, 1)
        log.write(json.dumps(rec) + "\n"); log.flush()

    def look(tag):
        o = dev.observe()
        state["n"] += 1
        p = f"{a.out}/shots/{state['n']:03d}_{tag}.png"
        open(p, "wb").write(o["screenshot_png"])
        small = p[:-4] + ".small.jpg"
        open(small, "wb").write(_shrink(o["screenshot_png"]))
        state["last"] = os.path.relpath(p, a.out)
        els = [e for e in o["elements"] if not any(k in e["label"] for k in NOISE)]
        # page source for this exact screenshot: findings may only be marked on an element located here
        json.dump({"size": o["size"], "elements": o["elements"]}, open(p[:-4] + ".elements.json", "w"))
        write({"kind": "look", "shot": state["last"]})
        return {"shot": small, "size": o["size"], "elements": els}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            try:
                if self.path == "/look":
                    r = look(body.get("tag", "obs"))
                elif self.path == "/act":
                    act = {k: v for k, v in body.items() if k not in ("tag", "settle")}
                    if act["action"] in ("tap_label", "type_into") and "x" not in act:
                        try:  # where the finger lands, so the client video can show the touch
                            q = (act.get("label") or act.get("field") or "").replace('"', "")
                            r_ = dev.d.find_element("-ios predicate string", f'label == "{q}" OR name == "{q}"').rect
                            act = {**act, "x": r_["x"] + r_["width"] // 2, "y": r_["y"] + r_["height"] // 2}
                        except Exception:  # noqa: BLE001
                            pass
                    t_rec = round(time.time() - t0 - meta["connect_s"], 1)
                    try:
                        if act["action"] == "back":
                            dev.d.back(); res = "ok"
                        else:
                            res = dev.act(fill_secrets(act))  # {{EMAIL}} / {{PASSWORD}} filled here, never logged
                    except Exception as e:  # noqa: BLE001
                        res = f"error: {type(e).__name__}"
                    logged = {k: v for k, v in act.items() if k != "text"}  # typed text is never written
                    write({"kind": "act", "action": logged, "result": res, "on": state["last"]})
                    actions.write(json.dumps({"t": t_rec, "action": logged, "result": res}) + "\n"); actions.flush()
                    time.sleep(float(body.get("settle", 1.5)))
                    r = look(body.get("tag", act["action"]))
                elif self.path == "/mark":
                    # seconds into the LambdaTest recording, which starts when the session connects
                    write({"kind": "mark", "video_s": round(time.time() - t0 - meta["connect_s"], 1), "shot": state["last"]})
                    meta["test_start_video_s"] = round(time.time() - t0 - meta["connect_s"], 1)
                    json.dump(meta, open(f"{a.out}/session.json", "w"), indent=1)
                    r = {"test_start_video_s": meta["test_start_video_s"]}
                elif self.path == "/note":
                    write({"kind": "note", **body, "shot": state["last"]})
                    r = {"noted": body.get("item")}
                elif self.path == "/quit":
                    sid = dev.session_id
                    dev.quit()
                    time.sleep(8)
                    info = (session_info(sid).get("data") or {})
                    meta.update({"seconds": round(time.time() - t0), "video_url": info.get("video_url"),
                                 "session_url": info.get("public_url") or info.get("dashboard_url")})
                    json.dump(meta, open(f"{a.out}/session.json", "w"), indent=1)
                    r = meta
                else:
                    r = {"err": "path"}
            except Exception as e:  # noqa: BLE001
                write({"kind": "error", "path": self.path, "body": body, "err": repr(e)[:300]})
                r = {"err": repr(e)[:300]}
            b = json.dumps(r).encode()
            self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers()
            self.wfile.write(b)
            if self.path == "/quit":
                os._exit(0)

    HTTPServer(("127.0.0.1", a.port), H).serve_forever()


def call(port: int, path: str, body: dict) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=300).read())


LAST = "/tmp/usersim_drive_last_{}.txt"


def mark_note(shot_png: str, on: list[str], boxes: list[list[float]], title: str) -> tuple[str | None, list[str]]:
    """Pen-mark a note's own screenshot the moment the note is made: each --on label is found in THIS screenshot's page source
    (<shot>.elements.json, saved by look) and its frame circled; each --box (x1 y1 x2 y2 in points) is circled as given.
    Returns (marked png path or None, labels that were not found)."""
    from PIL import Image
    from mvp.client_qa.annotate import annotate
    src_p = shot_png[:-4] + ".elements.json"
    src = json.load(open(src_p)) if os.path.exists(src_p) else {"size": None, "elements": []}
    W = Image.open(shot_png).width
    k = W / (src["size"] or {"width": W / 3})["width"]
    rects, missing = [], []
    for lab in on:
        els = [e for e in src["elements"] if e.get("frame") and e.get("label")]
        hit = [e for e in els if e["label"].strip() == lab.strip()] or \
              [e for e in els if e["label"].strip().lower() == lab.strip().lower()] or \
              [min([e for e in els if lab.strip().lower() in e["label"].lower()] or [None], key=lambda e: e["frame"][2] * e["frame"][3] if e else 0)]
        hit = [e for e in hit if e]
        if not hit:
            missing.append(lab); continue
        seen = set()
        for e in hit:   # every element with exactly that label (a Button and its StaticText share one place: circle it once)
            x, y, w, h = e["frame"]
            if any(abs(x - a) < 8 and abs(y - b) < 8 for a, b in seen):
                continue
            seen.add((x, y))
            rects.append((int((x - 6) * k), int((y - 6) * k), int((x + w + 6) * k), int((y + h + 6) * k)))
    for b in boxes:
        rects.append(tuple(int(v * k) for v in b))
    if not rects:
        return None, missing
    mdir = os.path.join(os.path.dirname(os.path.dirname(shot_png)), "marked"); os.makedirs(mdir, exist_ok=True)
    out = os.path.join(mdir, os.path.basename(shot_png)[:-4] + "_" + str(time.time_ns() // 1000000) + ".png")
    annotate(shot_png, out, rects, title)
    return out, missing


def show(r: dict) -> None:
    if r.get("shot") and "_PORT" in globals():
        open(LAST.format(_PORT), "w").write(r["shot"])
    if "elements" not in r:
        print(json.dumps(r)); return
    print(f"shot {r['shot']}  screen {r['size']['width']}x{r['size']['height']}")
    for e in r["elements"]:
        print(f"  {e['type'][:12]:12} {e['x']:4},{e['y']:<4} {e['label']}")


def cli(argv: list[str]) -> None:
    port, cmd, rest = int(argv[0]), argv[1], argv[2:]
    globals()["_PORT"] = port
    if cmd == "look":
        show(call(port, "/look", {"tag": rest[0] if rest else "look"}))
    elif cmd == "tap":
        show(call(port, "/act", {"action": "tap", "x": int(rest[0]), "y": int(rest[1])}))
    elif cmd == "label":
        show(call(port, "/act", {"action": "tap_label", "label": rest[0]}))
    elif cmd == "type":
        show(call(port, "/act", {"action": "type", "text": rest[0], "tag": "type"}))  # use {{EMAIL}} / {{PASSWORD}} for logins
    elif cmd == "typeinto":  # typeinto FIELD TEXT (field: label/placeholder, or "password")
        show(call(port, "/act", {"action": "type_into", "field": rest[0], "text": rest[1], "tag": "type"}))
    elif cmd == "multitap":  # multitap X Y N [HOLD_S]: one timed sequence (e.g. the admin gesture: 3 taps, hold last)
        act = {"action": "multi_tap", "x": int(rest[0]), "y": int(rest[1]), "n": int(rest[2])}
        if len(rest) > 3:
            act["hold"] = float(rest[3])
        show(call(port, "/act", act))
    elif cmd == "swipe":
        show(call(port, "/act", {"action": "swipe", "direction": rest[0]}))
    elif cmd == "back":
        show(call(port, "/act", {"action": "back"}))
    elif cmd == "relaunch":   # relaunch LANG REGION: quit the app and open it as if the phone were set to that language and region
        B = "com.glucobit.cravingBuster.CravingBuster" if len(rest) < 3 else rest[2]
        call(port, "/act", {"action": "terminate", "bundle": B, "settle": 1})
        args = ["-AppleLanguages", f"({rest[0]})", "-AppleLocale", rest[1]] if rest else []
        show(call(port, "/act", {"action": "launch", "bundle": B, "arguments": args, "settle": 4, "tag": "relaunch"}))
    elif cmd == "wait":
        show(call(port, "/act", {"action": "wait", "s": float(rest[0]) if rest else 3, "settle": 0}))
    elif cmd == "note":
        # note ITEM STATUS "what" ["expected"] [--on "Label" ...] [--box X1 Y1 X2 Y2 ...] [--nomark]
        # fail/confusing notes are marked on the current screenshot right now; no mark, no note (unless --nomark: blocked/pass only)
        # --clip [BEFORE AFTER]: also cut a short clip (freezes, crashes, toasts, animations, things across steps)
        # --with NNN --on2 "Label" / --box2 ...: a two-screen problem; NNN is the earlier look's number (e.g. 044), marked too
        pos, on, boxes, nomark, clip, with_, on2, boxes2, i = [], [], [], False, None, None, [], [], 0
        num = lambda x: x.replace(".", "", 1).isdigit()
        while i < len(rest):
            if rest[i] == "--on":
                on.append(rest[i + 1]); i += 2
            elif rest[i] == "--box":
                boxes.append([float(v) for v in rest[i + 1:i + 5]]); i += 5
            elif rest[i] == "--on2":
                on2.append(rest[i + 1]); i += 2
            elif rest[i] == "--box2":
                boxes2.append([float(v) for v in rest[i + 1:i + 5]]); i += 5
            elif rest[i] == "--with":
                with_ = rest[i + 1]; i += 2
            elif rest[i] == "--clip":
                if i + 2 < len(rest) and num(rest[i + 1]) and num(rest[i + 2]):
                    clip = [float(rest[i + 1]), float(rest[i + 2])]; i += 3
                else:
                    clip = True; i += 1
            elif rest[i] == "--nomark":
                nomark = True; i += 1
            else:
                pos.append(rest[i]); i += 1
        item, status, what = pos[0], pos[1], pos[2]
        body = {"item": item, "status": status, "what": what, "expected": pos[3] if len(pos) > 3 else ""}
        if clip:
            body["clip"] = clip
        if status in ("fail", "confusing"):
            if nomark:
                sys.exit("a fail/confusing note must show the problem: add --on LABEL or --box X1 Y1 X2 Y2 (points); --nomark is for pass/blocked")
            last = open(LAST.format(port)).read().strip() if os.path.exists(LAST.format(port)) else ""
            png = last.replace(".small.jpg", ".png")
            if not (png and os.path.exists(png)):
                sys.exit("no screenshot to mark: run `look` on the screen that shows the problem first")
            marked, missing = mark_note(png, on, boxes, what.split(". ")[0])
            if with_ and marked:
                import glob as _g
                from PIL import Image
                prev = sorted(p_ for p_ in _g.glob(os.path.join(os.path.dirname(png), with_ + "_*.png")) if not p_.endswith(".small.png"))
                if not prev:
                    sys.exit(f"no earlier screenshot {with_}_*.png in this run")
                m2, miss2 = mark_note(prev[0], on2, boxes2, "earlier screen")
                missing += miss2
                if not m2:
                    sys.exit("the earlier screen got no mark: give --on2 LABEL or --box2 X1 Y1 X2 Y2")
                a_, b_ = Image.open(m2).convert("RGB"), Image.open(marked).convert("RGB")
                pair = Image.new("RGB", (a_.width + b_.width + 40, max(a_.height, b_.height)), (28, 30, 34))
                pair.paste(a_, (0, 0)); pair.paste(b_, (a_.width + 40, 0))
                marked = marked[:-4] + "_pair.png"; pair.save(marked)
                body["with_shot"] = os.path.basename(prev[0])
            if missing:
                print("not in this screen's page source:", missing, "(use --box with coordinates instead)")
            if not marked:
                sys.exit("nothing marked, note NOT recorded: give --on with a label from the element list, or --box X1 Y1 X2 Y2 in points")
            body["marked_png"] = marked; body["marked_shot"] = os.path.basename(png)
            print("marked:", marked)
        print(call(port, "/note", body))
    elif cmd == "mark":
        print(json.dumps(call(port, "/mark", {})))
    elif cmd == "quit":
        last = open(LAST.format(port)).read().strip() if os.path.exists(LAST.format(port)) else ""
        run = os.path.dirname(os.path.dirname(last)) if last else ""
        if run and "--force" not in rest and os.path.exists(os.path.join(run, "session.json")):
            items = json.load(open(os.path.join(run, "session.json"))).get("items") or []
            done = {json.loads(l).get("item") for l in open(os.path.join(run, "log.jsonl")) if '"kind": "note"' in l and
                    json.loads(l).get("status") in ("pass", "fail", "blocked")}
            left = [x for x in items if x not in done]
            if left:
                sys.exit(f"not done: no pass/fail/blocked note yet for {', '.join(left)}. Finish them (or note them blocked with the reason); "
                         "`quit --force` only if the session is dying")
        print(json.dumps(call(port, "/quit", {})))
    else:
        sys.exit(f"unknown command {cmd}")


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("serve"); ap.add_argument("--app", required=True); ap.add_argument("--port", type=int, required=True)
        ap.add_argument("--out", required=True); ap.add_argument("--name", default="client-qa")
        ap.add_argument("--build", default="client-qa"); ap.add_argument("--device", default="iPhone 18 Pro Max")
        ap.add_argument("--os", default="27"); ap.add_argument("--queue-max", type=float, default=3600)
        ap.add_argument("--language", default="", help="device language, e.g. es or ko"); ap.add_argument("--locale", default="", help="device region, e.g. es_ES or ko_KR")
        ap.add_argument("--app-lang", default="", help="launch the app as if the phone were in this language, e.g. es-ES, ko-KR"); ap.add_argument("--app-locale", default="", help="... and this region, e.g. es_ES, es_MX, ko_KR")
        ap.add_argument("--items", default="", help="comma-separated checklist ids this session must cover before quit")
        ap.add_argument("--network", default="", help="LambdaTest networkProfile for slow mobile data, e.g. 4g-lte-poor, 3g-umts-good (VPN is not possible)")
        serve(ap.parse_args())
    else:
        cli(sys.argv[1:])


if __name__ == "__main__":
    main()
