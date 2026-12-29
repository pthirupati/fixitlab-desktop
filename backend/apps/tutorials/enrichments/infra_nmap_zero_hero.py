"""Nmap: zero to hero. Defensive scanning of networks you own or are authorised to test."""
from __future__ import annotations

from .entry import Entry

_P = "nmap-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-host-discovery-and-port-scanning": Entry(
        explain="""Nmap answers two separate questions: which addresses have a live host, and which ports on each accept connections. Scan only systems you own or have written permission to test.

#### Phase 1: host discovery

Before port scanning, Nmap checks that a target is up, so it does not spend minutes on empty addresses. On the local segment it uses ARP. Across routers a privileged run sends ICMP echo, ICMP timestamp, TCP SYN to 443 and TCP ACK to 80. `-sn` stops after this phase. `-Pn` skips it and treats every target as up, which is right when you know a host exists but it ignores probes, and wasteful across a large empty range.

#### Phase 2: port scanning

With root, the default is a **SYN scan** (`-sS`): send SYN, and a SYN/ACK means open, after which Nmap resets instead of completing the connection. A RST means closed. Silence after retries, or certain ICMP errors, means **filtered**. Without root, `-sT` asks the operating system to make full connections, which applications are more likely to log. **UDP** (`-sU`) has no handshake: silence means `open|filtered`, and hosts rate-limit ICMP errors, so UDP scans are slow.

By default 1,000 common ports are scanned per protocol; `-F` scans 100, `-p-` all, and `-p 22,80,8000-8100` chooses. A port state describes what the scanner saw from **its** position. The same server looks different from the internet, the office and the next rack, so record where you scanned from.""",
        diagram="""targets -> [discovery: ARP | ICMP + TCP 443/80] -> live hosts
                                                       |
          SYN ----> port     SYN/ACK = open   (scanner sends RST)
                             RST     = closed
                             nothing = filtered""",
        example="""After a firewall change you must confirm that the database server offers only SSH and PostgreSQL to the application subnet. Scan from a host in that subnet, since that is the rule being tested. Port 5432 open and 22 filtered is correct if only the admin subnet may SSH. Then repeat from the admin subnet, where 22 should be open and 5432 filtered. Two vantage points prove the policy; one proves half of it.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sS -p 22,5432,6379 --reason 10.20.0.15
PORT     STATE    SERVICE    REASON
22/tcp   filtered ssh        no-response
5432/tcp open     postgresql syn-ack ttl 63
6379/tcp closed   redis      reset ttl 63
```

The third line is a finding about the firewall: 6379 is closed rather than filtered, so the probe reached the host. Nothing listens today, but anything that starts there tomorrow is immediately reachable. The intended policy was default deny, so fix the rule, not just note that nothing is open.""",
        commands="""sudo nmap -sn 10.0.1.0/24                     # who is there, no port scan
sudo nmap 10.0.1.20                           # top 1000 TCP ports
sudo nmap -p- --open 10.0.1.20                # every TCP port, open only
sudo nmap -sU -p 53,123,161 10.0.1.20         # selected UDP services
sudo nmap -Pn -p 443 --reason 10.0.1.30       # host ignores discovery; show the evidence
nmap -sT -p 80,443 10.0.1.20                  # connect scan, no root needed""",
        machine="nmap-all-ports",
        run=("nmap 10.10.10.10",),
        failures=(
            ("Note: Host seems down. If it is really up, but blocking our ping probes, try -Pn", "Confirm the address and that the path permits any discovery probe", "Use -Pn for that known host or add discovery probes for an open port"),
            ("You requested a scan type which requires root privileges", "The user running Nmap", "Run with sudo or use a connect scan with -sT"),
            ("UDP results are all open|filtered", "Whether any reply was received for those ports", "Add -sV to send protocol probes and confirm on the host"),
            ("Results differ between two machines", "Source network and the firewall rules that apply to each", "Record the vantage point and scan from the position the question is about"),
        ),
        real="""Network and security teams scan to verify what firewalls, security groups and host rules actually do, because configuration and reality drift. Terraform defines cloud security groups and Ansible host firewalls; a pipeline then scans from a fixed runner and fails if an unapproved port appears. Results go next to the change ticket as evidence. Intrusion detection will notice scans, so the SOC is told the source and window. Prometheus blackbox probes cover the opposite question continuously, whether approved ports still answer, while Nmap covers whether anything else does.""",
        quiz=(
            ("What does a filtered port tell you?", "Probes got no usable answer, typically because something drops them", ("Nothing listens but the host answered", "The service accepted and closed", "The port is open to root only"), "Closed means the host replied with a reset."),
            ("When is -Pn appropriate?", "A known host is up but does not answer discovery probes", ("To make a large empty range faster", "To scan without sending any packets", "To avoid needing authorisation"), "It skips discovery and scans regardless."),
            ("Why does a SYN scan not complete the handshake?", "A SYN/ACK already shows the port is open", ("The kernel forbids full connections", "Completing it would close the port", "It only works over UDP"), "Nmap resets the half-open connection."),
        ),
    ),
    _P + "02-service-and-version-detection": Entry(
        explain="""A port number is a convention, not a guarantee. SSH can run on 443, and a "http-alt" label may be anything. `-sV` asks the service itself.

#### How it works

For each open port Nmap first listens for a greeting, since protocols such as SSH and SMTP speak first. If nothing arrives, it sends probes from `nmap-service-probes`, chosen by port and likelihood, and matches replies against patterns that yield product, version, sometimes operating system and a CPE identifier. Over TLS it negotiates the session and probes inside it, reporting `ssl/http`. If replies match nothing it prints a fingerprint you can submit upstream.

`--version-intensity` runs from 0 to 9 (default 7): higher tries more, rarer probes. `--version-light` is intensity 2 and `--version-all` is 9.

#### Trusting the answer

A banner is what the server chooses to say. It can be changed, hidden, or misleading: Linux distributions **backport** security fixes without changing the upstream version number, so "OpenSSH 8.7" on an enterprise distribution may be fully patched. Treat a version-based vulnerability match as a lead and confirm with the package manager (`rpm -q --changelog`, `apt changelog`). `tcpwrapped` means the handshake completed and the connection closed before the service said anything, often access control. A trailing question mark means Nmap is guessing from the port table. Version probes send real data, so they can upset fragile devices; scope them accordingly.""",
        diagram="""open port
   |-- wait for banner ----------> match? -> product/version
   |-- send probes (by port) ----> match? -> product/version
   |-- TLS detected -> handshake -> probe inside -> ssl/...
   '-- no match -> "service?" + fingerprint""",
        example="""An inventory task must list web server versions on the DMZ. `-sV` shows nginx on 443 and, on 8443, an application server nobody listed. The first reports a version that a scanner feed calls vulnerable. Check the host before raising an emergency: the distribution package changelog shows the CVE fixed in the backported release, so the finding closes as a false positive with evidence. The unlisted 8443 service is the real item.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sV -p 22,443,8443 10.0.2.10
PORT     STATE SERVICE  VERSION
22/tcp   open  ssh      OpenSSH 8.7 (protocol 2.0)
443/tcp  open  ssl/http nginx 1.20.1
8443/tcp open  ssl/http Apache Tomcat 9.0.50
$ rpm -q --changelog nginx | grep -m3 CVE
```

The changelog lines name the CVE identifiers the vendor patched. Keep that output with the ticket, so the same false positive is not reopened every week.""",
        commands="""sudo nmap -sV 10.0.2.10                          # versions on the common ports
sudo nmap -sV --version-all -p 8443 10.0.2.10    # try every probe on a stubborn port
sudo nmap -sV --version-light -iL dmz.txt -oX dmz.xml   # quicker sweep for inventory
sudo nmap -sV --reason -p 1-10000 10.0.2.10      # evidence for each state
ss -ltnp                                         # on the host: which process owns the port
rpm -q --changelog openssh-server | grep -m5 CVE   # backported fixes (Debian: apt changelog openssh-server)""",
        machine="nmap-certificate-audit",
        run=("nmap -sV -p 8443 10.10.10.80",),
        failures=(
            ("Service shown as tcpwrapped", "Server-side access lists and whether the source address is permitted", "Scan from an allowed address or inspect the service on the host"),
            ("Version detection reports an old version that was patched", "Distribution package changelog and advisory", "Record the backport evidence and close the false positive"),
            ("Scan with -sV takes very long on one host", "Number of open ports and unrecognised services", "Limit the ports or lower the version intensity"),
            ("A device stops responding during version scans", "Device logs and which probe port was hit", "Exclude that device class and inventory it by another method"),
        ),
        real="""Service data feeds the asset inventory and vulnerability process: XML output is parsed into a database keyed by host and port, joined to package data collected by Ansible or an agent, which is more reliable than banners. Hiding versions (nginx `server_tokens off`) reduces casual information but is not patching. When a new advisory appears, the stored inventory gives a first list in minutes, and a targeted rescan confirms it. Images built in CI are scanned for packages before deployment, so network version detection mostly finds things that bypassed the pipeline, which is exactly why it is worth running.""",
        quiz=(
            ("Why can a version banner suggest a vulnerability that is not there?", "Distributions backport fixes without raising the version", ("Nmap always rounds versions down", "Banners are generated by the scanner", "TLS changes the version number"), "Confirm with the package changelog."),
            ("What does -sV do that a plain port scan does not?", "Sends probes and matches replies to identify the software", ("Guesses from the port number only", "Logs in with default passwords", "Scans the other transport protocol"), "It talks to the service."),
            ("What does the service name tcpwrapped indicate?", "The connection opened and closed before any service data", ("The service uses TLS", "The port is filtered", "The host is a proxy"), "Access control is a common reason."),
        ),
    ),
    _P + "03-os-fingerprinting": Entry(
        explain="""Different TCP/IP stacks answer unusual or ambiguous packets in slightly different ways. `-O` sends a fixed set of TCP, UDP and ICMP probes, measures replies (initial window size, TCP option order, TTL behaviour, sequence number generation and more) and compares the result with a database of known signatures.

#### What it needs

Raw sockets, so root or administrator. Best accuracy when the host has at least one open and one closed TCP port, because closed-port replies are informative. `--osscan-limit` skips hosts that lack that, saving time on large ranges; `--osscan-guess` prints near matches with a percentage.

#### What it really tells you

The result is the behaviour of whatever answered. Through NAT, a load balancer or a proxy you may fingerprint the middle box. Virtualisation and firewalls alter packets. A match for a kernel range does not identify a distribution or patch level; Linux distributions share kernels that look alike.

So use it to classify: server, network device, printer, embedded controller. That classification matters in inventory because it decides ownership and which further tests are safe. Confirm with better sources when it matters: SNMP sysDescr, the service banners, hypervisor or cloud metadata, or a login that reads `/etc/os-release`. `-A` combines `-O`, `-sV`, default scripts and traceroute; convenient on one host, heavy and intrusive across a network.""",
        diagram="""probes (TCP to open + closed port, UDP to closed port, ICMP)
          |
       replies -> fingerprint (window, options, TTL, ISN ...)
          |
     nmap-os-db match -> "Linux 5.X" (guess, with accuracy)
          |
     confirm: SNMP / banner / hypervisor / os-release""",
        example="""A sweep finds an unidentified host at `10.0.5.40`. `-O` reports an embedded Linux with low confidence; port 80 serves a login page for a power distribution unit. The two together point to a PDU on the wrong VLAN. SNMP with the site's read credentials confirms the model. The action is to move it to the management network, not to keep probing.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -O --osscan-guess 10.0.5.40
PORT    STATE SERVICE
80/tcp  open  http
443/tcp open  https
Device type: general purpose
Aggressive OS guesses: Linux 3.2 - 4.9 (93%), ...
No exact OS matches for host (test conditions non-ideal).
$ snmpget -v3 -l authPriv -u monitor -a SHA -A "$AUTH" -x AES -X "$PRIV" 10.0.5.40 1.3.6.1.2.1.1.1.0
```

`1.3.6.1.2.1.1.1.0` is sysDescr, a text description supplied by the device itself. Note the honest last line from Nmap: conditions were not ideal. Record the classification with its confidence rather than as a fact.""",
        commands="""sudo nmap -O 10.0.5.40                                  # fingerprint one host
sudo nmap -O --osscan-guess 10.0.5.40                   # show near matches with percentages
sudo nmap -O --osscan-limit -iL servers.txt -oA osscan  # skip hosts unlikely to give a result
sudo nmap -A -p 22,80,443 10.0.5.41                     # OS, versions, default scripts, traceroute
cat /etc/os-release && uname -r                         # ground truth when you can log in
sudo virt-what                                          # is the host virtual, and which platform""",
        failures=(
            ("No exact OS matches for host", "Whether an open and a closed port were both reachable", "Treat it as unknown and confirm through SNMP, banners or a login"),
            ("Result names a firewall or load balancer instead of the server", "Traceroute and the network path", "Scan from behind the middle device or use host inventory"),
            ("TCP/IP fingerprinting requires root privileges", "The account running the scan", "Run the scan with sudo on the authorised scanner host"),
            ("Legacy device misbehaves after an OS scan", "Device class and vendor guidance", "Exclude fragile equipment and identify it passively"),
        ),
        real="""OS classification helps route findings: Windows hosts to the desktop or Windows team, Linux to platform, network gear to network. Mature inventories take the operating system from agents, AD computer objects, vCenter tools data and cloud APIs, and use Nmap only for what those miss. Passive sources such as DHCP option fingerprints in NAC systems classify devices without sending probes, important on operational technology networks. Unsupported operating systems found this way feed a lifecycle plan (RHEL with Leapp upgrades, Windows Server migrations), and anything nobody can upgrade is segmented and monitored.""",
        quiz=(
            ("Why does a closed port help OS detection?", "Replies from closed ports reveal stack-specific behaviour", ("Closed ports run a banner service", "It allows the scan to run without root", "It disables the firewall"), "Both open and closed responses are compared."),
            ("How should an OS guess of 93 percent be recorded?", "As a probable classification to confirm", ("As the confirmed operating system", "As proof of the patch level", "As evidence the host is vulnerable"), "It is pattern matching, not inventory."),
            ("What can make -O describe the wrong machine?", "A NAT device or load balancer answering in front", ("A long host name", "An IPv4 address with a zero", "Using XML output"), "The probes reach whatever replies."),
        ),
    ),
    _P + "04-nse-scripts-and-automation": Entry(
        explain="""The Nmap Scripting Engine runs Lua scripts against hosts and ports that the scan found. A script declares rules saying when it applies, so `ssl-cert` runs only where TLS is plausible.

#### Selecting scripts

`-sC` runs the `default` category. `--script` accepts names, categories, wildcards and boolean expressions such as `"default and safe"` or `"http-* and not intrusive"`. Arguments go in `--script-args`. `--script-help` describes a script before you run it.

Categories matter for risk: `safe`, `discovery` and `version` are generally mild; `intrusive`, `brute`, `dos`, `exploit` and `fuzzer` can lock accounts or crash services. Note that `default` is not identical to `safe`: some default scripts are classed intrusive. Some scripts in the `external` category send information about your targets to third parties, which your authorisation may not allow.

#### Automation

Scripting a scan means fixed inputs and machine-readable outputs: a reviewed target file, an explicit script list (never a broad category that changes when Nmap is upgraded), XML output, and a timestamped name. Parse XML, not the human text. Exit status shows whether Nmap ran, not whether it found something, so the decision logic belongs in your parser. Pin the Nmap version on the runner so results are comparable, and review new scripts like any code: they run with the scanner's privileges.""",
        diagram="""cron / CI runner
   |  targets.txt + excludes (from Git)
   v
nmap --script <explicit list> -oX result.xml
   |
 parser -> compare with last run -> new findings -> ticket -> owner""",
        example="""The team wants a weekly check that internal web servers have valid certificates and do not allow old TLS. Two named scripts do it. A short parser reads the XML and raises a ticket when expiry is within 30 days or TLSv1.0 appears. Run it from a scheduled pipeline with the target list in Git, so adding a server is a reviewed change.

Illustrative output (not captured from a live system):

```bash
$ nmap --script "ssl-cert and safe" --script-help | head -2
$ sudo nmap -p 443,8443 --script ssl-cert,ssl-enum-ciphers -iL web.txt -oX tls.xml
$ xmllint --xpath 'count(//host)' tls.xml
12
$ grep -c 'TLSv1.0' tls.xml
3
```

The `grep` is only a quick look; several matches can come from one server. For the real job, walk the XML: each `port` element holds `script` elements with structured `elem` and `table` children. Handle the case where a host was down, otherwise a missing server reads as a clean one. Alert on "expected 14 hosts, scanned 12".""",
        commands="""nmap --script-help "ssl-*"                       # what would run and its categories
sudo nmap -sC -p 80,443 10.0.3.10                 # default scripts on two ports
sudo nmap -p 443 --script ssl-cert,ssl-enum-ciphers 10.0.3.10
sudo nmap --script "safe and discovery" -p 445 10.0.3.20      # combine categories
sudo nmap -p 80 --script http-title,http-security-headers -iL web.txt -oX http.xml
ls /usr/share/nmap/scripts | wc -l                # scripts installed with this version""",
        machine="nmap-certificate-audit",
        run=("nmap -p 443,8443 --script ssl-cert,http-title 10.10.10.80",),
        failures=(
            ("NSE: failed to initialize the script engine", "The script name and the error line that follows", "Correct the name or run --script-updatedb after adding a script"),
            ("A script produced no output for a host", "Port state and run with -d", "Scan the right port and treat missing output as not tested"),
            ("User accounts locked after a scan", "Which categories were selected", "Exclude brute and intrusive scripts from unattended jobs"),
            ("Nightly comparison reports many changes after an upgrade", "Nmap version on the runner", "Pin the version and script list and set a new baseline deliberately"),
        ),
        real="""Scheduled scanning runs from a hardened runner (Jenkins, GitLab or cron managed by Ansible) with its own service account, scope in Git and output in object storage with access control, because scan results are a map of weaknesses. Findings become tickets through the ticket API, deduplicated by host, port and script so the same issue does not reopen weekly. The pipeline exports simple metrics such as hosts scanned and findings open to Prometheus, and alerts if the job did not run. Certificates found here are then monitored continuously by blackbox probes.""",
        quiz=(
            ("What does -sC run?", "The default script category", ("Every installed script", "Only safe scripts", "Version probes only"), "It equals --script=default."),
            ("Why list scripts explicitly in an automated job?", "Category contents can change between releases", ("Categories cannot be used with XML", "Named scripts need no root", "It makes scripts run offline"), "Explicit lists keep runs predictable."),
            ("A script gives no output for a server. How should automation treat it?", "As not tested, and report it", ("As compliant", "As vulnerable", "As a deleted server"), "Silence is not a pass."),
        ),
    ),
    _P + "05-firewall-and-ids-evasion-basics": Entry(
        explain="""This module is about testing your own filtering and detection: does the firewall enforce the policy, and does monitoring notice a scan? Do it only with written authorisation.

#### Reading what a firewall does

A dropped probe leaves the port **filtered** after retries. A reject sends a TCP reset or an ICMP error at once, which `--reason` shows. The **ACK scan** (`-sA`) sends packets that claim to belong to an existing connection: `unfiltered` means the packet reached the host and it replied with a reset, `filtered` means something blocked it. It never tells you whether a port is open; it distinguishes stateless filtering from stateful. A stateless rule that only blocks incoming SYN lets those ACKs through; a stateful firewall drops them as out of state.

#### Why evasion techniques exist, and the defence

Attackers try fragmented packets, unusual flags, spoofed decoys, a chosen source port and very slow timing to slip past naive filters. The defences follow directly: stateful inspection that reassembles before deciding, rules based on connection state and destination instead of trusting a source port, anti-spoofing filtering at network edges, and detection that correlates over long windows, not just bursts per second.

A useful test is to scan slowly from an approved host and ask whether the security team saw it. If not, you have learned something about detection, which is the point of the exercise.""",
        diagram="""scanner --SYN--> [ firewall ] --> server
   allow     -> SYN/ACK (open) or RST (closed)
   reject    -> immediate RST or ICMP unreachable
   drop      -> silence  => filtered
scanner --ACK--> stateless ACL: passes (RST back) | stateful: dropped
        and: firewall logs -> SIEM -> did anyone notice?""",
        example="""A rule set on a branch router is supposed to block inbound access to a server segment. A SYN scan shows everything filtered, which looks good. An ACK scan of the same ports shows `unfiltered`: the router only blocks connection-opening packets and passes everything else. The finding is that the filter is stateless, so the control is weaker than the diagram claims. The fix is a stateful firewall rule set, followed by the same two scans.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sS -p 22,3389 --reason 10.40.0.5
PORT     STATE    SERVICE       REASON
22/tcp   filtered ssh           no-response
3389/tcp filtered ms-wbt-server no-response
$ sudo nmap -sA -p 22,3389 --reason 10.40.0.5
PORT     STATE      SERVICE       REASON
22/tcp   unfiltered ssh           reset ttl 62
3389/tcp unfiltered ms-wbt-server reset ttl 62
```

Then confirm on the firewall that the test packets were logged, and that the alert, if one is expected, reached the SOC with the scanner's address.""",
        commands="""sudo nmap -sS -p 22,443,3389 --reason 10.40.0.5    # open, closed or filtered and why
sudo nmap -sA -p 22,443,3389 --reason 10.40.0.5    # does filtering keep state
sudo nmap --traceroute -p 443 10.40.0.5            # where on the path the answer comes from
sudo tcpdump -ni eth0 host 10.40.0.99              # on the target: what actually arrived
sudo nft list ruleset                              # look for ct state established,related and a drop policy
sudo conntrack -L | head                           # connections the firewall is tracking""",
        failures=(
            ("ACK scan shows unfiltered through a supposed block", "Whether rules match only SYN or track state", "Replace stateless rules with stateful ones and a default drop"),
            ("Scan shows open ports the policy forbids", "Rule order and any broad allow above the deny", "Correct the order or narrow the allow rule and rescan"),
            ("Traffic allowed because it comes from a trusted source port", "Rules that match only source port", "Match destination and connection state instead of source port"),
            ("The security team saw nothing during a slow test scan", "Firewall log forwarding and detection time windows", "Forward denied traffic to the SIEM and add a long-window scan rule"),
        ),
        real="""Firewall rules live in code (Terraform for cloud security groups and vendor providers, Ansible for appliances and host firewalls), and a post-change pipeline scans from each zone to confirm the intended matrix. Logs of dropped and accepted connections go to the SIEM, where a scan from an unexpected source is a real signal. Purple team exercises agree a time, source and technique, then check which alerts fired. Zero trust designs add identity-aware controls, but the network layer still needs verification. Never use decoys or spoofed addresses against production: they implicate innocent addresses and confuse your own responders.""",
        quiz=(
            ("What does an unfiltered result from an ACK scan mean?", "The probe reached the host, saying nothing about open or closed", ("The port is open", "The firewall is stateful", "The host is offline"), "It tests filtering, not listening."),
            ("How does a dropped probe differ from a rejected one for the scanner?", "A drop gives silence, a reject gives an immediate reply", ("A drop sends a reset", "A reject gives no reason", "They are identical"), "--reason shows which."),
            ("Why test whether a slow scan is noticed?", "Detection based only on bursts can miss it", ("Slow scans cannot be logged", "Firewalls stop logging at night", "It makes ports close"), "Correlate over longer windows."),
        ),
    ),
    _P + "06-scan-timing-and-performance": Entry(
        explain="""Scan time is set by how many probes must be sent, how long Nmap waits for replies, how often it retries and how fast the network or target allows.

#### Adaptive by default

Nmap measures round trips and packet loss and adjusts its sending rate and parallelism, much like TCP congestion control. Timing templates `-T0` to `-T5` (paranoid, sneaky, polite, normal, aggressive, insane) set limits on that behaviour; `-T3` is the default, and `-T4` is the usual choice on a reliable LAN. `-T5` gives up quickly and can report wrong results.

#### Specific controls

`--min-rate` and `--max-rate` bound packets per second. `--max-retries` limits retransmissions (up to 10 by default in normal timing). `--host-timeout` abandons slow hosts, which you must then report as unscanned. `--min-hostgroup` scans more hosts in parallel.

#### Where time actually goes

Filtered ports are expensive, because every probe waits for a timeout. UDP is worse, because targets rate-limit ICMP unreachable messages. Unnecessary reverse DNS adds delay (`-n` disables it). So the biggest savings come from scanning less: discover first, then scan only live hosts; choose ports by question; run version detection only on open ports.

Faster is not better if results are wrong or the network suffers. Stateful firewalls keep an entry per connection attempt, and an aggressive scan can fill that table and disrupt real traffic.""",
        diagram="""cost ~ hosts x ports x (wait time) x (retries + 1) / parallelism

stage 1: nmap -sn            -> live hosts          (cheap)
stage 2: ports on live hosts -> open ports
stage 3: -sV / scripts on open ports only           (expensive, narrow)""",
        example="""A full TCP scan of a /24 across a WAN is projected at many hours. Split it: discovery finds 60 live hosts, so 196 addresses are never port scanned. Then 60 x 65,535 is about 3.9 million probes. At a capped 1,000 packets per second that is roughly 66 minutes before retries, which fits the window and stays well within the link. Version detection runs afterwards on the open ports only.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sn -n 10.50.0.0/24 -oG - | awk '/Up$/{print $2}' > live.txt
$ wc -l < live.txt
60
$ sudo nmap -p- -n -T3 --max-rate 1000 -iL live.txt -oA full --stats-every 60s
Stats: 0:01:00 elapsed; 0 hosts completed (60 up), 60 undergoing SYN Stealth Scan
```

If the scan is interrupted, `nmap --resume full.nmap` continues from the log. Check the result for hosts that hit a timeout, and compare a few against a slower single-host scan to be sure speed did not hide open ports.""",
        commands="""sudo nmap -T4 -p- 10.0.1.20                          # reliable LAN
sudo nmap --max-rate 500 -p- -iL live.txt -oA capped  # protect a slow link or firewall
sudo nmap -n --max-retries 2 --host-timeout 30m -iL live.txt -oA bounded   # bounded time, report timeouts
sudo nmap -p- --min-rate 1000 --stats-every 30s 10.0.1.20   # floor on send rate with progress
sudo nmap --resume capped.nmap                        # continue an interrupted scan
sudo conntrack -C && sysctl net.netfilter.nf_conntrack_max   # on a Linux firewall: table use""",
        failures=(
            ("Open ports found by a slow scan are missing from a fast one", "Retransmission cap warnings and packet loss", "Lower the rate, allow more retries and rescan"),
            ("Warning: giving up on port because retransmission cap hit", "Loss on the path and rate limiting", "Use less aggressive timing for that network"),
            ("Users report network problems during the scan", "Firewall connection table and link utilisation", "Cap the packet rate and agree a quieter window"),
            ("UDP scan never finishes", "Number of UDP ports requested per host", "Scan only the UDP services that matter with version probes"),
        ),
        real="""Scanning is capacity planning too: large estates split targets across scanners in each site so probes do not cross the WAN, stagger jobs, and set rate caps agreed with the network team. Job duration and hosts timed out are recorded as metrics, and a run that silently covers less than the scope is treated as failed. Fragile areas (industrial, medical, old appliances) get their own slow profile or passive discovery. Change freezes apply to scanning as well: an unannounced aggressive scan during a peak sales period is an incident of your own making.""",
        quiz=(
            ("Which timing template is the default?", "-T3", ("-T1", "-T4", "-T5"), "T3 is called normal."),
            ("Why are filtered ports slow to scan?", "Each probe waits for a timeout and is retried", ("The target sends large replies", "Nmap encrypts them", "DNS is queried per port"), "Silence costs waiting time."),
            ("Best first step to speed a large scan without losing accuracy?", "Reduce the work: discover, then scan only live hosts and needed ports", ("Always use -T5", "Disable all retries", "Scan from outside the site"), "Less to send beats sending faster."),
        ),
    ),
    _P + "07-output-formats-and-reporting": Entry(
        explain="""A scan that lives only in a terminal is not evidence. Choose formats by who reads them.

#### Formats

`-oN` writes normal text for people. `-oX` writes XML, the complete and stable format for programs. `-oG` is a one-line-per-host "grepable" format, handy for quick shell work and officially deprecated because it omits information such as script output. `-oA base` writes all three as `base.nmap`, `base.xml` and `base.gnmap`. `--reason` records why each state was chosen, and `--open` trims to open ports.

`ndiff` compares two XML files and prints hosts and ports that changed. `xsltproc` renders XML into an HTML page using Nmap's stylesheet.

#### Turning results into a report

A useful report says what was authorised, what was scanned, from where, when, with which command and version, and what was **not** covered (excluded ranges, hosts that timed out, UDP not tested). Then findings: host, port, evidence, why it matters, owner, recommended action and date. Sort by risk, not by address. Separate observation ("6379 open, answered as Redis") from judgement ("unauthorised data store exposed").

Scan output is sensitive: it lists your weak points. Store it access-controlled, set retention, and do not paste it into wide chat channels or tickets visible to everyone.""",
        diagram="""nmap -oA 2026-12-29_dmz
   |-- .nmap  -> human review
   |-- .xml   -> parser / database / ndiff / HTML
   '-- .gnmap -> quick grep
last week.xml + this week.xml -> ndiff -> only the changes -> report""",
        example="""Each week the DMZ is scanned the same way. This week `ndiff` shows one change: a new open port 9200 on a web server. The report does not dump 40 unchanged hosts; it states scope and command, then one finding with the diff as evidence, the owner from the inventory, and a 48 hour action.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sV -p- -oA dmz-$(date +%F) -iL dmz.txt
$ ndiff dmz-2026-12-22.xml dmz-2026-12-29.xml
 web02.example.com (10.60.0.12):
 PORT     STATE SERVICE VERSION
+9200/tcp open  http    Elasticsearch REST API
$ grep '9200/open' dmz-2026-12-29.gnmap | awk '{print $2}'
10.60.0.12
$ xsltproc dmz-2026-12-29.xml -o dmz-2026-12-29.html
```

Include the Nmap version (`nmap --version`) in the report: a different version can label services differently and create apparent changes.""",
        commands="""sudo nmap -sV -oA scan-$(date +%F) -iL targets.txt   # all formats, dated
nmap -p 22 -oG - 10.0.1.0/24 | grep '22/open'          # quick list to the terminal
ndiff old.xml new.xml                                  # changes only
xsltproc scan.xml -o scan.html                         # readable HTML
xmllint --xpath '//port[state/@state="open"]/@portid' scan.xml   # open port numbers from XML
chmod 600 scan-*                                       # results are sensitive""",
        failures=(
            ("Parser breaks after an Nmap upgrade", "Whether it reads normal or grepable text", "Parse the XML output with an XML library"),
            ("Script results missing from the saved file", "Which output format was kept", "Save XML or use -oA rather than grepable only"),
            ("Report shows a host as clean that was never scanned", "Hosts down or timed out against the target list", "List uncovered targets in the report as not assessed"),
            ("ndiff shows many changes every run", "Differences in options, source host or version", "Run identical commands from the same place and version"),
        ),
        real="""XML goes to a pipeline that loads results into a database or a vulnerability platform, opens deduplicated tickets and closes them when a rescan no longer shows the issue. Auditors ask for exactly the scope, method, date and evidence, so keep raw files unchanged alongside the summary. Dashboards track open findings and their age per team. Results sit in a restricted bucket with retention, and access is logged. The same inventory data helps incident responders answer "what else listens on that port" in seconds.""",
        quiz=(
            ("Which format should a program parse?", "XML", ("Normal text", "Grepable", "Screen output"), "It is the complete, structured format."),
            ("What does -oA do?", "Writes normal, XML and grepable files with one base name", ("Scans all ports", "Appends to one log", "Enables OS detection"), "One option, three files."),
            ("What must a report say besides findings?", "What was not covered", ("The scanner's root password", "Every closed port", "The packet count only"), "Readers must not assume full coverage."),
        ),
    ),
    _P + "08-network-inventory-workflows": Entry(
        explain="""An inventory is a living record of what exists, what runs on it and who owns it. Scanning is one source that verifies the others; it cannot supply ownership.

#### Sources and reconciliation

Authoritative systems (CMDB or NetBox, cloud provider APIs, hypervisors, AD, DHCP, DNS) say what **should** exist. Scans, switch tables and agents say what **does**. Reconciliation produces three lists: seen and recorded (fine, refresh the timestamp), seen but not recorded (investigate), recorded but not seen (powered off, filtered, or gone).

#### A workflow that scales

1. Define ranges from the address management system, not memory.
2. Discovery sweep on a frequent schedule.
3. Port and version scan of live hosts on a slower schedule.
4. Normalise XML into records keyed by something stable. IP addresses move with DHCP, so combine with MAC, host name or cloud instance ID.
5. Diff against the last run and the source of truth.
6. Route exceptions to owners and track closure.

Keep first-seen and last-seen times, and expire stale records only after several missed scans. Short-lived cloud instances and containers are poorly served by periodic scanning; take those from the platform API and use scans to confirm the network edges. IPv6 subnets are too large to sweep, so rely on neighbour tables, DNS and agents there.""",
        diagram="""IPAM / cloud API / DHCP / hypervisor  ---> expected
                                                    \\
scheduled nmap (-sn daily, -sV weekly) ---> seen ----> reconcile --> new / missing
                                                                        |
                                                               owner tickets""",
        example="""Reconciliation for a site shows 212 recorded, 218 seen. The difference is not simply six: nine addresses are seen but unrecorded and three recorded ones are silent. Of the nine, seven are a new batch of printers that skipped onboarding, two are unknown. Of the three silent, two are retired servers whose records and DNS entries should be removed, one is a host whose firewall now blocks discovery.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -sn -iL ranges.txt -oG - | awk '/Status: Up/{print $2}' | sort > seen.txt
$ sort cmdb-ips.txt > expected.txt
$ comm -13 expected.txt seen.txt | wc -l
9
$ comm -23 expected.txt seen.txt
10.70.1.14
10.70.1.15
10.70.1.90
```

`comm -13` prints lines only in the second file, `comm -23` only in the first; both inputs must be sorted. The script is ten lines; the value is in somebody owning the two lists each week.""",
        commands="""sudo nmap -sn -iL ranges.txt -oX discovery.xml       # frequent, cheap
sudo nmap -sV --top-ports 200 -iL live.txt -oX services.xml   # weekly
comm -13 <(sort expected.txt) <(sort seen.txt)       # seen but not recorded
comm -23 <(sort expected.txt) <(sort seen.txt)       # recorded but not seen
ndiff last-week.xml services.xml                     # service changes
nmap -6 -sV -p 22,443 2001:db8::10                   # IPv6 targets you already know""",
        machine="nmap-discover-hosts",
        run=("sudo nmap -sn 10.10.10.0/24 --exclude 10.10.10.200-210",),
        failures=(
            ("Inventory shows duplicates for one laptop", "Whether records are keyed by IP address only", "Key records on a stable identifier and keep address history"),
            ("Retired servers stay in the inventory for months", "Last-seen times and decommission process", "Expire after repeated misses and require removal in decommissioning"),
            ("A new subnet is never scanned", "Scan range file against address management", "Generate scan scope from the address management system"),
            ("Cloud instances appear and vanish between scans", "Instance lifetime against scan interval", "Collect them from the provider API and tags instead"),
        ),
        real="""NetBox or the CMDB is updated by automation: Terraform creates a VM and registers it, Ansible uses the same data as dynamic inventory, Prometheus discovers targets from it, and the scan verifies that reality matches. A host that is scanned but has no monitoring, backup or patch record is a gap list worth more than the scan itself. Ownership tags are mandatory at creation time. Network access control and switch data help place unknown devices physically. Reports go to service owners monthly, with age of unresolved exceptions.""",
        quiz=(
            ("Why is an IP address a weak inventory key?", "It can be reassigned to another device", ("It is encrypted", "Nmap cannot report it", "Each host has exactly one forever"), "DHCP moves addresses."),
            ("A recorded server does not answer a sweep. What can you conclude?", "Only that it did not respond; check before removing it", ("It has been destroyed", "Its record is a duplicate", "It was compromised"), "It may be off or filtering."),
            ("What can scanning not tell you about a host?", "Who owns it", ("Whether it answered", "Which ports accepted", "When it was seen"), "Ownership comes from your records and people."),
        ),
    ),
    _P + "09-security-assessment-patterns": Entry(
        explain="""An assessment is a repeatable argument: here is the intended exposure, here is what we observed, here is the gap. It needs authorisation before the first packet.

#### Agree the rules

Scope (ranges and exclusions), window, source addresses, permitted techniques, what to do if something breaks, and who to call. Third-party and cloud-hosted systems may need the provider's permission or have their own policy.

#### A layered pattern

1. Confirm scope with `-sL`.
2. Discover hosts.
3. Scan TCP fully on in-scope hosts, selected UDP.
4. Identify services with `-sV` on open ports.
5. Run a reviewed set of safe scripts for configuration weaknesses: old TLS, anonymous access, SMB signing.
6. Verify important findings by a second method.
7. Report, remediate, retest.

#### Judging risk

Severity depends on context: what the service holds, who can reach it, whether it needs authentication, whether the flaw is being exploited in the wild. An open database port reachable only from the application tier is design; reachable from the office network is a problem. Compare views from several zones, since the value of a segmented network is the difference between them.

Nmap finds exposure; it does not test application logic or see missing patches reliably. Say so, and pair it with authenticated vulnerability scanning and configuration review.""",
        diagram="""authorise -> scope check -> discover -> ports -> services -> safe scripts
                                                                |
intended exposure matrix <---- compare ---- observed matrix (per source zone)
                                   |
                        findings -> fix -> retest -> close""",
        example="""Policy says the office network may reach only HTTPS on the application tier. The scan from an office host shows 443 and also 22 and 8080 on two servers. SSH from the office contradicts the jump host design; 8080 is the application's unencrypted backend, which bypasses the load balancer's authentication. The second is rated higher. Both are fixed in the security group code, and the retest from the same host is attached.

Illustrative output (not captured from a live system):

```bash
$ sudo nmap -p 22,443,8080 --open -sV 10.80.0.11
PORT     STATE SERVICE  VERSION
22/tcp   open  ssh      OpenSSH 8.7 (protocol 2.0)
443/tcp  open  ssl/http nginx
8080/tcp open  http     Jetty
$ curl -s -o /dev/null -w '%{http_code}\\n' http://10.80.0.11:8080/admin
200
```

The single `curl`, within the agreed scope, turns "a port is open" into "an admin page answers without authentication". Stop there: proving exposure does not require changing or extracting anything.""",
        commands="""nmap -sL -iL scope.txt                                   # check the target list first
sudo nmap -p- --open -iL scope.txt --excludefile ex.txt -oA ports
sudo nmap -sV -p 22,443,8080 -iL scope.txt -oA services
sudo nmap -p 445 --script smb2-security-mode -iL smb.txt   # SMB signing settings
sudo nmap -p 21 --script ftp-anon -iL ftp.txt              # anonymous FTP allowed
sudo nmap -p 22 --script ssh2-enum-algos 10.80.0.11        # weak SSH algorithms""",
        failures=(
            ("A scan reached systems outside the agreed scope", "Target file against the signed scope", "Stop, notify the contact and correct the scope file before continuing"),
            ("Owner disputes a finding as a false positive", "Reproduce with a second method and the exact command", "Attach reproducible evidence or withdraw the finding"),
            ("Exposure differs between test locations", "Source zone for each result", "Report a matrix per source zone rather than one list"),
            ("Same findings appear at every assessment", "Whether fixes were made in code or by hand", "Fix the template or security group code and retest"),
        ),
        real="""Assessments feed a risk register and a remediation queue with deadlines set by severity. Fixes go through the same pipelines that build the environment (Terraform security groups, Ansible hardening roles, golden images), so they survive rebuilds. Exceptions are signed by a risk owner and expire. The SOC is informed and can use the exercise to test detections. External assessments and internal continuous scanning complement each other: the annual test finds design flaws, the weekly scan catches the port someone opened on Tuesday.""",
        quiz=(
            ("What must exist before scanning for an assessment?", "Written authorisation with scope and window", ("A list of exploits", "An internet connection", "A copy of the passwords"), "Without it the scan is unauthorised access activity."),
            ("Why test from several network zones?", "Exposure depends on where the client is", ("Nmap needs three runs to work", "It reduces the packet count", "Ports change numbers by zone"), "Segmentation shows as differences."),
            ("What does a port scan not establish reliably?", "Whether all patches are installed", ("Whether a port accepts connections", "Which zone can reach a port", "That a host answered"), "Authenticated checks are needed for patch state."),
        ),
    ),
    _P + "10-enterprise-scanning-governance": Entry(
        explain="""At enterprise size the difficulty is not running Nmap; it is running it safely, legally, completely and repeatedly, and getting fixes done.

#### Policy elements

Who may scan and from which hosts; standing authorisation for routine inventory and separate approval for intrusive tests; scope owned by address management; exclusions with an owner and a review date; rate limits and windows per zone; data classification and retention for results; escalation when a scan causes harm.

#### Architecture

Distributed scanners in each site or zone, built from the same image, reporting centrally. Placing scanners inside zones avoids opening broad firewall holes for a central scanner, which would itself become a powerful path for an attacker. Scanner hosts are privileged assets: hardened, patched, monitored, with access limited and logged.

#### Proving coverage

Measure what share of allocated address space and known assets was successfully assessed in the last period. An unscanned subnet looks identical to a clean one on a dashboard unless coverage is shown separately. Track time to remediate by severity and the age of the oldest open finding.

#### Separation of duties

The team that scans does not mark its own exceptions accepted; risk owners do. Asset owners fix. Security verifies by rescan. Changes to scope files are reviewed, which prevents both accidental over-scanning and quiet removal of an awkward system.""",
        diagram="""governance: policy, scope repo, exclusions (owner, expiry)
                     |
   scanner(site A)  scanner(site B)  scanner(cloud VPC)
                     |  results (encrypted)
              central store -> coverage + findings metrics
                     |
          tickets -> owners fix -> rescan -> close | risk acceptance""",
        example="""A quarterly review shows 98 percent of findings closed on time, and also that only 70 percent of allocated subnets were scanned: a new cloud account had no scanner. The first number looked healthy because unscanned systems raise no findings. The fix is to derive scope automatically from cloud accounts and address management, deploy a scanner per new network from Terraform, and alert on coverage below target.

Illustrative output (not captured from a live system):

```bash
$ git -C scan-scope log --oneline -2
9c1e2aa exclude building controllers until vendor review (expires 2027-03-01)
41f0b7d add site-b 10.90.0.0/16
$ wc -l < allocated-subnets.txt
120
$ ls results/2026-Q4/*.xml | wc -l
84
```

84 of 120 is 70 percent. Each missing subnet gets an owner and a date, and the exclusion with an expiry will return to review rather than quietly becoming permanent.""",
        commands="""sudo nmap -sn -iL scope/site-a.txt --excludefile scope/exclude.txt -oA out/site-a-$(date +%F)
sudo nmap --max-rate 300 -p- -iL out/live-ot.txt -oA out/ot-slow   # gentle profile for a sensitive zone
nmap --version                                        # record with results
git -C scan-scope log -p -1 -- exclude.txt            # who excluded what and why
find results -name '*.xml' -mtime +365 -print         # candidates under the retention rule
gpg --encrypt --recipient security@example.com out/site-a.xml   # protect exported results""",
        failures=(
            ("Dashboard is green but a whole network was never scanned", "Coverage of allocated subnets against results", "Report coverage as its own metric and derive scope automatically"),
            ("A scan causes an outage on a sensitive system", "Scan profile and whether the system was classified", "Apply a zone specific profile and a tested exclusion with an owner"),
            ("Exclusion list grows and is never revisited", "Entries without owner or expiry", "Require an owner and expiry for each exclusion and review them"),
            ("Findings stay open for months", "Ticket ownership and due dates", "Assign owners automatically and escalate by severity and age"),
        ),
        real="""Governance ties into the frameworks auditors use (for example PCI DSS requires regular internal and external vulnerability scanning of in-scope systems). Scanner deployment is Terraform plus Ansible, identities come from the IdP with multi-factor authentication, results are encrypted in storage, and Prometheus alerts when a scheduled scan did not run or covered fewer hosts than expected. Change management records intrusive tests; routine inventory runs under standing approval. The CMDB, SIEM and ticketing system exchange data automatically, so an incident responder can see an asset's exposure and owner immediately.""",
        quiz=(
            ("Why measure scan coverage separately from findings?", "Unscanned systems produce no findings and look clean", ("Findings are always wrong", "Coverage makes scans faster", "Regulators forbid finding counts"), "Silence may mean nobody looked."),
            ("Why place scanners inside network zones?", "It avoids broad firewall openings for a central scanner", ("Nmap cannot cross routers", "It removes the need for authorisation", "Zones cannot be logged otherwise"), "A central scanner with wide access is a risk."),
            ("What should every exclusion have?", "An owner and an expiry date", ("A port number only", "An approval from the scanner", "A permanent flag"), "Otherwise blind spots accumulate."),
        ),
    ),
}
