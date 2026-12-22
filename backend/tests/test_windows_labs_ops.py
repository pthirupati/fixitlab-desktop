"""Second family of graded Windows labs (boot and restart semantics, host administration, directory and role labs).

Same contract as test_windows_labs: an untouched lab fails with a reason and the last task is not done; the documented fix passes through the
PowerShell console; every mutating step is necessary; diagnosis alone does not pass; collateral damage fails a constraint; no other lab's fix
passes; one-click shortcuts are refused. Fix scripts are the commands a learner types."""

import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import windows_engine as we
from apps.vmware_sim import windows_labs as wl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "win-labs-ops"}}
DC = "DC=corp,DC=fixitlab,DC=local"

RB_PATH = "'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending'"

# each fix is a list of console lines; a line may be ("wait", seconds) to let simulated time pass
from apps.vmware_sim import windows_sys as _ws

NEWCERT = _ws.cert_thumb("portal-new")
KID = "{9E3A1F1C-52D0-4C77-B0F4-7A62B4D1C0AE}"

FIXES = {
    "win-pending-reboot-patch": [
        "Get-WUHistory", f"Test-Path {RB_PATH}",
        "Install-WindowsUpdate -KBArticleID KB5041160 -AcceptAll -IgnoreReboot", "Restart-Computer -Force",
        f"Test-Path {RB_PATH}", "Get-Service FixitAppSvc"],
    "win-service-recovery-actions": [
        "Get-Service FixitWorker", "sc.exe qfailure FixitWorker",
        "Set-Service -Name FixitWorker -StartupType Automatic",
        "sc.exe failure FixitWorker reset= 86400 actions= restart/60000/restart/60000//0",
        "Restart-Computer -Force", "Start-Sleep -Seconds 60", "Start-Sleep -Seconds 60", "Start-Sleep -Seconds 60", "Get-Service FixitWorker"],
    "win-patch-reboot-compliance": [
        f"Invoke-Command -ComputerName FS01,WIN-SRV-APP01,DC01,DC02 -ScriptBlock {{ Test-Path {RB_PATH} }}",
        "Restart-Computer -ComputerName FS01,WIN-SRV-APP01,DC02 -Force -Wait",
        f"Invoke-Command -ComputerName FS01,WIN-SRV-APP01,DC02 -ScriptBlock {{ Test-Path {RB_PATH} }}"],
    "win-runaway-process-cpu": [
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5", "Get-ScheduledTask | Format-Table TaskName,State",
        "Disable-ScheduledTask -TaskName ReportCrunch", "Stop-Process -Name reportgen -Force", "Start-Sleep -Seconds 60", "Get-Process | Sort-Object CPU -Descending | Select-Object -First 3"],
    "win-scheduled-task-not-running": [
        "Get-ScheduledTask -TaskName NightlyBackupCopy | Select-Object -ExpandProperty Actions", "Get-ScheduledTaskInfo -TaskName NightlyBackupCopy",
        "Set-ScheduledTask -TaskName NightlyBackupCopy -Action (New-ScheduledTaskAction -Execute powershell.exe -Argument '-NoProfile -File D:\\Scripts\\backup.ps1')",
        "Set-ScheduledTask -TaskName NightlyBackupCopy -Trigger (New-ScheduledTaskTrigger -Daily -At 2am)",
        "Start-ScheduledTask -TaskName NightlyBackupCopy", "Get-ScheduledTaskInfo -TaskName NightlyBackupCopy"],
    "win-local-admin-sprawl": [
        "Get-LocalGroupMember Administrators", "Get-LocalUser",
        "Remove-LocalGroupMember -Group Administrators -Member 'CORP\\Helpdesk-All','CORP\\jsmith','FS01\\tempadmin'",
        "Disable-LocalUser -Name tempadmin", "Get-LocalGroupMember Administrators"],
    "win-rdp-user-not-allowed": [
        "Get-LocalGroupMember 'Remote Desktop Users'", "Get-WinEvent -FilterHashtable @{LogName='Security';Id=4625} -MaxEvents 3",
        "Add-LocalGroupMember -Group 'Remote Desktop Users' -Member 'CORP\\Contractors'", "Get-LocalGroupMember 'Remote Desktop Users'"],
    "win-winrm-remoting-failed": [
        "Get-Service WinRM", "Enable-PSRemoting -Force", "Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-WSMan FS01 }"],
    "win-cert-expired-iis": [
        "Get-ChildItem Cert:\\LocalMachine\\My | Format-List Subject,NotAfter,Thumbprint,HasPrivateKey", "Get-WebBinding -Name Portal",
        f"$b = Get-WebBinding -Name Portal -Protocol https; $b.AddSslCertificate('{NEWCERT}','my')",
        "Invoke-WebRequest -UseBasicParsing https://portal.corp.fixitlab.local/"],
    "win-volume-extend-unallocated": [
        "Get-Volume", "Get-Disk", "Get-Partition -DiskNumber 1", "Get-PartitionSupportedSize -DriveLetter D",
        "Resize-Partition -DriveLetter D -Size (Get-PartitionSupportedSize -DriveLetter D).SizeMax", "Get-Volume -DriveLetter D"],
    "win-hyperv-vm-wont-start": [
        "Get-VMHardDiskDrive -VMName app-web-03", "Get-VMNetworkAdapter -VMName app-web-03", "Get-VMMemory -VMName app-web-03", "Get-VMSwitch",
        "Set-VMHardDiskDrive -VMName app-web-03 -ControllerType SCSI -ControllerNumber 0 -ControllerLocation 0 -Path D:\\VMs\\app-web-03\\app-web-03.vhdx",
        "Connect-VMNetworkAdapter -VMName app-web-03 -SwitchName External-Prod", "Set-VMMemory -VMName app-web-03 -StartupBytes 12GB", "Start-VM -Name app-web-03", "Get-VM"],
    "print-spooler-crashed": [
        "Get-Printer", "Get-PrintJob -PrinterName HR-LaserJet", "Stop-Service Spooler", "Remove-Item C:\\Windows\\System32\\spool\\PRINTERS\\00012.*", "Start-Service Spooler",
        "'test' | Out-Printer -Name HR-LaserJet", "Get-PrintJob -PrinterName HR-LaserJet"],
    "win-bitlocker-key-escrow": [
        "Get-BitLockerVolume", "manage-bde -status C:", "Resume-BitLocker -MountPoint C:", f"Backup-BitLockerKeyProtector -MountPoint C: -KeyProtectorId '{KID}'"],
}

WSUSURL = "http://wsus01.corp.fixitlab.local:8530"
WUKEY = r"HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate"
PL = r"HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"
SIDK = "S-1-5-21-1004336348-1177238915-682003330-1108"

FIXES.update({
    "win-defender-quarantined-app": [
        "Get-MpThreatDetection", "Get-MpThreat", r"Add-MpPreference -ExclusionPath C:\Apps\FixitAgent",
        r'& "C:\Program Files\Windows Defender\MpCmdRun.exe" -Restore -Name Trojan:Win32/Wacatac.B!ml -All', "Start-Service FixitAgent"],
    "win-unquoted-service-path": [
        r"""Get-CimInstance Win32_Service | Where-Object { $_.PathName -notlike '"*' -and $_.PathName -like '* *' } | Select-Object Name,PathName""",
        r"""sc.exe config FixitUpdater binPath= '"C:\Program Files\Fixit Updater\updater.exe" -run'""",
        r"New-Item -ItemType Directory -Path C:\Quarantine", r"Move-Item C:\Program.exe C:\Quarantine\Program.exe.bad", "Restart-Service FixitUpdater", "Get-Process updater"],
    "win-exec-policy-signing": [
        "Get-ExecutionPolicy -List", r"!C:\Scripts\maint.ps1",
        r"$cert = Get-ChildItem Cert:\LocalMachine\My -CodeSigningCert | Where-Object { $_.NotAfter -gt (Get-Date) }",
        r"Set-AuthenticodeSignature -FilePath C:\Scripts\maint.ps1 -Certificate $cert", r"C:\Scripts\maint.ps1", r"Get-Content C:\Scripts\maint.log"],
    "win-spn-duplicate-kerberos": [
        "setspn -X", "setspn -Q HTTP/portal.corp.fixitlab.local", "setspn -D HTTP/portal.corp.fixitlab.local svc-portal-old", "setspn -D HTTP/portal svc-portal-old",
        "Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { klist get HTTP/portal.corp.fixitlab.local }"],
    "win-profile-corrupt-temp": [
        rf"Get-ChildItem '{PL}' | ForEach-Object {{ Get-ItemProperty $_.PSPath }} | Select-Object PSChildName,ProfileImagePath,State,RefCount",
        rf"Remove-Item '{PL}\{SIDK}' -Recurse", rf"Rename-Item '{PL}\{SIDK}.bak' -NewName {SIDK}",
        rf"Set-ItemProperty '{PL}\{SIDK}' -Name State -Value 0", rf"Set-ItemProperty '{PL}\{SIDK}' -Name RefCount -Value 0"],
    "win-sql-domain-profile-lost": [
        "Get-NetConnectionProfile", "Get-DnsClientServerAddress", "Set-DnsClientServerAddress -InterfaceAlias Ethernet0 -ServerAddresses 10.0.1.10,10.0.1.11",
        "Restart-Service NlaSvc -Force", "Get-NetConnectionProfile", "Invoke-Command -ComputerName WIN-SRV-APP01 -ScriptBlock { Test-NetConnection SQL01 -Port 1433 }"],
    "win-time-skew-kerberos": [
        "w32tm /query /status", "w32tm /query /configuration", "w32tm /config /syncfromflags:domhier /update", "w32tm /resync /force",
        "klist get cifs/dc01.corp.fixitlab.local", "w32tm /query /status"],
    "win-fsmo-transfer-before-demotion": [
        "netdom query fsmo",
        "Move-ADDirectoryServerOperationMasterRole -Identity DC02 -OperationMasterRole PDCEmulator,RIDMaster,InfrastructureMaster,SchemaMaster,DomainNamingMaster",
        "Invoke-Command -ComputerName DC02 -ScriptBlock { w32tm /config /manualpeerlist:pool.ntp.org /syncfromflags:manual /reliable:yes /update }",
        "Invoke-Command -ComputerName DC02 -ScriptBlock { w32tm /resync }", "netdom query fsmo"],
    "win-ad-replication-dns-locator": [
        "repadmin /replsummary", "repadmin /showrepl", "nltest /dsregdns", "repadmin /syncall /AdeP", "repadmin /replsummary"],
    "win-dns-forwarder-recursion": [
        "Get-DnsServerForwarder", "Get-DnsServerRecursion", "!Resolve-DnsName www.contoso.com", "Set-DnsServerRecursion -Enable $true",
        "Set-DnsServerForwarder -IPAddress 10.0.0.2,10.0.0.3", "Resolve-DnsName www.contoso.com", "Resolve-DnsName dc01.corp.fixitlab.local"],
    "win-ad-stale-computers": [
        r"Search-ADAccount -ComputersOnly -AccountInactive -TimeSpan 90.00:00:00 | Select-Object Name,LastLogonDate",
        r"""foreach ($n in 'PC-OLD-014','PC-OLD-015','PC-OLD-016','PC-OLD-017','PC-OLD-018') { Disable-ADAccount -Identity "$n$"; Move-ADObject -Identity (Get-ADComputer $n).DistinguishedName -TargetPath 'OU=Disabled Computers,DC=corp,DC=fixitlab,DC=local' }""",
        r"Search-ADAccount -ComputersOnly -AccountInactive -TimeSpan 90.00:00:00 | Select-Object Name,Enabled"],
    "win-nested-group-access": [
        r"icacls D:\Shares\FinReports", "Invoke-Command -ComputerName DC01 -ScriptBlock { Get-ADGroupMember DL-Finance-Reports-RW }",
        "Invoke-Command -ComputerName DC01 -ScriptBlock { Add-ADGroupMember -Identity DL-Finance-Reports-RW -Members G-Finance-Analysts }",
        "Invoke-Command -ComputerName DC01 -ScriptBlock { Get-ADGroupMember DL-Finance-Reports-RW -Recursive }"],
    "win-iis-apppool-identity": [
        "Get-WebAppPoolState -Name PortalPool", "Get-WinEvent -FilterHashtable @{LogName='System'; Id=5021} -MaxEvents 3",
        "Invoke-Command -ComputerName DC01 -ScriptBlock { Set-ADAccountPassword -Identity svc-portal -Reset -NewPassword (ConvertTo-SecureString 'Portal-New#2026x' -AsPlainText -Force) }",
        r"Set-ItemProperty IIS:\AppPools\PortalPool -Name processModel -Value @{userName='CORP\svc-portal';password='Portal-New#2026x';identityType=3}",
        "Start-WebAppPool -Name PortalPool", "Invoke-WebRequest -UseBasicParsing http://portal.corp.fixitlab.local/"],
    "win-dhcp-options-client": [
        "Get-DhcpServerv4OptionValue -ScopeId 10.0.2.0", "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /all }",
        "Set-DhcpServerv4OptionValue -ScopeId 10.0.2.0 -Router 10.0.2.1 -DnsServer 10.0.1.10,10.0.1.11 -DnsDomain corp.fixitlab.local",
        "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /renew }", "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { ipconfig /all }"],
    "file-server-quota-exceeded": [
        r"Get-FsrmQuota -Path D:\Homes\mjones", "Get-FsrmQuotaTemplate", r"Set-FsrmQuota -Path D:\Homes\mjones -Size 8GB", r"Get-FsrmQuota -Path D:\Homes\mjones"],
    "win-wsus-client-not-reporting": [
        rf"Get-GPRegistryValue -Name 'WSUS Client Settings' -Key '{WUKEY}'",
        r"Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { Get-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate' }",
        rf"Set-GPRegistryValue -Name 'WSUS Client Settings' -Key '{WUKEY}' -ValueName WUServer -Type String -Value '{WSUSURL}'",
        rf"Set-GPRegistryValue -Name 'WSUS Client Settings' -Key '{WUKEY}' -ValueName WUStatusServer -Type String -Value '{WSUSURL}'",
        "Invoke-GPUpdate -Computer WS-ENG-04 -Force", "Invoke-Command -ComputerName WS-ENG-04 -ScriptBlock { UsoClient StartScan }",
        "Invoke-Command -ComputerName WSUS01 -ScriptBlock { Get-WsusComputer -NameIncludes WS-ENG }"],
})

COLLATERAL = {
    "win-pending-reboot-patch": ["Restart-Computer -ComputerName FS01 -Force"],
    "win-service-recovery-actions": ["Set-Service -Name FixitWorker -StartupType Disabled"],
    "win-patch-reboot-compliance": ["Restart-Computer -ComputerName DC01 -Force"],
    "win-runaway-process-cpu": ["Stop-Service MSSQLSERVER -Force"],
    "win-scheduled-task-not-running": ["Disable-ScheduledTask -TaskName LogCleanup", "Set-ScheduledTask -TaskName NightlyBackupCopy -User SYSTEM"],
    "win-local-admin-sprawl": ["Remove-LocalGroupMember -Group Administrators -Member 'CORP\\Domain Admins'",                                "Remove-LocalGroupMember -Group 'Remote Desktop Users' -Member 'CORP\\Helpdesk-All'"],
    "win-rdp-user-not-allowed": ["Add-LocalGroupMember -Group Administrators -Member 'CORP\\mjones'", "Add-LocalGroupMember -Group 'Remote Desktop Users' -Member 'CORP\\Domain Users'",
                                 "Set-ItemProperty -Path 'HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\WinStations\\RDP-Tcp' -Name UserAuthentication -Value 0"],
    "win-winrm-remoting-failed": ["Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled False"],
    "win-cert-expired-iis": [f"Remove-Item Cert:\\LocalMachine\\My\\{NEWCERT}", "New-SelfSignedCertificate -DnsName portal.corp.fixitlab.local"],
    "win-volume-extend-unallocated": ["Format-Volume -DriveLetter D -Confirm:$false", "Remove-Item D:\\Shares\\projects-0.vhdx"],
    "win-hyperv-vm-wont-start": ["Stop-VM -Name app-db-01"],
    "print-spooler-crashed": ["Stop-Service Spooler; Remove-Item C:\\Windows\\System32\\spool\\PRINTERS\\*; Start-Service Spooler"],
    "win-bitlocker-key-escrow": ["Disable-BitLocker -MountPoint C:"],
}

COLLATERAL.update({
    "win-defender-quarantined-app": [r"Add-MpPreference -ExclusionPath C:\Apps", "Set-MpPreference -DisableRealtimeMonitoring $true", "Add-MpPreference -ExclusionExtension .exe"],
    "win-unquoted-service-path": [r"Remove-Item C:\Quarantine\Program.exe.bad", "Stop-Service FixitBackupAgent"],
    "win-exec-policy-signing": ["Set-ExecutionPolicy Bypass -Scope Process -Force"],
    "win-spn-duplicate-kerberos": ["setspn -D HTTP/portal svc-portal", "setspn -D MSSQLSvc/sql01.corp.fixitlab.local:1433 svc-sql"],
    "win-profile-corrupt-temp": [r"Remove-Item C:\Users\agarcia -Recurse"],
    "win-sql-domain-profile-lost": ["Set-NetFirewallProfile -Profile Public -Enabled False", "New-NetFirewallRule -DisplayName 'allow sql any' -Direction Inbound -Protocol TCP -LocalPort 1433 -Action Allow"],
    "win-time-skew-kerberos": ["Set-Service -Name W32Time -StartupType Disabled"],
    "win-fsmo-transfer-before-demotion": ["Restart-Computer -ComputerName DC01 -Force", "Move-ADDirectoryServerOperationMasterRole -Identity DC01 -OperationMasterRole RIDMaster -Force"],
    "win-ad-replication-dns-locator": ["Restart-Computer -ComputerName DC02 -Force"],
    "win-dns-forwarder-recursion": ["Add-DnsServerForwarder -IPAddress 8.8.8.8", "Set-DnsServerForwarder -UseRootHint $true"],
    "win-ad-stale-computers": ["Disable-ADAccount -Identity 'DR-SQL01$'", "Remove-ADComputer -Identity PC-ENG-101 -Confirm:$false"],
    "win-nested-group-access": ["Invoke-Command -ComputerName DC01 -ScriptBlock { Add-ADGroupMember -Identity DL-Finance-Reports-RW -Members G-Finance-Interns }",
                                "Invoke-Command -ComputerName DC01 -ScriptBlock { Add-ADGroupMember -Identity DL-Finance-Reports-RW -Members tfox }"],
    "win-iis-apppool-identity": ["Invoke-Command -ComputerName DC01 -ScriptBlock { Set-ADUser -Identity svc-portal -PasswordNeverExpires $true }",
                                 "Set-ItemProperty IIS:\\AppPools\\PortalPool -Name processModel.identityType -Value 4"],
    "win-dhcp-options-client": ["Set-DhcpServerv4Scope -ScopeId 10.0.2.0 -EndRange 10.0.2.120"],
    "file-server-quota-exceeded": ["Set-FsrmQuotaTemplate -Name '5 GB Limit' -Size 8GB", r"Remove-Item D:\Homes\mjones\archive-0.pst"],
    "win-wsus-client-not-reporting": ["Remove-GPLink -Name 'WSUS Client Settings' -Target 'OU=Workstations,DC=corp,DC=fixitlab,DC=local'"],
})

MUTATING = re.compile(r"(Set-|Remove-|Enable-|Disable-|Add-|Move-|Start-Service|Stop-Service|Stop-Process|Restart-Computer|Install-|Unlock-|Grant-|New-|Register-|Start-ScheduledTask|Out-Printer|Connect-|Resume-|Backup-|Start-VM|Restart-Service|AddSslCertificate|-Restore|sc\.exe (config|failure)|reg add|"
                      r"Resize-|Restore-|setspn -[DSA]|repadmin /syncall|Clear-|Invoke-GPUpdate|gpupdate|wevtutil (epl|sl|cl)|winrm quickconfig|nltest /dsregdns|w32tm /(config|resync))", re.I)
SLEEP = re.compile(r"Start-Sleep", re.I)
# steps that are mutating by name but do not change the verdict on their own (a repeated or purely sequencing step)
UNNECESSARY_OK = {("win-patch-reboot-compliance", "-Wait")}

SHORTCUT_ACTIONS = [("install_update", {"kb": "KB5041160"}), ("retry_update", {"kb": "KB5041160"}), ("start_service", {"service": "FixitWorker"}) if False else ("create_gpo", {"name": "x"}),
                    ("write_file", {"path": "C:\\x", "content": "y"}), ("create_scheduled_task", {"name": "x"}), ("hyperv_start", {"name": "x"}), ("rescan_disks", {})]


def sid_for(slug):
    return f"wo-{slug}-{uuid.uuid4().hex[:6]}"


@override_settings(CACHES=LOCMEM_CACHE)
class WindowsOpsLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self._sids = []

    def tearDown(self):
        for s in self._sids:
            we.drop_session(s)

    def start(self, slug):
        self.assertTrue(wl.LABS.has_lab(slug), f"{slug} is not a registered graded lab")
        sid = sid_for(slug)
        self._sids.append(sid)
        we.get_state(sid, slug)
        return sid

    def ps(self, sid, cmd):
        return we.apply_action(sid, "powershell", {"command": cmd})

    def fix(self, sid, slug, cmds=None):
        out = []
        for c in (cmds if cmds is not None else FIXES[slug]):
            out.append(self.ps(sid, c.lstrip("!")))
        return out

    def verdict(self, sid, slug):
        return we.validate_windows_lab(sid, slug)

    def done(self, sid, slug):
        return {t["id"]: t["done"] for t in we.lab_task_results(sid, slug)}

    def test_registry_matches_the_fixture(self):
        wl.LABS._load()
        self.assertEqual(set(FIXES), {s for s in wl.LABS.labs if s in FIXES})
        for slug in FIXES:
            lab = wl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"] and lab["constraints"], slug)

    def test_untouched_lab_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = self.verdict(sid, slug)
                self.assertFalse(ok, f"{slug} passed with no work: {msg}")
                self.assertTrue(msg)
                tasks = we.lab_task_results(sid, slug)
                self.assertFalse(tasks[-1]["done"], slug)

    def test_documented_fix_passes_through_the_console(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                for c in FIXES[slug]:
                    r = self.ps(sid, c.lstrip("!"))
                    self.assertEqual(r["ok"], not c.startswith("!"), f"{slug}: '{c}' -> {r.get('stderr')}")
                ok, msg = self.verdict(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(self.done(sid, slug).values()))

    def test_each_mutating_step_is_necessary(self):
        for slug in FIXES:
            for i, c in enumerate(FIXES[slug]):
                if not MUTATING.search(c) or any(k == slug and frag in c and False for k, frag in UNNECESSARY_OK):
                    continue
                with self.subTest(slug=slug, dropped=c[:70]):
                    sid = self.start(slug)
                    self.fix(sid, slug, [x for j, x in enumerate(FIXES[slug]) if j != i])
                    self.assertFalse(self.verdict(sid, slug)[0], f"{slug} passed without: {c}")

    def test_diagnosis_only_does_not_pass(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.fix(sid, slug, [c for c in FIXES[slug] if not MUTATING.search(c)])
                self.assertFalse(self.verdict(sid, slug)[0])

    def test_first_task_flips_on_diagnosis_alone(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                first = we.lab_task_results(sid, slug)[0]["id"]
                self.assertFalse(self.done(sid, slug)[first])
                self.fix(sid, slug, [c for c in FIXES[slug] if not MUTATING.search(c)])
                self.assertTrue(self.done(sid, slug)[first], f"{slug}: reading the evidence should tick the first task")

    def test_collateral_damage_fails_the_lab(self):
        for slug, extras in COLLATERAL.items():
            for extra in extras:
                with self.subTest(slug=slug, damage=extra[:70]):
                    sid = self.start(slug)
                    self.fix(sid, slug)
                    self.assertTrue(self.verdict(sid, slug)[0], f"{slug}: fix did not pass before the damage")
                    self.ps(sid, extra)
                    self.assertFalse(self.verdict(sid, slug)[0], f"{slug}: still passed after: {extra}")

    def test_no_other_labs_fix_passes_a_lab(self):
        for target in FIXES:
            for other in FIXES:
                if other == target:
                    continue
                with self.subTest(target=target, other=other):
                    sid = self.start(target)
                    self.fix(sid, other)
                    self.assertFalse(self.verdict(sid, target)[0], f"{other}'s fix passed {target}")

    def test_one_click_shortcuts_are_refused(self):
        for slug in FIXES:
            sid = self.start(slug)
            for act, payload in SHORTCUT_ACTIONS:
                with self.subTest(slug=slug, action=act):
                    r = we.apply_action(sid, act, dict(payload))
                    self.assertFalse(r["ok"])
                    self.assertTrue(r.get("refused"))
            self.assertFalse(self.verdict(sid, slug)[0])
