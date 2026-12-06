"""One emailed sign-in per site per study (study 5dbe7b5f, kamari.amplify.app, Dec 6).

The site's only sign-in is "Enter your email and we'll send you a link". An old saved state for the domain made the
gate 'ready' at once, all 36 cells started together, none was signed in, and every one asked the site for a link to the
study's one shared address: each request voided the last link, then the site rate-limited them all. One cell had
started inside a stranger's account ("Mateo") from that old state. No browser, no network."""

from __future__ import annotations

import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from mvp.sim_mcp import report as R
from mvp.sim_mcp import sessions as S
from mvp.sim_mcp import signup_gate as G
from mvp.sim_mcp import site_states as SS

SITE = "https://kamari.amplify.app/"
TASKS = [{"prompt": "Sign up for an account (or sign in with the emailed link) and get to the main dashboard"},
         {"prompt": "Set up a digital stamp card: buy 9 coffees, get the 10th free"},
         {"prompt": "Find out what it costs for a single venue and what is included"},
         {"prompt": "Find how a guest adds the loyalty card to Apple Wallet or Google Wallet"},
         {"prompt": "Find how staff record a visit or add a stamp for a guest at the counter"},
         {"prompt": "Send an offer to guests who haven't visited in the last 30 days"}]
PERSONAS = [{"name": f"P{i}", "bio": f"persona {i} who owns a cafe"} for i in range(1, 7)]
OURS = "u.s.er.simsignups+kamari9f5366@gmail.com"
FUTURE = time.time() + 86400


def _study():
    with mock.patch.object(S, "resolves_non_public", return_value=False), mock.patch.object(S, "probe_reachable"):
        return S.create_matrix_study(product_url=SITE, competitors=["https://thanx.com", "https://punchh.com"],
                                     personas=PERSONAS, tasks=TASKS, owner="tok:abc")


def _kamari_state():
    return {"cookies": [{"name": "sid", "value": "x", "domain": "kamari.amplify.app", "path": "/", "expires": FUTURE},
                        {"name": "SID", "value": "g", "domain": ".google.com", "path": "/", "expires": FUTURE},
                        {"name": "LSID", "value": "g", "domain": "accounts.google.com", "path": "/", "expires": FUTURE}],
            "origins": [{"origin": "https://kamari.amplify.app", "localStorage": [{"name": "t", "value": "1"}]},
                        {"origin": "https://mail.google.com", "localStorage": [{"name": "g", "value": "1"}]}]}


class GateBase(unittest.TestCase):
    def setUp(self):
        G.GATES.clear()
        self.saved: dict[str, dict] = {}
        for p in (mock.patch.object(G, "active", return_value=True),
                  mock.patch("mvp.sim_mcp.site_states.load", lambda d: self.saved.get(d)),
                  mock.patch.object(S, "_check_capacity")):
            p.start()
            self.addCleanup(p.stop)
        self.study = _study()
        from mvp.study import STUDIES

        STUDIES[self.study.id] = self.study
        self.addCleanup(STUDIES.pop, self.study.id, None)
        self.domain = G._domain(SITE)

    def target(self, task=None, persona=None):
        return [r["agent_id"] for r in self.study.live_sessions.values() if r["site_url"] == SITE
                and (task is None or r["task_prompt"] == TASKS[task]["prompt"])
                and (persona is None or r["persona_id"] == f"p{persona}")]

    def row(self, cid):
        return self.study.live_sessions[cid]

    def start(self, cid):
        try:
            S._cell_session(self.study.id, cid, "client", "tok:abc")
        except S.SessionError as exc:
            if str(exc).startswith("busy"):
                return "held"
            raise
        self.row(cid)["status"] = "running"
        return "run"

    def end(self, cid, signed_in):
        row = self.row(cid)
        row["status"] = "complete"
        if signed_in:
            row["saved_account_written"] = {"domain": self.domain}
        return G.cell_ended(self.study, row, signed_in_saved=signed_in)

    def g(self):
        return G.GATES[(self.study.id, self.domain)]


class OldStateIsCheckedFirst(GateBase):
    def test_kamari_replay_old_state_signed_out_then_one_magic_link_signin(self):
        """The study as it should have gone: an old state exists; one cell opens it and finds the email sign-in form;
        that cell (a signup-task cell) signs in by magic link while every other cell waits; then all start from it."""
        self.saved[self.domain] = {"domain": self.domain, "address": OURS}
        cells = self.target()
        first = self.target(task=0, persona=1)[0]
        self.assertEqual(self.start(first), "run")
        self.assertEqual(self.g()["status"], "checking")
        self.assertEqual([self.start(c) for c in cells if c != first], ["held"] * 35)  # nobody else runs yet
        # its open check: the app root shows "Enter your email and we'll send you a link"
        self.assertEqual(G.state_checked(self.study, self.row(first), signed_in=False, dead=True), "signup")
        self.assertEqual((self.g()["status"], self.g()["signup_cell"]), ("signing_up", first))
        self.assertNotIn("post_signup_only", self.row(first))  # it really signs in: judged on the signup
        self.assertEqual(G.mail_turn(self.study, self.row(first)), "")  # it holds the site's one emailed sign-in
        self.assertEqual([self.start(c) for c in cells if c != first], ["held"] * 35)
        self.end(first, signed_in=True)  # opened its link, landed on the dashboard, state saved
        self.assertTrue(G.ready_state(self.study, SITE))
        others = [c for c in cells if c != first]
        self.assertEqual([self.start(c) for c in others], ["run"] * 35)
        self.assertTrue(all(self.row(c)["gate"] == "signed_in" for c in others))
        self.assertEqual(sum(1 for c in cells if self.row(c).get("gate") == "signup"), 1)  # one link request in all
        self.assertEqual(sum(1 for c in others if self.row(c).get("post_signup_only")), 5)

    def test_old_state_that_signs_in_lets_everyone_in(self):
        self.saved[self.domain] = {"domain": self.domain, "address": OURS}
        checker = self.target(task=2, persona=3)[0]
        self.assertEqual(self.start(checker), "run")
        self.assertEqual(self.start(self.target(task=1, persona=1)[0]), "held")
        G.state_checked(self.study, self.row(checker), signed_in=True)
        self.assertEqual(self.start(self.target(task=1, persona=1)[0]), "run")
        self.assertEqual(self.row(checker)["gate"], "signed_in")

    def test_checker_that_ends_without_a_check_hands_the_check_on(self):
        self.saved[self.domain] = {"domain": self.domain, "address": OURS}
        checker, nxt = self.target(task=1, persona=1)[0], self.target(task=1, persona=2)[0]
        self.assertEqual(self.start(checker), "run")
        self.assertEqual(self.start(nxt), "held")
        self.end(checker, signed_in=False)
        self.assertEqual(self.start(nxt), "run")
        self.assertEqual(self.g()["checker"], nxt)

    def test_slow_app_shell_on_a_confirmed_state_does_not_hold_everyone(self):
        signup = self.target(task=0, persona=1)[0]
        self.start(signup)
        self.end(signup, signed_in=True)
        a = self.target(task=1, persona=1)[0]
        self.start(a)
        self.assertEqual(G.state_checked(self.study, self.row(a), signed_in=False), "signed_in")  # no account menu yet
        self.assertEqual(self.g()["status"], "ready")
        self.assertEqual(G.state_checked(self.study, self.row(a), signed_in=False, dead=True), "signup")  # login page
        self.assertEqual(self.start(self.target(task=1, persona=2)[0]), "held")


class OneEmailedSignInAtATime(GateBase):
    def test_second_running_cell_waits_for_the_first(self):
        signup = self.target(task=0, persona=1)[0]
        self.start(signup)
        self.end(signup, signed_in=True)
        a, b = self.target(task=1, persona=1)[0], self.target(task=2, persona=1)[0]
        self.start(a)
        self.start(b)
        # both lost their sessions mid-run and want to sign in again by email
        self.assertEqual(G.mail_turn(self.study, self.row(a)), "")
        self.assertEqual(G.mail_turn(self.study, self.row(b)), a)
        self.end(a, signed_in=False)
        self.assertEqual(G.mail_turn(self.study, self.row(b)), "")

    def test_signup_cell_holds_the_turn(self):
        signup = self.target(task=0, persona=2)[0]
        self.start(signup)
        self.assertEqual(G.mail_turn(self.study, self.row(signup)), "")
        stray = self.target(task=3, persona=4)[0]
        self.row(stray).update(status="running", gate="signed_in")  # admitted earlier, now signed out
        self.assertEqual(G.mail_turn(self.study, self.row(stray)), signup)


class IdentityToolTests(GateBase):
    def _sim(self, cid):
        sim = S.SimSession(id=cid.replace("_", "")[:32].ljust(32, "0"), study=self.study, product_url=SITE, task="t",
                           persona="p", cell_id=cid)
        sim.slot = SimpleNamespace(backend="seed_vm")
        return sim

    def test_busy_reply_while_another_cell_signs_in_then_moved_onto_its_state(self):
        from mvp.sim_mcp import server as srv

        signup = self.target(task=0, persona=1)[0]
        self.start(signup)
        waiting = self.target(task=4, persona=2)[0]
        self.row(waiting).update(status="running", gate="signed_in")
        sim = self._sim(waiting)
        out = json.loads(asyncio.run(srv._study_signin_turn(sim)))
        self.assertTrue(out["error"].startswith("busy"))
        self.assertIn("voids the link", out["next"])
        self.end(signup, signed_in=True)

        async def adopt(s):
            s.row["saved_account"] = {"signed_in": True, "start_url": SITE}
            return True

        with mock.patch.object(S, "adopt_site_state", side_effect=adopt) as ad, mock.patch.object(S, "_check_open"):
            out = json.loads(asyncio.run(srv._study_signin_turn(sim)))
        ad.assert_called_once()
        self.assertTrue(out["signed_in"])
        self.assertIn("Do not sign up", out["next"])

    def test_the_signup_cell_is_never_turned_away(self):
        from mvp.sim_mcp import server as srv

        signup = self.target(task=0, persona=1)[0]
        self.start(signup)
        self.assertIsNone(asyncio.run(srv._study_signin_turn(self._sim(signup))))


class FakeLocator:
    def __init__(self, n):
        self.n = n

    async def count(self):
        return self.n


class FakePage:
    def __init__(self, url, signals, pw=0):
        self.url, self.signals, self.pw, self.gone_to = url, signals, pw, []

    def locator(self, sel):
        return FakeLocator(self.pw)

    async def evaluate(self, js):
        return self.signals if "querySelector" in js else None

    async def goto(self, url, **kw):
        self.gone_to.append(url)
        self.url = url


class OpenCheckTests(GateBase):
    def _sim(self, cid, page):
        ctx = SimpleNamespace(clear_cookies=mock.AsyncMock())
        sim = S.SimSession(id="c" * 32, study=self.study, product_url=SITE, task="t", persona="p", cell_id=cid)
        sim.page, sim.context, sim.saved_state = page, ctx, {"cookies": []}
        self.row(cid)["saved_account"] = {"domain": self.domain}
        return sim

    def _check(self, sim):
        with mock.patch("asyncio.sleep", mock.AsyncMock()), mock.patch.object(S, "_settle", mock.AsyncMock()), \
                mock.patch.object(SS, "mark_dead") as dead:
            asyncio.run(S._check_saved_session(sim))
        return dead

    def test_email_link_signin_form_is_a_dead_state_and_makes_this_cell_the_signin(self):
        self.saved[self.domain] = {"domain": self.domain, "address": OURS}
        cid = self.target(task=1, persona=1)[0]
        self.assertEqual(self.start(cid), "run")
        page = FakePage(SITE, {"account": False, "logout": False, "signin_form": True})
        sim = self._sim(cid, page)
        dead = self._check(sim)
        dead.assert_called_once()
        info = self.row(cid)["saved_account"]
        self.assertTrue(info["dead"])
        self.assertFalse(S.saved_session_active(sim))
        self.assertEqual((self.g()["status"], self.g()["signup_cell"], self.row(cid)["gate"]), ("signing_up", cid, "signup"))

    def test_account_menu_confirms_the_state(self):
        self.saved[self.domain] = {"domain": self.domain, "address": OURS}
        cid = self.target(task=1, persona=1)[0]
        self.start(cid)
        sim = self._sim(cid, FakePage(SITE + "repairs", {"account": True, "logout": True, "signin_form": False}))
        self._check(sim).assert_not_called()
        self.assertTrue(S.saved_session_active(sim))
        self.assertEqual(self.g()["status"], "ready")


class SavedStateOwnershipTests(unittest.TestCase):
    """The "Mateo" case: a state is only used when a UserSim signup alias created the account."""

    def setUp(self):
        SS._CACHE.clear()
        self.store = {}
        for p in (mock.patch("mvp.gcs_store.gcs_download_json", lambda u: self.store.get(u)),
                  mock.patch("mvp.gcs_store.gcs_upload_json", lambda u, d: self.store.__setitem__(u, d)),
                  mock.patch.dict("os.environ", {"MVP_SEED_STATES_PREFIX": "gs://b/seed_states"})):
            p.start()
            self.addCleanup(p.stop)

    def put(self, address):
        SS._CACHE.clear()
        self.store["gs://b/seed_states/amplify.app.json"] = {"domain": "amplify.app", "storage_state": _kamari_state(),
                                                             "address": address, "seed": "seed-1"}

    def test_only_our_signup_aliases_are_loaded(self):
        self.put(OURS)
        self.assertIsNotNone(SS.load("amplify.app"))
        for addr in ("", None, "mateo@example.com", "usersimsignups@example.com", "someone+kamari@gmail.com"):
            self.put(addr)
            self.assertIsNone(SS.load("amplify.app"), addr)

    def test_save_refuses_foreign_accounts_and_drops_google_cookies(self):
        self.assertFalse(SS.save("amplify.app", _kamari_state(), seed="seed-1", address="mateo@example.com"))
        self.assertFalse(SS.save("amplify.app", _kamari_state(), seed="seed-1", address=""))
        self.assertEqual(self.store, {})
        self.assertTrue(SS.save("amplify.app", _kamari_state(), seed="seed-1", address=OURS, app_url=SITE))
        st = self.store["gs://b/seed_states/amplify.app.json"]["storage_state"]
        self.assertEqual([c["domain"] for c in st["cookies"]], ["kamari.amplify.app"])
        self.assertEqual([o["origin"] for o in st["origins"]], ["https://kamari.amplify.app"])

    def test_signed_out_signals(self):
        self.assertTrue(SS.signed_out_signals({"account": False, "logout": False, "signin_form": True}))
        self.assertFalse(SS.signed_out_signals({"account": True, "logout": False, "signin_form": True}))
        self.assertFalse(SS.signed_out_signals({"account": False, "logout": False, "signin_form": False}))
        self.assertIn("signin_form", SS.SIGNED_IN_JS)


class SnapshotAtTheEndTests(unittest.TestCase):
    def test_magic_link_step_and_finalize_snapshot_the_browser(self):
        """The saved state must be the state after the emailed link was opened, not the one before it."""
        import inspect

        from mvp.sim_mcp import server as srv

        src = inspect.getsource(srv.usersim_open_verification_link)
        self.assertLess(src.index("open verification link from email"), src.index("save_seed_state"))
        fin = inspect.getsource(R.finalize)
        self.assertLess(fin.index("save_seed_state"), fin.index("await close(sim"))

    def test_saved_with_the_account_the_cell_used(self):
        row = {"login_email": OURS}
        sim = SimpleNamespace(slot=SimpleNamespace(backend="seed_vm", seed_label="seed-1"), saved_state=_kamari_state(),
                              row=row, product_url=SITE, study=SimpleNamespace(id="st"), inbox=None)
        with mock.patch.object(SS, "enabled", return_value=True), \
                mock.patch.object(SS, "save", return_value=True) as save:
            self.assertTrue(asyncio.run(R.save_signed_in_state(sim, {"signed_in_app_page": True})))
        self.assertEqual(save.call_args.kwargs["address"], OURS)


if __name__ == "__main__":
    unittest.main()
