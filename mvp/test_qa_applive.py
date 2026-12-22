"""QA phones fall back from LambdaTest automation (not on our plan) to App Live, and say so plainly when they cannot."""
import time
from unittest import mock

from mvp import qa_portal as q
from mvp.device import ios_applive


def _reset():
    q._BACKEND.update(name="appium", until=0.0)


def test_plan_403_switches_to_applive():
    _reset()
    deny = Exception("Real Mobile Automation not allowed on your current plan. Please upgrade or contact support")
    fake = mock.Mock(backend="applive")
    with mock.patch("mvp.device.ios_lambdatest.LTDevice", side_effect=deny) as lt, \
            mock.patch.object(ios_applive, "ALDevice", return_value=fake) as al:
        dev, err = q._open_phone("lt://APP1", {"build": "4334", "shared": True}, "iPhone 16", "18", "t", "b", "", time.time())
    assert dev is fake and err == "" and lt.call_count == 1 and al.call_count == 1
    assert q.phone_backend() == "applive"
    _reset()


def test_private_build_is_explained_not_waited_for():
    q._BACKEND.update(name="applive", until=time.time() + 60)
    t0 = time.time()
    with mock.patch.object(ios_applive, "ALDevice") as al:
        dev, err = q._open_phone("lt://APP2", {"build": "4404", "shared": False}, "iPhone 16", "18", "t", "b", "", t0)
    assert dev is None and "private" in err and "qa_import_build" in err and al.call_count == 0
    assert time.time() - t0 < 2
    _reset()


def test_other_errors_return_at_once():
    _reset()
    with mock.patch("mvp.device.ios_lambdatest.LTDevice", side_effect=Exception("app not found")):
        t0 = time.time()
        dev, err = q._open_phone("lt://APP3", {}, "iPhone 16", "18", "t", "b", "", t0)
    assert dev is None and "app not found" in err and time.time() - t0 < 2


def test_applive_swipe_maps_screen_to_page():
    d = ios_applive.ALDevice.__new__(ios_applive.ALDevice)
    d.size = {"width": 380, "height": 824}
    d.pg = mock.Mock()
    d.pg.locator.return_value.bounding_box.return_value = {"x": 286, "y": 96, "width": 345, "height": 748}
    assert d._page_xy(190, 412) == (286 + 172.5, 96 + 374.0)


def test_applive_drag_and_swipe_geometry():
    from mvp.device import ios_applive as al
    d = al.ALDevice.__new__(al.ALDevice)
    d.size = {"width": 380, "height": 824}
    calls = []
    d._alive = lambda: None
    d._drag = lambda *a: calls.append(a)
    assert d._act({"action": "drag", "x1": 330, "y1": 345, "x2": 190, "y2": 345}) == "ok"
    assert calls[-1] == (330.0, 345.0, 190.0, 345.0, 800, 250)
    d._act({"action": "swipe", "direction": "up", "y": 400, "distance": 0.2})
    x1, y1, x2, y2, ms = calls[-1]
    assert (x1, x2) == (190, 190) and y1 > y2 and round(y1 - y2) == round(824 * 0.2) and ms == 350
