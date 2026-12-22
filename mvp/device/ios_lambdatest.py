"""iPhone backend on LambdaTest real devices (Appium/XCUITest), plus an agent loop that runs one test goal end to end
and returns the steps, findings and LambdaTest's session video.

    python -m mvp.device.ios_lambdatest upload  path/to/app.ipa              -> prints lt://APP...
    python -m mvp.device.ios_lambdatest run --app lt://APP... --goal-file goal.md --out runs/<name> [--device "iPhone 15"]

Credentials come from env (LT_USERNAME / LT_ACCESS_KEY, or the file in LT_ENV, default /root/.usersim/lambdatest.env);
nothing is logged or written to the output folder. The agent is Gemini on Vertex (GOOGLE_CLOUD_PROJECT).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import time
from typing import Any

import requests

from mvp.device.ios_browserstack import IOSDevice

HUB = "https://mobile-hub.lambdatest.com/wd/hub"
UPLOAD = "https://manual-api.lambdatest.com/app/upload/realDevice"
SESSIONS = "https://mobile-api.lambdatest.com/mobile-automation/api/v1/sessions"
MEDIA = "https://api.lambdatest.com/mfs/v1.0/media/upload"
TTS = "https://texttospeech.googleapis.com/v1/text:synthesize"


def creds() -> tuple[str, str]:
    if not os.environ.get("LT_ACCESS_KEY"):
        path = os.environ.get("LT_ENV", "/root/.usersim/lambdatest.env")
        for line in open(path):
            if "=" in line:
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k, v)
    return os.environ["LT_USERNAME"], os.environ["LT_ACCESS_KEY"]


def speech_wav(text: str, language: str = "en-US", voice: str = "") -> bytes:
    """Text to a 16 kHz mono WAV (Google Cloud Text-to-Speech, the VM's own credentials), with half a second of silence
    in front so the app's recorder is listening before the first word."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession
    cred, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    body = {"input": {"text": text}, "voice": {"languageCode": language, **({"name": voice} if voice else {})},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 16000}}
    r = AuthorizedSession(cred).post(TTS, json=body, timeout=60)
    r.raise_for_status()
    wav = base64.b64decode(r.json()["audioContent"])
    pcm = b"\0" * 16000 + wav[44:]   # 0.5 s of silence (16-bit samples), then the speech
    import struct
    head = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) \
        + b"data" + struct.pack("<I", len(pcm))
    return head + pcm


def upload_audio(wav: bytes, name: str = "qa-voice.wav") -> str:
    """Put an audio file on LambdaTest's media store; returns its lt://MEDIA... url for audio injection."""
    r = requests.post(MEDIA, auth=creds(), files={"media_file": (name, wav, "audio/wav")},
                      data={"type": "audio", "custom_id": name.rsplit(".", 1)[0]}, timeout=120)
    r.raise_for_status()
    return r.json()["media_url"]


def upload(ipa: str, name: str | None = None) -> str:
    with open(ipa, "rb") as f:
        r = requests.post(UPLOAD, auth=creds(), files={"appFile": f},
                          data={"name": name or os.path.basename(ipa)}, timeout=900)
    r.raise_for_status()
    return r.json()["app_url"]


class LTDevice(IOSDevice):
    def __init__(self, app: str, device: str = "iPhone 15", os_version: str = "17", name: str = "usersim-qa",
                 build: str = "usersim-qa", network: str = "", language: str = "", locale: str = "",
                 audio: bool = True):
        from appium import webdriver
        from appium.options.ios import XCUITestOptions
        user, key = creds()
        opts = XCUITestOptions()
        opts.platform_name = "ios"
        lt_opts = {
            "username": user, "accessKey": key, "w3c": True, "isRealMobile": True,
            "deviceName": device, "platformVersion": os_version, "platformName": "ios", "app": app,
            "build": build, "name": name, "video": True, "visual": True, "devicelog": True, "network": True,
            "autoAcceptAlerts": False, "idleTimeout": 600, **({"networkProfile": network} if network else {})}
        # audio injection: lets the "say" action play speech into the phone's microphone (voice features). It must go
        # in lt:options: a bare capability is renamed "appium:enableAudioInjection" by the client and LambdaTest ignores it
        self.audio = audio
        if audio:
            lt_opts["enableAudioInjection"] = True
        opts.set_capability("lt:options", lt_opts)
        opts.set_capability("appium:newCommandTimeout", 600)
        # never wait for the app to go idle: a spinner or animation otherwise stalls every command for minutes
        opts.set_capability("appium:waitForIdleTimeout", 0)
        if language:   # device language and region for the whole session, e.g. es + es_ES, ko + ko_KR (a fresh install sees them)
            opts.set_capability("appium:language", language)
        if locale:
            opts.set_capability("appium:locale", locale)
        opts.set_capability("appium:waitForQuiescence", False)
        try:
            self.d = webdriver.Remote(HUB, options=opts)
        except Exception as e:  # noqa: BLE001
            if not audio or "audio injection" not in str(e).lower():
                raise
            # "Audio injection is not enabled for this organization": the LambdaTest account does not include it (a
            # Real Device Plus feature). Start the phone without it; "say" then explains.
            lt_opts.pop("enableAudioInjection", None)
            opts.set_capability("lt:options", lt_opts)
            self.audio = False
            self.d = webdriver.Remote(HUB, options=opts)
        self.size = self.d.get_window_size()
        self.session_id = self.d.session_id

    def say(self, a: dict[str, Any]) -> str:
        """Speak text into the microphone: make the speech, inject it, optionally tap the mic button at x,y, then play
        it and wait until it has finished."""
        if not self.audio:
            return ("error: this phone cannot hear speech: audio injection is not enabled on the LambdaTest account. "
                    "Report voice checks as blocked (no microphone input on the device cloud).")
        wav = speech_wav(a["text"], a.get("language") or "en-US", a.get("voice") or "")
        url = upload_audio(wav)
        self.d.execute_script(f"lambda-audio-injection={url}")
        if a.get("x") is not None and a.get("y") is not None:
            super().act({"action": "tap", "x": a["x"], "y": a["y"]})
            time.sleep(float(a.get("lead", 1.0)))
        self.d.execute_script("lambda-audio-start")
        secs = (len(wav) - 44) / 32000
        time.sleep(secs + float(a.get("tail", 1.0)))
        return f"ok: spoke {secs:.1f} s"

    def act(self, a: dict[str, Any]) -> str:
        if a.get("action") in ("say", "speak"):
            return self.say(a)
        if a.get("action") == "type_into":
            # field: "password" -> the secure field; otherwise a label / placeholder / value to match. Clears first.
            f = (a.get("field") or "").strip()
            if f.lower() in ("password", "secure"):
                el = self.d.find_element("-ios class chain", "**/XCUIElementTypeSecureTextField")
            else:
                q = f.replace('"', "")
                el = self.d.find_element("-ios predicate string",
                                         f'(type == "XCUIElementTypeTextField" OR type == "XCUIElementTypeSecureTextField") '
                                         f'AND (label CONTAINS[c] "{q}" OR placeholderValue CONTAINS[c] "{q}" '
                                         f'OR value CONTAINS[c] "{q}" OR name CONTAINS[c] "{q}")')
            el.click()
            el.clear()
            el.send_keys(a.get("text", ""))
            return "ok"
        if a.get("action") in ("long_press", "hold"):
            # press and hold at a point (hidden menus, context menus); duration in seconds
            self.d.execute_script("mobile: touchAndHold", {"x": a["x"], "y": a["y"],
                                                            "duration": a.get("duration", 1.5)})
            return "ok"
        if a.get("action") == "multi_tap":
            # n quick taps then optionally a hold on the last one, sent as ONE W3C action sequence so the timing is
            # exact on the device (separate commands arrive ~0.5 s apart over the cloud, too slow for tap gestures)
            x, y, n = int(a["x"]), int(a["y"]), int(a.get("n", 3))
            gap, down, hold = float(a.get("gap", 0.08)), float(a.get("down", 0.06)), float(a.get("hold", 0))
            seq = [{"type": "pointerMove", "duration": 0, "x": x, "y": y}]
            for i in range(n):
                seq += [{"type": "pointerDown", "button": 0}, {"type": "pause", "duration": int(down * 1000)},
                        {"type": "pointerUp", "button": 0}, {"type": "pause", "duration": int(gap * 1000)}]
            if hold:
                seq += [{"type": "pointerDown", "button": 0}, {"type": "pause", "duration": int(hold * 1000)},
                        {"type": "pointerUp", "button": 0}]
            self.d.execute("actions", {"actions": [{"type": "pointer", "id": "finger1",
                                                    "parameters": {"pointerType": "touch"}, "actions": seq}]})
            return "ok"
        if a.get("action") == "drag":
            # finger down at x1,y1, rest, move to x2,y2 (sliders, reorder handles)
            self.d.execute_script("mobile: dragFromToForDuration",
                                  {"fromX": a["x1"], "fromY": a["y1"], "toX": a["x2"], "toY": a["y2"],
                                   "duration": a.get("duration", 0.8)})
            return "ok"
        if a.get("action") in ("swipe", "scroll"):
            # a real finger drag with known start and end points (so the video can draw it). direction "up" scrolls
            # the content up: the finger moves from low to high on the screen.
            w, h = self.size["width"], self.size["height"]
            d = a.get("direction", "up")
            x = a.get("x", w / 2); y = a.get("y", h / 2)
            dist = a.get("distance", 0.45)
            dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[d]
            x1, y1 = x - dx * w * dist / 2, y - dy * h * dist / 2
            x2, y2 = x + dx * w * dist / 2, y + dy * h * dist / 2
            self.d.execute_script("mobile: dragFromToForDuration", {"fromX": x1, "fromY": y1, "toX": x2, "toY": y2,
                                                                     "duration": a.get("duration", 0.25)})
            a.update(x1=round(x1), y1=round(y1), x2=round(x2), y2=round(y2))
            return "ok"
        return super().act(a)


def fill_secrets(act: dict[str, Any]) -> dict[str, Any]:
    """The agent writes {{EMAIL}} / {{PASSWORD}}; the real values come from QA_LOGIN_EMAIL / QA_LOGIN_PASSWORD (env or the
    file in QA_LOGIN_ENV) and never enter the prompt, the steps file or the log."""
    text = act.get("text")
    if not text or "{{" not in text:
        return act
    if not os.environ.get("QA_LOGIN_PASSWORD") and os.environ.get("QA_LOGIN_ENV"):
        for line in open(os.environ["QA_LOGIN_ENV"]):
            if "=" in line:
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k, v)
    text = text.replace("{{EMAIL}}", os.environ.get("QA_LOGIN_EMAIL", "")).replace(
        "{{PASSWORD}}", os.environ.get("QA_LOGIN_PASSWORD", ""))
    return {**act, "text": text}


def session_info(session_id: str) -> dict[str, Any]:
    r = requests.get(f"{SESSIONS}/{session_id}", auth=creds(), timeout=60)
    return r.json() if r.ok else {"http": r.status_code}


AGENT_PROMPT = """You are a careful QA tester using a real iPhone app. Your goal and checklist:

{goal}

You see the current screenshot and a list of visible elements (type, label, centre x,y in points; screen {w}x{h}).
History of your last actions:
{history}

Reply with JSON only:
{{"thought": "what you see and why the next action", "action": {{"action": "tap"|"tap_label"|"type_into"|"swipe"|"wait"|"done", "field": str,
  "x": int, "y": int, "label": str, "text": str, "direction": "up"|"down"|"left"|"right", "s": float}},
 "finding": null | {{"severity": "bug"|"confusing"|"ok", "checklist_item": str, "what_happened": str, "expected": str}}}}
To fill a text field use {{"action": "type_into", "field": "<its label or placeholder, or password>", "text": "..."}}; it
taps, clears and types into that exact field. For logging in type {{{{EMAIL}}}} or {{{{PASSWORD}}}} literally; the real
values are filled in for you.
Use "done" when every checklist item has been tried or you are blocked; say why in the thought. Report a finding whenever
something looks off, confusing or broken, and an "ok" finding when a checklist item works."""


def run(a) -> None:
    from google import genai
    from google.genai import types
    goal = open(a.goal_file).read()
    os.makedirs(f"{a.out}/shots", exist_ok=True)
    client = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"],
                          location=os.environ.get("VERTEX_LOCATION", "us-central1"))
    t0 = time.time()
    dev = LTDevice(a.app, a.device, a.os_version, name=a.name, build=a.build)
    steps, findings, history = [], [], []
    try:
        for i in range(a.max_steps):
            obs = dev.observe()
            open(f"{a.out}/shots/{i:03d}.png", "wb").write(obs["screenshot_png"])
            prompt = AGENT_PROMPT.format(goal=goal, w=obs["size"]["width"], h=obs["size"]["height"],
                                         history="\n".join(history[-12:]) or "(none)")
            prompt += "\nElements:\n" + json.dumps(obs["elements"])
            resp = client.models.generate_content(
                model=a.model, contents=[types.Part.from_bytes(data=obs["screenshot_png"], mime_type="image/png"), prompt],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2))
            try:
                dec = json.loads(resp.text)
            except Exception:
                dec = {"thought": "unparseable reply", "action": {"action": "wait", "s": 1}}
            act = dec.get("action") or {"action": "wait", "s": 1}
            if dec.get("finding"):
                findings.append({**dec["finding"], "step": i, "shot": f"shots/{i:03d}.png"})
            rec = {"step": i, "t": round(time.time() - t0, 1), "thought": dec.get("thought"), "action": act}
            if act.get("action") == "done":
                steps.append(rec)
                break
            try:
                dev.act(fill_secrets(act))
                rec["result"] = "ok"
            except Exception as e:  # noqa: BLE001
                rec["result"] = f"error: {type(e).__name__}"
            steps.append(rec)
            history.append(f"{i}: {act} -> {rec['result']}")
            time.sleep(a.settle)
    finally:
        sid = dev.session_id
        dev.quit()
    time.sleep(10)
    info = session_info(sid)
    data = info.get("data") or {}
    report = {"app": a.app, "device": a.device, "os": a.os_version, "session_id": sid, "seconds": round(time.time() - t0),
              "steps": len(steps), "findings": findings,
              "video_url": data.get("video_url"), "session_url": data.get("public_url") or data.get("dashboard_url")}
    json.dump(steps, open(f"{a.out}/steps.json", "w"), indent=1)
    json.dump(report, open(f"{a.out}/report.json", "w"), indent=1)
    print(json.dumps({k: report[k] for k in ("session_id", "seconds", "steps", "video_url")}))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("upload"); u.add_argument("ipa"); u.add_argument("--name")
    r = sub.add_parser("run")
    r.add_argument("--app", required=True); r.add_argument("--goal-file", required=True); r.add_argument("--out", required=True)
    r.add_argument("--device", default="iPhone 15"); r.add_argument("--os-version", default="17")
    r.add_argument("--name", default="usersim-qa"); r.add_argument("--build", default="usersim-qa")
    r.add_argument("--model", default="gemini-2.5-flash"); r.add_argument("--max-steps", type=int, default=60)
    r.add_argument("--settle", type=float, default=1.0)
    a = ap.parse_args()
    if a.cmd == "upload":
        print(upload(a.ipa, a.name))
    else:
        run(a)


if __name__ == "__main__":
    main()
