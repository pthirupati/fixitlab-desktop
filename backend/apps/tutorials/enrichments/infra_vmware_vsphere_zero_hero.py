"""VMware vSphere: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "vmware-vsphere-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-vcenter-inventory-and-datacenters": Entry(
        explain="""**ESXi** runs virtual machines on one physical server. **vCenter Server**, deployed as an appliance, manages many ESXi hosts as one system and is what makes clusters, vMotion, DRS, central permissions and templates possible.

#### The inventory tree

The root vCenter object contains **datacenters** (usually a physical site). A datacenter holds hosts and clusters, VMs and templates in folders, datastores and networks. Clusters can contain resource pools. Datacenters are boundaries for names and for where networks and storage are defined, so one per site is typical, with clusters inside separating workloads.

#### Permissions and metadata

Access is a user or group, plus a role, on an object, optionally propagating to children. vCenter takes identities from its single sign-on domain or a connected source such as Active Directory or a federated identity provider. **Tags** and categories describe objects (owner, environment, backup tier) and are how automation selects them.

#### What happens if vCenter is down

Running VMs keep running and vSphere HA still restarts them, because the HA agents live on the hosts. You lose central management, DRS balancing, new vMotions and whatever depends on the API, such as backup jobs. Protect the appliance with its built-in file-based backup (configured in the management interface on port 5480), keep DNS and time correct, and snapshot it only briefly before upgrades.""",
        diagram="""vCenter Server (appliance)  -- SSO / identity source
  Datacenter: DC-East
    |- Cluster: prod        -> esxi-01, esxi-02, esxi-03 -> resource pools
    |- Cluster: mgmt        -> esxi-11, esxi-12
    |- VM folders           -> /prod/web, /prod/db        (permissions, organisation)
    |- Datastores           -> vmfs-prod-01, nfs-iso
    +- Networks             -> VLAN10-web, VLAN20-db""",
        example="""An application team needs to power-cycle and console into its own VMs, nothing else. Put the VMs in a folder, create a custom role with power and console privileges and grant the AD group on that folder with propagation. Granting at the datacenter would expose every VM.

Illustrative output (not captured from a live system):

```bash
$ govc about
Name:         VMware vCenter Server
Vendor:       VMware, Inc.
Version:      8.0.3
$ govc ls /DC-East/vm/prod/web
/DC-East/vm/prod/web/web-prod-01
/DC-East/vm/prod/web/web-prod-02
$ govc permissions.ls /DC-East/vm/prod/web
```

Test with a member account: they should see the folder and not the datastores' file browser or other teams' VMs. New VMs created in the folder inherit the grant, which is why folders should follow ownership rather than the physical layout.""",
        commands="""export GOVC_URL=vcenter.example.com GOVC_USERNAME=readonly@vsphere.local   # password via a secret store
govc about                              # version and API endpoint
govc ls /                               # datacenters
govc find / -type m -name 'web*'        # find VMs anywhere in the tree
govc tags.ls                            # tags used for ownership and backup selection
govc events /DC-East/vm/prod/web/web-prod-01   # what happened to one object
govc permissions.ls /DC-East            # who has which role""",
        failures=(
            ("Cannot sign in to vCenter although the appliance responds", "Check the identity source, appliance time and DNS, and try a local SSO administrator", "Repair the identity source or time synchronisation and keep a break-glass account"),
            ("vSphere Client shows 503 or services are not available", "In the management interface or with service-control --status, look for stopped services and full partitions", "Free the full partition and start the services"),
            ("A host shows as disconnected or not responding", "Ping and check the management network and the vpxa and hostd agents", "Restore management connectivity and reconnect the host"),
            ("A user sees more or fewer objects than intended", "Trace the permission from the object up to see where it is defined and propagated", "Grant the role to a group at the narrowest folder that fits"),
        ),
        real="""vCenter is management-plane infrastructure: it sits on a restricted network, authenticates through the corporate identity provider with MFA, and logs to the SIEM. Its file-based backup is scheduled and restores are rehearsed. Terraform's vSphere provider creates VMs in named folders, Ansible's dynamic inventory groups hosts by tags, backup software selects VMs by tag, and monitoring reads performance through the same API, so renaming a folder or tag category can break several pipelines at once. A service account per integration, with only its needed privileges, keeps that traceable.""",
        quiz=(
            ("vCenter is offline. What happens to running VMs?", "They keep running, and HA can still restart them", ("They power off until vCenter returns", "They are suspended to disk", "They move to another datacenter"), "Execution and HA live on the hosts."),
            ("What is a permission in vCenter made of?", "A user or group, a role and an object", ("A password, a host and a port", "A tag and a datastore", "A cluster and a license"), "Propagation then decides inheritance."),
            ("Why grant access on a VM folder rather than the datacenter?", "It limits access to the objects the team owns", ("Datacenter permissions never propagate", "Folders are required for power operations", "It reduces license use"), "Least privilege."),
        ),
    ),
    _P + "02-esxi-hosts-and-clusters": Entry(
        explain="""ESXi is a small type 1 hypervisor. The **VMkernel** schedules CPU, manages memory and runs storage and network stacks. `hostd` manages the host locally and `vpxa` is the agent that talks to vCenter. You administer it through vCenter, not by logging in; SSH and the shell are off by default.

#### Clusters

A cluster pools hosts so VMs can move and restart among them. HA restarts VMs after a host failure, DRS places and balances them, and EVC presents a common CPU feature level so vMotion works across processor generations.

#### Sharing resources

Overcommitting CPU and memory is normal and safe only within limits. **Reservations** guarantee an amount, **limits** cap it, **shares** decide priority when there is contention. Under memory pressure ESXi shares pages, balloons, compresses and finally swaps to disk, and swapping is very visible to guests.

#### Operations

Maintenance mode empties a host before work. Hosts in a cluster should have the same build, drivers and firmware, managed as one desired image with vSphere Lifecycle Manager. Size the cluster for N+1: the surviving hosts must carry everything when one is down. Lockdown mode forces management through vCenter. A purple diagnostic screen means the VMkernel stopped; capture it and the core dump before rebooting.""",
        diagram="""vCenter --(vpxa/hostd)--> Cluster prod [HA + DRS + EVC]
      esxi-01                 esxi-02                 esxi-03
   VMkernel: CPU sched | memory | storage | network
      |  |  |                 |  |                    |
     VMs ...                 VMs ...              spare capacity (N+1)
   shared datastores and the same port groups visible to every host""",
        example="""Three hosts, each 512 GB, run VMs using 1.0 TB of active memory. With one host gone, 1024 GB remain for 1.0 TB (1000 GB) plus hypervisor overhead: there is effectively no headroom, so a failure would cause swapping. A fourth host, or reclaiming oversized VMs, is needed before calling the cluster resilient.

Illustrative output (not captured from a live system):

```bash
$ esxcli system version get
   Product: VMware ESXi
   Version: 8.0.3
$ esxcli system maintenanceMode get
Disabled
$ vim-cmd vmsvc/getallvms
```

Patching one host at a time then follows: enter maintenance mode (DRS evacuates the VMs), remediate, reboot, verify the version and that datastores and networks are all present, and only then move to the next.""",
        commands="""govc host.info -host esxi-01.example.com        # CPU, memory, state
esxcli system version get                       # on the host: exact build
esxcli software vib list | head                 # installed drivers and packages
esxcli hardware platform get                    # server model and serial number
tail -f /var/log/vmkernel.log                   # storage, network and hardware messages
/etc/init.d/hostd restart && /etc/init.d/vpxa restart   # management agents only; VMs keep running
esxtop                                          # live CPU (c), memory (m), network (n), disk (d, u, v)""",
        machine="vmware-vm-will-not-start",
        run=("vc host list",),
        failures=(
            ("Host is Not Responding in vCenter while its VMs still run", "Ping management, then check hostd and vpxa and the host logs", "Restore the management network or restart the management agents"),
            ("Purple diagnostic screen", "Photograph the screen and collect the core dump and hardware management logs", "Apply the driver, firmware or hardware fix the vendor identifies from the dump"),
            ("vMotion to a new host fails on CPU compatibility", "Compare CPU generations and the cluster's EVC mode", "Enable an EVC baseline that every host in the cluster supports"),
            ("VMs are slow and the host is swapping", "esxtop memory view for swap and balloon activity", "Migrate or resize VMs to remove memory overcommitment"),
        ),
        real="""Hosts are built identically by scripted installation or Auto Deploy, checked against the hardware compatibility list, and updated as a cluster image so driver and firmware stay in the tested combination. Capacity reports track usage with one host removed, not the raw total. Hardware health comes from the server's management controller (iDRAC, iLO) as well as vCenter. Network and storage teams own the switch ports and LUN masking each host needs, so adding a host is a joint change. Terraform and PowerCLI configure port groups and datastores consistently, avoiding the one host where a VLAN is missing.""",
        quiz=(
            ("What does restarting hostd and vpxa do to running VMs?", "Nothing; they are management agents", ("Reboots every VM", "Suspends VMs to disk", "Disconnects VM networking permanently"), "The VMkernel keeps running the VMs."),
            ("What does N+1 sizing mean for a cluster?", "All workloads still fit with one host unavailable", ("One VM is kept per host", "Every VM has a second copy running", "One datastore is left empty"), "Maintenance and failures both need it."),
            ("What does a memory reservation do?", "Guarantees that amount to the VM", ("Caps the VM at that amount", "Sets priority only under contention", "Reserves disk space for snapshots"), "Limits cap and shares prioritise."),
        ),
    ),
    _P + "03-vm-provisioning-and-templates": Entry(
        explain="""A virtual machine is a set of files on a datastore: a `.vmx` configuration, `.vmdk` disks, an `.nvram` firmware file and logs, plus swap while powered on. Creating one from an ISO works but produces slightly different servers every time. A **template** is a prepared VM that cannot be powered on and is cloned to produce new ones.

#### Building a good template

Install the OS, patches, VMware Tools (open-vm-tools on Linux) and agents; then **generalise** it: remove host keys, machine ID, leftover leases and logs on Linux, or run sysprep on Windows. **Guest customization specifications** or **cloud-init** then set name, address and users at first boot. A **content library** versions and distributes templates across vCenters.

#### Virtual hardware choices

Use the paravirtual devices (VMXNET3 network, PVSCSI or NVMe disk controllers). **Thin** disks allocate on write and can overfill a datastore; **thick** lazy zeroed reserves space; eager zeroed also writes zeros up front and is used where required, such as some clustered disks. Full clones are independent; linked and instant clones share a parent and suit short-lived machines.

#### Sizing

Give what the workload needs. Extra vCPUs add scheduling cost, and oversized VMs waste capacity that others need. Templates need a patch cycle, or every new server starts out vulnerable.""",
        diagram="""ISO install -> patch + tools + agents -> generalise -> template (content library)
                                                          |
                              clone + customization / cloud-init (name, IP, keys)
                                                          |
                         new VM -> join domain / config management -> monitoring + backup tags""",
        example="""Ten web servers are cloned from a Linux template and several receive the same IP address from DHCP. The template kept its `/etc/machine-id`, which many distributions use to build the DHCP client identifier. The fix belongs in the template.

```bash
sudo truncate -s 0 /etc/machine-id
sudo rm -f /etc/ssh/ssh_host_*
sudo cloud-init clean --logs
```

Illustrative output (not captured from a live system):

```bash
$ govc vm.clone -vm tmpl-ubuntu-2404 -ds vmfs-prod-01 -on=true web05
$ govc vm.ip web05
10.0.10.57
$ govc vm.info web05
Name:           web05
  Power state:  poweredOn
```

Ensure the distribution regenerates SSH host keys at first boot (cloud-init does) before removing them. Already-cloned servers need their machine ID and keys regenerated too; fixing the template helps only future clones.""",
        commands="""govc vm.markastemplate tmpl-ubuntu-2404                # turn a prepared VM into a template
govc vm.clone -vm tmpl-ubuntu-2404 -on=false -c 2 -m 4096 web05   # clone with a size
govc vm.power -on web05
govc vm.ip web05                                       # waits for Tools to report an address
govc device.ls -vm web05                               # controllers, NICs, disks
govc vm.disk.change -vm web05 -disk.label 'Hard disk 1' -size 80G   # grow, then grow the guest filesystem
govc library.ls                                        # content libraries""",
        failures=(
            ("Clone boots with a duplicate IP address or SSH host key", "Compare machine-id and host key fingerprints between clones", "Generalise the template and regenerate identity on existing clones"),
            ("Guest customization does not apply", "Check Tools is installed and running and read the guest customization log", "Install a supported Tools version and use a matching customization method"),
            ("No bootable device after changing firmware or controller type", "Compare the VM's firmware and controller with how the OS was installed", "Restore the original BIOS or EFI setting and controller"),
            ("Thin provisioned datastore fills and VMs pause", "Compare provisioned with actual capacity", "Free or add datastore space and set an alarm on usage and overcommitment"),
        ),
        real="""Template builds are automated with Packer from version-controlled definitions, rebuilt after each patch cycle, scanned and published to a content library; old versions are retired. Terraform clones from the library with cloud-init data, Ansible applies the role, and the same pipeline registers DNS, monitoring and backup tags, so a server is complete without manual steps. Requests arrive through a portal with standard sizes, which keeps sizing sane and reporting simple. Decommissioning is a pipeline too: remove from monitoring, backup, DNS and the directory, then delete.""",
        quiz=(
            ("Why generalise an image before making it a template?", "So clones do not share identity such as keys and IDs", ("So the template can be powered on", "So thin disks become thick", "So vCenter licenses it"), "Identical identity causes conflicts."),
            ("What is the risk of thin provisioned disks?", "The datastore can fill as disks grow", ("The guest cannot grow its filesystem", "Snapshots become impossible", "vMotion is disabled"), "Space is allocated only on write."),
            ("Which clone type stays dependent on its parent disk?", "Linked clone", ("Full clone", "Template deployment", "Cold migration"), "It writes changes to its own delta on top of the parent."),
        ),
    ),
    _P + "04-storage:-vmfs-nfs-and-vsan-intro": Entry(
        explain="""A **datastore** is where VM files live, and shared datastores let any host in a cluster run any VM.

#### Three kinds

- **VMFS** is VMware's clustered filesystem on a block device (Fibre Channel, iSCSI or local disk). Several hosts mount it at once, and on-disk locks stop two from running the same VM.
- **NFS** (3 or 4.1) is a file share exported by a NAS and mounted by each host; the array owns the filesystem.
- **vSAN** pools disks inside the hosts into one datastore. A storage policy sets how many failures to tolerate: mirroring (RAID-1) with FTT=1 needs three hosts, erasure coding such as RAID-5 needs more hosts and uses less capacity at the cost of write work.

#### Paths and failures

Block storage should have at least two paths through separate adapters and switches; the multipathing policy chooses among them. All paths down (APD) means the host cannot tell whether the device will return; permanent device loss (PDL) means the array said it is gone. HA's VM Component Protection can respond to both.

#### Capacity and performance

Watch latency, not only free space: guest, kernel and device latency point to different causes. Keep free space for snapshots, swap files and rebuilds. A full VMFS datastore stops thin disks from growing and pauses VMs.""",
        diagram="""VMs on esxi-01            VMs on esxi-02
   |  vmhba0   vmhba1        |  vmhba0   vmhba1
   +----+--------+-----------+----+--------+
     fabric A  fabric B  -> SAN array -> LUN -> VMFS datastore (shared, locked per file)
   VMkernel NIC -> IP network -> NAS export -> NFS datastore
   local disks in every host -> vSAN datastore (policy: FTT, RAID-1 / RAID-5)""",
        example="""A datastore shows 92 percent used and growing. Before moving anything, find what is using it: large thin disks, old snapshots, powered-off VMs, orphaned folders. Here two snapshot chains from a month ago account for 300 GB. Removing them (during a quiet period, with room for the merge) solves it without new storage.

Illustrative output (not captured from a live system):

```bash
$ govc datastore.info vmfs-prod-01
Name:        vmfs-prod-01
  Type:      VMFS
  Capacity:  2047.8 GB
  Free:      161.2 GB
$ govc datastore.ls -l -ds vmfs-prod-01 web-prod-01
$ esxcli storage core path list | grep -c 'State: active'
8
```

Check path count as well: a host with half its paths dead still works and hides the fault until the second fabric has a problem.""",
        commands="""esxcli storage filesystem list                      # mounted datastores and free space
esxcli storage vmfs extent list                     # which device backs each VMFS volume
esxcli storage core path list                       # every path and its state
esxcli storage nmp device list                      # multipathing policy per device
esxcli storage core adapter rescan --all            # after presenting a new LUN
esxcli storage nfs list                             # NFS mounts and whether accessible
esxcli vsan health cluster list                     # vSAN health summary on a vSAN host""",
        failures=(
            ("All paths down or lost access to volume in events", "Check path states, fabric switch logs and array controller status", "Restore the failed fabric, cabling or array path"),
            ("No space left on device and VMs paused with a question", "datastore.info and a listing of the largest files", "Free or extend the datastore, then answer the question to resume"),
            ("A new LUN is not offered on one host", "Compare LUN masking and zoning for that host's adapters", "Present the LUN to the host's WWPN or IQN and rescan"),
            ("NFS datastore is inaccessible on one host", "vmkping the NAS from the storage VMkernel port and check the export list", "Allow that host's VMkernel address in the export and fix its VLAN"),
        ),
        real="""Storage is a shared responsibility: the storage team zones and masks LUNs or exports shares, the virtualisation team mounts and monitors them, and both need the same naming to talk during an incident. Alarms fire on datastore usage, latency and lost paths, and thin provisioning is tracked at both the vSphere and array layer, because either can run out first. Storage policies and tags let provisioning automation place database disks on faster tiers. Backup proxies read the same datastores, so their schedules are part of the performance picture.""",
        quiz=(
            ("How can several hosts safely share one VMFS datastore?", "VMFS uses on-disk locks for files in use", ("Only one host mounts it at a time", "vCenter copies it to each host", "Each host formats its own partition"), "Locks prevent two hosts running one VM."),
            ("What does a vSAN failures-to-tolerate setting control?", "How many host or disk failures an object survives", ("How many snapshots are allowed", "How many VMs a host may run", "How often backups run"), "It is set through storage policy."),
            ("What is the difference between APD and PDL?", "APD may recover; PDL is reported as permanently gone", ("APD is for NFS only; PDL for local disks only", "APD affects networking; PDL affects memory", "They are two names for the same state"), "HA can respond differently to each."),
        ),
    ),
    _P + "05-networking:-vswitches-and-port-groups": Entry(
        explain="""Every VM adapter connects to a **port group** on a virtual switch, and the switch reaches the physical network through the host's uplinks (`vmnic`).

#### Standard and distributed

A **standard switch** is configured on each host separately; a port group with the same name must exist identically everywhere or vMotion fails or lands a VM on the wrong network. A **distributed switch** is defined once in vCenter and pushed to hosts, adding features such as LACP, port mirroring and Network I/O Control.

#### VLANs

With virtual switch tagging, the port group carries a VLAN ID and the physical port is a trunk. VLAN 0 leaves tagging to the physical switch; 4095 on a standard switch passes tags through to the guest.

#### VMkernel adapters

The host's own traffic (management, vMotion, iSCSI/NFS, vSAN, FT logging) uses `vmk` interfaces, ideally on separate VLANs so one cannot starve another.

#### Teaming and security

The default policy, route based on originating virtual port, pins each VM port to one uplink and needs no switch configuration. IP hash requires a static port channel on the switch. Security settings control promiscuous mode, MAC address changes and forged transmits; keep them rejecting unless a workload such as a virtual router needs otherwise. Jumbo frames must match on every hop.""",
        diagram="""VM web01          VM db01                 vmk0 mgmt   vmk1 vMotion
   |                 |                       |            |
[PG web VLAN10]  [PG db VLAN20]          [PG mgmt 5]  [PG vmotion 30]
   +-----------------+--- vSwitch / vDS -----+------------+
                         |                  |
                      vmnic0             vmnic1       (teamed uplinks)
                         |                  |
                   physical switch A    switch B   -- 802.1Q trunks: 5,10,20,30""",
        example="""After a VM is migrated to a newly added host it loses its network. The port group exists there with VLAN 100 configured, but the new host's switch ports are access ports, not trunks carrying VLAN 100. Name matching let vMotion proceed; the physical side was wrong.

Illustrative output (not captured from a live system):

```bash
$ esxcli network nic list
Name    Link Status  Speed
vmnic0  Up           25000
vmnic1  Up           25000
$ esxcli network vswitch standard portgroup list
Name   Virtual Switch  Active Clients  VLAN ID
web    vSwitch0                     1      100
$ vmkping -I vmk1 -d -s 8972 10.0.30.12
```

The last command tests jumbo frames on the vMotion network: 8972 bytes plus headers makes 9000, with fragmentation forbidden. If it fails while a normal ping succeeds, some hop has a smaller MTU.""",
        commands="""esxcli network vswitch standard list                  # uplinks, MTU, port groups
esxcli network vswitch dvs vmware list                # distributed switches on this host
esxcli network ip interface ipv4 get                  # VMkernel addresses
esxcli network nic list                               # link state and speed per vmnic
esxcli network nic stats get -n vmnic0                # errors and drops
esxcli network vswitch standard policy failover get -v vSwitch0   # active and standby uplinks
vmkping -I vmk1 -d -s 8972 10.0.30.12                 # end-to-end jumbo test""",
        failures=(
            ("VM has no connectivity on one host only", "Compare the port group VLAN and the physical trunk on that host's uplinks", "Allow the VLAN on the physical switch ports for that host"),
            ("Intermittent loss after selecting route based on IP hash", "Check whether the physical ports form a static port channel", "Configure the port channel or return to originating virtual port"),
            ("vMotion or storage stalls although ping works", "vmkping with a large payload and do-not-fragment", "Set a consistent MTU on the VMkernel port, virtual switch and physical path"),
            ("A virtual firewall or nested host receives no traffic", "Read the port group security policy", "Allow promiscuous mode or forged transmits only on a dedicated port group"),
        ),
        real="""Virtual networking is a joint design with the network team: VLAN list, trunk configuration, redundancy across two physical switches and LLDP or CDP to prove which port each uplink uses. Distributed switches are managed as code through PowerCLI or Terraform so that every host is identical, and their configuration is exported as a backup. NSX adds overlay segments and distributed firewalling where microsegmentation is required. When a VM cannot be reached, engineers walk the path guest, port group, uplink, switch port, gateway, firewall, and each team owns a part of it.""",
        quiz=(
            ("Where is a standard switch configured?", "Separately on each host", ("Once for the whole datacenter", "Inside each guest", "On the physical switch"), "Distributed switches are central."),
            ("What does a VLAN ID on a port group require of the physical ports?", "They must trunk that VLAN", ("They must be access ports in another VLAN", "They must use jumbo frames", "They must disable spanning tree"), "The virtual switch sends tagged frames."),
            ("Which teaming policy needs a port channel on the physical switch?", "Route based on IP hash", ("Route based on originating virtual port", "Explicit failover order", "Route based on source MAC hash"), "Without it MAC addresses flap."),
        ),
    ),
    _P + "06-vmotion-and-drs": Entry(
        explain="""**vMotion** moves a running VM to another host with no perceived outage. ESXi copies the memory while the VM runs, tracks pages that change, copies those again in ever smaller passes, then briefly stops the VM, sends the remainder and resumes it on the destination, which announces the VM's MAC address to the network.

#### Requirements

A vMotion VMkernel network between hosts, the same networks available on both, compatible CPU features (EVC helps) and no device tied to the source host, such as a connected local ISO or some passthrough hardware. **Storage vMotion** moves disks between datastores; doing both at once works even without shared storage.

A VM that dirties memory faster than the network copies it will converge slowly; ESXi can slow its vCPUs to finish, which the application may notice.

#### DRS

DRS chooses the initial host and recommends or performs migrations to give VMs the resources they want. Automation levels are manual, partially automated (placement only) and fully automated, with a migration threshold that controls how eager it is. Since 7.0 it scores how well each VM is served rather than only balancing host load.

#### Rules

Anti-affinity keeps redundant VMs apart; affinity keeps chatty ones together; VM-to-host rules pin for licensing. "Must" rules can block HA restarts and maintenance, so prefer "should" unless compliance demands otherwise.""",
        diagram="""source esxi-01                                destination esxi-02
  VM running  --- memory pre-copy (pass 1: all pages) ------->  shell VM
              --- pass 2..n: only changed pages ------------->
  stun (brief) --- last pages + CPU/device state ------------->  resume
                                                               RARP -> switch learns new port
shared datastore (or Storage vMotion copies the disks too)""",
        example="""Two domain controllers are found on the same host after a DRS migration; one host failure would take both. Add a VM-VM anti-affinity rule and let DRS move one. A second case the same day: a VM will not migrate because an ISO from the host's local datastore is still connected. Disconnect the drive and retry.

Illustrative output (not captured from a live system):

```bash
$ govc cluster.rule.create -cluster prod -name dc-apart -enable -anti-affinity dc01 dc02
$ govc cluster.rule.ls -cluster prod -name dc-apart
dc01
dc02
$ govc device.cdrom.eject -vm web-prod-01
$ govc vm.migrate -host esxi-02.example.com web-prod-01
```

With only two hosts in the cluster, this rule means one host cannot enter maintenance without breaking it, so plan the capacity and the rule together.""",
        commands="""govc vm.migrate -host esxi-02.example.com web-prod-01     # compute vMotion
govc vm.migrate -ds vmfs-prod-02 web-prod-01              # storage vMotion
govc object.collect -s /DC-East/host/prod configurationEx.drsConfig.enabled   # is DRS on
govc cluster.rule.ls -cluster prod                        # existing affinity rules
govc events -n 30 web-prod-01                             # who moved it and when
vmkping -I vmk1 10.0.30.12                                # vMotion network reachability (on host)""",
        failures=(
            ("vMotion fails at a low percentage or times out connecting", "vmkping between the vMotion VMkernel addresses including a large payload", "Fix the vMotion VLAN, addressing or MTU"),
            ("The target host does not support the virtual machine's current hardware requirements", "Compare CPU features and the cluster EVC mode", "Configure EVC, power cycling VMs that need the lower baseline"),
            ("Migration refused because a device uses a backing that is not accessible", "Check for connected local ISOs, serial ports or passthrough devices", "Disconnect or remove the host-bound device"),
            ("DRS never moves anything although one host is overloaded", "Check automation level, threshold, rules and VM overrides", "Set the automation level to fully automated and remove blocking overrides"),
        ),
        real="""Routine host patching depends entirely on vMotion, so its network is redundant, isolated (traffic can expose memory contents, and encryption should be considered) and tested after every change. DRS runs fully automated in most production clusters, with rules for the few pairs that must be separate and groups for licensed software. Application teams are told that migration is near-transparent but that clustered databases with tight heartbeat timeouts may notice the stun, so their timeouts are reviewed. Monitoring should record migrations on the same timeline as application latency.""",
        quiz=(
            ("What is copied repeatedly during vMotion?", "Memory pages that changed since the previous pass", ("The virtual disks on shared storage", "The guest operating system installer", "The vCenter database"), "Iterative pre-copy shrinks the final pause."),
            ("Which rule keeps two redundant VMs on different hosts?", "VM anti-affinity", ("VM affinity", "A memory reservation", "An EVC baseline"), "It separates them."),
            ("Why can a mandatory affinity rule be risky?", "It can prevent restarts or evacuation when capacity is short", ("It disables snapshots", "It changes the VM's MAC address", "It removes shared storage"), "Must rules are never violated by DRS or HA."),
        ),
    ),
    _P + "07-ha-admission-control-and-ft-intro": Entry(
        explain="""**vSphere HA** restarts VMs on surviving hosts when a host fails. It is a restart, so the guest and application boot again. Agents on each host elect a primary that watches the others using **network heartbeats** and, to tell a dead host from a cut-off one, **datastore heartbeats**. An isolated but running host follows the configured isolation response.

#### Admission control

HA can restart VMs only if capacity was kept free. Admission control refuses power-ons that would eat into it. The usual policy reserves a **percentage of cluster resources** derived from the number of host failures to tolerate; alternatives are slot-based calculation and dedicated failover hosts. The calculation is based on reservations plus overhead, so with few reservations it can allow more than the survivors run comfortably; performance degradation settings and real usage need watching too.

#### Extra protections

Restart priority and dependencies order the recovery. VM Monitoring restarts a guest whose Tools heartbeat stops. Component Protection reacts to lost storage.

#### Fault Tolerance

FT keeps a live secondary VM on another host, updated continuously, and takes over with no restart and no lost state. It costs double the resources, needs a low-latency logging network and limits vCPUs (the maximum depends on license). It protects against host failure only: a guest crash or bad change is mirrored. Application clustering is often the better answer.""",
        diagram="""cluster of 4 hosts, tolerate 1 failure -> about 25% of CPU and memory held back
  primary HA agent <== network heartbeats ==> other hosts
                   <== datastore heartbeats == (dead, or only isolated?)
host fails -> VMs restarted elsewhere by priority:  database -> app -> web
FT VM:  primary (esxi-01) == continuous state sync ==> secondary (esxi-02)""",
        example="""Four equal hosts, one failure tolerated: HA holds back 25 percent. A new VM fails to power on with insufficient resources although vCenter shows free memory. The free memory is the reserved failover capacity. Also check for one VM with a very large reservation, which inflates the requirement.

Illustrative output (not captured from a live system):

```bash
$ govc object.collect -s /DC-East/host/prod configurationEx.dasConfig.admissionControlEnabled
true
$ govc object.collect -s /DC-East/host/prod summary.effectiveMemory
$ govc object.collect -s /DC-East/host/prod/esxi-01.example.com runtime.dasHostState.state
connectedToMaster
```

The options are to add a host, reduce reservations or reclaim idle VMs. Disabling admission control makes the VM power on and removes the guarantee; the next host failure then leaves some VMs off, at the worst time.""",
        commands="""govc object.collect -s /DC-East/host/prod configurationEx.dasConfig.enabled   # is HA on
govc cluster.change -ha-enabled=true /DC-East/host/prod   # enable HA
govc events -n 50 /DC-East/host/prod            # HA restarts and failover messages
grep -i 'isolat\\|master\\|slave' /var/log/fdm.log | tail   # on a host: HA agent decisions
govc vm.info web-prod-01                        # where it restarted
govc object.collect -s /DC-East/host/prod/esxi-01.example.com summary.runtime.connectionState""",
        failures=(
            ("Insufficient resources to satisfy configured failover level for vSphere HA", "Compare reserved failover capacity, VM reservations and host count", "Add capacity or reduce oversized reservations"),
            ("vSphere HA agent cannot be installed or is unreachable on a host", "Check management network, DNS and firewall between hosts and read fdm.log", "Fix host networking and reconfigure HA on that host"),
            ("VMs did not restart after a host failure", "Check restart priority settings, compatible hosts, mandatory rules and datastore access", "Remove the constraint that leaves no valid host and confirm shared storage"),
            ("Cluster warns of fewer than the required heartbeat datastores", "Count datastores shared by all hosts", "Present a second shared datastore to every host"),
        ),
        real="""HA is on in almost every production cluster; what differs is whether it has been tested. Teams fail a host in a maintenance window and time the application recovery, because VM restart is only the first step: the database still has to recover and services must start in order. Restart priorities follow dependency order, with domain controllers and DNS first. Monitoring alerts on host loss and on admission control being disabled. FT is reserved for small, critical systems that cannot cluster themselves; most services get availability from load balancers and replicas, with HA as the backstop.""",
        quiz=(
            ("What happens to a VM protected by HA when its host fails?", "It is restarted on another host", ("It continues with no interruption", "It is restored from last night's backup", "It waits for the host to be repaired"), "HA is restart-based."),
            ("What is admission control for?", "Keeping enough spare capacity for failover", ("Checking user passwords", "Blocking vMotion at night", "Limiting snapshot age"), "It refuses power-ons that would use the reserve."),
            ("What does Fault Tolerance not protect against?", "A guest operating system crash or bad change", ("Failure of the primary host", "Loss of the primary host's power", "A hardware fault on the primary host"), "The secondary mirrors the guest exactly."),
        ),
    ),
    _P + "08-snapshots-and-backup-integration": Entry(
        explain="""A snapshot preserves a VM's disk state at a moment. The original disk stops changing and new writes go to a **delta disk** (SEsparse on VMFS6); optionally memory is saved too. Reads search the chain, so long chains cost performance, and deltas grow with every changed block, up to the size of the disk.

Deleting a snapshot does not roll anything back: it merges the delta into the parent so the current state is kept. **Reverting** discards everything written since. The merge needs I/O and space and ends with a brief stun. VMware supports up to 32 snapshots in a chain but advises keeping only a few, for no more than about 72 hours.

#### How backup uses them

Backup products use the vSphere storage APIs for data protection: take a snapshot, read the frozen disks through a proxy, then delete the snapshot. **Changed Block Tracking** lets incrementals copy only what changed. Quiescing through VMware Tools (VSS in Windows) makes the data application-consistent; without it the copy is crash-consistent, like a power cut.

#### Why it is not backup

The delta depends on the base disk on the same datastore. A backup is an independent copy, kept elsewhere, with retention, and proven by restore. Databases often need their own log backups for point-in-time recovery.""",
        diagram="""before:   web01.vmdk  <- writes
after snapshot:
          web01.vmdk (frozen) <- web01-000001 delta  <- writes go here
backup:   snapshot -> proxy reads frozen disk (changed blocks only) -> repository -> delete
delete = merge delta into parent (keep changes)      revert = throw delta away""",
        example="""A backup job fails every night for one VM and the VM's disks say consolidation is needed. A proxy still has the VM's disk hot-added from a failed job, so vCenter could not remove the snapshot and the chain grew. Remove the stale disk from the proxy (without deleting its files), then consolidate during a quiet period.

Illustrative output (not captured from a live system):

```bash
$ govc snapshot.tree -vm db01 -D -s
[Dec 26 01:00]  backup-temp
  [Dec 27 01:00]  backup-temp
$ govc datastore.ls -l -ds vmfs-prod-01 'db01/*-sesparse.vmdk'
$ govc snapshot.remove -vm db01 '*'
```

Before consolidating, check free space: merging a large delta needs headroom, and a heavily writing database may take a long time and a noticeable stun. Removing device files from the proxy is the dangerous step; detach only.""",
        commands="""govc snapshot.create -vm web01 pre-patch-CHG1234     # name it after the change
govc snapshot.tree -vm web01 -D -s                   # dates and sizes of the chain
govc snapshot.revert -vm web01 pre-patch-CHG1234     # roll back, losing later writes
govc snapshot.remove -vm web01 pre-patch-CHG1234     # keep changes, merge the delta
vim-cmd vmsvc/getallvms                              # on a host: VM IDs for snapshot.get
vim-cmd vmsvc/snapshot.get 12                        # snapshot tree for one VM""",
        failures=(
            ("Virtual machine disks consolidation is needed", "Check for leftover delta files and disks attached to a backup proxy", "Detach stale proxy disks and run Consolidate with adequate free space"),
            ("Failed to quiesce the virtual machine", "Check Tools status and VSS writer state in the guest", "Repair Tools or the failing VSS writer and retry"),
            ("Unable to access file since it is locked", "Identify which host or proxy holds the lock on the named disk", "Release the holder, usually a backup proxy, before retrying"),
            ("Incremental backups are suspiciously large or restores are inconsistent", "Check whether changed block tracking was reset or invalidated", "Reset changed block tracking and take a new full backup"),
        ),
        real="""Change procedure allows a snapshot for patching with a named ticket and a removal deadline, and a scheduled report lists snapshots older than a day or two with their owners. Backup is a separate system with its own storage, immutable or offline copies against ransomware, retention set by policy and restore tests on a calendar. Selection is by tag so new VMs are protected automatically, and monitoring alerts on VMs with no successful recovery point, which is more useful than counting failed jobs. Database teams add native log backups for their recovery point targets.""",
        quiz=(
            ("What does deleting a snapshot do to the VM's current data?", "Keeps it by merging the delta into the parent", ("Discards everything since the snapshot", "Restores the disk to the snapshot time", "Deletes the virtual disk"), "Revert is the operation that discards."),
            ("Why is a snapshot not a backup?", "It depends on the original disk on the same storage", ("It cannot be taken on a running VM", "It never includes disk data", "It expires after one reboot"), "Losing the datastore loses both."),
            ("What does changed block tracking enable?", "Incremental backups that copy only changed blocks", ("Faster vMotion between clusters", "Automatic snapshot deletion", "Memory compression"), "The API reports which blocks changed."),
        ),
    ),
    _P + "09-monitoring-with-vrealize---aria": Entry(
        explain="""vCenter shows live charts and alarms, but keeps detail briefly: real-time samples are 20 seconds apart and are rolled up into coarser averages as they age, which hides short spikes. A monitoring platform keeps history, correlates objects and forecasts capacity.

#### Names

VMware's **vRealize Operations** was renamed **Aria Operations**, and vRealize Log Insight became Aria Operations for Logs. Under Broadcom's VCF 9 the branding moved again to VCF Operations. The job is the same: collect metrics, events and topology through vCenter adapters, learn normal behaviour, raise alerts with related evidence and report capacity remaining.

#### What to watch

Contention, not only usage: CPU ready and co-stop, memory ballooning and swapping, datastore latency, dropped packets. A host at 80 percent CPU with no ready time is fine; a host at 40 percent with VMs waiting is not.

`cpu.ready.summation` is milliseconds within a sample interval. For a 20 second real-time sample, percentage = value / 20000 x 100, per vCPU. Dividing a VM total by its vCPU count gives an average.

#### Design

Alert on symptoms that need action and route by owner. Too many default alerts train people to ignore all of them. Size the monitoring appliance for object count and retention, and monitor it too.""",
        diagram="""ESXi hosts -> vCenter (20 s real-time, rolled up) --API--> Aria / VCF Operations
ESXi + vCenter syslog ------------------------------------> log platform
                                                            |
                         alerts (contention, faults) -> ticket / on-call
                         dashboards + capacity forecast -> monthly review""",
        example="""Users report a slow application every morning. Daily averages look calm. Real-time data shows the VM's `cpu.ready.summation` at 3200 ms per vCPU: 3200 / 20000 = 16 percent of the interval spent waiting for a physical core. At the same time many large VMs on that host start scheduled scans. Stagger the scans and reduce the oversized VMs.

Illustrative output (not captured from a live system):

```bash
$ govc metric.ls /DC-East/vm/prod/web/web-prod-01 | grep -i ready
cpu.ready.summation
$ govc metric.sample -n 6 /DC-East/vm/prod/web/web-prod-01 cpu.ready.summation
web-prod-01  -  cpu.ready.summation  310,290,3200,3350,3100,330  ms
```

The pattern, high only in the burst, is exactly what a 30 minute or daily average smooths away. That is why the first question about any chart is its sample interval.""",
        commands="""govc metric.ls /DC-East/vm/prod/web/web-prod-01              # available counters
govc metric.sample /DC-East/vm/prod/web/web-prod-01 cpu.ready.summation mem.swapped.average
govc events /DC-East/host/prod                               # recent cluster events
esxtop -b -d 10 -n 30 > esxtop.csv                           # five minutes of host detail for analysis
esxcli system syslog config get                              # where host logs are sent""",
        failures=(
            ("Charts show no problem although users reported one", "Check the sample interval and rollup of the chart", "Collect at finer resolution and keep it long enough to cover incidents"),
            ("Adapter instance stops collecting", "Check the adapter status, credentials and certificate for that vCenter", "Update the expired password or accept the new certificate"),
            ("Alert flood after onboarding a cluster", "Sort by definition to find the noisy ones", "Tune or disable alerts nobody acts on and group by root cause"),
            ("Capacity forecast says no room although hosts look idle", "Check whether the model uses allocation or demand and the HA buffer", "Align the capacity policy with the agreed overcommit and failover rules"),
        ),
        real="""The virtualisation team reviews capacity remaining monthly and orders hardware before the forecast runs out, since procurement takes weeks. Alerts integrate with the incident tool and page only for service-affecting conditions. Guest and application monitoring (Prometheus, Datadog and similar) sits alongside, and during an incident both timelines are compared: application latency against ready time and datastore latency. Right-sizing reports feed Terraform definitions, so reclaimed resources stay reclaimed. Log forwarding to a SIEM covers who did what in vCenter.""",
        quiz=(
            ("A real-time cpu.ready value of 2000 ms for one vCPU means what?", "10 percent of the 20 second interval spent waiting", ("2 percent of the interval spent waiting", "20 percent of the interval spent waiting", "2000 percent CPU usage"), "2000 / 20000 = 0.10."),
            ("Why can long-term charts hide a problem?", "Samples are averaged into coarser intervals", ("vCenter deletes all data each hour", "Charts only show powered-off VMs", "Ready time is never recorded"), "Rollups smooth spikes."),
            ("What was vRealize Operations renamed to?", "Aria Operations", ("vCenter Converter", "NSX Manager", "Tanzu"), "Later releases use VCF Operations."),
        ),
    ),
    _P + "10-troubleshooting-cpu-ready-and-storage-la": Entry(
        explain="""Two questions explain much of "the VM is slow": is it waiting for CPU, and is it waiting for storage? Both can be high while the guest itself looks idle or busy for the wrong reason.

#### CPU scheduling

A vCPU is **running**, **ready** (wants a core and has none), waiting or co-stopped. `%RDY` in esxtop is ready time; for a VM group it is the **sum across its worlds**, so expand the VM or divide by vCPUs before judging. As a common rule of thumb, sustained ready above about 5 percent per vCPU is worth a look. `%CSTP` points to a multi-vCPU VM held back to keep vCPUs in step, and `%MLMTD` means a CPU **limit** is doing it.

#### Storage latency

esxtop splits it: **DAVG** is time at the device and beyond (HBA, fabric, array), **KAVG** is time in the VMkernel (usually queueing), and **GAVG** is what the guest sees, roughly their sum. High DAVG sends you to the storage side; high KAVG to queue depth or too much work on one device.

#### Method

Compare with a baseline, find whether one VM, one host or one datastore is affected, and correlate with time. Change one thing, then measure the same counters. Right-sizing, moving VMs, removing snapshots or fixing a path are different answers to different counters.""",
        diagram="""guest I/O -> virtual disk -> VMkernel queue -> HBA -> fabric -> array
              |<------------------- GAVG (guest sees) ------------------->|
                              |<- KAVG ->|<------------- DAVG ---------->|
CPU:  vCPU wants to run -> RUN (on core) | RDY (no core free) | CSTP (waiting for siblings)""",
        example="""An 8 vCPU VM shows `%RDY` 38. Divided over eight vCPUs that is under 5 percent each, not the disaster the number suggests. The host's disk view, however, shows one datastore device with DAVG near 40 ms for every VM on it. CPU is not the problem.

Illustrative output (not captured from a live system):

```bash
$ esxtop    # press u for the disk device view
DEVICE           CMDS/s  DAVG/cmd  KAVG/cmd  GAVG/cmd
naa.600a09803830   4200     41.80      0.05     41.85
$ esxcli storage core path list -d naa.600a09803830 | grep 'State:'
   State: active
   State: dead
```

One path is dead and all the load is on the remaining route. The fix belongs to the fabric or array team; reducing vCPUs would have changed nothing. Capture the numbers with timestamps for their ticket.""",
        commands="""esxtop                  # c = CPU (%RDY %CSTP %MLMTD), press e and the group ID to expand a VM
esxtop                  # u = device latency, v = per virtual disk, d = adapter
esxtop -b -d 5 -n 60 > esxtop.csv      # five minutes in batch mode for a ticket
esxcli storage core device stats get -d naa.600a09803830   # error counters for one device
grep -i 'performance has deteriorated' /var/log/vmkernel.log   # ESXi's own latency warning
govc vm.info -r web-prod-01            # which host, network and datastore it uses""",
        failures=(
            ("High ready time on several VMs of one host", "Compare total vCPUs with physical cores and check per-vCPU ready", "Migrate VMs away or right-size oversized ones"),
            ("High ready or waiting on one VM while the host is idle", "Look at %MLMTD and the VM's CPU limit and affinity settings", "Remove the CPU limit or manual affinity"),
            ("vmkernel logs that device performance has deteriorated", "Check DAVG on that device across hosts and the array's own latency", "Fix the failed path or array bottleneck with the storage team"),
            ("High KAVG with low DAVG", "Look at queued commands for the device", "Spread busy disks across datastores or review queue depth with the vendor"),
        ),
        real="""A shared runbook keeps the two teams from blaming each other: the virtualisation engineer captures DAVG, KAVG, ready time and the affected objects, and the storage or network team answers with their counters for the same minutes. Alerts are set on sustained latency and ready time, with baselines per cluster because an all-flash array and a capacity tier are different. Change records are checked first, since a new backup window, antivirus schedule or snapshot often explains a recurring spike. Capacity planning then fixes the cause: fewer oversized VMs and a sensible vCPU to core ratio.""",
        quiz=(
            ("An 8 vCPU VM shows 40 percent group ready time. What is the per-vCPU average?", "About 5 percent", ("About 40 percent", "About 320 percent", "About 0.5 percent"), "The group value sums the vCPUs."),
            ("High DAVG and low KAVG points where?", "The path to the array or the array itself", ("The guest filesystem cache", "CPU co-scheduling", "The vCenter database"), "DAVG is measured from the adapter outward."),
            ("Which counter shows a CPU limit holding a VM back?", "%MLMTD", ("%CSTP", "KAVG", "SWCUR"), "It is time not run because of a limit."),
        ),
    ),
}
