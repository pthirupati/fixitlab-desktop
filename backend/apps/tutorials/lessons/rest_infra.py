"""Further lessons so that every level of the infra tracks has at least three.

Every machine here is healthy and furnished for its lesson (see ../lesson_worlds_infra.py): none repeats a graded lab's fault.
All of it runs on simulated products and hardware.
"""
from __future__ import annotations

from .track_kit import lesson, named, see, task, where

_DC = "DC=corp,DC=fixitlab,DC=local"


def _win(key: str) -> tuple:
    return (("infra-windows", key),)


def _w(test, why: str):
    """`test(windows world)` is true."""
    return where("infra-windows", test, why)


def _account(world, sam: str) -> dict:
    return named(world["ad"]["users"], sam)


def _member(sam: str, group: str):
    return lambda world: group in _account(world, sam).get("groups", [])


# =========================================================================== Windows
def _service_is(name: str, status: str, startup: str | None = None):
    def test(world):
        svc = named(world["services"], name)
        return svc.get("status") == status and (startup is None or svc.get("startup") == startup)
    return test


WIN_BEG_SERVICES = lesson(
    "windows-services-powershell", "Windows", "beginner", "Look after Windows services from PowerShell",
    "Find out what a server is, list its stopped services, start one that should run and switch off one that should not.",
    "A service is a program Windows runs in the background. Each has a state now and a start type for the next boot.",
    "Appliances in a house: whether it is on now, and whether it comes on by itself in the morning.",
    "Most first-line server work is a service that is stopped when it should run, or running when it should not.",
    ["service | a background program", "status | running or stopped now", "start type | what happens at the next boot",
     "cmdlet | a PowerShell command such as Get-Service"],
    "flowchart LR\n  you[\"PowerShell\"] --> scm[\"Service Control Manager\"] --> a[\"Fixit Inventory Sync\"]\n  scm --> b[\"Fax\"]",
    ["Service Control Manager | starts and stops services | nothing runs in the background",
     "start type | decides the next boot | the fix is lost after a restart", "dependencies | order of starting | a service refuses to start"],
    ["Service stopped | Get-Service | Start-Service, then read the System log if it fails",
     "Stopped again after reboot | start type is Manual or Disabled | Set-Service -StartupType",
     "Cannot stop it | other services depend on it | check them before forcing"],
    "Unused services are switched off on servers to reduce what can be attacked; note why in the change record.",
    (see("info", "What is this machine?", "Ask for the operating system and computer name.",
         ["Get-ComputerInfo -Property OsName, CsName"]),
     see("stopped", "What is stopped?", "Keep only the services that are not running.",
         ["Get-Service | Where-Object { $_.Status -eq 'Stopped' }"], how="Fixit Inventory Sync is stopped."),
     task("start", "Start the sync agent", "Start the FixitSync service.",
          _w(_service_is("FixitSync", "running"), "FixitSync is still stopped."),
          ["Start-Service -Name FixitSync"], ["Start-Service takes the service name, not the display name."]),
     task("fax", "Switch off what nobody uses", "Stop the Fax service and set it to Disabled.",
          _w(_service_is("Fax", "stopped", "disabled"), "Fax must be stopped and Disabled."),
          ["Stop-Service -Name Fax", "Set-Service -Name Fax -StartupType Disabled"],
          ["Stopping changes now; the start type changes the next boot.", "Set-Service -StartupType Disabled."]),
     see("verify", "Verify", "Read both services.", ["Get-Service -Name Fax, FixitSync"],
         how="Sync is Running and Fax is Stopped.")),
    ("A service is Running with start type Manual. What happens after a reboot?",
     ["It starts by itself", "It stays stopped until something starts it", "It is deleted", "It becomes Disabled"], 1,
     "Only Automatic services start on their own."),
    consoles=_win("services"), minutes=15)


WIN_BEG_STARTER = lesson(
    "windows-new-starter-account", "Windows", "beginner", "Get a new starter's account ready",
    "Read an account HR asked for, give it a temporary password, enable it and add it to the right group.",
    "A domain account is one identity used on every machine. Groups decide what that identity may open.",
    "A staff badge: print it, activate it, then add the doors it should open.",
    "Joiners arrive every week; doing it in the right order avoids an account that is open before it has a safe password.",
    ["Active Directory | the directory of accounts", "enabled | the account may sign in", "group | a named set of accounts with shared rights",
     "temporary password | one the user must change at first sign-in"],
    "flowchart LR\n  hr[\"HR request\"] --> u[\"account rpatel\"] --> pw[\"temporary password\"] --> en[\"enabled\"] --> g[\"Help Desk group\"]",
    ["account | the identity | no sign-in", "password reset | a known first secret | a blank or shared password",
     "group membership | the access | the user can open nothing"],
    ["Sign-in refused | Get-ADUser shows Enabled False | Enable-ADAccount", "Password refused | length and complexity rules | choose a longer one",
     "No access after adding a group | group token is from sign-in | sign out and in again"],
    "Send the temporary password by a different channel from the user name.",
    (see("read", "Read the account", "Look at what HR had created.", ["Get-ADUser -Identity rpatel -Properties Description"],
         how="Enabled is False."),
     see("team", "See who is in the team", "List the Help Desk group.", ["Get-ADGroupMember -Identity 'Help Desk'"]),
     task("password", "Set a temporary password", "Reset the password and require a change at first sign-in.",
          _w(lambda w: bool(_account(w, "rpatel").get("pw_hash")) and bool(_account(w, "rpatel").get("must_change_pw")),
             "The password has not been reset with a change required at first sign-in."),
          ["Set-ADAccountPassword -Identity rpatel -Reset -NewPassword (ConvertTo-SecureString 'Welc0me-Aboard-26!' -AsPlainText -Force)",
           "Set-ADUser -Identity rpatel -ChangePasswordAtLogon $true"],
          ["Set-ADAccountPassword -Reset needs a SecureString.", "Then Set-ADUser -ChangePasswordAtLogon $true."]),
     task("enable", "Enable the account", "Allow rpatel to sign in.",
          _w(lambda w: bool(_account(w, "rpatel").get("enabled")), "rpatel is still disabled."),
          ["Enable-ADAccount -Identity rpatel"], ["Enable-ADAccount -Identity NAME"]),
     task("group", "Give team access", "Add rpatel to Help Desk.", _w(_member("rpatel", "Help Desk"), "rpatel is not in Help Desk."),
          ["Add-ADGroupMember -Identity 'Help Desk' -Members rpatel"], ["Add-ADGroupMember -Identity GROUP -Members USER"]),
     see("verify", "Verify", "List the groups of the new account.", ["Get-ADPrincipalGroupMembership -Identity rpatel"],
         how="Domain Users and Help Desk.")),
    ("Why require a password change at first sign-in?",
     ["It saves disk space", "So the person who set it no longer knows the password in use", "Groups need it", "It enables the account"], 1,
     "A temporary password is known to two people; the new one only to its owner."),
    consoles=_win("new-starter"))


def _share_right(account: str):
    def test(world):
        return [p["right"] for p in world["win"]["shares"]["Projects"]["perms"]
                if p["account"].split("\\")[-1].lower() == account.lower() and p["type"] == "Allow"]
    return test


WIN_INT_SHARE = lesson(
    "windows-share-permissions", "Windows", "intermediate", "Tighten who can reach a shared folder",
    "Read share and NTFS permissions, give the engineering group what it needs and take Everyone off the share.",
    "A file share has two locks: share permissions at the network door and NTFS permissions on the files. The stricter result wins.",
    "A building pass and a room key: you need both, and the tighter one limits you.",
    "Everyone with Full Control is the most common finding in a file server review.",
    ["SMB share | a folder offered over the network", "share permission | applies only over the network", "NTFS ACL | applies to the files themselves",
     "least privilege | only the access the job needs"],
    "flowchart LR\n  user --> share[\"share permission\"] --> ntfs[\"NTFS permission\"] --> files[\"D:\\\\Projects\"]",
    ["share permission | the network gate | too open or nobody gets in", "NTFS permission | the real protection | local users bypass the share",
     "groups | grant once | per-user entries nobody can audit"],
    ["Access denied over the network | Get-SmbShareAccess and Get-Acl | fix whichever is stricter",
     "Works on the server, not remotely | share permission | grant the group", "Too open | Everyone on the share | replace with a group"],
    "Grant to groups, never to people, and grant the new access before removing the old so nobody is locked out in between.",
    (see("share", "Read the share", "Look at the share and who may use it.",
         ["Get-SmbShare -Name Projects", "Get-SmbShareAccess -Name Projects"], how="Everyone has Full."),
     see("ntfs", "Read the NTFS permissions", "Look at the folder's access list.",
         ["Get-Acl -Path D:\\Projects | Select-Object -ExpandProperty Access"], how="Eng-Staff has Modify on the files."),
     task("grant", "Grant the team first", "Give CORP\\Eng-Staff Change on the share.",
          _w(lambda w: _share_right("Eng-Staff")(w) == ["Change"], "Eng-Staff does not have Change on the share."),
          ["Grant-SmbShareAccess -Name Projects -AccountName 'CORP\\Eng-Staff' -AccessRight Change -Force"],
          ["Grant-SmbShareAccess with -AccessRight Change -Force."]),
     task("revoke", "Then remove Everyone", "Take Everyone off the share.",
          _w(lambda w: not _share_right("Everyone")(w) and _share_right("Eng-Staff")(w) == ["Change"],
             "Everyone is still on the share, or Eng-Staff lost its access."),
          ["Revoke-SmbShareAccess -Name Projects -AccountName Everyone -Force"], ["Revoke-SmbShareAccess -AccountName Everyone -Force"]),
     see("verify", "Verify", "Read the share permissions again.", ["Get-SmbShareAccess -Name Projects"],
         how="Administrators and Eng-Staff only.")),
    ("Share permission is Read and NTFS is Modify. What can a network user do?",
     ["Modify", "Read", "Nothing", "Full control"], 1, "Over the network the stricter of the two applies."),
    consoles=_win("share"))


def _dns_record(name: str, rtype: str, data: str):
    def test(world):
        records = world["win"]["dns"]["zones"]["apps.corp.fixitlab.local"]["records"]
        return any(r["name"].lower() == name and r["type"] == rtype and r["data"].rstrip(".").lower() == data for r in records)
    return test


WIN_INT_DNS = lesson(
    "windows-dns-publish-app", "Windows", "intermediate", "Publish a new application in DNS",
    "Add an address record and a friendly alias to a zone, then prove clients can resolve them.",
    "DNS turns names into addresses. An A record holds an address; a CNAME says this name is another name for that one.",
    "A phone book entry, plus a nickname that says look under the real name.",
    "A new service is not live until people can find it by name.",
    ["zone | the part of DNS a server answers for", "A record | name to IPv4 address", "CNAME | alias to another name", "TTL | how long answers are cached"],
    "flowchart LR\n  client --> dns[\"DNS on DC\"] --> cname[\"portal (CNAME)\"] --> a[\"reports (A 10.0.1.41)\"]",
    ["zone | authority for names | no answer", "A record | the address | the alias points at nothing",
     "CNAME | one place to move the service | every client reconfigured when it moves"],
    ["Name does not exist | Get-DnsServerResourceRecord | add the record", "Old address answered | client cache | Clear-DnsClientCache",
     "Alias fails | the target has no address | create the A record"],
    "Lower the TTL before a planned move and raise it again afterwards.",
    (see("zone", "Read the zone", "List the zones and the records of the application zone.",
         ["Get-DnsServerZone", "Get-DnsServerResourceRecord -ZoneName apps.corp.fixitlab.local"]),
     task("a", "Add the address record", "Point reports.apps.corp.fixitlab.local at 10.0.1.41.",
          _w(_dns_record("reports", "A", "10.0.1.41"), "There is no A record reports -> 10.0.1.41."),
          ["Add-DnsServerResourceRecordA -ZoneName apps.corp.fixitlab.local -Name reports -IPv4Address 10.0.1.41"],
          ["Add-DnsServerResourceRecordA -ZoneName -Name -IPv4Address"]),
     task("alias", "Add the alias", "Make portal an alias of reports.apps.corp.fixitlab.local.",
          _w(_dns_record("portal", "CNAME", "reports.apps.corp.fixitlab.local"), "portal is not an alias of the reports name."),
          ["Add-DnsServerResourceRecordCName -ZoneName apps.corp.fixitlab.local -Name portal -HostNameAlias reports.apps.corp.fixitlab.local"],
          ["Add-DnsServerResourceRecordCName -HostNameAlias takes the full name."]),
     see("resolve", "Resolve it as a client", "Ask for the alias.", ["Resolve-DnsName portal.apps.corp.fixitlab.local"],
         how="The alias, then the address it leads to.")),
    ("Why publish portal as a CNAME and not a second A record?",
     ["CNAMEs are faster", "Only one record changes when the server's address changes", "A records cannot repeat", "It hides the address"], 1,
     "The alias follows its target."),
    consoles=_win("dns"))


def _job(world, name: str) -> dict:
    return named(world["win"]["hosts"]["WIN-SRV-APP01"]["tasks"], name)


def _cleanup_registered(world):
    job = _job(world, "LogCleanup")
    return (str(job.get("run_as", "")).upper() == "SYSTEM"
            and any("cleanup.ps1" in a.get("Arguments", "").lower() for a in job.get("actions") or [])
            and any(t.get("Type") == "Daily" for t in job.get("triggers") or []))


WIN_ADV_TASKS = lesson(
    "windows-scheduled-automation", "Windows", "advanced", "Automate a clean-up with Task Scheduler",
    "Build a scheduled task from an action and a trigger, check it, and retire a task that is no longer needed.",
    "A scheduled task is three things: what to run, when to run it and which account it runs as.",
    "An alarm clock with instructions attached and a name on whose behalf it acts.",
    "Housekeeping done by hand is housekeeping that stops when someone is on leave.",
    ["action | the program and arguments", "trigger | when it starts", "principal | the account it runs as", "disabled | kept, but never runs"],
    "flowchart LR\n  trig[\"trigger: daily 2am\"] --> t[\"task LogCleanup\"] --> act[\"powershell cleanup.ps1\"]\n  acct[\"SYSTEM\"] --> t",
    ["action | the work | nothing happens", "trigger | the timing | it only runs by hand", "account | the permissions | access denied or far too much power"],
    ["Task never runs | Get-ScheduledTaskInfo | check state and trigger", "Last result not 0 | run the action by hand | fix path or rights",
     "Stops after a password change | it runs as a person | use a service identity"],
    "Disable an old task for a while before deleting it, so it is easy to bring back.",
    (see("script", "Find the script", "See what is in the scripts folder and what is already scheduled.",
         ["Get-ChildItem -Path C:\\Scripts", "Get-ScheduledTask"]),
     task("register", "Register the task", "Create LogCleanup: run C:\\Scripts\\cleanup.ps1 with PowerShell, daily at 2am, as SYSTEM.",
          _w(_cleanup_registered, "LogCleanup needs the script, a daily trigger and the SYSTEM account."),
          ["Register-ScheduledTask -TaskName LogCleanup -Action (New-ScheduledTaskAction -Execute powershell.exe -Argument '-NoProfile -File C:\\Scripts\\cleanup.ps1') -Trigger (New-ScheduledTaskTrigger -Daily -At 2am) -User SYSTEM"],
          ["New-ScheduledTaskAction and New-ScheduledTaskTrigger go in parentheses inside Register-ScheduledTask."]),
     task("retire", "Retire the old report", "Disable LegacyReport without deleting it.",
          _w(lambda w: _job(w, "LegacyReport").get("state") == "Disabled", "LegacyReport can still run."),
          ["Disable-ScheduledTask -TaskName LegacyReport"], ["Disable-ScheduledTask -TaskName NAME"]),
     see("check", "Check the result", "Read the new task's run information.", ["Get-ScheduledTaskInfo -TaskName LogCleanup"],
         how="Next run time is set.")),
    ("Why not run a maintenance task under your own account?",
     ["It is slower", "It breaks when your password changes or you leave, and runs with your rights", "Tasks forbid it", "SYSTEM is free"], 1,
     "Use an identity that belongs to the job."),
    consoles=_win("scheduled"))


def _rules_of(world):
    return world["win"]["firewall"]["rules"]


def _orders_rule(world):
    return any(r["local_port"] == "8443" and r["remote"] == "10.0.2.0/24" and r["action"] == "Allow" and r["enabled"]
               and r["direction"] == "Inbound" for r in _rules_of(world))


WIN_ADV_FIREWALL = lesson(
    "windows-firewall-scoped-rule", "Windows", "advanced", "Open a new application port, to the right people only",
    "Read the current rules, add an inbound rule limited to one subnet and close an old rule that allows anyone.",
    "A firewall rule says which port, which direction and which source addresses. The narrower the source, the smaller the risk.",
    "A delivery door that opens only for the vans on the list.",
    "Every new application needs a port; the mistake is opening it to the whole network and never looking again.",
    ["inbound | connections coming in", "scope | allowed source addresses", "profile | domain, private or public network", "least exposure | open only what is used"],
    "flowchart LR\n  app[\"10.0.2.0/24\"] -->|8443| fw[\"firewall\"] --> svc[\"Orders API\"]\n  any[\"anyone\"] -.blocked.-> fw",
    ["port | which service | connection refused", "scope | who may connect | exposed to every machine", "profile | where it applies | open on untrusted networks"],
    ["Connection times out | Get-NetFirewallRule | add or enable the rule", "Reachable from too far | Get-NetFirewallAddressFilter | set RemoteAddress",
     "Old rules piling up | rules with source Any | disable, watch, then remove"],
    "Disable a doubtful rule first; if nothing breaks in a week, remove it.",
    (see("profile", "Is the firewall on?", "Read the profiles.", ["Get-NetFirewallProfile"]),
     see("legacy", "Who can use the old port?", "Read the source addresses of the legacy rule.",
         ["Get-NetFirewallRule -DisplayName 'Legacy app (any source)' | Get-NetFirewallAddressFilter"], how="RemoteAddress Any."),
     task("open", "Add a scoped rule", "Allow TCP 8443 inbound from 10.0.2.0/24 on the Domain profile.",
          _w(_orders_rule, "There is no enabled inbound allow rule for 8443 limited to 10.0.2.0/24."),
          ["New-NetFirewallRule -DisplayName 'Orders API (8443, app subnet)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 -RemoteAddress 10.0.2.0/24 -Profile Domain"],
          ["New-NetFirewallRule with -LocalPort and -RemoteAddress."]),
     task("close", "Close the open rule", "Disable the legacy rule.",
          _w(lambda w: any(r["name"] == "APP-LEGACY" and not r["enabled"] for r in _rules_of(w)), "The legacy rule is still enabled."),
          ["Disable-NetFirewallRule -DisplayName 'Legacy app (any source)'"], ["Disable-NetFirewallRule -DisplayName 'NAME'"]),
     see("verify", "Verify", "List the enabled inbound rules.", ["Get-NetFirewallRule -Direction Inbound -Enabled True"],
         how="Only the scoped rule is left.")),
    ("A rule allows 8443 from Any. What would you change first?",
     ["The port number", "RemoteAddress, to the clients that need it", "The rule's name", "Turn the firewall off"], 1,
     "Scope reduces who can even try."),
    consoles=_win("firewall"))


def _left_groups(world):
    groups = _account(world, "dkim").get("groups", [])
    return "Finance-RW" not in groups and "Eng-Staff" not in groups


def _computer(world) -> dict:
    return world["win"]["computers"].get("SALES-WS07", {})


WIN_PROD_LEAVER = lesson(
    "windows-offboard-leaver", "Windows", "production", "Close down a leaver's access",
    "Record what the person had, disable the account, remove its groups, note why, and retire the laptop object.",
    "When someone leaves you stop the sign-in first, then remove access, and keep a record instead of deleting.",
    "Taking back the badge: deactivate it, strip its doors, file it with a note.",
    "An account that stays open after someone leaves is a common way into a network.",
    ["disable | stop sign-in but keep the object", "group removal | take back access", "OU | a folder for directory objects", "audit trail | what was done and why"],
    "flowchart LR\n  hr[\"leaver ticket\"] --> d[\"disable\"] --> g[\"remove groups\"] --> n[\"note ticket\"] --> pc[\"retire computer\"]",
    ["disable first | stops access at once | they can still sign in", "group record | allows a handover or a reversal | nobody knows what they had",
     "computer object | the machine's trust | a lost laptop stays trusted"],
    ["Still able to sign in | existing sessions | sign them out and revoke tokens", "Mail or shares still open | nested or direct groups | review all memberships",
     "Deleted too early | files have no owner | disable and keep for the retention period"],
    "Follow the written leaver process and its retention period; deleting is a later, separate step.",
    (see("had", "Record what they had", "List the groups before changing anything.",
         ["Get-ADPrincipalGroupMembership -Identity dkim"], how="Finance-RW and Eng-Staff."),
     task("disable", "Stop sign-in", "Disable dkim.",
          _w(lambda w: _account(w, "dkim").get("enabled") is False, "dkim can still sign in."),
          ["Disable-ADAccount -Identity dkim"], ["Disable-ADAccount -Identity NAME"]),
     task("groups", "Remove access", "Remove dkim from Finance-RW and Eng-Staff.",
          _w(_left_groups, "dkim still belongs to a team group."),
          ["Remove-ADGroupMember -Identity Finance-RW -Members dkim -Confirm:$false",
           "Remove-ADGroupMember -Identity Eng-Staff -Members dkim -Confirm:$false"],
          ["One Remove-ADGroupMember per group."]),
     task("note", "Say why", "Set the account description to include the ticket HR-1042.",
          _w(lambda w: "HR-1042" in str(_account(w, "dkim").get("description", "")), "The description does not mention HR-1042."),
          ["Set-ADUser -Identity dkim -Description 'Left the company, ticket HR-1042'"], ["Set-ADUser -Description"]),
     task("laptop", "Retire the laptop", "Disable the computer account SALES-WS07 and move it to OU=Retired.",
          _w(lambda w: _computer(w).get("enabled") is False and _computer(w).get("dn", "").endswith(f"OU=Retired,{_DC}"),
             "SALES-WS07 must be disabled and in the Retired OU."),
          ["Disable-ADAccount -Identity 'SALES-WS07$'",
           f"Move-ADObject -Identity 'CN=SALES-WS07,OU=Sales,OU=Workstations,{_DC}' -TargetPath 'OU=Retired,{_DC}'"],
          ["A computer's account name ends in $.", "Move-ADObject takes the object's distinguished name."]),
     see("verify", "Verify", "Read the account once more.", ["Get-ADUser -Identity dkim -Properties Description, MemberOf"],
         how="Disabled, described, and in no team group.")),
    ("Why disable rather than delete on the day someone leaves?",
     ["Deleting is not possible", "It stops access while keeping ownership, history and the option to reverse", "Disabled accounts use less space", "Groups require it"], 1,
     "Delete later, after the retention period."),
    consoles=_win("offboarding"), minutes=25)


def _policy(world) -> dict:
    return world["win"]["policy"]


WIN_PROD_PASSWORDS = lesson(
    "windows-domain-password-policy", "Windows", "production", "Raise the domain password standard safely",
    "Read the current policy and exceptions, strengthen length and lockout, and remove a never-expires exception.",
    "The domain password policy sets the rules for every account, so a change here reaches everyone.",
    "Changing the lock standard for a whole building, not one door.",
    "Auditors ask what the minimum length and lockout settings are and who is exempt.",
    ["password policy | domain-wide rules", "lockout threshold | wrong tries before locking", "lockout duration | how long it stays locked",
     "exception | an account excused from a rule"],
    "flowchart TB\n  pol[\"domain password policy\"] --> users[\"all user accounts\"]\n  ex[\"never-expires exception\"] -.skips.-> pol",
    ["minimum length | resists guessing | short passwords", "lockout | slows attacks | unlimited guesses, or easy denial of service",
     "exceptions | reviewed one by one | an old secret lives for years"],
    ["Users locked out often | threshold too low | raise it and keep the duration short", "Weak passwords still present | rules apply at next change | plan the change",
     "Service fails after expiry | it relied on an exception | move it to a managed identity"],
    "Announce a policy change before it applies, and check service accounts first: they cannot click Change password.",
    (see("read", "Read the policy and exceptions", "Look before changing.",
         ["Get-ADDefaultDomainPasswordPolicy", "Search-ADAccount -PasswordNeverExpires"], how="Note the length and who is exempt."),
     task("policy", "Strengthen the policy", "Minimum length 14, lock after 10 wrong tries for 15 minutes.",
          _w(lambda w: _policy(w)["min_len"] == 14 and _policy(w)["lockout_threshold"] == 10 and _policy(w)["lockout_duration_min"] == 15,
             "The policy is not 14 characters, 10 tries and 15 minutes yet."),
          ["Set-ADDefaultDomainPasswordPolicy -Identity corp.fixitlab.local -MinPasswordLength 14 -LockoutThreshold 10 -LockoutDuration 00:15:00 -LockoutObservationWindow 00:15:00"],
          ["Set-ADDefaultDomainPasswordPolicy takes durations as hh:mm:ss."]),
     task("exception", "Remove the exception", "Make svc-report's password expire like the others.",
          _w(lambda w: _account(w, "svc-report").get("password_never_expires") is False, "svc-report never expires."),
          ["Set-ADUser -Identity svc-report -PasswordNeverExpires $false"], ["Set-ADUser -PasswordNeverExpires $false"]),
     see("verify", "Verify", "Read the policy again.", ["Get-ADDefaultDomainPasswordPolicy"], how="The new values are in force.")),
    ("A new minimum length applies to existing passwords when?",
     ["Immediately, they stop working", "The next time each password is changed", "After a reboot", "Never"], 1,
     "Existing passwords are not re-checked."),
    consoles=_win("password-policy"), minutes=25)


_WINDOWS = (WIN_BEG_SERVICES, WIN_BEG_STARTER, WIN_INT_SHARE, WIN_INT_DNS, WIN_ADV_TASKS, WIN_ADV_FIREWALL, WIN_PROD_LEAVER,
            WIN_PROD_PASSWORDS)


# =========================================================================== VMware
_VC = (("infra-vsphere", "healthy"),)
_VC_NOTE = " `vc` is this lesson's stand-in for the vSphere Client buttons, not a VMware command line."


def _v(test, why: str):
    """`test(vCenter inventory)` is true."""
    return where("infra-vsphere", test, why)


def _vm(state, name: str) -> dict:
    return named(state["vms"], name)


VMW_BEG_CREATE = lesson(
    "vmware-create-first-vm", "VMware", "beginner", "Look around vCenter and create a virtual machine",
    "Read the hosts, machines and datastores, create a small VM and power it on.",
    "A virtual machine is a computer made of software. vCenter decides which physical host runs it and where its disk lives.",
    "Renting a room in a building: you choose the size, the building manager chooses the floor.",
    "Creating machines of the right size is the most common request in a virtual estate.",
    ["host | a physical server running ESXi", "datastore | the storage holding VM disks", "vCPU | a virtual processor", "power state | on, off or suspended"],
    "flowchart TB\n  vc[\"vCenter\"] --> h1[\"esxi-01\"]\n  vc --> h2[\"esxi-02\"]\n  h1 --> vm[\"report-01\"]\n  vm --> ds[\"datastore\"]",
    ["host | provides CPU and memory | nowhere to run", "datastore | holds the disk | creation fails when full",
     "vCenter | one view of everything | each host managed alone"],
    ["No space | datastore list | choose another datastore", "Will not power on | host state | connect or leave maintenance",
     "Slow guest | size too small or host busy | check both before adding vCPUs"],
    "Size from what the application needs; unused vCPUs make scheduling worse." + _VC_NOTE,
    (see("look", "Read the inventory", "List the hosts, machines and datastores.", ["vc host list", "vc vm list", "vc datastore list"]),
     task("create", "Create the VM", "Create report-01 with 2 vCPUs, 4096 MB and a 40 GB disk.",
          _v(lambda s: _vm(s, "report-01").get("cpu") == 2 and _vm(s, "report-01").get("memory_mb") == 4096,
             "report-01 does not exist with 2 vCPUs and 4096 MB."),
          ["vc vm create report-01 cpu=2 memory_mb=4096 disk_gb=40"], ["vc vm create NAME cpu= memory_mb= disk_gb="]),
     task("on", "Power it on", "Start report-01.", _v(lambda s: _vm(s, "report-01").get("power") == "poweredOn", "report-01 is still off."),
          ["vc vm poweron report-01"], ["vc vm poweron NAME"]),
     see("verify", "Verify", "Read its configuration.", ["vc vm info report-01"], how="Powered on with the size you chose.")),
    ("Where does a VM's disk live?",
     ["In the host's memory", "On a datastore", "Inside vCenter", "On the network switch"], 1, "The host runs it; the datastore stores it."),
    consoles=_VC, minutes=15)


VMW_BEG_TEMPLATE = lesson(
    "vmware-deploy-from-template", "VMware", "beginner", "Deploy a machine from a template",
    "Pick a prepared template, deploy from it, label the owner and start the machine.",
    "A template is a ready-made machine you stamp copies from, so every new server starts the same.",
    "A cookie cutter: shape it once, then every biscuit matches.",
    "Hand-building each server produces differences nobody remembers.",
    ["template | a VM image that cannot be powered on", "deploy | create a new VM from it", "annotation | the note on a VM", "standard build | the agreed starting point"],
    "flowchart LR\n  tpl[\"ubuntu-2204-template\"] --> vm[\"app-03\"] --> note[\"owner note\"] --> on[\"powered on\"]",
    ["template | the standard | every server differs", "annotation | who owns it | orphan machines", "naming | finding it later | test-new-final-2"],
    ["Template missing | template list | check the name", "Name taken | vm list | choose another",
     "Wrong size | template defaults | edit while powered off"],
    "An owner and purpose on every VM saves an investigation later." + _VC_NOTE,
    (see("templates", "Choose the template", "List the templates.", ["vc template list"]),
     task("deploy", "Deploy", "Deploy app-03 from ubuntu-2204-template.",
          _v(lambda s: _vm(s, "app-03").get("from_template") == "ubuntu-2204-template", "app-03 was not deployed from the Ubuntu template."),
          ["vc vm deploy ubuntu-2204-template app-03"], ["vc vm deploy TEMPLATE NAME"]),
     task("owner", "Record the owner", "Set the annotation to say the web team owns it.",
          _v(lambda s: "web team" in str(_vm(s, "app-03").get("annotation", "")).lower(), "The note does not name the web team."),
          ["vc vm set app-03 annotation='Owner: web team'"], ["vc vm set NAME annotation='...'"]),
     task("on", "Start it", "Power app-03 on.", _v(lambda s: _vm(s, "app-03").get("power") == "poweredOn", "app-03 is still off."),
          ["vc vm poweron app-03"], ["vc vm poweron NAME"]),
     see("verify", "Verify", "Read the new machine.", ["vc vm info app-03"])),
    ("Why deploy from a template?",
     ["It uses no storage", "Every machine starts from the same tested build", "It skips vCenter", "It needs no name"], 1, "Consistency."),
    consoles=_VC, minutes=15)


def _api_sized(state):
    vm = _vm(state, "api-prod-01")
    return vm.get("cpu") == 4 and vm.get("memory_mb") == 8192


VMW_INT_RESIZE = lesson(
    "vmware-resize-a-vm", "VMware", "intermediate", "Give a VM more CPU and memory",
    "Shut the guest down cleanly, change its size and bring it back.",
    "Unless hot add was enabled beforehand, CPU and memory change only while the VM is off.",
    "Fitting a bigger engine: switch off first, then start and check.",
    "Resizing is routine, and doing it with a hard power off risks the data inside.",
    ["shut down guest | asks the operating system to stop", "power off | cuts the power", "hot add | grow while running, if enabled", "VMware Tools | lets vCenter ask the guest"],
    "flowchart LR\n  down[\"shut down guest\"] --> edit[\"4 vCPU, 8 GB\"] --> up[\"power on\"] --> check[\"verify\"]",
    ["VMware Tools | clean shutdown | only a hard power off", "hot add setting | change while running | an outage is needed",
     "host capacity | room for the bigger VM | contention"],
    ["Edit refused | VM powered on | shut down first", "Guest shutdown refused | Tools not running | use the console inside the guest",
     "No faster after growing | the bottleneck is elsewhere | measure before adding more"],
    "Agree the window with the service owner; this takes the API down for a few minutes." + _VC_NOTE,
    (see("before", "Record the current size", "Read the VM.", ["vc vm info api-prod-01"], how="2 vCPUs and 4096 MB."),
     task("down", "Shut down cleanly", "Shut down the guest of api-prod-01.",
          _v(lambda s: _vm(s, "api-prod-01").get("power") == "poweredOff" and _vm(s, "api-prod-01").get("last_power_off") == "guest",
             "api-prod-01 has not been shut down through the guest."),
          ["vc vm poweroff api-prod-01"], ["vc vm poweroff NAME asks the guest to shut down."]),
     task("size", "Resize", "Set 4 vCPUs and 8192 MB.", _v(_api_sized, "api-prod-01 is not 4 vCPUs and 8192 MB."),
          ["vc vm set api-prod-01 cpu=4 memory_mb=8192"], ["vc vm set NAME cpu= memory_mb="]),
     task("up", "Bring it back", "Power api-prod-01 on.",
          _v(lambda s: _api_sized(s) and _vm(s, "api-prod-01").get("power") == "poweredOn", "The resized VM is not running."),
          ["vc vm poweron api-prod-01"], ["vc vm poweron NAME"]),
     see("after", "Verify", "Read it again.", ["vc vm info api-prod-01"])),
    ("The VM is running and hot add is off. You need more memory. What now?",
     ["Edit it anyway", "Plan a shutdown, resize, power on", "Delete and recreate", "Migrate it"], 1, "The change needs the VM off."),
    consoles=_VC)


def _data_disk(state):
    return any(d.get("capacity_gb") == 200 for d in _vm(state, "db-prod-01").get("disks") or [])


VMW_INT_STORAGE = lesson(
    "vmware-grow-storage", "VMware", "intermediate", "Add a data disk and keep datastore headroom",
    "Check free space, give the database VM a new disk and extend a datastore that is running low.",
    "Every VM disk comes out of a datastore. Thin disks take space only as data is written, so free space needs watching.",
    "A warehouse renting shelves: more shelves promised than filled is fine until everyone fills them.",
    "A full datastore stops every VM on it at once.",
    ["thin disk | grows as data is written", "thick disk | reserves space at once", "datastore free space | room left", "extend | add capacity to a datastore"],
    "flowchart LR\n  vm[\"db-prod-01\"] --> d1[\"system disk\"]\n  vm --> d2[\"new data disk\"]\n  d2 --> ds[\"datastore-nfs-01\"]",
    ["datastore | capacity | VMs pause on a full store", "separate data disk | grow and back up independently | data fills the system disk",
     "headroom | room for snapshots | a snapshot fills the store"],
    ["Disk not visible in the guest | rescan inside the guest | then partition and mount", "Datastore near full | snapshots and old disks | clean up or extend",
     "Thin disks overcommitted | provisioned versus free | plan capacity early"],
    "The guest still has to partition and format the new disk; vCenter only provides it." + _VC_NOTE,
    (see("space", "Check the space", "List the datastores.", ["vc datastore list", "vc vm info db-prod-01"]),
     task("disk", "Add the data disk", "Add a 200 GB disk to db-prod-01.", _v(_data_disk, "db-prod-01 has no 200 GB disk."),
          ["vc vm disk-add db-prod-01 size_gb=200"], ["vc vm disk-add NAME size_gb="]),
     task("expand", "Extend the busy datastore", "Add 500 GB to datastore-ssd-01.",
          _v(lambda s: named(s["datastores"], "datastore-ssd-01").get("capacity_gb") == 2548, "datastore-ssd-01 has not grown by 500 GB."),
          ["vc datastore expand datastore-ssd-01 gb=500"], ["vc datastore expand NAME gb="]),
     see("verify", "Verify", "Read both again.", ["vc datastore list", "vc vm info db-prod-01"])),
    ("Why can a thin-provisioned datastore fill up unexpectedly?",
     ["Thin disks are slower", "The disks together can grow beyond the capacity", "vCenter deletes files", "Snapshots are free"], 1,
     "Provisioned space can exceed real space."),
    consoles=_VC)


def _login(state, name: str) -> dict:
    return next((u for u in state["vcenter_users"] if u["username"] == name), {})


VMW_ADV_ACCESS = lesson(
    "vmware-least-privilege-access", "VMware", "advanced", "Give a monitoring service only the access it needs",
    "Read the roles, create a read-only service login and a named role for operators.",
    "A role is a list of things one may do. A user gets a role, so what a login can break is decided up front.",
    "A visitor pass that opens the lobby but not the server room.",
    "A monitoring tool logged in as Administrator turns its leaked password into control of every VM.",
    ["role | a set of privileges", "service account | a login used by software", "Read Only | can look, cannot change", "least privilege | the minimum that works"],
    "flowchart LR\n  mon[\"monitoring tool\"] --> u[\"svc-monitor\"] --> ro[\"Read Only\"] --> vc[\"vCenter\"]",
    ["role | what is allowed | everyone is an administrator", "separate login | one job each | no way to tell who acted",
     "review | removes old access | accounts linger"],
    ["Tool cannot read | role too narrow | grant the missing privilege only", "Unexplained change | shared login | give each system its own",
     "Unknown account | user list | find the owner, then disable"],
    "Prefer directory groups for people; local logins are for services that need them." + _VC_NOTE,
    (see("read", "Read roles and users", "Look at what exists.", ["vc role list", "vc user list"]),
     task("monitor", "Create the service login", "Create svc-monitor with the Read Only role.",
          _v(lambda s: _login(s, "svc-monitor").get("role") == "Read Only", "svc-monitor does not exist with Read Only."),
          ["vc user create svc-monitor password='M0nitor-Only-26' role='Read Only'"], ["vc user create NAME password= role="]),
     task("role", "Create an operator role", "Create a role called Night Operator.",
          _v(lambda s: "Night Operator" in s["roles_catalog"], "There is no Night Operator role."),
          ["vc role create 'Night Operator'"], ["vc role create NAME, quoted if it has spaces."]),
     task("assign", "Create and assign the operator", "Create ops-night as Read Only, then give it Night Operator.",
          _v(lambda s: _login(s, "ops-night").get("role") == "Night Operator", "ops-night does not have the Night Operator role."),
          ["vc user create ops-night password='N1ght-Shift-26' role='Read Only'", "vc user set-role ops-night 'Night Operator'"],
          ["vc user set-role NAME ROLE"]),
     see("verify", "Verify", "List the users.", ["vc user list"])),
    ("What role should a monitoring system normally have?",
     ["Administrator", "Read-only, plus only what it truly needs", "The owner's own login", "No Access"], 1, "It only has to look."),
    consoles=_VC)


def _alarm(state, name: str) -> dict:
    return named(state["alarm_definitions"], name)


VMW_ADV_ALARMS = lesson(
    "vmware-early-warning-alarms", "VMware", "advanced", "Raise an alarm before capacity runs out",
    "Read the existing alarms and add earlier warnings for datastore space and host memory.",
    "An alarm watches one measure and speaks when it crosses a line. Set the line early enough to act.",
    "A fuel light that comes on with a quarter tank, not with an empty one.",
    "A critical alert at the moment of failure leaves no time to order storage or move machines.",
    ["alarm definition | what to watch and when to fire", "threshold | the line", "warning | time to plan", "critical | time to act now"],
    "flowchart LR\n  m[\"datastore used %\"] --> w[\"warning 75\"] --> c[\"critical 85\"] --> full[\"full\"]",
    ["threshold | decides the notice you get | too late or too noisy", "severity | who is woken | everything looks urgent", "owner | someone acts | alarms ignored"],
    ["Too many alarms | thresholds too low | tune from history", "Missed outage | no alarm on that measure | add one",
     "Alarm with no action | no runbook | write what to do"],
    "Every alarm should name an action; remove the ones nobody acts on." + _VC_NOTE,
    (see("read", "Read the alarms", "See what is watched now.", ["vc alarm list", "vc datastore list"]),
     task("ds", "Warn about datastore space", "Create Datastore filling up: Datastore disk.used above 75, severity warning.",
          _v(lambda s: _alarm(s, "Datastore filling up").get("threshold") == 75 and _alarm(s, "Datastore filling up").get("entity_type") == "Datastore"
             and _alarm(s, "Datastore filling up").get("metric") == "disk.used", "The datastore warning is missing or wrong."),
          ["vc alarm create 'Datastore filling up' entity_type=Datastore metric=disk.used threshold=75 severity=warning"],
          ["vc alarm create NAME entity_type= metric= threshold= severity="]),
     task("host", "Warn about host memory", "Create Host memory high: HostSystem mem.usage above 80.",
          _v(lambda s: _alarm(s, "Host memory high").get("threshold") == 80 and _alarm(s, "Host memory high").get("entity_type") == "HostSystem"
             and _alarm(s, "Host memory high").get("metric") == "mem.usage", "The host memory warning is missing or wrong."),
          ["vc alarm create 'Host memory high' entity_type=HostSystem metric=mem.usage threshold=80 severity=warning"],
          ["The same verb with entity_type=HostSystem."]),
     see("verify", "Verify", "List the alarms.", ["vc alarm list"])),
    ("Why warn at 75 percent when critical is at 85?",
     ["To fill the log", "To leave time to plan before it is urgent", "Datastores stop at 75", "No reason"], 1, "Notice is the point."),
    consoles=_VC)


def _db_snapshots(state) -> list:
    return [s["name"] for s in _vm(state, "db-prod-01").get("snapshots") or []]


VMW_PROD_ROLLBACK = lesson(
    "vmware-change-with-rollback", "VMware", "production", "Make a change you can undo",
    "Snapshot a database VM before a change, roll back when the change goes wrong, then remove the snapshot.",
    "A snapshot keeps the VM as it was. Reverting throws away everything since; deleting it keeps the present.",
    "A save point in a game: go back to it, or discard it once you are past the hard part.",
    "A change without a tested way back becomes an outage that lasts as long as the repair.",
    ["revert | return to the snapshot, losing later writes", "delete snapshot | merge and keep the present", "change window | agreed time", "rollback criteria | when to give up"],
    "flowchart LR\n  snap[\"pre-patch\"] --> change --> ok{\"healthy?\"}\n  ok -- no --> revert\n  ok -- yes --> delete[\"delete snapshot\"]\n  revert --> delete",
    ["snapshot | the way back | repair by hand under pressure", "rollback criteria | a clear decision | hoping it recovers", "clean-up | no growing delta | datastore fills"],
    ["Revert lost data | writes since the snapshot are gone | quiesce or stop the app first", "Snapshot grows | left for days | delete after the change",
     "Database inconsistent | crash-consistent only | use the database's own backup as well"],
    "A snapshot is not a backup, and on a database take a real backup too. Delete the change snapshot the same day." + _VC_NOTE,
    (see("before", "Read the starting state", "Check the VM and its snapshots.", ["vc vm info db-prod-01"], how="There is one old snapshot: leave it."),
     task("snap", "Take the change snapshot", "Snapshot db-prod-01 as pre-patch.", _v(lambda s: "pre-patch" in _db_snapshots(s), "No pre-patch snapshot."),
          ["vc vm snapshot db-prod-01 pre-patch"], ["vc vm snapshot NAME SNAPSHOT"]),
     task("revert", "Roll back", "The change failed its health check: revert to pre-patch.",
          _v(lambda s: _vm(s, "db-prod-01").get("reverted_to") == "pre-patch", "db-prod-01 has not been reverted to pre-patch."),
          ["vc vm revert db-prod-01 pre-patch"], ["vc vm revert NAME SNAPSHOT"]),
     task("clean", "Remove only your snapshot", "Delete pre-patch and keep the older one.",
          _v(lambda s: _vm(s, "db-prod-01").get("reverted_to") == "pre-patch" and _db_snapshots(s) == ["pre-upgrade-2024-01"],
             "Delete pre-patch only."),
          ["vc vm snapshot-remove db-prod-01 pre-patch"], ["vc vm snapshot-remove NAME SNAPSHOT"]),
     see("verify", "Verify", "Read the VM again.", ["vc vm info db-prod-01"])),
    ("What happens to data written after the snapshot when you revert?",
     ["It is kept", "It is discarded", "It moves to another VM", "vCenter emails it"], 1, "Reverting returns to that moment."),
    consoles=_VC, minutes=25)


VMW_PROD_IMAGE = lesson(
    "vmware-publish-standard-image", "VMware", "production", "Publish a new standard image",
    "Clone a running server's build, seal it as a template and prove a machine can be deployed from it.",
    "Never convert the live server itself: clone it, turn the clone into a template, then test a deployment.",
    "Photocopy the master document before making it the form everyone fills in.",
    "A template nobody test-deployed fails on the day it is needed.",
    ["clone | a full copy of a VM", "template | a sealed image to deploy from", "golden image | the approved standard", "test deployment | proof it works"],
    "flowchart LR\n  src[\"monitor-prod-01\"] --> clone[\"image-build\"] --> tpl[\"ops-base-v2\"] --> test[\"ops-test-01\"]",
    ["clone | protects the source | the live server disappears", "version in the name | know what you deploy | old and new confused", "test | catches a broken image | found in production"],
    ["Convert refused | VM powered on | power the clone off", "Deployed VMs clash | unique identity not reset | generalise the guest first",
     "Old image still used | unversioned names | version and retire"],
    "Generalise the guest (hostname, keys, machine id) before sealing a real image; that happens inside the guest." + _VC_NOTE,
    (see("before", "What exists", "List templates and machines.", ["vc template list", "vc vm list"]),
     task("clone", "Clone the source", "Clone monitor-prod-01 as image-build.",
          _v(lambda s: bool(_vm(s, "image-build")) or any(t["name"] == "ops-base-v2" for t in s["templates"]), "There is no clone yet."),
          ["vc vm clone monitor-prod-01 image-build"], ["vc vm clone SOURCE NAME"]),
     task("seal", "Seal it", "Convert image-build to the template ops-base-v2, leaving monitor-prod-01 alone.",
          _v(lambda s: any(t["name"] == "ops-base-v2" for t in s["templates"]) and bool(_vm(s, "monitor-prod-01")),
             "The template ops-base-v2 is missing, or the live server was used up."),
          ["vc vm convert-template image-build ops-base-v2"], ["vc vm convert-template NAME TEMPLATE"]),
     task("test", "Prove it deploys", "Deploy ops-test-01 from it and power it on.",
          _v(lambda s: _vm(s, "ops-test-01").get("from_template") == "ops-base-v2" and _vm(s, "ops-test-01").get("power") == "poweredOn",
             "ops-test-01 from the new template is not running."),
          ["vc vm deploy ops-base-v2 ops-test-01", "vc vm poweron ops-test-01"], ["vc vm deploy, then vc vm poweron."]),
     see("verify", "Verify", "List templates and machines.", ["vc template list", "vc vm list"])),
    ("Why clone before converting to a template?",
     ["Templates need two copies", "Converting removes the VM from service", "Cloning is required by HA", "To save space"], 1,
     "A converted machine can no longer run."),
    consoles=_VC, minutes=25)


_VMWARE = (VMW_BEG_CREATE, VMW_BEG_TEMPLATE, VMW_INT_RESIZE, VMW_INT_STORAGE, VMW_ADV_ACCESS, VMW_ADV_ALARMS, VMW_PROD_ROLLBACK,
           VMW_PROD_IMAGE)


# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Windows", "VMware")
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = ()
LESSONS: tuple = (*_WINDOWS, *_VMWARE)
