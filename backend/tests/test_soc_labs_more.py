"""The 18 SOC labs of family 3 (soc_labs_more.py): untouched fails, the documented fix passes, every task flips on its own steps,
skipping a task fails the lab, collateral damage fails it, no other lab's fix passes, and the detection-engineering actions
(rule replay and tuning, log-source repair, ATT&CK mapping) behave as modelled."""

import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import soc_engine as se
from apps.vmware_sim import soc_eng, soc_labs, soc_labs_more
from tests.test_soc_labs import FRONTEND, LOCMEM_CACHE, S, block, case, close, disp, esc, iso, note, q, scope

D = disp
RULE = "R-PORTSCAN"


def reset(u):
    return ("reset_credentials", {"user": u})


def off(u):
    return ("disable_account", {"user": u})


def dom(d):
    return ("block_domain", {"domain": d})


def tune(**kw):
    return ("tune_rule", {"rule_id": RULE, **kw})


FIX = {
    "soc-impossible-travel-mfa-fatigue": [
        ("evidence", [q("user=m.rossi"), q("user=k.novak")]),
        ("judge", [D("AL-4101", "true_positive", "credential_theft", ["L-IT08", "L-IT09"]), D("AL-4102", "false_positive", "none", ["L-IT11"])]),
        ("contain", [reset("m.rossi"), block("105.112.40.9")]),
        ("handoff", [esc("AL-4101", "high", "identity-team")]),
    ],
    "soc-dns-tunneling-exfil": [
        ("evidence", [q("domain=exfil-dns.example"), q("source=ChangeCal"), q("host=backup01")]),
        ("judge", [D("AL-4201", "true_positive", "dns_tunneling", ["L-DT01", "L-DT02"]), D("AL-4202", "false_positive", "none", ["L-DT40"])]),
        ("contain", [dom("exfil-dns.example"), iso("ws-dev-09")]),
        ("handoff", [esc("AL-4201", "critical", "ir-tier2")]),
    ],
    "soc-c2-beaconing-periodic": [
        ("evidence", [q("dst_ip=198.51.100.200"), q("host=ws-acct-05"), q("dst_ip=13.107.4.50")]),
        ("judge", [D("AL-4301", "true_positive", "malware_c2", ["L-BC30", "L-BC01"]), D("AL-4302", "false_positive", "none", ["L-UP01"])]),
        ("contain", [iso("ws-acct-05"), block("198.51.100.200")]),
        ("handoff", [esc("AL-4301", "high", "ir-tier2")]),
    ],
    "soc-insider-bulk-download": [
        ("evidence", [q("user=d.hart"), q("user=svc.backup"), q("source=ChangeCal")]),
        ("judge", [D("AL-4401", "true_positive", "insider_threat", ["L-IN01", "L-IN02"]), D("AL-4402", "false_positive", "none", ["L-IN04"])]),
        ("contain", [off("d.hart"), iso("ws-hart-01")]),
        ("handoff", [esc("AL-4401", "critical", "ir-tier2")]),
    ],
    "soc-cloud-access-key-abuse": [
        ("evidence", [q("user=svc-deploy")]),
        ("judge", [D("AL-4501", "true_positive", "cloud_abuse", ["L-CT02", "L-CT03"])]),
        ("contain", [reset("svc-deploy"), off("support-tmp"), block("185.220.101.4")]),
        ("handoff", [esc("AL-4501", "high", "identity-team")]),
    ],
    "soc-web-sqli-waf-blocked-vs-success": [
        ("evidence", [q("src_ip=203.0.113.30"), q("src_ip=203.0.113.31"), q("source=DBAudit")]),
        ("judge", [D("AL-4601", "true_positive", "web_attack", ["L-W01"]), D("AL-4602", "true_positive", "web_attack", ["L-W11", "L-W12"])]),
        ("contain", [block("203.0.113.30"), block("203.0.113.31")]),
        ("handoff", [esc("AL-4602", "critical", "ir-tier2")]),
    ],
    "soc-ioc-enrichment-three-ips": [
        ("enrich", [("enrich_alert", {"alert_id": a}) for a in ("AL-4701", "AL-4702", "AL-4703")]),
        ("evidence", [q("dst_ip=203.0.113.140"), q("dst_ip=198.51.100.161"), q("dst_ip=192.0.2.77")]),
        ("judge", [D("AL-4701", "true_positive", "malware_c2", ["L-E01"]), D("AL-4702", "benign_true_positive", "none", ["L-E05"]), D("AL-4703", "false_positive", "none", ["L-E04"])]),
        ("contain", [block("203.0.113.140"), esc("AL-4701", "high", "ir-tier2")]),
    ],
    "soc-password-spray-one-success": [
        ("evidence", [q("src_ip=198.51.100.150")]),
        ("judge", [D("AL-4801", "true_positive", "password_spray", ["L-SP23", "L-SP50"])]),
        ("contain", [reset("user23"), block("198.51.100.150")]),
        ("handoff", [esc("AL-4801", "high", "identity-team")]),
    ],
    "soc-ransomware-early-shadowcopy": [
        ("evidence", [q("host=ws-ops-14"), q("host=ws-ops-15"), q("source=FileAudit")]),
        ("judge", [D("AL-4901", "true_positive", "ransomware", ["L-RW01", "L-RW02"]), D("AL-4902", "benign_true_positive", "none", ["L-RW10"])]),
        ("contain", [iso("ws-ops-14"), reset("u.ops14")]),
        ("handoff", [esc("AL-4901", "critical", "ir-tier2")]),
    ],
    "soc-admin-logon-change-window": [
        ("evidence", [q("host=dc01")]),
        ("judge", [D("AL-5001", "benign_true_positive", "none", ["L-AD02"]), D("AL-5002", "true_positive", "credential_theft", ["L-AD03", "L-AD04"])]),
        ("contain", [reset("svc.helper"), off("tmp.sync"), block("198.51.100.66")]),
        ("handoff", [esc("AL-5002", "critical", "identity-team")]),
    ],
    "soc-phish-attachment-targeted-purge": [
        ("evidence", [q("source=MailGW"), q("host=ws-ap-02")]),
        ("judge", [D("AL-5101", "true_positive", "phishing", ["L-PH01", "L-PH03"])]),
        ("contain", [("purge_email", {"message_id": "M-501"}), iso("ws-ap-02"), dom("drop.stage-cdn.example")]),
        ("handoff", [esc("AL-5101", "high", "ir-tier2")]),
    ],
    "soc-duplicate-alert-storm": [
        ("evidence", [q("src_ip=198.51.100.77"), q("user=nagios")]),
        ("judge", [D(f"AL-52{i:02d}", "true_positive", "brute_force", ["L-DU01"]) for i in range(1, 7)] + [D("AL-5207", "false_positive", "none", ["L-DU40"])]),
        ("contain", [block("198.51.100.77")]),
        ("close", [close("AL-5201", "contained")] + [close(f"AL-52{i:02d}", "duplicate") for i in range(2, 7)] + [close("AL-5207", "false_positive")]),
    ],
    "soc-cloud-backup-exfil-false-positive": [
        ("evidence", [q("host=backup01"), q("host=ws-sales-04")]),
        ("judge", [D("AL-5301", "benign_true_positive", "none", ["L-UL02"]), D("AL-5302", "true_positive", "data_exfiltration", ["L-UL03", "L-UL04"])]),
        ("contain", [dom("file-drop.example")]),
        ("handoff", [esc("AL-5302", "high", "ir-tier2")]),
    ],
    "soc-rdp-brute-then-success": [
        ("evidence", [q("src_ip=198.51.100.140"), q("host=jump01"), q("host=app01"), q("host=db01")]),
        ("scope", [D("AL-5401", "true_positive", "lateral_movement", ["L-RB30", "L-RB31"]), case("RDP brute force and SMB hop", ["AL-5401"]),
                   scope(["jump01", "app01"], accounts=["adm.ops"], iocs=["198.51.100.140"])]),
        ("contain", [iso("jump01"), iso("app01"), reset("adm.ops"), block("198.51.100.140")]),
        ("handoff", [esc("AL-5401", "high", "ir-tier2")]),
    ],
    "soc-detection-tuning-noisy-rule": [
        ("replay", [("replay_rule", {"rule_id": RULE})]),
        ("exclude", [tune(add_exclusion="10.0.9.20")]),
        ("verify", [("replay_rule", {"rule_id": RULE})]),
    ],
    "soc-log-source-silent": [
        ("look", [("view_log_sources", {})]),
        ("fix", [("configure_log_source", {"name": "fw-edge", "dest_port": 514}), ("configure_log_source", {"name": "dc01-winsec", "tz": "UTC"})]),
        ("hunt", [q("dst_ip=203.0.113.88")]),
        ("respond", [D("AL-5601", "true_positive", "malware_c2", ["L-LS01"]), iso("ws-fin-03"), block("203.0.113.88")]),
    ],
    "soc-mitre-technique-mapping": [
        ("evidence", [q("user=h.baker"), q("host=fs01")]),
        ("map", [("map_technique", {"alert_id": a, "technique": t, "evidence": [e]}) for a, t, e in
                 (("AL-5701", "T1566.001", "L-MT01"), ("AL-5702", "T1059.001", "L-MT02"), ("AL-5703", "T1003.001", "L-MT03"), ("AL-5704", "T1021.002", "L-MT04"), ("AL-5705", "T1041", "L-MT05"))]),
        ("judge", [D("AL-5701", "true_positive", "phishing", ["L-MT01"]), D("AL-5702", "true_positive", "malware_c2", ["L-MT02"]), D("AL-5703", "true_positive", "credential_theft", ["L-MT03"]),
                   D("AL-5704", "true_positive", "lateral_movement", ["L-MT04"]), D("AL-5705", "true_positive", "data_exfiltration", ["L-MT05"])]),
        ("case", [case("Macro document to exfiltration", [f"AL-570{i}" for i in range(1, 6)]), scope(["ws-hr-08", "fs01"], accounts=["h.baker"]),
                  note("Initial access: macro document opened by h.baker.", ["L-MT01", "L-MT02"]), note("Exfiltration: 1.4 GB left fs01 over the C2 session.", ["L-MT05"])]),
    ],
    "soc-ioc-add-retro-hunt": [
        ("ioc", [("add_ioc", {"type": "domain", "value": "cdn-update-svc.example", "threat": "C2", "confidence": "high"})]),
        ("hunt", [q("domain=cdn-update-svc.example")]),
        ("contain", [iso("ws-mkt-02"), iso("ws-mkt-05"), dom("cdn-update-svc.example")]),
    ],
}
COLLATERAL = {
    "soc-impossible-travel-mfa-fatigue": (off("k.novak"), "k.novak"), "soc-dns-tunneling-exfil": (iso("dns01"), "dns01"),
    "soc-c2-beaconing-periodic": (block("13.107.4.50"), "13.107.4.50"), "soc-insider-bulk-download": (off("svc.backup"), "svc.backup"),
    "soc-cloud-access-key-abuse": (off("svc-deploy"), "svc-deploy"), "soc-web-sqli-waf-blocked-vs-success": (iso("db01"), "db01"),
    "soc-ioc-enrichment-three-ips": (block("198.51.100.161"), "198.51.100.161"), "soc-password-spray-one-success": (off("user05"), "user05"),
    "soc-ransomware-early-shadowcopy": (iso("fs01"), "fs01"), "soc-admin-logon-change-window": (off("a.ivanov"), "a.ivanov"),
    "soc-phish-attachment-targeted-purge": (("purge_email", {"message_id": "M-502"}), "M-502"), "soc-duplicate-alert-storm": (block("10.0.0.9"), "10.0.0.9"),
    "soc-cloud-backup-exfil-false-positive": (dom("s3.eu-west-1.amazonaws.com"), "s3.eu-west-1"), "soc-rdp-brute-then-success": (iso("db01"), "db01"),
    "soc-detection-tuning-noisy-rule": (tune(enabled=False), "would fire"), "soc-log-source-silent": (iso("dc01"), "dc01"),
    "soc-mitre-technique-mapping": (iso("fs01"), "File services"), "soc-ioc-add-retro-hunt": (iso("ws-ops-01"), "ws-ops-01"),
}
SLUGS = sorted(FIX)


@override_settings(CACHES=LOCMEM_CACHE)
class SocMoreTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        se.get_state(sid, slug)
        self.assertTrue(se.apply_action(sid, "login", {"user": "analyst"})["ok"])
        return sid

    def act(self, sid, step, ok=True):
        res = se.apply_action(sid, step[0], step[1])
        if ok:
            self.assertTrue(res.get("ok"), f"{step} -> {res}")
        return res

    def solve(self, sid, slug, skip=None):
        for tid, steps in FIX[slug]:
            if tid != skip:
                for step in steps:
                    self.act(sid, step)

    def tasks(self, sid, slug):
        return {t["id"]: t for t in se.lab_task_results(sid, slug)}

    def test_registry_matches_fixes(self):
        soc_labs.LABS._load()
        self.assertEqual(sorted(soc_labs_more.SOC_MORE_SLUGS), SLUGS)
        for slug in SLUGS:
            lab = soc_labs.LABS.labs[slug]
            self.assertEqual([t[0] for t in lab["tasks"]], [t for t, _ in FIX[slug]], slug)
            self.assertTrue(lab["constraints"] and lab["limitations"], slug)
        self.assertEqual(len(soc_labs.LABS.labs), 30)

    def test_untouched_fails_and_nothing_is_vacuously_done(self):
        for slug in SLUGS:
            sid = self.start(slug)
            ok, msg = se.validate_soc_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg, slug)
            tasks = se.lab_task_results(sid, slug)
            self.assertFalse(any(t["done"] for t in tasks), f"{slug}: {[t['id'] for t in tasks if t['done']]} true at start")

    def test_documented_fix_passes(self):
        for slug in SLUGS:
            sid = self.start(slug)
            self.solve(sid, slug)
            ok, msg = se.validate_soc_lab(sid, slug)
            self.assertTrue(ok, f"{slug}: {msg}")
            self.assertTrue(all(t["done"] for t in se.lab_task_results(sid, slug)), slug)

    def test_each_task_flips_on_its_own_steps(self):
        for slug in SLUGS:
            sid = self.start(slug)
            for tid, steps in FIX[slug]:
                self.assertFalse(self.tasks(sid, slug)[tid]["done"], f"{slug}:{tid} done before it was worked")
                for step in steps:
                    self.act(sid, step)
                self.assertTrue(self.tasks(sid, slug)[tid]["done"], f"{slug}:{tid} {self.tasks(sid, slug)[tid]['detail']}")

    def test_skipping_any_task_fails_the_lab(self):
        for slug in SLUGS:
            for tid, _ in FIX[slug]:
                sid = self.start(slug)
                for t2, steps in FIX[slug]:
                    if t2 != tid:
                        for step in steps:
                            self.act(sid, step, ok=False)
                self.assertFalse(se.validate_soc_lab(sid, slug)[0], f"{slug} passed without {tid}")

    def test_collateral_damage_fails_the_constraint(self):
        for slug in SLUGS:
            sid = self.start(slug)
            self.solve(sid, slug)
            step, needle = COLLATERAL[slug]
            self.act(sid, step, ok=False)
            ok, msg = se.validate_soc_lab(sid, slug)
            self.assertFalse(ok, f"{slug}: {step} did not fail the lab")
            self.assertIn(needle, msg, slug)

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                sid = self.start(slug)
                for _, steps in FIX[other]:
                    for step in steps:
                        self.act(sid, step, ok=False)
                self.assertFalse(se.validate_soc_lab(sid, slug)[0], f"{other}'s fix passed {slug}")

    # ---- the engineering actions ------------------------------------------------------------------------------
    def test_rule_replay_and_tuning_semantics(self):
        sid = self.start("soc-detection-tuning-noisy-rule")
        res = self.act(sid, ("replay_rule", {"rule_id": RULE}))
        self.assertEqual(res["fires"], ["10.0.9.20", "198.51.100.200", "198.51.100.77"])
        for bad in ({"add_exclusion": "10.0.9.0/24"}, {"add_exclusion": "scanner01"}, {"threshold": 0}, {"threshold": 500}):
            self.assertFalse(se.apply_action(sid, "tune_rule", {"rule_id": RULE, **bad})["ok"], bad)
        self.act(sid, tune(threshold=13))
        self.assertEqual(se.get_state(sid)["state"]["det_rules"][0]["fires"], [])
        self.act(sid, tune(threshold=5))
        self.act(sid, tune(add_exclusion="10.0.9.20"))
        self.assertEqual(se.get_state(sid)["state"]["det_rules"][0]["fires"], ["198.51.100.200", "198.51.100.77"])

    def test_high_threshold_or_disabling_does_not_pass(self):
        slug = "soc-detection-tuning-noisy-rule"
        sid = self.start(slug)
        self.act(sid, ("replay_rule", {"rule_id": RULE}))
        self.act(sid, tune(threshold=13, add_exclusion="10.0.9.20"))
        self.act(sid, ("replay_rule", {"rule_id": RULE}))
        ok, msg = se.validate_soc_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("would fire for nothing", msg)

    def test_log_source_repair_releases_the_backlog_once(self):
        slug = "soc-log-source-silent"
        sid = self.start(slug)
        st = se.get_state(sid)["state"]
        self.assertEqual(st["eng"]["source_status"]["fw-edge"][:6], "silent")
        self.assertFalse([a for a in st["alerts"] if a["id"] == "AL-5601"])
        self.assertFalse(se.apply_action(sid, "configure_log_source", {"name": "fw-edge", "dest_port": 0})["ok"])
        self.act(sid, ("configure_log_source", {"name": "fw-edge", "dest_port": 514}))
        self.act(sid, ("configure_log_source", {"name": "fw-edge", "dest_port": 514}))
        st = se.get_state(sid)["state"]
        self.assertEqual(len([a for a in st["alerts"] if a["id"] == "AL-5601"]), 1)
        self.assertEqual(st["eng"]["source_status"]["dc01-winsec"][:6], "skewed")

    def test_technique_needs_retrieved_evidence_and_a_known_id(self):
        slug = "soc-mitre-technique-mapping"
        sid = self.start(slug)
        res = se.apply_action(sid, "map_technique", {"alert_id": "AL-5701", "technique": "T1566.001", "evidence": ["L-MT01"]})
        self.assertFalse(res["ok"])
        self.act(sid, q("user=h.baker"))
        self.assertFalse(se.apply_action(sid, "map_technique", {"alert_id": "AL-5701", "technique": "T9999", "evidence": ["L-MT01"]})["ok"])
        self.assertTrue(se.apply_action(sid, "map_technique", {"alert_id": "AL-5701", "technique": "T1071.001", "evidence": ["L-MT01"]})["ok"])
        self.assertIn("does not match", self.tasks(sid, slug)["map"]["detail"])

    def test_ordering_and_sequence_rules(self):
        sid = self.start("soc-ransomware-early-shadowcopy")
        self.solve(sid, "soc-ransomware-early-shadowcopy", skip="contain")
        for step in (iso("ws-ops-15"), iso("ws-ops-14"), reset("u.ops14")):
            self.act(sid, step, ok=False)
        ok, msg = se.validate_soc_lab(sid, "soc-ransomware-early-shadowcopy")
        self.assertFalse(ok)
        self.assertIn("first containment", msg)
        sid = self.start("soc-rdp-brute-then-success")
        fix = dict(FIX["soc-rdp-brute-then-success"])
        for step in fix["evidence"] + fix["contain"] + fix["scope"] + fix["handoff"]:
            self.act(sid, step, ok=False)
        self.assertIn("before the scope", se.validate_soc_lab(sid, "soc-rdp-brute-then-success")[1])

    def test_spray_resetting_everyone_fails(self):
        slug = "soc-password-spray-one-success"
        sid = self.start(slug)
        self.solve(sid, slug)
        self.act(sid, reset("user01"), ok=False)
        ok, msg = se.validate_soc_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("user01", msg)

    def test_every_action_the_fixes_use_has_a_console_caller(self):
        api = (FRONTEND / "api" / "soc.js").read_text(encoding="utf-8")
        components = "\n".join(p.read_text(encoding="utf-8") for p in (FRONTEND / "components" / "soc").glob("*.jsx"))
        used = {step[0] for slug in SLUGS for _, steps in FIX[slug] for step in steps}
        for action in sorted(used):
            m = re.search(r"(\w+)\s*\([^)]*\)\s*\{[^}]*?socApi\.action\(sessionId,\s*'%s'" % action, api)
            if m is None:  # engineering actions are called directly through socApi.action in the engineering pages
                self.assertRegex(components, r"""['"]%s['"]""" % action, f"{action} has no caller in the SOC console")
            else:
                self.assertIn(f"socApi.{m.group(1)}(", components, f"{action} has no caller in the SOC console")


_ = (S, soc_eng)
