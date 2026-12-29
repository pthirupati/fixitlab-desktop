"""Bare Metal & MAAS: Zero to Hero (ten course modules, operator's view of a physical fleet)."""
from __future__ import annotations

from .entry import Entry

_P = "baremetal-maas-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-pxe-boot-and-dhcp-tftp-chain": Entry(
        explain="""Under MAAS, a network boot is a chain of small hand-offs, and knowing which link broke saves hours. The NIC firmware asks for DHCP on the VLAN it is plugged into. The rack controller's DHCP server answers with an address and a boot file chosen for the client architecture. The firmware fetches that file over TFTP; on UEFI x86-64 it is a signed shim that loads GRUB. The boot loader then requests its configuration by MAC address, so MAAS can give each machine a different answer according to its state.

That last step is the key idea. The same machine boots into an enlistment environment when unknown, a commissioning environment when being tested, an installer when deploying, and is told to boot from its local disk once deployed. MAAS expects network boot to stay **first** in the boot order, so it can always take control.

#### The kernel stage
After the loader, the kernel and initramfs are fetched (over HTTP in current releases) and a root filesystem image is downloaded from the rack. A machine that shows a kernel banner and then fails has passed DHCP and TFTP already.

#### Crossing subnets
If the machine's VLAN is not attached to the rack controller, the router must relay DHCP to it, and MAAS must be told the VLAN is relayed so it builds the matching scope. TFTP is UDP, so firewalls between the machine and rack must allow it as well as the HTTP and reporting ports.""",
        diagram="""NIC firmware
  | 1 DHCP            <- rack DHCP: address + boot file
  | 2 TFTP            <- shim -> GRUB
  | 3 config for MAC  <- region decides: enlist | commission | deploy | local
  | 4 kernel + initrd <- rack HTTP
  | 5 root image      <- rack HTTP
  v
ephemeral Ubuntu reports back to MAAS""",
        example="""Machine `node14` shows the GRUB banner, then boots its old operating system instead of installing, although you pressed Deploy. DHCP and TFTP clearly work. MAAS has the machine's boot MAC registered for `eno1`, but the firmware is booting from `eno2`, which MAAS does not know, so it receives the answer for an unknown interface. Put `eno1` first in the UEFI boot order, or register the correct MAC.

To localise any failure, note the last thing printed on the console and match it to a step in the diagram.

Illustrative output (not captured from a live system):

```bash
$ sudo tcpdump -ni eth1 port 67 or port 69
IP 0.0.0.0.68 > 255.255.255.255.67: BOOTP/DHCP, Request from 02:00:00:00:00:0e
IP 10.20.0.1.67 > 10.20.0.114.68: BOOTP/DHCP, Reply
IP 10.20.0.114.2070 > 10.20.0.1.69: TFTP, RRQ "bootx64.efi" octet
```""",
        commands="""sudo tcpdump -ni eth1 port 67 or port 68 or port 69   # which step reaches the rack
sudo tail -f /var/snap/maas/common/log/rackd.log        # TFTP requests as served (snap install)
maas admin machine read SYSTEM_ID                       # boot_interface and its MAC
maas admin vlans read FABRIC_ID                         # dhcp_on, relay_vlan and primary_rack
maas admin ipranges read                                # a dynamic range must exist
sudo ss -lunp | grep -E ':(67|69) '                     # DHCP and TFTP listening on the rack""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("No DHCP offer on the console", "tcpdump on the rack shows no request, or a request with no reply", "Enable MAAS DHCP or a relay for that VLAN and add a dynamic range"),
            ("Offer arrives from an unexpected server", "Server identifier in the captured OFFER", "Remove the rogue DHCP service and enable DHCP snooping on access ports"),
            ("Machine boots its old disk during deploy", "Boot order and which MAC is the boot interface", "Put the registered network interface first in the boot order"),
            ("Kernel loads, then cannot fetch the root image", "Console URL errors; firewall between machine and rack", "Open the HTTP path from the provisioning subnet to the rack"),
        ),
        real="The network team configures provisioning VLANs, relays and snooping trust on uplinks; the platform team owns MAAS. A mistake on either side looks identical at the console, so both keep a shared packet-capture runbook. Switch port templates are applied by automation when a server is racked, with the inventory record driving the VLAN. Monitoring alerts on rack service failures and on a rising count of failed deployments, which usually appears before anyone reports a broken VLAN.",
        quiz=(
            ("How does MAAS give each machine a different boot behaviour?", "It answers the boot loader according to the MAC and machine state", ("It installs a different DHCP server per machine", "It flashes new NIC firmware each time", "It changes the BMC password"), "State drives the boot configuration."),
            ("A console shows the kernel booting, then an image download error. What already works?", "DHCP and TFTP", ("Nothing on the network", "Only the BMC", "The deployed OS"), "Those steps come before the kernel."),
            ("Why keep network boot first in the order on MAAS machines?", "MAAS can then direct the machine at every restart", ("Disks cannot boot under UEFI", "TFTP replaces the disk", "It makes the OS faster"), "Deployed machines are told to boot locally."),
        ),
    ),
    _P + "02-maas-regions-racks-and-fabrics": Entry(
        explain="""Scaling MAAS is mostly deciding where each role lives. The **region** (API, UI, image store and PostgreSQL) is central. A **rack controller** must be able to reach its machines: it serves their DHCP and boot files and sends power commands to their BMCs. Put racks close to the hardware, for example one pair per hall or per provisioning domain, not necessarily one per physical rack despite the name.

#### Network model
A **fabric** is a set of interconnected switches. Inside a fabric, **VLANs** are unique by ID; the same VLAN ID in two fabrics means two separate networks. Each **subnet** belongs to a VLAN. A **space** groups subnets with the same purpose or trust level, so tools such as Juju can ask for a role instead of a subnet.

#### High availability
Region HA means several region controllers sharing one PostgreSQL database that has its own replication and failover, with a virtual IP or load balancer in front of the API. The controllers do not make the database redundant for you. Rack HA means two rack controllers on the same VLAN with a primary and secondary assigned for DHCP; power actions can use any rack that reaches the BMC.

#### Failure domains
Losing the region stops API actions and new provisioning; already deployed machines keep running because they boot from local disk if configured to fall through. Losing all racks on a VLAN removes DHCP there, including for hosts that lease from MAAS.""",
        diagram="""                 VIP / load balancer
                  /                \\
            region-1              region-2
                  \\                /
                PostgreSQL primary -> replica
          +------------------+------------------+
     hall A: rack-a1 + rack-a2          hall B: rack-b1 + rack-b2
        fabric-a: VLAN 100 pxe             fabric-b: VLAN 100 pxe
        (same VLAN ID, different networks)""",
        example="""A company adds a second hall 30 km away. Stretching the provisioning VLAN across the link would make DHCP and image transfer depend on the WAN. Instead, deploy two rack controllers in the new hall, register its switching as a new fabric, and keep VLAN ID 100 there too: MAAS treats it as a separate network because the fabric differs. Images sync from the region to the racks once, then machines download locally.

Illustrative output (not captured from a live system):

```bash
$ maas admin fabrics read | jq -r '.[] | [.id,.name,(.vlans|length)] | @tsv'
0	fabric-a	3
1	fabric-b	2
$ maas admin vlan update 1 100 dhcp_on=true primary_rack=rk3b9q secondary_rack=8xwm4c \\
    | jq '{dhcp_on, primary_rack, secondary_rack}'
{ "dhcp_on": true, "primary_rack": "rk3b9q", "secondary_rack": "8xwm4c" }
```""",
        commands="""maas admin region-controllers read      # every region host and its version
maas admin rack-controllers read        # racks, interfaces and service states
maas admin fabrics read                 # fabrics and the VLANs in each
maas admin spaces read                  # purpose groupings and their subnets
maas admin vlans read FABRIC_ID         # primary_rack and secondary_rack for DHCP
sudo maas status                        # services on this controller
psql -h db01 -U maas -c 'select pg_is_in_recovery();'   # false on the writable primary""",
        failures=(
            ("Two VLANs with the same ID appear as one network", "Fabric membership of the rack interfaces", "Model the second switching domain as its own fabric"),
            ("DHCP stops when one rack controller is down", "VLAN has no secondary_rack", "Assign a secondary rack controller to the VLAN"),
            ("UI fails after a database failover", "Region logs for database connection errors", "Point the region controllers at a database virtual IP or failover name"),
            ("Deploys in a remote hall are very slow", "Which rack served the image download", "Place a rack controller in that hall on the machines' network"),
        ),
        real="The region and database are treated as tier-one services: backed up, monitored, patched in order and restored in drills. All controllers run the same MAAS version, and upgrades follow the documented region-then-rack order after a database backup. NetBox or a similar source of truth defines fabrics and VLANs, and Terraform's MAAS provider applies them, so a new hall is a reviewed pull request. Load balancers come from the network team, TLS certificates from the internal CA, and Prometheus scrapes MAAS metrics for service health and image sync.",
        quiz=(
            ("Can the same VLAN ID exist twice in one MAAS?", "Yes, if the VLANs are in different fabrics", ("No, IDs are unique everywhere", "Only on the same rack controller", "Only for BMC networks"), "Fabric separates them."),
            ("What is needed for region high availability besides extra region controllers?", "A replicated database and a shared API address", ("A second web browser", "Identical server hostnames", "DHCP on each region"), "The database is its own concern."),
            ("Where should rack controllers be placed?", "With network access near the machines they boot and power", ("Only in the cloud", "On each deployed node", "Behind the users' VPN"), "They serve boot traffic locally."),
        ),
    ),
    _P + "03-commissioning-and-hardware-testing": Entry(
        explain="""Commissioning tells you what a server contains; testing tells you whether you should trust it. Treat the two as an **acceptance gate**: nothing joins the pool until it matches what was ordered and survives load.

MAAS boots the machine into a temporary environment, runs built-in scripts that record hardware, then any selected test scripts. The default test is a quick drive check (`smartctl-validate`). Longer options exercise memory (`memtester`, `stressapptest`), CPU (`stress-ng`) and storage (`badblocks`, `fio`). Destructive disk tests erase data, so they belong to intake, never to a machine that holds anything.

#### Acceptance criteria
Write them down: exact CPU count, DIMM count and total memory, number and size of drives, NIC speeds, BIOS and BMC versions, and pass results from a burn-in long enough to expose early failures. A server with 510 GB instead of 512 GB may only be reserved memory; 448 GB is a missing DIMM.

#### Trade-off
A 24 hour burn-in delays capacity by a day but moves early-life failures to a time when the vendor will replace parts and no service is affected. Short re-tests after a repair target only the replaced component.

A failed test leaves the machine visibly failed. Do not override it to meet a deadline; record the result and open the vendor case.""",
        diagram="""rack and cable
     |
  commission  (inventory)  --mismatch with order-->  return to vendor
     |
  quick tests (drives)     --fail-->  Failed testing -> repair -> retest
     |
  burn-in (CPU, RAM, disk) --fail-->  same loop
     |
   Ready, tagged by hardware class""",
        example="""Thirty identical servers arrive. Commissioning reports 1 TiB of memory on 29 and 960 GiB on one. That is one 64 GiB DIMM short, which would never fail a boot test and would surface months later as a mysterious scheduling problem. Reseat, recommission, compare again; if still missing, raise a vendor case with the slot name from the BMC inventory.

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[] | [.hostname,.memory,.cpu_count,.status_name]|@tsv'
node01	1048576	128	Ready
node02	983040	128	Ready
node03	1048576	128	Failed testing
```

MAAS reports memory in MiB. `node02` passed tests and still fails acceptance, which is why the comparison with the order is a separate check.""",
        commands="""maas admin machine commission SYSTEM_ID testing_scripts=smartctl-validate
maas admin machine test SYSTEM_ID testing_scripts=memtester,stress-ng-cpu-long   # retest only
maas admin node-script-results read SYSTEM_ID           # each script with its status
maas admin node-scripts read type=testing               # tests available on this MAAS
maas admin machine read SYSTEM_ID                       # cpu_count, memory (MiB), disks
maas admin machine override-failed-testing SYSTEM_ID    # exists; use only with a recorded reason""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Failed testing on smartctl-validate", "Open the script result for the drive's SMART report", "Replace the named drive and run the storage test again"),
            ("Machine passes but has less memory than ordered", "Compare the memory field with the purchase specification", "Reseat or replace the missing DIMM and recommission"),
            ("Failed commissioning with no hardware results", "Console and event log for boot or network errors", "Repair the network boot path before suspecting the hardware"),
            ("Burn-in makes servers shut down", "BMC event log for temperature events", "Correct cooling in that rack before repeating the test"),
        ),
        real="Intake is automated: a new machine enlists, automation sets its BMC credentials, commissions it, compares the JSON with the order in NetBox and tags it by class. Only passing machines enter a resource pool that Terraform or Juju can allocate from. Failures open tickets with script output attached, and repeated failures from one delivery batch are escalated to the vendor. Teams keep the results, because a later dispute about a part is easier when you can show the machine arrived that way.",
        quiz=(
            ("Why compare commissioning data with the purchase order?", "Missing parts can pass tests and still be missing", ("MAAS cannot count memory", "Tests replace the inventory step", "It updates BMC firmware"), "Tests check what is present."),
            ("When may destructive disk tests be run?", "Only on machines whose disks hold nothing needed", ("On any deployed database server", "Only during business peaks", "Never under any circumstances"), "They overwrite data."),
            ("What is the point of burn-in before production?", "Expose early failures while no service depends on the machine", ("Make the CPU permanently faster", "Encrypt the drives", "Register the warranty"), "Early-life faults show under load."),
        ),
    ),
    _P + "04-ipmi-bmc-power-management": Entry(
        explain="""MAAS can only provision what it can power. Every machine has a **power type** (IPMI, Redfish, virsh, proxmox and others) and parameters such as BMC address, user and password. The rack controller, not your laptop, sends the commands, so the rack must have a route to the management network.

For IPMI machines, enlistment and commissioning can configure the BMC automatically: MAAS creates its own BMC account from inside the temporary environment. That is convenient and also a change to your BMC users, so decide whether your site wants it or wants credentials pre-set by another process.

#### What MAAS does with power
Commission and deploy power the machine on or cycle it, then wait for it to call home. It also polls power state periodically. A BMC that answers slowly, limits concurrent sessions or hangs produces failures that look like provisioning problems.

#### Settings worth knowing
`power_driver` selects `LAN` (IPMI 1.5) or `LAN_2_0` (lanplus); modern BMCs want 2.0. The boot type matters for UEFI versus legacy. Some platforms need workaround flags.

#### Security
The MAAS database holds every BMC password, making MAAS a high-value target: restrict who has admin, protect API keys, keep BMCs on an isolated VLAN and never give production hosts a route to it.""",
        diagram="""admin / API -> region -> rack controller --UDP 623 or HTTPS--> BMC -> server power
                                  |
                         must route to mgmt VLAN
production VLANs  -----X-----  mgmt VLAN  (no route from workloads)""",
        example="""After a switch replacement, 18 machines show power state **Error**, all in one rack; their operating systems still work. The pattern (one rack, hosts fine) points at the management path, not at MAAS or the servers. Testing from the rack controller confirms it: no answer from any BMC in that subnet, because the new switch left the management ports on the default VLAN.

Test from the same machine MAAS uses. A successful test from your laptop proves a different path.

Illustrative output (not captured from a live system):

```bash
$ ipmitool -I lanplus -H 10.0.3.21 -U maas -E power status   # run on the rack controller
Error: Unable to establish IPMI v2 / RMCP+ session
$ ip route get 10.0.3.21
10.0.3.21 via 10.0.0.1 dev eth0 src 10.0.0.5
$ maas admin machine query-power-state x7hq3d
{ "state": "error" }
```""",
        commands="""maas admin machine power-parameters SYSTEM_ID      # what MAAS will use (shows secrets: take care)
maas admin machine query-power-state SYSTEM_ID     # live query through a rack
maas admin machine update SYSTEM_ID power_type=ipmi power_parameters_power_address=10.0.3.21 power_parameters_power_user=maas power_parameters_power_pass=... power_parameters_power_driver=LAN_2_0
ipmitool -I lanplus -H 10.0.3.21 -U maas -E mc info        # BMC firmware version, from the rack
ipmitool -I lanplus -H 10.0.3.21 -U maas -E user list 1    # which accounts exist on channel 1
maas admin machine power-off SYSTEM_ID stop_mode=soft      # ask the OS to shut down""",
        machine="datacenter-bmc-power",
        run=("ipmitool power status", "ipmitool fru"),
        failures=(
            ("Power state Error for every machine in one rack", "Ping and ipmitool from the rack controller to that subnet", "Restore the management VLAN and routing from the rack to the BMCs"),
            ("Power state Error for a single machine", "Run ipmitool with the stored credentials", "Reset the BMC account password and update the power parameters"),
            ("Commission says power on succeeded but nothing happens", "Check the address belongs to the intended server via FRU", "Correct the swapped BMC address after matching serial numbers"),
            ("Intermittent power timeouts", "BMC firmware version and how many tools poll it", "Update the BMC firmware and reduce other IPMI polling"),
        ),
        real="BMC addresses are assigned from the inventory system and set before racking is signed off. Where policy requires it, a vault rotates BMC passwords and a job updates MAAS power parameters in the same step, so the two never diverge. Monitoring counts machines in power error, a leading indicator of management network trouble. Security scans the management VLAN for default accounts, and firewall rules allow only rack controllers, monitoring and a bastion. Other tools needing power control call the MAAS API instead of holding their own copies of the credentials.",
        quiz=(
            ("Which host actually sends power commands to a BMC under MAAS?", "A rack controller", ("The administrator's laptop", "The deployed machine itself", "The PostgreSQL server"), "Test reachability from there."),
            ("All BMCs in one rack fail while hosts run fine. Most likely?", "The management network to that rack is broken", ("All the operating systems crashed", "The image sync failed", "DNS zone expiry on the hosts"), "The common factor is the path."),
            ("Why is MAAS a high-value security target?", "It stores credentials that control power and installation for the fleet", ("It serves the public website", "It holds user application data", "It has root on every container registry"), "Control of MAAS is control of the hardware."),
        ),
    ),
    _P + "05-vlans-subnets-and-static-routes": Entry(
        explain="""A deployed server usually sits on several networks: provisioning, production, storage, sometimes a dedicated cluster network. MAAS writes this into the installed OS, so describing it correctly in MAAS means machines come up configured.

A VLAN is a layer 2 segment identified by an 802.1Q tag; one untagged VLAN can exist on a port, the rest arrive tagged. On the server you model a tagged network as a VLAN interface on a physical NIC or bond (for example `bond0.200`). The switch port must carry the same tags, or the interface comes up and no traffic passes.

#### Gateways
A host should normally have **one default gateway**. Additional networks reached through routers need specific routes. In MAAS, a **static route** says: for machines on source subnet A, reach destination subnet B through gateway G on A. MAAS includes it when deploying machines on that source subnet. Changing the route in MAAS does not rewrite hosts that are already deployed.

#### Addressing modes per interface
Auto assign (MAAS picks a static address from the subnet), DHCP, a chosen static address, or link up with no address for bridges and storage trunks. Reserve ranges in MAAS for gateways, VIPs and appliances so auto assignment never collides with them.""",
        diagram="""server
 eno1 ---- VLAN 100 (untagged)  10.20.0.0/24  provisioning, no default route
 bond0 --- VLAN 200 (tagged)    10.30.0.0/24  production    default gw 10.30.0.1
      \\--- VLAN 300 (tagged)    10.40.0.0/24  storage       MTU 9000
                                   |
                     static route: 10.50.0.0/16 via 10.40.0.1""",
        example="""Storage nodes must reach a backup network `10.50.0.0/16` over the storage VLAN, not the production gateway. Without a route, packets leave through the default gateway, where a firewall drops them, and it looks like a backup software fault. Add a MAAS static route with the storage subnet as source, then deploy. For already deployed nodes, apply the same route with netplan through Ansible so MAAS and reality agree.

Illustrative output (not captured from a live system):

```bash
$ ip route get 10.50.4.10
10.50.4.10 via 10.30.0.1 dev bond0.200 src 10.30.0.14
$ maas admin static-routes create source=10.40.0.0/24 destination=10.50.0.0/16 \\
    gateway_ip=10.40.0.1
$ ip route get 10.50.4.10          # after deploy
10.50.4.10 via 10.40.0.1 dev bond0.300 src 10.40.0.14
```""",
        commands="""maas admin subnets read                       # cidr, gateway_ip and VLAN per subnet
maas admin static-routes read                 # source, destination, gateway
maas admin interfaces read SYSTEM_ID          # NICs, bonds, VLAN interfaces and links
maas admin interfaces create-vlan SYSTEM_ID vlan=VLAN_OBJECT_ID parent=BOND_ID
ip -d link show bond0.300                     # confirms the 802.1Q id on the host
ip route show                                 # exactly one default route expected
ip route get 10.50.4.10                       # which interface and gateway will be used
sudo netplan get                              # the configuration cloud-init wrote""",
        failures=(
            ("VLAN interface is up but nothing replies", "tcpdump on the parent for tagged frames; switch trunk list", "Add the VLAN to the allowed list on the switch port"),
            ("Reply traffic leaves by the wrong interface", "ip route show has two default routes", "Keep one default gateway and use static routes for the rest"),
            ("New deploys have the route but old hosts do not", "Deploy date compared with the route change", "Push the route to existing hosts with netplan and Ansible"),
            ("Address conflict on a VIP", "arping the address and check MAAS reservations", "Create a reserved IP range covering appliance and virtual addresses"),
        ),
        real="Subnets, VLANs, ranges and static routes are declared with Terraform from the same source of truth that generates switch configuration, so a tag added on one side cannot be forgotten on the other. Ansible maintains routes on long-lived hosts. Kubernetes and Ceph depend on this layer: cluster, pod underlay and replication networks map to specific interfaces, and an MTU mismatch shows up as stalled storage. Network monitoring watches interface errors and BGP or gateway health, and every change to a shared gateway goes through network change control.",
        quiz=(
            ("How many default gateways should a multi-homed server normally have?", "One", ("One per interface", "One per VLAN tag", "None at all"), "Use specific routes for other networks."),
            ("Does adding a MAAS static route change already deployed hosts?", "No, it is applied at deployment", ("Yes, within a minute", "Yes, after a BMC reset", "Only on BIOS machines"), "Update existing hosts separately."),
            ("A tagged VLAN interface gets no traffic. What on the network side is most suspect?", "The switch port does not carry that VLAN", ("The BMC password", "The image checksum", "The PostgreSQL replica"), "Both ends must agree on the tag."),
        ),
    ),
    _P + "06-image-customization-and-cloud-init": Entry(
        explain="""There are several places to customise a MAAS deployment, and choosing the right one keeps the estate maintainable.

- **Images** (custom or synced Ubuntu): content every machine needs, baked once. Fast to deploy, slower to change.
- **Curtin preseed**: actions during installation, inside the target disk.
- **cloud-init user data**: supplied per deploy request; runs at first boot with the machine's own identity.
- **Tags with kernel options**: hardware-class kernel parameters.
- **Configuration management**: everything that changes over the machine's life.

The rule of thumb: the later a change is applied, the easier it is to alter. Put little in the image, a bootstrap in cloud-init, and the role in Ansible.

#### User data through MAAS
User data may be a `#cloud-config` document or a shell script starting with `#!`. Through the API it is passed base64 encoded in `user_data`. MAAS also supplies its own vendor data (SSH keys of the deploying user, reporting), so your document should add rather than assume it is the only source. The default login user on Ubuntu images is `ubuntu`, using keys, not passwords.

#### Make it safe to fail
If first boot fails, MAAS may already show Deployed, because installation succeeded. Have the script report its own result, and check `cloud-init status` before the node takes work.""",
        diagram="""image (synced or custom)          built rarely, identical everywhere
   + curtin preseed               during install, on the target disk
   + cloud-init user_data         first boot, per deploy request
   + Ansible                      day 2, repeatable
 -----------------------------------------------------------------
 easier to change  ---->  the lower in this list you put it""",
        example="""Every new node needs the company CA certificate, an NTP server and a monitoring agent registration. The CA and NTP go in cloud-config. The agent token does not: user data is readable on the node by root and may be visible in MAAS, so Ansible fetches the token from a vault afterwards.

```yaml
#cloud-config
package_update: true
packages: [chrony]
ca_certs:
  trusted:
    - |
      -----BEGIN CERTIFICATE-----
      (your CA)
      -----END CERTIFICATE-----
runcmd:
  - [systemctl, enable, --now, chrony]
```

Illustrative output (not captured from a live system):

```bash
$ maas admin machine deploy x7hq3d distro_series=jammy \\
    user_data="$(base64 -w0 user-data.yaml)" | jq -r .status_name
Deploying
$ ssh ubuntu@10.30.0.14 cloud-init status
status: done
```""",
        commands="""cloud-init schema -c user-data.yaml                    # validate before deploying
base64 -w0 user-data.yaml                              # GNU base64: single line for the API
maas admin machine deploy SYSTEM_ID distro_series=jammy user_data="$(base64 -w0 user-data.yaml)"
maas admin tag update-nodes gpu add=SYSTEM_ID          # hardware-class tag
ssh ubuntu@NODE cloud-init status --long               # did first boot really succeed
ssh ubuntu@NODE sudo cat /var/log/cloud-init-output.log
ssh ubuntu@NODE cat /proc/cmdline                      # kernel options that were applied""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Deployed, but packages from user data are absent", "cloud-init status --long and the output log", "Fix the failing module and redeploy, checking mirror and proxy access"),
            ("User data appears to be ignored completely", "First line and encoding of what was sent", "Start the document with #cloud-config and base64 encode it once"),
            ("Deploy succeeds but SSH is refused", "Which user and key were used", "Log in as the image's default user with a key registered in MAAS"),
            ("Secret found in instance data", "cloud-init query userdata as root", "Remove secrets from user data and fetch them at configuration time"),
        ),
        real="User data templates are kept in Git and rendered by Terraform for each machine role, so a review catches mistakes before a fleet deploy. CI validates the schema. Images carry what rarely changes; Ansible applies the rest and runs on a schedule to correct drift. Proxies and package mirrors come from the platform team, and a broken mirror shows up as many nodes reaching Deployed yet half configured. A health gate (agent present in Prometheus, cloud-init done) is what admits a node into Kubernetes.",
        quiz=(
            ("Where should a value that changes often be applied?", "In configuration management after deployment", ("Baked into the base image", "In the BMC settings", "In the DHCP range"), "Later layers are easier to change."),
            ("A machine shows Deployed but first-boot setup failed. How is that possible?", "Installation finished before cloud-init ran the user data", ("MAAS never reports failures", "Deployed means the BMC is on", "cloud-init runs before installation"), "Check cloud-init on the node."),
            ("Why keep tokens out of user data?", "It can be read back from the node and management system", ("cloud-init rejects long strings", "Tokens slow the boot", "MAAS cannot send text"), "User data is not a secret store."),
        ),
    ),
    _P + "07-gpu-nodes-and-thermal-management": Entry(
        explain="""A multi-GPU server changes what a rack and a provisioning process must handle. A single 8-GPU system can draw around 10 kW, so a rack that held twenty web servers may hold only a few of these, limited by power and cooling. Check the vendor's figures for your exact model.

GPUs protect themselves by lowering clocks when they reach temperature or power limits. The node stays up and jobs keep running, only slower, so thermal trouble hides unless someone watches clocks and throttle reasons. In distributed training one throttled GPU holds back every other worker.

#### Cooling
Air-cooled systems need the full front-to-back airflow they were designed for: blanking panels, no cables across intakes, and inlet temperature within the vendor's range. Liquid-cooled systems add coolant distribution units, flow and leak monitoring, and facilities procedures.

#### Provisioning differences
GPU nodes often need specific kernel options (for example IOMMU settings), Secure Boot decisions for the driver module, and a driver stack installed after deploy. Tag them in MAAS so these apply only to them. Commissioning on the stock environment confirms the devices are on the PCIe bus; it does not prove they hold up under load. Run a GPU burn-in and a multi-GPU communication test after installing the driver, before the node joins a cluster.""",
        diagram="""rack power budget ---> how many GPU nodes
cold aisle -> [intake][GPU tray ====][PSU][exhaust] -> hot aisle
MAAS: commission (devices present?) -> tag gpu -> deploy
post-deploy: driver -> dcgmi diag -> burn-in -> join scheduler
telemetry: DCGM exporter + BMC sensors -> Prometheus -> alerts""",
        example="""One node in an 8-node training set is consistently slow, and every job is paced by it. Its GPUs report high temperature and a thermal slowdown; the others do not. The BMC shows inlet temperature several degrees above its neighbours. The node sits above an empty, unblanked space, so exhaust air recirculates to its intake. Fitting panels fixes it. No driver reinstall would have.

Illustrative output (not captured from a live system):

```bash
$ nvidia-smi --query-gpu=index,temperature.gpu,clocks.sm --format=csv
index, temperature.gpu, clocks.sm [MHz]
0, 61, 1980 MHz
1, 87, 1110 MHz
$ ipmitool sdr type Temperature | grep -i inlet
Inlet Temp       | 04h | ok  |  7.1 | 34 degrees C
```""",
        commands="""lspci | grep -i nvidia                       # all GPUs visible on the bus
nvidia-smi -q -d PERFORMANCE                 # active clock slowdown reasons
nvidia-smi -q -d TEMPERATURE                 # current value and slowdown threshold
nvidia-smi -q -d POWER                       # draw against the configured limit
dcgmi diag -r 3                              # longer diagnostic; run on an idle node
ipmitool sdr type Temperature                # inlet and exhaust seen by the BMC
ipmitool sdr type Fan                        # a failed or slow fan
dmesg -T | grep -i xid                       # GPU error events reported by the driver""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi -L", "nvidia-smi topo -m"),
        failures=(
            ("Job throughput drops on one node only", "Throttle reasons and temperatures against healthy peers", "Correct airflow or replace the failed fan on that node"),
            ("GPU missing after commissioning or reboot", "lspci count and BMC event log", "Power down fully and reseat or replace the GPU or baseboard component"),
            ("Breaker trips when a large job starts", "Rack power telemetry at job start against rating", "Move nodes to reduce rack load or set a GPU power limit"),
            ("Driver will not load after deploy", "mokutil --sb-state and dmesg for rejected signature", "Use a signed driver package or enrol the signing key"),
        ),
        real="Facilities, network and platform teams plan GPU capacity together, because a delivery that the hall cannot power sits in boxes. MAAS tags drive the Ansible playbook that installs drivers, the container toolkit and firmware; Kubernetes or Slurm receives the node only after diagnostics pass. DCGM exporter and BMC data feed Prometheus, with alerts on throttling, Xid errors and inlet temperature. Schedulers drain a node automatically on serious GPU errors, and vendor support cases include the diagnostic output and serial numbers.",
        quiz=(
            ("What happens when a GPU reaches its thermal limit?", "It lowers its clocks and keeps running more slowly", ("The server always powers off", "MAAS redeploys it", "The driver uninstalls"), "So watch throttle reasons."),
            ("Does passing MAAS commissioning prove GPUs are healthy under load?", "No, run GPU diagnostics after installing the driver", ("Yes, fully", "Yes, if the BMC is on", "Only for liquid cooling"), "Commissioning is an inventory step."),
            ("What usually limits GPU server count per rack?", "Power and cooling", ("Rack unit labels", "DHCP leases", "Number of BMC users"), "Dense nodes draw many kilowatts."),
        ),
    ),
    _P + "08-juju---ansible-handoff-after-deploy": Entry(
        explain="""MAAS finishes when an operating system boots and accepts your SSH key. The **handoff** is the moment another tool takes responsibility, and it fails when nobody defines it.

**Juju** treats MAAS as a cloud. You add it with its endpoint and API key, bootstrap a controller onto a machine, then deploy **charms**; Juju asks MAAS for machines that meet constraints, installs its agent and manages the application's lifecycle and relations. Juju owns those machines: releasing one behind its back confuses its model.

**Ansible** is agentless and works over SSH. It needs an inventory, ideally generated from MAAS so it cannot go stale, built from hostnames, tags and zones. Playbooks should be idempotent: running twice changes nothing the second time.

#### Make the contract explicit
State what a handed-over machine guarantees: OS release, SSH access for the automation user, correct networking and time, cloud-init finished. The consumer verifies these before doing work.

#### Avoid two owners
Use Juju where charms provide the operations you want (OpenStack, Ceph, databases) and Ansible for host baselines, but never let both write the same file or package. Decide one owner per layer and record it, and tag machines in MAAS with who consumes them.""",
        diagram="""             MAAS (power, OS, network)
              /                     \\
   juju bootstrap/deploy        deploy via Terraform or CLI
   constraints: tags=ceph             |
              |                 inventory from MAAS API
        charms + relations            |
        (Juju owns them)        ansible-playbook baseline.yml""",
        example="""A playbook run starts immediately after `deploy` is requested and fails with `UNREACHABLE` on every host: the machines are still installing. A fixed `sleep` is fragile. Wait on facts: MAAS status Deployed, then SSH reachable, then cloud-init done.

```yaml
- hosts: new_nodes
  gather_facts: false
  tasks:
    - ansible.builtin.wait_for_connection:
        timeout: 1800
    - ansible.builtin.command: cloud-init status --wait
      changed_when: false
    - ansible.builtin.setup:
```

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[] | select(.tag_names|index("web")) \\
    | select(.status_name=="Deployed") | .hostname + " ansible_host=" + .ip_addresses[0]'
web01 ansible_host=10.30.0.21
web02 ansible_host=10.30.0.22
```""",
        commands="""juju add-cloud                                   # interactive: type maas, give the endpoint
juju add-credential mymaas                       # paste the MAAS API key
juju bootstrap mymaas maas-controller            # uses one MAAS machine as controller
juju deploy ubuntu --constraints tags=ceph       # asks MAAS for a tagged machine
juju status                                      # machine and unit states
ansible -i inventory.ini new_nodes -m ping       # reachability as the automation user
ansible-playbook -i inventory.ini baseline.yml --check --diff   # preview changes""",
        failures=(
            ("Ansible reports UNREACHABLE right after deploy", "MAAS status and whether SSH answers yet", "Wait for Deployed, the connection and cloud-init before tasks run"),
            ("juju deploy stays pending with no matching machine", "juju status message and MAAS tags and states", "Make a Ready machine satisfy the constraints"),
            ("Juju shows a unit lost after manual release", "juju status against the MAAS machine list", "Remove the machine through Juju and let it release the hardware"),
            ("Settings flip back and forth between runs", "Which tool last wrote the file", "Give each file and package a single owning tool"),
        ),
        real="A typical pipeline has Terraform allocate and deploy, a dynamic inventory read tags from MAAS, and CI run the baseline playbook (users, hardening, time, monitoring agent, directory join). Kubernetes installers or Juju charms then add the platform. Credentials for MAAS, Juju and SSH come from a vault. Prometheus target discovery fed from the same data means a new node is monitored from its first minute. Decommissioning runs the chain backwards: remove from the cluster, unregister, then release in MAAS.",
        quiz=(
            ("What should consume MAAS data to stay accurate after machines change?", "A generated inventory", ("A hand-edited host list", "A copy in a wiki", "The DHCP lease file only"), "Generate from the source of truth."),
            ("How does Juju obtain servers from MAAS?", "It requests machines matching constraints through the MAAS API", ("It network boots them itself", "It scans the subnet for SSH", "It reads the BMC directly"), "MAAS is registered as a cloud."),
            ("Why not release a Juju-managed machine directly in MAAS?", "Juju's model still expects it to exist", ("MAAS forbids all releases", "It deletes the Juju controller", "It changes the image"), "Remove it through the owner."),
        ),
    ),
    _P + "09-storage-fabrics-and-raid-controllers": Entry(
        explain="""Storage is configured at two levels that must not be confused. A **hardware RAID controller** presents logical volumes; the OS, and MAAS, see those volumes, not the member drives. **Software storage** is what MAAS can build at deploy time on the devices it sees: partitions, LVM, md RAID, bcache and some filesystems, using a layout such as flat, lvm, bcache or custom.

So hardware arrays are created before commissioning, through the BMC or controller tools, and software layouts are defined in MAAS while the machine is Ready. If you change the controller configuration, recommission so MAAS sees the new devices.

#### RAID or HBA mode
Distributed storage such as Ceph replicates across nodes and wants each drive presented individually (HBA or passthrough mode). Stacking it on hardware RAID hides drive health and adds little. A small mirrored pair for the OS is common alongside passthrough data drives.

#### Storage networks
Local disks are not the only source. SAN LUNs arrive over Fibre Channel or iSCSI with multiple paths, which needs multipath so one LUN does not look like several disks. NFS and NVMe over TCP or RDMA use the IP network, often on a dedicated VLAN with a larger MTU. Disconnect or zone away SAN LUNs during first installation where possible, so no installer can write to a shared volume by mistake.""",
        diagram="""drives -> RAID controller (RAID1 for OS | passthrough for data)
                 |
         block devices seen by Linux: sda, sdb, nvme0n1
                 |
   MAAS layout: ESP | /boot | LVM or md RAID | filesystems
                 |
   SAN:  HBA A --- fabric A --- array ctrl A
         HBA B --- fabric B --- array ctrl B     -> multipath device""",
        example="""A Ceph node has two small SSDs and twelve large drives. Configure the controller so the SSDs form a mirror for the OS and the twelve are passed through. In MAAS, set the OS layout on the mirror only and leave the data drives untouched for Ceph to claim. Using an automatic layout on whatever disk MAAS picks first risks installing the OS onto a data drive, so set the boot disk explicitly.

Illustrative output (not captured from a live system):

```bash
$ maas admin block-devices read x7hq3d | jq -r '.[] | [.name,.size,.model]|@tsv'
sda	479559942144	LOGICAL_VOLUME
sdb	18000207937536	HDD_MODEL
sdc	18000207937536	HDD_MODEL
$ maas admin block-device set-boot-disk x7hq3d 41
OK
$ maas admin machine set-storage-layout x7hq3d storage_layout=lvm
```""",
        commands="""maas admin block-devices read SYSTEM_ID         # what MAAS will partition, with ids
maas admin block-device set-boot-disk SYSTEM_ID DEVICE_ID
maas admin machine set-storage-layout SYSTEM_ID storage_layout=lvm    # flat, lvm, bcache, blank
lsblk -o NAME,SIZE,TYPE,MODEL,SERIAL            # on the host: match serials to bays
sudo storcli /c0 show                           # virtual and physical drives on the controller
sudo multipath -ll                              # every path to each LUN should be active ready
cat /proc/mdstat                                # software RAID state after deploy""",
        failures=(
            ("MAAS shows one disk on a twelve-drive server", "Controller configuration for logical volumes", "Set the data drives to passthrough and recommission"),
            ("OS installed onto the wrong device", "Boot disk setting and device serials in MAAS", "Set the boot disk explicitly before deploying"),
            ("The same LUN appears as several sd devices", "multipath -ll and whether multipathd runs", "Enable multipath and use the multipath device"),
            ("Array lost write performance after a power event", "Controller cache policy and battery or capacitor status", "Replace the failed cache protection module to restore write-back"),
        ),
        real="Server roles carry a storage profile (controller mode plus MAAS layout) that automation applies through Redfish before commissioning and through the MAAS API before deploy. Storage teams own SAN zoning and LUN masking; server teams supply host WWNs. Ceph or Kubernetes CSI drivers consume the raw devices. Monitoring covers controller battery or capacitor state, drive SMART, md state and path counts: a LUN running on one path works fine until the second one fails.",
        quiz=(
            ("What does MAAS see behind a hardware RAID controller in RAID mode?", "The logical volumes it presents", ("Every member drive individually", "Only the controller battery", "Nothing until deployment"), "The controller hides the members."),
            ("Which controller mode suits Ceph data drives?", "HBA or passthrough", ("RAID 0 across all drives", "RAID 5 across all drives", "Mirroring every pair twice"), "Ceph does its own replication."),
            ("Why is multipath needed for dual-fabric SAN storage?", "To combine the paths to one LUN into one device", ("To create RAID 1 across LUNs", "To boot without a BMC", "To raise the MTU"), "Otherwise one disk appears repeatedly."),
        ),
    ),
    _P + "10-production-bare-metal-fleet-ops": Entry(
        explain="""With hundreds of machines, something is always broken, being patched or being reused. Fleet operations is making that normal and safe.

#### Organise the pool
**Zones** describe physical failure domains, **resource pools** describe who may use machines and **tags** describe hardware and purpose. Together they let a request say "a GPU machine from the research pool in zone B" without naming hosts.

#### Reuse safely
Release can erase disks: a full overwrite, the drive's secure erase, or a quick erase that only clears metadata at the start and end. Quick erase is fast but leaves data recoverable, so it is unsuitable between tenants with different trust levels. Decide the policy by data classification.

#### Quarantine
**Mark broken** removes a machine from circulation with a note; **rescue mode** boots a temporary environment over the network so you can inspect disks without the installed OS; **lock** protects critical deployed machines from accidental release or power off.

#### Change in waves
Firmware, BIOS and OS changes go to a canary, then one failure domain at a time, with a stop condition such as a rise in failed deployments or hardware alerts. Rebuilding from a known image is often safer than patching a drifted host, provided data is elsewhere and capacity has headroom (N+1 or more).

#### Protect the control plane
Back up the MAAS database and test restoring it. It is the record of every machine, address and BMC credential.""",
        diagram="""zones (physical)    az-a        az-b        az-c
pools (owner)      [platform]  [research]  [spare]
states   Ready -> Allocated -> Deployed -> Releasing(erase) -> Ready
                        |
                        +-> Broken -> rescue mode -> repair -> mark fixed -> retest""",
        example="""A firmware advisory affects 300 hosts across three zones. Capacity allows 10 percent offline. Plan: two canaries for 48 hours, then 30 hosts per wave from a single zone, so clusters lose members in only one failure domain at a time. Halt if any host in a wave does not return healthy. At roughly 45 minutes per wave (measure on the canary), the fleet takes ten waves, spread over several windows.

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[].status_name' | sort | uniq -c
      4 Broken
    271 Deployed
     22 Ready
      3 Failed testing
$ maas admin machine mark-broken x7hq3d comment="INC-311 DIMM A3"
```""",
        commands="""maas admin zones read                              # failure domains
maas admin resource-pools read                     # ownership boundaries
maas admin machine lock SYSTEM_ID                  # protect a critical deployed machine
maas admin machine mark-broken SYSTEM_ID comment="why, with ticket id"
maas admin machine rescue-mode SYSTEM_ID           # inspect without the installed OS
maas admin machine release SYSTEM_ID erase=true secure_erase=true quick_erase=true   # secure, else quick
maas admin machine mark-fixed SYSTEM_ID            # after repair, then run tests again""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("A production database server was released by mistake", "Event log for who and which system_id", "Lock critical machines and restrict release rights by pool"),
            ("Release fails or leaves the machine in Failed disk erasing", "Console and drive secure erase support", "Choose an erase method the drive supports or destroy the drive"),
            ("Spare capacity runs out during an upgrade wave", "Ready count and cluster headroom before the wave", "Shrink the wave size and keep a reserved spare pool"),
            ("MAAS host lost and no record of the fleet", "Is there a recent, restorable database backup?", "Schedule database backups and rehearse the restore"),
        ),
        real="Change management approves the wave plan, Ansible drives drain, update and verify, MAAS provides power, rescue and reinstall, and Kubernetes or the load balancer handles moving work. Prometheus alerts act as the stop condition. A weekly review looks at broken machines and their age, since capacity quietly disappears into an unworked repair queue. Security signs off the erase policy, finance tracks warranty and refresh, and the same inventory record feeds all of them.",
        quiz=(
            ("Why upgrade one zone at a time?", "A bad change then affects only one failure domain", ("Zones have separate databases", "MAAS cannot power two zones", "It avoids using the BMC"), "It bounds the blast radius."),
            ("What is the weakness of quick erase between untrusted tenants?", "Most data remains recoverable on the disk", ("It takes several days", "It destroys the drive", "It erases the BMC"), "It clears only a small part."),
            ("What is rescue mode for?", "Inspecting a machine from a temporary network-booted system", ("Reinstalling the region controller", "Restoring deleted users", "Raising the power limit"), "The installed OS is not running."),
        ),
    ),
}
