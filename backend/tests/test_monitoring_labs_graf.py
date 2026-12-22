"""Grafana labs: graded on what the model derives from the learner's saved objects; shortcuts, partial fixes, symptom hacks and
other labs' fixes do not pass."""

import json

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim.monitoring_labs import LABS
from tests.monitoring_lab_helpers import LOCMEM_CACHE, Lab

GRAF_SLUGS = ["graf-datasource-connection", "graf-rate-interval-gaps", "graf-variable-multi-all", "graf-stat-unit-threshold",
              "graf-alert-rule-threshold", "graf-contact-point-delivery", "graf-policy-mute-timing", "graf-nodata-hides-outage",
              "graf-chained-variables", "graf-alert-pipeline"]


def fix_g1(L):
    ds = L.graf("datasource", "prom-main")
    ds.update(url="http://prometheus:9090", access="proxy")
    L.save("datasource", ds)


def fix_g2(L):
    ds = L.graf("datasource", "prom-main")
    ds["jsonData"]["timeInterval"] = "1m"
    L.save("datasource", ds)
    d = L.graf("dashboard", "api-slo")
    d["panels"][0]["expr"] = d["panels"][0]["expr"].replace("[1m]", "[$__rate_interval]")
    L.save("dashboard", d)


def fix_g3(L):
    d = L.graf("dashboard", "node-overview")
    d["templating"][0]["query"] = "label_values(node_cpu_seconds_total, instance)"
    for p in d["panels"]:
        p["expr"] = p["expr"].replace('instance="$instance"', 'instance=~"$instance"')
    L.save("dashboard", d)


def fix_g4(L):
    d = L.graf("dashboard", "slo-overview")
    p = d["panels"][0]
    p["expr"] = p["expr"].replace("api-server", "api")
    p["unit"] = "percentunit"
    p["thresholds"] = [{"value": 0.999, "color": "green"}]
    L.save("dashboard", d)


def fix_g5(L):
    r = L.graf("alert_rule", "rule-high-error")
    r.update(datasource="prom-main", threshold={"type": "gt", "value": 0.05})
    r["for"] = "5m"
    L.save("alert_rule", r)
    L.wait(6)


def fix_g6(L):
    p = L.graf("contact_point", "oncall-pager")
    p["settings"] = {"url": "https://alerts.example.test/pagerduty/v2/enqueue", "httpMethod": "POST"}
    L.save("contact_point", p, original="oncall-pager")
    s = L.graf("contact_point", "team-slack")
    s["settings"]["recipient"] = "#prod-alerts"
    L.save("contact_point", s, original="team-slack")


def fix_g7(L):
    pol = L.graf("policy")
    pol["routes"][0]["object_matchers"] = [["team", "=", "db"]]
    pol["routes"][1].pop("mute_time_intervals")
    pol["routes"][2]["mute_time_intervals"] = ["overnight"]
    L.save("policy", pol)


def fix_g8(L):
    r = L.graf("alert_rule", "rule-node2-load")
    r["no_data_state"] = "Alerting"
    L.save("alert_rule", r)
    L.wait(6)


def fix_g9(L):
    d = L.graf("dashboard", "service-overview")
    d["templating"][2]["query"] = 'label_values(up{env="$env",job="$job"}, instance)'
    L.save("dashboard", d)


def fix_g10(L):
    r = L.graf("alert_rule", "rule-high-error")
    r["labels"] = {"severity": "critical", "team": "api"}
    L.save("alert_rule", r)
    cp = L.graf("contact_point", "oncall-pager")
    cp["settings"]["integrationKey"] = "lab-pd-key-ops-0001"
    L.save("contact_point", cp, original="oncall-pager")
    L.wait(6)  # the alert's labels changed, so Grafana tracks a new alert instance: its pending period starts again


FIXES = {"graf-datasource-connection": fix_g1, "graf-rate-interval-gaps": fix_g2, "graf-variable-multi-all": fix_g3,
         "graf-stat-unit-threshold": fix_g4, "graf-alert-rule-threshold": fix_g5, "graf-contact-point-delivery": fix_g6,
         "graf-policy-mute-timing": fix_g7, "graf-nodata-hides-outage": fix_g8, "graf-chained-variables": fix_g9,
         "graf-alert-pipeline": fix_g10}


@override_settings(CACHES=LOCMEM_CACHE)
class GrafLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_registry_has_ten_labs_with_three_or_more_tasks(self):
        # the second set lives in test_monitoring_labs_graf2.py
        self.assertTrue(set(GRAF_SLUGS) <= {s for s in LABS.labs if s.startswith("graf-")})
        for slug in GRAF_SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"] and lab["constraints"], slug)

    def test_untouched_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in GRAF_SLUGS:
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
        for slug in GRAF_SLUGS:
            for other, fix in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    L = Lab(slug)
                    try:
                        fix(L)
                    except (AssertionError, KeyError, StopIteration, IndexError):
                        pass
                    self.assertFalse(L.verdict()[0], f"{other}'s fix passed {slug}")

    def test_shortcuts_are_refused_in_graded_labs(self):
        for slug in GRAF_SLUGS:
            L = Lab(slug)
            for action in ("mark_fix_applied", "reload_config", "add_datasource", "update_panel", "create_contact_point",
                           "create_grafana_alert_rule", "add_dashboard"):
                res = L.act(action, {"name": "x", "uid": "prom-main", "dashboard_uid": "x", "panel_id": 1, "expr": "up"}, ok=False)
                self.assertFalse(res["ok"], f"{slug}:{action}")
                self.assertIn("graded", res["error"])
            self.assertFalse(L.verdict()[0], slug)

    def test_each_task_flips_independently_in_the_datasource_lab(self):
        L = Lab("graf-datasource-connection")
        ds = L.graf("datasource", "prom-main")
        ds.update(url="http://prometheus:9090")
        L.save("datasource", ds)
        self.assertFalse(L.tasks()["test"])  # still browser access
        ds.update(access="proxy")
        L.save("datasource", ds)
        self.assertEqual(L.tasks(), {"test": True, "panels": True, "rule": True})

    # -- hacks ---------------------------------------------------------------------------------
    def test_recreating_the_datasource_under_a_new_uid_fails_the_identity_constraint(self):
        L = Lab("graf-datasource-connection")
        L.save("datasource", {"uid": "prom-new", "name": "Prom2", "type": "prometheus", "url": "http://prometheus:9090", "access": "proxy",
                              "isDefault": True, "jsonData": {"timeInterval": "30s"}})
        L.act("mon_graf_delete", {"kind": "datasource", "key": "prom-main"})
        ok, msg = L.verdict()
        self.assertFalse(ok)

    def test_a_uid_cannot_be_changed_on_save(self):
        L = Lab("graf-datasource-connection")
        ds = L.graf("datasource", "prom-main")
        ds["uid"] = "renamed"
        res = L.save("datasource", ds, original="prom-main", ok=False)
        self.assertFalse(res["ok"])

    def test_a_constant_instead_of_the_metric_fails_the_slo_lab(self):
        L = Lab("graf-stat-unit-threshold")
        d = L.graf("dashboard", "slo-overview")
        p = d["panels"][0]
        p.update(expr="vector(0.9993)", unit="percentunit", base_color="green", thresholds=[])
        L.save("dashboard", d)
        self.assertTrue(L.tasks()["color"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("slo_availability_ratio", msg)

    def test_an_always_green_tile_fails_the_slo_lab(self):
        L = Lab("graf-stat-unit-threshold")
        fix_g4(L)
        d = L.graf("dashboard", "slo-overview")
        d["panels"][0].update(base_color="green", thresholds=[])
        L.save("dashboard", d)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("objective is missed", msg)

    def test_an_always_true_threshold_fails_the_alert_rule_lab(self):
        L = Lab("graf-alert-rule-threshold")
        r = L.graf("alert_rule", "rule-high-error")
        r.update(datasource="prom-main", threshold={"type": "gt", "value": 0})
        r["for"] = "5m"
        L.save("alert_rule", r)
        L.wait(6)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("healthy", msg)

    def test_swapping_the_contact_point_type_fails_the_delivery_lab(self):
        L = Lab("graf-contact-point-delivery")
        fix_g6(L)
        p = L.graf("contact_point", "oncall-pager")
        p.update(type="email", settings={"addresses": "oncall@example.test"})
        L.save("contact_point", p, original="oncall-pager")
        ok, msg = L.verdict()
        self.assertFalse(ok)

    def test_deleting_the_mute_timing_fails_the_policy_lab(self):
        L = Lab("graf-policy-mute-timing")
        pol = L.graf("policy")
        pol["routes"][0]["object_matchers"] = [["team", "=", "db"]]
        pol["routes"][1].pop("mute_time_intervals")
        L.save("policy", pol)
        L.act("mon_graf_delete", {"kind": "mute_timing", "key": "overnight"})
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("muted overnight", msg)

    def test_a_policy_that_references_a_missing_contact_point_is_refused(self):
        L = Lab("graf-policy-mute-timing")
        pol = L.graf("policy")
        pol["routes"][1]["receiver"] = "nobody"
        res = L.save("policy", pol, ok=False)
        self.assertIn("does not exist", res["error"])

    def test_changing_what_the_rule_measures_fails_the_nodata_lab(self):
        L = Lab("graf-nodata-hides-outage")
        r = L.graf("alert_rule", "rule-node2-load")
        r["expr"] = 'node_load1{instance="node-2:9100"} or vector(9)'
        r["no_data_state"] = "Alerting"
        L.save("alert_rule", r)
        L.wait(6)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("keep the rule", msg)

    def test_hardcoding_the_instance_list_fails_the_chain_lab(self):
        L = Lab("graf-chained-variables")
        d = L.graf("dashboard", "service-overview")
        d["templating"][2].update(type="custom", query="api-1:8080,api-2:8080")
        L.save("dashboard", d)
        ok, msg = L.verdict()
        self.assertFalse(ok)

    def test_changing_the_policy_matcher_instead_of_the_label_fails_the_pipeline_lab(self):
        L = Lab("graf-alert-pipeline")
        pol = L.graf("policy")
        pol["routes"][0]["object_matchers"] = [["Severity", "=", "critical"]]
        L.save("policy", pol)
        cp = L.graf("contact_point", "oncall-pager")
        cp["settings"]["integrationKey"] = "lab-pd-key-ops-0001"
        L.save("contact_point", cp, original="oncall-pager")
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("severity=critical", msg)

    def test_invalid_json_and_bad_objects_are_refused(self):
        L = Lab("graf-datasource-connection")
        res = L.act("mon_graf_save", {"kind": "datasource", "json": "{not json"}, ok=False)
        self.assertIn("invalid JSON", res["error"])
        res = L.act("mon_graf_save", {"kind": "alert_rule", "json": json.dumps({"uid": "x", "title": "x", "threshold": {"type": "gt", "value": "abc"}})}, ok=False)
        self.assertIn("number", res["error"])

    def test_every_action_a_fix_uses_has_a_frontend_caller(self):
        import pathlib
        src = "\n".join(p.read_text(encoding="utf-8") for p in (pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src").rglob("*.js*"))
        for action in ("mon_graf_save", "mon_graf_delete", "mon_graf_test_datasource", "mon_graf_test_contact_point", "mon_graf_route_test",
                       "mon_graf_set_variable"):
            self.assertRegex(src, rf"['\"]{action}['\"]", f"no frontend caller for {action}")
