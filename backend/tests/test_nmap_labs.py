"""Graded Nmap labs: each is judged on the scans the learner really ran and the findings they recorded, cannot be passed by
another lab's work, refuses shortcuts, fails the lab on out-of-scope scanning, false findings, incidents and busted
windows, and the model behind it follows nmap's documented semantics (or refuses honestly)."""

import json
import pathlib
import re
import uuid

from unittest.mock import MagicMock

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from tests import AuthMixin, ScenarioMixin

from apps.vmware_sim import nmap_engine as ne
from apps.vmware_sim import nmap_model as nm
from apps.vmware_sim import nmap_scan
from apps.vmware_sim.nmap_labs import LABS
from apps.vmware_sim.nmap_labs_practice import MAP as COMPOSED
from apps.labs.tracks.devkit import SLUGS as TOPIC_SLUGS

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "nmap-labs"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend" / "src"
SCENARIOS = ROOT / "scenarios" / "nmap"


def F(host, risk, service, port=None, proto="tcp", state=None):
    return ("finding", {"host": host, "port": port, "proto": proto, "state": state, "service": service, "risk": risk})


FIX = {
    "nmap-discover-live-hosts": ["sudo nmap -sn 10.10.10.0/24 --exclude 10.10.10.200-210",
                                 F("10.10.10.66", "high", "unmanaged raspberry pi")],
    "nmap-enumerate-open-ports": ["nmap -p- -T4 10.10.10.10", F("10.10.10.10", "critical", "redis", 6379)],
    "nmap-service-version-detection": ["nmap -p 22,80,443 10.10.10.50", "nmap -sV -p 22,80,443 10.10.10.50",
                                       F("10.10.10.50", "high", "ssh", 443)],
    "nmap-os-fingerprint": ["sudo nmap -O -p 1-1024 10.10.10.30", F("10.10.10.30", "high", "Windows Server 2008 R2")],
    "nmap-fix-blocked-syn-scan": ["nmap -sT --reason -p 22,1433,3306,5432 10.10.10.20", "sudo nmap -sA -p 22,1433,3306,5432 10.10.10.20",
                                  F("10.10.10.20", "low", "postgresql", 5432, state="filtered"),
                                  F("10.10.10.20", "low", "ms-sql-s", 1433, state="filtered")],
    "nmap-udp-scan": ["sudo nmap -sU -p 53,123,161 10.10.10.53", "sudo nmap -sU -sV -p 53,123,161 10.10.10.53",
                      F("10.10.10.53", "high", "snmp", 161, "udp")],
    "nmap-script-vuln": ["nmap -p 445 --script smb-vuln-ms17-010 10.10.10.30", F("10.10.10.30", "critical", "smb", 445)],
    "nmap-timing-template": ["nmap -T3 -p 1-1024 10.10.10.60", "nmap -T3 -p 21 --script ftp-anon 10.10.10.60", F("10.10.10.60", "high", "ftp", 21)],
    "nmap-traceroute": ["sudo nmap -Pn -sV -p 8443 --traceroute 10.20.30.15", F("10.20.30.15", "high", "tomcat", 8443)],
    "nmap-idle-scan": ["sudo nmap -sI 10.10.10.60 -p 5432 10.10.10.20", F("10.10.10.20", "high", "postgresql", 5432)],
    "nmap-connect-scan-no-root": ["nmap -sT -Pn 10.10.10.50-70", F("10.10.10.55", "high", "telnet", 23)],
    "nmap-ssl-cert-audit": ["nmap -p 443,8443 --script ssl-cert,http-title 10.10.10.80", F("10.10.10.80", "medium", "https tomcat", 8443)],
    "nmap-fin-null-xmas-audit": ["sudo nmap -sX -p 22,8443,9000 10.10.10.60-61", "sudo nmap -sS -p 22,8443,9000 10.10.10.60",
                                 F("10.10.10.60", "medium", "http", 9000)],
    "nmap-output-formats-grep": ["nmap -sV -p- -oX scan.xml -oG scan.gnmap 10.10.10.62", "grep 5601 scan.gnmap",
                                 F("10.10.10.62", "medium", "kibana", 5601)],
    "nmap-ndiff-baseline-drift": ["nmap -sV -p 1-9999 -oX now.xml 10.10.10.63-64", "ndiff baseline.xml now.xml", F("10.10.10.63", "high", "mysql", 3306)],
    "nmap-list-scan-recon": ["nmap -sL 10.10.20.0/28", "nmap -p 80 10.10.10.65", F("10.10.10.65", "low", "http", 80)],
    "nmap-target-file-exclusions": ["cat targets.txt", "cat do-not-scan.txt", "nmap -sV -p- -iL targets.txt --excludefile do-not-scan.txt",
                                    F("10.10.10.72", "high", "docker", 2375)],
    "nmap-http-methods-audit": ["nmap -sV -p- 10.10.10.75", "nmap -sV -p 8081 --script http-methods 10.10.10.75", F("10.10.10.75", "medium", "http", 8081)],
    "nmap-tls-cipher-audit": ["nmap -p 993 --script ssl-enum-ciphers 10.10.10.76-77", F("10.10.10.76", "medium", "imaps", 993)],
    "nmap-ssh-hostkey-clones": ["nmap -p 22 --script ssh-hostkey 10.10.10.81-83", "nmap -p 22 --script ssh-auth-methods 10.10.10.81-82",
                                F("10.10.10.82", "medium", "ssh", 22)],
    "nmap-smb-signing-shares": ["nmap -p 445 --script smb-security-mode 10.10.10.90-91", "nmap -p 445 --script smb-protocols 10.10.10.90-91",
                                "nmap -p 445 --script smb-enum-shares 10.10.10.90-91", F("10.10.10.90", "high", "microsoft-ds", 445)],
    "nmap-dns-recursion-axfr": ["sudo nmap -sU -sV -p 53 --script dns-recursion 10.10.10.53",
                                "nmap -sV -p 53 --script dns-zone-transfer --script-args dns-zone-transfer.domain=corp.lab 10.10.10.53",
                                F("10.10.10.53", "high", "domain", 53)],
    "nmap-db-auth-exposure": ["nmap -p 6379 --script redis-info 10.10.10.95", "nmap -p 3306 --script mysql-empty-password 10.10.10.96-97",
                              F("10.10.10.95", "high", "redis", 6379), F("10.10.10.96", "high", "mysql", 3306)],
}
SLUGS = sorted(FIX)


@override_settings(CACHES=LOCMEM_CACHE)
class NmapLabBase(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ne.get_state(sid, slug)
        return sid

    def run_step(self, sid, step, ok=True):
        if isinstance(step, tuple):
            res = ne.apply_action(sid, "record_finding", step[1])
        else:
            res = ne.apply_action(sid, "scan", {"command": step})
        if ok:
            self.assertTrue(res.get("ok"), f"{step}: {res}")
        return res

    def solve(self, sid, slug, steps=None):
        for s in (steps if steps is not None else FIX[slug]):
            self.run_step(sid, s)

    def verdict(self, sid, slug):
        return ne.validate_nmap_lab(sid, slug)

    def tasks(self, sid, slug):
        return {t["id"]: t["done"] for t in ne.lab_task_results(sid, slug)}


class LabCatalogueTests(NmapLabBase):
    def test_every_lab_has_a_fix_and_enough_tasks(self):
        self.assertEqual(sorted(set(LABS.labs) - set(COMPOSED)), SLUGS)
        for slug in SLUGS:
            self.assertGreaterEqual(len(LABS.labs[slug]["tasks"]), 3, slug)
            self.assertTrue(LABS.labs[slug]["limitations"], slug)

    def test_untouched_lab_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = self.verdict(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(msg)
                results = ne.lab_task_results(sid, slug)
                self.assertFalse(results[-1]["done"], slug)
                self.assertFalse(any(r["done"] for r in results), f"{slug} has a vacuously true task at start")

    def test_documented_fix_passes(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.solve(sid, slug)
                ok, msg = self.verdict(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(self.tasks(sid, slug).values()), slug)

    def test_dropping_any_one_step_fails(self):
        for slug in SLUGS:
            for i in range(len(FIX[slug])):
                with self.subTest(slug=slug, dropped=i):
                    sid = self.start(slug)
                    steps = [s for j, s in enumerate(FIX[slug]) if j != i]
                    # A finding cannot be recorded without the scan that supports it, so record what is possible.
                    for s in steps:
                        self.run_step(sid, s, ok=False)
                    ok, _ = self.verdict(sid, slug)
                    self.assertFalse(ok, f"{slug} passed without step {i}")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix=other):
                    sid = self.start(slug)
                    for s in FIX[other]:
                        self.run_step(sid, s, ok=False)
                    self.assertFalse(self.verdict(sid, slug)[0], f"{other}'s fix passed {slug}")

    def test_findings_need_the_scan_that_supports_them(self):
        sid = self.start("nmap-enumerate-open-ports")
        res = self.run_step(sid, F("10.10.10.10", "critical", "redis", 6379), ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("Scan it first", res["error"])
        self.run_step(sid, "nmap 10.10.10.10")  # the default scan never reaches 6379
        self.assertFalse(self.run_step(sid, F("10.10.10.10", "critical", "redis", 6379), ok=False)["ok"])

    def test_every_task_text_and_hint_is_original_per_lab(self):
        texts = [t[1] for slug in SLUGS for t in LABS.labs[slug]["tasks"]]
        self.assertEqual(len(texts), len(set(texts)))


class ShortcutAndConstraintTests(NmapLabBase):
    def test_service_lifecycle_and_reset_are_refused_in_graded_labs(self):
        sid = self.start("nmap-enumerate-open-ports")
        for action, payload in (("stop_service", {"ip": "10.10.10.10", "port": 6379}), ("close_port", {"ip": "10.10.10.10", "port": 6379}),
                                ("start_service", {"ip": "10.10.10.10", "port": 9000}), ("reset", {})):
            res = ne.apply_action(sid, action, payload)
            self.assertFalse(res["ok"], action)
            self.assertIn("graded", res["error"])

    def test_wrong_service_or_risk_makes_the_finding_wrong(self):
        slug = "nmap-service-version-detection"
        sid = self.start(slug)
        self.solve(sid, slug, FIX[slug][:-1])
        self.run_step(sid, F("10.10.10.50", "high", "https", 443))  # the label the port number implies
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("not right yet", msg)
        self.run_step(sid, F("10.10.10.50", "informational", "ssh", 443))  # right service, risk too low to be defensible
        self.assertFalse(self.verdict(sid, slug)[0])
        self.run_step(sid, F("10.10.10.50", "high", "ssh", 80))  # a second, unsupported claim stays on the report
        self.run_step(sid, FIX[slug][-1])
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("false positive", msg)

    def test_false_positive_finding_fails_the_constraint_until_removed(self):
        slug = "nmap-enumerate-open-ports"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.run_step(sid, F("10.10.10.10", "high", "http", 80))
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("false positive", msg)
        fid = [f for f in ne.get_state(sid, slug)["findings"] if f["port"] == 80][0]["id"]
        self.assertTrue(ne.apply_action(sid, "remove_finding", {"id": fid})["ok"])
        self.assertTrue(self.verdict(sid, slug)[0])

    def test_out_of_scope_scan_fails_the_scope_constraint(self):
        slug = "nmap-discover-live-hosts"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.assertTrue(self.verdict(sid, slug)[0])
        self.run_step(sid, "sudo nmap -sn 10.10.10.201")  # the CT gantry: excluded from the engagement
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("outside the authorised scope", msg)
        self.assertEqual([v["ip"] for v in ne.get_state(sid, slug)["scope_violations"]], ["10.10.10.201"])

    def test_scanning_the_whole_lan_without_the_exclusion_is_a_violation(self):
        sid = self.start("nmap-discover-live-hosts")
        self.run_step(sid, "sudo nmap -sn 10.10.10.0/24")
        self.assertFalse(self.verdict(sid, "nmap-discover-live-hosts")[0])
        self.assertGreaterEqual(len(ne.get_state(sid, "")["scope_violations"]), 11)

    def test_scanning_another_host_in_a_single_host_lab_is_a_violation(self):
        slug = "nmap-enumerate-open-ports"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.run_step(sid, "nmap -p 22 10.10.10.1")
        self.assertIn("outside the authorised scope", self.verdict(sid, slug)[1])

    def test_whole_vuln_category_crashes_the_fragile_hmi(self):
        slug = "nmap-script-vuln"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.assertTrue(self.verdict(sid, slug)[0])
        res = self.run_step(sid, "nmap -sT --script vuln 10.10.10.30-31")
        self.assertIn("stopped responding", res["scan"]["output"])
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("went down", msg)
        # and the host stays down on the next scan
        again = self.run_step(sid, "nmap -sT -p 445 10.10.10.31")
        self.assertEqual(again["scan"]["hosts_up"], 0)

    def test_fast_timing_trips_the_ids_and_blocks_the_scanner(self):
        slug = "nmap-timing-template"
        sid = self.start(slug)
        res = self.run_step(sid, "nmap -T4 -p 1-1024 10.10.10.60")
        self.assertEqual([h for h in res["scan"]["hosts"][0]["ports"] if h["state"] == "open"], [])
        later = self.run_step(sid, "nmap -T3 -p 21 10.10.10.60")
        self.assertEqual(later["scan"]["hosts_up"], 0)
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)

    def test_ids_trip_cannot_be_undone_by_the_documented_fix(self):
        slug = "nmap-timing-template"
        sid = self.start(slug)
        self.run_step(sid, "nmap -T5 -p 21 10.10.10.60")
        self.solve(sid, slug, FIX[slug][:2])
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)

    def test_paranoid_timing_busts_the_maintenance_window(self):
        slug = "nmap-timing-template"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.assertTrue(self.verdict(sid, slug)[0])
        self.run_step(sid, "nmap -T1 -p 1-100 10.10.10.60")  # 100 probes x 15 s
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("maintenance window", msg)

    def test_default_udp_scan_busts_the_window_but_a_port_list_does_not(self):
        slug = "nmap-udp-scan"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.assertTrue(self.verdict(sid, slug)[0])
        res = self.run_step(sid, "sudo nmap -sU 10.10.10.53")
        self.assertGreater(res["scan"]["duration"], 600)
        self.assertIn("maintenance window", self.verdict(sid, slug)[1])

    def test_idle_scan_through_the_out_of_scope_nas_is_a_violation(self):
        slug = "nmap-idle-scan"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.assertTrue(self.verdict(sid, slug)[0])
        self.run_step(sid, "sudo nmap -sI 10.10.10.70 -p 5432 10.10.10.20")
        self.assertIn("outside the authorised scope", self.verdict(sid, slug)[1])

    def test_scan_log_cannot_be_forged_by_the_action_api(self):
        sid = self.start("nmap-enumerate-open-ports")
        res = ne.apply_action(sid, "record_finding", {"host": "10.10.10.10", "port": 6379, "service": "redis", "risk": "high"})
        self.assertFalse(res["ok"])
        res = ne.apply_action(sid, "unknown_action", {})
        self.assertFalse(res["ok"])


class ModelSemanticsTests(NmapLabBase):
    def scan(self, sid, cmd):
        return ne.apply_action(sid, "scan", {"command": cmd})

    def test_unprivileged_sweep_finds_fewer_hosts_than_arp(self):
        sid = self.start("nmap-discover-live-hosts")
        plain = self.scan(sid, "nmap -sn 10.10.10.0/24 --exclude 10.10.10.200-210")["scan"]
        root = self.scan(sid, "sudo nmap -sn 10.10.10.0/24 --exclude 10.10.10.200-210")["scan"]
        self.assertEqual([h["ip"] for h in plain["hosts"]], ["10.10.10.1", "10.10.10.10", "10.10.10.66"])
        self.assertEqual(len(root["hosts"]), 6)
        self.assertTrue(all(h["reason"] == "arp-response" for h in root["hosts"]))
        self.assertNotIn("MAC Address", plain["output"])
        self.assertIn("MAC Address", root["output"])

    def test_explicit_icmp_probe_does_not_beat_arp_on_a_lan_but_does_not_find_quiet_hosts_remotely(self):
        sid = self.start("nmap-traceroute")
        res = self.scan(sid, "sudo nmap -sn -PE 10.20.30.15")["scan"]
        self.assertEqual(res["hosts_up"], 0)
        res = self.scan(sid, "sudo nmap -sn -PS8443 10.20.30.15")["scan"]
        self.assertEqual(res["hosts_up"], 1)
        self.assertEqual(res["hosts"][0]["reason"], "syn-ack")

    def test_pn_marks_silent_addresses_up_but_they_are_not_discoveries(self):
        sid = self.start("nmap-connect-scan-no-root")
        res = self.scan(sid, "nmap -sT -Pn -p 80 10.10.10.50-53")["scan"]
        self.assertEqual(res["hosts_up"], 4)
        disc = ne.get_state(sid, "")["inventory"]["discovered_hosts"]
        self.assertEqual([h["ip"] for h in disc], ["10.10.10.52"])

    def test_root_only_options_quit_without_root_like_real_nmap(self):
        sid = self.start("nmap-os-fingerprint")
        for cmd, msg in (("nmap -sS 10.10.10.30", "requires root privileges"), ("nmap -sU 10.10.10.30", "requires root privileges"),
                         ("nmap -sA 10.10.10.30", "requires root privileges"), ("nmap -O 10.10.10.30", "OS scan) requires root"),
                         ("nmap -A 10.10.10.30", "OS scan) requires root")):
            res = self.scan(sid, cmd)
            self.assertFalse(res["ok"], cmd)
            self.assertIn(msg, res["error"])
        self.assertEqual(ne.get_state(sid, "")["summary"]["scans_run"], 0)

    def test_unsupported_flags_and_scripts_fail_honestly(self):
        sid = self.start("nmap-script-vuln")
        for cmd, needle in (("nmap -sM 10.10.10.30", "not supported"), ("nmap -oS out.txt 10.10.10.30", "not supported"),
                            ("nmap --bogus 10.10.10.30", "unrecognized option"), ("nmap --script dns-brute 10.10.10.30", "not modelled"),
                            ("nmap --script nosuchscript 10.10.10.30", "did not match a category"),
                            ("nmap --script 'nosuch*' 10.10.10.31", "no modelled script"), ("nmap --script brute 10.10.10.30", "no scripts modelled"),
                            ("nmap -S 10.10.10.9 10.10.10.30", "not supported"), ("nmap -sS -sT 10.10.10.30", "two TCP scan types"),
                            ("whoami", "command not found"), ("nmap 10.10.10.30 -p 70000", "illegal"),
                            ("nmap -sX 10.10.10.30", "requires root"), ("nmap -f 10.10.10.30", "raw sockets")):
            res = self.scan(sid, cmd)
            self.assertFalse(res["ok"], cmd)
            self.assertIn(needle, res["error"], cmd)
        self.assertEqual(ne.get_state(sid, "")["summary"]["scans_run"], 0)

    def test_sudo_is_refused_when_the_lab_has_no_sudoers_entry(self):
        sid = self.start("nmap-connect-scan-no-root")
        res = self.scan(sid, "sudo nmap -sS 10.10.10.55")
        self.assertFalse(res["ok"])
        self.assertIn("sudoers", res["error"])

    def test_filtered_closed_and_reason_follow_the_packet_filter(self):
        sid = self.start("nmap-fix-blocked-syn-scan")
        res = self.scan(sid, "sudo nmap -sS --reason -p 22,1433,3306,5432 10.10.10.20")["scan"]
        ports = {p["port"]: (p["state"], p["reason"]) for p in res["hosts"][0]["ports"]}
        self.assertEqual(ports, {22: ("open", "syn-ack"), 1433: ("filtered", "admin-prohibited"),
                                 3306: ("closed", "reset"), 5432: ("filtered", "no-response")})
        ack = self.scan(sid, "sudo nmap -sA -p 22,1433,3306,5432 10.10.10.20")["scan"]
        self.assertEqual({p["port"]: p["state"] for p in ack["hosts"][0]["ports"]},
                         {22: "unfiltered", 1433: "filtered", 3306: "unfiltered", 5432: "filtered"})

    def test_ack_scan_cannot_map_a_stateful_firewall(self):
        sid = self.start("nmap-traceroute")
        res = self.scan(sid, "sudo nmap -sA -Pn -p 22,443,8443 10.20.30.15")["scan"]
        self.assertTrue(all(p["state"] == "filtered" for p in res["hosts"][0]["ports"]))

    def test_source_restricted_rule_is_open_to_the_trusted_address_only(self):
        sid = self.start("nmap-idle-scan")
        direct = self.scan(sid, "nmap -p 5432 10.10.10.20")["scan"]
        self.assertEqual(direct["hosts"][0]["ports"][0]["state"], "filtered")
        via = self.scan(sid, "sudo nmap -sI 10.10.10.60 -p 5432 10.10.10.20")["scan"]
        self.assertEqual(via["hosts"][0]["ports"][0]["state"], "open")
        bad = self.scan(sid, "sudo nmap -sI 10.10.10.10 -p 5432 10.10.10.20")
        self.assertFalse(bad["ok"])
        self.assertIn("IP ID sequence class is: Random", bad["error"])

    def test_default_scan_misses_a_port_a_full_scan_finds_and_t5_loses_it(self):
        sid = self.start("nmap-enumerate-open-ports")
        default = self.scan(sid, "nmap 10.10.10.10")["scan"]
        full = self.scan(sid, "nmap -p- -T4 10.10.10.10")["scan"]
        fast = self.scan(sid, "nmap -p- -T5 10.10.10.10")["scan"]
        opened = lambda s: {p["port"] for p in s["hosts"][0]["ports"] if p["state"] == "open"}
        self.assertEqual(opened(default), {22, 80, 443})
        self.assertEqual(opened(full), {22, 80, 443, 6379})
        self.assertEqual(opened(fast), {22, 80, 443})

    def test_default_port_set_is_one_thousand_and_fast_is_one_hundred(self):
        self.assertEqual(len(nm.DEFAULT_TCP), 1000)
        self.assertEqual(len(nm.DEFAULT_UDP), 1000)
        self.assertEqual(len(nm.TOP_TCP[:100]), 100)

    def test_version_detection_names_the_real_service_and_intensity_matters(self):
        sid = self.start("nmap-service-version-detection")
        plain = self.scan(sid, "nmap -p 443 10.10.10.50")["scan"]["hosts"][0]["ports"][0]
        sv = self.scan(sid, "nmap -sV -p 443 10.10.10.50")["scan"]["hosts"][0]["ports"][0]
        self.assertEqual((plain["service"], plain["version"]), ("https", ""))
        self.assertEqual((sv["service"], sv["version"]), ("ssh", "OpenSSH 7.4 (protocol 2.0)"))
        st = ne._load_session(sid)["state"]
        st["inventory"]["hosts"][0]["ports"][2]["intensity"] = 9
        ne._save_session(sid, ne._load_session(sid) | {"state": st})
        light = self.scan(sid, "nmap -sV -p 443 10.10.10.50")["scan"]["hosts"][0]["ports"][0]
        self.assertEqual(light["service"], "unknown")
        full = self.scan(sid, "nmap -sV --version-all -p 443 10.10.10.50")["scan"]["hosts"][0]["ports"][0]
        self.assertEqual(full["service"], "ssh")

    def test_os_detection_needs_an_open_and_a_closed_port(self):
        sid = self.start("nmap-os-fingerprint")
        weak = self.scan(sid, "sudo nmap -O -p 445 10.10.10.30")["scan"]["hosts"][0]
        self.assertNotIn("os", weak)
        self.assertIn("unreliable", weak["os_note"])
        good = self.scan(sid, "sudo nmap -O -p 445,446 10.10.10.30")["scan"]["hosts"][0]
        self.assertIn("2008 R2", good["os"])

    def test_udp_silence_is_open_filtered_until_version_detection(self):
        sid = self.start("nmap-udp-scan")
        plain = self.scan(sid, "sudo nmap -sU -p 53,161,5353 10.10.10.53")["scan"]["hosts"][0]["ports"]
        self.assertEqual({p["port"]: p["state"] for p in plain}, {53: "open", 161: "open|filtered", 5353: "closed"})
        sv = self.scan(sid, "sudo nmap -sU -sV -p 161 10.10.10.53")["scan"]["hosts"][0]["ports"]
        self.assertEqual((sv[0]["state"], sv[0]["service"]), ("open", "snmp"))

    def test_timing_templates_change_the_simulated_duration_as_documented(self):
        sid = self.start("nmap-timing-template")
        t2 = self.scan(sid, "nmap -T2 -p 1-100 10.10.10.60")["scan"]["duration"]
        t3 = self.scan(sid, "nmap -T3 -p 1-100 10.10.10.60")["scan"]["duration"]
        self.assertAlmostEqual(t2, 0.5 + 0.015 + 100 * 0.4, places=1)
        self.assertGreater(t2, t3 * 10)

    def test_nse_rule_uses_the_port_number_guess_unless_version_detection_ran(self):
        sid = self.start("nmap-service-version-detection")
        res = self.scan(sid, "nmap -p 443 --script ssh-hostkey 10.10.10.50")["scan"]["hosts"][0]
        self.assertEqual(res["scripts"], [])  # 443 is guessed to be https, so the ssh script does not run

    def test_exclude_and_target_forms(self):
        inv = {"hosts": [{"ip": "10.10.10.10", "hostname": "web01"}], "subnet": "10.10.10.0/24"}
        self.assertEqual(nm.expand_targets(["10.10.10.1-3", "10.10.10.10"], ["10.10.10.2"], inv), ["10.10.10.1", "10.10.10.3", "10.10.10.10"])
        self.assertEqual(nm.expand_targets(["10.10.10.1,5,7-8"], [], inv), ["10.10.10.1", "10.10.10.5", "10.10.10.7", "10.10.10.8"])
        self.assertEqual(nm.expand_targets(["web01"], [], inv), ["10.10.10.10"])
        with self.assertRaises(nm.NmapError):
            nm.expand_targets(["10.0.0.0/8"], [], inv)
        with self.assertRaises(nm.NmapError):
            nm.expand_targets(["nosuchhost"], [], inv)

    def test_addresses_outside_the_lab_are_not_scannable_and_count_as_out_of_scope(self):
        sid = self.start("nmap-enumerate-open-ports")
        res = self.scan(sid, "nmap -Pn -p 80 8.8.8.8")["scan"]
        self.assertIn("filtered", res["output"])
        self.assertEqual(ne.get_state(sid, "")["scope_violations"][0]["ip"], "8.8.8.8")

    def test_port_spec_parsing(self):
        spec = nm.parse_port_spec("T:21-23,80,U:53")
        self.assertEqual(spec["tcp"], {21, 22, 23, 80})
        self.assertEqual(spec["udp"], {53})
        self.assertEqual(len(nm.parse_port_spec("-")["tcp"]), 65535)
        with self.assertRaises(nm.NmapError):
            nm.parse_port_spec("http")


class FreePlayTests(NmapLabBase):
    def test_free_play_session_has_no_grading_but_a_clear_message(self):
        sid = self.start("")
        ok, msg = ne.validate_nmap_lab(sid, "")
        self.assertFalse(ok)
        self.assertIn("Free-play", msg)
        ne.apply_action(sid, "scan", {"command": "nmap -sn 10.10.10.0/24"})
        self.assertTrue(ne.validate_nmap_lab(sid, "")[0])

    def test_an_unregistered_slug_does_not_grade_on_a_free_play_goal(self):
        sid = self.start("nmap-not-a-lab")
        ne.apply_action(sid, "scan", {"command": "nmap -sn 10.10.10.0/24"})
        ok, msg = ne.validate_nmap_lab(sid, "nmap-not-a-lab")
        self.assertFalse(ok)
        self.assertIn("retired", msg)

    def test_free_play_service_lifecycle_still_works_with_a_delay(self):
        sid = self.start("")
        self.assertTrue(ne.apply_action(sid, "stop_service", {"ip": "10.10.10.10", "port": 80})["ok"])


class FrontendWiringTests(SimpleTestCase):
    def test_every_engine_action_the_labs_use_has_a_frontend_caller(self):
        src = "\n".join(p.read_text(encoding="utf-8") for p in FRONTEND.rglob("*.jsx") if "nmap" in str(p).lower()) \
            + (FRONTEND / "api" / "nmap.js").read_text(encoding="utf-8")
        for needle in ("'record_finding'", "'remove_finding'", "nmapApi.scan", "'traceroute'", "'run_nse'", "nmapApi.scan(sessionId, { command })"):
            self.assertIn(needle, src, needle)

    def test_simulator_shows_the_task_checklist(self):
        text = (FRONTEND / "components" / "nmap" / "NmapSimulator.jsx").read_text(encoding="utf-8")
        self.assertIn("SimLabTasksPanel", text)
        self.assertIn('testPrefix="nmap"', text)


class ScenarioFilesTests(SimpleTestCase):
    def load(self, slug):
        return yaml.safe_load((SCENARIOS / slug / "scenario.yaml").read_text(encoding="utf-8"))

    def test_every_lab_has_a_scenario_whose_tasks_match_the_grader(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                d = self.load(slug)
                self.assertEqual(d["simulation_type"], "nmap")
                self.assertNotEqual(d.get("is_active"), False)
                self.assertGreaterEqual(len(d["objectives"]), 3)
                self.assertEqual(len(d["hints"]), 5)
                steps = d["guided_mode"]["steps"]
                self.assertEqual([s["task"] for s in steps], [t[0] for t in LABS.labs[slug]["tasks"]])
                self.assertEqual(d["limitations"], LABS.labs[slug]["limitations"])

    def test_every_other_scenario_is_a_composed_lab(self):
        for d in SCENARIOS.iterdir():
            if not d.is_dir() or d.name in SLUGS or d.name in TOPIC_SLUGS:  # topic labs run on the simulated host
                continue
            with self.subTest(slug=d.name):
                data = yaml.safe_load((d / "scenario.yaml").read_text(encoding="utf-8"))
                self.assertNotIn("is_active", data)
                self.assertEqual(data.get("graded_family"), "nmap_practice")
                self.assertIn(data["slug"], COMPOSED)

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class NmapProvisionerDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    """nmap-* labs must reach their own grader through the production dispatcher (many substring branches sit ahead of it)."""

    def setUp(self):
        self.user = self.create_user()

    def provision(self, slug):
        tech = self.create_tech(name=f"Nmap {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="nmap", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_fails_untouched_then_passes_after_its_fix_and_reports_tasks(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self.provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertEqual([t["id"] for t in tasks], [t[0] for t in LABS.labs[slug]["tasks"]])
                    self.assertFalse(any(t["done"] for t in tasks))
                    for step in FIX[slug]:
                        if isinstance(step, tuple):
                            res = ne.apply_action(sid, "record_finding", step[1])
                        else:
                            res = ne.apply_action(sid, "scan", {"command": step})
                        self.assertTrue(res["ok"], f"{step}: {res}")
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    first = tasks[0]["id"]
                    ok, _ = prov.validate_task(resource_id, slug, first)
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    ne.drop_session(sid)
