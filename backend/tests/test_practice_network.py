"""Composed labs (`<engine>_labs_practice`): each fails untouched, every task is false, and only the reference fix passes."""

from django.test import SimpleTestCase

from apps.vmware_sim import netlab_cisco, netlab_labs, netlab_linux
from apps.vmware_sim import netlab_labs_practice as netp
from apps.vmware_sim import netlab_model as nm
from apps.vmware_sim import nmap_engine, nmap_labs
from apps.vmware_sim import nmap_labs_practice as nmapp
from apps.vmware_sim import wireshark_dfilter, wireshark_labs
from apps.vmware_sim import wireshark_labs_practice as wsp
from apps.vmware_sim import practice_combo as pc
from apps.vmware_sim import windows_engine, windows_labs
from apps.vmware_sim import windows_labs_practice as winp

FIX_NET = {slug: pc.reference(netp.POOL, keys) for slug, keys in netp.MAP.items()}
FIX_NMAP = {slug: pc.reference(nmapp.POOL, keys) for slug, keys in nmapp.MAP.items()}
FIX_WS = {slug: pc.reference(wsp.POOL, keys) for slug, keys in wsp.MAP.items()}
FIX_WIN = {slug: pc.reference(winp.POOL, keys) for slug, keys in winp.MAP.items()}


class WindowsPracticeTest(SimpleTestCase):
    def _run(self, slug, steps):
        sid = f"practice-{slug}"
        self.addCleanup(windows_engine.drop_session, sid)
        windows_engine.drop_session(sid)
        windows_engine.get_state(sid, slug)
        self.assertFalse(any(t["done"] for t in windows_engine.lab_task_results(sid, slug)), "a task passed untouched")
        for command in steps:
            res = windows_engine.apply_action(sid, "powershell", {"command": command})
            self.assertTrue(res.get("ok"), f"{command}: {res.get('stderr') or res.get('error')}")
        return windows_engine.validate_windows_lab(sid, slug)

    def test_every_lab_passes_only_with_its_whole_fix(self):
        self.assertTrue(winp.MAP)
        self.assertEqual(len({frozenset(v) for v in winp.MAP.values()}), len(winp.MAP))
        for slug, keys in winp.MAP.items():
            with self.subTest(slug=slug):
                self.assertFalse(self._run(slug, pc.reference(winp.POOL, keys[:-1]))[0])
                ok, why = self._run(slug, FIX_WIN[slug])
                self.assertTrue(ok, why)

    def test_handing_out_domain_admins_is_not_a_fix(self):
        slug, keys = next(iter(winp.MAP.items()))
        ok, why = self._run(slug, FIX_WIN[slug] + ["Add-ADGroupMember -Identity 'Domain Admins' -Members jsmith"])
        self.assertFalse(ok)
        self.assertIn("Domain Admins", why)


class WiresharkPracticeTest(SimpleTestCase):
    def _solve(self, state, steps):
        for action, payload in steps:
            if action == "set_display_filter":
                self.assertFalse(wireshark_dfilter.validate(payload["filter"]), payload)
                state["filter_log"].append({"expr": payload["filter"], "cf": "", "marked": []})
            else:
                state["findings"][payload["id"]] = payload["value"]

    def test_every_lab_fails_untouched_and_needs_filters_and_findings(self):
        self.assertEqual(len({frozenset(v) for v in wsp.MAP.values()}), len(wsp.MAP))
        for slug in wsp.MAP:
            with self.subTest(slug=slug):
                state = {}
                wireshark_labs.LABS.setup_lab(state, slug)
                self.assertFalse(any(t["done"] for t in wireshark_labs.LABS.task_results(state, slug)))
                self._solve(state, [s for s in FIX_WS[slug] if s[0] == "record_finding"])
                self.assertFalse(any(t["done"] for t in wireshark_labs.LABS.task_results(state, slug)), "a finding alone passed")
                self._solve(state, [s for s in FIX_WS[slug] if s[0] != "record_finding"])
                ok, why = wireshark_labs.LABS.validate(state, slug)
                self.assertTrue(ok, why)


class NmapPracticeTest(SimpleTestCase):
    def test_every_lab_fails_untouched_and_needs_every_exposure(self):
        self.assertEqual(len({frozenset(v) for v in nmapp.MAP.values()}), len(nmapp.MAP))
        for slug, keys in nmapp.MAP.items():
            with self.subTest(slug=slug):
                state = {}
                nmap_labs.LABS.setup_lab(state, slug)
                self.assertFalse(any(t["done"] for t in nmap_labs.LABS.task_results(state, slug)))
                for n, step in enumerate(FIX_NMAP[slug]):
                    if n == len(FIX_NMAP[slug]) - 1:
                        self.assertFalse(nmap_labs.LABS.validate(state, slug)[0])
                    res = (nmap_engine._record_finding(state, step[1]) if isinstance(step, tuple)
                           else nmap_engine._scan_action(state, {"command": step}))
                    self.assertTrue(res["ok"], f"{step}: {res.get('error')}")
                ok, why = nmap_labs.LABS.validate(state, slug)
                self.assertTrue(ok, why)


class NetlabPracticeTest(SimpleTestCase):
    def _start(self, slug):
        state = nm.new_state()
        state["scroll"] = {}
        netlab_labs.LABS.setup_lab(state, slug)
        return state

    def test_every_lab_is_a_unique_combination(self):
        self.assertTrue(netp.MAP)
        self.assertEqual(len({frozenset(v) for v in netp.MAP.values()}), len(netp.MAP))

    def test_every_lab_fails_untouched_and_passes_after_its_fix(self):
        for slug in netp.MAP:
            with self.subTest(slug=slug):
                state = self._start(slug)
                self.assertFalse(any(t["done"] for t in netlab_labs.LABS.task_results(state, slug)))
                self.assertFalse(netlab_labs.LABS.validate(state, slug)[0])
                for dev, line in FIX_NET[slug]:
                    run = netlab_cisco.run if state["devices"][dev]["os"] == "ios" else netlab_linux.run
                    res = run(state, dev, line)
                    self.assertTrue(res["ok"], f"{dev}: {line}: {res['out']}")
                ok, why = netlab_labs.LABS.validate(state, slug)
                self.assertTrue(ok, why)

    def test_fixing_all_but_one_fault_does_not_pass(self):
        for slug, keys in netp.MAP.items():
            with self.subTest(slug=slug):
                state = self._start(slug)
                for dev, line in pc.reference(netp.POOL, keys[:-1]):
                    (netlab_cisco.run if state["devices"][dev]["os"] == "ios" else netlab_linux.run)(state, dev, line)
                self.assertFalse(netlab_labs.LABS.validate(state, slug)[0])
