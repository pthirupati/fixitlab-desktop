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


# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Windows",)
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = ()
LESSONS: tuple = _WINDOWS
