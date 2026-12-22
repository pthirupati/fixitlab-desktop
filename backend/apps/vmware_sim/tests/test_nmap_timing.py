"""Tests for the Nmap engine's timing model, command parsing and free-play service lifecycle.

The backend owns the scan clock: simulated seconds scale with the -T template, the hosts and the ports probed, using
nmap's documented inter-probe delays for T0-T2. Timing never changes what a scan DISCOVERS (results come from the
packet-filter model), and the scan result exposes the timing fields the UI paces its animation with.
"""
from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from apps.vmware_sim import nmap_engine as ne
from apps.vmware_sim import nmap_model as nm
from apps.vmware_sim import nmap_scan


def opts(*flags):
    return nm.parse_options(list(flags), True)


def seconds(o, hosts, ports_per_host, host_state="closed"):
    obs = {}
    res = {"tcp": {"obs": obs, "default": (host_state, "reset"), "count": ports_per_host, "kind": "S", "default_count": ports_per_host}}
    return nmap_scan.estimate_seconds(o, hosts, [{"ports": res} for _ in range(hosts)])


class ParseFlagsTimingTests(TestCase):
    def test_timing_template_parsed(self):
        for n in range(6):
            self.assertEqual(opts(f"-T{n}")["timing"], n)

    def test_named_templates(self):
        self.assertEqual(opts("-T", "polite")["timing"], 2)
        self.assertEqual(opts("-Taggressive")["timing"], 4)

    def test_timing_defaults_to_normal(self):
        self.assertEqual(opts("-sV")["timing"], 3)

    def test_fast_flag_parsed(self):
        self.assertTrue(opts("-F")["fast"])

    def test_all_ports_dash(self):
        self.assertEqual(len(opts("-p-")["ports"]["tcp"]), 65535)

    def test_all_ports_full_range(self):
        self.assertEqual(len(opts("-p", "1-65535")["ports"]["tcp"]), 65535)

    def test_explicit_ports(self):
        self.assertEqual(opts("-p", "22,80,443")["ports"]["tcp"], {22, 80, 443})

    def test_unknown_timing_token_is_refused_not_ignored(self):
        with self.assertRaises(nm.NmapError):
            opts("-T9")


class IntendedPortCountTests(TestCase):
    def test_counts(self):
        self.assertEqual(len(nmap_scan._probe_ports(opts("-p-"), "tcp")), 65535)
        self.assertEqual(len(nmap_scan._probe_ports(opts("-F"), "tcp")), 100)
        self.assertEqual(len(nmap_scan._probe_ports(opts("-p", "22,80,443"), "tcp")), 3)
        self.assertEqual(len(nmap_scan._probe_ports(opts("-sV"), "tcp")), 1000)
        self.assertEqual(len(nmap_scan._probe_ports(opts("--top-ports", "20"), "tcp")), 20)


class EstimateSecondsTests(TestCase):
    def test_slower_template_is_slower(self):
        self.assertGreater(seconds(opts("-T2"), 4, 1000), seconds(opts("-T5"), 4, 1000))

    def test_t0_t1_t2_follow_documented_delays(self):
        self.assertAlmostEqual(seconds(opts("-T2"), 1, 100), 0.5 + 0.015 + 100 * 0.4, places=1)
        self.assertAlmostEqual(seconds(opts("-T1"), 1, 10), 0.5 + 0.015 + 10 * 15.0, places=1)
        self.assertAlmostEqual(seconds(opts("-T0"), 1, 2), 0.5 + 0.015 + 2 * 300.0, places=1)

    def test_more_ports_is_slower(self):
        self.assertGreater(seconds(opts("-T4"), 2, 65535), seconds(opts("-T4"), 2, 100))

    def test_more_hosts_is_slower(self):
        self.assertGreater(seconds(opts("-T4"), 50, 100), seconds(opts("-T4"), 1, 100))

    def test_filtered_ports_cost_more_than_closed_ones(self):
        self.assertGreater(seconds(opts("-T3"), 1, 1000, "filtered"), seconds(opts("-T3"), 1, 1000, "closed"))

    def test_deterministic(self):
        self.assertEqual(seconds(opts("-T4", "-p-"), 3, 1000), seconds(opts("-T4", "-p-"), 3, 1000))


class ScanResultTimingTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_scan_result_exposes_timing_fields(self):
        ne._ensure_session("timing-sess-1", "")
        res = ne.apply_action("timing-sess-1", "scan", {"command": "nmap -sV -T4 10.10.10.10"})
        scan = res["scan"]
        for key in ("duration", "timing", "port_count", "host_count", "output"):
            self.assertIn(key, scan)
        self.assertEqual(scan["timing"], 4)
        self.assertEqual(scan["host_count"], 1)
        self.assertGreater(scan["duration"], 0)
        self.assertIn("seconds", scan["summary"])
        self.assertIn(f"scanned in {scan['duration']:.2f} seconds", scan["output"])

    def test_builder_payload_and_command_string_agree(self):
        ne._ensure_session("timing-sess-2", "")
        a = ne.apply_action("timing-sess-2", "scan", {"targets": "10.10.10.10", "flags": ["-sT", "-T4"], "ports": "22,80,443"})["scan"]
        b = ne.apply_action("timing-sess-2", "scan", {"command": "nmap -sT -T4 -p 22,80,443 10.10.10.10"})["scan"]
        self.assertEqual(a["duration"], b["duration"])
        self.assertEqual([p["port"] for p in a["hosts"][0]["ports"]], [p["port"] for p in b["hosts"][0]["ports"]])
        self.assertEqual(a["port_count"], 3)

    def test_inline_ports_flag_takes_precedence_over_field(self):
        ne._ensure_session("timing-sess-3", "")
        res = ne.apply_action("timing-sess-3", "scan", {"targets": "10.10.10.10", "flags": ["-sV", "-p", "80"], "ports": "22,443"})
        self.assertEqual(res["scan"]["port_count"], 1)

    def test_default_port_count_is_one_thousand(self):
        ne._ensure_session("timing-sess-4", "")
        res = ne.apply_action("timing-sess-4", "scan", {"targets": "10.10.10.10", "flags": ["-sV"]})
        self.assertEqual(res["scan"]["port_count"], 1000)

    def test_timing_never_changes_what_a_scan_discovers_on_a_clean_host(self):
        def open_ports(flags):
            ne._ensure_session("timing-eq-" + flags[-1], "")
            res = ne.apply_action("timing-eq-" + flags[-1], "scan", {"targets": "10.10.10.10", "flags": ["-sV", flags], "ports": "22,80,443"})
            return sorted(p["port"] for p in res["scan"]["hosts"][0]["ports"] if p["state"] == "open")
        self.assertEqual(open_ports("-T2"), open_ports("-T4"))


class PortTransitionLifecycleTests(TestCase):
    """A service a learner stops closes after a wall-clock delay; an immediate
    re-scan still shows it open, a later re-scan shows it closed. Grading is
    unaffected (it reads `discovered`, not ground truth)."""

    def setUp(self):
        cache.clear()

    def _observed(self, sid, ip, port, sudo=False):
        res = ne.apply_action(sid, "scan", {"targets": ip, "flags": ["-p", str(port)], "sudo": sudo})
        for h in res["scan"]["hosts"]:
            if h["ip"] == ip:
                for p in h["ports"]:
                    if p["port"] == port:
                        return p["state"]
        return None

    def test_stop_service_delays_then_closes_on_rescan(self):
        sid = "port-trans-1"
        ne._ensure_session(sid, "open-ports")
        base = 5_000_000.0
        # web01:80 starts open.
        with mock.patch.object(ne, "_now", return_value=base):
            self.assertEqual(self._observed(sid, "10.10.10.10", 80), "open")
            res = ne.apply_action(sid, "stop_service", {"ip": "10.10.10.10", "port": 80})
            self.assertTrue(res["ok"], res)
        # Immediately after: transition hasn't elapsed — still open.
        with mock.patch.object(ne, "_now", return_value=base + 1):
            self.assertEqual(self._observed(sid, "10.10.10.10", 80), "open")
        # After the delay: a re-scan reflects the closed port.
        with mock.patch.object(ne, "_now", return_value=base + ne.PORT_TRANSITION_SECONDS + 1):
            self.assertEqual(self._observed(sid, "10.10.10.10", 80), "closed")

    def test_start_service_opens_new_port_after_delay(self):
        sid = "port-trans-2"
        ne._ensure_session(sid, "open-ports")
        base = 6_000_000.0
        # Port 9000 not listening initially — start it.
        with mock.patch.object(ne, "_now", return_value=base):
            res = ne.apply_action(sid, "start_service",
                                  {"ip": "10.10.10.10", "port": 9000, "service": "custom"})
            self.assertTrue(res["ok"], res)
        with mock.patch.object(ne, "_now", return_value=base + ne.PORT_TRANSITION_SECONDS + 1):
            self.assertEqual(self._observed(sid, "10.10.10.10", 9000), "open")

    def test_pending_transitions_surfaced_in_state(self):
        sid = "port-trans-3"
        ne._ensure_session(sid, "open-ports")
        base = 7_000_000.0
        with mock.patch.object(ne, "_now", return_value=base):
            ne.apply_action(sid, "stop_service", {"ip": "10.10.10.10", "port": 443})
            st = ne.get_state(sid, "open-ports")
        pending = st["pending_transitions"]
        self.assertTrue(any(p["port"] == 443 and p["to"] == "closed" for p in pending))

    def test_free_play_check_is_unaffected_by_stop_service(self):
        # The free-play check reads what answered a scan, not the live ground-truth port state.
        sid = "port-trans-grade"
        ne._ensure_session(sid, "")
        ne.apply_action(sid, "scan", {"command": "nmap -sV -p 22,80,443 10.10.10.10"})
        ne.apply_action(sid, "stop_service", {"ip": "10.10.10.10", "port": 80})
        ok, _ = ne.validate_nmap_lab(sid, "")
        self.assertTrue(ok)

    def test_stop_unknown_host_errors_gracefully(self):
        sid = "port-trans-err"
        ne._ensure_session(sid, "open-ports")
        res = ne.apply_action(sid, "stop_service", {"ip": "10.10.10.222", "port": 80})
        self.assertFalse(res["ok"])
