"""Prometheus / Alertmanager labs, second set (17 labs): untouched fails, the documented fix passes, hacks and other labs' fixes do not."""

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim.monitoring_labs import LABS
from tests.monitoring_lab_helpers import AM, ALERTS, LOCMEM_CACHE, PROM, RECORD, Lab

TGT = "/etc/prometheus/targets/api.json"
SLUGS = ["prom-scrape-timeout-slow", "prom-file-sd-targets", "prom-absent-vanished-job", "prom-blackbox-probe-relabel",
         "prom-pushgateway-honor-labels", "prom-federation-honor-labels", "prom-remote-write-shipping", "prom-histogram-quantile-p99",
         "prom-predict-linear-disk", "prom-alertmanager-grouping-storm", "prom-alertmanager-continue", "prom-alertmanager-mute-weekend",
         "prom-recording-rule-aggregation", "prom-sample-limit-guard", "prom-metric-relabel-too-greedy", "prom-instance-label-rewrite",
         "prom-vector-matching-group-left"]


def f11(L):
    L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    scrape_timeout: 20s\n")
    L.reload()


def f12(L):
    L.edit(PROM, "targets/*.yml", "targets/*.json")
    L.reload()
    L.edit(TGT, '"labels": {"enviroment": "prod", "team": "api"},', '"labels": {"env": "prod", "team": "api"}')


def f13(L):
    L.write(TGT, '[{"targets": ["api-1:8080", "api-2:8080"], "labels": {"env": "prod"}}]\n')
    L.write(ALERTS, L.text(ALERTS) + """      - alert: ApiTargetsMissing
        expr: absent(up{job="api"})
        for: 5m
        labels:
          severity: critical
          team: api
        annotations:
          summary: "the api job has no targets"
""")
    L.reload()
    L.wait(6)


def f14(L):
    L.edit(PROM, "metrics_path: /metrics\n    params", "metrics_path: /probe\n    params")
    L.edit(PROM, "http_2xxx", "http_2xx")
    L.edit(PROM, "        target_label: __param_target\n", "        target_label: __param_target\n      - source_labels: [__param_target]\n        target_label: instance\n")
    L.edit(ALERTS, 'up{job="blackbox-http"} == 0', 'probe_success{job="blackbox-http"} == 0')
    L.reload()
    L.wait(6)


def f15(L):
    L.edit(PROM, "  - job_name: pushgateway\n", "  - job_name: pushgateway\n    honor_labels: true\n")
    L.edit(ALERTS, "nightly_backup", "nightly-backup")
    L.reload()
    L.wait(6)


def f16(L):
    L.edit(PROM, "    metrics_path: /metrics\n    static_configs:\n      - targets: ['prom-eu:9090']",
           "    metrics_path: /federate\n    honor_labels: true\n    params:\n      'match[]':\n        - '{__name__=~\"job:.*\"}'\n    static_configs:\n      - targets: ['prom-eu:9090']")
    L.reload()
    L.wait(6)


def f17(L):
    L.edit(PROM, "http://metrics.internal", "https://metrics.internal")
    L.edit(PROM, "username: prometheus", "username: prom-shipper")
    L.edit(PROM, "old_password", "remote_write_password")
    L.edit(PROM, "    name: long-term-store\n", "    name: long-term-store\n    write_relabel_configs:\n      - source_labels: [__name__]\n        regex: 'job:.*'\n        action: keep\n")
    L.reload()


def f18(L):
    L.edit(RECORD, "by (job))", "by (job, le))")
    L.edit(ALERTS, "> 800", "> 0.8")
    L.reload()
    L.wait(6)


def f19(L):
    L.edit(ALERTS, 'mountpoint="/"', 'mountpoint="/var"')
    L.edit(ALERTS, "[1h], 4)", "[1h], 4 * 3600)")
    L.reload()
    L.wait(12)


def f20(L):
    L.edit(AM, "group_by: ['...']", "group_by: [alertname]")
    L.edit(AM, "repeat_interval: 1m", "repeat_interval: 4h")
    L.reload_am()


def f21(L):
    L.edit(AM, "          receiver: db-pager\n", "          receiver: db-pager\n          continue: true\n        - receiver: db-slack\n")
    L.reload_am()


def f22(L):
    L.edit(AM, "monday:friday", "saturday:sunday")
    L.reload_am()
    L.wait(6)


def f23(L):
    L.edit(RECORD, "expr: sum(rate", "expr: sum by (job) (rate")
    L.reload()
    L.wait(6)


def f24(L):
    L.edit(PROM, "    sample_limit: 50\n", "    sample_limit: 50\n    metric_relabel_configs:\n      - source_labels: [__name__]\n        regex: http_requests_by_user_total\n        action: drop\n")
    L.reload()


def f25(L):
    L.edit(PROM, "regex: node_memory_.*", "regex: node_memory_MemTotal_bytes")
    L.edit(PROM, "regex: http_requests_.*", "regex: http_requests_by_user_total")
    L.reload()


def f26(L):
    L.edit(PROM, "        labels: {env: prod}\n\n  - job_name: api\n",
           "        labels: {env: prod}\n    relabel_configs:\n      - source_labels: [__address__]\n        regex: '([^:]+):\\d+'\n        target_label: instance\n\n  - job_name: api\n")
    L.reload()
    L.wait(6)


def f27(L):
    L.edit(ALERTS, "> 0.9 * on(instance) node_team_info", "> 0.9) * on(instance) group_left(team) node_team_info")
    L.edit(ALERTS, "expr: (1 - avg", "expr: ((1 - avg")
    L.edit(ALERTS, "< 0.1) * on(instance) node_team_info", "< 0.1) * on(instance) group_left(team) node_team_info")
    L.reload()
    L.wait(6)


FIXES = {"prom-scrape-timeout-slow": f11, "prom-file-sd-targets": f12, "prom-absent-vanished-job": f13, "prom-blackbox-probe-relabel": f14,
         "prom-pushgateway-honor-labels": f15, "prom-federation-honor-labels": f16, "prom-remote-write-shipping": f17,
         "prom-histogram-quantile-p99": f18, "prom-predict-linear-disk": f19, "prom-alertmanager-grouping-storm": f20,
         "prom-alertmanager-continue": f21, "prom-alertmanager-mute-weekend": f22, "prom-recording-rule-aggregation": f23,
         "prom-sample-limit-guard": f24, "prom-metric-relabel-too-greedy": f25, "prom-instance-label-rewrite": f26,
         "prom-vector-matching-group-left": f27}


@override_settings(CACHES=LOCMEM_CACHE)
class PromLabs2Tests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_registry(self):
        for slug in SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 2, slug)
            self.assertTrue(lab["limitations"], slug)
        self.assertEqual(set(SLUGS), set(FIXES))

    def test_untouched_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                L = Lab(slug)
                ok, msg = L.verdict()
                self.assertFalse(ok, slug)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT", slug)
                self.assertFalse(list(L.tasks().values())[-1], f"{slug}: last task is vacuously true at the start")

    def test_documented_fix_passes_every_lab(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                L = Lab(slug)
                fix(L)
                ok, msg = L.verdict()
                self.assertTrue(ok, f"{slug}: {msg} {L.tasks()}")
                self.assertTrue(all(L.tasks().values()), slug)

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other, fix in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    L = Lab(slug)
                    try:
                        fix(L)
                    except (AssertionError, KeyError, StopIteration):
                        pass
                    self.assertFalse(L.verdict()[0], f"{other}'s fix passed {slug}")

    def test_one_click_shortcuts_are_refused(self):
        for slug in SLUGS:
            L = Lab(slug)
            for action in ("mark_fix_applied", "reload_config", "add_scrape_target", "add_alert_rule", "add_datasource"):
                res = L.act(action, {"name": "x"}, ok=False)
                self.assertFalse(res["ok"], f"{slug}:{action}")
            self.assertFalse(L.verdict()[0], slug)

    # -- hacks -------------------------------------------------------------------------
    def test_a_huge_scrape_interval_is_not_a_fix_for_a_slow_exporter(self):
        L = Lab("prom-scrape-timeout-slow")
        L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    scrape_interval: 5m\n    scrape_timeout: 20s\n")
        L.reload()
        self.assertTrue(L.tasks()["up"])
        self.assertFalse(L.verdict()[0])
        self.assertIn("60s", L.detail("bounds"))

    def test_a_timeout_above_the_interval_is_refused_at_reload(self):
        L = Lab("prom-scrape-timeout-slow")
        L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    scrape_timeout: 45s\n")
        res = L.reload()
        self.assertFalse(res["applied"])
        self.assertIn("scrape timeout greater than scrape interval", res["message"])

    def test_pasting_static_targets_back_is_not_the_file_sd_fix(self):
        L = Lab("prom-file-sd-targets")
        L.edit(PROM, "    file_sd_configs:\n      - files:\n          - /etc/prometheus/targets/*.yml\n",
               "    static_configs:\n      - targets: ['api-1:8080', 'api-2:8080']\n        labels: {env: prod}\n")
        L.reload()
        L.wait(6)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("file-based service discovery", msg)

    def test_file_sd_json_syntax_error_is_reported(self):
        L = Lab("prom-file-sd-targets")
        L.edit(PROM, "targets/*.yml", "targets/*.json")
        L.reload()
        self.assertIn("Error reading file", L.detail("discover"))

    def test_an_absent_alert_that_always_fires_is_rejected(self):
        L = Lab("prom-absent-vanished-job")
        f13(L)
        L.edit(ALERTS, 'absent(up{job="api"})', "vector(1)")
        L.reload()
        L.wait(6)
        ok, msg = L.verdict()
        self.assertFalse(ok)

    def test_alerting_on_up_for_a_probe_does_not_pass(self):
        L = Lab("prom-blackbox-probe-relabel")
        f14(L)
        L.edit(ALERTS, "probe_success{", "up{")
        L.reload()
        L.wait(6)
        self.assertFalse(L.tasks()["alert"])

    def test_honor_labels_everywhere_fails_the_scope_constraint(self):
        L = Lab("prom-pushgateway-honor-labels")
        f15(L)
        L.edit(PROM, "  - job_name: node\n", "  - job_name: node\n    honor_labels: true\n")
        L.reload()
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("honor_labels", msg)

    def test_federating_everything_fails_the_scope_task(self):
        L = Lab("prom-federation-honor-labels")
        f16(L)
        L.edit(PROM, "job:.*", ".+")
        L.reload()
        self.assertTrue(L.tasks()["labels"])
        self.assertFalse(L.tasks()["scope"])

    def test_dropping_series_at_scrape_time_fails_the_remote_write_lab(self):
        L = Lab("prom-remote-write-shipping")
        L.edit(PROM, "http://metrics.internal", "https://metrics.internal")
        L.edit(PROM, "username: prometheus", "username: prom-shipper")
        L.edit(PROM, "old_password", "remote_write_password")
        for job in ("node", "api"):
            L.edit(PROM, f"  - job_name: {job}\n", f"  - job_name: {job}\n    metric_relabel_configs:\n      - source_labels: [__name__]\n        regex: '.+'\n        action: drop\n")
        L.reload()
        self.assertFalse(L.verdict()[0])

    def test_a_retired_credential_is_rejected(self):
        L = Lab("prom-remote-write-shipping")
        L.edit(PROM, "http://metrics.internal", "https://metrics.internal")
        L.edit(PROM, "username: prometheus", "username: prom-shipper")
        L.reload()
        self.assertIn("403", L.detail("accept"))

    def test_a_lookahead_that_is_too_long_fails(self):
        L = Lab("prom-predict-linear-disk")
        f19(L)
        L.edit(ALERTS, "4 * 3600", "48 * 3600")
        L.reload()
        L.wait(12)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("12 hours", msg)

    def test_empty_group_by_merges_unrelated_incidents(self):
        L = Lab("prom-alertmanager-grouping-storm")
        L.edit(AM, "group_by: ['...']", "group_by: []")
        L.edit(AM, "repeat_interval: 1m", "repeat_interval: 4h")
        L.reload_am()
        self.assertTrue(L.tasks()["count"])
        self.assertFalse(L.tasks()["split"])

    def test_removing_the_weekend_mute_fails(self):
        L = Lab("prom-alertmanager-mute-weekend")
        L.edit(AM, "      mute_time_intervals: [quiet-weekend]\n", "")
        L.reload_am()
        L.wait(6)
        self.assertTrue(L.tasks()["now"])
        self.assertFalse(L.tasks()["weekend"])

    def test_muting_criticals_fails_the_constraint(self):
        L = Lab("prom-alertmanager-mute-weekend")
        f22(L)
        L.edit(AM, "    - matchers: ['severity=\"critical\"']\n      receiver: team-pager\n", "    - matchers: ['severity=\"critical\"']\n      receiver: team-pager\n      mute_time_intervals: [quiet-weekend]\n")
        L.reload_am()
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("critical", msg)

    def test_hard_coding_a_job_label_in_the_recording_rule_fails(self):
        L = Lab("prom-recording-rule-aggregation")
        L.edit(RECORD, "expr: sum(rate(http_requests_total[5m]))", "expr: sum(rate(http_requests_total[5m]))\n        labels:\n          job: api")
        L.reload()
        L.wait(6)
        self.assertFalse(L.verdict()[0])

    def test_raising_the_sample_limit_is_not_a_fix(self):
        L = Lab("prom-sample-limit-guard")
        L.edit(PROM, "sample_limit: 50", "sample_limit: 100000")
        L.reload()
        self.assertTrue(L.tasks()["up"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("guard", msg)

    def test_deleting_the_drop_rules_brings_back_the_debug_metric(self):
        L = Lab("prom-metric-relabel-too-greedy")
        L.edit(PROM, "regex: node_memory_.*", "regex: node_memory_MemTotal_bytes")
        L.edit(PROM, "regex: http_requests_.*", "regex: nothing_matches_this")
        L.reload()
        self.assertTrue(L.tasks()["node"])
        self.assertFalse(L.tasks()["api"])

    def test_rewriting_the_address_breaks_the_scrape(self):
        L = Lab("prom-instance-label-rewrite")
        L.edit(PROM, "        labels: {env: prod}\n\n  - job_name: api\n",
               "        labels: {env: prod}\n    relabel_configs:\n      - source_labels: [__address__]\n        regex: '([^:]+):\\d+'\n        target_label: __address__\n\n  - job_name: api\n")
        L.reload()
        self.assertFalse(L.verdict()[0])

    def test_without_group_left_the_team_label_is_missing(self):
        L = Lab("prom-vector-matching-group-left")
        L.edit(ALERTS, "> 0.9 * on(instance) node_team_info", "> 0.9) * on(instance) node_team_info")
        L.edit(ALERTS, "expr: (1 - avg", "expr: ((1 - avg")
        L.reload()
        L.wait(6)
        self.assertTrue(L.tasks()["cpu"])
        self.assertFalse(L.tasks()["labels"])
