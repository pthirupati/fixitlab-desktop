"""Further lessons so that every level of the infra tracks has at least three.

Every machine here is healthy and furnished for its lesson (see ../lesson_worlds_infra.py): none repeats a graded lab's fault.
All of it runs on simulated products and hardware.
"""
from __future__ import annotations

from .track_kit import after, both, content_of, files, has_text, lesson, named, see, task, where

_DC = "DC=corp,DC=fixitlab,DC=local"


def _win(key: str) -> tuple:
    return (("infra-windows", key),)


def where_file(path: str, test):
    """`test(file text)` is true."""
    def check(env):
        text = content_of(env, path)
        return (True, "") if text is not None and test(text) else (False, f"{path} does not list exactly what was asked.")
    return check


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


# =========================================================================== OpenStack
def _os(key: str) -> tuple:
    return (("infra-openstack", key),)


def _o(test, why: str):
    """`test(cloud state)` is true."""
    return where("infra-openstack", test, why)


def _server(s, name: str) -> dict:
    return named(s["instances"], name)


def _volume(s, name: str) -> dict:
    return named(s["volumes"], name)


def _attached(s, volume: str, server: str) -> bool:
    return bool(_server(s, server)) and _volume(s, volume).get("attached_to") == _server(s, server)["id"]


def _floating_of(s, server: str) -> str:
    ident = _server(s, server).get("id")
    return next((f["address"] for f in s["floating_ips"] if ident and f.get("instance") == ident), "")


def _grants(s, user: str) -> set:
    return {(a["project"], a["role"]) for a in s["role_assignments"] if a["user"] == user}


def _rule_on(s, server: str, port: int, remote: str) -> bool:
    groups = _server(s, server).get("security_groups", [])
    return any(r["direction"] == "ingress" and r["port_min"] == port and r["port_max"] == port and r["remote"] == remote
               for g in s["security_groups"] if g["name"] in groups for r in g["rules"])


_OS_NOTE = "The cloud is simulated: servers, networks and volumes are modelled, and nothing is a real machine."

OS_BEG_LAUNCH = lesson(
    "openstack-launch-first-instance", "OpenStack", "beginner", "Launch your first server from the command line",
    "Read the images, flavors and networks on offer, register a key pair, launch a server and stop it again.",
    "A cloud server is built from three choices: what is on its disk, how big it is and which network it joins.",
    "Ordering a rental car: model, size and pick-up point, plus the key you will be given.",
    "Every OpenStack environment is operated through these objects, whether by hand or by automation.",
    ["image | the disk a server starts from", "flavor | a size: vCPUs, memory and disk", "key pair | the SSH key placed in the server",
     "SHUTOFF | powered off, still present and still counted against quota"],
    "flowchart LR\n  img[\"image\"] --> vm[\"server util-01\"]\n  fl[\"flavor\"] --> vm\n  net[\"private network\"] --> vm\n  key[\"key pair\"] --> vm",
    ["Nova | runs servers | nothing launches", "Glance | stores images | no disk to boot from",
     "Neutron | gives networking | the server has no address"],
    ["Launch refused | flavor smaller than the image needs | pick a larger flavor", "Server in ERROR | server show, fault field | fix the cause, delete and relaunch",
     "Cannot log in | wrong or missing key pair | launch with the right --key-name"],
    "Stop does not free quota or a hypervisor reservation; delete what you no longer need. " + _OS_NOTE,
    (see("offer", "Read what is on offer", "List images, flavors and networks.",
         ["openstack image list", "openstack flavor list", "openstack network list"]),
     task("key", "Register a key pair", "Create a key pair called jump-key.",
          _o(lambda s: any(k["name"] == "jump-key" for k in s["keypairs"]), "There is no key pair called jump-key."),
          ["openstack keypair create jump-key"], ["openstack keypair create NAME"]),
     task("launch", "Launch util-01", "Boot util-01: image rhel-9, flavor m1.small, network private, key jump-key.",
          _o(lambda s: (_server(s, "util-01").get("status"), _server(s, "util-01").get("image"), _server(s, "util-01").get("flavor"),
                        _server(s, "util-01").get("key_name")) in (("ACTIVE", "rhel-9", "m1.small", "jump-key"),
                                                                   ("SHUTOFF", "rhel-9", "m1.small", "jump-key")),
             "util-01 is not running with that image, flavor and key."),
          ["openstack server create --flavor m1.small --image rhel-9 --network private --key-name jump-key util-01"],
          ["openstack server create --flavor F --image I --network N --key-name K NAME"]),
     see("read", "Read the server", "Check state, address and host.", ["openstack server show util-01"], how="ACTIVE on the private network."),
     task("stop", "Stop it", "Power util-01 off.", _o(lambda s: _server(s, "util-01").get("status") == "SHUTOFF", "util-01 is not SHUTOFF."),
          ["openstack server stop util-01"], ["openstack server stop NAME"]),
     see("list", "Compare", "List servers.", ["openstack server list"], how="web-01 ACTIVE, util-01 SHUTOFF.")),
    ("A server is SHUTOFF. What is true of it?",
     ["Its quota is released", "It still exists and still counts against quota", "Its disk is erased", "It will delete itself"], 1,
     "Only deleting a server gives its quota back."),
    consoles=_os("healthy"))


OS_BEG_VOLUMES = lesson(
    "openstack-volume-lifecycle", "OpenStack", "beginner", "Create, attach and retire a volume",
    "Create a volume, give it to a running server, inspect it and remove it cleanly.",
    "A volume is a disk that lives apart from any server and can be plugged into one.",
    "An external drive: buy it, plug it in, unplug it, throw it away, in that order.",
    "Data that must outlive a server belongs on a volume.",
    ["Cinder | the block storage service", "available | exists and is not attached", "in-use | attached to a server",
     "device | the name the guest sees, such as /dev/vdb"],
    "flowchart LR\n  c[\"create\"] --> a[\"available\"] --> i[\"in-use on web-01\"] --> a2[\"available\"] --> d[\"deleted\"]",
    ["volume | holds the data | data is tied to one server", "attachment | connects it | the guest sees no disk",
     "status | decides what is allowed | an operation is refused"],
    ["Cannot delete | still attached or has snapshots | detach, remove snapshots", "No disk in the guest | not attached | server add volume",
     "Create refused | volume or gigabyte quota | quota show"],
    "Before detaching in real life, unmount the filesystem inside the guest. " + _OS_NOTE,
    (see("before", "Read what exists", "List volumes.", ["openstack volume list"]),
     task("create", "Create it", "Create a 20 GiB volume called logs-vol.",
          _o(lambda s: _volume(s, "logs-vol").get("size_gb") == 20, "There is no 20 GiB volume called logs-vol."),
          ["openstack volume create --size 20 logs-vol"], ["openstack volume create --size GB NAME"]),
     task("attach", "Attach it", "Attach logs-vol to web-01.",
          _o(lambda s: _attached(s, "logs-vol", "web-01"), "logs-vol is not attached to web-01."),
          ["openstack server add volume web-01 logs-vol"], ["openstack server add volume SERVER VOLUME"]),
     see("show", "Read the attachment", "Show the volume.", ["openstack volume show logs-vol"], how="status in-use, with a device name."),
     task("retire", "Retire it", "Detach logs-vol and delete it.",
          after(_o(lambda s: not _volume(s, "logs-vol"), "logs-vol still exists."),
                (r"openstack\s+server\s+add\s+volume", "openstack server add volume"),
                (r"openstack\s+volume\s+delete", "openstack volume delete")),
          ["openstack server remove volume web-01 logs-vol", "openstack volume delete logs-vol"],
          ["An attached volume cannot be deleted.", "openstack server remove volume first."]),
     see("after", "Verify", "List volumes again.", ["openstack volume list"], how="logs-vol is gone.")),
    ("A volume is in-use. Can it be deleted?",
     ["Yes, at once", "No, it has to be detached first", "Only at night", "Only by deleting the image"], 1,
     "Cinder refuses to delete an attached volume."),
    consoles=_os("healthy"), minutes=15)


OS_INT_PUBLISH = lesson(
    "openstack-publish-service", "OpenStack", "intermediate", "Publish a metrics port to the operations network",
    "Make a security group for one port, attach it to a running server, give the server a floating IP and prove the path.",
    "Reaching a server from outside needs an outside address and a rule that lets the traffic in.",
    "A building with a street address and a doorman holding a guest list.",
    "Publishing too widely is a common finding; a narrow, named group keeps each opening reviewable.",
    ["floating IP | an outside address mapped to a server", "security group | the allow list on a server's port",
     "remote prefix | who the rule admits", "bastion | the management host outside the cloud"],
    "flowchart LR\n  b[\"bastion 203.0.113.10\"] --> f[\"floating IP\"] --> r[\"router1\"] --> s[\"security groups\"] --> w[\"web-01:9100\"]",
    ["router | joins the tenant network to the outside | the floating IP will not associate", "floating IP | the way in | only fixed addresses exist",
     "security group | filters | the connection times out"],
    ["Connection timed out | no rule for the port | security group rule list", "Cannot associate | no router with a gateway | router show",
     "Open to everyone | remote 0.0.0.0/0 | narrow the prefix"],
    "Name groups after their purpose so a later review can decide whether they are still needed. " + _OS_NOTE,
    (see("look", "See what web-01 allows", "Show the server and the groups.",
         ["openstack server show web-01", "openstack security group list"], how="web-01 has no floating IP."),
     task("group", "Write the rule", "Create metrics-sg allowing TCP 9100 from 203.0.113.0/24, and add it to web-01.",
          _o(lambda s: _rule_on(s, "web-01", 9100, "203.0.113.0/24"), "web-01 has no rule for TCP 9100 from 203.0.113.0/24."),
          ["openstack security group create metrics-sg",
           "openstack security group rule create --protocol tcp --dst-port 9100 --remote-ip 203.0.113.0/24 --ingress metrics-sg",
           "openstack server add security group web-01 metrics-sg"],
          ["Create the group, then the rule, then attach the group to the server."]),
     task("address", "Give it an outside address", "Allocate a floating IP from public and add it to web-01.",
          _o(lambda s: bool(_floating_of(s, "web-01")), "web-01 has no floating IP."),
          ["openstack floating ip create public", "openstack server add floating ip web-01 172.24.4.100"],
          ["openstack floating ip create public prints the address.", "openstack server add floating ip SERVER ADDRESS"]),
     see("prove", "Prove it from outside", "Ask the port from the bastion.", ["curl http://172.24.4.100:9100"], how="HTTP/1.1 200 OK."),
     see("closed", "Prove the rest is closed", "Try SSH from the bastion; no rule admits it.", ["ssh ubuntu@172.24.4.100"],
         how="The connection times out.", ok_codes=(255,))),
    ("Why did SSH time out while port 9100 answered?",
     ["The floating IP only carries one port", "No security group on web-01 has a rule for port 22", "SSH needs a second router", "The key was wrong"], 1,
     "Security groups allow only what their rules name."),
    consoles=_os("healthy"))


OS_INT_AUDITOR = lesson(
    "openstack-readonly-auditor", "OpenStack", "intermediate", "Give an auditor read-only access",
    "Create a user, grant the reader role on one project and prove it can look but not touch.",
    "What someone may do is decided by the role they hold on a project, not by the account alone.",
    "A visitor pass: you may walk round and look, but the machines are not yours to switch off.",
    "Least privilege is easiest to defend when you have tested both what works and what is refused.",
    ["Keystone | the identity service", "project | a container for resources and quota", "role | admin, member or reader",
     "role assignment | user plus role plus project"],
    "flowchart LR\n  u[\"audit-reader\"] -->|reader| p[\"fixitlab-prod\"]\n  p --> l[\"list: allowed\"]\n  p --> x[\"stop: 403\"]",
    ["user | who signs in | no identity to audit", "role | what is allowed | too much or too little",
     "scope | which project | access to the wrong resources"],
    ["HTTP 401 | no role on that project | role assignment list", "HTTP 403 | role does not permit writing | that is correct for reader",
     "Can change things | member or admin granted | remove the extra role"],
    "Review role assignments on a schedule and remove access when the audit ends. " + _OS_NOTE,
    (see("roles", "See the roles", "List roles and who has what.", ["openstack role list", "openstack role assignment list"]),
     task("user", "Create the account", "Create the user audit-reader.",
          _o(lambda s: any(u["name"] == "audit-reader" for u in s["users"]), "There is no user called audit-reader."),
          ["openstack user create audit-reader"], ["openstack user create NAME"]),
     task("grant", "Grant reader only", "Give audit-reader the reader role on fixitlab-prod and nothing else.",
          _o(lambda s: _grants(s, "audit-reader") == {("fixitlab-prod", "reader")},
             "audit-reader must hold exactly the reader role on fixitlab-prod."),
          ["openstack role add --user audit-reader --project fixitlab-prod reader"], ["openstack role add --user U --project P ROLE"]),
     see("read", "Act as the auditor", "List servers as audit-reader.", ["openstack --os-username audit-reader server list"],
         how="The list is allowed."),
     see("refused", "Try a change", "Try to stop web-01 as audit-reader.", ["openstack --os-username audit-reader server stop web-01"],
         how="HTTP 403: policy does not allow it.", ok_codes=(1,))),
    ("Which role lets a user look at resources without changing them?", ["admin", "member", "reader", "owner"], 2,
     "Reader is the read-only role."),
    consoles=_os("healthy"))


def _stack_of(s, name: str) -> dict:
    return named(s["heat_stacks"], name)


OS_ADV_HEAT = lesson(
    "openstack-heat-stack-lifecycle", "OpenStack", "advanced", "Manage a server as a Heat stack",
    "Create a stack from parameters, change it by updating the stack and remove everything it built in one step.",
    "A stack is a set of resources created, changed and deleted together from one description.",
    "A recipe: change the recipe and cook again, instead of editing the dish.",
    "Resources changed by hand drift from their description; changing the stack keeps the two the same.",
    ["Heat | the orchestration service", "parameter | a value you pass to the description", "update | apply new values to the stack",
     "replacement | the old resource is removed and a new one built"],
    "flowchart LR\n  p[\"parameters\"] --> h[\"Heat\"] --> s[\"reports-stack\"] --> v[\"server\"]\n  h -->|update| v2[\"rebuilt server\"]",
    ["Heat | applies the description | manual, unrepeatable builds", "parameters | make it reusable | one copy per environment",
     "stack status | says whether it worked | failures go unnoticed"],
    ["CREATE_FAILED | stack failures list | correct the parameter and update", "Server changed by hand | stack and reality differ | change through the stack",
     "Data lost on update | the server was replaced | keep data on volumes"],
    "An image change replaces the server, so plan it like a rebuild. " + _OS_NOTE,
    (see("none", "Start point", "List stacks and images.", ["openstack stack list", "openstack image list"]),
     task("create", "Create the stack", "Create reports-stack with flavor m1.small and key lab-key.",
          _o(lambda s: _stack_of(s, "reports-stack").get("status", "").endswith("_COMPLETE"), "reports-stack does not exist or did not complete."),
          ["openstack stack create --parameter flavor=m1.small --parameter key_name=lab-key reports-stack"],
          ["openstack stack create --parameter KEY=VALUE NAME"]),
     see("built", "See what it built", "Show the stack and the servers.", ["openstack stack show reports-stack", "openstack server list"]),
     task("update", "Move it to RHEL", "Update the stack so its server uses image rhel-9.",
          _o(lambda s: _stack_of(s, "reports-stack").get("status") == "UPDATE_COMPLETE"
             and _server(s, "reports-stack-web_server").get("image") == "rhel-9", "The stack's server is not on rhel-9 after an update."),
          ["openstack stack update --parameter image=rhel-9 reports-stack"], ["openstack stack update --parameter image=NAME STACK"]),
     task("delete", "Remove it", "Delete the stack and confirm its server went with it.",
          after(_o(lambda s: not _stack_of(s, "reports-stack") and not _server(s, "reports-stack-web_server"), "The stack or its server is still there."),
                (r"openstack\s+stack\s+create", "openstack stack create"), (r"openstack\s+stack\s+delete", "openstack stack delete")),
          ["openstack stack delete reports-stack"], ["openstack stack delete NAME"]),
     see("after", "Verify", "List stacks and servers.", ["openstack stack list", "openstack server list"], how="Only web-01 remains.")),
    ("Why change a stack-built server through the stack?",
     ["It is faster to type", "So the description keeps matching what is running", "Nova forbids other changes", "It avoids quotas"], 1,
     "A later update would undo or collide with hand-made changes."),
    consoles=_os("healthy"), minutes=25)


def _quota_of(s, project: str) -> dict:
    return s["quotas"].get(project, {})


OS_ADV_CAPACITY = lesson(
    "openstack-capacity-and-quota-review", "OpenStack", "advanced", "Review capacity and trim project quotas",
    "Compare what the hypervisors have with what projects are allowed, then reduce limits that were never needed.",
    "Quotas are promises. Promising far more than the hardware holds ends in failed launches.",
    "A car park that sold more permits than it has spaces.",
    "A regular review stops one project from taking the capacity another was promised.",
    ["quota | the most a project may use", "in use | what it uses now", "overcommit | allowing more virtual CPUs than physical",
     "hypervisor | a compute host that runs servers"],
    "flowchart LR\n  h[\"3 hypervisors\"] --> c[\"capacity\"]\n  q[\"project quotas\"] --> d[\"promised\"]\n  c --> x[\"compare\"]\n  d --> x",
    ["hypervisor list | real capacity | promises are made blind", "quota show | limits and use | nobody knows who is near the edge",
     "quota set | changes a limit | idle projects keep large promises"],
    ["No valid host | hosts full or disabled | hypervisor list, compute service list", "Quota exceeded | limit reached | quota show",
     "Lowered below use | existing servers stay, new ones are refused | agree with the owner first"],
    "Change limits with the project owner's agreement and record the old values so they can be restored. " + _OS_NOTE,
    (see("hardware", "Read the capacity", "Hypervisors and compute services.", ["openstack hypervisor list", "openstack compute service list"],
         how="Three hosts of 16 vCPUs and 64 GiB."),
     see("promised", "Read two idle projects", "Show their limits and use.", ["openstack quota show analytics", "openstack quota show platform"],
         how="Each may use 80 cores and nothing is in use."),
     task("analytics", "Trim analytics", "Set analytics to 4 instances, 8 cores and 16384 MB of RAM.",
          _o(lambda s: (_quota_of(s, "analytics").get("instances"), _quota_of(s, "analytics").get("cores"),
                        _quota_of(s, "analytics").get("ram_gb")) == (4, 8, 16), "analytics does not have those limits."),
          ["openstack quota set --instances 4 --cores 8 --ram 16384 analytics"], ["openstack quota set --instances N --cores N --ram MB PROJECT"]),
     task("platform", "Trim platform", "Set platform to 5 volumes and 1 floating IP.",
          _o(lambda s: (_quota_of(s, "platform").get("volumes"), _quota_of(s, "platform").get("floatingips")) == (5, 1),
             "platform does not have those limits."),
          ["openstack quota set --volumes 5 --floating-ips 1 platform"], ["openstack quota set --volumes N --floating-ips N PROJECT"]),
     see("verify", "Verify", "Read both again.", ["openstack quota show analytics", "openstack quota show platform"])),
    ("A quota is lowered below what a project already uses. What happens to its running servers?",
     ["They are deleted", "They keep running, and new requests are refused", "They are stopped", "They move to another project"], 1,
     "Quota is checked when something is requested."),
    consoles=_os("healthy"), minutes=25)


OS_PROD_REPLACE = lesson(
    "openstack-replace-server-keep-address", "OpenStack", "production", "Replace a server without changing its address",
    "Move a data volume and a floating IP from an old server to a freshly built one, prove it and retire the old one.",
    "Keep the things clients and data depend on separate from the server, then swap the server underneath them.",
    "Moving house but keeping your phone number and your furniture.",
    "Rebuilding is often safer than upgrading in place, provided the address and the data survive.",
    ["floating IP | the address clients use", "data volume | the state that must survive", "cutover | the moment traffic moves",
     "rollback | keeping the old server until the new one is proven"],
    "flowchart LR\n  ip[\"172.24.4.100\"] --> old[\"shop-01 ubuntu\"]\n  ip -.->|cutover| new[\"shop-02 rhel\"]\n  vol[\"shop-data\"] -.-> new",
    ["new server | the replacement | nothing to move to", "volume move | carries the data | an empty application",
     "address move | carries the clients | everyone must be told a new address"],
    ["Volume will not attach | still in-use | remove it from the old server", "Address will not associate | still held | remove it from the old server",
     "New server unreachable | wrong security group | launch with the same groups"],
    "Stop the application before moving its volume, and delete the old server only after the checks pass. " + _OS_NOTE,
    (see("record", "Record the starting point", "Server, volume and address.",
         ["openstack server show shop-01", "openstack volume list", "openstack floating ip list"]),
     see("baseline", "Prove it answers now", "Ask the service from the bastion.", ["curl http://172.24.4.100"], how="200 OK."),
     task("build", "Build the replacement", "Boot shop-02: rhel-9, m1.small, private network, security group web.",
          _o(lambda s: _server(s, "shop-02").get("status") == "ACTIVE" and _server(s, "shop-02").get("image") == "rhel-9"
             and "web" in _server(s, "shop-02").get("security_groups", []), "shop-02 is not running from rhel-9 with the web group."),
          ["openstack server create --flavor m1.small --image rhel-9 --network private --security-group web shop-02"],
          ["Use the same security group as shop-01."]),
     task("data", "Move the data", "Stop shop-01, detach shop-data and attach it to shop-02.",
          _o(lambda s: _attached(s, "shop-data", "shop-02"), "shop-data is not attached to shop-02."),
          ["openstack server stop shop-01", "openstack server remove volume shop-01 shop-data", "openstack server add volume shop-02 shop-data"],
          ["server stop, server remove volume, server add volume."]),
     task("cutover", "Move the address", "Take 172.24.4.100 from shop-01 and give it to shop-02.",
          _o(lambda s: _floating_of(s, "shop-02") == "172.24.4.100", "shop-02 does not hold 172.24.4.100."),
          ["openstack server remove floating ip shop-01 172.24.4.100", "openstack server add floating ip shop-02 172.24.4.100"],
          ["server remove floating ip, then server add floating ip."]),
     see("prove", "Prove the cutover", "Ask the same address.", ["curl http://172.24.4.100", "openstack server show shop-02"]),
     task("retire", "Retire the old server", "Delete shop-01.",
          _o(lambda s: not _server(s, "shop-01") and _floating_of(s, "shop-02") == "172.24.4.100" and _attached(s, "shop-data", "shop-02"),
             "shop-01 must be gone, with the address and data on shop-02."),
          ["openstack server delete shop-01"], ["openstack server delete NAME"])),
    ("Why keep shop-01 until the new server has answered?",
     ["It costs nothing", "It is the way back if the replacement fails", "Deleting it removes the floating IP from the cloud", "Nova requires it"], 1,
     "An intact old server makes rollback a matter of moving the volume and address back."),
    consoles=_os("replace"), minutes=30)


def _restored(s) -> bool:
    snap = named(s["volume_snapshots"], "db-data-pre-patch")
    vol = _volume(s, "db-data-check")
    return bool(snap) and vol.get("source_snapshot") == snap["id"] and _attached(s, "db-data-check", "verify-01")


OS_PROD_BACKUP = lesson(
    "openstack-prove-a-volume-backup", "OpenStack", "production", "Snapshot a database volume and prove you can restore it",
    "Take a snapshot before a patch window, build a volume from it, attach that to a scratch server and tidy up.",
    "A snapshot is only worth something once you have shown a usable volume can be made from it.",
    "Testing a spare key in the lock before you need it.",
    "Untested backups are discovered to be useless at the worst possible time.",
    ["snapshot | a point-in-time copy of a volume", "--force | allows a snapshot while attached", "restore | a new volume made from a snapshot",
     "scratch server | a throwaway machine for checking"],
    "flowchart LR\n  v[\"db-data\"] --> s[\"snapshot\"] --> r[\"db-data-check\"] --> t[\"verify-01\"]",
    ["snapshot | the point to return to | no way back after a bad patch", "restore test | proves it | an unusable copy goes unnoticed",
     "clean-up | frees quota | forgotten copies fill the project"],
    ["Snapshot refused | volume is in-use | --force, after quiescing the database", "Restore too small | size under the snapshot | use at least the source size",
     "Quota full | old test volumes | delete them"],
    "A crash-consistent snapshot of a busy database may need recovery; flush or stop writes first. " + _OS_NOTE,
    (see("look", "Find the volume", "List volumes and snapshots.", ["openstack volume list", "openstack volume snapshot list"]),
     task("snap", "Take the snapshot", "Snapshot db-data as db-data-pre-patch.",
          _o(lambda s: bool(named(s["volume_snapshots"], "db-data-pre-patch")), "There is no snapshot called db-data-pre-patch."),
          ["openstack volume snapshot create --volume db-data --force db-data-pre-patch"],
          ["The volume is attached, so the command needs --force."]),
     task("restore", "Restore it beside the original", "Make db-data-check from the snapshot and attach it to a new server verify-01 (cirros-0.6.2, m1.tiny).",
          _o(_restored, "db-data-check, made from the snapshot, is not attached to verify-01."),
          ["openstack volume create --snapshot db-data-pre-patch --size 30 db-data-check",
           "openstack server create --flavor m1.tiny --image cirros-0.6.2 --network private verify-01",
           "openstack server add volume verify-01 db-data-check"],
          ["openstack volume create --snapshot SNAPSHOT --size GB NAME", "Then boot verify-01 and server add volume."]),
     see("proof", "Read the restored volume", "Show it.", ["openstack volume show db-data-check"], how="in-use on verify-01, 30 GiB."),
     task("tidy", "Tidy up, keep the snapshot", "Remove verify-01 and db-data-check; db-data and the snapshot stay.",
          after(_o(lambda s: not _server(s, "verify-01") and not _volume(s, "db-data-check")
                   and bool(named(s["volume_snapshots"], "db-data-pre-patch")) and _attached(s, "db-data", "db-01"),
                   "Remove the test server and volume, and keep the snapshot and the original."),
                (r"openstack\s+volume\s+create\s+.*--snapshot", "a restore from the snapshot"),
                (r"openstack\s+volume\s+delete", "openstack volume delete")),
          ["openstack server remove volume verify-01 db-data-check", "openstack server delete verify-01",
           "openstack volume delete db-data-check"],
          ["Detach before deleting the volume."]),
     see("end", "Verify", "Volumes and snapshots.", ["openstack volume list", "openstack volume snapshot list"])),
    ("When do you know a backup works?",
     ["When the job says success", "When you have restored from it and checked the result", "When it is large", "When it is recent"], 1,
     "Only a restore exercises everything you will depend on."),
    consoles=_os("backup"), minutes=30)


_OPENSTACK = (OS_BEG_LAUNCH, OS_BEG_VOLUMES, OS_INT_PUBLISH, OS_INT_AUDITOR, OS_ADV_HEAT, OS_ADV_CAPACITY, OS_PROD_REPLACE,
              OS_PROD_BACKUP)


# =========================================================================== Datacenter
_DC_NOTE = "The site, its records and its management controller are simulated."


def _ran_on(path: str) -> tuple:
    return (r"(?:awk|cat|grep)\b.*" + path.replace(".", r"\."), f"a command that reads {path}")


_ASSETS = ("serial,hostname,rack,unit,owner\nCN7293672A001B,app-07,r07,12,web\nCN7293672A008A,build-03,r07,18,platform\n"
           "CN7293672A014C,db-02,r09,4,data\nCN7293672A021D,cache-01,r04,30,web\n")
_R07 = "unit,device\nU12,app-07\nU13,empty\nU14,empty\nU15,switch-a\nU16,empty\nU18,build-03\nU19,empty\n"

DC_BEG_FIND = lesson(
    "datacenter-find-the-server", "Datacenter", "beginner", "Find a server and the free space around it",
    "Read a server's serial number from its management controller, find it in the asset register and list the free rack units.",
    "Every machine has a serial number. The asset register says where the machine with that number sits.",
    "A library catalogue: the number on the spine tells you which shelf.",
    "A technician sent to the wrong rack can pull the wrong server.",
    ["FRU | replaceable unit data, including the serial", "rack unit (U) | 1.75 inches of rack height",
     "asset register | the record of what is where", "elevation | a drawing or list of a rack's units"],
    "flowchart LR\n  bmc[\"BMC: serial\"] --> reg[\"asset register\"] --> loc[\"rack r07, unit 18\"]",
    ["serial number | identifies the machine | two look-alikes get confused", "asset register | gives the location | a search rack by rack",
     "elevation | shows free units | hardware is ordered that does not fit"],
    ["Serial not in register | new or moved machine | confirm on site and record it", "Register disagrees with the rack | stale record | correct it",
     "No free units | full rack | pick another"],
    "Quote the serial, rack and unit in every hands-on ticket. " + _DC_NOTE,
    (see("fru", "Ask the machine who it is", "Read the FRU data.", ["ipmitool fru"], how="Note Board Serial."),
     see("register", "Read the register", "Look at the asset list.", ["cat /srv/dc/assets.csv"]),
     task("locate", "Record its location", "Save this server's register line to /root/asset.txt.",
          after(has_text("/root/asset.txt", r"^CN7293672A008A,build-03,r07,18,"), (r"ipmitool\s+fru", "ipmitool fru"), _ran_on("assets.csv")),
          ["grep CN7293672A008A /srv/dc/assets.csv > /root/asset.txt", "cat /root/asset.txt"], ["grep the serial number in the register."]),
     task("free", "List the free units", "Save the empty units of rack r07 to /root/free.txt.",
          after(has_text("/root/free.txt", r"^U13,empty$", r"^U14,empty$", r"^U16,empty$", r"^U19,empty$"), _ran_on("r07.csv")),
          ["grep empty /srv/dc/r07.csv > /root/free.txt", "cat /root/free.txt"], ["The elevation file marks free units as empty."]),
     see("count", "Count them", "How many units are free?", ["grep -c empty /srv/dc/r07.csv"], how="4, but not all next to each other.")),
    ("A new 2U server must go into r07. Which pair of units can take it?",
     ["U13 and U14", "U16 and U19", "U12 and U13", "Any two free units"], 0, "It needs two units that are next to each other."),
    setup=files({"/srv/dc/assets.csv": _ASSETS, "/srv/dc/r07.csv": _R07}), sim_type="baremetal", minutes=15)


def _sel_cleared(env):
    if not env.state.__dict__.get("sel", {}).get("cleared"):
        return False, "The event log has not been cleared."
    return has_text("/root/sel.txt", r"System Boot")(env)


DC_BEG_BMC = lesson(
    "datacenter-bmc-event-log", "Datacenter", "beginner", "Read and archive the management controller's log",
    "Find the BMC's network address, save its event log as evidence and then clear it.",
    "The BMC keeps a diary of hardware events. Keep a copy before you empty it.",
    "Photocopying a logbook before starting a new one.",
    "A full or cleared log with no copy loses the history a vendor will ask for.",
    ["BMC | management controller with its own network port", "SEL | system event log", "out of band | reached without the operating system",
     "archive | a saved copy"],
    "flowchart LR\n  you --> bmc[\"BMC 10.64.90.11\"] --> sel[\"event log\"] --> file[\"saved copy\"] --> clear",
    ["BMC network | the way in | nothing reachable when the host is down", "SEL | hardware history | faults cannot be dated",
     "saved copy | evidence | the history is gone after a clear"],
    ["No BMC reply | wrong address or cable | lan print from the host, check the switch port", "Log full | many old entries | save, then clear",
     "Odd timestamps | BMC clock wrong | set it before relying on it"],
    "Attach the saved log to the ticket before clearing. " + _DC_NOTE,
    (see("net", "Find the BMC address", "Print the BMC's network settings.", ["ipmitool lan print"]),
     task("address", "Record it", "Save the BMC network settings to /root/bmc-net.txt.",
          after(has_text("/root/bmc-net.txt", r"IP Address\s+: 10\.64\.90\.11"), (r"ipmitool\s+lan\s+print", "ipmitool lan print")),
          ["ipmitool lan print > /root/bmc-net.txt"], ["Redirect the output to a file."]),
     task("archive", "Archive the event log", "Save the event list to /root/sel.txt.",
          after(has_text("/root/sel.txt", r"System Boot"), (r"ipmitool\s+sel\s+(?:list|elist)", "ipmitool sel list")),
          ["ipmitool sel list > /root/sel.txt", "cat /root/sel.txt"], ["ipmitool sel list"]),
     task("clear", "Start a fresh log", "Clear the BMC event log.", _sel_cleared, ["ipmitool sel clear"], ["ipmitool sel clear"]),
     see("after", "See the new log", "List the events again.", ["ipmitool sel list"], how="Only the entry that records the clearing.")),
    ("Why save the log before clearing it?",
     ["Clearing is slow", "The entries cannot be recovered afterwards", "The BMC needs a file", "To free disk space on the host"], 1,
     "A cleared log is gone."),
    sim_type="baremetal", minutes=15)


_CABLES = ("server,nic,planned,actual\nweb01,eth0,sw-a:1,sw-a:1\nweb01,eth1,sw-b:1,sw-b:1\nweb02,eth0,sw-a:2,sw-a:2\n"
           "web02,eth1,sw-b:2,sw-a:9\ndb01,eth0,sw-a:3,sw-b:3\ndb01,eth1,sw-b:3,sw-a:3\ndb02,eth0,sw-a:4,sw-a:4\ndb02,eth1,sw-b:4,sw-b:4\n")

DC_INT_CABLING = lesson(
    "datacenter-cabling-audit", "Datacenter", "intermediate", "Audit the cabling against the plan",
    "Compare where each network port should be plugged with where it is, and find servers that lost switch redundancy.",
    "Two network cables only protect a server if they go to two different switches.",
    "Two spare keys kept on the same ring.",
    "Miscabling stays invisible until a switch is rebooted and a redundant server drops off the network.",
    ["patch plan | where each cable should go", "LLDP | how a port learns which switch it is connected to",
     "redundancy | a second path that still works", "single point of failure | one part whose loss stops the service"],
    "flowchart LR\n  s[\"server\"] -->|eth0| a[\"switch A\"]\n  s -->|eth1| b[\"switch B\"]",
    ["plan | the intended wiring | nothing to check against", "LLDP | the actual wiring | cables traced by hand",
     "comparison | finds differences | surprises during maintenance"],
    ["Wrong port | cable moved | recable or update the plan", "Both NICs on one switch | redundancy lost | move one cable",
     "Swapped pair | naming no longer matches | recable in a window"],
    "Recable one link at a time so the server always keeps a path. " + _DC_NOTE,
    (see("lldp", "Ask a port who it is connected to", "Run the LLDP client on this machine.", ["lldpctl eth0"]),
     see("plan", "Read the audit sheet", "Planned and actual ports.", ["cat /srv/dc/cabling.csv"]),
     task("wrong", "List the wrong cables", "Write server and NIC of every mismatch to /root/wrong.txt.",
          after(has_text("/root/wrong.txt", r"^web02 eth1$", r"^db01 eth0$", r"^db01 eth1$"), _ran_on("cabling.csv")),
          ["awk -F, 'NR>1 && $3!=$4 {print $1, $2}' /srv/dc/cabling.csv > /root/wrong.txt", "cat /root/wrong.txt"],
          ["Print the rows where column 3 differs from column 4."]),
     task("single", "Find lost redundancy", "Write each server whose two NICs share one switch, as \"server switch\", to /root/single.txt.",
          after(has_text("/root/single.txt", r"\Aweb02 sw-a\s*\Z"), _ran_on("cabling.csv")),
          ["awk -F, 'NR>1 {split($4,p,\":\"); c[$1\" \"p[1]]++} END {for (k in c) if (c[k]>1) print k}' /srv/dc/cabling.csv > /root/single.txt",
           "cat /root/single.txt"],
          ["Count rows by server and the switch part of the actual port.", "split($4,p,\":\") puts the switch name in p[1]."]),
     see("count", "Size the work", "How many cables are wrong?", ["wc -l /root/wrong.txt"], how="Three.")),
    ("db01 has its two cables swapped between the switches. Is it still redundant?",
     ["No", "Yes, it still reaches two switches, but the records are wrong", "It has no network", "Only at night"], 1,
     "Redundancy needs two switches; the plan still needs correcting."),
    setup=files({"/srv/dc/cabling.csv": _CABLES}), minutes=20)


_SPACE = "rack,free_u,free_watts,free_ports\nr01,2,3000,8\nr02,6,1200,12\nr03,4,2500,6\nr04,5,3600,1\nr05,8,4200,10\n"

DC_INT_PLACE = lesson(
    "datacenter-place-a-new-server", "Datacenter", "intermediate", "Choose a rack for new hardware",
    "A 3U server drawing 1800 W and needing two network ports has arrived. Find where it fits and what heat it adds.",
    "A rack must have room, power and network ports at the same time.",
    "A parking space must be long enough, wide enough and not reserved.",
    "Checking only free units leads to racks that cannot power or connect what is in them.",
    ["free U | unused height", "power headroom | watts still available", "switch ports | network sockets left",
     "BTU per hour | a unit of heat; 1 W is about 3.412 BTU/h"],
    "flowchart LR\n  req[\"3U, 1800 W, 2 ports\"] --> f[\"filter racks\"] --> pick[\"most headroom\"] --> heat[\"cooling check\"]",
    ["space | physical fit | it cannot be mounted", "power | electrical fit | a breaker trips", "cooling | removes the heat | throttling and alarms"],
    ["Fits in space only | power full | choose another rack", "No ports | switch full | add a switch or move",
     "Hot after install | airflow | check blanking panels"],
    "Reserve the space and power in the records before the hardware is moved. " + _DC_NOTE,
    (see("read", "Read the capacity sheet", "Free units, watts and ports.", ["cat /srv/dc/space.csv"]),
     task("fits", "Which racks fit?", "Write every rack with 3U, 1800 W and 2 ports free to /root/fits.txt.",
          after(has_text("/root/fits.txt", r"\Ar03\s+r05\s*\Z"), _ran_on("space.csv")),
          ["awk -F, 'NR>1 && $2>=3 && $3>=1800 && $4>=2 {print $1}' /srv/dc/space.csv > /root/fits.txt", "cat /root/fits.txt"],
          ["All three conditions must be true."]),
     task("choose", "Choose one", "Of those, write the rack with the most spare power to /root/chosen.txt.",
          after(has_text("/root/chosen.txt", r"\Ar05\s*\Z"), _ran_on("space.csv")),
          ["awk -F, 'BEGIN {best=0} NR>1 && $2>=3 && $3>=1800 && $4>=2 && $3+0>best {best=$3+0; r=$1} END {print r}' "
           "/srv/dc/space.csv > /root/chosen.txt", "cat /root/chosen.txt"], ["Keep the largest watts seen so far."]),
     task("heat", "Work out the heat", "Write the BTU per hour of 1800 W to /root/btu.txt.",
          after(has_text("/root/btu.txt", r"^6141\.6"), (r"awk\b.*3\.412", "awk with the factor 3.412")),
          ["awk 'BEGIN {print 1800*3.412}' > /root/btu.txt", "cat /root/btu.txt"], ["Multiply the watts by 3.412."]),
     see("verify", "Put it together", "Read your results.", ["cat /root/chosen.txt /root/btu.txt"])),
    ("r02 has the most free units after r05. Why was it rejected?",
     ["Too few ports", "Only 1200 W of power remained", "It is too hot", "It is reserved"], 1, "Space alone is not enough."),
    setup=files({"/srv/dc/space.csv": _SPACE}), minutes=20)


_INLET = ("time,rack,inlet_c\n10:00,r01,22\n10:00,r02,23\n10:00,r03,22\n10:15,r01,23\n10:15,r02,28.5\n10:15,r03,24\n"
          "10:30,r01,24\n10:30,r02,31\n10:30,r03,27.5\n10:45,r01,23\n10:45,r02,29\n10:45,r03,28.5\n")

DC_ADV_TEMP = lesson(
    "datacenter-inlet-temperature-excursion", "Datacenter", "advanced", "Analyse an inlet temperature excursion",
    "Find which racks went above 27 C at the server inlet, how high they got and where it started.",
    "Servers breathe in from the cold aisle. If that air is too warm, everything in the rack is at risk.",
    "A fever chart: when it started, how high it went and who had it.",
    "The first rack to warm up usually points at the cause; the peak says how urgent it is.",
    ["inlet temperature | the air a server takes in", "cold aisle | the supply side of the racks",
     "recommended limit | 27 C is the upper recommended inlet in ASHRAE guidance", "excursion | time spent outside the limit"],
    "flowchart LR\n  crac[\"cooling unit\"] --> cold[\"cold aisle\"] --> rack[\"server inlets\"] --> hot[\"hot aisle\"] --> crac",
    ["sensors | record inlet air | heat is noticed by failures", "time series | shows the order of events | cause and effect are confused",
     "limit | says when to act | alarms come too late"],
    ["One rack hot | blocked airflow or missing blanking panels | inspect the rack", "A row hot | a cooling unit | check it",
     "Hot and then fine | a door left open | find out when"],
    "Keep the raw readings with the incident record. " + _DC_NOTE,
    (see("read", "Read the readings", "One line per rack per quarter hour.", ["cat /srv/dc/inlet.csv"]),
     see("local", "Compare this machine", "Read the local sensors.", ["ipmitool sensor"], how="Inlet Temp of the server you are on."),
     task("over", "List the excursions", "Write time, rack and temperature of every reading above 27 to /root/over.txt.",
          after(has_text("/root/over.txt", r"^10:15 r02 28\.5$", r"^10:30 r02 31$", r"^10:30 r03 27\.5$", r"^10:45 r02 29$",
                         r"^10:45 r03 28\.5$"), _ran_on("inlet.csv")),
          ["awk -F, 'NR>1 && $3>27 {print $1, $2, $3}' /srv/dc/inlet.csv > /root/over.txt", "cat /root/over.txt"],
          ["Print the three columns where the third is above 27."]),
     task("peak", "Find each rack's peak", "Write each rack and its highest reading, sorted by rack, to /root/peak.txt.",
          after(has_text("/root/peak.txt", r"\Ar01 24\s+r02 31\s+r03 28\.5\s*\Z"), _ran_on("inlet.csv")),
          ["awk -F, 'NR>1 && $3+0>m[$2]+0 {m[$2]=$3} END {for (r in m) print r, m[r]}' /srv/dc/inlet.csv | sort > /root/peak.txt",
           "cat /root/peak.txt"], ["Keep the largest value per rack in an array, print it at the end, then sort."]),
     task("first", "Where did it start?", "Write the first reading above 27 (time and rack) to /root/first.txt.",
          after(has_text("/root/first.txt", r"\A10:15 r02\s*\Z"), _ran_on("inlet.csv")),
          ["awk -F, 'NR>1 && $3>27 {print $1, $2; exit}' /srv/dc/inlet.csv > /root/first.txt", "cat /root/first.txt"],
          ["The file is in time order; stop at the first match."])),
    ("r02 warmed first and r03 followed. What is a sensible first check?",
     ["Replace r03's disks", "Airflow and cooling around r02", "Reboot r01", "Raise the limit"], 1, "Start where it started."),
    setup=files({"/srv/dc/inlet.csv": _INLET}), sim_type="baremetal", minutes=25)


_UPS = "ups,battery_wh,load_w\nups-a,2400,9000\nups-b,1200,8000\nups-c,3000,12000\n"
_UPS_LOADS = ("ups,server,watts,priority\nups-a,web01,900,high\nups-b,db01,2000,high\nups-b,web02,3300,high\n"
              "ups-b,batch01,1500,low\nups-b,batch02,1200,low\nups-c,build01,2000,low\n")

DC_ADV_UPS = lesson(
    "datacenter-ups-runtime", "Datacenter", "advanced", "Will the batteries last until the generator takes over?",
    "Calculate each UPS's runtime, find the one that falls short of ten minutes and plan what to shed.",
    "A UPS is a battery that carries the load until other power arrives. Less load means more minutes.",
    "A torch: the brighter it is, the sooner it dies.",
    "Loads grow over the years while batteries age, and nobody notices until a power cut.",
    ["UPS | uninterruptible power supply", "runtime | minutes the battery can carry the load", "efficiency | the share of stored energy delivered, here 0.9",
     "load shedding | switching off less important load"],
    "flowchart LR\n  mains --> ups[\"UPS battery\"] --> it[\"servers\"]\n  gen[\"generator\"] -.->|after 10 minutes| ups",
    ["battery capacity | stored energy | no bridge at all", "load | how fast it drains | runtime shrinks unnoticed",
     "priority list | what may be switched off | everything goes down together"],
    ["Runtime below target | load grew | move or shed load", "Much less than calculated | old battery | test and replace",
     "Wrong servers shed | stale priorities | review them"],
    "Real runtime curves are not linear: confirm with the vendor's chart and a test. " + _DC_NOTE,
    (see("read", "Read the UPS sheet", "Battery and load per UPS.", ["cat /srv/dc/ups.csv"]),
     task("runtime", "Calculate runtime", "Write each UPS and its whole minutes (Wh x 0.9 x 60 / W) to /root/runtime.txt.",
          after(has_text("/root/runtime.txt", r"^ups-a 14$", r"^ups-b 8$", r"^ups-c 13$"), _ran_on("ups.csv")),
          ["awk -F, 'NR>1 {print $1, int($2*0.9*60/$3)}' /srv/dc/ups.csv > /root/runtime.txt", "cat /root/runtime.txt"],
          ["int() drops the fraction."]),
     task("shed", "Find the sheddable load", "For the short UPS, write the total low-priority watts to /root/shed.txt.",
          after(has_text("/root/shed.txt", r"\A2700\s*\Z"), _ran_on("loads.csv")),
          ["awk -F, '$1==\"ups-b\" && $4==\"low\" {s+=$3} END {print s}' /srv/dc/loads.csv > /root/shed.txt", "cat /root/shed.txt"],
          ["ups-b is under ten minutes.", "Add column 3 where the priority is low."]),
     task("again", "Check the plan works", "Write ups-b's runtime after shedding that load to /root/after.txt.",
          after(has_text("/root/after.txt", r"\A12\s*\Z"), _ran_on("loads.csv"), (r"awk\b.*8000\s*-\s*2700", "the runtime sum with the reduced load")),
          ["awk 'BEGIN {print int(1200*0.9*60/(8000-2700))}' > /root/after.txt", "cat /root/after.txt"],
          ["The load becomes 8000 - 2700."]),
     see("verify", "Verify", "Read the three results.", ["cat /root/runtime.txt /root/shed.txt /root/after.txt"])),
    ("The load on a UPS is halved. What happens to the runtime, roughly?",
     ["It halves", "It stays the same", "It at least doubles", "It drops to zero"], 2, "Less draw means the same energy lasts longer."),
    setup=files({"/srv/dc/ups.csv": _UPS, "/srv/dc/loads.csv": _UPS_LOADS}), minutes=25)


_RACKED = ("server,rack,psus,cluster\napp01,r02,2,web\napp02,r02,1,web\napp03,r03,2,web\ndb01,r02,2,db\ndb02,r03,2,db\n"
           "db03,r04,2,db\netcd1,r02,2,etcd\netcd2,r02,2,etcd\netcd3,r03,2,etcd\n")

DC_PROD_WINDOW = lesson(
    "datacenter-rack-maintenance-precheck", "Datacenter", "production", "Pre-check a rack maintenance window",
    "Before electrical work on rack r02, find what goes dark and which clusters would lose their majority, then decide.",
    "Know what stops if the rack loses power, before anyone touches it.",
    "Before closing a road, check who has no other way home.",
    "Maintenance outages usually come from dependencies nobody listed.",
    ["single PSU | one power supply, so one feed", "quorum | the majority a cluster needs to keep working",
     "worst case | the whole rack goes dark", "go/no-go | the recorded decision to proceed or not"],
    "flowchart TB\n  r2[\"rack r02\"] --> a[\"app01 app02\"]\n  r2 --> d[\"db01\"]\n  r2 --> e[\"etcd1 etcd2\"]",
    ["inventory | what is in the rack | surprises on the day", "PSU count | who survives one feed | a single-cord server drops",
     "cluster placement | who survives the rack | a whole service stops"],
    ["Single PSU | will lose power | move it or plan its downtime", "Majority in one rack | cluster stops | move a member first",
     "Unlisted server | stale records | verify on site"],
    "The decision and its reasons belong in the change record. " + _DC_NOTE,
    (see("read", "Read the inventory", "Servers, racks, supplies and clusters.", ["cat /srv/dc/servers.csv"]),
     task("single", "Find single-supply servers", "Write the servers in r02 with one PSU to /root/single.txt.",
          after(has_text("/root/single.txt", r"\Aapp02\s*\Z"), _ran_on("servers.csv")),
          ["awk -F, '$2==\"r02\" && $3<2 {print $1}' /srv/dc/servers.csv > /root/single.txt", "cat /root/single.txt"],
          ["Rack r02 and fewer than two supplies."]),
     task("quorum", "Find clusters at risk", "Write every cluster with more than half its members in r02 to /root/quorum.txt.",
          after(both(has_text("/root/quorum.txt", r"^web$", r"^etcd$"),
                     where_file("/root/quorum.txt", lambda text: sorted(text.split()) == ["etcd", "web"])), _ran_on("servers.csv")),
          ["awk -F, 'NR>1 {t[$4]++; if ($2==\"r02\") h[$4]++} END {for (c in t) if (h[c]*2>t[c]) print c}' "
           "/srv/dc/servers.csv > /root/quorum.txt", "cat /root/quorum.txt"],
          ["Count members per cluster, and members in r02.", "Print the cluster when twice the r02 count exceeds the total."]),
     task("decide", "Decide", "Write decision=go or decision=no-go to /root/change.txt.",
          after(has_text("/root/change.txt", r"^decision=no-go$"), _ran_on("servers.csv"), (r"cat\b.*quorum\.txt", "cat on your quorum list")),
          ["echo decision=no-go > /root/change.txt"], ["Two clusters would stop if the rack went dark."]),
     see("verify", "Verify", "Read the record.", ["cat /root/single.txt /root/quorum.txt /root/change.txt"])),
    ("Which change makes etcd safe for this window?",
     ["Add RAM", "Move one of etcd1 or etcd2 to another rack first", "Restart etcd3", "Nothing can"], 1,
     "With one member in r02, two of three stay up."),
    setup=files({"/srv/dc/servers.csv": _RACKED}), minutes=25)


_BMS = "2026-03-14T02:04:00 BMS CRAC-2 compressor fault\n2026-03-14T02:19:00 BMS cold aisle B above 27C\n"
_PDU = "2026-03-14T02:25:00 PDU r04 fan load rising\n2026-03-14T02:52:00 PDU r04 outlet 7 powered off\n"
_SRV = ("2026-03-14T02:31:00 gpu04 THERMAL throttling\n2026-03-14T02:40:00 gpu05 THERMAL throttling\n"
        "2026-03-14T02:51:00 gpu04 THERMAL shutdown\n")

DC_PROD_TIMELINE = lesson(
    "datacenter-incident-timeline", "Datacenter", "production", "Build an incident timeline from three logs",
    "Merge building, power and server logs into one timeline, find what happened first and record the cause.",
    "Three witnesses, one story: put everything in time order.",
    "Piecing together a journey from a bus ticket, a receipt and a photo.",
    "Teams that read only their own log blame the thing that failed last.",
    ["BMS | building management system: cooling and alarms", "timeline | events in time order", "root cause | what started the chain",
     "symptom | what followed from it"],
    "flowchart LR\n  crac[\"cooling fault\"] --> aisle[\"warm aisle\"] --> fans[\"fan load\"] --> throttle --> off[\"shutdown\"]",
    ["building log | the environment | heat looks like a server fault", "power log | what was drawn and cut | missing steps",
     "server log | the effect | no idea of the impact"],
    ["Clocks disagree | no time sync | fix NTP and note the offset", "Gap in the story | a log not collected | ask its owner",
     "Cause looks late | read the earliest entry | work forwards"],
    "Write what the evidence shows and mark guesses as guesses. " + _DC_NOTE,
    (see("read", "Read the three logs", "Building, power and servers.", ["cat /srv/dc/bms.log", "cat /srv/dc/pdu.log", "cat /srv/dc/servers.log"]),
     task("merge", "Merge them", "Write all three logs, in time order, to /root/timeline.txt.",
          after(has_text("/root/timeline.txt", r"\A2026-03-14T02:04:00 BMS CRAC-2 compressor fault\n2026-03-14T02:19:00",
                         r"02:52:00 PDU r04 outlet 7 powered off\s*\Z", r"gpu05 THERMAL"), (r"sort\b", "sort")),
          ["cat /srv/dc/bms.log /srv/dc/pdu.log /srv/dc/servers.log | sort > /root/timeline.txt", "cat /root/timeline.txt"],
          ["The timestamps are ISO 8601, so plain sort puts them in time order."]),
     task("servers", "Who was affected?", "Write the thermal lines of the timeline to /root/impact.txt.",
          after(has_text("/root/impact.txt", r"gpu04 THERMAL shutdown", r"gpu05 THERMAL"), (r"grep\b.*THERMAL", "grep THERMAL")),
          ["grep THERMAL /root/timeline.txt > /root/impact.txt", "cat /root/impact.txt"], ["grep THERMAL"]),
     task("cause", "Record the cause", "Write cause=cooling-unit, cause=power or cause=server to /root/cause.txt.",
          after(has_text("/root/cause.txt", r"^cause=cooling-unit$"), (r"cat\b.*timeline\.txt", "cat on the timeline")),
          ["echo cause=cooling-unit > /root/cause.txt"], ["Look at the first line of the timeline."]),
     see("verify", "Verify", "Read the record.", ["head -n 1 /root/timeline.txt", "cat /root/cause.txt"])),
    ("The PDU switched an outlet off at 02:52. Was that the cause?",
     ["Yes", "No, it came after the server had already shut down from heat", "It cannot be known", "Only if it was outlet 1"], 1,
     "An event after the failure cannot have caused it."),
    setup=files({"/srv/dc/bms.log": _BMS, "/srv/dc/pdu.log": _PDU, "/srv/dc/servers.log": _SRV}), minutes=25)


_DATACENTER = (DC_BEG_FIND, DC_BEG_BMC, DC_INT_CABLING, DC_INT_PLACE, DC_ADV_TEMP, DC_ADV_UPS, DC_PROD_WINDOW, DC_PROD_TIMELINE)


# =========================================================================== Bare metal
_BM_NOTE = "The server, its management controller and its provisioning service are simulated."


def _disks(*names: str):
    """A setup that fits these extra data disks to the server."""
    def setup(env) -> None:
        for name in names:
            env.state.add_block_device(f"/dev/{name}", "960G", "disk")
    return setup


def _tool(env, name: str) -> dict:
    from apps.labs.provisioner.simulation.lw_core import lx

    return lx(env.state).get("tech_cli", {}).get(name, {})


def _array(level: int, active: tuple, spares: tuple = ()):
    def check(env):
        array = _tool(env, "raid").get("md0", {})
        members = array.get("members", {})
        done = (array.get("level") == level and sorted(d for d, s in members.items() if s == "active") == sorted(active)
                and sorted(d for d, s in members.items() if s == "spare") == sorted(spares))
        return done, "/dev/md0 is not the array the task describes."
    return check


def _firmware_updated(env):
    return bool(_tool(env, "firmware").get("history")), "The system firmware has not been updated."


BM_BEG_HEALTH = lesson(
    "baremetal-first-health-check", "Bare metal", "beginner", "Give a physical server its first health check",
    "Ask the management controller for power and sensor state, check the system disk and write down what you found.",
    "Before putting work on a machine, make sure the hardware says it is well.",
    "Checking tyres and oil before a long drive.",
    "A fault found before deployment costs minutes; found afterwards it costs an outage.",
    ["chassis status | power and fault flags", "sensor | a temperature, fan or power reading",
     "SMART | a disk's report about its own health", "BMC | the management controller"],
    "flowchart LR\n  you --> bmc[\"BMC: power, sensors\"]\n  you --> disk[\"smartctl: disk\"] --> note[\"health notes\"]",
    ["power flags | electrical faults | a failing supply goes unnoticed", "sensors | heat and fans | throttling later",
     "SMART | disk health | data loss"],
    ["Power fault true | supply or board | stop and escalate", "Sensor not ok | cooling or part | read the event log",
     "SMART failed | the disk | replace before use"],
    "Record the readings so a later fault has something to be compared with. " + _BM_NOTE,
    (see("sensors", "Read the sensors", "Ask the BMC for its readings.", ["ipmitool sensor"], how="Every line should say ok."),
     task("chassis", "Record the chassis state", "Save the chassis status to /root/chassis.txt.",
          after(has_text("/root/chassis.txt", r"System Power\s+: on", r"Main Power Fault\s+: false"),
                (r"ipmitool\s+chassis\s+status", "ipmitool chassis status")),
          ["ipmitool chassis status > /root/chassis.txt", "cat /root/chassis.txt"], ["ipmitool chassis status > FILE"]),
     task("disk", "Check the system disk", "Save the SMART health of /dev/sda to /root/disk.txt.",
          after(has_text("/root/disk.txt", r"self-assessment test result: PASSED"), (r"smartctl\b.*sda", "smartctl on /dev/sda")),
          ["smartctl -H /dev/sda > /root/disk.txt", "cat /root/disk.txt"], ["smartctl -H DEVICE"]),
     see("memory", "Check memory and CPU", "Look at what the system sees.", ["free -h", "nproc"])),
    ("SMART reports PASSED. Does that prove the disk will not fail?",
     ["Yes", "No, it means no failure is predicted right now", "Only for SSDs", "Only after a reboot"], 1,
     "Disks can fail without warning; keep redundancy and backups."),
    sim_type="baremetal", minutes=15)


BM_BEG_PORTS = lesson(
    "baremetal-record-network-and-pci", "Bare metal", "beginner", "Record a server's cards and switch ports",
    "List the PCI devices, find which switch port the server is on and note its management controller's address.",
    "Write down what is plugged into the server and where its cables go.",
    "Labelling both ends of every cable.",
    "Network changes are made by switch port, so the server's record has to name it.",
    ["PCI | the bus that network and storage cards sit on", "LLDP | how a host learns its switch and port",
     "MAC address | the hardware address of a network port", "management network | the separate network for BMCs"],
    "flowchart LR\n  srv[\"server\"] -->|eth0| sw[\"leaf-sw-01 Ethernet1/7\"]\n  srv -->|BMC port| mgmt[\"management network\"]",
    ["PCI list | which cards exist | wrong driver or part ordered", "LLDP | where the cable goes | tracing by hand",
     "BMC address | remote control | nobody can reach it"],
    ["Card missing | not seated | check the slot", "No LLDP neighbour | switch has it off or link down | ethtool",
     "BMC unreachable | wrong address | lan print from the host"],
    "These three facts are what a network or datacenter team asks for first. " + _BM_NOTE,
    (see("link", "Check the link", "Speed and state of eth0.", ["ethtool eth0"]),
     task("pci", "List the cards", "Save the PCI device list to /root/pci.txt.",
          after(has_text("/root/pci.txt", r"Ethernet controller"), (r"lspci\b", "lspci")),
          ["lspci > /root/pci.txt", "cat /root/pci.txt"], ["lspci > FILE"]),
     task("port", "Find the switch port", "Save the LLDP neighbour of eth0 to /root/port.txt.",
          after(has_text("/root/port.txt", r"leaf-sw-01", r"Ethernet1/7"), (r"lldpctl\b", "lldpctl")),
          ["lldpctl eth0 > /root/port.txt", "cat /root/port.txt"], ["lldpctl INTERFACE > FILE"]),
     task("bmc", "Record the BMC", "Save the BMC network settings to /root/bmc.txt.",
          after(has_text("/root/bmc.txt", r"MAC Address\s+: a4:bb:6d:12:34:56"), (r"ipmitool\s+lan\s+print", "ipmitool lan print")),
          ["ipmitool lan print > /root/bmc.txt", "cat /root/bmc.txt"], ["ipmitool lan print > FILE"])),
    ("Why record the switch port as well as the server's address?",
     ["Ports are licensed", "Network work is done on the port, and a mistake hits whatever is plugged into it", "It speeds up the link",
      "The BMC needs it"], 1, "Changing the wrong port takes the wrong server off the network."),
    sim_type="baremetal", minutes=15)


BM_INT_FIRMWARE = lesson(
    "baremetal-firmware-update", "Bare metal", "intermediate", "Update system firmware with a record",
    "Note the current version, check what is available, apply the update and record the result.",
    "Firmware is the software inside the hardware. Updating it fixes faults, and needs care.",
    "Updating a car's engine computer at the garage: note the old version, apply, confirm.",
    "Old firmware causes crashes that look like operating system bugs.",
    ["firmware | code stored in a device", "LVFS | the service fwupd gets updates from", "urgency | how soon the vendor advises it",
     "reboot | when new system firmware takes effect"],
    "flowchart LR\n  a[\"current version\"] --> b[\"check for updates\"] --> c[\"apply\"] --> d[\"record\"] --> e[\"reboot in the window\"]",
    ["device list | what can be updated | parts are missed", "metadata | what is available | you believe you are current",
     "history | what was done | no proof for the audit"],
    ["No updates | metadata stale | fwupdmgr refresh", "Prompt cannot be answered | non-interactive shell | use -y after reading",
     "Still old version | not rebooted | reboot in the window"],
    "Drain workloads first and keep power stable: an interrupted flash can leave a machine unbootable. " + _BM_NOTE,
    (task("before", "Record the starting point", "Save the device list to /root/firmware-before.txt.",
          after(has_text("/root/firmware-before.txt", r"Current version:\s+2\.14\.1"), (r"fwupdmgr\s+get-devices", "fwupdmgr get-devices")),
          ["fwupdmgr get-devices > /root/firmware-before.txt", "cat /root/firmware-before.txt"], ["fwupdmgr get-devices > FILE"]),
     see("check", "See what is offered", "Refresh the metadata and list updates.", ["fwupdmgr refresh", "fwupdmgr get-updates"],
         how="System Firmware 2.19.0, urgency High."),
     task("apply", "Apply the update", "Update the system firmware.", _firmware_updated, ["fwupdmgr update -y"],
          ["The terminal cannot answer a prompt: add -y."]),
     task("after", "Record the result", "Save the update history to /root/firmware-after.txt.",
          after(has_text("/root/firmware-after.txt", r"2\.19\.0 \(success\)"), (r"fwupdmgr\s+get-history", "fwupdmgr get-history")),
          ["fwupdmgr get-history > /root/firmware-after.txt", "cat /root/firmware-after.txt"], ["fwupdmgr get-history > FILE"]),
     see("again", "Confirm nothing is pending", "Ask for updates again.", ["fwupdmgr get-updates"], how="No updates available.",
         ok_codes=(2,))),
    ("The tool says a reboot is required. What is true until then?",
     ["The new firmware is already running", "The old firmware is still running", "The server has no firmware", "The update was lost"], 1,
     "System firmware is loaded at start."),
    sim_type="baremetal")


BM_INT_MIRROR = lesson(
    "baremetal-mirror-data-disks", "Bare metal", "intermediate", "Mirror two new data disks",
    "Check two new disks, join them into a software mirror and record the array so it comes back after a restart.",
    "A mirror writes everything to two disks, so one can die without losing data.",
    "Keeping a second copy of a document as you write it.",
    "Physical disks fail. On a server without a RAID card, the operating system has to provide the redundancy.",
    ["RAID 1 | a mirror", "md device | the array the system uses, such as /dev/md0", "member | a disk in the array",
     "mdadm.conf | the record used to assemble arrays"],
    "flowchart TB\n  md[\"/dev/md0\"] --> a[\"/dev/sdb\"]\n  md --> b[\"/dev/sdc\"]",
    ["mdadm | builds and watches arrays | no redundancy", "/proc/mdstat | live state | a failed member goes unnoticed",
     "mdadm.conf | records the array | it may assemble under another name"],
    ["Device busy | already in an array or mounted | check mdstat", "[U_] in mdstat | a member is missing | mdadm --detail",
     "Array renamed after reboot | not recorded | write mdadm.conf"],
    "Creating an array destroys what is on the disks: check the device names twice. A mirror is not a backup. " + _BM_NOTE,
    (see("disks", "Find the new disks", "List block devices.", ["lsblk"], how="sdb and sdc are empty."),
     see("health", "Check them first", "SMART health of both.", ["smartctl -H /dev/sdb", "smartctl -H /dev/sdc"]),
     task("create", "Build the mirror", "Create /dev/md0 as RAID 1 from /dev/sdb and /dev/sdc.", _array(1, ("sdb", "sdc")),
          ["mdadm --create /dev/md0 --level=1 --raid-devices=2 /dev/sdb /dev/sdc"],
          ["mdadm --create /dev/md0 --level=1 --raid-devices=2 DISK DISK"]),
     see("state", "Read its state", "Live view and detail.", ["cat /proc/mdstat", "mdadm --detail /dev/md0"], how="[UU] and State clean."),
     task("record", "Record the array", "Write the array definition to /etc/mdadm.conf.",
          after(has_text("/etc/mdadm.conf", r"^ARRAY /dev/md0 "), (r"mdadm\s+--detail\s+--scan", "mdadm --detail --scan")),
          ["mdadm --detail --scan > /etc/mdadm.conf", "cat /etc/mdadm.conf"], ["mdadm --detail --scan prints the line to keep."])),
    ("Why is a mirror not a backup?",
     ["It is slow", "A deleted or corrupted file is deleted or corrupted on both disks", "It uses one disk", "It needs a card"], 1,
     "A mirror protects against a disk failing, not against mistakes."),
    setup=_disks("sdb", "sdc"), sim_type="baremetal")


BM_ADV_ARRAY = lesson(
    "baremetal-striped-mirror-with-spare", "Bare metal", "advanced", "Build a RAID 10 set with a hot spare",
    "Build a four-disk striped mirror with a fifth disk standing by, then verify and record it.",
    "Stripes of mirrors give speed and redundancy; a spare starts rebuilding without waiting for anyone.",
    "Two pairs of twins, with a substitute on the bench.",
    "Databases on local disks need both throughput and a short exposure after a failure.",
    ["RAID 10 | mirrored pairs, striped", "hot spare | an idle disk that joins automatically", "usable capacity | half of the active disks",
     "rebuild window | time without full redundancy"],
    "flowchart TB\n  md[\"/dev/md0 RAID 10\"] --> m1[\"sdb + sdc\"]\n  md --> m2[\"sdd + sde\"]\n  md -.-> s[\"sdf spare\"]",
    ["mirrors | survive a disk | data loss on one failure", "stripe | spreads the load | one pair does all the work",
     "spare | shortens the exposure | a weekend spent degraded"],
    ["Not enough devices | counts do not add up | raid-devices plus spare-devices", "Both disks of a pair fail | data lost | backups",
     "Spare already used | replace the dead disk | add the new one as spare"],
    "Size the set from usable capacity, not the sum of the disks, and monitor it. " + _BM_NOTE,
    (see("disks", "Find the disks", "Five empty disks should be there.", ["lsblk"], how="sdb to sdf."),
     task("create", "Build the set", "Create /dev/md0: RAID 10 over sdb, sdc, sdd, sde with sdf as spare.",
          _array(10, ("sdb", "sdc", "sdd", "sde"), ("sdf",)),
          ["mdadm --create /dev/md0 --level=10 --raid-devices=4 --spare-devices=1 /dev/sdb /dev/sdc /dev/sdd /dev/sde /dev/sdf"],
          ["--raid-devices counts the active disks and --spare-devices the spare; list all five."]),
     task("verify", "Save the proof", "Write the array detail to /root/array.txt.",
          after(has_text("/root/array.txt", r"Raid Level : raid10", r"spare\s+/dev/sdf"), (r"mdadm\s+--detail\s+/dev/md0", "mdadm --detail /dev/md0")),
          ["mdadm --detail /dev/md0 > /root/array.txt", "cat /root/array.txt"], ["mdadm --detail DEVICE > FILE"]),
     task("record", "Record the array", "Write the array definition to /etc/mdadm.conf.",
          after(has_text("/etc/mdadm.conf", r"^ARRAY /dev/md0 "), (r"mdadm\s+--detail\s+--scan", "mdadm --detail --scan")),
          ["mdadm --detail --scan > /etc/mdadm.conf", "cat /etc/mdadm.conf"], ["mdadm --detail --scan"]),
     see("live", "Read the live state", "Look at mdstat.", ["cat /proc/mdstat"], how="Four members up and one marked (S).")),
    ("Five 960 GB disks: four in RAID 10 and one spare. Roughly how much is usable?",
     ["4.8 TB", "3.8 TB", "1.9 TB", "960 GB"], 2, "Half of the four active disks."),
    setup=_disks("sdb", "sdc", "sdd", "sde", "sdf"), sim_type="baremetal", minutes=25)


_BUNDLE = "/root/bundle.txt"

BM_ADV_BUNDLE = lesson(
    "baremetal-vendor-support-bundle", "Bare metal", "advanced", "Collect evidence for a hardware vendor",
    "Gather identity, events, sensors, storage and firmware into one file before opening a support case.",
    "A vendor will ask the same questions every time. Answer them all in one attachment.",
    "Taking photos, the receipt and the model number to a warranty desk.",
    "A complete first report saves days of back and forth.",
    ["support bundle | the evidence collected for a case", "baseboard | the main circuit board", "SEL | hardware event log",
     "append (>>) | add to a file without replacing it"],
    "flowchart LR\n  id[\"identity\"] --> f[\"bundle.txt\"]\n  ev[\"events and sensors\"] --> f\n  st[\"storage\"] --> f\n  fw[\"firmware\"] --> f",
    ["identity | ties the case to a warranty | the case cannot be opened", "events | when it happened | guesswork",
     "firmware | known issues depend on it | asked to update and call back"],
    ["File shrank | > used instead of >> | append", "Missing section | command not run | run it again",
     "Private data in the bundle | review before sending | remove it"],
    "Read a bundle before sending it outside the company. " + _BM_NOTE,
    (task("identity", "Identity", "Start /root/bundle.txt with the FRU data, then append the baseboard information.",
          after(has_text(_BUNDLE, r"Board Serial", r"Base Board Information"), (r"ipmitool\s+fru", "ipmitool fru"),
                (r"dmidecode\b", "dmidecode")),
          [f"ipmitool fru > {_BUNDLE}", f"dmidecode -t baseboard >> {_BUNDLE}"], ["> starts the file, >> adds to it."]),
     task("events", "Events and sensors", "Append the event list and the sensor readings.",
          after(has_text(_BUNDLE, r"Board Serial", r"System Boot", r"Inlet Temp"), (r"ipmitool\s+sel\s+(?:list|elist)", "ipmitool sel list"),
                (r"ipmitool\s+sensor", "ipmitool sensor")),
          [f"ipmitool sel list >> {_BUNDLE}", f"ipmitool sensor >> {_BUNDLE}"], ["Use >> for both."]),
     task("storage", "Storage", "Append the block device list and the full SMART report of /dev/sda.",
          after(has_text(_BUNDLE, r"Board Serial", r"\bsda\b", r"self-assessment test result"), (r"lsblk\b", "lsblk"),
                (r"smartctl\b.*sda", "smartctl on /dev/sda")),
          [f"lsblk >> {_BUNDLE}", f"smartctl -a /dev/sda >> {_BUNDLE}"], ["lsblk, then smartctl -a."]),
     task("firmware", "Firmware", "Append the firmware device list.",
          after(has_text(_BUNDLE, r"Board Serial", r"System Firmware"), (r"fwupdmgr\s+get-devices", "fwupdmgr get-devices")),
          [f"fwupdmgr get-devices >> {_BUNDLE}"], ["fwupdmgr get-devices >> FILE"]),
     see("review", "Review before sending", "Read the whole file.", [f"cat {_BUNDLE}"])),
    ("Why include the firmware version in a hardware case?",
     ["It is required by law", "Many faults are fixed in a later firmware, so the vendor must know yours", "It names the owner", "It sets the SLA"], 1,
     "Known issues are tied to versions."),
    sim_type="baremetal", minutes=25)


def _machine(name: str, status: str):
    def check(env):
        row = next((m for m in getattr(env.engine, "_maas_machines", []) if m["name"] == name), {})
        return row.get("status") == status, f"{name} is not {status}."
    return check


BM_PROD_RECYCLE = lesson(
    "baremetal-maas-recycle-node", "Bare metal", "production", "Take a node back into the pool",
    "A project has finished with a deployed node. Release it, test it again and record that it is ready for the next user.",
    "A returned machine is wiped of its role and checked before anyone else gets it.",
    "A hire car is returned, inspected and only then rented again.",
    "Handing on an untested machine passes the last user's faults and settings to the next.",
    ["release | give a deployed machine back to the pool", "commissioning | hardware inventory and tests",
     "Ready | tested and available", "boot resources | the operating system images MAAS can install"],
    "stateDiagram-v2\n  Deployed --> Ready: release\n  Ready --> Commissioning: commission\n  Commissioning --> Ready: tests pass",
    ["release | ends the deployment | capacity stays locked up", "commissioning | proves the hardware | faults reach the next user",
     "record | says who may take it | two teams claim it"],
    ["Release refused | not Deployed | read its state", "Commissioning fails | hardware or BMC | quarantine and repair",
     "Data still on disk | no erase step | enable disk erasing on release"],
    "In a real MAAS, choose a disk erase option on release when the node held sensitive data. " + _BM_NOTE,
    (see("fleet", "Read the fleet", "Machines and images.", ["maas admin machines read", "maas admin boot-resources read"],
         how="gpu-node-02 is Deployed."),
     task("release", "Release the node", "Release gpu-node-02.", _machine("gpu-node-02", "Ready"),
          ["maas admin machine release gpu-node-02"], ["maas admin machine release NAME"]),
     task("test", "Commission it again", "Run commissioning on gpu-node-02 before it is reused.",
          after(_machine("gpu-node-02", "Ready"), (r"maas\s+admin\s+machine\s+commission\s+gpu-node-02", "commissioning of gpu-node-02")),
          ["maas admin machine commission gpu-node-02"], ["maas admin machine commission NAME"]),
     task("record", "Record the state", "Save gpu-node-02's record to /root/node.txt.",
          after(has_text("/root/node.txt", r"hostname: gpu-node-02", r"status_name: Ready"),
                (r"maas\s+admin\s+machine\s+read\s+gpu-node-02", "maas admin machine read gpu-node-02")),
          ["maas admin machine read gpu-node-02 > /root/node.txt", "cat /root/node.txt"], ["maas admin machine read NAME > FILE"])),
    ("Why commission a machine that was working yesterday?",
     ["MAAS charges for it", "To catch faults and changes made during the last use before someone relies on it",
      "To keep the old data", "To change its name"], 1, "Test on the way back in."),
    sim_type="baremetal")


def _left_on_pxe(env) -> None:
    env.state.bmc_boot_device = "pxe"


def _boots_disk(env):
    return getattr(env.state, "bmc_boot_device", "") == "disk", "The next boot is still not set to the disk."


_HANDOVER = "/root/handover.txt"

BM_PROD_HANDOVER = lesson(
    "baremetal-handover-acceptance", "Bare metal", "production", "Accept a server before handing it to a team",
    "Find what the build left unfinished, put it right and write the handover record.",
    "A server is finished when it boots what it should, runs current firmware and has a record.",
    "A snag list before the keys of a new house are handed over.",
    "A machine left set to network boot can reinstall itself on the next restart and wipe the team's work.",
    ["boot override | what the BMC tells the firmware to start next", "PXE | network boot, used for installation",
     "acceptance | the checks a server must pass", "handover record | evidence given to the new owner"],
    "flowchart LR\n  build[\"installed\"] --> boot[\"boot from disk\"] --> fw[\"firmware current\"] --> rec[\"record\"] --> team",
    ["boot setting | protects the installed system | accidental reinstall", "firmware | known fixes | early failures",
     "record | the baseline | nobody knows what was accepted"],
    ["Still set to PXE | installer left it | set bootdev disk", "Old firmware | not part of the build | update",
     "Record incomplete | step skipped | append it"],
    "Keep the record with the asset entry; it is the baseline for later faults. " + _BM_NOTE,
    (see("find", "Find the snags", "Check the boot setting and pending updates.",
         ["ipmitool chassis bootparam get 5", "fwupdmgr get-updates"], how="Force PXE, and an update is waiting."),
     task("boot", "Boot from disk", "Set the boot device to disk.", _boots_disk, ["ipmitool chassis bootdev disk"],
          ["ipmitool chassis bootdev disk"]),
     task("firmware", "Bring firmware up to date", "Apply the waiting update.", _firmware_updated, ["fwupdmgr update -y"],
          ["fwupdmgr update -y"]),
     task("record", "Write the handover record", "Put the FRU data, firmware history and boot setting in /root/handover.txt.",
          after(has_text(_HANDOVER, r"Board Serial", r"2\.19\.0 \(success\)", r"default Hard-Drive"), (r"ipmitool\s+fru", "ipmitool fru"),
                (r"fwupdmgr\s+get-history", "fwupdmgr get-history"), (r"ipmitool\s+chassis\s+bootparam", "ipmitool chassis bootparam get 5")),
          [f"ipmitool fru > {_HANDOVER}", f"fwupdmgr get-history >> {_HANDOVER}", f"ipmitool chassis bootparam get 5 >> {_HANDOVER}"],
          ["Start the file with >, then append with >>."]),
     see("verify", "Read it through", "Show the record.", [f"cat {_HANDOVER}"])),
    ("What could happen if the server stayed set to network boot?",
     ["Nothing", "A restart could start the installer and overwrite the system", "It would run faster", "The BMC would stop"], 1,
     "PXE leads to the provisioning service."),
    setup=_left_on_pxe, sim_type="baremetal", minutes=25)


_BAREMETAL = (BM_BEG_HEALTH, BM_BEG_PORTS, BM_INT_FIRMWARE, BM_INT_MIRROR, BM_ADV_ARRAY, BM_ADV_BUNDLE, BM_PROD_RECYCLE,
              BM_PROD_HANDOVER)


# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Windows", "VMware", "OpenStack", "Datacenter", "Bare metal")
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = (
    ("datacenter-find-the-server", "locate", ["echo CN7293672A008A,build-03,r07,18,platform > /root/asset.txt"]),
    ("datacenter-find-the-server", "free", ["echo U13,empty > /root/free.txt", "echo U14,empty >> /root/free.txt",
                                            "echo U16,empty >> /root/free.txt", "echo U19,empty >> /root/free.txt"]),
    ("datacenter-bmc-event-log", "address", ["echo 'IP Address : 10.64.90.11' > /root/bmc-net.txt"]),
    ("datacenter-bmc-event-log", "archive", ["echo System Boot > /root/sel.txt"]),
    ("datacenter-cabling-audit", "single", ["echo web02 sw-a > /root/single.txt"]),
    ("datacenter-place-a-new-server", "choose", ["echo r05 > /root/chosen.txt"]),
    ("datacenter-place-a-new-server", "heat", ["echo 6141.6 > /root/btu.txt"]),
    ("datacenter-inlet-temperature-excursion", "first", ["echo 10:15 r02 > /root/first.txt"]),
    ("datacenter-ups-runtime", "shed", ["echo 2700 > /root/shed.txt"]),
    ("datacenter-rack-maintenance-precheck", "decide", ["echo decision=no-go > /root/change.txt"]),
    ("datacenter-incident-timeline", "cause", ["echo cause=cooling-unit > /root/cause.txt"]),
    ("baremetal-first-health-check", "disk", ["echo 'self-assessment test result: PASSED' > /root/disk.txt"]),
    ("baremetal-record-network-and-pci", "pci", ["echo Ethernet controller > /root/pci.txt"]),
    ("baremetal-record-network-and-pci", "port", ["echo leaf-sw-01 Ethernet1/7 > /root/port.txt"]),
    ("baremetal-firmware-update", "after", ["echo '2.19.0 (success)' > /root/firmware-after.txt"]),
    ("baremetal-mirror-data-disks", "record", ["echo 'ARRAY /dev/md0 metadata=1.2' > /etc/mdadm.conf"]),
    ("baremetal-vendor-support-bundle", "identity", ["echo Board Serial > /root/bundle.txt",
                                                     "echo Base Board Information >> /root/bundle.txt"]),
    ("baremetal-maas-recycle-node", "record", ["echo 'hostname: gpu-node-02' > /root/node.txt",
                                               "echo 'status_name: Ready' >> /root/node.txt"]),
)
LESSONS: tuple = (*_WINDOWS, *_VMWARE, *_OPENSTACK, *_DATACENTER, *_BAREMETAL)
