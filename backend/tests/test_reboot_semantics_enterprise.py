"""Restart semantics of the PeopleSoft and SOC models: boot epoch and uptime restart, in-flight work is handled by policy,
volatile state resets (application-server cache, SIEM search cache), persistent configuration survives.
`check_restart_contract()` returns (name, ok) rows for the cross-engine umbrella test."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import peoplesoft_engine as pe
from apps.vmware_sim import soc_engine as se

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "reboot-enterprise"}}


def _ps(slug="psft-appserver-cache-stale"):
    sid = f"t-{uuid.uuid4().hex[:10]}"
    pe._ensure_session(sid, slug)
    return sid


def _world(sid):
    return pe._load_session(sid)["state"]["world"]


def check_restart_contract():
    out = []
    sid = _ps()
    d0 = _world(sid)["ops"]["domains"]["APPSRV"]
    epoch0 = d0["boot_epoch"]
    pe.apply_action(sid, "ps_cli", {"line": "psadmin -c restart -d HCM92"})
    d1 = _world(sid)["ops"]["domains"]["APPSRV"]
    out.append(("psadmin boot epoch increments", d1["boot_epoch"] == epoch0 + 1))
    out.append(("psadmin uptime restarts", d1["started"] > d0["started"] + 86000))
    out.append(("plain restart keeps the cache", _world(sid)["ops"]["adm"]["cache"]["stale"] is True))
    pe.apply_action(sid, "ps_cli", {"line": "psadmin -c purge -d HCM92"})
    out.append(("purge boot clears the cache", _world(sid)["ops"]["adm"]["cache"]["stale"] is False))
    sid = f"t-{uuid.uuid4().hex[:10]}"
    se.get_state(sid, "soc-detection-tuning-noisy-rule")
    se.apply_action(sid, "login", {})
    se.apply_action(sid, "tune_rule", {"rule_id": "R-PORTSCAN", "add_exclusion": "10.0.9.20"})
    se.apply_action(sid, "search_logs", {"query": "src_ip=198.51.100.77"})
    st = se.get_state(sid)["state"]
    before = st["eng"]["siem"]["search_cache"]
    se.apply_action(sid, "restart_component", {"component": "indexer"})
    st = se.get_state(sid)["state"]
    out.append(("indexer search cache was populated", before >= 1))
    out.append(("indexer restart empties the search cache", st["eng"]["siem"]["search_cache"] == 0))
    out.append(("indexer boot epoch increments", st["eng"]["siem"]["components"]["indexer"]["boot_epoch"] == 2))
    out.append(("rules persist across restart", st["det_rules"][0]["exclude_ips"] == ["10.0.9.20"]))
    return out


@override_settings(CACHES=LOCMEM)
class EnterpriseRestartTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_contract(self):
        for name, ok in check_restart_contract():
            with self.subTest(name):
                self.assertTrue(ok, name)

    def test_process_scheduler_restart_orphans_running_work_by_policy(self):
        sid = _ps("psft-scheduler-hung-recycle")
        w = _world(sid)
        gl = w["ops"]["lab"]["gl"]
        epoch = w["ops"]["domains"]["PRCS_PSNT"].get("boot_epoch", 1)
        pe.apply_action(sid, "ps_cli", {"line": "psadmin -c restart -d HCM92NT"})
        w = _world(sid)
        run = next(r for r in w["process"]["runs"] if r["instance"] == gl)
        self.assertEqual(run["status"], "no_success")          # restartable Application Engine: No Success
        self.assertGreater(w["ops"]["domains"]["PRCS_PSNT"]["boot_epoch"], epoch)
        self.assertEqual(w["ops"]["domains"]["PRCS_PSNT"]["status"], "running")

    def test_saved_config_survives_and_applies_only_after_restart(self):
        sid = _ps("psft-psappsrv-queue-saturated")
        pe.apply_action(sid, "domain_configure", {"domain": "APPSRV", "key": "PSAPPSRV_MAX", "value": 16})
        dom = _world(sid)["ops"]["domains"]["APPSRV"]
        self.assertEqual((dom["cfg"]["PSAPPSRV_MAX"], dom["running_cfg"]["PSAPPSRV_MAX"]), (16, 4))
        pe.apply_action(sid, "domain_admin", {"domain": "APPSRV", "op": "restart"})
        dom = _world(sid)["ops"]["domains"]["APPSRV"]
        self.assertEqual((dom["cfg"]["PSAPPSRV_MAX"], dom["running_cfg"]["PSAPPSRV_MAX"]), (16, 16))

    def test_a_domain_that_cannot_boot_does_not_get_a_new_epoch(self):
        sid = _ps("psft-domain-boot-wrong-dbname")
        e0 = _world(sid)["ops"]["domains"]["PRCS_PSNT"]["boot_epoch"]
        res = pe.apply_action(sid, "domain_admin", {"domain": "PRCS_PSNT", "op": "start"})
        self.assertFalse(res["ok"])
        self.assertIn("ORA-12154", res["error"])
        dom = _world(sid)["ops"]["domains"]["PRCS_PSNT"]
        self.assertEqual((dom["status"], dom["boot_epoch"]), ("down", e0))

    def test_tmadmin_needs_a_running_application_server(self):
        sid = _ps("psft-psappsrv-queue-saturated")
        pe.apply_action(sid, "domain_admin", {"domain": "APPSRV", "op": "stop"})
        res = pe.apply_action(sid, "ps_cli", {"line": "tmadmin pq"})
        self.assertFalse(res["ok"])
        self.assertIn("bulletin board", res["error"])

    def test_forwarder_restart_replays_instead_of_losing_events(self):
        sid = f"t-{uuid.uuid4().hex[:10]}"
        se.get_state(sid, "soc-log-source-silent")
        se.apply_action(sid, "login", {})
        se.apply_action(sid, "restart_component", {"component": "forwarder"})
        siem = se.get_state(sid)["state"]["eng"]["siem"]
        self.assertEqual((siem["gap_events"], siem["replayed"]), (40, 40))
        self.assertFalse(se.apply_action(sid, "restart_component", {"component": "nonsense"})["ok"])
