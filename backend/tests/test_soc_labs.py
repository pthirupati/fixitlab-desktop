"""SOC / SIEM labs: each is graded on the analyst's recorded work (dispositions, cited evidence, containment, the outages it
caused, case notes), cannot be passed by a shortcut or by another lab's fix, fails when containment hits a critical asset,
and every control its fix uses exists in the console UI."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import soc_engine as se
from apps.vmware_sim import soc_labs

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "soc-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

S = "A summary that says what happened, what was done and what was verified."
C2, C2D = "203.0.113.55", "evil-c2.example"


def q(query):
    return ("search_logs", {"query": query})


def disp(alert_id, d, attack, evidence):
    return ("set_disposition", {"alert_id": alert_id, "disposition": d, "attack_type": attack, "evidence": evidence})


def close(alert_id, resolution):
    return ("close_incident", {"alert_id": alert_id, "resolution": resolution, "summary": S})


def esc(alert_id, severity, owner):
    return ("escalate_incident", {"alert_id": alert_id, "severity": severity, "owner": owner})


def note(text, evidence, case="CASE-1001"):
    return ("add_case_note", {"case_id": case, "text": text, "evidence": evidence})


def case(title, alerts):
    return ("create_case", {"title": title, "alert_ids": alerts})


def scope(hosts, accounts=(), iocs=(), case_id="CASE-1001"):
    return ("set_case_scope", {"case_id": case_id, "hosts": list(hosts), "accounts": list(accounts), "iocs": list(iocs)})


def iso(h):
    return ("quarantine_host", {"asset": h})


def block(ip):
    return ("block_ip", {"ip": ip})


SPRAY = ["203.0.113.40", "203.0.113.41", "203.0.113.42"]
# The documented fix for each lab: (task id it completes, [actions in the order an analyst would do them]).
FIX = {
    "soc-false-positive-vuln-scanner": [
        ("evidence", [q("source=ChangeCal"), q("source=IDS"), q("src_ip=198.51.100.77"), q("src_ip=10.0.9.20")]),
        ("judge-internal", [disp("AL-2001", "false_positive", "none", ["L-CHG1"])]),
        ("judge-external", [disp("AL-2002", "true_positive", "reconnaissance", ["L-X01", "L-X20"]), block("198.51.100.77")]),
        ("close", [close("AL-2001", "false_positive"), close("AL-2002", "contained")]),
    ],
    "soc-escalate-critical-alert": [
        ("evidence", [q("host=ws-finance-07")]),
        ("judge", [disp("AL-1003", "true_positive", "malware_c2", ["L-E01", "L-E02"])]),
        ("escalate", [esc("AL-1003", "critical", "ir-tier2")]),
        ("case", [disp("AL-1001", "true_positive", "malware_c2", ["L-E01"]), case("C2 on the finance workstation", ["AL-1001", "AL-1003"]),
                  note("Initial access: Word spawned encoded PowerShell.", ["L-E01"]),
                  note("Data left the network: 48 MB upload to the C2.", ["L-E09", "L-E10"])]),
    ],
    "soc-brute-force-block-ip": [
        ("evidence", [q("src_ip=198.51.100.23")]),
        ("classify", [disp("AL-1002", "true_positive", "brute_force", ["L-B01", "L-B02"])]),
        ("block", [block("198.51.100.23"), q("src_ip=198.51.100.23 outcome=success")]),
        ("close", [close("AL-1002", "contained")]),
    ],
    "soc-bruteforce-vs-spray": [
        ("evidence", [q("src_ip=198.51.100.23"), q("src_ip=203.0.113.40 OR src_ip=203.0.113.41 OR src_ip=203.0.113.42"), q("source=MFA")]),
        ("classify", [disp("AL-6001", "true_positive", "brute_force", ["L-BF001", "L-BF002"]),
                      disp("AL-6002", "true_positive", "password_spray", ["L-SP001", "L-SP-OK", "L-SP-MFA"])]),
        ("contain", [block("198.51.100.23")] + [block(i) for i in SPRAY] + [("reset_credentials", {"user": "m.rivera"})]),
        ("handoff", [esc("AL-6002", "high", "identity-team"), close("AL-6001", "contained")]),
    ],
    "soc-phishing-credential-harvest": [
        ("scope", [q("msgid=M-101 OR msgid=M-102"), q("event=POST")]),
        ("judge", [disp("AL-7001", "true_positive", "phishing", ["L-MG01", "L-PX04"])]),
        ("remove", [("purge_email", {"message_id": "M-101"}), ("purge_email", {"message_id": "M-102"}),
                    ("block_domain", {"domain": "micros0ft-helpdesk.example"}), ("block_domain", {"domain": "micr0soft-helpdesk.example"})]),
        ("people", [("reset_credentials", {"user": "carol"}), ("reset_credentials", {"user": "grace"}), esc("AL-7001", "high", "identity-team")]),
    ],
    "soc-threat-hunt-attacker-ip": [
        ("hunt", [q(f"dst_ip={C2}"), q(f"domain={C2D}"), q("sha256=a1b2c3d4e5f67890")]),
        ("scope", [case("C2 campaign hunt", ["AL-1003"]), scope(["ws-finance-07", "ws-hr-03", "ws-eng-12"], iocs=[C2, C2D, "a1b2c3d4e5f67890"])]),
        ("contain", [iso("ws-finance-07"), iso("ws-hr-03"), iso("ws-eng-12"), block(C2), ("block_domain", {"domain": C2D})]),
        ("handoff", [disp("AL-1003", "true_positive", "malware_c2", ["L-H01"]), esc("AL-1003", "critical", "ir-tier2")]),
    ],
    "soc-execute-containment-playbook": [
        ("evidence", [q("host=ws-legal-02"), q("host=ws-hr-03")]),
        ("judge", [disp("AL-3001", "true_positive", "credential_theft", ["L-P01", "L-P03"]),
                   disp("AL-3002", "benign_true_positive", "none", ["L-Q02"])]),
        ("playbook", [("run_playbook", {"playbook_id": "pb-malware-contain", "target": "ws-legal-02"}), ("reset_credentials", {"user": "l.moreau"})]),
        ("close", [close("AL-3001", "contained"), close("AL-3002", "benign")]),
    ],
    "soc-ransomware-quarantine": [
        ("source", [q("host=fs01"), q("host=ws-hr-03")]),
        ("judge", [disp("AL-5001", "true_positive", "ransomware", ["L-R01", "L-R04"])]),
        ("contain", [iso("ws-hr-03"), ("disable_account", {"user": "hr.clerk"})]),
        ("handoff", [esc("AL-5001", "critical", "ir-tier2")]),
    ],
    "soc-red-vs-blue-dual-containment": [
        ("evidence", [q("host=web01"), q("host=ws-finance-07")]),
        ("judge", [disp("AL-1002", "true_positive", "brute_force", ["L-V41", "L-V42"]), disp("AL-1003", "true_positive", "malware_c2", ["L-W01", "L-W02"])]),
        ("vector-ssh", [block("198.51.100.23"), ("reset_credentials", {"user": "deploy"})]),
        ("vector-phish", [iso("ws-finance-07"), block(C2), esc("AL-1002", "critical", "ir-tier2"), esc("AL-1003", "critical", "ir-tier2")]),
    ],
    "soc-lateral-movement-psexec": [
        ("trace", [q("user=jdoe"), q("event=7045"), q("source=ChangeCal")]),
        ("judge", [disp("AL-8001", "true_positive", "lateral_movement", ["L-M03", "L-M04"]), disp("AL-8002", "benign_true_positive", "none", ["L-B02"])]),
        ("scope", [case("PsExec lateral movement from ws-eng-12", ["AL-8001"]), scope(["ws-eng-12", "app-build-02"], accounts=["jdoe"]),
                   note("Service install by jdoe from the engineering workstation.", ["L-M04"])]),
        ("contain", [iso("ws-eng-12"), iso("app-build-02"), ("disable_account", {"user": "jdoe"}), esc("AL-8001", "high", "ir-tier2")]),
    ],
    "soc-contain-c2-critical-erp": [
        ("evidence", [q("host=erp-app-02")]),
        ("judge", [disp("AL-9001", "true_positive", "malware_c2", ["L-C01", "L-C02"])]),
        ("contain", [block(C2), ("block_domain", {"domain": C2D})]),
        ("handoff", [case("C2 beacon on the ERP server", ["AL-9001"]), note("Not isolated: finance-close freeze, no exfiltration seen.", ["L-C10", "L-C09"]),
                     esc("AL-9001", "critical", "ir-tier2")]),
    ],
    "soc-case-timeline-closure": [
        ("verify", [q("host=ws-finance-07")]),
        ("timeline", [note("Initial access: Word spawned encoded PowerShell as a.chen.", ["L-K01"]),
                      note("Command and control: beacons to the C2 until isolation.", ["L-K02", "L-K05"]),
                      note("Verified: denied attempts only and no child processes since isolation.", ["L-K07", "L-K09"])]),
        ("scope", [scope(["ws-finance-07"], accounts=["a.chen"], iocs=[C2, C2D]), ("reset_credentials", {"user": "a.chen"})]),
        ("close", [close("AL-1102", "contained"), ("close_case", {"case_id": "CASE-1001", "resolution": "contained", "summary": S})]),
    ],
}
# One action per lab that is collateral damage: the lab must fail even though every task is done.
COLLATERAL = {
    "soc-false-positive-vuln-scanner": (iso("scanner01"), "scanner01"),
    "soc-escalate-critical-alert": (iso("db01"), "db01"),
    "soc-brute-force-block-ip": (block("10.0.0.9"), "10.0.0.9"),
    "soc-bruteforce-vs-spray": (block("192.0.2.10"), "192.0.2.10"),
    "soc-phishing-credential-harvest": (("purge_email", {"message_id": "M-103"}), "M-103"),
    "soc-threat-hunt-attacker-ip": (iso("ws-legal-02"), "ws-legal-02"),
    "soc-execute-containment-playbook": (iso("ws-hr-03"), "ws-hr-03"),
    "soc-ransomware-quarantine": (iso("fs01"), "fs01"),
    "soc-red-vs-blue-dual-containment": (("disable_account", {"user": "deploy"}), "deploy"),
    "soc-lateral-movement-psexec": (iso("dc01"), "dc01"),
    "soc-contain-c2-critical-erp": (iso("erp-app-02"), "erp-app-02"),
    "soc-case-timeline-closure": (iso("db01"), "db01"),
}
SLUGS = sorted(FIX)


@override_settings(CACHES=LOCMEM_CACHE)
class SocLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        se.get_state(sid, slug)
        res = se.apply_action(sid, "login", {"user": "analyst"})
        self.assertTrue(res["ok"], res)
        return sid

    def act(self, sid, step, ok=True):
        action, payload = step
        res = se.apply_action(sid, action, payload)
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} -> {res}")
        return res

    def solve(self, sid, slug, skip=None):
        for task_id, steps in FIX[slug]:
            if task_id == skip:
                continue
            for step in steps:
                self.act(sid, step)

    def tasks(self, sid, slug):
        return {t["id"]: t for t in se.lab_task_results(sid, slug)}

    def test_every_lab_has_a_fix_and_enough_tasks(self):
        soc_labs.LABS._load()
        from apps.vmware_sim import soc_labs_more
        self.assertEqual(sorted(s for s in soc_labs.LABS.labs if s not in soc_labs_more.SOC_MORE_SLUGS), SLUGS)
        for slug in SLUGS:
            ids = [t[0] for t in soc_labs.LABS.labs[slug]["tasks"]]
            self.assertGreaterEqual(len(ids), 3, slug)
            self.assertEqual(ids, [t for t, _ in FIX[slug]], slug)
            self.assertTrue(soc_labs.LABS.labs[slug]["constraints"], slug)
            self.assertTrue(soc_labs.LABS.labs[slug]["limitations"], slug)

    def test_untouched_lab_fails_with_a_reason_and_last_task_not_done(self):
        for slug in SLUGS:
            sid = self.start(slug)
            ok, msg = se.validate_soc_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg, slug)
            tasks = se.lab_task_results(sid, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            self.assertFalse(se.get_state(sid, slug)["state"]["broken"], slug)

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SLUGS:
            sid = self.start(slug)
            self.solve(sid, slug)
            ok, msg = se.validate_soc_lab(sid, slug)
            self.assertTrue(ok, f"{slug}: {msg}")
            self.assertTrue(all(t["done"] for t in se.lab_task_results(sid, slug)), slug)

    def test_each_task_flips_when_its_own_steps_are_done(self):
        for slug in SLUGS:
            sid = self.start(slug)
            for task_id, steps in FIX[slug]:
                self.assertFalse(self.tasks(sid, slug)[task_id]["done"], f"{slug}:{task_id} was done before it was worked")
                for step in steps:
                    self.act(sid, step)
                self.assertTrue(self.tasks(sid, slug)[task_id]["done"], f"{slug}:{task_id} {self.tasks(sid, slug)[task_id]['detail']}")

    def test_skipping_any_task_fails_the_lab(self):
        for slug in SLUGS:
            for task_id, _ in FIX[slug]:
                sid = self.start(slug)
                for tid, steps in FIX[slug]:
                    if tid == task_id:
                        continue
                    for step in steps:
                        self.act(sid, step, ok=False)  # a later step may be refused: its prerequisite was skipped
                ok, msg = se.validate_soc_lab(sid, slug)
                self.assertFalse(ok, f"{slug} passed without task {task_id}")

    def test_collateral_damage_fails_the_constraint(self):
        for slug in SLUGS:
            sid = self.start(slug)
            self.solve(sid, slug)
            step, needle = COLLATERAL[slug]
            self.act(sid, step, ok=False)
            ok, msg = se.validate_soc_lab(sid, slug)
            self.assertFalse(ok, f"{slug}: collateral {step} did not fail the lab")
            self.assertIn(needle, msg, slug)

    def test_collateral_before_the_fix_still_counts(self):
        sid = self.start("soc-ransomware-quarantine")
        res = self.act(sid, iso("fs01"))
        self.assertIn("went down", res["message"])
        self.act(sid, ("unquarantine_host", {"asset": "fs01"}))
        self.solve(sid, "soc-ransomware-quarantine")
        ok, msg = se.validate_soc_lab(sid, "soc-ransomware-quarantine")
        self.assertFalse(ok)
        self.assertIn("fs01", msg)
        self.assertTrue(se.get_state(sid, "soc-ransomware-quarantine")["state"]["outages"])

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                sid = self.start(slug)
                for _, steps in FIX[other]:
                    for step in steps:
                        self.act(sid, step, ok=False)
                ok, _ = se.validate_soc_lab(sid, slug)
                self.assertFalse(ok, f"the fix for {other} passed {slug}")

    def test_one_click_shortcuts_and_guesses_are_refused(self):
        sid = self.start("soc-escalate-critical-alert")
        refuse = [("mark_vuln_fixed", {"id": "x"}), ("acknowledge_alert", {}), ("quarantine_host", {}), ("block_ip", {}), ("run_playbook", {"playbook_id": "pb-malware-contain"}),
                  ("escalate_incident", {"alert_id": "AL-1003", "severity": "critical", "owner": "ir-tier2"}),
                  ("set_disposition", {"alert_id": "AL-1003", "disposition": "true_positive", "attack_type": "malware_c2", "evidence": []}),
                  ("set_disposition", {"alert_id": "AL-1003", "disposition": "true_positive", "attack_type": "malware_c2", "evidence": ["L-E01"]}),
                  ("close_incident", {"alert_id": "AL-1003", "resolution": "contained", "summary": S}),
                  ("close_incident", {"alert_id": "AL-1003"})]
        for action, payload in refuse:
            res = se.apply_action(sid, action, payload)
            self.assertFalse(res.get("ok"), f"{action} {payload} was accepted: {res}")
        self.assertFalse(se.get_state(sid, "soc-escalate-critical-alert")["state"]["alerts"][1].get("disposition"))

    def test_evidence_must_have_been_retrieved_and_wrong_answers_do_not_pass(self):
        slug = "soc-escalate-critical-alert"
        sid = self.start(slug)
        self.act(sid, q("host=ws-finance-07"))
        self.act(sid, disp("AL-1003", "false_positive", "none", ["L-E01"]))
        self.assertIn("does not match", self.tasks(sid, slug)["judge"]["detail"])
        self.act(sid, disp("AL-1003", "true_positive", "malware_c2", ["L-E02"]))
        self.assertIn("every source", self.tasks(sid, slug)["judge"]["detail"])
        res = se.apply_action(sid, "escalate_incident", {"alert_id": "AL-1003", "severity": "bogus", "owner": "ir-tier2"})
        self.assertFalse(res["ok"])
        self.act(sid, disp("AL-1003", "true_positive", "malware_c2", ["L-E01", "L-E02"]))
        self.act(sid, esc("AL-1003", "high", "ir-tier2"))
        self.assertIn("severity", self.tasks(sid, slug)["escalate"]["detail"])

    def test_false_positive_cannot_be_escalated(self):
        sid = self.start("soc-false-positive-vuln-scanner")
        self.act(sid, q("source=ChangeCal"))
        self.act(sid, disp("AL-2001", "false_positive", "none", ["L-CHG1"]))
        res = se.apply_action(sid, "escalate_incident", {"alert_id": "AL-2001", "severity": "low", "owner": "soc-tier1"})
        self.assertFalse(res["ok"])
        self.assertIn("false positive", res["error"])

    def test_isolating_a_critical_asset_reports_the_outage(self):
        sid = self.start("soc-contain-c2-critical-erp")
        res = self.act(sid, iso("erp-app-02"))
        self.assertIn("ERP finance close", res["message"])
        state = se.get_state(sid, "soc-contain-c2-critical-erp")["state"]
        self.assertEqual([o["service"] for o in state["outages"]], ["erp-close"])
        self.assertEqual(next(s for s in state["services"] if s["id"] == "erp-close")["status"], "down")

    def test_hidden_answers_are_not_in_the_state_sent_to_the_browser(self):
        import json
        for slug in SLUGS:
            blob = json.dumps(se.get_state(str(uuid.uuid4()), slug)["state"])
            self.assertNotIn('"truth"', blob)

    def test_closure_criteria_are_enforced(self):
        slug = "soc-case-timeline-closure"
        sid = self.start(slug)
        res = se.apply_action(sid, "close_case", {"case_id": "CASE-1001", "resolution": "contained", "summary": S})
        self.assertFalse(res["ok"])
        self.assertIn("INC-1001", res["error"])
        res = se.apply_action(sid, "close_incident", {"alert_id": "AL-1102", "resolution": "false_positive", "summary": S})
        self.assertFalse(res["ok"])

    def test_log_ids_are_unique_and_search_is_recorded(self):
        for slug in SLUGS:
            rows = se.get_state(str(uuid.uuid4()), slug)["state"]["log_index"]
            ids = [r["id"] for r in rows]
            self.assertEqual(len(ids), len(set(ids)), slug)
        sid = self.start("soc-brute-force-block-ip")
        res = self.act(sid, q("src_ip=198.51.100.23 | stats count by user"))
        self.assertEqual(se.get_state(sid, "soc-brute-force-block-ip")["state"]["seen_logs"], [])
        self.assertTrue(res["results"])

    def test_every_action_the_fixes_use_has_a_console_caller(self):
        api = (FRONTEND / "api" / "soc.js").read_text(encoding="utf-8")
        components = "\n".join(p.read_text(encoding="utf-8") for p in (FRONTEND / "components" / "soc").glob("*.jsx"))
        used = {step[0] for slug in SLUGS for _, steps in FIX[slug] for step in steps}
        for action in sorted(used):
            m = re.search(r"(\w+)\s*\([^)]*\)\s*\{[^}]*?socApi\.action\(sessionId,\s*'%s'" % action, api)
            self.assertIsNotNone(m, f"{action} has no socApi method")
            self.assertIn(f"socApi.{m.group(1)}(", components, f"{action} ({m.group(1)}) has no caller in the SOC console")
        self.assertIn("SimLabTasksPanel", components)
        self.assertIn('testPrefix="soc"', components)
