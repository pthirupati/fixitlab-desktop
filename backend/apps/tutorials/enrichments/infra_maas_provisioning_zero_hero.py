"""MAAS Provisioning: zero to hero (ten course modules, how MAAS itself works and is automated)."""
from __future__ import annotations

from .entry import Entry

_P = "maas-provisioning-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-maas-architecture-and-components": Entry(
        explain="""It helps to see MAAS as a set of services around one database. The **region** service exposes the REST API and web UI and holds all state in **PostgreSQL**: machines, networks, users, events and power parameters. It manages DNS with BIND and provides NTP and an HTTP proxy for machines. The **rack** service does the local work: DHCP, TFTP, HTTP delivery of boot images, syslog collection and power control of BMCs. Racks connect to the region and receive their configuration from it; you do not hand-edit their DHCP files, because MAAS rewrites them.

#### What a request does
You call the API. The region records the intent (for example, deploy this machine), chooses a rack that can reach the BMC, asks it to set power, and waits. The machine network-boots, the rack serves it, scripts inside the temporary environment report back to the metadata service, and the region advances the state. Each step is logged as an event, which is the first place to read when something stalls.

#### Images
The region syncs operating system images from a stream (by default the public MAAS image server) and racks copy them. Disk space on controllers and reachability of the source, or of your mirror, matter.

#### Packaging
MAAS is distributed as a snap and as Debian packages, and paths differ: snap installs keep logs under `/var/snap/maas/common/log`, package installs under `/var/log/maas`.""",
        diagram="""   web UI / CLI / Terraform / Juju
                 |  REST API (port 5240)
            +----v-----+      +------------+
            |  REGION  |------| PostgreSQL |
            | DNS, NTP, proxy +------------+
            +----+-----+
                 | RPC: configuration and commands
            +----v-----+
            |   RACK   |--- DHCP / TFTP / HTTP ---> machines
            +----------+--- IPMI / Redfish ------> BMCs""",
        example="""An engineer edits the generated DHCP configuration on a rack to add a custom option. It works until someone changes a subnet in the UI, when MAAS regenerates the file and the option disappears. The lesson: MAAS owns those files. Express the change through MAAS (DHCP snippets exist for this) so it is stored in the database and survives regeneration and rack replacement.

The same view explains failure impact. Region down: no API, no new deploys. Rack down: machines on its VLANs cannot network-boot or be powered through it. Database down: the region cannot work at all.

Illustrative output (not captured from a live system):

```bash
$ maas admin dhcpsnippets create name=domain-search global_snippet=true \\
    value='option domain-search "example.com";' | jq -r .name
domain-search
$ maas admin rack-controllers read | jq -r '.[] | [.hostname,.node_type_name]|@tsv'
maas-rack01	Rack controller
```""",
        commands="""sudo maas status                          # which controller services are up
maas admin version read                   # MAAS version and capabilities
maas admin region-controllers read        # region hosts
maas admin rack-controllers read          # rack hosts and service_set health
maas admin dhcpsnippets read              # custom DHCP additions held by MAAS
maas admin events query level=ERROR limit=20     # recent errors across the fleet
sudo ls /var/snap/maas/common/log/        # snap install log directory""",
        failures=(
            ("Manual change to a generated config file keeps vanishing", "Was the file written by MAAS?", "Express the change as a MAAS setting or DHCP snippet"),
            ("UI loads but every power action fails", "Rack controller connection state in rack-controllers read", "Restore the rack service and its connection to the region"),
            ("API returns server errors and services restart", "regiond log for database connection messages", "Recover PostgreSQL and verify the region's database settings"),
            ("Image import never completes", "Free disk on controllers and access to the image source", "Free space or point the boot source at a reachable mirror"),
        ),
        real="Teams monitor MAAS like any tier-one service: process health, database, disk space, certificate expiry and image sync. Its API is the integration point, so Terraform, Juju, CI and inventory sync all depend on it staying available and versioned. Upgrades are rehearsed against a copy of the database. Logs go to the central log system, and admin accounts are tied to named people with automation using its own API key.",
        quiz=(
            ("Where does MAAS keep its authoritative state?", "In PostgreSQL", ("In each machine's BMC", "In DHCP lease files", "In the rack's memory only"), "Controllers are built around the database."),
            ("Which service talks to BMCs?", "The rack controller", ("The BIND server", "The web browser", "The database"), "Racks do local hardware work."),
            ("Why should custom DHCP options be added through MAAS?", "MAAS regenerates its DHCP configuration", ("DHCP cannot take options", "Files are on a read-only BMC", "PostgreSQL serves DHCP"), "Hand edits are overwritten."),
        ),
    ),
    _P + "02-installation-and-networking": Entry(
        explain="""A MAAS installation is three decisions: how it is packaged, where the database lives, and which network it is allowed to control.

For a current snap install you install the `maas` snap, initialise it with a role (`region+rack`, `region` or `rack`) and a database URI, create an administrator, then finish setup in the UI: upstream DNS, image selection and SSH keys. The `maas-test-db` snap provides a throwaway PostgreSQL for evaluation; production needs a properly managed PostgreSQL of a version your MAAS release supports.

#### Host networking
Give the controller a **static** address; a controller whose address changes breaks every rack and machine that refers to it. It needs an interface on the provisioning VLAN (or a relayed path), a route to the BMC network, and outbound access to the image source or a mirror. Time must be correct.

#### Enabling DHCP
DHCP is off until you enable it on a VLAN, after creating a dynamic range used for enlistment and commissioning. Before doing so, confirm no other DHCP server answers there: two servers on one segment give random, maddening results.

#### Lock it down
The UI and API listen on 5240 by default over HTTP. Enable TLS or place it behind a proxy, restrict access to the management networks and keep the admin count small.""",
        diagram="""internet / image mirror
        |
  [ eth0 10.0.0.5 ]  users, API:5240, route to BMC network 10.0.3.0/24
      MAAS host  ---- PostgreSQL (db01)
  [ eth1 10.20.0.1 ] provisioning VLAN 100: DHCP dynamic 10.20.0.100-199
        |
     machines""",
        example="""A first install on a lab network: the administrator enables DHCP on the same VLAN as the office router, which also runs DHCP. New servers sometimes commission and sometimes get the router's lease and boot nothing. The correct design is an isolated provisioning VLAN where MAAS is the only DHCP server.

Illustrative output (not captured from a live system):

```bash
$ sudo snap install maas
$ sudo maas init region+rack --database-uri postgres://maas:SECRET@db01/maasdb \\
    --maas-url http://10.0.0.5:5240/MAAS
$ sudo maas createadmin --username admin --email admin@example.com
$ sudo maas status
```

Pin a channel (`--channel`) in real use so controllers do not move to a new release unexpectedly, and check the documentation of that release for its database requirement.""",
        commands="""ip -br addr                                  # controller addresses must be static
sudo maas init --help                        # roles and options for your version
sudo maas apikey --username=admin            # key for CLI and automation
maas login admin http://10.0.0.5:5240/MAAS/ APIKEY
maas admin ipranges create type=dynamic start_ip=10.20.0.100 end_ip=10.20.0.199
maas admin vlan update FABRIC_ID VID dhcp_on=true primary_rack=RACK_ID
maas admin maas set-config name=upstream_dns value=10.0.0.53
sudo snap refresh --hold maas                # stop automatic refreshes""",
        failures=(
            ("maas init cannot connect to the database", "Test the URI with psql from the same host", "Fix PostgreSQL access rules, credentials or version"),
            ("Enabling DHCP is rejected", "Does the subnet have a dynamic range?", "Create a dynamic range on the subnet first"),
            ("Machines get the wrong lease during first boot", "Capture OFFER packets and read the server identifier", "Disable the other DHCP server on the provisioning VLAN"),
            ("Racks disconnect after the controller reboots", "Did the controller's address change?", "Assign a static address and correct the MAAS URL"),
        ),
        real="Production installs are built by Ansible from a repository, so a controller can be rebuilt and the steps reviewed. The database is run by whoever runs databases, with backups and replication. The network team provides the provisioning VLAN, firewall rules and DNS delegation; the identity or secrets system stores the admin credentials and API keys; the internal CA issues the certificate. A package mirror is often required because provisioning networks have no direct internet access.",
        quiz=(
            ("What must exist before MAAS DHCP can be enabled on a VLAN?", "A dynamic IP range in its subnet", ("A deployed machine", "A second region", "A custom image"), "Unknown machines lease from that range."),
            ("Why must the controller use a static address?", "Racks and machines reach it by that address", ("Snaps require DHCP off", "PostgreSQL forbids leases", "BMCs only accept static clients"), "A moving address breaks them."),
            ("Is the maas-test-db snap suitable for production?", "No, it is meant for testing and evaluation", ("Yes, it is the recommended database", "Yes, for up to two racks", "Only with HA enabled"), "Use a managed PostgreSQL."),
        ),
    ),
    _P + "03-pxe-integration-and-fabrics": Entry(
        explain="""MAAS decides what to serve from its model of your network, so PXE works only when that model matches the wiring. When a rack connects, MAAS discovers its interfaces and creates fabrics, VLANs and subnets from them. It cannot see switch configuration: you correct the VLAN IDs, merge or separate fabrics and add the subnets that are not directly attached.

#### Directly attached
The rack has an interface (physical or tagged) on the machines' VLAN. Enable DHCP on that VLAN and choose a primary rack.

#### Relayed
Machines are on a routed VLAN. The router relays DHCP to the rack, and in MAAS that VLAN is configured with `relay_vlan` pointing at a VLAN where MAAS DHCP runs. The relayed subnet still needs its own gateway and dynamic range, or the offer is useless.

#### External DHCP
MAAS can coexist with DHCP you manage yourself, but then you are responsible for directing boot clients correctly, and MAAS loses much of its ability to adapt per architecture. Prefer MAAS DHCP on provisioning VLANs.

#### Switch behaviour
Ports that wait for spanning tree before forwarding can make firmware give up on DHCP. Configure server ports as edge (portfast) ports. LACP port channels also need a fallback setting, because firmware does not speak LACP during boot.""",
        diagram="""MAAS model                          physical network
fabric-0
  VLAN 100 (dhcp_on, rack01) ------ rack01 eth1 + local servers
      subnet 10.20.0.0/24
  VLAN 101 (relay_vlan=100) <------ router SVI 101: helper-address 10.20.0.1
      subnet 10.21.0.0/24           servers in row B""",
        example="""Row B cannot network-boot. A capture on the rack shows their discovers arriving with a relay address in `10.21.0.1`, so the relay works, yet there is no offer. In MAAS, VLAN 101 exists with a subnet but no dynamic range and no relay setting, so MAAS has no scope to offer from. Adding the range and `relay_vlan` fixes it.

Illustrative output (not captured from a live system):

```bash
$ sudo tcpdump -ni eth1 -v port 67 | grep -E 'Gateway-IP|Client-Ethernet'
          Gateway-IP 10.21.0.1
          Client-Ethernet-Address 02:00:00:00:01:05
$ maas admin ipranges create type=dynamic start_ip=10.21.0.100 end_ip=10.21.0.199
$ maas admin vlan update 0 101 relay_vlan=5002 | jq '.relay_vlan.vid'
100
```

`relay_vlan` takes the database ID of the VLAN object, which differs from the 802.1Q tag.""",
        commands="""maas admin subnets read                    # cidr, gateway_ip, vlan of every subnet
maas admin vlans read FABRIC_ID            # id (object) versus vid (tag), dhcp_on, relay_vlan
maas admin vlan update FABRIC_ID VID relay_vlan=VLAN_OBJECT_ID
maas admin subnet update SUBNET_ID gateway_ip=10.21.0.1
sudo tcpdump -ni eth1 -v port 67           # non-zero Gateway-IP means a relay forwarded it
maas admin discoveries read                # devices MAAS has noticed on attached networks""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("Relayed discovers arrive but get no offer", "Dynamic range and relay_vlan on that VLAN", "Add the range and relay setting for the remote VLAN in MAAS"),
            ("Firmware times out although the link is fine later", "Switch port spanning tree state at link up", "Mark server ports as edge ports"),
            ("PXE fails on bonded ports only", "Switch LACP fallback or individual-port setting", "Allow one member to pass traffic before LACP forms"),
            ("Rack interface appears in the wrong fabric", "Compare MAAS VLAN assignment with cabling", "Move the interface to the correct fabric and VLAN in MAAS"),
        ),
        real="The MAAS network model is maintained with Terraform from the same data that configures switches, so relays, VLANs and ranges are added in one change. The network team owns SVIs, helper addresses and port templates; a new rack is not handed over until a test machine has network-booted on it. Monitoring watches dynamic range usage, since a full range stops enlistment and commissioning without any error on the switch side.",
        quiz=(
            ("What does relay_vlan on a MAAS VLAN mean?", "Its DHCP requests are relayed to DHCP on the referenced VLAN", ("The VLAN is tunnelled over VPN", "Its switches are powered by MAAS", "It copies images to another VLAN"), "The router forwards requests to the rack."),
            ("Why can spanning tree delay break PXE?", "The port is not forwarding when firmware sends DHCP", ("It changes the MAC address", "It blocks TFTP permanently", "It disables the BMC"), "Edge ports forward at once."),
            ("Can MAAS discover switch VLAN trunk configuration on its own?", "No, you have to model what it cannot observe", ("Yes, through every BMC", "Yes, using DNS", "Only on snap installs"), "It sees only its own interfaces."),
        ),
    ),
    _P + "04-commissioning-and-testing": Entry(
        explain="""Commissioning is a pipeline of scripts run inside a temporary Ubuntu system, and you can add your own. Built-in scripts gather hardware data (including `lshw` output), configure BMC access and record network interfaces. **Custom scripts** let you collect what MAAS does not (a RAID controller setting, a firmware version) or enforce a rule, failing the machine if it is not met.

#### Script anatomy
A script is a shell or Python file with a metadata header in comments, naming its type (commissioning or testing), timeout, and optionally the hardware it applies to and packages it needs. Exit code 0 passes; anything else fails. Output and the exit status are stored with the machine and readable through the API.

#### Ordering and selection
Custom commissioning scripts run in name order, which is why they are often prefixed with a number. At commission time you can select which scripts to run by name or tag. Test scripts can be re-run later without a full commission.

#### Tags from hardware
A **tag** may have an XPath definition evaluated against the `lshw` XML, so every machine with a matching device is tagged automatically, including new arrivals.

#### Keep scripts safe
They run as root on hardware that may still hold data. Make them read-only unless a destructive test is clearly named, bound them with timeouts, and avoid depending on internet downloads.""",
        diagram="""commission request
  -> power on -> temporary Ubuntu
       built-in scripts  (inventory, BMC, NICs)
       50-check-firmware (yours)    exit 0 = pass, else Failed commissioning
       testing scripts   (smartctl-validate, ...)
  -> results stored -> power off -> Ready
  -> tag XPath definitions evaluated on lshw data""",
        example="""Policy: no machine with BIOS older than 2.19 enters the pool. Rather than checking by hand, a commissioning script enforces it.

```bash
#!/bin/bash
# --- Start MAAS 1.0 script metadata ---
# name: 50-require-bios
# script_type: commissioning
# timeout: 00:01:00
# --- End MAAS 1.0 script metadata ---
have=$(dmidecode -s bios-version)
printf '%s\\n' 2.19.0 "$have" | sort -V -C || { echo "BIOS $have too old"; exit 1; }
echo "BIOS $have ok"
```

Illustrative output (not captured from a live system):

```bash
$ maas admin node-scripts create name=50-require-bios script@=50-require-bios.sh \\
    | jq -r .type_name
Commissioning script
$ maas admin machine commission x7hq3d commissioning_scripts=50-require-bios
```""",
        commands="""maas admin node-scripts read type=commissioning     # built-in and custom scripts
maas admin node-scripts create name=50-require-bios script@=50-require-bios.sh
maas admin node-script-results read SYSTEM_ID       # status per script
maas admin node-script-result download SYSTEM_ID current-commissioning   # raw output
maas admin tags create name=nvidia definition='//node[@class="display"]/vendor[contains(.,"NVIDIA")]'
maas admin tag machines nvidia                      # who matched
maas admin machine commission SYSTEM_ID enable_ssh=1   # leave it up to log in and debug""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Custom script fails with a command not found", "Script output in the results", "Declare the needed package in the script metadata"),
            ("Script is killed before finishing", "Result status shows a timeout", "Raise the script's declared timeout or make the check shorter"),
            ("Tag matches no machines", "Evaluate the XPath against one machine's lshw XML", "Correct the XPath to the element and attribute that exist"),
            ("Need to look around but the machine powers off", "Commission options used", "Commission again with SSH enabled and log in"),
        ),
        real="Custom scripts are code: kept in Git, reviewed, uploaded by CI with the CLI, and tested on one spare machine before they can block the whole intake. They often write facts that inventory sync copies into NetBox, and tags that Terraform, Juju or Ansible select on. A badly written script is a fleet-wide outage for provisioning, so changes to them follow the same care as other production code.",
        quiz=(
            ("How does a MAAS script signal failure?", "A non-zero exit code", ("Printing the word FAIL", "Powering the machine off", "Deleting its metadata"), "Exit status determines pass or fail."),
            ("What does a tag with an XPath definition evaluate?", "The machine's lshw XML", ("The DHCP lease file", "The BMC web page", "The PostgreSQL log"), "Matching hardware is tagged automatically."),
            ("How can you log into a machine after commissioning to debug?", "Commission with SSH enabled", ("Use the DHCP server password", "Release it twice", "Disable the region"), "It stays powered for access."),
        ),
    ),
    _P + "05-deployment-and-curtin": Entry(
        explain="""Deployment turns a Ready machine into a running OS. The region records the request, powers the machine on and serves it a temporary environment. There **curtin** (the "curt installer") performs the installation: it partitions disks according to the MAAS storage configuration, extracts or writes the image onto them, writes network configuration, installs the bootloader and runs any hook commands. The machine then reboots from disk and **cloud-init** performs first boot, reporting back so MAAS can mark it Deployed.

#### Why curtin and not a normal installer
Copying a prepared image and adjusting it is much faster and more repeatable than running an interactive installer and resolving packages one by one.

#### Customising installation
Curtin reads configuration generated by MAAS plus **preseed** files on the region. Entries such as `early_commands` and `late_commands` run before and after installation; `curtin in-target --` runs a command inside the installed system. Because a preseed affects every matching deployment, a mistake there breaks them all. Use it only for things that must happen during install, and prefer user data otherwise.

#### Reading a failure
Ask which phase failed. No kernel: boot chain. Errors during partitioning or extraction: curtin and storage. Reboots then never reports: bootloader, boot order or first-boot networking. The installation log is attached to the machine's results.""",
        diagram="""Ready -> [Allocate] -> Deploy
   power on -> netboot temporary OS
     curtin: early_commands -> partition -> extract image -> network
             -> bootloader -> late_commands
   reboot from disk
     cloud-init: user_data -> report "finished"
   Deployed""",
        example="""A deploy fails at the same point on one hardware model. The installation log ends while installing the bootloader. Those machines boot in legacy mode while the storage layout was built for UEFI, so there is nowhere valid to put the loader. Setting boot mode to UEFI and recommissioning fixes it: retrying without reading the log would only repeat it.

Illustrative output (not captured from a live system):

```bash
$ maas admin node-script-results read x7hq3d type=installation \\
    | jq -r '.[0].results[] | [.name,.status_name]|@tsv'
/tmp/install.log	Failed
$ maas admin events query hostname=node09 limit=3 | jq -r '.events[].type'
Marking node failed
Node installation failure
Configuring OS
```""",
        commands="""maas admin machines allocate tags=web zone=az-a      # reserve by constraint
maas admin machine deploy SYSTEM_ID distro_series=jammy
maas admin machine get-curtin-config SYSTEM_ID       # the exact configuration curtin will use
maas admin node-script-results read SYSTEM_ID type=installation
maas admin events query hostname=node09 limit=20     # phase reached and error events
ls /var/snap/maas/current/preseeds/                  # preseed templates on a snap region
maas admin machine abort SYSTEM_ID                   # stop a stuck deployment""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Failed deployment during partitioning", "Installation log for the device and error", "Correct the storage layout or clear the conflicting disk and redeploy"),
            ("Installation succeeds but the machine never reports back", "Console after reboot: bootloader or network errors", "Fix boot order and first-boot networking so it can reach the region"),
            ("Every deployment fails after a preseed edit", "get-curtin-config and the installation log", "Revert the preseed change and test on one machine first"),
            ("late_commands cannot install a package", "Proxy and mirror reachability from the installer", "Point the installer at a reachable mirror or proxy"),
        ),
        real="Deployments are requested by automation, rarely by clicking: Terraform or Juju allocate by tag, deploy with user data and wait for Deployed. Preseed changes go through review and a canary machine per hardware model. Failure rates per model and per image are tracked, because a new image or firmware revision shows up there first. After Deployed, a health gate (agent registered, expected mounts and interfaces) decides whether the node joins the cluster.",
        quiz=(
            ("What does curtin do?", "Installs the image onto the target disks during deployment", ("Controls BMC power", "Serves DHCP to the VLAN", "Stores machine state"), "It is the installer."),
            ("When does cloud-init user data run?", "At first boot of the installed system", ("Before the disks are partitioned", "During commissioning only", "When the machine is released"), "Curtin finishes first."),
            ("Why is a preseed change risky?", "It applies to every deployment that matches it", ("It deletes the database", "It disables all BMCs", "It only works once"), "Test on one machine."),
        ),
    ),
    _P + "06-maas-api-and-automation": Entry(
        explain="""Everything the UI does goes through the REST API under `/MAAS/api/2.0/`. Requests are authenticated with a per-user **API key** using OAuth 1.0a signing; the key has three colon-separated parts. The `maas` CLI is a thin client: `maas login PROFILE URL KEY` stores a profile, and commands map onto resources and operations, mostly returning JSON.

#### Designing safe automation
- **Identify by system_id**, the stable identifier the API uses, not by hostname.
- **Allocate, then deploy.** Allocation reserves the machine atomically, so two pipelines cannot take the same one.
- **Operations are asynchronous.** A successful response means "accepted". Poll status until Deployed or a Failed state, with an overall timeout.
- **Handle failure states explicitly** and release or mark broken according to policy.
- **Be idempotent.** Check current state before acting, so a re-run does not reinstall a serving host.

#### Terraform
The MAAS provider (`canonical/maas`, formerly `maas/maas`) manages networks and machine instances declaratively. A destroyed instance resource releases the machine, so review plans as carefully as any destructive change.

#### Security
A key carries its user's full permissions. Give each pipeline its own user, store keys in a secrets manager, use TLS, and revoke keys that are no longer used.""",
        diagram="""CI pipeline
   | API key from vault
   v
allocate (tags, zone) -> system_id -> deploy (distro, user_data)
   |                                      |
   +------ poll status_name <-------------+
              Deployed -> run Ansible
              Failed deployment -> collect logs -> release or mark broken""",
        example="""A pipeline checks only that the deploy call returned successfully, then starts Ansible and fails. The call was merely accepted. A correct wait loop ends on success, on failure, or on timeout.

```bash
for i in $(seq 1 90); do
  s=$(maas ci machine read "$ID" | jq -r .status_name)
  case "$s" in
    Deployed) exit 0 ;;
    Failed*)  echo "$ID: $s"; exit 1 ;;
  esac
  sleep 20
done
echo "$ID: timed out in $s"; exit 1
```

Illustrative output (not captured from a live system):

```bash
$ maas ci machines allocate tags=build | jq -r '.system_id, .status_name'
x7hq3d
Allocated
```""",
        commands="""sudo maas apikey --username=ci                    # key for a dedicated automation user
maas login ci https://maas.example.com/MAAS/ "$MAAS_API_KEY"
maas ci machines read hostname=node09             # filter server side
maas ci machines allocate tags=build mem=65536    # memory in MiB
maas ci machine deploy SYSTEM_ID distro_series=jammy
maas ci machine release SYSTEM_ID comment="job 512 finished"
terraform plan                                    # read every destroy: it releases hardware""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("API returns 401 Unauthorized", "Key, profile and the server clock", "Issue a new key, log in again and keep time synchronised"),
            ("409 or no machine available on allocate", "Ready count and whether constraints match any machine", "Relax the constraints or add Ready capacity"),
            ("Pipeline proceeds before the OS is up", "Script checks only the HTTP response", "Poll status until Deployed or Failed with a timeout"),
            ("Terraform plans to release a production host", "Which input changed forces replacement", "Stop the apply and protect the resource with prevent_destroy"),
        ),
        real="MAAS sits in the middle of the delivery chain: Git holds Terraform and user data, CI runs plan and apply with a key from the vault, MAAS builds the hardware, Ansible configures it and the monitoring system discovers it. Terraform state contains machine data and is stored remotely with locking and restricted access. Rate and concurrency are limited so one job cannot power-cycle hundreds of servers at once, and every automated release is logged with a comment naming the job.",
        quiz=(
            ("What does a successful deploy API call mean?", "The request was accepted and is running asynchronously", ("The OS is installed and healthy", "cloud-init has finished", "The machine is released"), "Poll for the final state."),
            ("Why allocate before deploying in automation?", "It reserves the machine so another job cannot take it", ("It installs the image faster", "It skips commissioning", "It changes the BMC password"), "Reservation avoids races."),
            ("What should automation use to identify a machine?", "system_id", ("Rack unit number", "The DHCP lease time", "The image name"), "It is the API's stable identifier."),
        ),
    ),
    _P + "07-vlans-subnets-and-dns": Entry(
        explain="""MAAS is also the address manager and DNS server for what it provisions, so its subnet settings directly shape deployed hosts.

#### Ranges inside a subnet
A **dynamic** range is for DHCP, used by enlisting, commissioning and DHCP-configured hosts. A **reserved** range is excluded from automatic assignment: gateways, switches, VIPs, load balancer pools. The rest is handed out as static addresses to deployed machines. Subnets can instead be marked unmanaged so MAAS uses only reserved ranges in them.

#### DNS
MAAS runs BIND and is authoritative for its domains. Deploying a machine creates forward and reverse records from its hostname. Each subnet has a list of DNS servers handed to hosts; if it is empty, hosts are generally pointed at MAAS itself. Queries for other names are forwarded to the configured **upstream DNS**. You can add records for services (for example a VIP) as DNS resources.

#### Integrating with corporate DNS
Delegate a subdomain such as `lab.example.com` to the MAAS DNS servers, or forward that zone to them, instead of maintaining copies. For HA, delegate to more than one region controller. Also check DNSSEC validation settings when upstream resolvers serve internal unsigned zones, because validation failures look like random resolution errors.""",
        diagram="""10.30.0.0/24
|.1 gateway |.2-.29 reserved (VIPs, switches) |.30-.199 static (MAAS) |.200-.250 dynamic|

corporate DNS --delegates lab.example.com--> MAAS BIND --forwards others--> upstream DNS
deployed node01  ->  A node01.lab.example.com  +  PTR""",
        example="""A load balancer VIP `10.30.0.10` suddenly conflicts with a freshly deployed server. The address was agreed in a spreadsheet but never told to MAAS, which assigned it as an ordinary static address. A reserved range prevents it, and a DNS resource gives the VIP a name managed in the same place.

Illustrative output (not captured from a live system):

```bash
$ maas admin ipranges create type=reserved start_ip=10.30.0.2 end_ip=10.30.0.29 \\
    comment="VIPs and switches" | jq -r .type
reserved
$ maas admin dnsresources create fqdn=api.lab.example.com ip_addresses=10.30.0.10
$ dig +short api.lab.example.com @10.0.0.5
10.30.0.10
$ dig +short -x 10.30.0.31 @10.0.0.5
node01.lab.example.com.
```""",
        commands="""maas admin subnet statistics SUBNET_ID          # free and used address counts
maas admin subnet ip-addresses SUBNET_ID        # who holds each address
maas admin subnet update SUBNET_ID dns_servers=10.0.0.5 gateway_ip=10.30.0.1
maas admin domains read                         # authoritative domains
maas admin dnsresources create fqdn=api.lab.example.com ip_addresses=10.30.0.10
dig +short node01.lab.example.com @10.0.0.5     # ask MAAS DNS directly
dig +short -x 10.30.0.31 @10.0.0.5              # reverse record
resolvectl status                               # which server a deployed host really uses""",
        failures=(
            ("Duplicate address between an appliance and a new server", "arping and the subnet's ip-addresses", "Add a reserved range covering statically configured devices"),
            ("Deployed hosts cannot resolve external names", "dig against MAAS and then against upstream", "Set a reachable upstream DNS server in MAAS settings"),
            ("Internal zones fail with SERVFAIL through MAAS", "Region DNS logs for validation errors", "Adjust the DNSSEC validation setting for the unsigned internal zones"),
            ("Office clients cannot resolve lab names", "Query the corporate resolver for the lab domain", "Delegate or forward the lab subdomain to the MAAS DNS servers"),
        ),
        real="Address plans live in an IPAM such as NetBox; Terraform writes subnets and ranges into MAAS so two systems do not allocate the same space. The DNS team delegates a subdomain once. Certificates for services are issued against these names, and Kubernetes nodes rely on stable forward and reverse records. Monitoring alerts on subnet exhaustion and on resolution from a probe host, since a DNS fault appears to users as many unrelated failures.",
        quiz=(
            ("What is a reserved range for?", "Addresses MAAS must not assign automatically", ("Leases for commissioning machines", "Addresses for BIOS updates", "A range that expires daily"), "Protects appliances and VIPs."),
            ("Which range do unknown machines lease from?", "The dynamic range", ("The reserved range", "The gateway address", "The BMC pool only"), "DHCP serves the dynamic range."),
            ("How should corporate DNS reach names managed by MAAS?", "Delegate or forward the subdomain to MAAS", ("Copy records by hand weekly", "Disable reverse DNS", "Use hosts files on laptops"), "One authoritative source."),
        ),
    ),
    _P + "08-gpu-and-custom-images": Entry(
        explain="""MAAS syncs Ubuntu images itself. For another OS, or an Ubuntu with components preinstalled, you upload a **custom image**. Canonical publishes Packer templates in the `packer-maas` repository for several distributions; they build a root filesystem tarball or a raw disk image in a VM, ready to upload with `boot-resources create`. Image types and names matter: custom images are uploaded under `custom/NAME` with an architecture such as `amd64/generic` and a file type describing the format.

#### Baking GPU software
Putting the driver and container toolkit in the image makes nodes ready faster and identical. The costs: the kernel and driver module must match, so pin both; the image must be rebuilt for security updates; and one image must suit the GPU generations you run. Installing at deploy time is slower and depends on package mirrors, but updates more easily. Many teams bake kernel plus driver and leave fast-changing frameworks to containers.

#### Boot requirements
An image must have the boot pieces and cloud-init integration MAAS expects, for the firmware mode of the targets. With Secure Boot on, an unsigned GPU module will not load.

#### Versioning
Never overwrite a working image name blindly. Publish a new version, test on one machine per hardware class, then point automation at it, keeping the previous one for rollback.""",
        diagram="""Git: packer template + scripts
   | CI: packer build (QEMU VM) -> rootfs tar.gz -> scan -> checksum
   v
maas boot-resources create name=custom/ubuntu-gpu-2026-12
   v
sync to racks -> canary deploy -> nvidia-smi + dcgmi diag -> promote""",
        example="""A GPU image works for a month, then new deploys show no GPUs. The build installs the latest kernel and driver at build time without pinning; the newest rebuild picked a kernel for which the module build failed, and the build script ignored the error. Two fixes belong in the pipeline: fail the build if the module is missing for the image's kernel, and pin versions.

Illustrative output (not captured from a live system):

```bash
$ dkms status
nvidia/560.35.03, 5.15.0-125-generic, x86_64: installed
$ maas admin boot-resources create name=custom/ubuntu-gpu-2026-12 \\
    title="Ubuntu 22.04 GPU 2026-12" architecture=amd64/generic \\
    filetype=tgz base_image=ubuntu/jammy content@=root.tar.gz
$ maas admin machine deploy x7hq3d distro_series=ubuntu-gpu-2026-12
```

The version shown is an example; `base_image` is required by recent MAAS releases.""",
        commands="""git clone https://github.com/canonical/packer-maas   # build templates per OS
maas admin boot-resources read                       # uploaded and synced images
maas admin boot-resource read RESOURCE_ID            # sets, sizes and completeness
maas admin rack-controllers import-boot-images       # push images to racks
dkms status                                          # inside image/canary: module built for kernel
apt-mark showhold                                    # kernel and driver packages held
nvidia-smi -L                                        # canary check: every GPU listed""",
        machine="nvidia-driver-qualification",
        run=("nvidia-smi", "dkms status"),
        failures=(
            ("Custom image upload succeeds but deploy cannot find it", "boot-resources read for name, architecture and completeness", "Use the matching custom name and wait for the rack sync"),
            ("Deployed custom image does not boot", "Console; firmware mode versus boot files in the image", "Rebuild the image with bootloader support for the target firmware mode"),
            ("No GPUs after deploying a rebuilt image", "dkms status against uname -r", "Pin kernel and driver together and fail builds missing the module"),
            ("cloud-init settings ignored on a custom image", "Is cloud-init installed and was its state cleaned?", "Install cloud-init and clean its state before capturing the image"),
        ),
        real="Images are release artefacts. CI builds them monthly and on urgent fixes, scans them, records package versions and uploads to a staging MAAS before production. The platform team agrees the driver and CUDA compatibility with the teams whose containers run on top. Ansible applies only per-site settings. DCGM diagnostics on canaries gate promotion, and Terraform references the image name in a variable so rollback is a one-line change.",
        quiz=(
            ("Why pin the kernel and GPU driver together in an image?", "The driver module must be built for that kernel", ("MAAS rejects unpinned images", "Pinning speeds up PXE", "CUDA runs inside the BMC"), "A mismatch leaves no GPUs."),
            ("Under which name form are custom images uploaded?", "custom/NAME", ("ubuntu/latest only", "maas/system", "bmc/NAME"), "Custom resources use that prefix."),
            ("What makes rollback of a bad image easy?", "Publishing new versions and keeping the previous one", ("Overwriting the same name", "Deleting old images at once", "Editing hosts after deploy"), "Automation can point back."),
        ),
    ),
    _P + "09-troubleshooting-pxe-failures": Entry(
        explain="""Troubleshooting network boot is a search for the **last step that worked**. Guessing wastes hours; the console and a packet capture answer quickly.

1. **Power**: did the machine actually turn on? Check MAAS power state and the BMC.
2. **Firmware**: is it attempting network boot, on the expected NIC, in the expected mode?
3. **DHCP**: does a discover reach the rack, and does an offer leave it?
4. **Loader**: is the TFTP request served?
5. **Kernel and initramfs**: does the kernel start, find its NIC and fetch the root image?
6. **Scripts or installer**: does the environment report back to the region?

Each step has its own evidence, so change one thing at a time and retest.

#### Scope first
One machine suggests its NIC, port, cable or firmware settings. All machines on one VLAN suggests DHCP, relay or switch configuration. All machines everywhere suggests MAAS itself: services, images or DNS. A change that happened just before is a strong lead.

#### Traps
A later boot stage may use a different NIC name or lack a driver. A firewall can allow DHCP but block TFTP or HTTP. An old disk may boot silently when the firmware skips the network, which looks like MAAS ignoring you. Secure Boot rejects loaders it cannot verify.""",
        diagram="""nothing on screen ......... power / BMC
"Start PXE" then timeout .. VLAN, relay, DHCP range, rogue DHCP
offer, no file ............ TFTP / firewall / boot mode
loader, no kernel ......... boot config, images not synced
kernel, then stuck ........ NIC driver, HTTP path, DNS, region URL
runs, never "Ready" ....... script failure or cannot report back""",
        example="""One server of a new batch times out at PXE. Its neighbours work, so MAAS and the VLAN are fine. A capture on the rack shows nothing from its MAC. `lldpcli` output taken earlier from a neighbour shows the port numbering, and the switch shows this server's port in the default VLAN. The fix is a switch change, proven by seeing the discover appear.

Illustrative output (not captured from a live system):

```bash
$ sudo timeout 120 tcpdump -ni eth1 ether host 02:00:00:00:02:07
tcpdump: verbose output suppressed, use -v[v]... for full protocol decode
0 packets captured
$ maas admin events query hostname=node27 limit=2 | jq -r '.events[].type'
Powering on
Node changed status
```

Zero packets while MAAS powered it on: the problem is before MAAS.""",
        commands="""maas admin machine query-power-state SYSTEM_ID         # step 1
ipmitool -I lanplus -H BMC -U user -E sol activate     # watch firmware and kernel messages
sudo tcpdump -ni eth1 ether host 02:00:00:00:02:07     # step 3: anything from this MAC?
sudo tail -f /var/snap/maas/common/log/rackd.log       # step 4: file requests
maas admin boot-resources read                         # step 5: images present and complete
maas admin events query hostname=node27 limit=30       # timeline from MAAS
sudo tail -n 50 /var/snap/maas/common/log/maas.log     # controller side messages""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("PXE-E18: Server response timeout", "Capture whether TFTP replies leave the rack and return", "Permit UDP traffic for TFTP through firewalls between VLANs"),
            ("Secure Boot Violation at the loader", "Firmware message and boot file served", "Boot the signed shim chain or adjust Secure Boot keys deliberately"),
            ("Kernel panics or has no network in the temporary OS", "Console messages about the NIC or root", "Use a newer kernel or hardware enablement image for that NIC"),
            ("Commissioning runs but stays until timeout", "Can the machine reach the region URL?", "Fix routing or the configured MAAS URL so results can be reported"),
        ),
        real="Good teams keep this ladder as a runbook with the exact capture commands and console access steps, so the first responder can tell network from server from MAAS before escalating. MAAS events and rack logs are shipped to central logging, and alerts on failed commissioning or deployment include the hostname, VLAN and rack. Switch configuration history is checked alongside MAAS changes. Recurring causes get a preventive check, such as verifying LLDP neighbours and VLAN during intake.",
        quiz=(
            ("All machines on one VLAN fail to get an offer; others work. Where do you look first?", "DHCP or relay configuration for that VLAN", ("Each server's disks", "The BIOS battery of one host", "The image title"), "Scope points to the shared part."),
            ("A capture shows zero packets from a powered-on machine's MAC. What does that suggest?", "The fault is before MAAS: NIC, port, VLAN or boot settings", ("The image is corrupt", "The database is full", "cloud-init failed"), "MAAS never heard it."),
            ("The kernel boots but results never reach MAAS. What is a likely cause?", "The machine cannot reach the region URL", ("TFTP is blocked", "No DHCP offer was sent", "The machine is powered off"), "Earlier steps already worked."),
        ),
    ),
    _P + "10-enterprise-fleet-deployments": Entry(
        explain="""Deploying one server is a test; deploying two hundred is a logistics problem. The limits are bandwidth, controller load, power draw at switch-on, BMC responsiveness and how fast you can notice that something is wrong.

#### Capacity of the provisioning path
Every machine downloads a kernel, initramfs and image from a rack. Fifty simultaneous deploys on a 1 Gb/s rack interface share about 125 MB/s, so a 2 GB download each takes well over ten minutes before installation really starts. Give racks faster links, add rack controllers near the machines, keep images lean and deploy in batches.

#### Batching and gates
Choose a batch size you can afford to lose. Define success before starting (Deployed, cloud-init done, health checks) and a stop rule, such as halting when more than a small fraction fails. Spread batches across zones only if the change is already proven; while unproven, stay inside one.

#### Organisation
Resource pools separate teams, zones reflect power and network failure domains, tags express hardware class. Automation requests by constraint so hosts are interchangeable.

#### Many sites
One central region with racks at each site is simple but depends on the WAN. A separate MAAS per site survives isolation but needs configuration kept consistent from code. Choose by how independent a site must be.""",
        diagram="""Git (roles, user_data, image version)
     |
 orchestrator: batch 1 (canary: 2) -> gate -> batch 2 (20) -> gate -> ... (20)
     |                                  |
   MAAS region ---- rack(s) per site    +-- failed > threshold ? STOP, investigate
                      |
        zone A    zone B    zone C""",
        example="""200 nodes, rack uplink 10 Gb/s (about 1.25 GB/s), 2 GB transferred per machine. In batches of 20, downloads take about 32 seconds if the link is shared evenly, so the network is not the limit; installation and two reboots dominate. If a batch takes 25 minutes end to end, ten batches take a little over four hours. Running batches of 100 saves time but a bad image would break half the fleet before anyone looked.

Illustrative output (not captured from a live system):

```bash
$ head -20 ids.txt | xargs -P 5 -I{} maas ci machine deploy {} distro_series=jammy >/dev/null
$ maas ci machines read | jq -r '.[] | select(.zone.name=="az-a") | .status_name' \\
    | sort | uniq -c
     17 Deployed
      2 Deploying
      1 Failed deployment
```

One failure in 20 is above a 2 percent threshold: stop and read its log.""",
        commands="""maas ci zones read                                   # failure domains for batch planning
maas ci resource-pools read                          # who owns which machines
maas ci machines read pool=platform                  # candidates for this rollout
maas ci machine deploy SYSTEM_ID distro_series=jammy # launched with limited parallelism
maas ci events query level=ERROR limit=50            # common error across a batch
ip -s link show eth1                                 # rack interface saturation and drops
df -h /var/snap/maas                                 # controller disk for images and logs""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Many deploys time out only when started together", "Rack interface throughput and controller load", "Reduce batch size or add rack capacity near the machines"),
            ("Breakers trip when a row powers on", "Power telemetry at switch-on time", "Stagger power-on across racks"),
            ("Same failure repeats across a whole batch", "Compare installation logs of two failed hosts", "Halt the rollout and fix the shared image, user data or firmware"),
            ("Remote site cannot provision during a WAN outage", "Where the region and database run", "Run a local MAAS for sites that must operate independently"),
        ),
        real="A rollout is a change with an owner, a window and a dashboard showing batch progress. CI or an orchestrator drives MAAS through the API, Ansible configures the result, Kubernetes or the load balancer admits healthy nodes, and Prometheus provides the gate. Network and facilities teams are told the start time because of bandwidth and power draw. After the rollout, the failure list goes to the hardware queue, and the durations are recorded so the next estimate is based on measurement.",
        quiz=(
            ("What should be decided before a large rollout starts?", "The success checks and the condition that stops it", ("The colour of the rack labels", "Only the final host count", "Which log files to delete"), "Gates limit damage."),
            ("About how long does 100 GB take on a fully used 10 Gb/s link?", "About 80 seconds", ("About 8 seconds", "About 15 minutes", "About 2 hours"), "10 Gb/s is about 1.25 GB per second."),
            ("A whole batch fails the same way. What is the right response?", "Stop and fix the shared cause", ("Retry the batch until it passes", "Continue with a bigger batch", "Delete the failed machines"), "A common cause will repeat."),
        ),
    ),
}
