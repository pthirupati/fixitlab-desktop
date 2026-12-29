"""Bare metal track: production depth beyond the four lessons."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-baremetal-hardware-inventory": Entry(
        explain="""Reading one server's parts is easy. Keeping an accurate record of hundreds is the real task, and it needs sources that can be compared.

The operating system reads **SMBIOS/DMI** tables written by firmware, and discovers devices on PCIe, SATA and NVMe. The BMC reads **FRU** chips and, through Redfish, reports processors, memory modules, drives and NICs even with the host off. LLDP adds the one thing neither knows: which switch port each cable reaches.

#### Why sources disagree
A replaced mainboard may carry a blank or generic serial until the technician writes it. A disk behind a RAID controller is invisible to `lsblk` as a physical drive. Memory shown by `free` is less than installed because firmware and the kernel reserve some. Know which source is authoritative for each field: serial and asset tag from FRU, usable devices from the OS, cabling from LLDP.

#### Automate and diff
Collect as structured data (Ansible facts, Redfish JSON, `lshw -json`), store it per serial number and compare with the previous run. The interesting output is the **change**: a DIMM disappeared, a link dropped from 25 to 10 Gb/s, firmware differs from the baseline.

#### Handle with care
Inventory reveals your estate to an attacker. Restrict who can read it and keep BMC credentials out of the collected data.""",
        diagram="""BMC (FRU, Redfish) --- identity, parts, even when powered off --+
OS  (DMI, lshw, lsblk, ethtool) --- what the kernel can use ----+--> collector
Switch (LLDP neighbours) ------- where each cable goes ---------+       |
                                                        record keyed by serial
                                                        compare with last run -> ticket""",
        example="""A support contract audit finds two servers with the same serial in the asset database. Both report a placeholder string such as `To Be Filled By O.E.M.` in DMI after board replacements, so the collector merged them. The fix is to have the technician program the chassis serial as part of every board swap, and to make the collector reject placeholder values instead of storing them.

Illustrative output (not captured from a live system):

```bash
$ sudo dmidecode -s system-serial-number
To Be Filled By O.E.M.
$ sudo dmidecode -t memory | grep -c 'Size: [0-9]'
15
$ sudo lldpcli show neighbors ports eno1 | grep -E 'SysName|PortID'
    SysName:      leaf-07a
    PortID:       ifname Ethernet12
```

The server was ordered with 16 modules, so the count of 15 is a second finding.""",
        commands="""sudo dmidecode -s system-serial-number          # reject placeholder strings
sudo dmidecode -t memory                        # one entry per slot: size, speed, locator
sudo lshw -json > inventory.json                # structured dump to diff over time
lsblk -d -o NAME,SIZE,MODEL,SERIAL,TRAN         # drives the kernel sees, with serials
lspci -nn                                       # NICs, HBAs and GPUs with vendor:device IDs
sudo lldpcli show neighbors                     # switch and port per interface
ansible all -m setup -a 'filter=ansible_memtotal_mb'   # same fact across a fleet""",
        machine="baremetal-hardware-inventory",
        run=("lscpu", "lsblk", "ethtool eth0"),
        failures=(
            ("Serial number is blank or a placeholder", "Compare dmidecode with the chassis label and FRU", "Program the correct serial with the vendor tool after board replacement"),
            ("Fewer drives listed than bays populated", "Controller tool or BMC storage inventory", "Query the RAID controller and record physical drives from it"),
            ("Link speed lower than the port should deliver", "ethtool speed and the transceiver or cable type", "Replace the cable or optic and check the switch port speed setting"),
            ("Record drifts from reality", "Last successful collection time per host", "Run collection on a schedule and alert on stale hosts"),
        ),
        real="NetBox or a CMDB holds the planned view, scheduled Ansible or Redfish jobs collect the actual view, and the difference becomes a ticket. The same records drive MAAS tags, monitoring labels, support cases, warranty renewals and capacity planning. Procurement receives the delivery, the datacenter team scans serials into the system before racking, and nothing is provisioned until the serial is known. A monitoring label carrying the serial and rack position lets an alert say exactly which box to walk to.",
        quiz=(
            ("Which source can inventory a powered-off server?", "The BMC", ("lsblk", "ethtool", "lshw"), "The others need a running OS."),
            ("Which data tells you where a NIC is cabled?", "LLDP neighbour information", ("The FRU chip", "DMI tables", "The partition table"), "The switch announces itself and the port."),
            ("Why keep inventory keyed by serial number rather than hostname?", "Hostnames change while the physical unit does not", ("Hostnames cannot be stored", "Serials are shorter", "DNS requires it"), "Identity follows the hardware."),
        ),
    ),
    "track-baremetal-pxe-provisioning": Entry(
        explain="""The lesson enables a single dnsmasq service. A production boot service has to answer four questions the lab can skip.

**Who may be installed?** An open installer reinstalls any machine that happens to network-boot, including a production server after a board swap resets its boot order. Serve installation only to MAC addresses that are scheduled for it, and give everything else "boot from local disk". Flip a machine back to local boot when its install reports success, or it will reinstall forever.

**What exactly is installed?** Boot files, kernel, initramfs and answer file are versioned artefacts with checksums, published by a pipeline.

**What when the server is elsewhere?** Routed rows need DHCP relay to the boot server.

**What if the boot server dies?** Installations stop, but running servers are unaffected if they boot from disk. Avoid making provisioning DHCP the lease source for running production hosts.

#### Per-MAC selection
dnsmasq can tag hosts and pick a boot file by tag. With iPXE, a script can chain to `http://boot/host/${mac:hexhyp}.ipxe`, so your inventory system simply writes or removes a file per machine to arm or disarm installation.

#### Trust
Put the provisioning VLAN out of reach of user devices and watch for any second DHCP server.""",
        diagram="""inventory (name, MAC, IP, install=yes/no)
      | generates
      v
dhcp-host entries + per-MAC iPXE scripts
      |
node boots -> script exists? --yes--> installer --success callback--> script removed
                  |
                  no --> exit to local disk""",
        example="""A database server gets a new mainboard; its boot order now starts with the network. It reboots on the provisioning VLAN, where the menu defaults to "install". The data is gone. A safe default prevents this: unknown or disarmed machines boot from disk, and arming is an explicit, logged step with an expiry.

```
#!ipxe
chain http://10.20.0.5/host/${mac:hexhyp}.ipxe || exit
```

If no per-MAC script exists, `exit` returns control to the firmware, which tries the next boot entry.

Illustrative output (not captured from a live system):

```bash
$ sudo dnsmasq --test
dnsmasq: syntax check OK.
$ curl -s -o /dev/null -w '%{http_code}' http://10.20.0.5/host/02-00-00-00-00-01.ipxe
404
```

404 here means gpu01 is disarmed and will boot its disk.""",
        commands="""sudo dnsmasq --test                              # never restart on an unchecked file
grep -E '^dhcp-(host|range|boot)' /etc/dnsmasq.conf   # fixed leases, pool and boot file
cat /var/lib/misc/dnsmasq.leases                 # who currently holds an address (Debian path)
ls -l /srv/tftp                                  # loader present and readable
sha256sum -c SHA256SUMS                          # artefacts match what CI published
sudo nmap --script broadcast-dhcp-discover       # finds answering DHCP servers on this segment
journalctl -u dnsmasq --since -15min             # requests during a test boot""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("A node reinstalls on every reboot", "Is its per-host install entry still present after success?", "Disarm installation from the completion callback"),
            ("A working server was wiped", "Its boot order and the menu's default entry", "Make local boot the default and arm installs per MAC"),
            ("tftp-root inaccessible or file not found", "Directory permissions and exact file name case", "Make the tree readable by the dnsmasq user and correct the name"),
            ("Some nodes get no address after many test boots", "Pool size against leases in the lease file", "Enlarge the pool or shorten the lease time on the provisioning VLAN"),
        ),
        real="The roster is not typed by hand: it is rendered from the inventory system, checked for duplicate MAC and IP by CI (the same class of error the lesson fixes), and deployed with Ansible. Most companies move to MAAS, Foreman or Metal3 once there is more than a handful of nodes, because those track state, control BMC power and make arming explicit. Logs from the boot server go to central logging so an unexpected installation is noticed, and changes to the provisioning VLAN are reviewed with the network team.",
        quiz=(
            ("What should a boot menu do for a machine not scheduled for installation?", "Fall through to the local disk", ("Start the installer", "Erase the partition table", "Keep retrying DHCP"), "The safe default protects running servers."),
            ("Why disarm a node after a successful install?", "Otherwise its next network boot installs again", ("TFTP allows one download", "DHCP leases never renew", "The BMC demands it"), "Break the loop."),
            ("Which check catches two roster nodes sharing an IP before deployment?", "A uniqueness validation in CI", ("A TFTP checksum", "A kernel parameter", "A longer lease"), "Validate the source data."),
        ),
    ),
    "track-baremetal-remote-recovery": Entry(
        explain="""The lesson saves sensors, picks a boot device and cycles power. In a real incident the harder part is deciding **which recovery step is justified**, moving from the least destructive to the most.

1. **Look.** Ping and SSH fail; ask the BMC for power state and read the event log.
2. **Watch.** Open the serial-over-LAN or virtual console. A kernel panic, a filesystem check prompt and a blank screen mean different things.
3. **Ask the OS.** A graceful shutdown, or an NMI to force a crash dump if kdump is configured.
4. **Force.** Power cycle only after evidence is saved.
5. **Boot something else.** One-time PXE or virtual media into a rescue system, mount the disks and repair.
6. **Reinstall or replace.**

#### Details that bite
The boot override set with `chassis bootdev` applies to the next boot only unless made persistent, and UEFI machines may need `options=efiboot`. Serial-over-LAN needs the OS and boot loader configured for the serial console, or you see firmware output and then silence.

#### Before power cycling a clustered node
Know what else believes the node is alive. A database or storage cluster must **fence** the node, not merely assume it stopped, or two writers may appear. BMC power control is itself a common fencing mechanism.""",
        diagram="""alert: host unreachable
  |-> BMC answers? --no--> management network / site hands
  |yes
  |-> power on?    --no--> read SEL (PSU, thermal) -> fix -> power on
  |yes
  |-> console shows: panic | fsck prompt | login prompt (network fault) | frozen
  |-> save SEL + screen -> graceful/NMI -> power cycle -> rescue boot if needed""",
        example="""A host is unreachable but the console shows a login prompt. Power cycling would "fix" the alert and destroy the clues. Logging in through serial-over-LAN shows the bond interface down after a configuration change, so the repair is to roll back the netplan file, with no reboot at all. The power button is not the first tool.

Illustrative output (not captured from a live system):

```bash
$ ipmitool -I lanplus -H 10.0.3.21 -U ops -E chassis power status
Chassis Power is on
$ ipmitool -I lanplus -H 10.0.3.21 -U ops -E sol activate
[SOL Session operational.  Use ~? for help]

web01 login:
```

A live prompt means the kernel and init are running. Investigate networking from here.""",
        commands="""ipmitool -I lanplus -H BMC -U user -E sel elist                 # evidence before anything else
ipmitool -I lanplus -H BMC -U user -E sol activate             # console; leave with ~.
ipmitool -I lanplus -H BMC -U user -E chassis power soft       # ACPI shutdown request
ipmitool -I lanplus -H BMC -U user -E chassis power diag       # NMI: crash dump if kdump is set up
ipmitool -I lanplus -H BMC -U user -E chassis bootdev pxe options=efiboot   # next boot only, UEFI
ipmitool -I lanplus -H BMC -U user -E chassis power cycle
ipmitool -I lanplus -H BMC -U user -E chassis bootparam get 5  # confirm the boot override""",
        machine="baremetal-remote-recovery",
        run=("ipmitool power status",),
        failures=(
            ("Serial console connects but stays blank after firmware", "Kernel command line for console=ttyS", "Configure the boot loader and kernel to use the serial port"),
            ("SOL payload already active on another session", "Another operator or a stale session", "Run ipmitool sol deactivate after confirming no colleague is using it"),
            ("Host boots the broken disk despite a PXE override", "Boot mode and whether the override was consumed", "Set the override with the right mode immediately before cycling"),
            ("Recovered node causes a second writer in a cluster", "Cluster logs for fencing actions", "Require fencing through the BMC before the service fails over"),
        ),
        real="Runbooks name who may force power and require the event log in the incident ticket. Pacemaker fence agents such as fence_ipmilan or fence_redfish use the same BMC interface automatically, with a dedicated low-privilege account. Monitoring distinguishes host down from BMC down, because the second means a different team or a site visit. Kubernetes marks the node NotReady and reschedules stateless pods, while stateful workloads wait until the node is confirmed off. kdump output goes to the kernel or vendor support case.",
        quiz=(
            ("The console shows a login prompt on an unreachable host. Best next step?", "Log in and investigate the network", ("Power cycle at once", "Reinstall the OS", "Clear the event log"), "The OS is alive."),
            ("Why fence a node before failing over its database?", "To guarantee it cannot still be writing", ("To save electricity", "To refresh its DHCP lease", "To update BMC firmware"), "Unreachable is not the same as stopped."),
            ("How long does a plain chassis bootdev override last?", "For the next boot only", ("Forever", "Until the BMC is patched", "For one week"), "Use a persistent option if needed."),
        ),
    ),
    "track-baremetal-maas-lifecycle": Entry(
        explain="""The lesson moves three machines along the happy path and records the failed one. Real fleets spend their time on the other transitions.

**Release** returns a deployed machine to Ready. Decide whether disks are erased, and make sure the workload was removed first, because release powers the machine off or wipes it regardless of what was running.

**Broken** is a deliberate parking state with a comment; **mark fixed** brings the machine back after repair, after which you should test again rather than assume.

**Failed states** (commissioning, testing, deployment, releasing, disk erasing) each point at a different phase, so read the events and script results for that phase. Retrying without reading usually reproduces the failure and loses time.

**Locked** machines resist release and power actions, which protects databases and controllers.

#### Ownership
**Allocate** marks a machine as yours before deployment. Users see and act on their own machines; administrators see all. Resource pools limit which machines a team can allocate.

#### Capacity thinking
Count states, not servers. Ready is your headroom; Failed and Broken are capacity you paid for and cannot use. Track how long machines stay there.""",
        diagram="""New -commission-> Commissioning -> Testing -> Ready -allocate-> Allocated
                      |                |                        | deploy
                 Failed comm.     Failed testing           Deploying -> Failed deploy
                                                                |
Ready <- Releasing (erase) <------------- release ---------- Deployed
Any state -> mark broken -> Broken -> mark fixed -> test again""",
        example="""A capacity request for four machines arrives. The fleet shows 40 machines: 33 Deployed, 2 Ready, 1 New, 4 Failed testing. Buying hardware looks necessary until the failed ones are read: three failed the same drive test and have waited six weeks for a part that was never ordered. Ordering the drives and commissioning the New machine yields four without a purchase of servers.

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[].status_name' | sort | uniq -c
     33 Deployed
      4 Failed testing
      1 New
      2 Ready
$ maas admin events query hostname=gpu-node-03 limit=1 | jq -r '.events[0].created'
Mon, 16 Nov. 2026 09:12:44
```""",
        commands="""maas admin machines read                               # count states, note system_id
maas admin node-script-results read SYSTEM_ID          # why testing or commissioning failed
maas admin events query hostname=NAME limit=20         # phase and time of the failure
maas admin machines allocate system_id=SYSTEM_ID       # claim before deploying
maas admin machine release SYSTEM_ID erase=true        # wipe according to policy
maas admin machine mark-broken SYSTEM_ID comment="ticket and fault"
maas admin machine lock SYSTEM_ID                      # guard critical deployments""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Failed releasing", "Power state and event log for the machine", "Repair BMC access and release again"),
            ("Failed disk erasing", "Console output and the drive's erase support", "Pick a supported erase method or physically destroy the drive"),
            ("Allocate finds no machine although some look free", "Pool, zone and tags of the Ready machines", "Adjust the constraints or move a machine into the right pool"),
            ("Action refused because the machine is locked", "Lock flag and why it was set", "Confirm with the owner and unlock only for the approved change"),
        ),
        real="Terraform or a self-service portal allocates from a team's pool, user data and Ansible configure the host, Prometheus picks it up and a retirement job drains it before release. A weekly report of Failed and Broken machines with ticket ages goes to the hardware team. Destructive operations require an approved change for production pools, and the MAAS event log supplies the audit trail alongside the automation's own logs.",
        quiz=(
            ("What should follow mark fixed on a repaired machine?", "Testing again before it is used", ("Deploying straight to production", "Deleting its history", "Turning off commissioning"), "Verify the repair."),
            ("Why drain a workload before release?", "Release takes the machine down regardless of what runs on it", ("Release waits forever otherwise", "MAAS migrates it only if drained", "Erase needs a running service"), "MAAS does not know your application."),
            ("Which states represent capacity you own but cannot use?", "Failed and Broken", ("Ready and Allocated", "Deployed and Locked", "New and Ready"), "Track their age."),
        ),
    ),
}
