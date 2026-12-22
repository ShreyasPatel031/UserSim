"""Real iPhone through LambdaTest App Live (the manual testing website), driven by a headless browser.

Our LambdaTest plan includes App Live but not Real Device automation (Appium answers 403 "Real Mobile Automation not
allowed on your current plan"), so the QA tools fall back to this: the same website a person uses, in Playwright, with
the same interface as LTDevice (observe / act / d / session_id / quit).

What differs from Appium:
- No element tree: observe() returns the phone's screen (the App Live video stream) and an empty element list. Coordinates
  are in screen units = pixels of the returned screenshot (the stream's own resolution), mapped onto the page for taps.
- The app must be visible to the App Live login (uploaded with visibility "team"; LambdaTest lists it as shared).
- One phone on the plan: when it is busy the website says so and start raises PhoneBusy.

The website login comes from Secret Manager (LT_WEB_LOGIN: email, then password, one per line) and the signed-in
browser state is kept in APPLIVE_STATE so later sessions skip the login form. Nothing is logged.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import glob
import io
import os
import queue
import re
import subprocess
import threading
import time
from typing import Any
from urllib.parse import quote

BASE = "https://applive.lambdatest.com"
LOGIN = "https://accounts.lambdatest.com/login"
STATE = os.environ.get("APPLIVE_STATE", "/root/.usersim/applive_state.json")
PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "project-amer-scs-sandbox")
VIDEO = "video[id^=remote-view]"


class PhoneBusy(RuntimeError):
    pass


def _web_login() -> tuple[str, str]:
    out = subprocess.check_output(["gcloud", "secrets", "versions", "access", "latest", "--secret=LT_WEB_LOGIN",
                                   f"--project={PROJECT}"], text=True, timeout=60).splitlines()
    return out[0].strip(), out[1].strip()


class _Driver:
    """Shim for the bits of an Appium driver the QA tools call directly (keep-alive, relaunch, back)."""

    def __init__(self, dev: "ALDevice"):
        self._dev = dev

    def get_window_size(self) -> dict[str, int]:
        return self._dev._run(self._dev._alive)

    def execute_script(self, script: str, args: dict[str, Any] | None = None) -> Any:
        if script == "mobile: launchApp":
            if (args or {}).get("arguments"):
                raise NotImplementedError("language relaunch is not available on App Live phones")
            return self._dev._run(self._dev._relaunch)
        if script == "mobile: terminateApp":
            return None  # relaunch below restarts the app
        raise NotImplementedError(script)

    def back(self) -> None:
        self._dev.act({"action": "back"})


class ALDevice:
    backend = "applive"
    audio = False

    def __init__(self, app: str, device: str = "iPhone 16", os_version: str = "18", name: str = "", build: str = "",
                 network: str = "", **_: Any):
        self.app_id = app.replace("lt://", "")
        self.device, self.os_version = device, os_version
        self.session_id = ""
        self.size: dict[str, int] = {}
        self.d = _Driver(self)
        self._q: queue.Queue = queue.Queue()
        self._closed = False
        threading.Thread(target=self._loop, daemon=True).start()
        try:
            self._run(self._start, timeout=600)
        except BaseException:
            try:  # never leave the plan's one phone held by a half-started session
                self._run(self._end, timeout=60)
            except Exception:  # noqa: BLE001
                pass
            self._stop_thread()
            raise

    # ---- one browser per phone, owned by one thread (Playwright's sync API is single-threaded) ----
    def _loop(self) -> None:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exes = sorted(glob.glob("/root/.cache/ms-playwright/chromium-*/chrome-linux64/chrome"))
            self._b = p.chromium.launch(**({"executable_path": exes[-1]} if exes else {}),
                                        args=["--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
            kw = {"storage_state": STATE} if os.path.exists(STATE) else {}
            self._ctx = self._b.new_context(viewport={"width": 1440, "height": 900}, permissions=["microphone"], **kw)
            self.pg = self._ctx.new_page()
            while True:
                item = self._q.get()
                if item is None:
                    break
                fn, args, fut = item
                if fut.set_running_or_notify_cancel():
                    try:
                        fut.set_result(fn(*args))
                    except BaseException as e:  # noqa: BLE001
                        fut.set_exception(e)
            try:
                self._b.close()
            except Exception:  # noqa: BLE001
                pass

    def _run(self, fn: Any, *args: Any, timeout: float = 120) -> Any:
        if self._closed:
            raise RuntimeError("the phone session has ended")
        fut: cf.Future = cf.Future()
        self._q.put((fn, args, fut))
        return fut.result(timeout=timeout)

    def _stop_thread(self) -> None:
        self._closed = True
        self._q.put(None)

    # ---- start ----
    def _signed_in(self) -> None:
        pg = self.pg
        pg.goto(f"{BASE}/app", wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_timeout(6000)
        if "accounts.lambdatest.com" in pg.url or "login" in pg.url:
            email, pw = _web_login()
            pg.goto(LOGIN, wait_until="domcontentloaded", timeout=90000)
            pg.wait_for_timeout(3000)
            pg.fill("input[type=email], input[name=email]", email)
            pg.fill("input[type=password]", pw)
            pg.keyboard.press("Enter")
            pg.wait_for_timeout(9000)
            pg.goto(f"{BASE}/app", wait_until="domcontentloaded", timeout=90000)
            pg.wait_for_timeout(6000)
            if "accounts.lambdatest.com" in pg.url:
                raise RuntimeError("App Live login failed (check the LT_WEB_LOGIN secret)")
            os.makedirs(os.path.dirname(STATE), exist_ok=True)
            self._ctx.storage_state(path=STATE)
            os.chmod(STATE, 0o600)
        if "currently occupied" in pg.inner_text("body"):
            raise PhoneBusy("the plan's one phone is in use by another test")

    def _start(self) -> None:
        self._signed_in()
        pg = self.pg
        pg.goto(f"{BASE}/live?os=ios&brand=iphone&device={quote(self.device)}&osVersion={quote(self.os_version)}"
                f"&appId={self.app_id}", wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_selector(VIDEO, timeout=300000)
        self._activate(deadline=time.time() + 120)
        self._settings()
        self._install()
        self._alive()

    def _menu(self, item: str = "") -> None:
        """Open App Controls (and click one of its items). The popover is empty for a moment after it opens."""
        pg = self.pg
        for _ in range(4):
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(500)
            pg.hover("#appcontrols")
            pg.wait_for_timeout(400)
            pg.click("#appcontrols")
            if not item:
                pg.wait_for_timeout(2000)
                return
            try:
                pg.wait_for_selector(f"text={item}", timeout=4000)
                pg.click(f"text={item}")
                return
            except Exception:  # noqa: BLE001
                if pg.locator("text=/Installing /").count():
                    raise RuntimeError("the app is still installing") from None
        raise RuntimeError(f"App Live menu item {item!r} did not appear")

    def _settings(self) -> None:
        """Idle timeout 15 minutes (default 5): the app install alone takes ~2.5 min, and agents pause to think."""
        pg = self.pg
        try:
            pg.keyboard.press("Escape")
            pg.click("#settings", timeout=8000)
            pg.wait_for_timeout(1200)
            pg.click("text=/^\\d+ minutes$/", timeout=4000)
            pg.wait_for_timeout(800)
            pg.click('[role=menuitemradio]:has-text("15 minutes")', timeout=4000)
            pg.wait_for_timeout(800)
        except Exception:  # noqa: BLE001
            pass
        pg.keyboard.press("Escape")

    def _install(self) -> None:
        """The live URL installs the app (App Controls shows 'Installing <name>' for ~2-3 min) and opens it. If no
        install is running, install the build from App Controls."""
        pg = self.pg
        self._menu()
        if not pg.locator("text=/Installing /").count():
            if not pg.locator("text=Install new app").count():
                self._menu()
            if pg.locator("text=Install new app").count() and not pg.locator("text=/Installing /").count():
                pg.click("text=Install new app")
                card = f'[data-testid="app-card-{self.app_id}"]'
                try:
                    pg.wait_for_selector(card, timeout=20000)
                except Exception:  # noqa: BLE001
                    raise RuntimeError("this build is not visible to the App Live login (uploaded as private): "
                                       "import it again, new imports are shared") from None
                pg.click(card)
                pg.wait_for_timeout(5000)
        b = pg.locator(VIDEO).bounding_box()
        deadline, i = time.time() + 480, 0
        while time.time() < deadline and pg.locator("text=/Installing /").count():
            i += 1
            pg.mouse.move(b["x"] + 20 + i % 5, b["y"] + b["height"] - 30)  # stay active while it installs
            pg.wait_for_timeout(5000)
        if pg.locator("text=/Installing /").count():
            raise RuntimeError("the app did not finish installing within 8 minutes")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(8000)

    def _activate(self, deadline: float) -> None:
        """The stream starts paused behind 'Click twice to begin testing'; wait until it has frames."""
        pg = self.pg
        while time.time() < deadline:
            if "Click twice to begin" in pg.inner_text("body"):
                b = pg.locator(VIDEO).bounding_box()
                for _ in range(2):
                    pg.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
                    pg.wait_for_timeout(1200)
            if self._dims()[0] > 0:
                return
            pg.wait_for_timeout(2000)
        raise RuntimeError("App Live phone stream did not start")

    def _dims(self) -> tuple[int, int]:
        v = self.pg.evaluate(f"() => {{const v = document.querySelector('{VIDEO}'); return v ? [v.videoWidth, v.videoHeight] : [0, 0]}}")
        return int(v[0]), int(v[1])

    def _alive(self) -> dict[str, int]:
        if "/live" not in self.pg.url or not self.pg.locator(VIDEO).count():
            raise RuntimeError("App Live session ended")
        if not self.session_id:
            m = re.search(r"testId=([A-Z0-9-]+)", self.pg.url)
            self.session_id = m.group(1) if m else ""
        w, h = self._dims()
        if not w:
            self._activate(deadline=time.time() + 30)
            w, h = self._dims()
        self.size = {"width": w, "height": h}
        return self.size

    # ---- observe ----
    def _shot(self) -> bytes:
        pg = self.pg
        data = pg.evaluate(f"""() => {{const v = document.querySelector('{VIDEO}');
            if (!v || !v.videoWidth) return '';
            const c = document.createElement('canvas'); c.width = v.videoWidth; c.height = v.videoHeight;
            c.getContext('2d').drawImage(v, 0, 0); try {{ return c.toDataURL('image/png'); }} catch (e) {{ return ''; }} }}""")
        if data:
            return base64.b64decode(data.split(",", 1)[1])
        from PIL import Image as PImage
        png = pg.locator(VIDEO).screenshot()
        im = PImage.open(io.BytesIO(png)).resize((self.size["width"], self.size["height"]))
        b = io.BytesIO()
        im.save(b, "PNG")
        return b.getvalue()

    def observe(self) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            self._alive()
            return {"screenshot_png": self._shot(), "elements": [], "size": dict(self.size)}
        return self._run(go)

    def elements(self, limit: int = 0) -> list[dict[str, Any]]:
        return []

    # ---- act ----
    def _page_xy(self, x: float, y: float) -> tuple[float, float]:
        b = self.pg.locator(VIDEO).bounding_box()
        w, h = self.size.get("width") or b["width"], self.size.get("height") or b["height"]
        return b["x"] + float(x) * b["width"] / w, b["y"] + float(y) * b["height"] / h

    def _press(self, x: float, y: float, hold_ms: int = 120) -> None:
        px, py = self._page_xy(x, y)
        self.pg.mouse.move(px, py)
        self.pg.mouse.down()
        self.pg.wait_for_timeout(hold_ms)
        self.pg.mouse.up()

    def _drag(self, x1: float, y1: float, x2: float, y2: float, ms: int = 350, hold_ms: int = 0) -> None:
        a, b = self._page_xy(x1, y1), self._page_xy(x2, y2)
        self.pg.mouse.move(*a)
        self.pg.mouse.down()
        if hold_ms:  # sliders and drag handles only grab after the finger rests a moment
            self.pg.wait_for_timeout(hold_ms)
        steps = max(12, ms // 30)
        for i in range(1, steps + 1):
            self.pg.mouse.move(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
            self.pg.wait_for_timeout(ms // steps)
        self.pg.mouse.up()

    def _relaunch(self) -> str:
        pg = self.pg
        self._menu("Relaunch app")
        pg.wait_for_timeout(10000)
        pg.keyboard.press("Escape")
        return "ok"

    def _act(self, a: dict[str, Any]) -> str:
        self._alive()
        w, h = self.size["width"], self.size["height"]
        k = a.get("action")
        if k == "tap":
            self._press(a["x"], a["y"])
        elif k == "long_press":
            self._press(a["x"], a["y"], int(float(a.get("duration", 1.5)) * 1000))
        elif k == "multi_tap":
            n = int(a.get("n", 3))
            for i in range(n):
                hold = int(float(a.get("hold", 0)) * 1000) if i == n - 1 and a.get("hold") else 80
                self._press(a["x"], a["y"], hold)
                self.pg.wait_for_timeout(90)
        elif k == "type":
            text = str(a.get("text", ""))
            parts = text.split("\n")
            for i, part in enumerate(parts):
                if part:
                    self.pg.keyboard.type(part, delay=60)
                if i < len(parts) - 1:
                    self.pg.keyboard.press("Enter")
        elif k in ("swipe", "scroll"):
            # same geometry as the Appium phones: centred on x,y (default mid-screen), distance as a share of the screen
            d = a.get("direction", "up")
            x, y = float(a.get("x", w / 2)), float(a.get("y", h / 2))
            dist = float(a.get("distance", 0.5))
            dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[d]
            x1, y1 = x - dx * w * dist / 2, y - dy * h * dist / 2
            x2, y2 = x + dx * w * dist / 2, y + dy * h * dist / 2
            self._drag(x1, y1, x2, y2, int(float(a.get("duration", 0.35)) * 1000))
        elif k == "drag":  # finger down at x1,y1, rest, move to x2,y2 (sliders, reorder handles)
            self._drag(float(a["x1"]), float(a["y1"]), float(a["x2"]), float(a["y2"]),
                       int(float(a.get("duration", 0.8)) * 1000), 250)
        elif k == "back":  # iOS: swipe in from the left edge
            self._drag(2, h / 2, w * .7, h / 2, 300)
        elif k in ("relaunch", "open_app"):
            if a.get("language"):
                return "error: language relaunch is not available on App Live phones (change the language inside the app if it has a setting)"
            return self._relaunch()
        elif k in ("say", "speak"):
            return ("error: voice input is not available on this phone yet (App Live media injection is not wired into the "
                    "tools). Report voice checks as blocked.")
        elif k == "home":
            self.pg.keyboard.press("Escape")
            self.pg.click("#home", timeout=8000)
            self.pg.wait_for_timeout(1500)
        elif k == "wait":
            self.pg.wait_for_timeout(int(float(a.get("s", 2)) * 1000))
        elif k == "tap_label":
            return "error: this phone has no element list (App Live): tap with x,y read off the screenshot"
        elif k == "type_into":
            return "error: type_into needs elements; tap the field with x,y, then use type"
        else:
            return f"error: unknown action {k}"
        return "ok"

    def act(self, a: dict[str, Any]) -> str:
        return self._run(self._act, a)

    # ---- end ----
    def _end(self) -> None:
        pg = self.pg
        try:
            pg.keyboard.press("Escape")
            pg.click("#endsession", timeout=8000)
            pg.wait_for_timeout(1500)
            for t in ("End Session", "Yes", "End"):
                try:
                    pg.click(f'button:has-text("{t}")', timeout=2500)
                    break
                except Exception:  # noqa: BLE001
                    pass
            pg.wait_for_timeout(5000)
        except Exception:  # noqa: BLE001
            pass

    def quit(self) -> None:
        if self._closed:
            return
        try:
            self._run(self._end, timeout=60)
        except Exception:  # noqa: BLE001
            pass
        self._stop_thread()
