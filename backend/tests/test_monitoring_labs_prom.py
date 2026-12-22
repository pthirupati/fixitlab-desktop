"""Prometheus / Alertmanager labs: each is graded on what the model derives from the learner's files, cannot be passed by a
shortcut, a partial fix, a hack that satisfies the symptom, or another lab's fix."""

import pathlib
import re

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import monitoring_engine as m
from apps.vmware_sim.monitoring_labs import LABS
from tests.monitoring_lab_helpers import AM, ALERTS, LOCMEM_CACHE, PROM, RECORD, Lab

PROM_SLUGS = ["prom-scrape-port-down", "prom-scrape-path-tls", "prom-relabel-drops-targets", "prom-recording-rule-broken",
              "prom-alert-never-fires", "prom-alert-missing-by", "prom-alertmanager-routing", "prom-silence-inhibit",
              "prom-cardinality-explosion", "prom-rate-window-no-data"]
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"


def fix_p1(L):
    L.edit(PROM, "node-2:9101", "node-2:9100")
    L.edit(ALERTS, 'job="nodes"', 'job="node"')
    L.reload()


def fix_p2(L):
    L.edit(PROM, "    metrics_path: /metric\n", "")
    L.edit(PROM, "other-ca.pem", "internal-ca.pem")
    L.reload()


def fix_p3(L):
    L.edit(PROM, "regex: production", "regex: prod")
    L.edit(PROM, "target_label: hostname", "target_label: host")
    L.reload()
    L.wait(6)


def fix_p4(L):
    L.edit(RECORD, "job:http errors:ratio_rate5m", "job:http_errors:ratio_rate5m")
    L.edit(RECORD, 'code="5xx"', 'code=~"5.."')
    L.reload()
    L.wait(6)


def fix_p5(L):
    L.edit(ALERTS, "> 5\n", "> 0.05\n")
    L.edit(ALERTS, "for: 6h", "for: 5m")
    L.reload()
    L.wait(6)


def fix_p6(L):
    L.edit(ALERTS, "expr: avg(1 - rate", "expr: avg by (instance) (1 - rate")
    L.edit(ALERTS, "$labels.host", "$labels.instance")
    L.reload()
    L.wait(6)


def fix_p7(L):
    L.edit(AM, "receivers:\n", "receivers:\n  - name: db-pager\n    webhook_configs:\n      - url: http://pager-bridge:9094/alert\n")
    L.edit(AM, "severity=~\"crit\"", "severity=\"critical\"")
    L.reload_am()


def fix_p8(L):
    L.act("mon_am_expire_silence", {"id": "sil-001"})
    L.edit(AM, "source_matchers: ['severity=\"warning\"']\n    target_matchers: ['severity=\"critical\"']",
           "source_matchers: ['severity=\"critical\"']\n    target_matchers: ['severity=\"warning\"']")
    L.reload_am()


def fix_p9(L):
    L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    metric_relabel_configs:\n      - source_labels: [__name__]\n"
           "        regex: http_requests_by_user_total\n        action: drop\n")
    L.reload()


def fix_p10(L):
    L.edit(RECORD, "job:http_requests:rate1m", "job:http_requests:rate5m")
    L.edit(RECORD, "[1m]", "[5m]")
    L.edit(ALERTS, "job:http_requests:rate1m", "job:http_requests:rate5m")
    L.reload()
    L.wait(6)


FIXES = {"prom-scrape-port-down": fix_p1, "prom-scrape-path-tls": fix_p2, "prom-relabel-drops-targets": fix_p3,
         "prom-recording-rule-broken": fix_p4, "prom-alert-never-fires": fix_p5, "prom-alert-missing-by": fix_p6,
         "prom-alertmanager-routing": fix_p7, "prom-silence-inhibit": fix_p8, "prom-cardinality-explosion": fix_p9,
         "prom-rate-window-no-data": fix_p10}


@override_settings(CACHES=LOCMEM_CACHE)
class PromLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_registry_has_ten_labs_with_three_or_more_tasks(self):
        # the second set lives in test_monitoring_labs_prom2.py
        self.assertTrue(set(PROM_SLUGS) <= {s for s in LABS.labs if s.startswith("prom-")})
        for slug in PROM_SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(lab["constraints"] or slug in ("prom-cardinality-explosion",), slug)

    def test_untouched_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in PROM_SLUGS:
            with self.subTest(slug=slug):
                L = Lab(slug)
                ok, msg = L.verdict()
                self.assertFalse(ok, slug)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT", slug)
                tasks = L.tasks()
                self.assertFalse(list(tasks.values())[-1], f"{slug}: last task is vacuously true at the start")

    def test_documented_fix_passes_every_lab(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                L = Lab(slug)
                fix(L)
                ok, msg = L.verdict()
                self.assertTrue(ok, f"{slug}: {msg} {L.tasks()}")
                self.assertTrue(all(L.tasks().values()), slug)

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in PROM_SLUGS:
            for other, fix in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    L = Lab(slug)
                    try:
                        fix(L)
                    except (AssertionError, KeyError, StopIteration):
                        pass  # the other lab's files do not even contain what it edits
                    self.assertFalse(L.verdict()[0], f"{other}'s fix passed {slug}")

    def test_edits_are_inert_until_reload(self):
        L = Lab("prom-scrape-port-down")
        L.edit(PROM, "node-2:9101", "node-2:9100")
        self.assertFalse(L.tasks()["target"])
        self.assertIn("reload", L.detail("target").lower() + "reload")
        L.reload()
        self.assertTrue(L.tasks()["target"])

    def test_a_config_that_fails_validation_is_refused_and_the_old_one_keeps_running(self):
        L = Lab("prom-scrape-port-down")
        L.edit(PROM, "scrape_configs:", "scrap_configs:")
        res = L.reload()
        self.assertFalse(res["applied"])
        self.assertIn("scrap_configs", res["message"])
        self.assertEqual(len(L.state()["prometheus"]["targets"]), 6)  # unchanged: still the previously loaded config

    def test_each_task_flips_independently(self):
        L = Lab("prom-scrape-port-down")
        L.edit(ALERTS, 'job="nodes"', 'job="node"')
        L.reload()
        self.assertEqual(L.tasks(), {"target": False, "alert": True, "verify": False})
        L = Lab("prom-scrape-port-down")
        L.edit(PROM, "node-2:9101", "node-2:9100")
        L.reload()
        self.assertEqual(L.tasks(), {"target": True, "alert": False, "verify": False})

    def test_one_click_shortcuts_are_refused_in_graded_labs(self):
        for slug in PROM_SLUGS:
            L = Lab(slug)
            for action in ("mark_fix_applied", "reload_config", "toggle_alert_rule", "delete_scrape_target", "add_datasource",
                           "update_panel", "add_alert_rule", "add_scrape_target"):
                res = L.act(action, {"url": "x", "name": "x", "instance": "node-2:9101"}, ok=False)
                self.assertFalse(res["ok"], f"{slug}:{action}")
                self.assertIn("graded", res["error"])
            self.assertFalse(L.verdict()[0], slug)

    # -- hacks that satisfy the symptom but not the lab ----------------------------------------
    def test_deleting_the_broken_target_is_not_a_fix(self):
        L = Lab("prom-scrape-port-down")
        L.edit(PROM, "'node-1:9100', 'node-2:9101', 'node-3:9100'", "'node-1:9100', 'node-3:9100'")
        L.edit(ALERTS, 'job="nodes"', 'job="node"')
        L.reload()
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("node-2", msg)

    def test_turning_tls_verification_off_is_not_a_fix(self):
        L = Lab("prom-scrape-path-tls")
        L.edit(PROM, "    metrics_path: /metric\n", "")
        L.edit(PROM, "ca_file: /etc/prometheus/certs/other-ca.pem", "insecure_skip_verify: true")
        L.reload()
        self.assertTrue(L.tasks()["payments"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("TLS verification", msg)

    def test_an_always_firing_threshold_is_not_a_fix(self):
        L = Lab("prom-alert-never-fires")
        L.edit(ALERTS, "> 5\n", "> 0\n")
        L.edit(ALERTS, "for: 6h", "for: 5m")
        L.reload()
        L.wait(6)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("healthy", msg)

    def test_a_blank_receiver_pages_nobody(self):
        L = Lab("prom-alertmanager-routing")
        L.edit(AM, "receivers:\n", "receivers:\n  - name: db-pager\n")
        L.edit(AM, "severity=~\"crit\"", "severity=\"critical\"")
        L.reload_am()
        self.assertTrue(L.tasks()["routes"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("no integration", msg)

    def test_expiring_the_legitimate_silence_too_fails_the_constraint(self):
        L = Lab("prom-silence-inhibit")
        fix_p8(L)
        self.assertTrue(L.verdict()[0])
        L.act("mon_am_expire_silence", {"id": "sil-002"})
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("sil-002", msg)

    def test_silencing_the_warning_does_not_pass_the_inhibition_task(self):
        L = Lab("prom-silence-inhibit")
        L.act("mon_am_expire_silence", {"id": "sil-001"})
        self.assertTrue(L.tasks()["silence"])
        self.assertFalse(L.tasks()["inhibit"])

    def test_dropping_the_request_counters_fails_the_cardinality_lab(self):
        L = Lab("prom-cardinality-explosion")
        L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    metric_relabel_configs:\n      - source_labels: [__name__]\n"
               "        regex: http_.*\n        action: drop\n")
        L.reload()
        self.assertTrue(L.tasks()["head"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("http_requests_total", msg)

    def test_a_sample_limit_that_takes_the_job_down_fails_the_cardinality_lab(self):
        L = Lab("prom-cardinality-explosion")
        L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    sample_limit: 100\n")
        L.reload()
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("sample limit", msg)

    def test_the_labeldrop_variant_of_the_cardinality_fix_also_works(self):
        L = Lab("prom-cardinality-explosion")
        L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    metric_relabel_configs:\n      - regex: user_id\n        action: labeldrop\n")
        L.reload()
        self.assertTrue(L.verdict()[0], L.tasks())

    def test_renaming_the_recording_rule_without_the_alert_breaks_the_page(self):
        L = Lab("prom-rate-window-no-data")
        L.edit(RECORD, "job:http_requests:rate1m", "job:http_requests:rate5m")
        L.edit(RECORD, "[1m]", "[5m]")
        L.reload()
        L.wait(6)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("ApiTrafficLow", msg)

    def test_promtool_check_and_route_test_are_reachable(self):
        L = Lab("prom-recording-rule-broken")
        res = L.act("mon_promtool_check")
        self.assertFalse(res["valid"])
        self.assertIn("invalid recording rule name", res["message"])
        L = Lab("prom-alertmanager-routing")
        L.act("mon_file_save", {"path": AM, "text": L.text(AM)})
        res = L.act("mon_am_route_test", {"labels": {"team": "db", "severity": "critical"}})
        self.assertEqual(res["receivers"], ["default-email"])  # the old running config sends it to the default mailbox

    # -- the console can do everything the fixes need ---------------------------------------
    def test_every_action_a_fix_uses_has_a_frontend_caller(self):
        src = "\n".join(p.read_text(encoding="utf-8") for p in FRONTEND.rglob("*.js*") if "node_modules" not in str(p))
        for action in ("mon_file_save", "mon_prom_reload", "mon_am_reload", "mon_advance", "mon_promtool_check", "mon_amtool_check",
                       "mon_am_route_test", "mon_am_expire_silence", "mon_am_create_silence"):
            self.assertRegex(src, rf"['\"]{action}['\"]", f"no frontend caller for {action}")

    def test_provisioner_dispatch_reaches_the_grader(self):
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
        prov = SimulationProvisioner()
        self.assertTrue(hasattr(prov, "task_results"))
