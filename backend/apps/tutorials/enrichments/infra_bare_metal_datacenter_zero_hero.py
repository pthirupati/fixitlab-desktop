"""Bare Metal Datacenter Engineering (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "bare-metal-datacenter-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-bios-uefi-and-firmware": Entry(
        explain="""Before any operating system runs, the platform firmware initialises CPU, memory and PCIe devices (POST), then finds something to boot. Legacy **BIOS** reads the first sector of a disk and jumps into it. **UEFI** reads a FAT-formatted EFI System Partition and starts a `.efi` program named by a boot entry stored in non-volatile memory. UEFI also provides Secure Boot, GPT disks larger than 2 TiB and network boot over IPv4, IPv6 or HTTP.

#### What firmware really means on a server
The system ROM is only one image. A server also carries firmware for the BMC, NICs, storage controller, every drive, power supplies, CPLD and GPUs. Vendors test these as a set and publish them as a bundle. Mixing versions is a common source of faults that look like software bugs.

#### Settings that change behaviour
Boot mode (UEFI or legacy) decides how the disk is partitioned, so changing it after installation usually leaves a machine that cannot boot. Power profile and C-states trade latency for energy. Virtualisation support and the IOMMU are needed for hypervisors and device passthrough. SR-IOV exposes virtual NIC functions. Secure Boot allows only signed boot loaders and kernel modules, so unsigned out-of-tree drivers fail to load until a key is enrolled.

#### Trade-offs
Updating firmware fixes real defects but needs reboots and carries a small risk of a failed flash. Treat it as a planned change: one hardware model, one tested bundle, a canary, then waves. Keep a settings profile per server role and compare live settings against it, because a board replacement often returns factory defaults.""",
        diagram="""power on -> BMC already running
   |
   v
UEFI: POST (CPU, DIMMs, PCIe option ROMs)
   |
   v
boot order:  [1] network (PXE/HTTP)  [2] disk EFI entry
                                          |
     ESP (FAT): shim.efi -> grubx64.efi -> kernel + initramfs -> init
     Secure Boot checks each signature along this chain""",
        example="""A batch of 40 new nodes installs correctly, but three will not boot from disk afterwards: they drop back to the network every time. All three show no `/sys/firmware/efi` in the installer log, while the other 37 do. They were shipped in legacy mode. The installer wrote an MBR-style boot loader on those three, and the fleet's disk layout assumes UEFI with an EFI System Partition.

The wrong fix is to flip the mode in setup and reboot: the existing disk has no EFI boot files. The right order is to set boot mode to UEFI through the BMC, apply it, and reinstall. Then add boot mode to the acceptance check so a node cannot enter the pool unless it matches the profile.

Illustrative output (not captured from a live system):

```bash
$ test -d /sys/firmware/efi && echo UEFI || echo legacy
UEFI
$ mokutil --sb-state
SecureBoot enabled
$ sudo dmidecode -s bios-version
2.19.1
```""",
        commands="""test -d /sys/firmware/efi && echo UEFI || echo BIOS   # which mode this OS booted in
sudo efibootmgr -v                 # boot entries and BootOrder; look for a stale first entry
mokutil --sb-state                 # Secure Boot enabled or disabled
sudo dmidecode -s bios-version     # compare with the approved bundle
sudo dmidecode -s bios-release-date
sudo fwupdmgr get-devices          # devices whose firmware fwupd can see
sudo fwupdmgr get-updates          # updates offered for them, if the vendor publishes to LVFS
sudo ethtool -i eno1               # NIC driver and firmware-version""",
        failures=(
            ("Server loops back to PXE or shows no bootable device after installation", "Check boot mode and efibootmgr -v from a rescue system", "Match the boot mode to the disk layout, then reinstall or recreate the boot entry"),
            ("modprobe fails with Key was rejected by service", "mokutil --sb-state and dmesg for signature errors", "Sign the module and enrol the key, or install the vendor's signed module"),
            ("One node in a cluster is much slower on the same job", "Compare power profile and C-state settings with a healthy node", "Apply the standard BIOS profile to the node and reboot"),
            ("Strange NIC or disk errors on a few hosts of one model", "Compare firmware versions across healthy and failing hosts", "Upgrade the affected hosts to the tested firmware bundle in a maintenance window"),
        ),
        real="Platform teams keep a firmware baseline per server model: a bundle version plus a BIOS settings profile. Redfish or the vendor tool applies it, a scheduled job reports drift, and Ansible drains the node, stages the update, reboots and verifies before uncordoning it in Kubernetes. Prometheus or the hardware monitoring system alerts on BMC health events after a wave. Security teams track firmware advisories because these sit below the OS and are not fixed by package updates. A waved rollout matters at scale: one bad image applied everywhere at once can take out a whole fleet with no remote way back.",
        quiz=(
            ("Why can switching a server from legacy to UEFI after installation stop it booting?", "The disk has no EFI System Partition or EFI loader for UEFI to start", ("UEFI cannot read any disk larger than 2 TiB", "The BMC deletes the boot sector on a mode change", "UEFI only boots from the network"), "Boot mode determines what was written to disk."),
            ("What does Secure Boot do?", "Allows only signed boot components to run", ("Encrypts the data disk", "Protects the BMC password", "Blocks network boot entirely"), "It verifies signatures along the boot chain."),
            ("What is the safest way to roll out new firmware to 500 servers?", "Test on a canary, then update in drained waves", ("Update all at once overnight", "Update only after a server fails", "Let each team update when it wants"), "Waves limit the damage of a bad image."),
        ),
    ),
    _P + "02-pxe-ipxe-tftp-and-dhcp": Entry(
        explain="""Network boot lets an empty machine get its installer from the network. The firmware's PXE client sends a DHCP discover that includes its client architecture (option 93). The answer supplies an address plus a boot server (next-server) and a boot file name. The client downloads that file with **TFTP** and runs it.

TFTP is tiny enough to fit in NIC firmware: UDP port 69 for the request, one block acknowledged at a time, no authentication. It is slow for large files, so the usual design loads **iPXE** first. iPXE is a richer boot loader that speaks HTTP, runs scripts and can choose a menu per MAC address or serial number.

#### Avoiding the loop
iPXE also sends DHCP requests. If the server keeps answering with the iPXE binary, it loads itself forever. iPXE identifies itself with user class `iPXE`, so the DHCP server matches that and returns a script URL instead.

#### Where DHCP lives
A discover is a broadcast. If the boot server is on another VLAN, the router needs a DHCP relay (`ip helper-address` on many switches). Where a corporate DHCP server already owns addressing, **proxyDHCP** adds only the boot information without leasing addresses.

#### Security and HA
Anyone who can answer DHCP on the segment can hand a machine a different installer. Keep provisioning on its own VLAN, use DHCP snooping on access ports, and prefer signed loaders with Secure Boot. UEFI HTTP Boot, where firmware supports it, removes TFTP entirely.""",
        diagram="""new server                 DHCP server              TFTP / HTTP server
   | DISCOVER (opt 93=x86-64 UEFI) -> |                        |
   | <- OFFER ip, next-server, file   |                        |
   | REQUEST -> / <- ACK              |                        |
   | -------------- TFTP get ipxe.efi -----------------------> |
   | DISCOVER (user class iPXE) ----> |                        |
   | <- file = http://boot/menu.ipxe  |                        |
   | -------------- HTTP: script, kernel, initrd ------------> |""",
        example="""BIOS test VMs boot fine but new UEFI servers stop with a message that the boot file is not valid. The DHCP configuration hands everyone `undionly.kpxe`, which is a BIOS binary. UEFI x86-64 clients announce architecture 7 (some send 9) and need an EFI binary. The fix is to match the option and serve the right file to each.

```
dhcp-match=set:efi64,option:client-arch,7
dhcp-match=set:efi64,option:client-arch,9
dhcp-userclass=set:ipxe,iPXE
dhcp-boot=tag:!ipxe,tag:efi64,ipxe.efi
dhcp-boot=tag:!ipxe,tag:!efi64,undionly.kpxe
dhcp-boot=tag:ipxe,http://10.20.0.5/boot.ipxe
```

Illustrative output (not captured from a live system):

```bash
$ sudo journalctl -u dnsmasq -n 4
dnsmasq-dhcp: DHCPDISCOVER(eth0) 02:00:00:00:00:07
dnsmasq-dhcp: DHCPOFFER(eth0) 10.20.0.112 02:00:00:00:00:07
dnsmasq-tftp: sent /srv/tftp/ipxe.efi to 10.20.0.112
dnsmasq-dhcp: DHCPACK(eth0) 10.20.0.112 02:00:00:00:00:07
```""",
        commands="""sudo dnsmasq --test                               # syntax check before restarting
sudo tcpdump -ni eth0 -vv port 67 or port 68      # see discover, offer and the boot file option
sudo tcpdump -ni eth0 port 69                     # TFTP read requests from the client
journalctl -u dnsmasq -f                          # which file was offered and sent
curl -I http://10.20.0.5/boot.ipxe                # expect HTTP 200 before blaming the node
tftp 10.20.0.5 -c get ipxe.efi                    # tftp-hpa client: proves the TFTP path
ss -lunp | grep -E ':(67|69) '                    # something is actually listening""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("PXE-E51: No DHCP or proxyDHCP offers were received", "tcpdump on the server; is the discover arriving at all?", "Put the port on the provisioning VLAN or add a DHCP relay"),
            ("PXE-E53: No boot filename received", "Inspect the OFFER for next-server and boot file", "Configure the boot file option for that client architecture"),
            ("PXE-E32: TFTP open timeout", "tcpdump port 69; host firewall rules", "Allow TFTP through the firewall and start the TFTP service"),
            ("iPXE loads again and again", "The log shows the same binary sent repeatedly", "Match the iPXE user class and return a script URL instead"),
        ),
        real="Provisioning networks are dedicated VLANs with their own DHCP so a mistake cannot install over production hosts. MAAS, Foreman or Metal3 usually generate the DHCP and boot configuration; hand-edited dnsmasq stays in labs. The network team owns relays and switch port VLANs, the platform team owns boot artifacts, which CI builds, checksums and publishes to the HTTP server. Monitoring checks that the boot service answers and alerts on DHCP range exhaustion. After install, Ansible or cloud-init takes over, and the boot order returns to disk first.",
        quiz=(
            ("Why is iPXE usually chainloaded after PXE?", "It can fetch over HTTP and run boot scripts", ("It replaces the DHCP server", "It is required by TFTP", "It encrypts the disk"), "The firmware client is very limited."),
            ("A client on a different VLAN never gets an offer. What is missing?", "A DHCP relay on the router interface", ("A second TFTP server", "A newer kernel", "An HTTP proxy"), "Broadcasts do not cross routers."),
            ("What tells the DHCP server whether a client is BIOS or UEFI?", "DHCP option 93, client architecture", ("The MAC address prefix", "The TFTP block size", "The server hostname"), "Serve the matching boot binary."),
        ),
    ),
    _P + "03-kickstart-cloud-init-and-imaging": Entry(
        explain="""There are three ways to put an operating system on many servers, and they solve different parts of the job.

**Installer automation** answers the installer's questions from a file. RHEL-family systems use **Kickstart** (`inst.ks=` on the kernel line); Ubuntu Server uses **autoinstall**, a YAML document delivered through cloud-init; Debian uses preseed. The install is flexible but runs package by package.

**Image deployment** writes a prepared filesystem or disk image and then adjusts it. It is fast and every node is identical, but someone must build, patch and version the images.

**First-boot configuration** with **cloud-init** personalises the result: hostname, users, SSH keys, network and packages. It reads a datasource (MAAS, cloud metadata, or NoCloud files) and runs in stages. Per-instance modules run once per instance ID, so editing user data and rebooting an existing machine does not rerun them.

#### Preparing a golden image
Remove anything that must be unique: `/etc/machine-id` content, SSH host keys, cloud-init state and static network configuration. Otherwise clones collide in DHCP, monitoring and host key checks.

#### Design choice
Keep the image or install small and stable, and leave role configuration to a configuration tool that can be rerun. Never put passwords or private keys in a Kickstart or user-data file: they are served over plain HTTP in many setups and stay readable on the installed machine.""",
        diagram="""           +-- installer path: kernel inst.ks=URL --> Anaconda --> packages --+
PXE boot --+                                                                 +--> disk
           +-- image path: live ramdisk --> write image ---------------------+
                                                                              |
first boot: cloud-init  (network -> users/keys -> packages -> runcmd)  <------+
                                                                              |
                                                     configuration tool takes over""",
        example="""Twelve cloned nodes keep stealing each other's DHCP address. Each was copied from one template that still had the same `/etc/machine-id`; systemd-networkd derives the DHCP client identifier from it by default, so the server sees one client. The fix is in the image build: truncate `/etc/machine-id`, remove SSH host keys and run `cloud-init clean` as the last step, so each node generates its own at first boot.

Validate configuration files before a fleet consumes them: a YAML indentation mistake in user data usually does not stop the boot, it just silently skips what you wanted.

Illustrative output (not captured from a live system):

```bash
$ cloud-init schema -c user-data.yaml
Valid schema user-data.yaml
$ ksvalidator ks.cfg
$ cloud-init status --long
status: done
```""",
        commands="""ksvalidator ks.cfg                          # no output means the Kickstart syntax is valid
cloud-init schema -c user-data.yaml         # older releases: cloud-init devel schema
cloud-init status --long                    # done, running or error, with detail
sudo less /var/log/cloud-init-output.log    # output of runcmd and package installation
sudo cloud-init query userdata              # what this instance actually received
sudo truncate -s 0 /etc/machine-id          # image preparation: regenerated on next boot
sudo cloud-init clean --logs                # image preparation: treat next boot as first""",
        failures=(
            ("Installer stops at an interactive screen", "Installer log; did it fetch the Kickstart URL?", "Correct the URL or add the missing answer to the Kickstart file"),
            ("cloud-init reports done but the user or key is missing", "cloud-init query userdata; first line must be #cloud-config", "Fix the header and YAML, validate the schema, then redeploy"),
            ("Cloned hosts share an address or host key", "Compare /etc/machine-id and SSH host key fingerprints", "Strip unique identifiers from the image before capture"),
            ("Changes to user data have no effect on a running node", "cloud-init status and instance ID", "Apply changes with configuration management, or redeploy the node"),
        ),
        real="Images are built by a pipeline (Packer is common), scanned, versioned and promoted from test to production, never edited by hand. Kickstart and cloud-init templates live in Git and are reviewed like code. MAAS, Foreman, Terraform or Cluster API pass the user data; Ansible then applies the role and can be rerun for drift; Vault or a secrets manager supplies credentials at configuration time, not in the image. Monitoring agents register on first boot so a new node is visible before it takes work. Old image versions are kept long enough to rebuild a node during an incident.",
        quiz=(
            ("Why does editing user data and rebooting often change nothing?", "Most cloud-init modules run once per instance", ("cloud-init only runs on virtual machines", "The user data is encrypted at first boot", "Reboot removes cloud-init"), "A new instance ID or a clean is needed."),
            ("What must be removed before capturing a golden image?", "Machine ID and SSH host keys", ("The kernel and initramfs", "The package database", "The root filesystem label"), "Those must be unique per host."),
            ("Which tool automates the RHEL installer?", "Kickstart", ("Helm", "autoinstall", "iPXE"), "autoinstall is Ubuntu; iPXE only boots."),
        ),
    ),
    _P + "04-ipmi-redfish-and-bmc-ops": Entry(
        explain="""The **BMC** is a small computer on the mainboard with its own processor, firmware and network port. It runs whenever the server has power, even with the host off, so it can switch power, read sensors, keep an event log, show the console and set the next boot device.

**IPMI 2.0** is the older protocol, carried over UDP 623 (`lanplus`). It is widely supported but terse, and its authentication design lets an attacker on the network obtain password hashes, so it must never be exposed. **Redfish** is the DMTF successor: JSON over HTTPS with a browsable tree under `/redfish/v1`, covering systems, chassis, managers, storage and firmware updates. Vendors add their own OEM extensions, so scripts should follow links in responses instead of assuming IDs.

#### Operating rules
Identify the machine by serial number before any destructive action. Read the event log and sensors before power cycling, because the reboot may hide the evidence. Prefer a graceful shutdown; a forced off is equivalent to pulling the cord.

#### Security
Put BMCs on an isolated management network reachable only through a bastion or automation hosts. Replace factory passwords, give each tool its own least-privilege account, disable IPMI over LAN if Redfish covers your needs, and keep BMC firmware patched: a compromised BMC controls the machine below the operating system.""",
        diagram="""automation / engineer
        |  HTTPS (Redfish)  or  UDP 623 (IPMI)
   [management VLAN, firewalled]
        |
      BMC ---- sensors, fans, PSUs
        |----- power control, boot override
        |----- event log, serial-over-LAN
        |
   host CPU + OS  ----[production network]---- users""",
        example="""A host stops answering at 02:00. The BMC still responds, which already tells you the server has standby power and the management path works. Chassis power is on, so this is a hung or crashed OS rather than a power loss. The event log shows a correctable memory error burst followed by an uncorrectable one on one DIMM.

Decision: save the log, watch the console for a panic message, then power cycle and keep the node out of service until the DIMM is replaced. Returning it to the cluster because it booted would repeat the outage.

Illustrative output (not captured from a live system):

```bash
$ export IPMI_PASSWORD='...'
$ ipmitool -I lanplus -H 10.0.0.21 -U ops -E chassis power status
Chassis Power is on
$ ipmitool -I lanplus -H 10.0.0.21 -U ops -E sel elist | tail -1
2a | 12/28/2026 | 01:58:12 | Memory #0x53 | Uncorrectable ECC | Asserted
```""",
        commands="""ipmitool -I lanplus -H BMC -U user -E chassis power status    # -E reads IPMI_PASSWORD
ipmitool -I lanplus -H BMC -U user -E sel elist               # hardware events with times
ipmitool -I lanplus -H BMC -U user -E sol activate            # serial console; exit with ~.
curl -sk -u user https://BMC/redfish/v1/Systems               # list system IDs, then follow them
curl -sk -u user https://BMC/redfish/v1/Systems/ID            # PowerState, Status.Health, Boot
curl -sk -u user -H 'Content-Type: application/json' -X POST https://BMC/redfish/v1/Systems/ID/Actions/ComputerSystem.Reset -d '{"ResetType":"GracefulShutdown"}'
ipmitool mc reset cold                                        # restarts the BMC only, not the host""",
        machine="datacenter-bmc-power",
        run=("ipmitool power status", "ipmitool sensor"),
        failures=(
            ("Unable to establish IPMI v2 / RMCP+ session", "Credentials, IPMI over LAN setting, UDP 623 reachability", "Enable IPMI over LAN for the account or correct the password"),
            ("Redfish returns 401 Unauthorized", "Account, role and whether it is locked out", "Use an account with the needed role and clear the lockout"),
            ("BMC web and API hang but the host is running", "Ping the BMC; check other BMCs on the same switch", "Cold reset the BMC, then update its firmware if it recurs"),
            ("Server ignores the one-time network boot", "Read the Boot object; UEFI or legacy mismatch", "Set the override again with the correct boot mode just before the restart"),
        ),
        real="A fleet is never managed by clicking through BMC web pages. Credentials live in a vault and are rotated; automation such as Ansible Redfish modules, MAAS or Metal3 issues power actions and records who asked. Monitoring polls Redfish or an IPMI exporter into Prometheus for fan, power supply and temperature health and opens tickets for failed components. Network teams firewall the management VLAN, identity teams connect BMC logins to the directory where supported, and incident runbooks say which actions need approval. Large BMC estates drift, so audits check for default passwords and old firmware.",
        quiz=(
            ("Why can the BMC power on a server that is switched off?", "It runs from standby power independently of the host", ("It runs inside the host kernel", "It uses the production NIC driver", "It wakes the OS with a cron job"), "It is a separate computer on the board."),
            ("What should you do before power cycling a hung server?", "Save the event log and check sensors", ("Clear the event log", "Reinstall the OS", "Change the BMC password"), "Evidence comes first."),
            ("Why is Redfish preferred over IPMI for new automation?", "A structured HTTPS and JSON API with richer resources", ("It needs no authentication", "It works without a BMC", "It runs only on the host OS"), "IPMI is older and weaker."),
        ),
    ),
    _P + "05-dell-idrac-hp-ilo-lenovo-xclarity": Entry(
        explain="""Each vendor wraps the BMC in its own product. Dell ships **iDRAC** with the `racadm` command line and OpenManage Enterprise for fleets. HPE ships **iLO** with `ilorest` and HPE OneView. Lenovo ships **XClarity Controller** on the server, with XClarity Administrator for fleets. All expose Redfish, so common tasks can be scripted once, while vendor-specific features live in OEM sections.

#### What differs
Resource IDs differ: Dell uses `System.Embedded.1` and `iDRAC.Embedded.1`, while iLO and XClarity typically use `1`. Licensing differs: virtual console and virtual media can require a paid licence tier, so check before assuming a new server can be installed remotely. Firmware packaging differs too.

#### Jobs and pending settings
BIOS and RAID changes are often not immediate. The controller stages them as pending and applies them during the next reboot. On iDRAC this is a job in the job queue; forgetting to create the job or to reboot is why a setting "did not take". Read the value back after the restart instead of trusting the request.

#### Fleet design
Use vendor managers for what they do well (firmware catalogs, hardware alerting, call-home) and Redfish for cross-vendor automation. Keep one inventory record per serial number (Dell calls it the Service Tag) with warranty dates, because support cases start with that identifier.""",
        diagram="""             your automation (Ansible / scripts)
                        |  Redfish
      +-----------------+------------------+
      v                 v                  v
  Dell iDRAC        HPE iLO        Lenovo XCC
      ^                 ^                  ^
 OpenManage Ent.     OneView       XClarity Administrator
      (firmware catalogs, hardware alerts, support cases)""",
        example="""A change asks for SR-IOV on 20 Dell hosts. The engineer sets the attribute and reports success, but `ip link` still shows no virtual functions. The job queue explains it: the value is pending and no configuration job was created. The correct sequence is set, create the job, reboot (after draining the host), then read the current value.

Illustrative output (not captured from a live system):

```bash
$ racadm get BIOS.IntegratedDevices.SriovGlobalEnable
[Key=BIOS.Setup.1-1#IntegratedDevices]
SriovGlobalEnable=Disabled (Pending Value=Enabled)
$ racadm jobqueue create BIOS.Setup.1-1
$ racadm serveraction powercycle
Server power operation successful
```

The power cycle is shown because this host was already drained; on a live host it would be an outage.""",
        commands="""racadm getsysinfo                       # model, service tag, BIOS and iDRAC versions
racadm jobqueue view                    # pending, running and failed configuration jobs
racadm lclog view                       # lifecycle log: what changed and when
ilorest login BMC -u user -p PASSWORD   # HPE: open a session to a remote iLO
ilorest serverinfo                      # HPE: hardware and firmware summary
curl -sk -u user https://BMC/redfish/v1/Managers      # find the manager ID on any vendor
curl -sk -u user https://BMC/redfish/v1/UpdateService/FirmwareInventory   # versions per component""",
        machine="datacenter-bmc-power",
        run=("ipmitool fru",),
        failures=(
            ("BIOS change shows a pending value that never applies", "racadm jobqueue view, or the Redfish pending settings object", "Create the configuration job and reboot the drained host"),
            ("Virtual console or virtual media is unavailable", "Licence type on the controller", "Install the required licence or install the OS by PXE instead"),
            ("Script works on Dell but returns 404 on HPE", "Print the collection and its member IDs", "Discover resource IDs from the collection instead of hard-coding them"),
            ("Firmware update job fails or rolls back", "Lifecycle or event log and the required prerequisite version", "Apply intermediate versions in the order the release notes require"),
        ),
        real="Hardware teams connect the vendor manager to ticketing so a failed power supply raises a case with the serial number attached. Ansible collections (for example dellemc.openmanage, or community.general Redfish modules) apply the BIOS profile after racking and before MAAS or Kickstart installs the OS. BMC accounts come from a vault or directory groups. Prometheus or the existing monitoring system receives health through exporters or SNMP. Warranty expiry from the inventory feeds the refresh budget. Mixed-vendor estates stay manageable only when the workflow is written against capabilities rather than one vendor's screens.",
        quiz=(
            ("A BIOS setting on iDRAC reads Pending. What is needed?", "A configuration job and a reboot", ("Only logging out of iDRAC", "A new operating system", "A DHCP reservation"), "Settings are applied during restart."),
            ("How should a cross-vendor script find the system resource?", "Read the Systems collection and follow its members", ("Always use ID 1", "Always use System.Embedded.1", "Use the hostname as the ID"), "IDs are vendor specific."),
            ("Which identifier do hardware support cases usually need?", "The serial number or service tag", ("The IP address of the host", "The MAC of the data NIC", "The kernel version"), "Entitlement is tied to the serial."),
        ),
    ),
    _P + "06-rack-design-and-datacenter-networking": Entry(
        explain="""A rack is a budget of four things: space (rack units), power, cooling and network ports. Whichever runs out first sets how many servers fit, and for dense GPU or storage nodes it is usually power or cooling, not space.

#### Power and cooling
Racks are commonly fed by two independent PDUs (A and B) and servers have redundant power supplies on both. Size the load so that **one feed alone** can carry everything, staying within the breaker's continuous rating. Cold air enters the front and leaves the back; blanking panels stop hot air looping round through empty units.

#### Network fabric
Modern halls use **leaf-spine**: each rack's top-of-rack (leaf) switches connect to every spine, so any two racks are the same number of hops apart and capacity grows by adding spines. Routing between leaf and spine with ECMP avoids spanning tree blocking. Servers connect to a pair of leaves with bonded NICs (LACP with MLAG, or active-backup, which needs nothing from the switches).

**Oversubscription** is server-facing bandwidth divided by uplink bandwidth. It is a design choice: 3:1 may suit general web work, while AI training and storage fabrics aim for 1:1.

#### Separate networks
Keep management (BMC), provisioning, production and storage traffic apart, physically for management where possible, so a broken production network does not remove your way to repair it.""",
        diagram="""          spine-1                 spine-2
           |    \\                 /    |
           |     \\_______________/     |
        leaf-1a ------ MLAG ------ leaf-1b      mgmt switch
           \\                         /              |
            +---- bond0 (LACP) -----+          BMC ports
                        server                   (rack 1)
      PDU A ---- PSU1 [server] PSU2 ---- PDU B""",
        example="""A rack is planned for 20 servers drawing 550 W each: 11 kW. Each PDU is rated to deliver 11 kW continuously. In normal running each feed carries about 5.5 kW, which looks comfortable. If feed A fails, feed B must take all 11 kW, so there is no margin left for a traffic peak. Plan 16 to 18 servers or larger feeds.

Networking: 20 servers with 2 x 25 Gb/s gives 1000 Gb/s down. With 4 x 100 Gb/s of uplinks per rack the ratio is 2.5:1.

Illustrative output (not captured from a live system):

```bash
$ cat /proc/net/bonding/bond0 | grep -E 'Mode|Slave Interface|MII Status'
Bonding Mode: IEEE 802.3ad Dynamic link aggregation
MII Status: up
Slave Interface: ens1f0
MII Status: up
Slave Interface: ens1f1
MII Status: down
```

The bond is up on one leg, so the server still works but has lost redundancy. Alert on this.""",
        commands="""cat /proc/net/bonding/bond0       # every member up, same Aggregator ID for LACP
sudo lldpcli show neighbors       # which switch and port each NIC is really plugged into
ip -d link show bond0             # bond mode and MTU
ping -M do -s 8972 10.30.0.12     # 9000-byte MTU path test; fails if any hop is smaller
ethtool ens1f0                    # negotiated speed and link detected
ip -s link show ens1f0            # rising errors or drops suggest cable or optic trouble
mtr -rwc 50 10.40.0.10            # which hop adds loss""",
        failures=(
            ("Bond is up but only one member carries traffic", "/proc/net/bonding: differing aggregator IDs or a down member", "Configure both switch ports into the same LACP group"),
            ("Small pings work but large transfers hang", "ping -M do with large payload along the path", "Set the same MTU on host, VLAN and every switch hop"),
            ("A whole rack drops when one PDU fails", "Which PDU each power supply is plugged into", "Re-cable so each server's supplies use different feeds"),
            ("Hosts at the top of a rack throttle", "Inlet temperature sensors by rack position", "Fit blanking panels and restore hot and cold aisle separation"),
        ),
        real="Cabling and port assignments are kept in a source of truth such as NetBox, and switch configuration is generated from it by Ansible or the vendor's controller. LLDP output is compared with the plan during acceptance, catching miscabled ports before provisioning. PDUs and switches are polled by Prometheus SNMP exporter for power and interface errors. Facilities, network and server teams share the change calendar, since work on a PDU or leaf switch affects everything below it. Kubernetes and storage systems use rack labels as failure domains, so replicas are spread across racks.",
        quiz=(
            ("With A and B power feeds, how much load must one feed be able to carry?", "The whole rack's load", ("Exactly half of it", "Only the network switches", "Nothing, the UPS covers it"), "Redundancy only works if the survivor can take it all."),
            ("Twenty servers at 50 Gb/s each with 400 Gb/s of uplinks is what ratio?", "2.5 to 1", ("1 to 1", "5 to 1", "8 to 1"), "1000 divided by 400."),
            ("Why keep BMCs on a separate management network?", "Repair access survives a production network fault", ("It doubles server bandwidth", "It removes the need for passwords", "It is required for LACP"), "Management must not depend on what it manages."),
        ),
    ),
    _P + "07-maas-architecture-and-provisioning": Entry(
        explain="""**MAAS** (Metal as a Service, from Canonical) turns racks of physical servers into a pool you can request from through an API. It owns the steps a human would otherwise do: discovering a machine, controlling its power through the BMC, booting it over the network, testing it, installing an OS and later taking it back.

A **region controller** holds the API, web UI and a PostgreSQL database. A **rack controller** sits close to the machines and serves DHCP, TFTP and HTTP boot files and talks to BMCs. Small sites run both on one host.

#### The lifecycle
A new machine is enlisted (**New**), then **commissioned**: it network-boots a temporary Ubuntu environment that records CPU, memory, disks and NICs, runs tests and powers off (**Ready**). A user **allocates** it and **deploys** it: the installer (curtin) writes the OS image and cloud-init applies first-boot settings (**Deployed**). **Release** returns it to Ready.

#### Why a state machine matters
Only one owner can hold a machine, and untested hardware cannot be deployed by accident. Failed states keep bad nodes visible instead of silently reused.

#### Where it fits
MAAS stops at a working operating system. Cluster installation, application configuration and monitoring belong to other tools. Alternatives include Foreman, OpenStack Ironic and Metal3; choose by which API your platform already speaks.""",
        diagram="""user / Terraform -> REGION (API, UI, PostgreSQL)
                        |
                      RACK (DHCP, TFTP, HTTP, power drivers)
                        |             \\
              provisioning VLAN        management network
                        |               |
                     [server NIC]     [server BMC]

New -> Commissioning -> Ready -> Allocated -> Deploying -> Deployed
                                   ^------------- release ------+""",
        example="""A team needs six servers for a test Kubernetes cluster by Friday. Six machines are Ready in MAAS. Instead of picking them by hand, allocate by constraint (tag, memory, zone) so no one else can take them in between, then deploy with user data that installs the team's SSH keys. Three go to zone `az-a` and three to `az-b`, so a single rack failure does not remove the whole cluster.

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[] | [.hostname,.status_name,.zone.name] | @tsv'
node01	Ready	az-a
node02	Deployed	az-a
node07	Failed testing	az-b
$ maas admin machines allocate tags=k8s zone=az-a | jq -r .system_id
x7hq3d
$ maas admin machine deploy x7hq3d distro_series=jammy
```

`node07` stays out until someone reads its test results.""",
        commands="""sudo maas status                                   # are region and rack services running
maas login admin http://maas01:5240/MAAS/ APIKEY   # create a CLI profile
maas admin machines read                           # status_name and system_id per machine
maas admin rack-controllers read                   # racks and their service health
maas admin boot-resources read                     # which images are available to deploy
maas admin events query hostname=node07            # timeline for one machine
maas admin machine release SYSTEM_ID               # return a machine to the pool""",
        machine="baremetal-maas-lifecycle",
        run=("maas admin machines read",),
        failures=(
            ("Deploy request is rejected for a machine", "Its status: only Ready or Allocated machines deploy", "Commission or release the machine first, then deploy"),
            ("No images available to deploy", "Images page or boot-resources read; is the sync finished?", "Select the release and architecture and let the import complete"),
            ("Machine stays in Commissioning until it times out", "Console through the BMC and the rack controller logs", "Fix network boot on the provisioning VLAN and commission again"),
            ("Power state shows Error", "Query power state; reach the BMC from the rack controller", "Correct the BMC address and credentials in the power configuration"),
        ),
        real="MAAS is usually the bottom layer of a private cloud: Terraform or Juju requests machines, cloud-init sets identity, Ansible applies roles and a cluster tool installs Kubernetes or OpenStack. The MAAS database holds power credentials and the truth about every machine, so it is backed up and access is restricted. Production runs several region controllers in front of a resilient PostgreSQL, with a rack pair per provisioning domain. Monitoring watches the services and counts machines in failed states. A release should always be preceded by a check that the node has been drained by whatever was using it.",
        quiz=(
            ("Which component serves DHCP and network boot to machines?", "The rack controller", ("The PostgreSQL database", "The web browser", "The deployed node"), "Racks sit next to the machines."),
            ("What does commissioning produce?", "A tested hardware inventory and a Ready machine", ("An installed production OS", "A Kubernetes cluster", "A new BMC firmware"), "It runs a temporary environment only."),
            ("What does releasing a deployed machine do?", "Returns it to the pool, ready to be allocated again", ("Removes it from MAAS permanently", "Updates its OS in place", "Creates a snapshot of its disks"), "Disk erasing is an optional part of release."),
        ),
    ),
    _P + "08-metal3-and-bare-metal-kubernetes": Entry(
        explain="""Running Kubernetes directly on hardware removes the hypervisor layer, which matters for GPUs, high-speed networking and latency-sensitive storage. The price is that nodes are no longer disposable virtual machines. **Metal3** gives them a Kubernetes-style lifecycle again.

#### Parts
The **Bare Metal Operator** adds the `BareMetalHost` custom resource. Each object describes one server: BMC address, a Secret with its credentials and the boot MAC. The operator drives **OpenStack Ironic**, which talks Redfish or IPMI, boots an agent, inspects the hardware, cleans disks and writes an image. **Cluster API Provider Metal3** lets Cluster API claim free hosts when a cluster needs machines.

#### States
A host goes through registering, inspecting, preparing, available, provisioning and provisioned; deprovisioning reverses it. Problems appear in the resource's status with an error type and message.

#### Design points
The management cluster holds BMC credentials for the whole fleet, so it is highly sensitive and must be backed up separately from workload clusters. Virtual media (for example `redfish-virtualmedia://`) boots over HTTPS to the BMC and avoids DHCP and TFTP on the provisioning network. Upgrades replace nodes rather than patching them, so you need spare capacity and workloads that tolerate draining. Set root device hints when a host has several disks, or the wrong one may be chosen.""",
        diagram="""management cluster                         workload hardware
  Cluster / Machine objects (Cluster API)
        |
  Metal3Machine  --claims-->  BareMetalHost (CR) + Secret(BMC creds)
                                    |
                      Bare Metal Operator -> Ironic
                                    |  Redfish / virtual media
                                    v
                              [BMC] -> server boots image -> joins cluster""",
        example="""A new host is stuck with a registration error. Nothing has booted yet: registration only checks that Ironic can reach and log in to the BMC, so image and network questions are irrelevant at this stage. The status message mentions an authentication failure, and the Secret was created from a file that ended with a newline in the password. Recreating it with `--from-literal` fixes it.

Illustrative output (not captured from a live system):

```bash
$ kubectl -n metal3 get bmh
NAME     STATE         CONSUMER          ONLINE   ERROR
node-0   provisioned   prod-cp-x8k2p     true
node-1   available                       true
node-2   registering                     true     registration error
$ kubectl -n metal3 get bmh node-2 -o jsonpath='{.status.errorMessage}'
```""",
        commands="""kubectl -n metal3 get baremetalhost -o wide      # state, consumer and error columns
kubectl -n metal3 describe bmh node-2            # events show each transition
kubectl -n metal3 get hardwaredata               # inspected CPU, RAM, disks and NICs (newer releases)
kubectl -n metal3 get metal3machine,machine      # which host backs which cluster machine
kubectl -n baremetal-operator-system logs deploy/baremetal-operator-controller-manager
kubectl -n metal3 create secret generic node-2-bmc --from-literal=username=ops --from-literal=password='...'
clusterctl describe cluster prod                 # where the cluster rollout is waiting""",
        failures=(
            ("BareMetalHost shows registration error", "status.errorMessage; reach the BMC from the Ironic network", "Correct the BMC address scheme and the credentials Secret"),
            ("Host stuck inspecting", "Watch the console; did the agent ramdisk boot and call back?", "Fix boot media reachability and the callback route to Ironic"),
            ("Provisioning fails with a checksum error", "Compare image URL content with the declared checksum", "Publish the image and its matching checksum together"),
            ("Cluster scale-up waits for a host", "No BareMetalHost is in available state or matches the selector", "Add or free a matching host and check the labels"),
        ),
        real="Host objects are generated from inventory and applied through GitOps with Argo CD or Flux, while BMC Secrets come from a secrets manager through an operator, not from Git. Cluster API describes the clusters; Metal3 supplies the machines; a CNI such as Cilium or Calico handles pod networking; MetalLB or kube-vip supplies service addresses that a cloud load balancer would normally give. Prometheus watches Ironic, the operator and host states. A rolling upgrade on bare metal takes much longer per node than on virtual machines, so maintenance windows and PodDisruptionBudgets are planned around it.",
        quiz=(
            ("What does a BareMetalHost object represent?", "One physical server and how to manage it", ("A pod that runs on the host", "A virtual machine image", "A Kubernetes namespace"), "It holds BMC and boot details."),
            ("Which project does Metal3 use underneath to provision hardware?", "OpenStack Ironic", ("MAAS region controller", "Docker Swarm", "Nova compute"), "Ironic speaks to the BMCs."),
            ("Why is the management cluster so sensitive?", "It can power and reimage every managed server", ("It runs all user workloads", "It stores container images only", "It has no authentication"), "BMC credentials live there."),
        ),
    ),
    _P + "09-hardware-and-storage-failures": Entry(
        explain="""Hardware fails in a few recognisable ways, and each leaves evidence in a different place. Drives report through SMART or the NVMe health log and through kernel I/O errors. Memory reports corrected and uncorrected ECC events through the kernel's EDAC subsystem and the BMC event log. Fans, power supplies and temperatures appear in BMC sensors. CPU and bus faults appear as machine check or PCIe error messages.

#### Redundancy is not repair
RAID keeps data readable after a drive fails; it does not protect against deletion, corruption or a second failure during rebuild. RAID 1 and 10 rebuild by copying one partner. RAID 5 and 6 read every remaining drive, so rebuilds on large drives take many hours and stress the survivors. Backups remain separate.

#### A disciplined replacement
1. Confirm the fault from two sources where possible.
2. Identify the exact part: serial number and slot, not just `/dev/sdb`, because device names can change between boots.
3. Check that redundancy is intact enough to remove it.
4. Light the locate LED and match it against the serial.
5. Replace, watch the rebuild to completion, and only then close the ticket.

A corrected ECC error now and then is normal; a rising rate on one DIMM is a reason to schedule replacement before it becomes uncorrectable and crashes the host.""",
        diagram="""symptom                evidence                         action
slow I/O, I/O errors -> dmesg + smartctl / nvme log  -> replace drive, rebuild
random reboot        -> BMC SEL + EDAC counters      -> replace DIMM
thermal throttling   -> sensors, fan and inlet temps -> fix airflow or fan
PSU alarm            -> SEL + sensor                 -> swap PSU (check feed first)
NIC flapping         -> ethtool stats, switch logs   -> cable, optic, then NIC""",
        example="""`/proc/mdstat` shows `[U_]` for a RAID 1 array: one member has failed. The kernel log points at `sdb`, but the pull is done by serial number, which is read before the drive is removed. After the new drive is in, copy the partition table from the good disk, add the partition and watch resync. The bootloader must also be installed on the new disk, or the next failure of the other drive leaves an unbootable server.

Illustrative output (not captured from a live system):

```bash
$ cat /proc/mdstat
md0 : active raid1 sdb2[1](F) sda2[0]
      976630464 blocks super 1.2 [2/1] [U_]
$ sudo smartctl -i /dev/sdb | grep Serial
Serial Number:    EXAMPLE123456
$ sudo mdadm /dev/md0 --remove /dev/sdb2
mdadm: hot removed /dev/sdb2 from /dev/md0
```""",
        commands="""cat /proc/mdstat                          # [UU] healthy, [U_] degraded, recovery progress
sudo smartctl -a /dev/sda                 # reallocated and pending sectors, self-test log
sudo nvme smart-log /dev/nvme0            # critical_warning, media_errors, percentage_used
sudo dmesg -T | grep -iE 'I/O error|nvme|ata|EDAC|Hardware Error'
sudo ras-mc-ctl --error-count             # corrected and uncorrected errors per DIMM (rasdaemon)
ipmitool sel elist                        # the BMC's view with timestamps
sudo ledctl locate=/dev/sdb               # blink the bay LED where the backplane supports it
sudo storcli /c0/eall/sall show           # drives behind a Broadcom-based RAID controller""",
        failures=(
            ("blk_update_request: I/O error on one device", "smartctl or nvme smart-log for that device", "Replace the drive identified by serial number"),
            ("Array degraded after a reboot with all drives present", "mdadm --examine on each member", "Re-add the dropped member and check its cable or slot"),
            ("Second drive errors during a RAID 5 rebuild", "Controller log for unrecovered read errors", "Stop writes, copy what is readable and restore from backup"),
            ("Server resets with no OS logs", "BMC event log for power or uncorrectable memory events", "Replace the failing DIMM or power supply named in the event log"),
        ),
        real="Fleets automate detection: node_exporter exposes md state, smartctl_exporter and the BMC exporter expose drive and sensor health, and Alertmanager opens a ticket with serial number, slot and rack position. Remote hands get exactly that information, which is what prevents pulling the wrong disk. Storage systems such as Ceph or a Kubernetes operator are told to mark the device out or drain the node before work starts. Spares are stocked by failure rate and vendor lead time. Returned parts are tracked through the RMA, and drives holding data follow the security team's destruction policy rather than going back unsanitised.",
        quiz=(
            ("Why identify a failed drive by serial number rather than /dev/sdb?", "Device names can change and may point at another disk", ("Linux hides device names from root", "RAID renames every disk hourly", "The serial speeds up the rebuild"), "The serial is printed on the part."),
            ("What does [U_] in /proc/mdstat mean for a two-disk mirror?", "One member is missing or failed", ("Both disks are healthy", "A resync has finished", "The array is encrypted"), "U is up, underscore is not."),
            ("Why is RAID not a backup?", "Deletions and corruption are mirrored to all members", ("RAID cannot survive any drive failure", "RAID stores data only in memory", "RAID works only on NVMe"), "It protects availability, not history."),
        ),
    ),
    _P + "10-real-datacenter-operations": Entry(
        explain="""Day-to-day datacenter work is mostly about doing small physical things to the right machine without surprising anyone. The tooling matters less than the discipline around it.

#### The records
An inventory system (NetBox is a common choice) holds each asset: serial, model, rack and unit, cabling, addresses, owner and warranty. It is only useful if every change updates it. A ticket or change record says what will be done, when, the blast radius, the rollback and who approved it.

#### Work at a distance
Many engineers never touch the hardware: **remote hands** staff at the site follow written instructions. Good instructions name rack, unit, serial number, port label and expected LED state, and ask for confirmation before anything is unplugged.

#### Taking a server out safely
Drain the workload first (cordon and drain in Kubernetes, remove from the load balancer pool, mark out in storage), silence alerts for a bounded time, do the work, verify, then return it and check that traffic arrives. Skipping the drain converts maintenance into an incident.

#### Lifecycle
Receive and verify against the order, rack and cable, set up the BMC, apply firmware and BIOS baseline, burn in, provision, operate, repair, and finally decommission: remove from monitoring and DNS, sanitise drives, update records and dispose with certificates.

#### Safety
Follow site rules on lifting, electrical work and static protection. Never work on a feed without knowing what hangs from it.""",
        diagram="""receive -> rack + cable -> BMC setup -> firmware/BIOS baseline -> burn-in
                                                                   |
   decommission <- repair loop <- operate (monitor) <- provision <-+
        |             ^   |
        |             +---+  drain -> fix -> verify -> return
        +-> erase drives -> update inventory -> dispose""",
        example="""A power supply alarm arrives for one host. Before asking remote hands to act: confirm in the BMC log which PSU failed, check the PDU reading to make sure the problem is not the feed itself (replacing a good supply changes nothing), and verify the second supply is healthy, so a hot swap needs no downtime.

The instruction sent: "Rack R12, unit 18, serial EXAMPLE7, PSU 2 (amber LED). Do not touch PSU 1. Swap with the spare and reply with the LED colour."

Illustrative output (not captured from a live system):

```bash
$ ipmitool sdr type "Power Supply"
PS1 Status       | 64h | ok  | 10.1 | Presence detected
PS2 Status       | 65h | ok  | 10.2 | Presence detected, Failure detected
```""",
        commands="""kubectl cordon node07 && kubectl drain node07 --ignore-daemonsets --delete-emptydir-data   # emptyDir data is lost
amtool silence add instance=node07 --duration=2h --comment='CHG-1042 PSU swap'   # bounded silence
ipmitool chassis identify 60          # blink the chassis ID light for 60 seconds
ipmitool fru                          # confirm the serial before touching anything
sudo lldpcli show neighbors           # record cabling before unplugging
kubectl uncordon node07               # return to service only after health checks""",
        machine="datacenter-bmc-power",
        run=("ipmitool fru",),
        failures=(
            ("The wrong server was powered down", "Compare the serial on the ticket, label and FRU data", "Verify the serial and blink the ID light before any action"),
            ("Alerts flood during planned work", "Was a silence created for the right labels and time?", "Create a time-limited silence as part of the change steps"),
            ("Drain never finishes", "kubectl get pdb and see which pods refuse eviction", "Add replicas or agree a disruption with the service owner"),
            ("Inventory does not match the rack", "Audit serials and LLDP neighbours against records", "Update the source of truth as a required step before closing changes"),
        ),
        real="Changes are sized by risk: a hot-swap disk may be pre-approved, a PDU replacement needs review and a window. Monitoring raises the ticket, the CMDB or NetBox supplies location and owner, automation drains the node and silences alerts, and remote hands do the physical step. Finance and procurement rely on warranty and asset data; security relies on proof of drive sanitisation. After incidents, the fix usually lands in the process: a missing check, an unlabelled cable, a runbook that assumed someone would remember. Measure repeat failures by model and batch, since they often justify a vendor escalation.",
        quiz=(
            ("What comes before physically working on a live cluster node?", "Drain its workload", ("Delete its DNS record", "Erase its disks", "Upgrade its kernel"), "Move work away first."),
            ("What makes a good remote hands instruction?", "Rack, unit, serial, exact part and expected LED state", ("The hostname only", "A request to find the broken one", "The application name"), "Remove all guessing."),
            ("Why give an alert silence an end time?", "So monitoring returns even if someone forgets", ("Silences without it fail to save", "It makes the repair faster", "It reduces power use"), "Permanent silences hide real faults."),
        ),
    ),
}
