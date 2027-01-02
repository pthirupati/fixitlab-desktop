"""Hosts and cluster labs: ESXi agents and services, management network, NTP, patching, HA and DRS.

Generic properties (fail untouched, pass after the lab's own fix, one lab's fix never passes another) are covered for
every registered lab in `test_vmware_lab_dispatch.AllFamiliesTests`; this module adds the mechanics.
"""
from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import vmware_labs as vl
from apps.vmware_sim import vmware_labs_hosts as vh
from tests.test_vmware_labs import _Lab

H1, H2 = "esxi-01.fixitlab.local", "esxi-02.fixitlab.local"


def _fix_disconnected(lab):
    lab.act("host_service", host_name=H1, service="vpxa", service_action="start")
    lab.act("reconnect_host", host_name=H1)


def _fix_mgmt(lab):
    lab.act("dcui_configure_management_network", host_name=H1, vlan_id=10)
    lab.act("reconnect_host", host_name=H1)


def _fix_ntp(lab):
    for host in (H1, H2):
        lab.act("host_ntp_configure", host_name=host, servers=["ntp.fixitlab.local"])
        lab.act("host_service", host_name=host, service="ntpd", service_policy="on")
    lab.act("host_service", host_name=H1, service="ntpd", service_action="start")


def _fix_patch(lab):
    lab.act("set_drs_config", enabled=True, automation="fullyAutomated")
    lab.act("enter_maintenance", host_name=H1)
    lab.act("install_updates", target_type="host", host_name=H1)
    lab.act("reboot_host", host_name=H1)
    lab.act("exit_maintenance", host_name=H1)


def _fix_admission(lab):
    lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb=8192)
    lab.act("power_on", vm_name="web-prod-01")


def _fix_ha_failure(lab):
    lab.act("set_vm_ha_override", vm_name="db-prod-01", restart_priority="high")


def _fix_drs(lab):
    lab.act("set_drs_config", enabled=True, automation="fullyAutomated")


def _fix_new_cluster(lab):
    lab.act("set_ha_config", enabled=True, host_monitoring=True, policy="host_failures", host_failures=1,
            hb_datastores=["ds-01", "ds-02"])
    lab.act("set_drs_config", enabled=True, automation="fullyAutomated")


def _fix_profile(lab):
    lab.act("update_host_profile", profile_name="prod-profile", host_name=H1)
    lab.act("enter_maintenance", host_name=H2)
    lab.act("remediate_host_profile", host_name=H2)
    lab.act("exit_maintenance", host_name=H2)
    lab.act("check_host_profile_compliance", name="prod-profile")


FIXES = {
    "vm-host-profile-drift": _fix_profile,
    "esxi-host-disconnected": _fix_disconnected,
    "esxi-management-network-isolated": _fix_mgmt,
    "esxi-ntp-drift-kerberos": _fix_ntp,
    "vmware-esxi-patch-pending": _fix_patch,
    "ha-admission-control-fail": _fix_admission,
    "vmware-ha-failure": _fix_ha_failure,
    "drs-disabled": _fix_drs,
    "vmware-enable-ha-drs": _fix_new_cluster,
}


def _host(lab, hid):
    return next(h for h in lab.state()["hosts"] if h["id"] == hid)


def _view(lab):
    return vmw.get_state(lab.sid, lab.slug)["inventory"]


class RegistrationTests(SimpleTestCase):
    def test_all_family_labs_are_registered_with_enough_tasks(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                self.assertIn(slug, vl.LABS)
                self.assertGreaterEqual(len(vl.LABS[slug]["tasks"]), 2)

    def test_untouched_labs_point_at_the_work_not_a_constraint(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                ok, msg = _Lab(slug).verdict()
                self.assertFalse(ok)
                self.assertNotIn("was deleted", msg)
                self.assertNotIn("was powered off", msg)


class DisconnectedHostTests(SimpleTestCase):
    def test_connect_is_refused_until_the_agent_runs(self):
        lab = _Lab("esxi-host-disconnected")
        res = lab.act("reconnect_host", host_name=H1)
        self.assertFalse(res["ok"])
        self.assertIn("vpxa", res["error"])
        self.assertTrue(lab.tasks()["agent"] is False)

    def test_starting_the_agent_alone_is_not_enough(self):
        lab = _Lab("esxi-host-disconnected")
        self.assertTrue(lab.act("host_service", host_name=H1, service="vpxa", service_action="start")["ok"])
        t = lab.tasks()
        self.assertTrue(t["agent"])
        self.assertFalse(t["connect"])
        self.assertFalse(lab.verdict()[0])

    def test_stopping_an_agent_disconnects_a_healthy_host(self):
        lab = _Lab("esxi-host-disconnected")
        _fix_disconnected(lab)
        self.assertTrue(lab.verdict()[0])
        self.assertTrue(lab.act("host_service", host_name=H1, service="hostd", service_action="stop")["ok"])
        self.assertEqual(_host(lab, "host-01")["status"], "notResponding")
        self.assertFalse(lab.verdict()[0])

    def test_service_validation(self):
        lab = _Lab("esxi-host-disconnected")
        self.assertIn("Unknown service", lab.act("host_service", host_name=H1, service="nope", service_action="start")["error"])
        self.assertIn("already running", lab.act("host_service", host_name=H1, service="hostd", service_action="start")["error"])
        self.assertIn("not running", lab.act("host_service", host_name=H1, service="vpxa", service_action="stop")["error"])
        self.assertIn("start, stop or restart", lab.act("host_service", host_name=H1, service="vpxa", service_action="bounce")["error"])
        self.assertIn("Startup policy", lab.act("host_service", host_name=H1, service="vpxa", service_policy="sometimes")["error"])
        self.assertIn("Nothing to change", lab.act("host_service", host_name=H1, service="vpxa")["error"])
        self.assertIn("Host not found", lab.act("host_service", host_name="nope", service="vpxa", service_action="start")["error"])


class ManagementNetworkTests(SimpleTestCase):
    def test_the_host_cannot_be_reconnected_while_vmk0_is_on_the_wrong_vlan(self):
        lab = _Lab("esxi-management-network-isolated")
        res = lab.act("reconnect_host", host_name=H1)
        self.assertFalse(res["ok"])
        self.assertIn("management network", res["error"])
        self.assertIn("FAILED", lab.act("dcui_test_management_network", host_name=H1)["message"])

    def test_the_wrong_vlan_still_fails_and_the_right_one_tests_ok(self):
        lab = _Lab("esxi-management-network-isolated")
        lab.act("dcui_configure_management_network", host_name=H1, vlan_id=11)
        self.assertFalse(lab.tasks()["vlan"])
        self.assertFalse(lab.act("reconnect_host", host_name=H1)["ok"])
        lab.act("dcui_configure_management_network", host_name=H1, vlan_id=10)
        self.assertTrue(lab.tasks()["vlan"])
        self.assertFalse(lab.tasks()["connect"], "fixing the VLAN does not reconnect the host by itself")
        self.assertIn("OK", lab.act("dcui_test_management_network", host_name=H1)["message"])
        self.assertTrue(lab.act("reconnect_host", host_name=H1)["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_vlan_validation(self):
        lab = _Lab("esxi-management-network-isolated")
        for bad in (-1, 4095, "abc", None, True):
            self.assertIs(lab.act("dcui_configure_management_network", host_name=H1, vlan_id=bad)["ok"], False)

    def test_vmkernel_adapters_are_shown_to_the_console(self):
        lab = _Lab("esxi-management-network-isolated")
        h = next(x for x in _view(lab)["hosts"] if x["id"] == "host-01")
        vmk0 = next(k for k in h["vmkernel"] if k["name"] == "vmk0")
        self.assertEqual(vmk0["vlan"], 99)
        self.assertFalse(h["mgmt_reachable"])


class NtpTests(SimpleTestCase):
    def test_a_running_daemon_pointed_at_an_unreachable_server_is_not_synced(self):
        lab = _Lab("esxi-ntp-drift-kerberos")
        view = _view(lab)
        h2 = next(h for h in view["hosts"] if h["id"] == "host-02")
        self.assertTrue(h2["services"]["ntpd"]["running"])
        self.assertFalse(h2["ntp_synced"])
        self.assertEqual(h2["time_skew_s"], 340)
        self.assertFalse(view["ad_auth_ok"])
        ok, why = vl.LABS[lab.slug]["tasks"][1][3](lab.state())
        self.assertFalse(ok)
        self.assertIn("none of its servers answer", why)
        ok, why = vl.LABS[lab.slug]["tasks"][0][3](lab.state())
        self.assertIn("NTP daemon is stopped", why)

    def test_a_public_pool_is_not_reachable_from_the_management_network(self):
        lab = _Lab("esxi-ntp-drift-kerberos")
        lab.act("host_ntp_configure", host_name=H2, servers="pool.ntp.org")
        self.assertFalse(lab.tasks()["h2"])
        lab.act("host_ntp_configure", host_name=H2, servers="pool.ntp.org, ntp.fixitlab.local")
        self.assertTrue(lab.tasks()["h2"])

    def test_the_stopped_daemon_and_the_startup_policy_are_separate_tasks(self):
        lab = _Lab("esxi-ntp-drift-kerberos")
        lab.act("host_ntp_configure", host_name=H1, servers=["ntp.fixitlab.local"])
        self.assertFalse(lab.tasks()["h1"], "servers alone do not start the daemon")
        lab.act("host_service", host_name=H1, service="ntpd", service_action="start")
        self.assertTrue(lab.tasks()["h1"])
        self.assertFalse(lab.tasks()["policy"], "it would not survive a reboot")
        self.assertFalse(lab.tasks()["skew"], "esxi-02 is still off")

    def test_ntp_validation(self):
        lab = _Lab("esxi-ntp-drift-kerberos")
        self.assertIn("at least one", lab.act("host_ntp_configure", host_name=H1, servers=[])["error"])
        self.assertIn("at most four", lab.act("host_ntp_configure", host_name=H1, servers=list("abcde"))["error"])
        self.assertIn("not a valid", lab.act("host_ntp_configure", host_name=H1, servers=["bad server!"])["error"])
        self.assertIn("list of host names", lab.act("host_ntp_configure", host_name=H1, servers=5)["error"])
        # a daemon cannot be started without a server
        entry = vmw._load_session(lab.sid)
        next(h for h in entry["state"]["hosts"] if h["id"] == "host-01")["ntp_servers"] = []
        vmw._save_session(lab.sid, entry)
        self.assertIn("Add at least one NTP server", lab.act("host_service", host_name=H1, service="ntpd", service_action="start")["error"])


class PatchTests(SimpleTestCase):
    def test_patching_needs_maintenance_mode_and_maintenance_needs_an_evacuated_host(self):
        lab = _Lab("vmware-esxi-patch-pending")
        self.assertIn("maintenance mode", lab.act("install_updates", target_type="host", host_name=H1)["error"])
        res = lab.act("enter_maintenance", host_name=H1)
        self.assertFalse(res["ok"])
        self.assertIn("web-prod-01", res["error"])
        self.assertIn("fully automated", res["error"])

    def test_manual_vmotion_is_a_valid_route(self):
        lab = _Lab("vmware-esxi-patch-pending")
        for vm in ("web-prod-01", "api-prod-01"):
            self.assertTrue(lab.act("migrate_vm", vm_name=vm, target_host=H2)["ok"])
        self.assertTrue(lab.act("enter_maintenance", host_name=H1)["ok"])
        self.assertTrue(lab.act("install_updates", target_type="host", host_name=H1)["ok"])
        self.assertFalse(lab.tasks()["reboot"], "patched but not rebooted")
        self.assertTrue(lab.tasks()["patched"])
        self.assertTrue(lab.act("reboot_host", host_name=H1)["ok"])
        self.assertTrue(lab.act("exit_maintenance", host_name=H1)["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_drs_evacuates_in_fully_automated_mode(self):
        lab = _Lab("vmware-esxi-patch-pending")
        lab.act("set_drs_config", enabled=True, automation="fullyAutomated")
        self.assertTrue(lab.act("enter_maintenance", host_name=H1)["ok"])
        self.assertEqual({v["host_id"] for v in lab.state()["vms"] if v["name"] in ("web-prod-01", "api-prod-01")}, {"host-02"})

    def test_powering_off_a_production_vm_to_get_in_fails_the_zero_downtime_lab(self):
        lab = _Lab("vmware-esxi-patch-pending")
        lab.act("power_off", vm_name="api-prod-01")
        lab.act("power_off", vm_name="web-prod-01")
        _fix_patch(lab)
        for vm in ("api-prod-01", "web-prod-01"):
            lab.act("power_on", vm_name=vm)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("zero downtime", msg)

    def test_reboot_needs_an_evacuated_host_in_maintenance(self):
        lab = _Lab("vmware-esxi-patch-pending")
        self.assertIn("powered-on VM", lab.act("reboot_host", host_name=H1)["error"])
        lab2 = _Lab("vmware-esxi-patch-pending")
        for vm in ("web-prod-01", "api-prod-01"):
            lab2.act("migrate_vm", vm_name=vm, target_host=H2)
        self.assertIn("must be in maintenance mode", lab2.act("reboot_host", host_name=H1)["error"])


class AdmissionControlTests(SimpleTestCase):
    def test_power_on_is_refused_with_the_arithmetic(self):
        lab = _Lab("ha-admission-control-fail")
        res = lab.act("power_on", vm_name="web-prod-01")
        self.assertFalse(res["ok"])
        self.assertIn("failover level for vSphere HA", res["error"])
        self.assertIn("GB", res["error"])
        cap = _view(lab)["ha_capacity"]
        self.assertEqual(cap["allowable_mb"], 65536)
        self.assertEqual(cap["used_mb"], 57344)

    def test_equivalent_percentage_policy_is_a_valid_second_route(self):
        lab = _Lab("ha-admission-control-fail")
        lab.act("set_ha_config", policy="percent", percent=50)
        self.assertTrue(lab.act("power_on", vm_name="web-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_trimming_another_vms_reservation_is_valid_too(self):
        lab = _Lab("ha-admission-control-fail")
        lab.act("set_vm_reservation", vm_name="db-prod-01", memory_reservation_mb=8192)
        self.assertTrue(lab.act("power_on", vm_name="web-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_adding_a_host_adds_capacity(self):
        lab = _Lab("ha-admission-control-fail")
        res = lab.act("add_host", name="esxi-03.fixitlab.local", memory_gb=128)
        self.assertTrue(res["ok"], res)
        self.assertTrue(lab.act("power_on", vm_name="web-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_weakening_protection_is_not_a_fix(self):
        for change in ({"policy": "disabled"}, {"enabled": False}, {"policy": "percent", "percent": 10}):
            with self.subTest(change=change):
                lab = _Lab("ha-admission-control-fail")
                lab.act("set_ha_config", **change)
                lab.act("power_on", vm_name="web-prod-01")
                ok, msg = lab.verdict()
                self.assertFalse(ok, msg)

    def test_stopping_another_vm_is_refused_by_the_constraint(self):
        lab = _Lab("ha-admission-control-fail")
        lab.act("power_off", vm_name="monitor-prod-01")
        lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb=24576)
        lab.act("power_on", vm_name="web-prod-01")
        self.assertIn("powered off to make room", lab.verdict()[1])

    def test_reservation_and_policy_validation(self):
        lab = _Lab("ha-admission-control-fail")
        self.assertIn("cannot exceed", lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb=40000)["error"])
        self.assertIn("between 0", lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb=-5)["error"])
        self.assertIn("whole number", lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb="lots")["error"])
        # raising a running VM's reservation past the failover level is refused too
        lab.act("set_vm_reservation", vm_name="monitor-prod-01", memory_reservation_mb=0)
        lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb=8192)
        lab.act("power_on", vm_name="web-prod-01")
        self.assertIn("Insufficient resources", lab.act("set_vm_reservation", vm_name="web-prod-01", memory_reservation_mb=32768)["error"])
        self.assertIn("Admission control policy", lab.act("set_ha_config", policy="yolo")["error"])
        self.assertIn("between 1 and 99", lab.act("set_ha_config", percent=0)["error"])
        self.assertIn("between 1 and 1", lab.act("set_ha_config", host_failures=2)["error"])


class HaFailureTests(SimpleTestCase):
    def test_the_crashed_host_blocks_manual_recovery(self):
        lab = _Lab("vmware-ha-failure")
        self.assertIn("esxi-02", lab.act("power_on", vm_name="db-prod-01")["error"])
        self.assertIn("crashed", lab.act("reconnect_host", host_name=H2)["error"])

    def test_ha_restarted_the_monitor_but_not_the_database(self):
        lab = _Lab("vmware-ha-failure")
        mon = lab.vm("monitor-prod-01")
        self.assertEqual((mon["power"], mon["host_id"]), ("poweredOn", "host-01"))
        db = lab.vm("db-prod-01")
        self.assertEqual((db["power"], db["ha_restart_priority"]), ("poweredOff", "disabled"))
        self.assertFalse(lab.tasks()["override"])

    def test_fixing_the_override_makes_ha_restart_the_database_on_a_healthy_host(self):
        lab = _Lab("vmware-ha-failure")
        self.assertTrue(lab.act("set_vm_ha_override", vm_name="db-prod-01", restart_priority="medium")["ok"])
        db = lab.vm("db-prod-01")
        self.assertEqual((db["power"], db["host_id"]), ("poweredOn", "host-01"))
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_disabling_ha_or_host_monitoring_is_not_a_fix(self):
        lab = _Lab("vmware-ha-failure")
        lab.act("set_vm_ha_override", vm_name="db-prod-01", restart_priority="high")
        lab.act("set_ha_config", host_monitoring=False)
        self.assertFalse(lab.verdict()[0])
        lab2 = _Lab("vmware-ha-failure")
        lab2.act("set_ha_config", enabled=False)
        self.assertIn("HA was disabled", lab2.verdict()[1])

    def test_override_validation(self):
        lab = _Lab("vmware-ha-failure")
        self.assertIn("Restart priority", lab.act("set_vm_ha_override", vm_name="db-prod-01", restart_priority="urgent")["error"])
        self.assertIn("VM not found", lab.act("set_vm_ha_override", vm_name="nope", restart_priority="high")["error"])


class DrsTests(SimpleTestCase):
    def test_the_imbalance_is_derived_and_recommendations_exist(self):
        lab = _Lab("drs-disabled")
        view = _view(lab)
        loads = {h["id"]: h["cpu_pct"] for h in view["hosts"]}
        self.assertGreaterEqual(loads["host-01"], 60)
        self.assertEqual(loads["host-02"], 0)
        self.assertFalse(view["drs"]["enabled"])
        self.assertEqual(view["drs_recommendations"], [])

    def test_manual_automation_generates_recommendations_the_learner_must_apply(self):
        lab = _Lab("drs-disabled")
        lab.act("set_drs_config", enabled=True, automation="manual")
        recs = _view(lab)["drs_recommendations"]
        self.assertTrue(recs)
        self.assertEqual(recs[0]["to_id"], "host-02")
        self.assertFalse(lab.tasks()["balance"])
        self.assertTrue(lab.act("apply_drs_recommendation", vm_id=recs[0]["vm_id"])["ok"])
        t = lab.tasks()
        self.assertTrue(t["balance"])
        self.assertFalse(t["drs"], "manual DRS leaves the cluster to drift again; the ticket wants fully automated")
        self.assertFalse(lab.verdict()[0])

    def test_fully_automated_balances_at_once(self):
        lab = _Lab("drs-disabled")
        self.assertTrue(lab.act("set_drs_config", enabled=True, automation="fullyAutomated")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])
        self.assertEqual(_view(lab)["drs_recommendations"], [])

    def test_manual_vmotion_balances_but_does_not_enable_drs(self):
        lab = _Lab("drs-disabled")
        lab.act("migrate_vm", vm_name="db-prod-01", target_host=H2)
        t = lab.tasks()
        self.assertTrue(t["balance"])
        self.assertFalse(t["drs"])

    def test_run_drs_requires_drs_and_a_stale_recommendation_is_refused(self):
        lab = _Lab("drs-disabled")
        self.assertIn("must be enabled", lab.act("run_drs")["error"])
        self.assertIn("not enabled", lab.act("apply_drs_recommendation", vm_id="vm-db")["error"])
        lab.act("set_drs_config", enabled=True, automation="manual")
        self.assertIn("recommendation", lab.act("run_drs")["message"])
        self.assertIn("no longer valid", lab.act("apply_drs_recommendation", vm_id="vm-web")["error"])

    def test_powering_off_vms_is_not_a_way_to_balance(self):
        lab = _Lab("drs-disabled")
        lab.act("power_off", vm_name="db-prod-01")
        lab.act("set_drs_config", enabled=True, automation="fullyAutomated")
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("powered off", msg)

    def test_drs_validation(self):
        lab = _Lab("drs-disabled")
        self.assertIn("Automation level", lab.act("set_drs_config", automation="chaos")["error"])
        self.assertIn("between 1 and 5", lab.act("set_drs_config", threshold=9)["error"])


class NewClusterTests(SimpleTestCase):
    def test_each_requirement_is_its_own_task(self):
        lab = _Lab("vmware-enable-ha-drs")
        self.assertEqual(lab.tasks(), {"ha": False, "admission": False, "heartbeat": False, "drs": False})
        lab.act("set_ha_config", enabled=True, host_monitoring=True)
        self.assertEqual(lab.tasks(), {"ha": True, "admission": False, "heartbeat": False, "drs": False})
        lab.act("set_ha_config", policy="host_failures", host_failures=1)
        lab.act("set_ha_config", hb_datastores=["ds-01"])
        t = lab.tasks()
        self.assertTrue(t["admission"])
        self.assertFalse(t["heartbeat"])

    def test_heartbeat_datastores_must_be_shared_and_accessible(self):
        lab = _Lab("vmware-enable-ha-drs")
        bad = lab.act("set_ha_config", hb_datastores=["ds-03"])  # local datastore: one host only
        self.assertFalse(bad["ok"])
        self.assertIn("at least two hosts", bad["error"])
        self.assertIn("must be a list", lab.act("set_ha_config", hb_datastores="ds-01")["error"])
        self.assertIn("at most five", lab.act("set_ha_config", hb_datastores=["ds-01"] * 6)["error"])

    def test_a_percentage_policy_does_not_satisfy_the_runbook(self):
        lab = _Lab("vmware-enable-ha-drs")
        lab.act("set_ha_config", enabled=True, host_monitoring=True, policy="percent", percent=50, hb_datastores=["ds-01", "ds-02"])
        lab.act("set_drs_config", enabled=True, automation="fullyAutomated")
        self.assertFalse(lab.tasks()["admission"])
        self.assertFalse(lab.verdict()[0])

    def test_a_disconnected_host_fails_the_constraint(self):
        lab = _Lab("vmware-enable-ha-drs")
        _fix_new_cluster(lab)
        entry = vmw._load_session(lab.sid)
        entry["state"]["hosts"][1]["status"] = "disconnected"
        vmw._save_session(lab.sid, entry)
        self.assertIn("not connected", lab.verdict()[1])


class ConsoleViewTests(SimpleTestCase):
    def test_state_read_exposes_cluster_and_host_models_for_the_panels(self):
        lab = _Lab("vmware-enable-ha-drs")
        inv = _view(lab)
        self.assertEqual(inv["lab"]["total"], 4)
        self.assertIn("ha", inv)
        self.assertIn("drs", inv)
        self.assertIn("ha_capacity", inv)
        h = inv["hosts"][0]
        self.assertTrue({"vpxa", "hostd", "ntpd", "TSM-SSH"} <= set(h["services"]))
        self.assertTrue(h["vmkernel"])

    def test_legacy_sessions_do_not_get_the_cluster_model(self):
        lab = _Lab("vm-tools-outdated")
        inv = _view(lab)
        self.assertNotIn("ha_capacity", inv)
        self.assertNotIn("services", inv["hosts"][0])
        # the legacy reconnect handler still runs for a session without the cluster model
        self.assertTrue(lab.act("reconnect_host", host_name=H1)["ok"])


class HostProfileLabTests(SimpleTestCase):
    def test_remediating_to_the_bad_profile_does_not_pass(self):
        lab = _Lab("vm-host-profile-drift")
        for action in ("enter_maintenance", "remediate_host_profile", "exit_maintenance"):
            lab.act(action, host_name=H2)
        lab.act("check_host_profile_compliance", name="prod-profile")
        self.assertFalse(lab.verdict()[0])
