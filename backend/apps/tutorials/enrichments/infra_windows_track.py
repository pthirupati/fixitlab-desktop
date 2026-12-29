"""Windows track: depth beyond the four interactive lessons."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-windows-dhcp-exhausted": Entry(
        explain="""A full scope is a capacity problem with a time dimension. Addresses in use depend on how many devices appear **and** how long each lease outlives the visit. With 200 usable addresses and an 8 day lease (the usual default for a wired Windows scope), 30 new visitors a day fill the pool within a week even though only 40 are ever present at once.

#### Lease lifecycle

A client tries to renew with its server at 50 percent of the lease and with any server at 87.5 percent. A device that simply leaves the building releases nothing, so its address stays reserved until expiry. Modern phones may also present a randomised MAC address, appearing as a new device.

#### Choices and their costs

- Shorter lease: recycles quickly, more DHCP traffic and audit records, and less tolerance for a server outage, since leases expire while it is down.
- Larger range or subnet: a bigger subnet means renumbering, router and firewall changes.
- Extra subnet: needs a relay and another scope, or a superscope on one segment.

Also check what consumes addresses without being a client: reservations, exclusions, and `BAD_ADDRESS` entries that the server creates when a client declines an address already in use. Many of those mean a static device sits inside the range.""",
        diagram="""new visitor --> Discover --> scope 10.0.5.0: Free = 0 --> no Offer --> 169.254.x.x
departed visitor: lease still held --------------------------- until expiry
lever 1: lease 8 days -> 4 hours      lever 2: widen range      lever 3: remove squatters
                     T1 = 50% renew    T2 = 87.5% rebind""",
        example="""A guest Wi-Fi scope fills every day at about 14:00. The lease is 8 days, peak concurrent users are around 150 and the range holds 220. The range is not the problem; the lease is. Set 4 hours for the guest scope only. The server subnet keeps its long leases.

Existing 8 day leases do not shorten by themselves, so free space appears as clients renew or when clearly departed leases are removed.

Illustrative output (not captured from a live system):

```bash
$ Get-DhcpServerv4Lease -ScopeId 10.0.5.0 | Group-Object AddressState | Select-Object Name, Count

Name            Count
----            -----
Active            214
Declined            6
$ Get-DhcpServerv4Lease -ScopeId 10.0.5.0 -BadLeases
```

The declined entries point to a second problem: something with a fixed address inside the range. Find it from the switch's MAC table, move it or add an exclusion, then remove the bad leases.""",
        commands="""Get-DhcpServerv4ScopeStatistics                       # PercentageInUse for every scope
Get-DhcpServerv4Lease -ScopeId 10.0.5.0 | Sort-Object LeaseExpiryTime   # who holds what, until when
Get-DhcpServerv4ExclusionRange -ScopeId 10.0.5.0      # addresses never offered
Add-DhcpServerv4ExclusionRange -ScopeId 10.0.5.0 -StartRange 10.0.5.200 -EndRange 10.0.5.210   # protect static devices
Get-DhcpServerv4Failover                              # partner state if the scope is shared
ipconfig /release; ipconfig /renew                    # on a test client after the change""",
        machine="windows-dhcp-exhausted",
        run=("Get-DhcpServerv4ScopeStatistics -ScopeId 10.0.5.0",),
        failures=(
            ("Many BAD_ADDRESS entries in the lease list", "Ping the declined addresses and look them up in the switch MAC table", "Exclude or re-address the static devices that sit inside the range"),
            ("Scope has free addresses but one subnet still gets none", "Check the DHCP relay address on that VLAN's router interface", "Configure the relay to point at the DHCP server"),
            ("Pool fills within minutes with unknown MAC addresses", "Look at the switch port that learns all those addresses", "Shut that port and enable DHCP snooping with rate limits"),
            ("Lease changes are lost after the failover partner takes over", "Compare the scope settings on both servers", "Replicate the configuration with Invoke-DhcpServerv4FailoverReplication"),
        ),
        real="""Monitoring alerts when a scope passes a threshold such as 85 percent, long before users notice. Trend data decides whether to shorten leases or plan a larger subnet, which is a change shared with the network team because gateway, VLAN and firewall objects move with it. DHCP logs are kept because security uses them to answer which device held an address at a given time. Network access control, DHCP snooping on switches and a second server in failover are the usual companions. IPAM tools keep the plan of record so two teams do not claim the same range.""",
        quiz=(
            ("Why can a scope fill when few devices are present?", "Leases of departed devices are held until they expire", ("Each device takes two addresses by design", "DNS reserves unused addresses", "The server leases one per user account"), "Lease time outlives the visit."),
            ("What is the cost of very short leases?", "More traffic and less tolerance of a server outage", ("Clients can no longer use DNS", "Addresses become static", "The scope shrinks"), "Clients must reach the server often."),
            ("What does a BAD_ADDRESS entry usually indicate?", "The offered address was already in use", ("The client's password is wrong", "The lease time is zero", "The DNS zone is missing"), "The client declined the offer after detecting a conflict."),
        ),
    ),
    "track-windows-account-lockout": Entry(
        explain="""A lockout policy counts bad password attempts and locks the account at a threshold, within an observation window. The count protects against guessing, and it also catches every machine that still holds an old password: scheduled tasks, services, mapped drives, saved credentials, disconnected RDP sessions and phones syncing mail.

#### Where the evidence is

Failed authentications are checked against the **PDC emulator** before being rejected, so it is the best single place to look. Event **4740** on a domain controller records the lockout and the *caller computer name*. Event **4771** (Kerberos pre-authentication failed, code `0x18` for a bad password) and **4776** (NTLM validation, `0xC000006A` for a bad password) show the individual attempts with a client address or workstation. These appear only if the relevant auditing is enabled.

The caller may be a middle tier: a mail server, VPN or RADIUS service authenticating on someone's behalf. Then the next step is that system's own logs.

#### Policy trade-off

A very low threshold turns mistakes, or a hostile script, into mass lockouts. A moderate threshold with strong passwords, MFA and alerting on password spraying protects better than lockout alone. Fine-grained password policies let privileged and service accounts differ from staff.""",
        diagram="""stale credential (task / service / phone / RDP session)
        | bad password, repeatedly
        v
   any DC --forwards to--> PDC emulator: badPwdCount reaches threshold -> locked
                               |
                  4740: account + Caller Computer Name
                  4771 / 4776: each failed attempt + client""",
        example="""`jsmith` locks every 30 minutes after changing her password. Unlocking works for half an hour. The interval itself is a clue: something runs on a schedule.

Illustrative output (not captured from a live system):

```bash
$ Get-WinEvent -ComputerName DC01 -FilterHashtable @{LogName='Security';Id=4740} -MaxEvents 3 | Format-List TimeCreated, Message

TimeCreated : 12/29/2026 09:30:04
Message     : A user account was locked out.
              ...
              Caller Computer Name:  WS-ENG-04
$ Get-ADUser jsmith -Properties LockedOut, BadLogonCount, PasswordLastSet
```

`PasswordLastSet` is yesterday afternoon and the lockouts began then. On WS-ENG-04 a scheduled task stores her old password. Disable it, move the job to a group managed service account (which has no password anyone types), then unlock.""",
        commands="""Get-ADDomain | Select-Object PDCEmulator                 # query this DC first
Get-ADUser jsmith -Properties LockedOut, BadLogonCount, LastBadPasswordAttempt, PasswordLastSet
Search-ADAccount -LockedOut                              # is it one account or many
net accounts /domain                                     # threshold, duration and window
Get-ADFineGrainedPasswordPolicy -Filter *                # policies that override the domain default
quser /server:WS-ENG-04                                  # disconnected sessions holding old credentials
cmdkey /list                                             # saved credentials for the signed-in user""",
        failures=(
            ("No 4740 events appear on the DC you checked", "Find the PDC emulator and confirm account lockout auditing is on", "Query the PDC emulator and enable User Account Management auditing"),
            ("Caller computer name is empty or is a server such as the VPN or mail gateway", "Correlate the timestamp with that service's authentication logs", "Fix the stale credential on the end device the middle tier names"),
            ("Dozens of accounts lock within a short period from one source", "Group 4771 and 4776 events by client address", "Block the source and treat it as a password spraying incident"),
            ("Account locks again just after unlocking, on a schedule", "Look for tasks and services on the caller running as that user", "Replace the personal credential with a group managed service account"),
        ),
        real="""The service desk runbook forbids unlocking without identifying the source on a repeat lockout. Events from all domain controllers go to a SIEM, where a saved search returns the caller in seconds and a rule distinguishes one stale device from spraying. Identity is verified before any unlock or reset, since attackers phone the desk too. Services and scripts run under group managed service accounts, enforced by review. With hybrid identity, Entra ID Smart Lockout is separate from AD lockout, so a user can be blocked in one and not the other; check both.""",
        quiz=(
            ("Which domain controller is the best place to look for lockouts?", "The one holding the PDC emulator role", ("The newest one", "The schema master", "Any read-only controller"), "Password failures are referred to it."),
            ("A lockout recurs every 30 minutes. What does that suggest?", "A scheduled job using a stale password", ("A faulty network cable", "Clock skew on the client", "A full DHCP scope"), "Regular intervals point to automation."),
            ("Why not simply raise the threshold very high?", "It weakens protection against password guessing", ("AD ignores thresholds above ten", "It stops events being logged", "It disables Kerberos"), "Find the cause rather than removing the control."),
        ),
    ),
    "track-windows-rdp-firewall": Entry(
        explain=""""RDP does not work" covers several independent layers, and the error tells you which to test.

1. **Network path**: routing, any network firewall, then the host.
2. **Listener**: the Remote Desktop Services service (`TermService`) listens on TCP 3389 (and usually UDP 3389) only when `fDenyTSConnections` is 0.
3. **Host firewall**: rules are per profile (Domain, Private, Public). An explicit block beats any allow.
4. **Authentication**: with Network Level Authentication the client authenticates before a session is created.
5. **Authorisation**: the user needs the "Allow log on through Remote Desktop Services" right, normally through Administrators or Remote Desktop Users, and no matching deny right.

A timeout means packets are being dropped (firewall or routing). A refusal means the host answered but nothing is listening. A credential or "not authorized" error means the network is fine.

#### Policy owns the settings

Group Policy can set both the enable flag and firewall rules. A local fix then reverts at the next refresh, so find the source of a rule before editing it.

#### Production

Do not expose 3389 to the internet. Use a VPN, Remote Desktop Gateway or a bastion, restrict the source range, and require MFA on the path in.""",
        diagram="""client -> network firewall -> host firewall (profile; block beats allow) -> TermService:3389
                                                                              |
                                           NLA authentication -> logon right -> session
timeout = dropped on the way      refused = no listener      auth error = network is fine""",
        example="""After a network card replacement, RDP to an app server times out although nobody changed a rule. The new adapter was classified as a **Public** network, and the Remote Desktop allow rules in use applied to the Domain profile.

Illustrative output (not captured from a live system):

```bash
$ Get-NetConnectionProfile | Select-Object InterfaceAlias, NetworkCategory

InterfaceAlias NetworkCategory
-------------- ---------------
Ethernet 2              Public
$ Get-Service TermService

Status   Name               DisplayName
------   ----               -----------
Running  TermService        Remote Desktop Services
```

The service is fine. The right fix is to restore domain detection (correct DNS on the new adapter, then restart the adapter so Network Location Awareness re-evaluates), not to open the rule on the Public profile, which would follow the server onto any untrusted network.""",
        commands="""Test-NetConnection WIN-SRV-APP01 -Port 3389            # from the client side
Get-ItemProperty 'HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server' -Name fDenyTSConnections   # 0 = enabled
Get-NetTCPConnection -LocalPort 3389 -State Listen      # is anything listening
Get-NetConnectionProfile                                # which firewall profile applies
Get-NetFirewallRule -Enabled True -Direction Inbound -Action Block   # blocks override allows
Get-LocalGroupMember 'Remote Desktop Users'             # who may sign in
qwinsta                                                 # sessions already on the server""",
        machine="windows-rdp-firewall",
        run=("Get-NetFirewallRule -DisplayGroup 'Remote Desktop'",),
        failures=(
            ("The connection was denied because the user account is not authorized for remote login", "Check local group membership and the logon-right policies", "Add the role's group to Remote Desktop Users through policy"),
            ("An authentication error mentioning CredSSP encryption oracle remediation", "Compare patch levels of client and server", "Patch both sides rather than weakening the policy setting"),
            ("Firewall change works for a while and then reverts", "gpresult shows a GPO managing that firewall rule or setting", "Change the rule in the owning Group Policy object"),
            ("The network name or server profile is Public after a change and RDP times out", "Get-NetConnectionProfile on the server", "Restore domain connectivity and DNS so the Domain profile applies"),
        ),
        real="""Server access is designed, not opened ad hoc: administrators connect from privileged workstations through a gateway or privileged access tool that records sessions, and the host firewall allows 3389 only from that range. Policy sets it for every server, so drift is visible. Security events 4624 and 4625 with logon type 10 are remote interactive logons and are watched in the SIEM. Temporary firewall exceptions carry an owner and expiry. When RDP itself is broken, the hypervisor console or the server's management controller is the way in, so that access must work and be controlled too.""",
        quiz=(
            ("A connection to 3389 is refused immediately. What does that suggest?", "The host is reachable but nothing is listening", ("A firewall is silently dropping packets", "The password is wrong", "DNS cannot resolve the name"), "Silent drops produce timeouts instead."),
            ("Why does the network profile matter?", "Firewall rules apply per Domain, Private or Public profile", ("It changes the RDP port number", "It sets the user's password policy", "It decides which DC replicates"), "A reclassified adapter can change what is allowed."),
            ("A local rule change keeps reverting. Where do you fix it?", "In the Group Policy that sets it", ("In the registry again after each reboot", "In the RDP client settings", "In DHCP options"), "Policy reapplies on every refresh."),
        ),
    ),
    "track-windows-gpo-precedence": Entry(
        explain="""When two policies set the same value, Windows applies them in order and the last write wins: local, site, domain, then each OU from the top down. Among several links on **one** container, link order 1 has the highest precedence, so it is processed last.

#### The modifiers

- **Enforced** on a link means settings below cannot override it, and Block Inheritance below does not stop it. Among several enforced links, the one higher in the tree wins.
- **Block Inheritance** on an OU drops non-enforced policies from above.
- **Security filtering** and **WMI filters** decide whether an object receives the GPO at all.
- **Loopback processing** applies user settings based on the computer's location, in replace or merge mode; it explains "different settings on terminal servers".
- **Preferences** can be changed by the user and may remain after the GPO no longer applies; most administrative template policies are removed.

#### Design

Keep few enforced links: security baselines only. Name GPOs by purpose, keep one concern per GPO, and avoid Block Inheritance, which silently removes things you did not intend. Use the Group Policy Management results report to see the winning GPO per setting rather than reasoning from the tree.""",
        diagram="""domain:  Corp Security Baseline (Enforced)  <-- wins over everything below
  OU=Servers:   link order 1  Patch Ring - Prod     <- processed last, wins on this OU
                link order 2  Patch Ring - Test
  conflict on one OU: order 1 beats order 2
  conflict across levels: child OU beats parent, unless the parent link is Enforced""",
        example="""Production file servers install updates at midday. Both a test and a production patch GPO are linked to the Servers OU, and the test one was added later at link order 1. Nothing is broken; precedence is doing what it was told.

Illustrative output (not captured from a live system):

```bash
$ gpresult /r /scope:computer
Applied Group Policy Objects
    Patch Ring - Test
    Patch Ring - Prod
    Corp Security Baseline
$ (Get-GPInheritance -Target 'OU=Servers,DC=corp,DC=example,DC=com').GpoLinks | Format-Table DisplayName, Order, Enforced

DisplayName       Order Enforced
-----------       ----- --------
Patch Ring - Test     1    False
Patch Ring - Prod     2    False
```

Moving Prod to order 1 fixes FS01, but two conflicting rings on one OU will bite again. The durable design is a child OU per ring, or security filtering so each server receives exactly one patch GPO.""",
        commands="""gpresult /h C:\\Temp\\rsop.html /f            # winning GPO for each setting
Get-GPInheritance -Target 'OU=Servers,DC=corp,DC=example,DC=com'   # links, order, enforced, blocked
Get-GPOReport -Name 'Patch Ring - Prod' -ReportType Html -Path C:\\Temp\\prod.html   # what it sets
Get-GPPermission -Name 'Patch Ring - Prod' -All  # who it applies to
Backup-GPO -All -Path D:\\GPOBackup             # before changing anything
gpupdate /force                               # on the target server""",
        failures=(
            ("Setting still wrong after fixing link order and running gpupdate", "Check the HTML result report for an enforced or child-OU policy setting it", "Change or unlink the higher-precedence policy that the report names"),
            ("Policy is missing from both applied and denied lists", "Confirm which OU the computer account is in", "Move the object to the intended OU or link the GPO where it lives"),
            ("Old setting remains after the GPO was unlinked", "Determine whether it was a preference rather than a policy setting", "Set the preference to remove when no longer applied or reverse it explicitly"),
            ("GPO applies on one DC's clients but not another's", "Compare the version of the GPO in AD and SYSVOL on each DC", "Repair SYSVOL replication"),
        ),
        real="""Group Policy changes are changes to every machine in scope, so they are made in a test OU first, backed up, documented and rolled out in rings. Teams keep GPO backups or exports in version control and use Advanced Group Policy Management or scripts to show differences. A monitoring job compares applied baseline settings with the standard, because a compliance report that only checks "GPO linked" misses an override. Intune is taking over client settings in many companies; when both manage a device, decide which wins and remove the duplicate.""",
        quiz=(
            ("Two GPOs are linked to one OU. Which wins a conflict?", "The one with link order 1", ("The one with the highest number", "The one created first", "The one with the longer name"), "Lower numbers have higher precedence."),
            ("What does Enforced do?", "Prevents lower levels from overriding or blocking the policy", ("Applies the policy every minute", "Makes users accept a prompt", "Disables security filtering"), "Use it sparingly for baselines."),
            ("Which report shows the winning GPO per setting?", "gpresult /h", ("ipconfig /all", "repadmin /showrepl", "netdom query fsmo"), "It is the resultant set of policy."),
        ),
    ),
}
