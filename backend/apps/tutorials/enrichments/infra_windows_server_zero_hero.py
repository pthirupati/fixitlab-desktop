"""Windows Server: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "windows-server-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-server-manager-and-roles": Entry(
        explain="""A fresh Windows Server does very little. You add capability as **roles** (a main job, such as AD DS, DNS, DHCP, Web Server or Hyper-V), **role services** (parts of a role) and **features** (supporting components such as Failover Clustering or the .NET Framework). Installing only what a server needs means fewer services to patch, fewer open ports and less to troubleshoot.

#### How installation works

Component files live in the Windows component store. Server Manager, `Install-WindowsFeature` and DISM all ask the same servicing stack to stage and enable them. Some need a reboot. If the files are not in the local store (removed, or an optional source such as .NET Framework 3.5), Windows must get them from installation media, a share or Windows Update.

#### Management choices

**Server Core** has no desktop: less disk, fewer patches and reboots, managed remotely. **Desktop Experience** adds the GUI for software that needs it. You choose at installation. Server Manager can add remote servers to one console; Windows Admin Center gives a browser interface; PowerShell is what you automate.

#### Production rules

One main role per server where possible, and never pile extra roles onto a domain controller. A role installed is not a role configured: AD DS still needs promotion, DHCP needs authorisation, WSUS needs post-installation. Record the role list per server so a replacement can be built from code rather than memory.""",
        diagram="""admin workstation
   | Server Manager / Windows Admin Center / PowerShell remoting (WinRM)
   v
server --> servicing stack --> component store (WinSxS)
             |                      | missing payload?  --> install.wim / share / Windows Update
             v
   role: Web-Server --> role services --> services running --> firewall rules opened""",
        example="""A new web server must run IIS with only static content, ASP.NET and request logging. Clicking "Web Server" and ticking everything would add FTP, WebDAV and other surface that nobody will patch knowingly. Install the named services, then verify.

```powershell
Install-WindowsFeature -Name Web-Server, Web-Asp-Net45, Web-Http-Logging -IncludeManagementTools
```

Illustrative output (not captured from a live system):

```bash
$ Install-WindowsFeature -Name Web-Server -IncludeManagementTools

Success Restart Needed Exit Code      Feature Result
------- -------------- ---------      --------------
True    No             Success        {Common HTTP Features, Default Document...
$ Get-Service W3SVC

Status   Name               DisplayName
------   ----               -----------
Running  W3SVC              World Wide Web Publishing Service
```

Then export the installed list and keep it with the build script. When the server is rebuilt, the script reproduces it; a manual build would rely on someone remembering which boxes were ticked.""",
        commands="""Get-WindowsFeature | Where-Object Installed | Select-Object Name        # what this server really runs
Install-WindowsFeature DNS -IncludeManagementTools -WhatIf             # preview, including dependencies
Install-WindowsFeature NET-Framework-Core -Source D:\\sources\\sxs        # .NET 3.5 from install media
Uninstall-WindowsFeature Web-Ftp-Server                                # remove what is not used
Get-Service | Where-Object {$_.StartType -eq 'Automatic' -and $_.Status -ne 'Running'}   # check after reboot
Get-NetTCPConnection -State Listen | Sort-Object LocalPort             # ports the roles opened""",
        failures=(
            ("Install fails with The source files could not be found (0x800f081f)", "Note which feature, then check the media path and whether policy allows Windows Update as a source", "Supply -Source pointing at sources\\sxs from media matching the server version"),
            ("Server Manager shows a remote server as not manageable", "Test-WSMan against it and check DNS, firewall and remote management", "Enable remote management and allow WinRM from the management network"),
            ("A feature shows Install Pending or changes fail until restart", "Look for a pending reboot from updates or an earlier role change", "Reboot in an approved window before installing anything else"),
            ("Role is installed but clients get nothing", "Check for the post-installation step and the service state", "Complete the role configuration such as promotion, authorisation or post-install tasks"),
        ),
        real="""Server builds are automated: the VM comes from a hypervisor template (often created by Terraform), then DSC, Ansible's `ansible.windows.win_feature` or a build script installs roles, joins the domain and applies baseline policy. Change tickets name the role being added and whether it needs a reboot. Monitoring templates are chosen by role, so an IIS server gets site and app pool checks automatically. Audits compare installed features against the approved list, and drift such as an FTP service added for a one-off transfer is removed. Domain controllers stay single-purpose because anyone who can exploit another service there owns the directory.""",
        quiz=(
            ("Why install only the role services a server needs?", "Less to patch and a smaller attack surface", ("Windows limits each server to three role services", "Unused services are billed separately", "Extra services stop PowerShell remoting"), "Everything installed must be secured and updated."),
            ("What does the -Source parameter supply?", "Feature files that are not in the local component store", ("The domain account used to install", "The server to manage remotely", "A backup taken before the change"), "Used for payloads such as .NET Framework 3.5."),
            ("After installing AD DS, is the server a domain controller?", "No, it must still be promoted", ("Yes, immediately", "Yes, after DNS starts", "Only on Server Core"), "Installing binaries and configuring the role are separate steps."),
        ),
    ),
    _P + "02-active-directory-and-group-policy": Entry(
        explain="""Active Directory Domain Services stores users, computers and groups in a database (`ntds.dit`) replicated between **domain controllers**. It authenticates with Kerberos (NTLM as a fallback) and answers LDAP queries. Clients find a controller through DNS SRV records, so broken DNS looks like broken AD.

#### Structure

A **forest** is the security boundary and holds one or more **domains**. **OUs** organise objects for delegation and policy. **Sites** describe network locations so clients use a nearby controller and replication respects slow links. Replication is multi-master, except for five FSMO roles held by one controller each: schema master, domain naming master, RID master, PDC emulator and infrastructure master.

#### Group Policy

A GPO has two halves: an object in the directory and files in `SYSVOL` (replicated by DFSR). Processing order is local, site, domain, then OUs from parent to child, and later settings win. Enforced links override that; block inheritance stops non-enforced parents. Members refresh about every 90 minutes with a random offset of up to 30; domain controllers every 5 minutes.

#### Production design

At least two domain controllers per domain, backed up with system state. Keep OUs shallow, grant access to groups rather than people, and separate administration tiers so that accounts which control the directory never sign in to ordinary workstations.""",
        diagram="""client --DNS SRV query--> finds DC in its site
   |--Kerberos (88)------> ticket
   |--LDAP (389/636)-----> user, groups, linked GPOs
   |--SMB (445)----------> \\\\domain\\SYSVOL  policy files

DC1 <--- AD replication + DFSR (SYSVOL) ---> DC2
apply order: Local -> Site -> Domain -> OU -> child OU      (later wins, Enforced beats all)""",
        example="""A new drive mapping works for one user and not for a colleague in the same team. `gpresult` for the second user shows the GPO filtered out: it is security-filtered to the group `Map-Finance`, and she was added to it this morning. Group membership is placed in the Kerberos ticket at sign-in, so signing out and back in is needed before the filter passes.

Illustrative output (not captured from a live system):

```bash
$ gpresult /r /scope:user
The following GPOs were not applied because they were filtered out
    Finance Drive Map
        Filtering:  Denied (Security)
$ whoami /groups | findstr Map-Finance
```

The empty second result confirms the session token lacks the group. After signing in again it appears and the policy applies. A related trap: a GPO with security filtering still needs Read permission for computer accounts (for example Domain Computers), or user settings silently stop applying.""",
        commands="""Get-ADDomainController -Filter * | Select-Object Name, Site, OperationMasterRoles
netdom query fsmo                          # which controller holds each FSMO role
repadmin /replsummary                      # failures and largest replication delta per DC
dcdiag /q                                  # prints only the tests that fail
nltest /dsgetdc:corp.example.com           # which DC this machine selected
gpresult /h C:\\Temp\\gp.html /f              # full applied and filtered policy report
gpupdate /force                            # reapply now instead of waiting""",
        failures=(
            ("The specified domain either does not exist or could not be contacted", "Check the client's DNS servers and resolve the _ldap._tcp.dc._msdcs SRV record", "Point the client at domain DNS servers instead of public resolvers"),
            ("Changes made on one DC do not appear on another", "repadmin /replsummary and repadmin /showrepl for error codes", "Repair the DNS, firewall or time fault that the replication error names"),
            ("The trust relationship between this workstation and the primary domain failed", "Test-ComputerSecureChannel on the machine", "Repair the secure channel with Test-ComputerSecureChannel -Repair and a domain credential"),
            ("GPO exists but does not apply to the object", "gpresult shows it filtered or absent; check which OU the object is in", "Link the GPO to the OU holding the object and correct its security or WMI filter"),
        ),
        real="""Directory changes go through change control and are made with PowerShell from a secured admin workstation, not by signing in to a controller. Joiners and leavers flow from the HR system into AD, and Microsoft Entra Connect carries identities to cloud services. Monitoring covers replication, SYSVOL health, time, disk and privileged group changes, with security events shipped to a SIEM. Much else depends on AD: vCenter and Linux hosts (through SSSD) authenticate against it, certificate services issue from it, and file shares are authorised by its groups, so a directory outage is a company-wide outage.""",
        quiz=(
            ("Two GPOs set the same value, one on the domain and one on an OU, neither enforced. Which wins?", "The OU policy", ("The domain policy", "Whichever was created first", "Neither applies"), "OU links are processed after domain links."),
            ("Why can a DNS fault look like an Active Directory fault?", "Clients locate domain controllers through DNS records", ("AD stores passwords in DNS", "Kerberos runs on port 53", "Group Policy files are DNS records"), "Without SRV records there is no controller to talk to."),
            ("Why must a user sign in again after being added to a group?", "Group membership is carried in the logon token and ticket", ("The group is created at sign-in", "DNS caches group names for a day", "Replication only starts at sign-out"), "An existing session keeps its old token."),
        ),
    ),
    _P + "03-dns-and-dhcp-on-windows": Entry(
        explain="""**DHCP** gives a machine its address and settings; **DNS** turns names into addresses. In a Windows domain they are tightly linked: DHCP tells clients which DNS servers to use, and DNS holds the records that let them find domain controllers.

#### DHCP

The client broadcasts Discover, the server offers, the client requests and the server acknowledges. Broadcasts do not cross routers, so other subnets need a relay (IP helper). A **scope** is a range with a lease time and options (003 router, 006 DNS servers, 015 domain name). Clients try to renew at half the lease. A Windows DHCP server in a domain must be authorised in AD, and **DHCP failover** pairs two servers in load balance or hot standby mode.

#### DNS

AD-integrated zones are stored in the directory, replicated with it, writable on every domain controller, and can accept secure dynamic updates so only the owner changes its record. Queries for other names go to forwarders or root hints; a conditional forwarder sends one domain to a specific server. **Scavenging** removes stale dynamic records and needs to be enabled on both the server and the zone.

#### Trade-offs

Short leases suit guest networks and consume more traffic and logging; long leases suit stable subnets. Over-aggressive scavenging deletes records still in use, and none at all leaves names pointing at reused addresses.""",
        diagram="""client --Discover (broadcast)--> [router: DHCP relay] --> DHCP server A <-- failover --> B
       <-- Offer / Request / Ack: address, mask, gateway, DNS, lease --
client --query web.corp.example.com--> DNS on DC --(own zone)--> answer
                                          |--(other names)--> forwarders
client/DHCP --secure dynamic update--> A and PTR records""",
        example="""Users on a new floor get addresses but cannot sign in. `ipconfig /all` shows DNS server `192.0.2.53`, a public resolver someone set in scope options. Internet names work; the domain's SRV records do not exist there. Set option 006 to the two domain DNS servers, then renew.

Illustrative output (not captured from a live system):

```bash
$ Resolve-DnsName -Type SRV _ldap._tcp.dc._msdcs.corp.example.com -Server 192.0.2.53
Resolve-DnsName : _ldap._tcp.dc._msdcs.corp.example.com : DNS name does not exist
$ Set-DhcpServerv4OptionValue -ScopeId 10.0.5.0 -DnsServer 10.0.1.10,10.0.1.11
$ ipconfig /renew
$ nltest /dsgetdc:corp.example.com
The command completed successfully
```

Existing clients keep the wrong server until they renew, which with a long lease can be days, so the fix includes asking users to reconnect or renewing remotely. A scope option overrides the server-wide option, which is why the correct server-level value had no effect.""",
        commands="""Get-DhcpServerv4Scope                               # scopes, state and lease length
Get-DhcpServerv4ScopeStatistics                     # PercentageInUse per scope
Get-DhcpServerv4OptionValue -ScopeId 10.0.5.0       # what clients on this subnet are told
Get-DnsServerZone                                   # zone type and whether AD-integrated
Get-DnsServerForwarder                              # where external queries go
Resolve-DnsName web01.corp.example.com -Server dc01 # ask one server directly
ipconfig /flushdns                                  # drop the client's cached answers""",
        machine="windows-dhcp-exhausted",
        run=("Get-DhcpServerv4ScopeStatistics -ScopeId 10.0.5.0",),
        failures=(
            ("Client has a 169.254.x.x address", "Check scope statistics, the DHCP service and the relay on the client's subnet", "Restore the path to DHCP or free and add addresses in the scope"),
            ("DHCP service is running but hands out nothing on a new server", "DHCP events show it is not authorised in the directory", "Authorise the server with Add-DhcpServerInDC"),
            ("Name resolves to an old address", "Compare the authoritative server's answer with the client cache", "Correct or scavenge the stale record and flush client caches"),
            ("External names fail but internal names work", "Test each forwarder from the DNS server", "Replace the unreachable forwarders or open port 53 to them"),
        ),
        real="""DNS and DHCP are usually on domain controllers or an IPAM product, with changes made by script so there is a record. Monitoring watches scope usage with a warning threshold, service state on both failover partners and resolution tests from several sites. Terraform or vCenter automation that creates servers often registers their records, and a decommission job must remove them or old names point at new machines. Linux hosts, load balancers and Kubernetes clusters forward to these servers too, so conditional forwarders are the agreed bridge between AD DNS and cloud private zones.""",
        quiz=(
            ("Why does a routed subnet need a DHCP relay?", "Discover messages are broadcasts that routers do not forward", ("DHCP uses Kerberos, which routers block", "Leases are only valid on the server's subnet", "DNS must be on the same subnet as DHCP"), "The relay forwards them to the server as unicast."),
            ("Which option tells clients their DNS servers?", "006", ("003", "015", "051"), "003 is the router and 015 the domain name."),
            ("What is a benefit of an AD-integrated DNS zone?", "It replicates with the directory and allows secure updates", ("It no longer needs any DNS server role", "It removes the need for forwarders", "It encrypts every query by default"), "Every hosting domain controller can accept changes."),
        ),
    ),
    _P + "04-iis-and-reverse-proxy": Entry(
        explain="""IIS serves web applications on Windows. A request arrives at **HTTP.sys**, a kernel-mode listener that matches it to a site by its binding (protocol, address, port, host name). It is queued for that site's **application pool**, and a `w3wp.exe` worker process runs it. Pools isolate applications: separate identity, separate memory, separate recycling.

#### Reverse proxy

A reverse proxy receives client requests and forwards them to back-end servers. On IIS this needs two add-on modules: **URL Rewrite** (decides what to forward) and **Application Request Routing** (does the forwarding, and can balance a server farm). Proxying must be switched on at server level; installing ARR is not enough.

#### TLS and headers

Certificates live in the machine store and are bound to a site; SNI lets many host names share one address and port. When the proxy terminates TLS, the back end sees the proxy's address and plain HTTP unless you pass `X-Forwarded-For` and `X-Forwarded-Proto`; redirect loops often come from that.

#### Production

Run at least two proxies behind a load balancer, give each app pool a low-privilege identity, turn off unused modules, log to a central system and watch certificate expiry. A pool that crashes repeatedly is stopped by Rapid-Fail Protection, which turns a code bug into a 503 for the whole site.""",
        diagram="""client --443--> HTTP.sys --binding match (host name)--> site
                                                        |
                         URL Rewrite rule --> ARR --http--> app01:8080
                                                      \\--> app02:8080
local site:  HTTP.sys --> app pool queue --> w3wp.exe (pool identity) --> app
logs:        inetpub\\logs\\LogFiles (site)   System32\\LogFiles\\HTTPERR (kernel)""",
        example="""An internal app on `app01:8080` must be published as `https://tools.example.com`. Enable the proxy, add an inbound rule and confirm from a client. The rule in the site's `web.config`:

```xml
<rule name="tools" stopProcessing="true">
  <match url="(.*)" />
  <action type="Rewrite" url="http://app01:8080/{R:1}" />
</rule>
```

Illustrative output (not captured from a live system):

```bash
$ Set-WebConfigurationProperty -PSPath 'MACHINE/WEBROOT/APPHOST' -Filter 'system.webServer/proxy' -Name enabled -Value True
$ curl.exe -sI https://tools.example.com/health
HTTP/1.1 200 OK
```

If this returns 404, the proxy is usually still disabled or the rule is on another site. If it returns 502.3, IIS reached the forwarding step and the back end did not answer properly, so test `app01:8080` from the proxy itself before touching IIS.""",
        commands="""Get-Website; Get-WebBinding                     # sites, state and host name bindings
Get-IISAppPool                                  # Started or Stopped per pool
Get-ChildItem Cert:\\LocalMachine\\My | Select-Object Subject, NotAfter   # certificate expiry
netsh http show sslcert                         # which certificate is bound to each endpoint
netsh http show servicestate                    # request queues and registered URLs in HTTP.sys
Test-NetConnection app01 -Port 8080             # can the proxy reach the back end
Get-Content C:\\Windows\\System32\\LogFiles\\HTTPERR\\*.log -Tail 20   # rejected before reaching a site""",
        failures=(
            ("HTTP Error 503. The service is unavailable", "Check the app pool state and the System log for worker crashes or identity errors", "Fix the crash or pool credential and start the application pool"),
            ("502.3 Bad Gateway from the proxy", "Call the back-end URL from the proxy server and read the win32 status in the log", "Restore the back-end service or network path, or raise the proxy timeout for slow calls"),
            ("500.19 configuration data is invalid", "The error page names the file and section; often a module that is not installed", "Install the missing module or correct that web.config section"),
            ("Browser warns the certificate name does not match", "Inspect the binding's certificate and its subject alternative names", "Bind a certificate that includes the requested host name and use SNI"),
        ),
        real="""Sites are deployed by CI pipelines, not by copying files over RDP, and configuration is kept in the repository. Certificates come from the internal CA or a public ACME service with automated renewal and an expiry alert weeks ahead. A load balancer health check hits a real application URL so a dead pool is taken out. Logs go to a SIEM, and dashboards track 5xx rate and response time from the `time-taken` field. Many estates use IIS behind F5 or a cloud application gateway, so agreeing who terminates TLS and which headers carry the client address prevents most cross-team incidents.""",
        quiz=(
            ("What matches an incoming request to an IIS site?", "The site binding, including host name", ("The application pool name", "The folder name on disk", "The service account"), "HTTP.sys routes by protocol, address, port and host header."),
            ("Which two modules make IIS act as a reverse proxy?", "URL Rewrite and Application Request Routing", ("ASP.NET and WebDAV", "FTP and Request Filtering", "Static Content and CGI"), "Rewrite decides and ARR forwards."),
            ("A 502.3 from the proxy points where first?", "The connection to the back end", ("The client's DNS cache", "The default document", "The proxy's certificate store"), "IIS received the request but failed upstream."),
        ),
    ),
    _P + "05-powershell-remoting-and-dsc-intro": Entry(
        explain="""PowerShell remoting runs commands on other machines over **WinRM**, using HTTP on 5985 or HTTPS on 5986. In a domain it authenticates with Kerberos and encrypts the content even over 5985. `Enter-PSSession` gives an interactive session; `Invoke-Command` runs a script block on many computers in parallel and returns objects, not text.

#### Limits worth knowing

A remote session cannot normally pass your credentials onward to a third machine (the **double hop** problem). Prefer resource-based constrained delegation or passing an explicit credential; CredSSP works but hands your password to the remote host. Connecting by IP address or to workgroup machines falls back to NTLM and needs HTTPS or an entry in TrustedHosts. **Just Enough Administration** publishes a constrained endpoint where a helpdesk can run only named commands.

#### Desired State Configuration

DSC declares what a server should be. A configuration compiles to a MOF file; the **Local Configuration Manager** on the node applies it using resources, each with test and set logic, so running it again changes nothing if the state already matches. It can be pushed or pulled and set to report or auto-correct drift. That is classic DSC in Windows PowerShell 5.1; Microsoft's DSC v3 is a separate cross-platform command-line tool, so check which one a document describes.""",
        diagram="""admin --Invoke-Command (WinRM 5985/5986, Kerberos)--> server01, server02, server03
server01 --second hop to file share--> refused unless delegation is configured

configuration.ps1 --compile--> server01.mof --push/pull--> LCM
                                                   | Test -> Set only if different
                                                   v
                                            desired state (report or auto-correct drift)""",
        example="""Twenty web servers must all have IIS, with the print spooler disabled. A loop of `Invoke-Command` can do it once. DSC states it so it can be checked forever.

```powershell
Configuration WebBase {
  Node 'web01' {
    WindowsFeature IIS { Name = 'Web-Server'; Ensure = 'Present' }
    Service Spooler    { Name = 'Spooler'; StartupType = 'Disabled'; State = 'Stopped' }
  }
}
WebBase -OutputPath C:\\dsc
```

Illustrative output (not captured from a live system):

```bash
$ Start-DscConfiguration -Path C:\\dsc -ComputerName web01 -Wait -Verbose
$ Test-DscConfiguration -ComputerName web01
True
$ Invoke-Command -ComputerName web01,web02 { (Get-Service Spooler).Status }
```

Someone who re-enables the spooler during troubleshooting makes `Test-DscConfiguration` return False, which is the signal to revert or to change the declared state deliberately.""",
        commands="""Enable-PSRemoting -Force                         # enabled by default on Windows Server
Test-WSMan web01                                 # WinRM answering?
Enter-PSSession -ComputerName web01              # interactive session
Invoke-Command -ComputerName web01,web02 -ScriptBlock { Get-Service W3SVC }   # fan out
winrm enumerate winrm/config/listener            # which listeners and ports exist
Get-DscLocalConfigurationManager -CimSession web01   # mode and refresh settings
Test-DscConfiguration -ComputerName web01 -Detailed  # which resources are not in state""",
        failures=(
            ("WinRM cannot complete the operation, verify the computer name", "Test name resolution, Test-WSMan and port 5985 from the source", "Enable remoting on the target and allow WinRM from the management network"),
            ("Access is denied from a remote session", "Check the account is a local administrator or a member of an allowed endpoint", "Grant access through a managed group or a JEA endpoint"),
            ("Script works locally but access to a file share fails when run remotely", "The failure happens only on the second hop", "Configure resource-based constrained delegation or pass an explicit credential"),
            ("DSC apply fails because a resource module cannot be found", "Compare modules on the authoring machine and the node", "Install the same module version on the node or publish it to the pull server"),
        ),
        real="""Remoting is the transport for much of Windows automation, including Ansible's WinRM connection, so its listeners, certificates and permissions are part of the security baseline. Organisations allow it only from jump hosts or privileged workstations, log script blocks and transcripts to the SIEM, and use JEA so support staff restart one service without being administrators. For configuration at scale many now use Ansible, Intune, Azure Machine Configuration or a commercial tool rather than a self-built DSC pull server; the principle of declared state plus drift reporting is what carries over.""",
        quiz=(
            ("What does Invoke-Command return from remote computers?", "Objects tagged with the source computer name", ("Screenshots of the remote console", "Only an exit code", "A MOF file"), "Results can be filtered and sorted like local objects."),
            ("What is the double hop problem?", "Credentials are not passed from the remote host to a third machine", ("WinRM needs two open ports at once", "Commands run twice on each server", "DSC applies every configuration twice"), "Delegation must be configured deliberately."),
            ("Why is re-running a DSC configuration safe?", "Each resource tests the state and changes only what differs", ("It reboots the server before applying", "It runs only on the first attempt", "It deletes the previous settings first"), "This is idempotence."),
        ),
    ),
    _P + "06-failover-clustering": Entry(
        explain="""Windows Server Failover Clustering keeps a service available when a server fails. Several nodes watch each other with heartbeats; a clustered **role** (a VM, a file server, a SQL Server instance) runs on one and restarts on another if that node fails. Expect a short interruption, not zero downtime.

#### Quorum

The hard problem is a network split, where each half believes the other is dead. A cluster keeps running only with a majority of votes. A **witness** (disk, file share or Azure cloud witness) adds a tie-breaking vote, and dynamic quorum adjusts votes as nodes leave in turn.

#### Parts

Cluster networks carry heartbeats and client traffic; a cluster name and IP give clients a stable target; shared storage (SAN, or Storage Spaces Direct) holds the data. **Cluster Shared Volumes** let all nodes use one volume at once, which Hyper-V relies on. The cluster name object in AD creates the role names, so it needs permission in its OU.

#### Design

Run `Test-Cluster` before building: an unvalidated configuration is not supported. Remove single points of failure in network and storage paths, size nodes so the rest can carry the load after one fails, and place the witness outside both halves. Clustering protects against server failure, not against data corruption or deletion; backups are still required.""",
        diagram="""clients --> cluster role name/IP
                   |
      +------------+-------------+
      | node1 (owner)  <== heartbeats ==>  node2 |
      +------------+-------------+
                   |                  witness (file share / cloud): 1 vote
             shared storage / CSV
node1 fails -> node2 has 2 of 3 votes -> takes the disks and starts the role""",
        example="""A two-node file server cluster with a file share witness has three votes. The inter-node switch fails. Only the node that can reach the witness keeps two votes and stays up; the other stops its cluster service, preventing both from writing. Without a witness the outcome of a two-node split is much less predictable.

Illustrative output (not captured from a live system):

```bash
$ Get-ClusterNode

Name  State
----  -----
node1 Up
node2 Down
$ Get-ClusterGroup FS01

Name OwnerNode State
---- --------- -----
FS01 node1     Online
```

The System log on node1 records event 1135 saying node2 was removed from active membership. That is the symptom; the cause is the network, so check switch and adapter logs for the same timestamp before rejoining node2.""",
        commands="""Test-Cluster -Node node1,node2                  # validation report; read warnings before building
Get-ClusterQuorum                               # quorum resource and type
Get-ClusterNode; Get-ClusterGroup               # node state and role owners
Get-ClusterNetwork                              # networks and their cluster role
Move-ClusterGroup -Name FS01 -Node node2        # planned failover test
Suspend-ClusterNode -Name node1 -Drain          # drain before maintenance, then Resume-ClusterNode
Get-ClusterLog -UseLocalTime -Destination C:\\Temp   # detailed log from all nodes""",
        failures=(
            ("Event 1135: a node was removed from the active failover cluster membership", "Compare network and adapter logs on both nodes at that time and check heartbeat paths", "Fix the network fault or driver that interrupted heartbeats and add a redundant path"),
            ("Event 1177: the cluster service is shutting down because quorum was lost", "Count votes: which nodes and the witness were reachable", "Restore the witness or enough nodes and review witness placement"),
            ("Creating a role name fails with a permissions error", "Check the cluster computer object's rights in its OU", "Allow the cluster name object to create computer objects or pre-stage the role object"),
            ("A role fails over and then fails on the other node", "Read the resource events for the dependency that did not come online", "Make storage, drivers and application configuration identical on every node"),
        ),
        real="""Patching uses Cluster-Aware Updating or an equivalent script that drains, updates and resumes one node at a time, and failover is tested on a schedule because an untested cluster often fails in a new way. Monitoring alerts on node state, role owner changes and witness availability, not only on whether the service answers. The cluster sits on other teams' work: SAN zoning and multipathing from storage, redundant switching from networking, computer objects from AD, and backups from the backup platform, which must understand CSV. SQL Server Always On availability groups build on the same clustering with replicated databases instead of shared disks.""",
        quiz=(
            ("What does quorum prevent?", "Both halves of a split cluster running the same role", ("Nodes being patched at the same time", "Users connecting to the cluster name", "Disks filling up on the witness"), "Only the side with a majority continues."),
            ("What should you run before creating a cluster?", "Test-Cluster", ("Get-ClusterLog", "Move-ClusterGroup", "Format-Volume"), "Validation checks hardware, network and storage."),
            ("Does clustering replace backup?", "No, shared data can still be corrupted or deleted", ("Yes, both nodes keep separate copies", "Yes, if a witness is configured", "Only for virtual machines"), "It protects availability, not history."),
        ),
    ),
    _P + "07-wsus-and-patch-management": Entry(
        explain="""Patching closes known holes; the difficulty is doing it to hundreds of servers without breaking them. **WSUS** is a local update server: it synchronises update metadata from Microsoft (or an upstream WSUS), you approve updates for computer groups, and clients pointed at it by Group Policy download and install only approved ones.

#### Parts

The catalogue lives in the `SUSDB` database (Windows Internal Database or SQL Server), files in a content folder, and clients talk to IIS on port 8530 (8531 with TLS). Products and classifications limit what is synchronised. Client-side targeting puts machines into groups through policy. WSUS decides *what is offered*; policy, scripts or an orchestration tool decide *when to install and reboot*.

#### Process

Rings: test, pilot, then production in batches, with cluster nodes and redundant pairs never in the same batch. Every cycle needs a deadline, a reboot window, a way to verify and a rollback (snapshot or backup, or uninstalling the update).

#### Maintenance and direction

WSUS degrades without cleanup: decline superseded updates, run the cleanup cmdlet and maintain the database. Microsoft announced WSUS as deprecated in 2024: it remains supported but gets no new features. New designs often use Azure Update Manager for servers or Intune and Windows Autopatch for clients.""",
        diagram="""Microsoft Update --sync--> WSUS (SUSDB + content, 8530/8531)
                                |  approvals per group
        GPO points clients here |
     +--------------------------+---------------------------+
     v                          v                           v
  ring 0: test            ring 1: pilot              ring 2: prod batch A, then B
     verify ----------------> verify ------------------> verify, report compliance""",
        example="""Patch Tuesday: updates sync overnight. Ring 0 is approved the same day, ring 1 after three days without incidents, production the following week. One file server pair is split so that one node is always serving. A client that never shows up in WSUS has the right policy but a blocked port.

Illustrative output (not captured from a live system):

```bash
$ reg query HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate /v WUServer
    WUServer    REG_SZ    http://wsus01:8530
$ Test-NetConnection wsus01 -Port 8530
TcpTestSucceeded : False
$ Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 1
```

The policy arrived, so Group Policy is fine; the firewall between that subnet and WSUS is the problem. Report compliance from installed updates on the machine or WSUS status, not from "approved", which only means offered.""",
        commands="""Get-WsusComputer -ComputerTargetGroups 'Pilot'              # members of a ring
Get-WsusUpdate -Classification Security -Approval Unapproved -Status Needed | Approve-WsusUpdate -Action Install -TargetGroupName 'Pilot'
Invoke-WsusServerCleanup -DeclineSupersededUpdates -CleanupObsoleteUpdates -CleanupUnneededContentFiles
Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 5   # on a client
Get-WindowsUpdateLog                                        # merge client update traces into a log
Get-IISAppPool WsusPool                                     # on the WSUS server: is the pool running""",
        failures=(
            ("WSUS console shows connection errors and resets", "Check whether WsusPool has stopped and events for memory limit recycling", "Raise the WsusPool private memory limit, restart it and decline superseded updates"),
            ("Clients never appear in the console", "Read the WUServer policy value and test the port from the client", "Correct the policy URL or open port 8530 or 8531 to the server"),
            ("Cloned servers appear and disappear as one entry", "Compare the SusClientId registry value across the clones", "Reset the duplicate client ID and generalise templates with sysprep"),
            ("Content drive is full and downloads fail", "Check free space and the age of approved and superseded content", "Run the cleanup, limit products and languages and grow the volume"),
        ),
        real="""Patch compliance is an audited control: a percentage patched within a number of days by severity, with exceptions signed and dated. Change tickets name the ring, window and rollback. Before a window the automation snapshots the VM or confirms a backup; after it, monitoring checks services and a smoke test hits applications. Vulnerability scanners are the independent check, since they find missing patches the update server does not know about. Third-party software and Linux need their own pipelines, so the compliance dashboard merges WSUS or Azure Update Manager data with Ansible or Satellite reports.""",
        quiz=(
            ("What does approving an update in WSUS do?", "Makes it available to the chosen computer group", ("Installs it on every server immediately", "Reboots the targeted computers", "Removes older updates from clients"), "Install timing is set by client policy or orchestration."),
            ("Why patch redundant pairs in different batches?", "So one member keeps serving while the other restarts", ("WSUS can serve only one of them at a time", "Updates differ between identical servers", "It halves the download size"), "Redundancy is only useful if both are not down together."),
            ("What is the current status of WSUS?", "Deprecated but still supported", ("Removed from all server versions", "Replaced by DHCP options", "Available only in Azure"), "No new features are planned."),
        ),
    ),
    _P + "08-event-logs-and-performance-counters": Entry(
        explain="""Windows answers "what happened" with **event logs** and "what is it doing now" with **performance counters**. Troubleshooting a server means putting both on one timeline. (Database ideas such as indexes and query plans do not belong to this topic; the tools here are Event Viewer, `Get-WinEvent`, Performance Monitor and `logman`.)

#### Event logs

Providers write structured events to channels: System (drivers and services), Application, Security (auditing) and many under "Applications and Services Logs". Each event has a time, level, provider, ID and data fields. An ID is meaningful only together with its provider. Logs have a maximum size and overwrite the oldest, so evidence disappears. Filter at the source with `-FilterHashtable`, which is far faster than piping everything into `Where-Object`.

#### Performance counters

Counters are sampled values: processor time and queue length, available memory and paging, disk seconds per read and write, network bytes and errors. One sample means little; collect over time, compare with a baseline and look for the resource that saturates first. High disk latency with low CPU is a storage problem, however slow the application feels.

#### At scale

Forward events with Windows Event Forwarding or an agent to a SIEM, keep data collector sets for intermittent faults, and keep clocks synchronised or the timeline lies.""",
        diagram="""providers (kernel, services, apps) --> channels (.evtx, size capped, oldest overwritten)
                                            |  Get-WinEvent / forwarding / agent
counters (CPU, memory, disk, net) --sample--+--> central store --> alerts + dashboards
                                            |
                      one timeline:  14:02 disk latency up -> 14:03 service timeout event""",
        example="""A server "randomly" reboots. Event 41 (Kernel-Power) only says the system restarted without shutting down cleanly; 6008 gives the time of the unexpected shutdown. Neither names a cause, so look at what came just before.

Illustrative output (not captured from a live system):

```bash
$ Get-WinEvent -FilterHashtable @{LogName='System'; Id=41,6008,1001} -MaxEvents 3 | Format-Table TimeCreated, Id, ProviderName

TimeCreated           Id ProviderName
-----------           -- ------------
12/28/2026 2:14:09 AM 1001 Microsoft-Windows-WER-SystemErrorReporting
12/28/2026 2:13:58 AM   41 Microsoft-Windows-Kernel-Power
12/28/2026 2:13:51 AM 6008 EventLog
```

Event 1001 from system error reporting records a bugcheck code and dump path, so this was a crash rather than a power loss. Open the dump and check recent driver changes. With no 1001 and no dump, look at power, hardware management logs or the hypervisor.""",
        commands="""Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2; StartTime=(Get-Date).AddHours(-4)}   # recent critical and error
Get-WinEvent -ListLog Security | Select-Object MaximumSizeInBytes, LogMode, RecordCount   # how much history survives
wevtutil epl System C:\\Temp\\system.evtx                        # export before it is overwritten
Get-Counter '\\Processor(_Total)\\% Processor Time','\\Memory\\Available MBytes' -SampleInterval 5 -MaxSamples 12
Get-Counter '\\LogicalDisk(*)\\Avg. Disk sec/Read','\\LogicalDisk(*)\\Avg. Disk sec/Write'   # latency in seconds
logman query                                                    # running data collector sets""",
        failures=(
            ("The events for the incident are already gone", "Check log maximum size and the oldest record time", "Increase log size and forward events off the server"),
            ("Get-WinEvent says no events were found that match", "Confirm the channel, ID, time range and that auditing is enabled", "Widen the filter and enable the audit policy that produces the event"),
            ("Event 1102: the audit log was cleared", "Note the account in the event and correlate with change tickets", "Treat it as a security incident unless an approved change explains it"),
            ("Get-Counter fails with invalid counter path or missing counters", "Run Get-Counter -ListSet for the exact names on this system and language", "Rebuild the performance counter registry with lodctr /R"),
        ),
        real="""Every server ships events to a SIEM where security writes detections: repeated 4625 failures, new service installations (7045), privileged group changes. Operations collects counters with Azure Monitor, SCOM, or windows_exporter feeding Prometheus and Grafana, and alerts on sustained conditions rather than single spikes. Retention is set by audit requirements and costs real money, so noisy channels are filtered at the agent. During incidents the timeline joins these with hypervisor events, storage array latency and deployment times from CI, which usually points to the change that started it.""",
        quiz=(
            ("Why filter with -FilterHashtable rather than Where-Object?", "The filtering happens in the event log service, so it is much faster", ("Where-Object cannot read event properties", "It is the only way to read the Security log", "It also clears matching events"), "Less data is read and passed back."),
            ("What does event 41 from Kernel-Power prove?", "The system restarted without a clean shutdown", ("The power supply failed", "A named driver crashed", "An administrator rebooted it"), "It records the symptom, not the cause."),
            ("High Avg. Disk sec/Write with idle CPU suggests what?", "Storage latency", ("A memory leak", "Too few processors", "A DNS fault"), "The disk is the saturated resource."),
        ),
    ),
    _P + "09-hyper-v-and-nested-virtualization": Entry(
        explain="""Hyper-V is a type 1 hypervisor: once enabled it sits directly on the hardware, and the original Windows installation becomes the **root partition** that manages it. Guests reach disk and network through **VMBus** and synthetic drivers supplied by integration services, which is much faster than emulating old hardware.

#### Virtual hardware

Generation 2 VMs use UEFI, support Secure Boot and boot from SCSI; generation 1 is for older guests, and the generation cannot be changed later. Virtual switches are **external** (bridged to a physical adapter), **internal** (host and guests) or **private** (guests only). Dynamic memory adjusts a VM between a minimum and maximum.

#### Checkpoints and mobility

Production checkpoints use in-guest VSS or filesystem quiescing; standard checkpoints capture memory too. Neither is a backup, and long chains slow disks and consume space. Live migration moves running VMs; Hyper-V Replica copies a VM asynchronously to another site; failover clustering restarts VMs after a host failure.

#### Nested virtualization

It exposes the processor's virtualization extensions to a guest so that guest can run Hyper-V itself, useful for labs and some container isolation. It must be enabled per VM while it is off. Intel is supported from Server 2016, AMD from Server 2022. Nested guests also need MAC address spoofing or NAT for networking.""",
        diagram="""hardware (CPU with VT-x/AMD-V)
  Hyper-V hypervisor
   |-- root partition (Windows Server: management, physical drivers, vSwitch)
   |-- VM1 (VMBus -> synthetic disk and NIC)
   +-- VM2 [virtualization extensions exposed]
          Hyper-V inside VM2
             +-- nested VM  --> network via MAC spoofing on VM2's adapter, or NAT""",
        example="""A training host needs a VM that itself runs Hyper-V. Installing the role inside fails because the guest sees no virtualization extensions. Shut the VM down, expose them, allow spoofing and start.

Illustrative output (not captured from a live system):

```bash
$ Stop-VM lab01
$ Set-VMProcessor -VMName lab01 -ExposeVirtualizationExtensions $true
$ Set-VMNetworkAdapter -VMName lab01 -MacAddressSpoofing On
$ Start-VM lab01
$ Get-VMProcessor lab01 | Select-Object ExposeVirtualizationExtensions

ExposeVirtualizationExtensions
------------------------------
                          True
```

Give the nested host enough fixed memory: dynamic memory does not adjust a VM while it is running its own hypervisor. If the outer machine is itself a VM on VMware or a cloud, that platform must also expose hardware virtualization.""",
        commands="""Install-WindowsFeature Hyper-V -IncludeManagementTools -Restart   # needs hardware virtualization on in firmware
Get-VM | Select-Object Name, State, CPUUsage, MemoryAssigned, Generation
Get-VMSwitch                                       # switch type and bound adapter
Get-VMCheckpoint -VMName web01                     # old checkpoints to remove
Get-VMNetworkAdapter -VMName web01                 # which switch, spoofing setting
Get-VMReplication                                  # replica health
Measure-VM -VMName web01                           # after Enable-VMResourceMetering""",
        failures=(
            ("The virtual machine could not be started because the hypervisor is not running", "Check firmware virtualization settings, or the exposure setting if Hyper-V is nested", "Enable VT-x or AMD-V in firmware or expose virtualization extensions to the guest"),
            ("Not enough memory in the system to start the virtual machine", "Compare startup memory with free host memory", "Lower startup memory, stop idle VMs or add capacity"),
            ("Nested VM has no network", "Check MAC address spoofing on the outer VM's adapter", "Turn spoofing on or use a NAT switch inside the nested host"),
            ("Disk volume fills with avhdx files", "List checkpoints and their ages", "Remove old checkpoints through Hyper-V so they merge, keeping free space for the merge"),
        ),
        real="""Production Hyper-V runs in clusters with Cluster Shared Volumes, managed by System Center VMM, Windows Admin Center or PowerShell, with networking designed so migration, storage and tenant traffic do not starve each other. Host patching drains roles node by node. Backups use the Hyper-V VSS writer rather than checkpoints. Monitoring watches host memory pressure and storage latency, since oversubscription shows there first. Nested virtualization is kept to labs and CI runners, where it lets pipelines build and test VM images without dedicated hardware. Azure and Azure Local use the same hypervisor, so these concepts carry across.""",
        quiz=(
            ("Which setting lets a guest run its own hypervisor?", "ExposeVirtualizationExtensions on the VM processor", ("Dynamic memory on the VM", "A private virtual switch", "A production checkpoint"), "It must be set while the VM is off."),
            ("Which virtual switch type connects guests to the physical network?", "External", ("Internal", "Private", "Synthetic"), "External binds to a physical adapter."),
            ("Are checkpoints a backup?", "No, they depend on the parent disk on the same storage", ("Yes, they are full independent copies", "Yes, if they are production checkpoints", "Only on generation 2"), "Losing the storage loses both."),
        ),
    ),
    _P + "10-hybrid-identity-with-azure-ad": Entry(
        explain="""Most companies keep on-premises Active Directory and use cloud services too. **Hybrid identity** gives a person one account for both. The cloud directory, formerly Azure Active Directory, is now **Microsoft Entra ID**. It is not a domain controller in the cloud: it speaks OAuth, OpenID Connect and SAML rather than Kerberos and Group Policy.

#### Synchronisation

**Microsoft Entra Connect Sync** (a server on premises) or the lighter **Cloud Sync** agent copies users and groups from AD to Entra ID. AD stays the source of authority for synced objects, so their attributes are edited on premises. The default sync cycle is 30 minutes; password hashes sync much more often.

#### Where the password is checked

- **Password hash sync**: a hash of the AD hash is sent to the cloud, which authenticates. Simplest and survives an on-premises outage.
- **Pass-through authentication**: agents validate against AD.
- **Federation** (AD FS or another IdP): most control and most to operate.

#### Devices and security

Hybrid-joined devices are members of AD and registered in Entra ID, which enables single sign-on and Conditional Access based on the device. Treat the sync server as tier 0: it can change identities in both directories. Require MFA, and keep cloud-only emergency access accounts so a sync or federation failure cannot lock out every administrator.""",
        diagram="""HR system --> on-prem AD (source of authority)
                   |  Entra Connect / Cloud Sync  (users, groups, password hashes)
                   v
             Microsoft Entra ID --> Microsoft 365, SaaS apps (SAML / OIDC)
                   ^      |
 hybrid-joined PC -+      +--> Conditional Access: user + device + location -> MFA/allow/block""",
        example="""New users arrive in the cloud as `name@company.onmicrosoft.com` instead of their email address. Their on-premises UPN suffix is `corp.local`, which is not a verified domain in the tenant. Add the routable suffix in AD, change the UPNs for a pilot group and run a delta sync.

Illustrative output (not captured from a live system):

```bash
$ Get-ADUser jsmith | Select-Object UserPrincipalName
UserPrincipalName
-----------------
jsmith@corp.local
$ Set-ADUser jsmith -UserPrincipalName jsmith@example.com
$ Start-ADSyncSyncCycle -PolicyType Delta

 Result
 ------
Success
```

Before changing everyone, check what uses the old UPN: VPN, certificates and applications that match on it. On a device, `dsregcmd /status` should show both `AzureAdJoined : YES` and `DomainJoined : YES` for a hybrid join.""",
        commands="""Get-ADSyncScheduler                        # on the sync server: interval, staging mode, next run
Start-ADSyncSyncCycle -PolicyType Delta    # push recent changes now
Get-Service ADSync                         # sync service state
dsregcmd /status                           # device join state and single sign-on tokens
Get-ADForest | Select-Object UPNSuffixes   # suffixes available on premises
Get-ADUser -Filter "UserPrincipalName -like '*@corp.local'" | Measure-Object   # how many need changing""",
        failures=(
            ("Sync error AttributeValueMustBeUnique or a duplicate proxy address", "Read the export error and find both objects holding the value", "Make the attribute unique in AD and sync again"),
            ("Disabled or changed users are not updated in the cloud", "Check the scheduler, service state, staging mode and last successful sync", "Restart the service or take the server out of staging mode and run a cycle"),
            ("Objects are missing from the cloud", "Check OU and attribute filtering in the sync configuration", "Include the OU in sync scope"),
            ("Device shows domain joined but not Entra joined", "dsregcmd /status diagnostics and the service connection point", "Fix the service connection point and network access to the registration endpoints"),
        ),
        real="""The joiner-mover-leaver process is the real system: HR creates or ends a person, AD reflects it, sync carries it to Entra ID, and applications provision from there. Leaver handling also revokes cloud sessions, because disabling in AD waits for the next sync. Monitoring covers sync health, risky sign-ins and changes to privileged roles. A second sync server waits in staging mode for recovery. Cloud platforms rely on the same identities: engineers reach Azure, AWS through federation, Terraform Cloud and Kubernetes with Entra groups, so group design here decides who can change infrastructure everywhere.""",
        quiz=(
            ("Where do you edit the department of a synced user?", "In on-premises Active Directory", ("In Entra ID", "In both, and the newest wins", "On the user's device"), "AD is the source of authority for synced attributes."),
            ("Which sign-in method keeps working if on-premises servers are unreachable?", "Password hash synchronisation", ("Pass-through authentication", "Federation with AD FS", "NTLM"), "The cloud already holds what it needs to verify."),
            ("Why treat the sync server as tier 0?", "It can change identities in both directories", ("It stores all user files", "It runs the company DNS", "It holds the only copy of AD"), "Compromising it compromises the identity system."),
        ),
    ),
}
