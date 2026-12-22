"""What the Prometheus and Grafana consoles are shown for a graded lab: derived from the world, never sample data."""

import json

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from tests.monitoring_lab_helpers import AM, ALERTS, LOCMEM_CACHE, PROM, Lab


@override_settings(CACHES=LOCMEM_CACHE)
class PrometheusViewTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_configuration_page_shows_the_running_config_not_the_file_on_disk(self):
        L = Lab("prom-scrape-timeout-slow")
        before = L.state()["prometheus"]["config_yaml"]
        self.assertNotIn("scrape_timeout: 20s", before)
        L.edit(PROM, "  - job_name: api\n", "  - job_name: api\n    scrape_timeout: 20s\n")
        self.assertNotIn("scrape_timeout: 20s", L.state()["prometheus"]["config_yaml"])  # saved but not reloaded
        L.reload()
        self.assertIn("scrape_timeout: 20s", L.state()["prometheus"]["config_yaml"])

    def test_service_discovery_reports_the_discovery_file_error(self):
        L = Lab("prom-file-sd-targets")
        sd = {j["job"]: j for j in L.state()["prometheus"]["service_discovery"]}
        self.assertIn("no files match", sd["api"]["errors"][0])
        L.edit(PROM, "targets/*.yml", "targets/*.json")
        L.reload()
        sd = {j["job"]: j for j in L.state()["prometheus"]["service_discovery"]}
        self.assertIn("Error reading file", sd["api"]["errors"][0])

    def test_relabel_dropped_targets_appear_as_dropped_in_service_discovery(self):
        L = Lab("prom-relabel-drops-targets")
        sd = {j["job"]: j for j in L.state()["prometheus"]["service_discovery"]}
        self.assertTrue(sd["node"]["dropped"] >= 1)
        self.assertTrue(all(t["state"] == "dropped" for t in sd["node"]["targets"]))

    def test_rule_groups_carry_state_and_delivery(self):
        L = Lab("prom-alertmanager-continue")
        groups = L.state()["prometheus"]["rule_groups"]
        rule = groups[0]["rules"][0]
        self.assertEqual(rule["name"], "DBDiskFull")
        self.assertEqual(rule["state"], "firing")
        self.assertEqual(rule["alerts"][0]["delivery"]["state"], "notifying")

    def test_tsdb_status_is_counted_from_the_scraped_series(self):
        L = Lab("prom-cardinality-explosion")
        tsdb = L.state()["prometheus"]["tsdb_status"]
        top = dict(tsdb["series_by_metric"])
        self.assertEqual(top["http_requests_by_user_total"], 1200)  # 2 api targets x 600 users
        self.assertEqual(tsdb["head_series"], L.state()["summary"]["head_series"])

    def test_remote_write_status_names_the_failure_then_clears(self):
        L = Lab("prom-remote-write-shipping")
        rw = L.state()["prometheus"]["remote_write"][0]
        self.assertEqual(rw["health"], "down")
        self.assertIn("400", rw["error"])
        L.edit(PROM, "http://metrics.internal", "https://metrics.internal")
        L.reload()
        self.assertIn("401", L.state()["prometheus"]["remote_write"][0]["error"])

    def test_alerts_series_is_queryable_and_matches_the_alerts_page(self):
        L = Lab("prom-alertmanager-continue")
        res = L.act("query", {"expr": 'ALERTS{alertstate="firing", alertname="DBDiskFull"}'})
        rows = res["result"]["data"]["result"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["metric"]["team"], "db")

    def test_notification_groups_follow_group_by(self):
        L = Lab("prom-alertmanager-grouping-storm")
        groups = [g for g in L.mon_view()["notification_groups"] if g["receiver"] == "team-pager"]
        self.assertEqual(len(groups), 7)
        L.edit(AM, "group_by: ['...']", "group_by: [alertname]")
        L.reload_am()
        groups = [g for g in L.mon_view()["notification_groups"] if g["receiver"] == "team-pager"]
        self.assertEqual(sorted(g["key"]["alertname"] for g in groups), ["NodeCPUPinned", "VarDiskFull"])

    def test_alertmanager_refuses_a_time_interval_with_a_bad_weekday(self):
        L = Lab("prom-alertmanager-mute-weekend")
        L.edit(AM, "monday:friday", "sat:sun")
        res = L.reload_am()
        self.assertFalse(res["applied"])
        self.assertIn("weekday", res["message"])

    def test_the_federation_target_needs_match_params_and_the_federate_path(self):
        L = Lab("prom-federation-honor-labels")
        self.assertIn("404", L.state()["prometheus"]["targets"][-1]["last_error"])
        L.edit(PROM, "metrics_path: /metrics\n    static_configs:\n      - targets: ['prom-eu", "metrics_path: /federate\n    static_configs:\n      - targets: ['prom-eu")
        L.reload()
        self.assertIn("400", [t for t in L.state()["prometheus"]["targets"] if t["job"] == "federate-eu"][0]["last_error"])


@override_settings(CACHES=LOCMEM_CACHE)
class GrafanaViewTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_explore_goes_through_the_datasource_and_reports_its_failure(self):
        L = Lab("graf-datasource-connection")
        res = L.act("mon_graf_explore", {"uid": "prom-main", "expr": "up"})
        self.assertEqual(res["result"]["status"], "error")
        self.assertIn("Browser access mode", res["result"]["error"])
        ds = L.graf("datasource", "prom-main")
        ds.update(url="http://prometheus:9090", access="proxy")
        L.save("datasource", ds, original="prom-main")
        res = L.act("mon_graf_explore", {"uid": "prom-main", "expr": "up"})
        self.assertEqual(res["result"]["status"], "success")
        self.assertEqual(len(res["result"]["data"]["result"]), 6)

    def test_explore_on_the_empty_staging_backend_returns_no_data(self):
        L = Lab("graf-default-datasource-staging")
        res = L.act("mon_graf_explore", {"uid": "prom-stg", "expr": "up"})
        self.assertEqual(res["result"]["status"], "success")
        self.assertEqual(res["result"]["data"]["result"], [])
        res = L.act("mon_graf_explore", {"uid": "prom-main", "expr": "up"})
        self.assertTrue(res["result"]["data"]["result"])

    def test_panel_preview_evaluates_an_unsaved_model(self):
        L = Lab("graf-thresholds-low-is-bad")
        panel = {"id": 1, "title": "x", "type": "stat", "datasource": "prom-main", "unit": "percentunit",
                 "expr": 'node_filesystem_avail_bytes{mountpoint="/var",instance="node-2:9100"} / node_filesystem_size_bytes{mountpoint="/var",instance="node-2:9100"}',
                 "base_color": "red", "thresholds": [{"value": 0.25, "color": "green"}]}
        res = L.act("mon_graf_preview_panel", {"dashboard_uid": "node-overview", "panel": json.dumps(panel)})
        self.assertEqual(res["eval"]["display"], "4.00%")
        self.assertEqual(res["eval"]["color"], "red")
        self.assertEqual(L.graf("dashboard", "node-overview")["panels"][0]["unit"], "percent")  # nothing was saved

    def test_panel_eval_lists_up_to_eight_series_with_their_own_display(self):
        L = Lab("graf-panel-missing-aggregation")
        ev = L.mon_view()["grafana"]["eval"]["dashboards"]["api-slo"]["panels"]["1"]
        self.assertEqual(ev["series"], 6)
        self.assertEqual(len(ev["rows"]), 6)
        self.assertTrue(all(r["display"].endswith("req/s") for r in ev["rows"]))

    def test_annotation_query_reports_events_and_errors(self):
        L = Lab("graf-dashboard-annotations")
        ann = L.mon_view()["grafana"]["eval"]["dashboards"]["api-slo"]["annotations"]["Outages"]
        self.assertEqual(ann["status"], "disabled")

    def test_folder_access_is_derived_for_every_user(self):
        L = Lab("graf-folder-permissions-support")
        access = L.mon_view()["grafana"]["eval"]["access"]
        self.assertEqual(access["Infrastructure"]["alice"], "")
        self.assertEqual(access["Infrastructure"]["bob"], "Admin")
        self.assertEqual(access["Applications"]["erin"], "View")

    def test_library_panel_edits_flow_into_every_dashboard_that_uses_it(self):
        L = Lab("graf-library-panel-shared-fix")
        view = L.mon_view()["grafana"]["eval"]["dashboards"]
        self.assertTrue(all(view[u]["panels"]["1"]["status"] == "no_data" for u in ("api-overview", "api-oncall", "exec-summary")))
        lib = L.graf("library_panel", "lib-reqrate")
        lib["expr"] = lib["expr"].replace("apis", "api")
        L.save("library_panel", lib, original="lib-reqrate")
        view = L.mon_view()["grafana"]["eval"]["dashboards"]
        self.assertTrue(all(view[u]["panels"]["1"]["status"] == "ok" for u in ("api-overview", "api-oncall", "exec-summary")))

    def test_the_policy_tree_save_validates_unknown_contact_points(self):
        L = Lab("graf-policy-continue-team")
        pol = L.graf("policy")
        pol["routes"][0]["receiver"] = "ghost"
        res = L.save("policy", pol, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("ghost", res["error"])
