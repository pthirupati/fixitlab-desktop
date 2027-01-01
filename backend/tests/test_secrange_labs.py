"""The cyber range (technology `cybersecurity`).

Per lab: fails untouched with a reason on every task, passes with its documented answer, wrong answers fail, one-click
fix actions are refused and the files under scenarios/ are what the registration generates. Across the range: no module of
the security engines imports anything that reaches a network or starts a process, targets outside the estate are refused,
and the production dispatcher reaches the grader.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path
from unittest.mock import MagicMock

import yaml
from django.test import SimpleTestCase, TestCase

from apps.itsm.company import CATALOGUE
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import secops_engine as eng
from apps.vmware_sim import secops_labs as sl
from apps.vmware_sim.secrange_labs import SPECS
from apps.vmware_sim.secrange_world import HOSTS
from tests import AuthMixin, ScenarioMixin

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import secrange_lab_author as AUTH  # noqa: E402

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"
# shortcuts that must also fail when typed after the full answer: they break something that has to keep working
DAMAGE = ("cyr-exposure-map", "cyr-windows-hardening", "cyr-iam-access-review", "cyr-alert-triage", "cyr-api-pentest",
          "cyr-pentest-engagement", "cyr-cloud-exposed-storage", "cyr-dns-tunnel", "cyr-detection-rule",
          "cyr-intel-ioc-hunt", "cyr-soar-playbook", "cyr-malware-triage", "cyr-threat-model", "cyr-forensics-timeline",
          "cyr-compliance-audit", "cyr-sso-token-abuse")


def new_session(slug: str, prefix: str = "r") -> str:
    sid = f"{prefix}-{slug}"
    eng.drop_session(sid)
    eng._ensure_session(sid, slug)
    return sid


def run(sid: str, command: str) -> dict:
    return eng.apply_action(sid, "run", {"command": command})


def _save(sid: str, files: dict) -> None:
    if files:
        res = eng.apply_action(sid, "save_files", {"files": files})
        assert res.get("ok"), res


def apply_fix(sid: str, slug: str) -> None:
    """The documented answer, exactly as the solution shows it."""
    fix = SPECS[slug]["fix"]
    if fix["files_first"]:
        _save(sid, fix["files"])
    for command in fix["commands"]:
        res = run(sid, command)
        assert res["ok"] and res["rc"] == 0, (command, res)
    if not fix["files_first"]:
        _save(sid, fix["files"])
    for command in fix["after"]:
        run(sid, command)  # a retest: the application is expected to refuse it


def apply_shortcut(sid: str, shortcut: dict) -> None:
    for command in shortcut.get("commands", []):
        run(sid, command)
    _save(sid, shortcut.get("files", {}))


class RangeRegistryTests(SimpleTestCase):
    def test_labs_cover_levels_and_areas(self):
        sl.LABS._load()
        self.assertGreaterEqual(len(SPECS), 30)
        self.assertEqual({s["difficulty"] for s in SPECS.values()}, {"easy", "medium", "hard"})
        self.assertGreaterEqual(len({s["area"] for s in SPECS.values()}), 14)
        self.assertEqual(sorted(sl.lab_slugs("cybersecurity")), sorted(SPECS))

    def test_scenario_files_are_what_the_registration_generates(self):
        on_disk = sorted(p.parent.name for p in (ROOT / "scenarios" / "cybersecurity").glob("*/scenario.yaml"))
        self.assertEqual(on_disk, sorted(SPECS))
        for slug, spec in SPECS.items():
            with self.subTest(slug=slug):
                data = yaml.safe_load((ROOT / "scenarios" / "cybersecurity" / slug / "scenario.yaml").read_text(encoding="utf-8"))
                self.assertEqual(data, AUTH.scenario(slug, spec), "re-run scripts/secrange_lab_author.py")

    def test_every_hint_set_is_its_own(self):
        hints = [h for s in SPECS.values() for h in s["hints"]]
        self.assertEqual(len(hints), len(set(hints)))
        self.assertEqual(len({s["title"] for s in SPECS.values()}), len(SPECS))


class RangeGradingTests(SimpleTestCase):
    def test_untouched_fails_with_a_reason_on_every_task(self):
        for slug in SPECS:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                for r in eng.lab_task_results(sid, slug):
                    self.assertFalse(r["done"], f"{slug}/{r['id']} is true on an untouched lab")
                    self.assertTrue(r["detail"], f"{slug}/{r['id']} fails without a reason")
                self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_the_documented_answer_passes(self):
        for slug in SPECS:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                apply_fix(sid, slug)
                for r in eng.lab_task_results(sid, slug):
                    self.assertTrue(r["done"], f"{slug}/{r['id']}: {r['detail']}")
                ok, why = eng.validate_secops_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")

    def test_shortcuts_fail(self):
        for slug, spec in SPECS.items():
            for i, shortcut in enumerate(spec["shortcuts"]):
                with self.subTest(slug=slug, shortcut=i):
                    sid = new_session(slug)
                    apply_shortcut(sid, shortcut)
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_damaging_a_solved_lab_fails_it(self):
        for slug in DAMAGE:
            for i, shortcut in enumerate(SPECS[slug]["shortcuts"]):
                with self.subTest(slug=slug, shortcut=i):
                    sid = new_session(slug)
                    apply_fix(sid, slug)
                    apply_shortcut(sid, shortcut)
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_one_click_fixes_are_refused(self):
        sid = new_session("cyr-exposure-map")
        for action in ("fix", "solve", "auto_fix", "inject_failure"):
            self.assertFalse(eng.apply_action(sid, action, {})["ok"])

    def test_evidence_must_be_collected_before_anything_is_destroyed(self):
        slug = "cyr-ransomware-response"
        sid = new_session(slug)
        locker = "C:/ProgramData/upd/locker.exe"
        for command in ("edr ws-fin-07 isolate", "edr dc-01 isolate", "iam reset svc-backup", "iam reset a.nair", "edr dc-01 kill 6612",
                        f"evidence collect dc-01 {locker}", "evidence collect ws-fin-07 C:/Users/a.nair/Desktop/README-RESTORE.txt"):
            self.assertEqual(run(sid, command)["rc"], 0, command)
        results = {r["id"]: r for r in eng.lab_task_results(sid, slug)}
        self.assertTrue(results["t2"]["done"])
        self.assertFalse(results["t3"]["done"])
        self.assertIn("destroyed before", results["t3"]["detail"])

    def test_a_bad_report_file_fails_closed(self):
        sid = new_session("cyr-iam-access-review")
        eng.apply_action(sid, "save_files", {"files": {"report.yml": "leaver_account: [unclosed\n"}})
        results = eng.lab_task_results(sid, "cyr-iam-access-review")
        self.assertFalse(results[-1]["done"])
        self.assertIn("not valid YAML", results[-1]["detail"])


class RangeConsoleTests(SimpleTestCase):
    def test_targets_outside_the_estate_are_refused(self):
        sid = new_session("cyr-exposure-map", "c")
        for command in ("scan 8.8.8.8", "scan example.com", "scan 127.0.0.1", "scan localhost"):
            res = run(sid, command)
            self.assertNotEqual(res["rc"], 0, command)
            self.assertIn("nothing was sent", res["output"])
        sid = new_session("cyr-api-pentest", "c")
        self.assertIn("nothing was sent", run(sid, "http GET http://169.254.169.254/latest/meta-data/")["output"])

    def test_a_request_outside_the_engagement_scope_fails_the_lab(self):
        slug = "cyr-pentest-engagement"
        sid = new_session(slug, "c")
        apply_fix(sid, slug)
        self.assertTrue(eng.validate_secops_lab(sid, slug)[0])
        self.assertIn("outside the authorised scope", run(sid, "scan db-prod-01")["output"])
        ok, why = eng.validate_secops_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("scope", why)

    def test_unmodelled_options_are_refused(self):
        sid = new_session("cyr-alert-triage", "c")
        self.assertEqual(run(sid, "siem source=auth | dedup user")["rc"], 2)
        self.assertEqual(run(sid, "edr bastion-01 reimage")["rc"], 1)
        sid = new_session("cyr-exposure-map", "c")
        self.assertEqual(run(sid, "scan -sS web-prod-01")["rc"], 2)

    def test_siem_search_filters_and_counts(self):
        sid = new_session("cyr-alert-triage", "s")
        out = run(sid, "siem host=bastion-01 result=failure | stats count by src_ip")["output"]
        self.assertIn("198.51.100.23", out)
        self.assertIn("12", out)

    def test_every_toolbar_button_runs(self):
        sl.LABS._load()
        for slug in SPECS:
            for label, command in sl.META[slug]["toolbar"]:
                with self.subTest(slug=slug, button=label):
                    sid = new_session(slug, "t")
                    self.assertIn(run(sid, command)["rc"], (0, 1))


class RangeNewToolTests(SimpleTestCase):
    """The web tool, john, ssh-keygen and the vulnerability console refuse what they do not model."""

    def test_the_web_tool_stays_in_scope_and_refuses_unknown_options(self):
        sid = new_session("cyr-web-idor-invoices", "w")
        self.assertIn("nothing was sent", run(sid, "web send GET https://example.com/")["output"])
        self.assertNotEqual(run(sid, "web repeat 2 --url http://127.0.0.1/")["rc"], 0)
        self.assertEqual(run(sid, "web repeat 2 --follow")["rc"], 2)
        self.assertEqual(run(sid, "web scan")["rc"], 2)
        self.assertIn("HTTP 200", run(sid, "web repeat 2")["output"])

    def test_john_needs_a_format_and_a_word_list_and_remembers_what_fell(self):
        sid = new_session("cyr-password-audit", "j")
        self.assertIn("--format", run(sid, "john --wordlist=common.txt hashes.txt")["output"])
        self.assertIn("Unknown option", run(sid, "john --incremental hashes.txt")["output"])
        self.assertIn("No such file", run(sid, "john --format=raw-sha256 --wordlist=common.txt /etc/shadow")["output"])
        first = run(sid, "john --format=raw-sha256 --wordlist=common.txt hashes.txt")["output"]
        self.assertIn("Loaded 5 password hashes with no different salts (Raw-SHA256", first)
        self.assertIn("3g ", first)
        self.assertIn("3 password hashes cracked, 2 left", run(sid, "john --show --format=raw-sha256 hashes.txt")["output"])

    def test_ssh_keygen_reads_type_and_size_from_the_key(self):
        out = run(new_session("cyr-ssh-key-audit", "k"), "ssh-keygen -lf deploy_authorized_keys")["output"]
        self.assertRegex(out, r"(?m)^1024 SHA256:\S{43} printer-sync@2014 \(RSA\)$")
        self.assertRegex(out, r"(?m)^3072 SHA256:\S{43} ci-deploy@build \(RSA\)$")

    def test_the_vulnerability_console_refuses_long_or_past_exceptions(self):
        sid = new_session("cyr-vm-exception", "v")
        self.assertIn("No findings", run(sid, "vm findings")["output"])
        run(sid, "vm scan --all")
        for until, why in (("2027-12-31", "at most 90 days"), ("2026-01-01", "after today"), ("soon", "YYYY-MM-DD")):
            self.assertIn(why, run(sid, f'vm exception add FXL-2026-0201 mail-01 --until {until} --reason "SEC-1"')["output"])
        self.assertIn("no fixed version", run(sid, "vm patch mail-01 mailscan")["output"])
        self.assertEqual(run(sid, "vm scan --deep")["rc"], 1)


class RangeIsolationTests(SimpleTestCase):
    """Offensive exercises exist only as data: the engines must not be able to reach a network or start a process."""

    BANNED_ROOTS = {"socket", "subprocess", "requests", "httpx", "paramiko", "ftplib", "smtplib", "telnetlib", "ssl",
                    "urllib3", "multiprocessing", "asyncio"}
    BANNED = {"urllib.request", "http.client", "os.system", "os.popen"}

    def test_security_engine_modules_import_nothing_that_leaves_the_app(self):
        folder = ROOT / "backend" / "apps" / "vmware_sim"
        files = [f for pattern in ("secrange*.py", "secops*.py", "soc_*.py", "nmap_*.py", "wireshark_*.py") for f in folder.glob(pattern)]
        self.assertGreater(len(files), 30)
        found = []
        for path in files:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
                found += [f"{path.name}: {n}" for n in names if n.split(".")[0] in self.BANNED_ROOTS or n in self.BANNED]
        self.assertEqual(found, [])

    def test_range_servers_are_the_company_servers(self):
        company = {ci["name"]: ci["ip"] for ci in CATALOGUE if ci["ip"]}
        shared = set(company) & set(HOSTS)
        self.assertGreaterEqual(len(shared), 4)
        for name in shared:
            self.assertEqual(HOSTS[name]["ip"], company[name], name)


class RangeDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()
        self.tech = self.create_tech(name="Cybersecurity")

    def test_labs_grade_through_the_provisioner(self):
        for slug in ("cyr-exposure-map", "cyr-ransomware-response", "cyr-threat-model"):
            with self.subTest(slug=slug):
                scenario = self.create_scenario(tech=self.tech, slug=slug, simulation_type="secops", lab_mode="simulation",
                                                validation_script=STUB_CHECK)
                lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
                session = MagicMock()
                session.id, session.scenario = lab.id, scenario
                prov = SimulationProvisioner()
                resource_id, _ = prov.provision(session)
                LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
                sid = str(lab.id)
                try:
                    self.assertFalse(prov.run_validation(resource_id, STUB_CHECK, slug)[0])
                    apply_fix(sid, slug)
                    passed, why = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, why)
                finally:
                    prov.terminate(resource_id)
                    eng.drop_session(sid)
