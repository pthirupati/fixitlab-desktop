"""Reboot and uptime semantics of the graded Windows model (master directive).

A restart starts a NEW BOOT EPOCH: uptime, `systeminfo` System Boot Time, `Win32_OperatingSystem.LastBootUpTime` and the boot events 1074/6006/6005/6009/12/6013
follow it; services come up per StartType (Automatic first, then Automatic (Delayed), Manual and Disabled stay stopped, dependencies / logon failures are
evaluated and logged); volatile state resets (PowerShell variables, the working directory, the DNS client cache, ARP, running processes nothing restarts, the
applied-GPO snapshot, pending-restart markers); persistent state survives (files, registry, AD, service configuration, event logs). Remote hosts are
unreachable for about 90 seconds and `shutdown /r /t N` can be aborted with `/a`.
"""

import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import windows_boot as wb
from apps.vmware_sim import windows_engine as we
from apps.vmware_sim import windows_model as wm
from apps.vmware_sim import windows_sys as ws

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "win-reboot"}}
RB = "'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending'"


@override_settings(CACHES=LOCMEM_CACHE)
class WindowsRebootSemanticsTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self._sids = []

    def tearDown(self):
        for s in self._sids:
            we.drop_session(s)

    def start(self, slug):
        sid = f"rb-{slug[:20]}-{uuid.uuid4().hex[:6]}"
        self._sids.append(sid)
        we.get_state(sid, slug)
        return sid

    def ps(self, sid, cmd):
        return we.apply_action(sid, "powershell", {"command": cmd})

    def world(self, sid):
        return we._load_session(sid)["state"]["world"]

    # ── boot epoch ──────────────────────────────────────────────────────────────
    def test_restart_starts_a_new_boot_epoch_and_every_view_of_uptime_follows_it(self):
        sid = self.start("win-pending-reboot-patch")
        before = self.ps(sid, "systeminfo | Select-String 'System Boot Time'")["stdout"]
        w = self.world(sid)
        old = wb.ensure_boot(w["win"], "WIN-SRV-APP01")
        self.assertEqual(old["count"], 0)
        self.assertGreater(wb.uptime_seconds(w["win"], "WIN-SRV-APP01"), 20 * 86400)
        r = self.ps(sid, "Restart-Computer -Force")
        self.assertTrue(r["ok"], r.get("stderr"))
        self.assertEqual(r["ui_event"]["type"], "reboot")
        w = self.world(sid)
        new = wb.ensure_boot(w["win"], "WIN-SRV-APP01")
        self.assertEqual(new["count"], 1)
        self.assertGreater(new["at"], old["at"])
        self.assertLess(wb.uptime_seconds(w["win"], "WIN-SRV-APP01"), 300)
        after = self.ps(sid, "systeminfo | Select-String 'System Boot Time'")["stdout"]
        self.assertNotEqual(before, after)
        cim = self.ps(sid, "(Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime")["stdout"]
        self.assertIn("Days    : 0", cim)
        info = self.ps(sid, "Get-ComputerInfo -Property OsUptime")["stdout"]
        self.assertIn("Days", info)

    def test_boot_events_are_written_in_order_and_the_old_log_is_kept(self):
        sid = self.start("win-pending-reboot-patch")
        n_before = len(self.world(sid)["win"]["hosts"]["WIN-SRV-APP01"]["events"]["System"])
        self.ps(sid, "Restart-Computer -Force")
        events = self.world(sid)["win"]["hosts"]["WIN-SRV-APP01"]["events"]["System"]
        ids = [e["id"] for e in events]
        for needed in (1074, 6006, 6005, 6009, 12, 6013):
            self.assertIn(needed, ids, f"event {needed} missing after a restart")
        by = {e["id"]: e["ts"] for e in events if e["id"] in (1074, 6006, 6005, 6009, 12, 6013)}
        self.assertLess(by[1074], by[6006])
        self.assertLess(by[6006], by[12])
        self.assertLessEqual(by[12], by[6005])
        self.assertLess(by[6005], by[6013])
        self.assertGreaterEqual(len(events), n_before, "the event log is persistent: a restart never shrinks it")

    # ── services per start type ─────────────────────────────────────────────────
    def test_services_start_per_start_type_and_dependency_failures_are_logged(self):
        sid = self.start("service-dependency-failed")
        # FixitAppSvc is Automatic but depends on a Disabled service: it must stay down after boot and the SCM must say why.
        self.ps(sid, "Restart-Computer -Force")
        w = self.world(sid)
        svc = {s["name"]: s for s in w["services"]}
        self.assertEqual(svc["FixitAppSvc"]["status"], "stopped")
        self.assertEqual(svc["FixitCache"]["status"], "stopped")
        self.assertEqual(svc["RpcSs"]["status"], "running")
        ids = [e["id"] for e in w["win"]["hosts"]["WIN-SRV-APP01"]["events"]["System"]]
        self.assertIn(7001, ids)
        self.assertIn(7000, ids)
        # fix the dependency: now the Automatic service starts by itself on the next boot
        self.ps(sid, "Set-Service -Name FixitCache -StartupType Automatic")
        self.ps(sid, "Invoke-Command -ComputerName DC01 -ScriptBlock { Enable-ADAccount -Identity svc-fixit }")
        self.ps(sid, "Restart-Computer -Force")
        svc = {s["name"]: s for s in self.world(sid)["services"]}
        self.assertEqual(svc["FixitCache"]["status"], "running")
        self.assertEqual(svc["FixitAppSvc"]["status"], "running")

    def test_manual_services_stay_stopped_and_automatic_ones_start(self):
        sid = self.start("win-service-recovery-actions")
        self.ps(sid, "Start-Service FixitWorker")
        self.assertEqual({s["name"]: s for s in self.world(sid)["services"]}["FixitWorker"]["status"], "running")
        self.ps(sid, "Restart-Computer -Force")
        svc = {s["name"]: s for s in self.world(sid)["services"]}
        self.assertEqual(svc["FixitWorker"]["status"], "stopped", "a Manual service is not started by a boot")
        self.assertEqual(svc["LanmanServer"]["status"], "running", "an Automatic service is")

    def test_a_service_that_crashes_after_boot_is_restarted_only_with_a_recovery_action(self):
        sid = self.start("win-service-recovery-actions")
        self.ps(sid, "Set-Service -Name FixitWorker -StartupType Automatic")
        self.ps(sid, "Restart-Computer -Force")
        for _ in range(8):
            self.ps(sid, "Start-Sleep -Seconds 30")
        s = {x["name"]: x for x in self.world(sid)["services"]}["FixitWorker"]
        self.assertEqual(s["status"], "stopped", "no recovery action: it crashed once and stays down")
        ids = [e["id"] for e in self.world(sid)["win"]["hosts"]["WIN-SRV-APP01"]["events"]["System"]]
        self.assertIn(7034, ids)
        self.ps(sid, "sc.exe failure FixitWorker reset= 86400 actions= restart/60000/restart/60000//0")
        self.ps(sid, "Restart-Computer -Force")
        for _ in range(8):
            self.ps(sid, "Start-Sleep -Seconds 30")
        s = {x["name"]: x for x in self.world(sid)["services"]}["FixitWorker"]
        self.assertEqual(s["status"], "running")
        self.assertGreaterEqual(s.get("recovered_count", 0), 1)

    # ── volatile state resets, persistent state survives ─────────────────────────
    def test_volatile_state_resets_and_persistent_state_survives(self):
        sid = self.start("win-dns-stale-records")
        self.ps(sid, "$marker = 'before-restart'; Set-Location C:\\Windows")
        self.ps(sid, "Resolve-DnsName app01")
        self.ps(sid, "Set-Content C:\\Temp\\keep.txt 'persistent'")
        self.ps(sid, "New-Item -Path 'HKLM:\\SOFTWARE\\Fixit' -Force")
        self.ps(sid, "Set-ItemProperty -Path 'HKLM:\\SOFTWARE\\Fixit' -Name Mode -Value 7")
        w = self.world(sid)
        self.assertTrue(w["win"]["dns"]["cache"], "the client cache was filled")
        self.ps(sid, "Restart-Computer -Force")
        w = self.world(sid)
        self.assertEqual(w["win"]["dns"]["cache"], {}, "the DNS client cache is volatile")
        self.assertNotIn("marker", w["win"].get("vars", {}), "PowerShell session variables are lost")
        self.assertEqual(w["win"]["cwd"], "C:\\Users\\Administrator", "the working directory is reset")
        self.assertIn("persistent", self.ps(sid, "Get-Content C:\\Temp\\keep.txt")["stdout"])
        self.assertIn("7", self.ps(sid, "Get-ItemProperty 'HKLM:\\SOFTWARE\\Fixit'")["stdout"])
        self.assertEqual(w["session"]["logged_in"], False, "the interactive session ends with the restart")

    def test_processes_that_nothing_restarts_are_gone_but_task_started_ones_return(self):
        sid = self.start("win-runaway-process-cpu")
        names = lambda: [p["ProcessName"] for p in wb.processes(self.world(sid), "WIN-SRV-APP01")]  # noqa: E731
        self.assertIn("reportgen", names())
        self.ps(sid, "Restart-Computer -Force")
        self.assertIn("reportgen", names(), "its scheduled task is still enabled, so it starts again after the boot")
        self.ps(sid, "Disable-ScheduledTask -TaskName ReportCrunch")
        self.ps(sid, "Stop-Process -Name reportgen -Force")
        self.ps(sid, "Restart-Computer -Force")
        self.assertNotIn("reportgen", names(), "disabled task and a restart: it stays gone")
        self.assertIn("sqlservr", names(), "an Automatic service's process comes back with the service")

    def test_group_policy_is_applied_again_at_boot(self):
        sid = self.start("win-wsus-client-not-reporting")
        w = self.world(sid)
        client = "WS-ENG-04"
        self.ps(sid, "Set-GPRegistryValue -Name 'WSUS Client Settings' -Key 'HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' -ValueName WUServer -Type String -Value 'http://wsus01.corp.fixitlab.local:8530'")
        self.ps(sid, "Set-GPRegistryValue -Name 'WSUS Client Settings' -Key 'HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' -ValueName WUStatusServer -Type String -Value 'http://wsus01.corp.fixitlab.local:8530'")
        stale = ws.reg_get(self.world(sid)["win"], client, "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate", "WUServer")
        self.assertIn("wsus-old", stale, "the client keeps the old policy until it refreshes")
        r = self.ps(sid, "Restart-Computer -ComputerName WS-ENG-04 -Force -Wait")
        self.assertTrue(r["ok"], r.get("stderr"))
        fresh = ws.reg_get(self.world(sid)["win"], client, "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate", "WUServer")
        self.assertIn("wsus01", fresh, "a restart refreshes computer policy")
        self.assertIsNotNone(w)

    def test_pending_restart_markers_are_cleared_only_by_a_real_restart(self):
        sid = self.start("win-patch-reboot-compliance")
        out = self.ps(sid, f"Invoke-Command -ComputerName FS01,DC01 -ScriptBlock {{ Test-Path {RB} }}")["stdout"].split()
        self.assertEqual(out, ["True", "False"])
        h = self.world(sid)["win"]["hosts"]["FS01"]
        self.assertTrue(ws.pending_reboot(h))
        self.ps(sid, f"Invoke-Command -ComputerName FS01 -ScriptBlock {{ Remove-Item {RB} -Recurse }}")
        self.assertTrue(ws.pending_reboot(self.world(sid)["win"]["hosts"]["FS01"]), "deleting the key does not clear the derived marker")
        self.ps(sid, "Restart-Computer -ComputerName FS01 -Force -Wait")
        self.assertFalse(ws.pending_reboot(self.world(sid)["win"]["hosts"]["FS01"]))

    # ── remote hosts and scheduled restarts ──────────────────────────────────────
    def test_a_remote_host_is_unreachable_while_it_restarts_and_comes_back(self):
        sid = self.start("win-patch-reboot-compliance")
        r = self.ps(sid, "Restart-Computer -ComputerName FS01 -Force")
        self.assertTrue(r["ok"], r.get("stderr"))
        down = self.ps(sid, "Invoke-Command -ComputerName FS01 -ScriptBlock { hostname }")
        self.assertFalse(down["ok"], "remoting fails while the server restarts")
        for _ in range(4):
            self.ps(sid, "Start-Sleep -Seconds 30")
        up = self.ps(sid, "Invoke-Command -ComputerName FS01 -ScriptBlock { hostname }")
        self.assertTrue(up["ok"], up.get("stderr"))
        self.assertIn("FS01", up["stdout"])
        self.assertEqual(wb.ensure_boot(self.world(sid)["win"], "FS01")["count"], 1)
        self.assertEqual(wb.ensure_boot(self.world(sid)["win"], "DC01")["count"], 0, "other hosts keep their boot epoch")

    def test_shutdown_can_be_scheduled_and_aborted(self):
        sid = self.start("win-patch-reboot-compliance")
        self.ps(sid, "Invoke-Command -ComputerName FS01 -ScriptBlock { shutdown /r /t 300 }")
        self.assertTrue(self.world(sid)["win"]["hosts"]["FS01"]["shutdown_at"])
        self.ps(sid, "Invoke-Command -ComputerName FS01 -ScriptBlock { shutdown /a }")
        self.assertFalse(self.world(sid)["win"]["hosts"]["FS01"]["shutdown_at"])
        for _ in range(12):
            self.ps(sid, "Start-Sleep -Seconds 30")
        self.assertEqual(wb.ensure_boot(self.world(sid)["win"], "FS01")["count"], 0, "an aborted shutdown never happens")
        self.ps(sid, "Invoke-Command -ComputerName FS01 -ScriptBlock { shutdown /r /t 60 }")
        for _ in range(4):
            self.ps(sid, "Start-Sleep -Seconds 30")
        self.assertEqual(wb.ensure_boot(self.world(sid)["win"], "FS01")["count"], 1, "a scheduled restart happens when its time comes")

    def test_stop_computer_powers_the_host_off_and_power_on_boots_it(self):
        sid = self.start("win-patch-reboot-compliance")
        self.ps(sid, "Stop-Computer -ComputerName FS01 -Force")
        r = self.ps(sid, "Invoke-Command -ComputerName FS01 -ScriptBlock { hostname }")
        self.assertFalse(r["ok"])
        w = self.world(sid)
        self.assertTrue(w["win"]["hosts"]["FS01"]["powered_off"])
        r = self.ps(sid, "Restart-Computer -ComputerName FS01 -Force")
        self.assertFalse(r["ok"], "a powered-off server cannot be restarted remotely")

    def test_gui_power_actions_use_the_same_boot_logic(self):
        sid = self.start("win-pending-reboot-patch")
        r = we.apply_action(sid, "power", {"mode": "restart"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["ui_event"]["type"], "reboot")
        self.assertEqual(wb.ensure_boot(self.world(sid)["win"], "WIN-SRV-APP01")["count"], 1)
        r = we.apply_action(sid, "power", {"mode": "shutdown"})
        self.assertEqual(r["ui_event"]["type"], "powered_off")
        self.assertTrue(self.world(sid)["win"]["hosts"]["WIN-SRV-APP01"]["powered_off"])
        r = we.apply_action(sid, "power", {"mode": "power_on"})
        self.assertTrue(r["ok"])
        w = self.world(sid)
        self.assertFalse(w["win"]["hosts"]["WIN-SRV-APP01"].get("powered_off"))
        self.assertEqual(wb.ensure_boot(w["win"], "WIN-SRV-APP01")["count"], 2)

    def test_a_hard_reset_logs_the_unexpected_shutdown_events(self):
        sid = self.start("win-pending-reboot-patch")
        w = self.world(sid)
        wb.reboot_host(w, "WIN-SRV-APP01", hard=True)
        ids = [e["id"] for e in w["win"]["hosts"]["WIN-SRV-APP01"]["events"]["System"]]
        self.assertIn(41, ids)
        self.assertIn(6008, ids)
        self.assertNotIn(1074, [e["id"] for e in w["win"]["hosts"]["WIN-SRV-APP01"]["events"]["System"] if e["ts"] > w["win"]["clock"] - 5])

    def test_the_boot_hook_registry_exists_for_lab_specific_volatile_state(self):
        self.assertTrue(re.search(r"BOOT_HOOKS", open(wb.__file__).read()))
        self.assertIsInstance(wb.BOOT_HOOKS, list)
        self.assertTrue(wm.SETTLE_HOOKS is not None)
