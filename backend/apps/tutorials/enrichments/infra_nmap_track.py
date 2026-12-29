"""Nmap track: defensive scanning of an authorised estate."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-nmap-discover-hosts": Entry(
        explain="""Discovery answers "what is connected", which every other security control depends on. The sweep is only half the work; the other half is comparing the answer with what should be there.

#### What a sweep sends

On a directly attached Ethernet segment Nmap uses ARP requests, which hosts must answer to communicate at all, so local sweeps are very reliable. Across a router, a privileged scan sends ICMP echo, ICMP timestamp, a TCP SYN to 443 and a TCP ACK to 80, and any reply marks the host up. Without privileges it can only try TCP connections to 80 and 443. A quiet host behind a strict firewall can therefore be missed remotely and found locally.

#### Turning output into inventory

Record address, MAC address and vendor prefix (visible only on the local segment), reverse DNS name and time. Join these with other sources: DHCP leases, switch MAC tables, the virtualisation and cloud inventories, the CMDB. Each source misses something, and the disagreements are the findings: a device nobody owns, or a record for a machine that no longer exists.

#### Scope is a control

Write the permitted ranges and exclusions in files (`-iL`, `--excludefile`) that are reviewed like code, rather than typed from memory. Exclude fragile equipment such as older industrial controllers or medical devices until their owners have agreed a safe method. Tell the security operations team the source address and time window, so your sweep is not investigated as an attack and a real one is not dismissed as yours.""",
        diagram="""scope file + exclude file
        |
   nmap -sn  --(local: ARP)---> hosts on this segment
             --(routed: ICMP + TCP 443/80)---> hosts elsewhere
        |
   live list  <-- compare -->  inventory / DHCP / switch MAC tables
        |
   unknown device -> owner search -> quarantine or register""",
        example="""Monday's sweep of an authorised `10.10.10.0/24` returns one address the inventory does not contain. Do not scan it harder first. The MAC vendor says Raspberry Pi; the switch MAC table gives the port; the DHCP server gives the host name and lease time. The port is in a meeting room. Facilities confirms nobody installed anything, so the port is disabled, the device collected, and the finding records how it got on the network: no 802.1X on that port.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sn -iL scope.txt --excludefile exclude.txt -oA sweep-mon
Nmap scan report for 10.10.10.66
Host is up (0.0021s latency).
MAC Address: B8:27:EB:00:00:01 (Raspberry Pi Foundation)
Nmap done: 256 IP addresses (7 hosts up) scanned in 2.10 seconds
$ ip neigh show 10.10.10.66
10.10.10.66 dev eth0 lladdr b8:27:eb:00:00:01 REACHABLE
```

The lasting fix is not removing one Pi; it is port authentication plus a scheduled sweep that alerts on anything new.""",
        commands="""sudo nmap -sn -iL scope.txt --excludefile exclude.txt -oA sweep   # reviewed scope, all output formats
nmap -sL 10.10.10.0/24                        # list targets and reverse DNS without probing the hosts
sudo nmap -sn --reason 10.10.20.0/24          # why each host was judged up
sudo nmap -sn -PS22,443,3389 -PA80 10.10.20.0/24   # extra probes for routed segments
ndiff sweep-last.xml sweep.xml                # hosts that appeared or vanished
ip neigh                                      # MAC addresses of local neighbours""",
        failures=(
            ("A known server does not appear in a routed sweep", "Run with --reason and check firewall rules between scanner and target", "Add TCP discovery probes for ports the server really offers or scan from its segment"),
            ("Every address in the range appears up", "Reasons shown: often a firewall or proxy ARP answering for all", "Verify with a port scan and move the scanner past the answering device"),
            ("No MAC addresses in the results", "Whether the targets are across a router", "Sweep from inside the segment or read the switch and router tables"),
            ("The security team raises an incident during your sweep", "Their alert source address and the announced window", "Announce scans in advance from a fixed, documented scanner host"),
        ),
        real="""Discovery runs on a schedule from dedicated scanner hosts in each network zone, built by Ansible, with XML results shipped to storage and compared by a pipeline. New addresses open tickets for the owning team, matched against NetBox or the CMDB, DHCP, vCenter and cloud APIs. Cloud estates are better inventoried from the provider API than by sweeping, and provider rules apply to scanning there. 802.1X or NAC stops unknown devices joining, and the sweep verifies that it does. The SIEM allow-lists the scanner's address only for the agreed window, so scanning from that address at other times still alerts.""",
        quiz=(
            ("Why is a sweep on the local segment more reliable than across a router?", "Hosts must answer ARP to communicate at all", ("Local scans send more retries", "Routers rewrite replies as down", "ICMP is faster locally"), "ARP cannot be filtered without losing connectivity."),
            ("A device appears that no inventory lists. What comes first?", "Identify its owner and physical location", ("Run every vulnerability script against it", "Delete its DHCP lease and close the task", "Add it to the inventory as approved"), "Ownership decides what happens next."),
            ("What is nmap -sL useful for?", "Listing targets and names without probing hosts", ("Scanning all ports slowly", "Listing open sockets locally", "Loading scripts"), "It checks your scope before anything is sent to targets."),
        ),
    ),
    "track-nmap-all-ports": Entry(
        explain="""By default Nmap scans the 1,000 most frequently open TCP ports, not ports 1 to 1000. The other 64,535 are untouched, and services are free to listen on any of them. A full scan with `-p-` closes that gap for TCP. UDP is a separate scan (`-sU`) and much slower, so choose UDP ports deliberately.

#### Reading states

**Open** means something accepted. **Closed** means the host answered that nothing listens. **Filtered** means probes got no useful answer, usually a firewall dropping them. Closed and filtered tell you different things about your defences: a sea of closed ports on a server that should be firewalled means the host firewall is not doing its job.

#### Making full scans practical

On a healthy LAN, `-T4` is reasonable. Over slower links set `--max-rate` and accept the time. Scan in groups overnight, and use `--open` to keep reports readable.

#### From finding to fix

An open port is a question: which process, who owns it, should the network reach it? Answer on the host with `ss -ltnp`. The remedy is usually one of three: stop the service, bind it to 127.0.0.1 or an internal address, or restrict it with the host firewall or security group. Then rescan from the same place to prove it. Compare against an approved list per server role so the next unexpected listener is noticed automatically rather than by luck.""",
        diagram="""default scan:  [ 1000 common ports ]            6379 may be outside what you checked
full scan:     [ 1 ........................ 65535 ]
open port -> ss -ltnp on host -> process + owner
          -> stop | bind to loopback | firewall -> rescan to confirm""",
        example="""A full scan of web01 shows 22, 80, 443 as approved and 6379 open: Redis. On the host, `ss` shows it bound to `0.0.0.0`, installed by a developer as a cache. The application connects over localhost, so binding to loopback removes exposure without breaking anything. Also check for signs of use before closing the ticket: an exposed Redis without authentication allows anyone to read and change data.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -p- -T4 --open -oA web01-full 10.10.10.10
PORT     STATE SERVICE
22/tcp   open  ssh
80/tcp   open  http
443/tcp  open  https
6379/tcp open  redis
$ sudo ss -ltnp | grep 6379
LISTEN 0 511 0.0.0.0:6379 0.0.0.0:* users:(("redis-server",pid=812,fd=6))
```

Set `bind 127.0.0.1` in `redis.conf`, keep protected mode on, restart in an agreed window, and rescan. The service name in Nmap's table comes from a port list unless `-sV` was used, so confirm the product before reporting it.""",
        commands="""sudo nmap -p- -T4 --open -oA full 10.10.10.10   # every TCP port, only open ones listed
sudo nmap -sU -p 53,123,161,500 10.10.10.10     # the UDP services worth checking
sudo nmap -sV -p 6379 10.10.10.10               # confirm what actually answers
sudo nmap -p- --reason 10.10.10.10              # why each state was chosen
sudo ss -ltnp                                   # on the host: listener and owning process
sudo firewall-cmd --list-all                    # or: sudo nft list ruleset""",
        failures=(
            ("Full scan takes hours and shows mostly filtered", "Packet loss and firewall drop behaviour", "Set a sensible rate and schedule it, or scan from nearer the target"),
            ("Port is open in the scan but ss shows nothing", "NAT, load balancer or a container publishing the port", "Trace the forwarding rule or container port mapping to the real listener"),
            ("Host shows all ports closed although services run", "Bind addresses with ss", "Scan the address the service is bound to and confirm the intended exposure"),
            ("The exposed service returns after the next deployment", "Configuration management and container definitions", "Fix the bind address in code so the pipeline stops reintroducing it"),
        ),
        real="""Each server role has an approved port list kept in Git next to the Ansible role or Terraform security group that opens them, so scan, firewall and documentation share one source. A scheduled pipeline runs full scans, uses ndiff against the last result and raises a ticket only for changes or unapproved ports. Container hosts need special care: Docker publishes ports with its own firewall rules that can bypass a simple host firewall configuration, so verify from outside. Kubernetes NodePort services appear in the 30000 to 32767 range by default. Findings are closed by rescan evidence, not by a comment saying fixed.""",
        quiz=(
            ("Which ports does a default Nmap TCP scan check?", "The 1000 most common ones", ("Ports 1 to 1000", "All 65535", "Only those below 1024"), "The list is by frequency, not number."),
            ("The service must only be used by the local application. Best fix?", "Bind it to the loopback address", ("Change it to a random high port", "Hide the banner", "Add a longer host name"), "Moving a port does not remove exposure."),
            ("What does -sV add to a port result?", "It probes the service to identify it rather than guessing by number", ("It scans UDP as well", "It skips host discovery", "It lists local processes"), "Port numbers are only a hint."),
        ),
    ),
    "track-nmap-certificate-audit": Entry(
        explain="""A TLS certificate has a validity period. Once it passes, clients refuse the connection or, worse, users learn to click through warnings. The usual cause is not ignorance of expiry but not knowing the certificate exists: an admin port, an old listener on 8443, an internal API.

#### How the script sees it

`ssl-cert` performs a TLS handshake and prints what the server presents: subject, subject alternative names, issuer, key type and size, and validity dates. It reads the presented leaf certificate; it does not by itself prove that the chain is trusted or that the name matches. `ssl-enum-ciphers` lists offered protocol versions and cipher suites, flagging old protocols such as TLS 1.0 and 1.1.

#### Server name indication

One address can serve different certificates depending on the requested name. Scanning by IP may show a default certificate rather than the one users get. Scan by host name, or set the name with the `tls.servername` script argument, and confirm with `openssl s_client -servername`.

#### Automate renewal, monitor anyway

ACME clients (certbot, cert-manager) renew automatically, but renewal can fail quietly, and a renewed file is useless until the server reloads it. Check the certificate actually served on the wire, not the file on disk. Alert with enough notice to renew by hand, for example 30 days and again at 7. Include intermediate certificates: a missing intermediate breaks some clients and not others.""",
        diagram="""scanner --ClientHello (SNI: portal.example.com)--> :443  -> cert A (valid)
scanner --ClientHello----------------------------> :8443 -> cert B (expired)
                                                        |
                        inventory -> owner -> renew -> reload -> rescan""",
        example="""The scan of portal01 shows a good certificate on 443 and an expired one on 8443. The second listener is an old management interface still used by a batch job that ignores certificate errors, which is why nobody complained and why it is dangerous: that job would accept an impostor too. Ticket the owner to renew, reload, and fix the job to verify certificates.

Illustrative output (not captured from a live system):

```bash
$ nmap -p 8443 --script ssl-cert portal.example.com
8443/tcp open  https-alt
| ssl-cert: Subject: commonName=portal.example.com
| Issuer: commonName=Example Internal CA
| Not valid before: 2025-01-10T00:00:00
|_Not valid after:  2026-01-10T00:00:00
$ echo | openssl s_client -connect portal.example.com:8443 -servername portal.example.com 2>/dev/null | openssl x509 -noout -enddate
notAfter=Jan 10 00:00:00 2026 GMT
```

Two tools agreeing removes doubt about SNI or a proxy in between. After renewal, run the same commands again: a new file on disk with an unreloaded process still serves the old date.""",
        commands="""nmap -p 443,8443,636,993 --script ssl-cert -iL tls-hosts.txt -oX certs.xml   # sweep for certificates
nmap -p 443 --script ssl-enum-ciphers portal.example.com     # protocol versions and ciphers offered
nmap -p 443 --script ssl-cert --script-args tls.servername=shop.example.com 10.10.10.80   # choose the SNI name
openssl s_client -connect host:443 -servername host -showcerts </dev/null   # full chain as served
openssl x509 -in cert.pem -noout -enddate -subject      # inspect the file on disk
openssl x509 -in cert.pem -checkend 2592000 -noout      # non-zero exit if it expires within 30 days""",
        failures=(
            ("Browser says certificate expired although a new one was installed", "Compare the served date with the file date", "Reload or restart the service that holds the old certificate"),
            ("Scan shows a different certificate from what users see", "Server name used in the handshake and any load balancer", "Scan by the public name and check every endpoint behind it"),
            ("Some clients fail with unable to get local issuer certificate", "Chain shown by openssl s_client -showcerts", "Serve the intermediate certificates with the leaf"),
            ("Automatic renewal stopped weeks ago unnoticed", "ACME client logs and the served expiry date", "Repair the challenge path or credentials and alert on days remaining"),
        ),
        real="""Certificate expiry is monitored continuously, commonly with the Prometheus blackbox exporter and its earliest certificate expiry metric, while periodic Nmap sweeps find endpoints nobody registered. Issuance is automated: cert-manager in Kubernetes, ACME on load balancers, or an internal CA such as Active Directory Certificate Services or Vault's PKI engine. Ansible deploys and reloads. Internal CA roots are distributed to clients by group policy or configuration management so nobody needs to disable verification. Each certificate has an owning team in the inventory, and the ticket is raised to them well before expiry, not to whoever happens to be on call.""",
        quiz=(
            ("Why check the served certificate rather than the file on disk?", "The running process may still hold the old one", ("Files cannot be read", "The file shows no dates", "Nmap edits the file"), "Clients see what is served."),
            ("Why can scanning by IP show the wrong certificate?", "The server chooses by the name sent in the handshake", ("IP scans use UDP", "Certificates are bound to MAC addresses", "Port numbers change"), "This is server name indication."),
            ("A job ignores certificate errors. What is the real risk?", "It would accept an impostor server", ("It runs more slowly", "It renews certificates twice", "It exposes the scanner"), "Verification is what authenticates the server."),
        ),
    ),
    "track-nmap-targeted-vulnerability-check": Entry(
        explain="""When an advisory lands, the question is narrow: which of our systems are affected? A single, well-understood script against authorised targets answers it with far less risk than running every vulnerability script against everything.

#### Know the script before running it

NSE scripts carry categories. `safe` scripts are not expected to crash services or misuse them; `intrusive`, `dos`, `exploit` and `brute` can. `--script-help` shows the categories and arguments, and the source is readable Lua. Note that `vuln` is a category that includes intrusive tests, so `--script vuln` is not a harmless inventory step.

#### The example: MS17-010

This is a remote code execution flaw in SMBv1, patched by Microsoft in 2017 and used by the WannaCry worm. `smb-vuln-ms17-010` connects to SMB and checks how the server responds, without exploiting it. The real remediation is to patch and to remove SMBv1, and to stop SMB crossing zones where it has no business.

#### Interpreting results

A VULNERABLE report is strong evidence: confirm the patch level with the system owner. No script output is **not** proof of safety: the script may not have run because the port was filtered, SMBv1 was disabled, or an error occurred (`-d` shows why). Say what you tested, from where and when. Combine with authenticated scanning or configuration management, which read the installed version directly and are more accurate than network probing.""",
        diagram="""advisory -> which service/port? -> authorised target list
        -> one script (check categories) -> result
              VULNERABLE -> isolate / patch / disable feature -> rescan
              no output  -> did it run? (-d, port state) -> verify on host""",
        example="""An audit asks whether any file server still accepts the MS17-010 flaw. Scope: the server subnet, TCP 445, approved window. `fs01` reports VULNERABLE. It runs a legacy application that needs a vendor before patching, so the immediate control is a firewall rule allowing 445 only from the application server, plus disabling SMBv1 if the application allows it. The ticket carries an owner and date for the patch, and the rescan is scheduled.

Illustrative output (not captured from a live system):

```bash
$ nmap --script-help smb-vuln-ms17-010 | head -3
smb-vuln-ms17-010
Categories: vuln safe
$ sudo nmap -p 445 --script smb-vuln-ms17-010 10.10.10.30 -oA ms17
PORT    STATE SERVICE
445/tcp open  microsoft-ds
| smb-vuln-ms17-010:
|   VULNERABLE:
|   Remote Code Execution vulnerability in Microsoft SMBv1 servers (ms17-010)
|_    State: VULNERABLE
```

On the Windows host the owner confirms with PowerShell: `Get-SmbServerConfiguration | Select EnableSMB1Protocol`.""",
        commands="""nmap --script-help smb-vuln-ms17-010            # categories and what it does
sudo nmap -p 445 --script smb-vuln-ms17-010 -iL smb-hosts.txt -oA ms17   # targeted check of an agreed list
sudo nmap -p 445 --script smb-protocols 10.10.10.30          # which SMB dialects are offered
sudo nmap -p 445 --script smb-vuln-ms17-010 -d 10.10.10.30   # why a script gave no output
nmap --script-updatedb                          # after adding scripts
# on Windows, PowerShell
Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 5""",
        failures=(
            ("Script prints nothing at all", "Port state and debug output", "Treat the host as untested and verify its patch level directly"),
            ("A service crashed during the scan", "Script categories and arguments used", "Restrict runs to reviewed safe scripts and test on a spare system first"),
            ("Host still vulnerable after patching was reported", "Whether the server rebooted and which update applied", "Complete the reboot or correct update and rescan"),
            ("Vulnerable host cannot be patched this month", "Who needs to reach the service", "Restrict access with firewall rules and record a dated risk exception"),
        ),
        real="""Vulnerability management combines an authenticated scanner (Tenable, Qualys, Rapid7 or OpenVAS) with patch tooling such as WSUS, Intune, SCCM or Ansible, and Nmap is the quick independent check when an advisory breaks or a fix needs proving from the network. Every run has an authorisation record, scope and window, and the SOC knows the source. Findings become tickets with severity, owner and due date by policy; known-exploited flaws jump the queue. Network segmentation limits spread while patching catches up, and exceptions expire rather than living forever. After remediation the same command is rerun and attached to the ticket.""",
        quiz=(
            ("The script gave no output. What can you claim?", "Nothing yet: confirm that it ran and check the host", ("The host is patched", "SMB is not installed", "The host is offline"), "Absence of output is not evidence of safety."),
            ("Why avoid --script vuln against production by habit?", "The category includes intrusive checks that can disrupt services", ("It only works on Linux", "It requires internet access for every script", "It deletes scan output"), "Choose reviewed scripts."),
            ("A vulnerable server cannot be patched yet. What is the right interim step?", "Restrict who can reach the service and record the exception", ("Stop scanning that host", "Lower the severity to informational", "Change its host name"), "Reduce exposure while the fix is scheduled."),
        ),
    ),
}
