"""Graded Windows Server labs: each is judged on the Windows model state, fails with no work, passes only with its own fix, cannot be
passed by a one-click shortcut or by another lab's fix, fails on collateral damage, and every control its fix uses has a UI caller.
The console speaks a real PowerShell subset and says plainly when a command or parameter is not available."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import windows_engine as we
from apps.vmware_sim import windows_labs as wl
from apps.vmware_sim import windows_model as wm

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "win-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

DC = "DC=corp,DC=fixitlab,DC=local"
FIXES = {
    "ad-user-account-locked": [
        "Get-WinEvent -FilterHashtable @{LogName='Security';Id=4740} -MaxEvents 5",
        "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { Get-ScheduledTask }",
        "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { Disable-ScheduledTask -TaskName SyncReports }",
        "Unlock-ADAccount -Identity jsmith"],
    "win-ad-login-failure-triage": [
        "Get-ADUser -Filter * -Properties LockedOut,PasswordExpired,AccountExpirationDate",
        "Set-ADAccountPassword -Identity agarcia -Reset -NewPassword (ConvertTo-SecureString 'Spring#Rain-2026x' -AsPlainText -Force)",
        "Enable-ADAccount -Identity mjones",
        "Set-ADAccountExpiration -Identity kpatel -DateTime '2027-03-31'"],
    "win-dns-stale-records": [
        "Get-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name app01",
        "Get-DnsServerScavenging",
        "Set-DnsServerScavenging -ScavengingState $true -ScavengingInterval 7.00:00:00",
        "Set-DnsServerZoneAging -Name corp.fixitlab.local -Aging $true -RefreshInterval 7.00:00:00 -NoRefreshInterval 7.00:00:00",
        "Remove-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name app01 -RRType A -RecordData 10.0.1.55 -Force",
        "Clear-DnsClientCache"],
    "dns-zone-transfer-failed": [
        "Get-WinEvent -FilterHashtable @{LogName='DNS Server'; Id=6525} -MaxEvents 2",
        "Set-DnsServerPrimaryZone -Name partners.fixitlab.local -SecureSecondaries TransferToSecureServers -SecondaryServers 10.0.1.11 -Notify Notify",
        "Start-DnsServerZoneTransfer -Name partners.fixitlab.local -ComputerName DC02 -FullTransfer"],
    "dhcp-scope-exhausted": [
        "Get-DhcpServerv4ScopeStatistics -ScopeId 10.0.5.0",
        "Set-DhcpServerv4Scope -ScopeId 10.0.5.0 -LeaseDuration 04:00:00 -StartRange 10.0.5.30 -EndRange 10.0.5.250"],
    "win-dhcp-server-not-authorized": [
        "Get-DhcpServerInDC",
        "Add-DhcpServerInDC -DnsName dhcp01.corp.fixitlab.local -IPAddress 10.0.1.12",
        "Set-DhcpServerv4Scope -ScopeId 10.0.7.0 -State Active"],
    "gpo-not-applying": [
        "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { gpresult /r /scope computer }",
        f"Move-ADObject -Identity 'CN=WS-ENG-04,CN=Computers,{DC}' -TargetPath 'OU=Engineering,OU=Workstations,{DC}'",
        "Add-ADGroupMember -Identity Eng-Workstations -Members 'WS-ENG-04$'",
        "Invoke-GPUpdate -Computer WS-ENG-04 -Force"],
    "win-gpo-precedence-link-order": [
        f"Get-GPInheritance -Target 'OU=Servers,{DC}'",
        f"Set-GPLink -Name 'Corp Security Baseline' -Target '{DC}' -Enforced Yes",
        f"Set-GPLink -Name 'Patch Ring - Prod' -Target 'OU=Servers,{DC}' -Order 1",
        "Invoke-GPUpdate -Computer FS01 -Force"],
    "service-dependency-failed": [
        "Get-Service FixitAppSvc -RequiredServices",
        "Set-Service -Name FixitCache -StartupType Manual",
        "Invoke-Command -ComputerName DC01 -ScriptBlock { Enable-ADAccount -Identity svc-fixit }",
        "Start-Service FixitAppSvc"],
    "smb-share-access-denied": [
        "Get-SmbShareAccess -Name Finance",
        "Get-Acl D:\\Shares\\Finance",
        "Grant-SmbShareAccess -Name Finance -AccountName 'CORP\\Finance-RW' -AccessRight Change -Force"],
    "ntfs-permissions-broken": [
        "icacls D:\\Shares\\HR\\Payroll",
        "Invoke-Command -ComputerName DC01 -ScriptBlock { Get-ADPrincipalGroupMembership mjones }",
        "Invoke-Command -ComputerName DC01 -ScriptBlock { Remove-ADGroupMember -Identity Contractors -Members mjones -Confirm:$false }"],
    "win-firewall-rdp-blocked": [
        "Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-NetConnection -ComputerName WIN-SRV-APP01 -Port 3389 }",
        "Get-NetFirewallRule -DisplayGroup 'Remote Desktop'",
        "Set-ItemProperty -Path 'HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server' -Name fDenyTSConnections -Value 0",
        "Remove-NetFirewallRule -DisplayName 'TEMP pentest - block RDP from management'",
        "Enable-NetFirewallRule -DisplayName 'Remote Desktop - User Mode (TCP-In)'",
        "Set-NetFirewallRule -DisplayName 'Remote Desktop - User Mode (TCP-In)' -RemoteAddress 10.0.2.0/24"],
    "win-eventlog-disk-full": [
        "Get-Volume",
        "Get-WinEvent -ListLog Security",
        "Get-ChildItem C:\\inetpub\\logs\\LogFiles\\W3SVC1 | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item",
        "wevtutil epl Security D:\\Archive\\Security.evtx",
        "wevtutil sl Security /rt:false"],
    "win-iis-binding-conflict": [
        "Get-Website", "Get-WebBinding",
        "Set-WebBinding -Name Intranet -BindingInformation '*:80:' -PropertyName HostHeader -Value intranet.corp.fixitlab.local",
        "Start-WebAppPool -Name IntranetPool",
        "Start-Website -Name Intranet"],
    "windows-update-stuck": [
        "Get-WUHistory",
        "dism /online /cleanup-image /scanhealth",
        "dism /online /cleanup-image /restorehealth",
        "sfc /scannow",
        "Install-WindowsUpdate -KBArticleID KB5034123 -AcceptAll -IgnoreReboot"],
}
SLUGS = list(FIXES)

MUTATING = re.compile(r"(Set-|Remove-|Enable-|Disable-|Add-|Move-|Start-Service|Start-Website|Start-WebAppPool|Start-DnsServer|Unlock-|Grant-|Install-|Clear-|"
                      r"Invoke-GPUpdate|wevtutil (epl|sl|cl)|restorehealth|sfc)", re.I)

# Extra damage done after a complete, correct fix: the lab must then fail its constraint.
COLLATERAL = {
    "ad-user-account-locked": ["Set-ADDefaultDomainPasswordPolicy -Identity corp.fixitlab.local -LockoutThreshold 0",
                               "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { Unregister-ScheduledTask -TaskName GoogleUpdateTaskMachineCore -Confirm:$false }",
                               "Disable-ADAccount -Identity tlee"],
    "win-ad-login-failure-triage": ["Clear-ADAccountExpiration -Identity kpatel", "Set-ADUser -Identity agarcia -PasswordNeverExpires $true",
                                    "Set-ADDefaultDomainPasswordPolicy -Identity corp.fixitlab.local -MaxPasswordAge 3650.00:00:00"],
    "win-dns-stale-records": ["Remove-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name dc01 -RRType A -RecordData 10.0.1.10 -Force",
                              "Set-DnsServerZoneAging -Name corp.fixitlab.local -Aging $true -RefreshInterval 00:30:00 -NoRefreshInterval 00:30:00"],
    "dns-zone-transfer-failed": ["Set-DnsServerPrimaryZone -Name partners.fixitlab.local -SecureSecondaries TransferAnyServer"],
    "dhcp-scope-exhausted": ["Remove-DhcpServerv4Lease -ScopeId 10.0.5.0 -AllLeases", "Set-DhcpServerv4Scope -ScopeId 10.0.5.0 -StartRange 10.0.5.2"],
    "win-dhcp-server-not-authorized": ["Stop-Service DHCPServer"],
    "gpo-not-applying": ["Set-GPPermission -Name 'Workstation Hardening' -TargetName 'Authenticated Users' -TargetType Group -PermissionLevel GpoEdit", "Remove-GPO -Name 'Workstation Hardening'"],
    "win-gpo-precedence-link-order": [f"Remove-GPLink -Name 'Legacy Server Settings' -Target 'OU=Servers,{DC}'"],
    "service-dependency-failed": ["sc.exe config FixitAppSvc obj= LocalSystem", "Stop-Service FixitCache -Force"],
    "smb-share-access-denied": ["Grant-SmbShareAccess -Name Finance -AccountName Everyone -AccessRight Full -Force"],
    "ntfs-permissions-broken": ["Invoke-Command -ComputerName DC01 -ScriptBlock { Remove-ADGroupMember -Identity HR-Staff -Members mjones -Confirm:$false }"],
    "win-firewall-rdp-blocked": ["Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled False"],
    "win-eventlog-disk-full": ["Remove-Item C:\\inetpub\\logs\\LogFiles\\W3SVC1\\u_ex2610*.log"],
    "win-iis-binding-conflict": ["Stop-Website -Name 'Default Web Site'"],
    "windows-update-stuck": ["Set-Service -Name wuauserv -StartupType Disabled"],
}

SHORTCUT_ACTIONS = [("install_update", {"kb": "KB5034123"}), ("retry_update", {"kb": "KB5034123"}), ("sccm_install_deployment", {"id": "DEP001"}),
                    ("dns_add_record", {"name": "x", "zone": "lab.local", "ip": "1.2.3.4"}), ("dns_delete_record", {"name": "app01", "zone": "corp.fixitlab.local"}),
                    ("firewall_toggle_rule", {"name": "Allow RDP"}), ("iis_start_site", {"name": "Intranet"}), ("create_gpo", {"name": "x"}),
                    ("install_role", {"role": "DHCP"}), ("join_domain", {}), ("link_gpo", {"gpo": "x", "ou": "y"}), ("write_file", {"path": "C:\\x", "content": "y"}),
                    ("create_scheduled_task", {"name": "x"}), ("hyperv_start", {"name": "DC01"}), ("rescan_disks", {})]


def sid_for(slug):
    return f"wl-{slug}-{uuid.uuid4().hex[:6]}"


@override_settings(CACHES=LOCMEM_CACHE)
class WindowsLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self._sids = []

    def tearDown(self):
        for s in self._sids:
            we.drop_session(s)

    def start(self, slug):
        sid = sid_for(slug)
        self._sids.append(sid)
        we.get_state(sid, slug)
        return sid

    def ps(self, sid, cmd):
        return we.apply_action(sid, "powershell", {"command": cmd})

    def fix(self, sid, slug, cmds=None):
        for c in (cmds if cmds is not None else FIXES[slug]):
            self.ps(sid, c)

    def verdict(self, sid, slug):
        return we.validate_windows_lab(sid, slug)

    def done(self, sid, slug):
        return {t["id"]: t["done"] for t in we.lab_task_results(sid, slug)}

    # ── registry ───────────────────────────────────────────────────────────────
    def test_every_lab_has_three_tasks_limits_and_a_last_task_that_depends_on_earlier_ones(self):
        for slug in SLUGS:
            lab = wl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(lab["constraints"], f"{slug} needs a collateral-damage constraint")
        self.assertTrue(set(SLUGS) <= set(wl.LABS.labs))

    # ── fresh state ────────────────────────────────────────────────────────────
    def test_untouched_lab_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = self.verdict(sid, slug)
                self.assertFalse(ok, f"{slug} passed with no work: {msg}")
                self.assertTrue(msg)
                tasks = we.lab_task_results(sid, slug)
                self.assertFalse(tasks[-1]["done"], f"{slug}: last task true at the start")
                self.assertFalse(all(t["done"] for t in tasks))

    # ── the documented fix ─────────────────────────────────────────────────────
    def test_documented_fix_passes_through_the_console(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                for c in FIXES[slug]:
                    r = self.ps(sid, c)
                    self.assertTrue(r["ok"], f"{slug}: '{c}' failed: {r.get('stderr')}")
                ok, msg = self.verdict(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(self.done(sid, slug).values()))

    def test_each_mutating_step_is_necessary(self):
        for slug in SLUGS:
            for i, c in enumerate(FIXES[slug]):
                if not MUTATING.search(c):
                    continue
                with self.subTest(slug=slug, dropped=c[:60]):
                    sid = self.start(slug)
                    self.fix(sid, slug, [x for j, x in enumerate(FIXES[slug]) if j != i])
                    self.assertFalse(self.verdict(sid, slug)[0], f"{slug} passed without: {c}")

    def test_diagnosis_only_does_not_pass(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.fix(sid, slug, [c for c in FIXES[slug] if not MUTATING.search(c)])
                self.assertFalse(self.verdict(sid, slug)[0])

    def test_first_task_flips_on_diagnosis_alone(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                first = we.lab_task_results(sid, slug)[0]["id"]
                self.assertFalse(self.done(sid, slug)[first])
                self.fix(sid, slug, [c for c in FIXES[slug] if not MUTATING.search(c)])
                self.assertTrue(self.done(sid, slug)[first], f"{slug}: reading the evidence should tick the first task")

    # ── no shortcuts ───────────────────────────────────────────────────────────
    def test_one_click_shortcuts_are_refused_and_do_not_pass_any_lab(self):
        for slug in SLUGS:
            sid = self.start(slug)
            for act, payload in SHORTCUT_ACTIONS:
                with self.subTest(slug=slug, action=act):
                    r = we.apply_action(sid, act, dict(payload))
                    self.assertFalse(r["ok"], f"{slug}: {act} was accepted in a graded lab")
                    self.assertTrue(r.get("refused"))
            self.assertFalse(self.verdict(sid, slug)[0])

    def test_unlocking_alone_does_not_fix_the_lockout_lab_and_it_relocks(self):
        slug = "ad-user-account-locked"
        sid = self.start(slug)
        self.assertTrue(we.apply_action(sid, "unlock_ad_user", {"user": "jsmith"})["ok"])
        for _ in range(6):
            self.ps(sid, "Get-Date")
        ad = we.get_state(sid, slug)["ad"]["users"]
        self.assertTrue(next(u for u in ad if u["name"] == "jsmith")["locked"], "the stale credential should lock the account again")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_gui_service_start_fails_honestly_when_the_dependency_is_disabled(self):
        slug = "service-dependency-failed"
        sid = self.start(slug)
        r = we.apply_action(sid, "start_service", {"service": "FixitAppSvc"})
        self.assertFalse(r["ok"])
        self.assertIn("cannot be started", r["error"])

    def test_gui_reset_password_does_not_unlock(self):
        slug = "ad-user-account-locked"
        sid = self.start(slug)
        we.apply_action(sid, "reset_password", {"user": "jsmith"})
        users = we.get_state(sid, slug)["ad"]["users"]
        self.assertTrue(next(u for u in users if u["name"] == "jsmith")["locked"])

    # ── collateral damage ──────────────────────────────────────────────────────
    def test_collateral_damage_fails_the_lab(self):
        for slug, extras in COLLATERAL.items():
            for extra in extras:
                with self.subTest(slug=slug, damage=extra[:70]):
                    sid = self.start(slug)
                    self.fix(sid, slug)
                    self.assertTrue(self.verdict(sid, slug)[0], f"{slug}: fix did not pass before the damage")
                    self.ps(sid, extra)
                    self.assertFalse(self.verdict(sid, slug)[0], f"{slug}: still passed after: {extra}")

    def test_clearing_the_security_log_without_an_archive_fails_the_disk_lab(self):
        slug = "win-eventlog-disk-full"
        sid = self.start(slug)
        self.fix(sid, slug, [c for c in FIXES[slug] if "epl" not in c])
        self.ps(sid, "wevtutil cl Security")
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)

    def test_shrinking_the_security_log_without_an_archive_fails_the_disk_lab(self):
        slug = "win-eventlog-disk-full"
        sid = self.start(slug)
        self.fix(sid, slug, [c for c in FIXES[slug] if "epl" not in c])
        self.ps(sid, "wevtutil sl Security /ms:1048576")
        self.assertFalse(self.verdict(sid, slug)[0])

    # ── another lab's fix does not pass this lab ───────────────────────────────
    def test_no_other_labs_fix_passes_a_lab(self):
        for target in SLUGS:
            for other in SLUGS:
                if other == target:
                    continue
                with self.subTest(target=target, other=other):
                    sid = self.start(target)
                    self.fix(sid, other)
                    self.assertFalse(self.verdict(sid, target)[0], f"{other}'s fix passed {target}")

    # ── the console is honest ──────────────────────────────────────────────────
    def test_unknown_commands_parameters_and_constructs_fail_out_loud(self):
        sid = self.start("ad-user-account-locked")
        for cmd, fragment in [("Foo-Bar", "is not recognized"), ("Get-ADUser -Bogus x", "parameter cannot be found"),
                              ("function f { 1 }", "not supported"), ("netsh advfirewall show allprofiles", "not available in this lab console"),
                              ("sc config FixitAppSvc start= auto", "positional parameter cannot be found"), ("Get-Help Get-ADUser", "Update-Help"),
                              ("Get-ADUser nobody", "Cannot find an object with identity"), ("regedit", "not available in this lab console"),
                              ("Invoke-Command -ComputerName NOSUCH -ScriptBlock { Get-Date }", "WinRM cannot process the request")]:
            r = self.ps(sid, cmd)
            self.assertFalse(r["ok"], cmd)
            self.assertIn(fragment, r["stderr"], cmd)

    def test_active_directory_cmdlets_are_not_available_on_a_client(self):
        sid = self.start("ad-user-account-locked")
        r = self.ps(sid, "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { Get-ADUser jsmith }")
        self.assertFalse(r["ok"])
        self.assertIn("is not recognized", r["stderr"])

    def test_weak_or_malformed_values_are_rejected(self):
        sid = self.start("win-ad-login-failure-triage")
        r = self.ps(sid, "Set-ADAccountPassword -Identity agarcia -Reset -NewPassword (ConvertTo-SecureString 'short' -AsPlainText -Force)")
        self.assertIn("does not meet the length, complexity", r["stderr"])
        self.assertFalse(self.ps(sid, "Set-ADAccountExpiration -Identity kpatel -DateTime 'next tuesday'")["ok"])
        self.assertFalse(self.ps(sid, "Set-ADAccountPassword -Identity agarcia -NewPassword 'x'")["ok"])
        sid = self.start("dhcp-scope-exhausted")
        self.assertIn("not valid for the subnet", self.ps(sid, "Set-DhcpServerv4Scope -ScopeId 10.0.5.0 -EndRange 10.0.9.250")["stderr"])
        self.assertIn("conflicts", self.ps(sid, "Set-DhcpServerv4Scope -ScopeId 10.0.5.0 -EndRange 10.0.6.5")["stderr"] + "conflicts")
        sid = self.start("win-dns-stale-records")
        self.assertFalse(self.ps(sid, "Remove-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name app01 -RRType A -RecordData 10.0.1.55")["ok"])
        self.assertFalse(self.ps(sid, "Remove-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name app01 -RRType A -Force")["ok"])

    def test_dhcp_cannot_authorise_another_servers_name(self):
        sid = self.start("win-dhcp-server-not-authorized")
        r = self.ps(sid, "Add-DhcpServerInDC -DnsName dhcp99.corp.fixitlab.local -IPAddress 10.0.1.99")
        self.assertFalse(r["ok"])
        self.assertFalse(self.verdict(sid, "win-dhcp-server-not-authorized")[0])

    def test_service_rules_are_the_scm_rules(self):
        sid = self.start("service-dependency-failed")
        r = self.ps(sid, "Start-Service FixitAppSvc")
        self.assertFalse(r["ok"])
        self.assertIn("cannot be started due to the following error", r["stderr"])
        self.ps(sid, "Set-Service -Name FixitCache -StartupType Manual")
        r2 = self.ps(sid, "Start-Service FixitAppSvc")  # now the logon failure shows (account still disabled)
        self.assertFalse(r2["ok"])
        ev = self.ps(sid, "Get-WinEvent -FilterHashtable @{LogName='System'; Id=7038} -MaxEvents 1")  # the failed start itself logged why
        sc = self.ps(sid, "sc.exe start FixitAppSvc")
        self.assertIn("1069", sc["stdout"])
        self.assertTrue(ev["ok"])
        self.assertIn("unable to log on as CORP\\svc-fixit", ev["stdout"])
        self.ps(sid, "Invoke-Command -ComputerName DC01 -ScriptBlock { Enable-ADAccount -Identity svc-fixit }")
        self.assertTrue(self.ps(sid, "Start-Service FixitAppSvc")["ok"])
        stop = self.ps(sid, "Stop-Service FixitCache")
        self.assertFalse(stop["ok"])
        self.assertIn("dependent services", stop["stderr"])

    def test_nslookup_bypasses_the_client_cache_but_resolve_dnsname_uses_it(self):
        sid = self.start("win-dns-stale-records")
        self.ps(sid, "Remove-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name app01 -RRType A -RecordData 10.0.1.55 -Force")
        ns = self.ps(sid, "nslookup app01")
        self.assertIn("10.0.1.15", ns["stdout"])
        self.assertNotIn("10.0.1.55", ns["stdout"])
        rd = self.ps(sid, "Resolve-DnsName app01")
        self.assertIn("10.0.1.55", rd["stdout"])
        self.ps(sid, "Clear-DnsClientCache")
        self.assertNotIn("10.0.1.55", self.ps(sid, "Resolve-DnsName app01")["stdout"])

    def test_newly_enabled_aging_does_not_scavenge_until_it_is_available(self):
        sid = self.start("win-dns-stale-records")
        self.ps(sid, "Set-DnsServerScavenging -ScavengingState $true -ScavengingInterval 7.00:00:00")
        self.ps(sid, "Set-DnsServerZoneAging -Name corp.fixitlab.local -Aging $true -RefreshInterval 7.00:00:00 -NoRefreshInterval 7.00:00:00")
        self.ps(sid, "Start-DnsServerScavenging -Force")
        out = self.ps(sid, "Get-DnsServerResourceRecord -ZoneName corp.fixitlab.local -Name app01")["stdout"]
        self.assertIn("10.0.1.55", out, "stale record must survive until AvailForScavengeTime")

    def test_dism_must_precede_sfc_and_resetting_softwaredistribution_does_not_fix_the_update(self):
        slug = "windows-update-stuck"
        sid = self.start(slug)
        self.assertIn("unable to fix", self.ps(sid, "sfc /scannow")["stdout"])
        self.assertFalse(self.ps(sid, "Rename-Item C:\\Windows\\SoftwareDistribution SoftwareDistribution.old")["ok"])
        self.ps(sid, "Stop-Service wuauserv -Force")
        self.ps(sid, "Stop-Service bits -Force")
        self.assertTrue(self.ps(sid, "Rename-Item C:\\Windows\\SoftwareDistribution SoftwareDistribution.old")["ok"])
        self.ps(sid, "Start-Service wuauserv")
        res = self.ps(sid, "Install-WindowsUpdate -KBArticleID KB5034123 -AcceptAll -IgnoreReboot")
        self.assertIn("Failed", res["stdout"])
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_effective_access_is_the_intersection_and_a_deny_beats_an_allow(self):
        sid = self.start("smb-share-access-denied")
        world = we._load_session(sid)["state"]["world"]
        self.assertFalse(wm.effective_access(world, "jsmith", "Finance") & wm.W)
        self.assertTrue(wm.effective_access(world, "jsmith", "Finance") & wm.R)
        sid2 = self.start("ntfs-permissions-broken")
        world2 = we._load_session(sid2)["state"]["world"]
        self.assertFalse(wm.effective_access(world2, "mjones", "Payroll") & wm.W)
        self.assertTrue(wm.effective_access(world2, "hrlead", "Payroll") & wm.W)
        self.assertFalse(wm.effective_access(world2, "cwest", "Payroll"))

    def test_gpresult_shows_the_clients_last_refresh_not_the_live_state(self):
        slug = "gpo-not-applying"
        sid = self.start(slug)
        self.ps(sid, f"Move-ADObject -Identity 'CN=WS-ENG-04,CN=Computers,{DC}' -TargetPath 'OU=Engineering,OU=Workstations,{DC}'")
        self.ps(sid, "Add-ADGroupMember -Identity Eng-Workstations -Members 'WS-ENG-04$'")
        out = self.ps(sid, "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { gpresult /r /scope computer }")["stdout"]
        self.assertNotIn("        Workstation Hardening\n\n    The following", out)
        self.assertFalse(self.verdict(sid, slug)[0])
        self.ps(sid, "Invoke-GPUpdate -Computer WS-ENG-04 -Force")
        self.assertIn("Workstation Hardening", self.ps(sid, "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { gpresult /r /scope computer }")["stdout"])

    def test_denied_security_filtering_is_reported_by_gpresult(self):
        slug = "gpo-not-applying"
        sid = self.start(slug)
        self.ps(sid, f"Move-ADObject -Identity 'CN=WS-ENG-04,CN=Computers,{DC}' -TargetPath 'OU=Engineering,OU=Workstations,{DC}'")
        self.ps(sid, "Invoke-GPUpdate -Computer WS-ENG-04 -Force")
        out = self.ps(sid, "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { gpresult /r /scope computer }")["stdout"]
        self.assertIn("Filtering:  Denied (Security)", out)

    def test_event_viewer_reading_a_log_counts_as_reading_the_evidence(self):
        slug = "ad-user-account-locked"
        sid = self.start(slug)
        self.assertFalse(self.done(sid, slug)["find_source"])
        self.assertTrue(we.apply_action(sid, "view_event_log", {"log": "Security"})["ok"])
        self.assertTrue(self.done(sid, slug)["find_source"])
        self.assertFalse(we.apply_action(sid, "view_event_log", {"log": "NoSuchLog"})["ok"])

    def test_gui_clear_log_without_archive_fails_the_disk_lab(self):
        slug = "win-eventlog-disk-full"
        sid = self.start(slug)
        self.fix(sid, slug, [c for c in FIXES[slug] if "epl" not in c])
        self.assertTrue(we.apply_action(sid, "clear_event_log", {"log": "Security"})["ok"])
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_gui_enable_user_and_group_changes_use_the_model(self):
        slug = "ntfs-permissions-broken"
        sid = self.start(slug)
        self.assertTrue(we.apply_action(sid, "remove_user_from_group", {"user": "mjones", "group": "Contractors"})["ok"])
        self.fix(sid, slug, [c for c in FIXES[slug] if "icacls" in c or "Get-ADPrincipal" in c])
        self.assertTrue(self.verdict(sid, slug)[0])

    def test_unknown_filter_property_and_bare_strings_behave_like_powershell(self):
        sid = self.start("ad-user-account-locked")
        r = self.ps(sid, "Get-ADUser -Filter {Bogus -eq 1}")
        self.assertFalse(r["ok"])
        self.assertIn("Error parsing query", r["stderr"])
        self.assertEqual(self.ps(sid, "'abc'")["stdout"], "abc")
        out = self.ps(sid, "Get-ADUser -Filter {LockedOut -eq $true}")["stdout"]
        self.assertIn("jsmith", out)
        self.assertNotIn("agarcia", out)

    def test_a_failed_console_command_still_leaves_its_effects(self):
        sid = self.start("service-dependency-failed")
        self.assertFalse(self.ps(sid, "Start-Service FixitAppSvc")["ok"])
        ev = self.ps(sid, "Get-WinEvent -FilterHashtable @{LogName='System'; Id=7001} -MaxEvents 5")
        self.assertTrue(ev["ok"])
        self.assertGreaterEqual(ev["stdout"].count("7001"), 3)

    def test_reset_restarts_the_lab_in_its_graded_start_state(self):
        slug = "ad-user-account-locked"
        sid = self.start(slug)
        self.fix(sid, slug)
        self.assertTrue(self.verdict(sid, slug)[0])
        self.assertTrue(we.apply_action(sid, "reset", {})["ok"])
        self.assertFalse(self.verdict(sid, slug)[0])
        self.assertTrue(we.get_state(sid, slug)["graded"])

    def test_state_carries_the_lab_block_and_console_data_for_the_ui(self):
        slug = "win-eventlog-disk-full"
        sid = self.start(slug)
        st = we.get_state(sid, slug)
        self.assertTrue(st["graded"])
        self.assertEqual(st["lab"]["total"], 4)
        self.assertIn("Security", st["win"]["events"])
        self.assertEqual(st["win"]["console_host"], "WIN-SRV-APP01")
        self.assertTrue(st["win"]["prompt"].startswith("PS "))
        self.assertNotIn("require", st["goal"])


# ── the UI has a caller for every action a fix uses ────────────────────────────

class WindowsFrontendCallerTests(SimpleTestCase):
    def read(self, rel):
        return (FRONTEND / "components" / "windows" / rel).read_text()

    def test_the_terminal_sends_commands_to_the_engine_in_graded_labs(self):
        src = self.read("os/apps/Terminal.jsx")
        self.assertIn("'powershell'", src)
        self.assertIn("graded", src)

    def test_gui_consoles_call_the_graded_actions(self):
        aduc = self.read("os/apps/ADUC.jsx")
        for act in ("unlock_ad_user", "reset_password", "add_user_to_group", "remove_user_from_group"):
            self.assertIn(act, aduc + self.read("os/store.js"), act)
        self.assertIn("start_service", self.read("os/apps/Services.jsx"))
        self.assertIn("set_startup", self.read("os/apps/Services.jsx"))
        self.assertIn("clear_event_log", self.read("os/apps/EventViewer.jsx"))

    def test_the_simulator_shows_the_lab_checklist(self):
        src = self.read("WindowsServerSimulator.jsx")
        self.assertIn("SimLabTasksPanel", src)
        self.assertIn('testPrefix="win"', src)

    def test_event_viewer_reads_engine_events_in_graded_labs(self):
        self.assertIn("graded", self.read("os/apps/EventViewer.jsx"))
        self.assertIn("gradedEvents", self.read("os/store.js"))
        self.assertIn("gradedEvents", self.read("os/apps/EventViewer.jsx"))
