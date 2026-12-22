"""Grafana labs, second set (16 labs): untouched fails, the documented fix passes, hacks and other labs' fixes do not."""

import json

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim.monitoring_labs import LABS
from tests.monitoring_lab_helpers import LOCMEM_CACHE, Lab

SLUGS = ["graf-datasource-tenant-header", "graf-default-datasource-staging", "graf-thresholds-low-is-bad", "graf-value-mappings-up-down",
         "graf-library-panel-shared-fix", "graf-folder-permissions-support", "graf-alert-annotation-template", "graf-policy-continue-team",
         "graf-alert-error-state-handling", "graf-dashboard-annotations", "graf-interval-variable", "graf-datasource-uid-migrated",
         "graf-panel-missing-aggregation", "graf-mute-timing-maintenance-window", "graf-contact-email-recipients",
         "graf-alert-comparison-direction"]


def f11(L):
    ds = L.graf("datasource", "prom-main")
    ds["jsonData"]["httpHeaderName1"] = "X-Scope-OrgID"
    ds["secureJsonData"]["httpHeaderValue1"] = "team-a"
    L.save("datasource", ds, original="prom-main")
    L.wait(6)


def f12(L):
    for uid, flag in (("prom-stg", False), ("prom-main", True)):
        ds = L.graf("datasource", uid)
        ds["isDefault"] = flag
        L.save("datasource", ds, original=uid)
    L.wait(6)


def f13(L):
    d = L.graf("dashboard", "node-overview")
    p = d["panels"][0]
    p.update(unit="percentunit", base_color="red", thresholds=[{"value": 0.1, "color": "orange"}, {"value": 0.25, "color": "green"}])
    L.save("dashboard", d, original="node-overview")


def f14(L):
    d = L.graf("dashboard", "service-health")
    for p in d["panels"]:
        p["mappings"] = [{"type": "value", "value": 1, "text": "UP"}, {"type": "value", "value": 0, "text": "DOWN"}]
        p["base_color"] = "red"
        p["thresholds"] = [{"value": 1, "color": "green"}]
    L.save("dashboard", d, original="service-health")


def f15(L):
    lib = L.graf("library_panel", "lib-reqrate")
    lib["expr"] = lib["expr"].replace('job="apis"', 'job="api"')
    L.save("library_panel", lib, original="lib-reqrate")


def f16(L):
    t = L.graf("team", "support")
    t["members"] = ["dave", "alice"]
    L.save("team", t, original="support")
    f = L.graf("folder", "Infrastructure")
    f["permissions"].append({"team": "support", "permission": "View"})
    L.save("folder", f, original="Infrastructure")


def f17(L):
    r = L.graf("alert_rule", "rule-high-error")
    r["annotations"] = {"summary": "{{ $labels.job }} error ratio is above 5%", "description": "Error ratio is {{ $value }}, check recent deploys"}
    L.save("alert_rule", r, original="rule-high-error")
    L.wait(6)


def f18(L):
    pol = L.graf("policy")
    pol["routes"][0]["continue"] = True
    pol["routes"][1]["object_matchers"] = [["team", "=", "db"]]
    L.save("policy", pol)
    L.wait(6)


def f19(L):
    ds = L.graf("datasource", "prom-main")
    ds["url"] = "http://prometheus:9090"
    L.save("datasource", ds, original="prom-main")
    r = L.graf("alert_rule", "rule-high-error")
    r["exec_err_state"] = "Alerting"
    L.save("alert_rule", r, original="rule-high-error")


def f20(L):
    d = L.graf("dashboard", "api-slo")
    a = d["annotations"][0]
    a.update(enable=True, datasource="prom-main", expr='up{job="api"} == 0')
    L.save("dashboard", d, original="api-slo")


def f21(L):
    d = L.graf("dashboard", "api-rate")
    d["templating"][0].update(name="interval", query="1m,5m", current="5m")
    L.save("dashboard", d, original="api-rate")


def f22(L):
    for uid in ("node-overview", "api-slo"):
        d = json.loads(json.dumps(L.graf("dashboard", uid)).replace("prom-legacy", "prom-main"))
        L.save("dashboard", d, original=uid)
    r = json.loads(json.dumps(L.graf("alert_rule", "rule-high-error")).replace("prom-legacy", "prom-main"))
    L.save("alert_rule", r, original="rule-high-error")
    L.wait(6)


def f23(L):
    d = L.graf("dashboard", "api-slo")
    d["panels"][0]["expr"] = 'sum(rate(http_requests_total{job="api"}[$__rate_interval]))'
    d["panels"][1]["expr"] = ('sum(rate(http_requests_total{job="api",code=~"5.."}[$__rate_interval])) / '
                              'sum(rate(http_requests_total{job="api"}[$__rate_interval]))')
    L.save("dashboard", d, original="api-slo")


def f24(L):
    mt = L.graf("mute_timing", "sunday-maintenance")
    mt["time_intervals"] = [{"weekdays": ["sunday"], "times": [{"start_time": "02:00", "end_time": "04:00"}]}]
    L.save("mute_timing", mt, original="sunday-maintenance")
    pol = L.graf("policy")
    pol["routes"][0].pop("mute_time_intervals")
    pol["routes"][1]["mute_time_intervals"] = ["sunday-maintenance"]
    L.save("policy", pol)
    L.wait(6)


def f25(L):
    cp = L.graf("contact_point", "ops-email")
    cp["settings"]["addresses"] = "ops-team@example.test, oncall@example.test"
    L.save("contact_point", cp, original="ops-email")
    L.wait(6)


def f26(L):
    r = L.graf("alert_rule", "rule-disk")
    r["threshold"]["type"] = "lt"
    L.save("alert_rule", r, original="rule-disk")
    L.wait(6)


FIXES = {"graf-datasource-tenant-header": f11, "graf-default-datasource-staging": f12, "graf-thresholds-low-is-bad": f13,
         "graf-value-mappings-up-down": f14, "graf-library-panel-shared-fix": f15, "graf-folder-permissions-support": f16,
         "graf-alert-annotation-template": f17, "graf-policy-continue-team": f18, "graf-alert-error-state-handling": f19,
         "graf-dashboard-annotations": f20, "graf-interval-variable": f21, "graf-datasource-uid-migrated": f22,
         "graf-panel-missing-aggregation": f23, "graf-mute-timing-maintenance-window": f24, "graf-contact-email-recipients": f25,
         "graf-alert-comparison-direction": f26}


@override_settings(CACHES=LOCMEM_CACHE)
class GrafLabs2Tests(SimpleTestCase):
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
                    except (AssertionError, KeyError, StopIteration, IndexError, TypeError):
                        pass
                    self.assertFalse(L.verdict()[0], f"{other}'s fix passed {slug}")

    def test_one_click_shortcuts_are_refused(self):
        for slug in SLUGS:
            L = Lab(slug)
            for action in ("mark_fix_applied", "create_grafana_alert_rule", "create_contact_point", "update_panel", "add_datasource"):
                res = L.act(action, {"name": "x"}, ok=False)
                self.assertFalse(res["ok"], f"{slug}:{action}")
            self.assertFalse(L.verdict()[0], slug)

    # -- hacks -------------------------------------------------------------------------
    def test_an_unknown_tenant_is_refused_even_with_the_right_header_name(self):
        L = Lab("graf-datasource-tenant-header")
        ds = L.graf("datasource", "prom-main")
        ds["jsonData"]["httpHeaderName1"] = "X-Scope-OrgID"
        L.save("datasource", ds, original="prom-main")
        self.assertIn("403", L.detail("test"))

    def test_deleting_the_staging_datasource_is_not_the_fix(self):
        L = Lab("graf-default-datasource-staging")
        L.act("mon_graf_delete", {"kind": "datasource", "key": "prom-stg"})
        ds = L.graf("datasource", "prom-main")
        ds["isDefault"] = True
        L.save("datasource", ds, original="prom-main")
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("staging", msg)

    def test_a_constant_thresholds_hack_is_rejected(self):
        L = Lab("graf-thresholds-low-is-bad")
        d = L.graf("dashboard", "node-overview")
        d["panels"][0].update(unit="percentunit", expr="vector(0.62)")
        L.save("dashboard", d, original="node-overview")
        self.assertFalse(L.verdict()[0])

    def test_unlinking_the_library_panel_fails(self):
        L = Lab("graf-library-panel-shared-fix")
        f15(L)
        d = L.graf("dashboard", "api-oncall")
        d["panels"][0] = {"id": 1, "title": "Request rate", "type": "timeseries", "datasource": "prom-main", "unit": "reqps",
                          "expr": 'sum(rate(http_requests_total{job="api"}[$__rate_interval]))'}
        L.save("dashboard", d, original="api-oncall")
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("library panel", msg)

    def test_granting_the_viewer_role_leaks_access(self):
        L = Lab("graf-folder-permissions-support")
        t = L.graf("team", "support")
        t["members"] = ["dave", "alice"]
        L.save("team", t, original="support")
        f = L.graf("folder", "Infrastructure")
        f["permissions"].append({"role": "Viewer", "permission": "View"})
        L.save("folder", f, original="Infrastructure")
        self.assertTrue(L.tasks()["view"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("erin", msg)

    def test_giving_support_edit_rights_fails(self):
        L = Lab("graf-folder-permissions-support")
        f16(L)
        f = L.graf("folder", "Infrastructure")
        f["permissions"][-1]["permission"] = "Edit"
        L.save("folder", f, original="Infrastructure")
        self.assertFalse(L.tasks()["least"])

    def test_a_folder_permission_for_a_missing_team_is_refused(self):
        L = Lab("graf-folder-permissions-support")
        f = L.graf("folder", "Infrastructure")
        f["permissions"].append({"team": "ghosts", "permission": "View"})
        res = L.save("folder", f, original="Infrastructure", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("ghosts", res["error"])

    def test_policy_without_continue_still_fails(self):
        L = Lab("graf-policy-continue-team")
        pol = L.graf("policy")
        pol["routes"][1]["object_matchers"] = [["team", "=", "db"]]
        L.save("policy", pol)
        self.assertFalse(L.tasks()["routes"])

    def test_error_state_alerting_without_fixing_the_datasource_fails(self):
        L = Lab("graf-alert-error-state-handling")
        r = L.graf("alert_rule", "rule-high-error")
        r["exec_err_state"] = "Alerting"
        L.save("alert_rule", r, original="rule-high-error")
        self.assertFalse(L.tasks()["ds"])
        self.assertFalse(L.verdict()[0])

    def test_a_second_datasource_with_the_legacy_uid_is_not_the_fix(self):
        L = Lab("graf-datasource-uid-migrated")
        ds = L.graf("datasource", "prom-main")
        ds.update(uid="prom-legacy", name="Prometheus legacy")
        L.save("datasource", ds)
        self.assertTrue(L.tasks()["panels"])
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("exactly one", msg)

    def test_critical_must_stay_unmuted(self):
        L = Lab("graf-mute-timing-maintenance-window")
        f24(L)
        pol = L.graf("policy")
        pol["routes"][0]["mute_time_intervals"] = ["sunday-maintenance"]
        L.save("policy", pol)
        ok, msg = L.verdict()
        self.assertFalse(ok)
        self.assertIn("critical", msg)

    def test_an_invalid_weekday_name_is_refused(self):
        L = Lab("graf-mute-timing-maintenance-window")
        mt = L.graf("mute_timing", "sunday-maintenance")
        mt["time_intervals"] = [{"weekdays": ["sun"], "times": [{"start_time": "02:00", "end_time": "04:00"}]}]
        res = L.save("mute_timing", mt, original="sunday-maintenance", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("weekday", res["error"])

    def test_inverted_times_are_refused(self):
        L = Lab("graf-mute-timing-maintenance-window")
        mt = L.graf("mute_timing", "sunday-maintenance")
        mt["time_intervals"] = [{"weekdays": ["sunday"], "times": [{"start_time": "04:00", "end_time": "02:00"}]}]
        res = L.save("mute_timing", mt, original="sunday-maintenance", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("before", res["error"])

    def test_dropping_the_team_address_is_not_the_email_fix(self):
        L = Lab("graf-contact-email-recipients")
        cp = L.graf("contact_point", "ops-email")
        cp["settings"]["addresses"] = "ops-team@example.test"
        L.save("contact_point", cp, original="ops-email")
        self.assertTrue(L.tasks()["test"])
        self.assertFalse(L.tasks()["keep"])

    def test_an_always_true_condition_fails_the_quiet_task(self):
        L = Lab("graf-alert-comparison-direction")
        r = L.graf("alert_rule", "rule-disk")
        r["threshold"]["value"] = 0.99
        r["threshold"]["type"] = "lt"
        L.save("alert_rule", r, original="rule-disk")
        L.wait(6)
        self.assertFalse(L.verdict()[0])

    def test_an_alert_annotation_template_renders_missing_labels_as_no_value(self):
        L = Lab("graf-alert-annotation-template")
        self.assertIn("no value", L.detail("summary"))
