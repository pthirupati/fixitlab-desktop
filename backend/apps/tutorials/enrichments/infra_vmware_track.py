"""VMware track: depth beyond the four interactive lessons."""
from __future__ import annotations

from .entry import Entry

_VC = " The vc commands in the simulator stand in for vSphere Client actions; on real systems use the client, govc or PowerCLI."

ENTRIES: dict[str, Entry] = {
    "track-vmware-vm-will-not-start": Entry(
        explain="""A power-on is a chain: vCenter picks or confirms a host, checks admission (cluster failover capacity and reservations), the host locks the VM's files, allocates memory and a swap file, connects devices and starts the virtual hardware. The error message tells you which link broke, so read the whole task error, including the expandable details, before doing anything.

#### The usual causes by link

- **Host**: maintenance mode, disconnected, or not enough unreserved CPU or memory.
- **Admission control**: the cluster is protecting failover capacity.
- **Files**: another host or a backup proxy holds a lock; a disk or snapshot file is missing; the datastore is full, so the swap file cannot be created.
- **Configuration**: CPU features the host cannot supply, a device that does not exist on this host, a licence or hardware version the host does not support.
- **Guest**: the VM powers on but the OS does not boot, which is a different problem to solve from the console.

The safe response order is: read, check host, check datastore, then check the VM. Avoid removing and re-registering a VM or deleting lock files as a first step; both can turn a short outage into data loss.""",
        diagram="""Power On -> vCenter: host usable? admission control ok?
         -> host:    lock .vmx and .vmdk -> create .vswp -> connect NIC/disks/CD
         -> VM:      firmware -> boot loader -> OS -> Tools heartbeat
each arrow has its own error text; fix that link, then retry""",
        example="""After a storage outage a database VM fails with `Failed to lock the file`. The disk is not corrupt; some host still holds the lock. Ask the file which host that is.

Illustrative output (not captured from a live system):

```bash
$ vmkfstools -D /vmfs/volumes/vmfs-prod-01/db01/db01-flat.vmdk
Lock [type 10c00001 offset 54009856 v 1009, hb offset 3178496
...
gen 25, mode 1, owner 5f1a2b3c-9d8e7f60-1234-005056a1b2c3 mtime 4421
```

The last part of the owner ID matches the management adapter MAC address of `esxi-03`. That host still has a half-dead process for the VM. Migrate its other VMs, restart its management agents or reboot it in a controlled way, then power on. A lock owned by a backup proxy is released by detaching the disk from the proxy. Deleting the file or its lock would risk the database.""",
        commands="""govc vm.info db01                                   # power state and host
govc events -n 20 db01                              # the real error text and sequence
govc host.info -host esxi-01.example.com            # maintenance, memory and CPU free
govc datastore.info vmfs-prod-01                    # room for the swap file
govc vm.power -on db01                              # retry after fixing the cause
tail -n 50 /vmfs/volumes/vmfs-prod-01/db01/vmware.log   # on the host: why the VM exited
vim-cmd vmsvc/getallvms                             # is it registered on this host""",
        machine="vmware-vm-will-not-start",
        run=("vc host list", "vc vm list"),
        failures=(
            ("Failed to lock the file", "vmkfstools -D on the named file to identify the owning host", "Release the lock by stopping the owning process, host or proxy attachment"),
            ("No space left on device while creating the swap file", "Check datastore free space against the VM's unreserved memory", "Free datastore space or place the swap file elsewhere"),
            ("The operation is not allowed in the current state of the host", "Look at whether the host is in maintenance mode or disconnected", "Exit maintenance mode or power the VM on from a healthy host"),
            ("A VM shows as inaccessible or orphaned in inventory", "Confirm the datastore is mounted and the vmx file exists", "Restore datastore access, then register the VM from its vmx file"),
        ),
        real="""A powered-off production VM raises an alert from monitoring before a user calls, and the ticket records the exact task error. Operators check whether a change or a host failure preceded it, because HA, maintenance work and backup jobs explain most cases. If a host stays in maintenance after work finished, the change was not closed properly, so the runbook's last step is always to exit maintenance mode and confirm. Where the VM is gone or damaged, restore from the backup system rather than improvising on the datastore. Terraform-managed VMs should be powered on through vSphere and left to the next plan to reconcile.""" + _VC,
        quiz=(
            ("Why read the task error details first?", "They identify which step of power-on failed", ("They power the VM on automatically", "They clear any file locks", "They move the VM to another host"), "Different errors need different fixes."),
            ("What can stop power-on on a nearly full datastore?", "The swap file cannot be created", ("The VM name is too long", "vMotion is disabled", "The port group is missing"), "Swap is created at power-on for unreserved memory."),
            ("What should you avoid as a first step on a lock error?", "Deleting VM files or lock files", ("Finding the lock owner", "Reading vmware.log", "Checking the backup proxy"), "Destructive actions can lose data."),
        ),
    ),
    "track-vmware-snapshot-chain": Entry(
        explain="""Cleaning up a long chain is itself a risky operation, so plan it. Removal merges each delta into its parent. ESXi has to read the delta, write into the base and keep capturing the VM's new writes until the two converge, then stun the VM briefly to switch over. The older and larger the chain and the busier the VM, the longer this takes and the more noticeable the final stun.

#### Before you start

1. Find how big each delta is and how much datastore space is free. Merging into a thin parent can need additional space.
2. Ask whether anyone still needs the rollback point; reverting and deleting are opposite actions.
3. Confirm a recent successful backup.
4. Pick a quiet period and tell the application owner.

#### While it runs

Do not cancel, reboot the host or restart services because the progress bar seems stuck; an interrupted consolidation is much worse than a slow one. Watch datastore free space and latency. If the datastore is nearly full, first create room: move **other** VMs off with Storage vMotion, or extend the datastore.

Afterwards verify that the disk in the VM settings points at the base file again and that no orphaned delta files remain.""",
        diagram="""base <- delta1 (40 GB) <- delta2 (120 GB) <- delta3 (90 GB, still growing)
remove all: merge deltas into base while the VM runs
            -> new writes buffered -> short stun -> VM writes to base again
space check: free > expected growth + merge headroom, or make room first""",
        example="""A datastore has 6 percent free. One VM carries three month-old snapshots totalling 250 GB, and the datastore has 120 GB free. Starting the merge of a busy file server at 10:00 would risk filling it. First move two unrelated idle VMs elsewhere, freeing 400 GB, then delete the snapshots after hours.

Illustrative output (not captured from a live system):

```bash
$ govc snapshot.tree -vm file01 -D -s
[Nov 24 18:02]  before-upgrade
  [Nov 30 09:15]  before-upgrade-2
    [Dec 02 11:40]  test
$ govc vm.migrate -ds vmfs-prod-02 lab-idle-01
$ govc snapshot.remove -vm file01 '*'
```

Removing all at once is normally fine; with very tight space, removing the newest or smallest first can free room step by step. Note the finish time and check the datastore figure again.""",
        commands="""govc datastore.info vmfs-prod-01                 # free space before and after
govc snapshot.tree -vm file01 -D -s              # names, dates and sizes
govc datastore.ls -l -ds vmfs-prod-01 file01     # delta and sesparse files and their sizes
govc snapshot.remove -vm file01 '*'              # delete all and consolidate
govc vm.info file01                              # still running afterwards
esxtop                                           # v view on the host: VM disk latency during the merge""",
        machine="vmware-snapshot-chain",
        run=("vc datastore list", "vc vm show web-prod-01"),
        failures=(
            ("Snapshot removal fails for lack of space", "Compare free space with delta sizes", "Move other VMs off or extend the datastore before retrying"),
            ("Removal task appears stuck for a long time", "Check that delta file sizes and timestamps are still changing", "Wait for it to finish instead of cancelling or rebooting"),
            ("VM still shows consolidation needed afterwards", "List the VM's disk files and look for proxy attachments or locks", "Release the lock and run Consolidate from the snapshot menu"),
            ("Application drops connections at the end of consolidation", "Correlate with the stun time in vmware.log", "Schedule consolidation in a low-write window"),
        ),
        real="""Good estates rarely see long chains: a daily report lists every snapshot older than 48 hours with VM, owner and size, and an alarm fires on snapshot size. Change tickets cannot close until their snapshot is removed. Backup software is checked too, since failed jobs leave temporary snapshots behind. Before any large merge the application owner agrees a window, monitoring is put into maintenance for the expected stun, and the storage team is told because the merge adds I/O to a shared datastore that other services use.""" + _VC,
        quiz=(
            ("Why check free space before deleting snapshots?", "The merge can need extra space while it runs", ("Deletion copies the VM to a new datastore", "Snapshots are moved to the backup server", "vCenter needs room for a log archive"), "A full datastore stops VMs."),
            ("A consolidation is slow. What is the safest action?", "Let it finish while watching space and latency", ("Cancel it and reboot the host", "Delete the delta files by hand", "Power off the VM immediately"), "Interrupting can corrupt the disk chain."),
            ("Which action discards changes made since the snapshot?", "Revert", ("Delete", "Consolidate", "Clone"), "Delete keeps the current state."),
        ),
    ),
    "track-vmware-placement-and-snapshots": Entry(
        explain="""Placement is about **failure domains**. A cluster survives a host, but whatever shares that host fails together and then waits for HA to restart it. Redundant members of one service (two web nodes, two domain controllers) should never share a host; also consider datastore, rack and switch.

#### Making placement stick

Migrating a VM by hand fixes today. DRS may move it back tomorrow. A **VM-VM anti-affinity rule** records the intent. A preferential ("should") rule can be broken to keep services running; a mandatory rule cannot, so with too few hosts it can stop a restart or block maintenance. Rules need at least as many hosts as VMs being separated, plus one if you want to keep the rule during maintenance.

Note that separating a web tier from an API tier protects little if both are single instances: the service needs both, so losing either host is an outage. Separation pays off when you have two of each, one on each host.

#### Snapshot before change

A change snapshot is a quick rollback for the whole disk state. Decide whether to include memory, use quiescing for consistency, and do not rely on it for distributed databases or domain controllers, where reverting one member can cause replication problems. Use their own recovery methods.""",
        diagram="""bad:                               good:
  esxi-01: web1 web2 api1 api2       esxi-01: web1 api1
  esxi-02: (idle)                    esxi-02: web2 api2
  one failure = whole service        one failure = half capacity, still serving
  rule: anti-affinity(web1, web2), anti-affinity(api1, api2)""",
        example="""A service has `web-01`, `web-02` behind a load balancer. Both run on `esxi-01`. Move one, then add the rule so DRS keeps them apart. Before the upgrade, snapshot one node at a time, upgrade it while the other serves, verify, then continue.

Illustrative output (not captured from a live system):

```bash
$ govc vm.migrate -host esxi-02.example.com web-02
$ govc cluster.rule.create -cluster prod -name web-apart -enable -anti-affinity web-01 web-02
$ govc snapshot.create -vm web-01 pre-change-CHG2041
$ govc snapshot.tree -vm web-01
  pre-change-CHG2041
```

Set a reminder in the ticket to remove the snapshot once verification passes. If the upgrade fails, revert that node, confirm it rejoins the pool and stop the rollout; the second node was never touched, which is the point of doing one at a time.""",
        commands="""govc vm.info web-01 web-02                               # which host each uses
govc cluster.rule.ls -cluster prod                       # existing rules
govc cluster.rule.create -cluster prod -name web-apart -enable -anti-affinity web-01 web-02
govc snapshot.create -vm web-01 pre-change-CHG2041       # name it after the ticket
govc snapshot.revert -vm web-01 pre-change-CHG2041       # rollback path
govc snapshot.remove -vm web-01 pre-change-CHG2041       # after verification""",
        machine="vmware-placement-and-snapshots",
        run=("vc vm placement",),
        failures=(
            ("Redundant VMs end up together again after a few days", "Check for an anti-affinity rule and DRS migration events", "Create the anti-affinity rule instead of relying on manual placement"),
            ("Host cannot enter maintenance mode because of a rule", "Count hosts against the VMs the mandatory rule separates", "Make the rule preferential or add a host"),
            ("Reverting a domain controller or database node causes replication errors", "Read directory or database replication status", "Recover with the application's own supported restore procedure"),
            ("Change snapshot still present weeks later", "Run the snapshot age report", "Remove it and make snapshot removal a required step to close the change"),
        ),
        real="""Placement rules are part of the service definition and are created by the same Terraform or PowerCLI code that builds the VMs. Architects review failure domains up to rack and site level, and load balancer health checks prove that losing one node is tolerated. The change procedure is: verify both nodes healthy, drain one from the balancer, snapshot, change, test, return it, then repeat. Monitoring watches the pool member count during the window, and the backup system, not the snapshot, remains the answer for data loss.""" + _VC,
        quiz=(
            ("Two redundant nodes should be kept apart how?", "With a VM-VM anti-affinity rule", ("With a memory reservation", "By naming them differently", "By taking snapshots of both"), "The rule persists through DRS and HA."),
            ("Why upgrade one node at a time?", "The other keeps serving and remains an untouched fallback", ("Snapshots allow only one VM per cluster", "DRS forbids two changes in a day", "It halves the datastore usage"), "Rolling change limits blast radius."),
            ("When is reverting a snapshot a poor rollback?", "For members of a replicated database or directory", ("For a stateless web server", "For a test VM with no data", "Just after a failed package install"), "Peers have moved on and disagree with the reverted node."),
        ),
    ),
    "track-vmware-host-maintenance": Entry(
        explain="""Maintenance mode is a promise that nothing runs on the host. vCenter will not finish entering it while powered-on VMs remain. With DRS fully automated they are evacuated for you; otherwise you migrate or shut them down.

#### Checks before evacuating

- **Capacity**: the remaining hosts must carry the load, and still tolerate a failure if the window is long.
- **Mobility**: no connected local ISOs, host devices or VMs stored only on local disks; vMotion network healthy; CPU compatibility.
- **Rules**: mandatory affinity or VM-host rules may leave nowhere to go.
- **vSAN**: choose how data is handled. *Ensure accessibility* keeps objects available with reduced redundancy, *full data migration* rebuilds elsewhere first (slow, needs space), *no data migration* can make data unavailable.
- **Clusters**: check cluster health before removing a member, and do one host at a time.

#### After the work

Verify the build and drivers, that all uplinks, datastores and paths are present, and only then exit maintenance. Let DRS rebalance, and prove a test VM can move onto the host. Then move to the next host.""",
        diagram="""check capacity + rules + health
   -> enter maintenance -> vMotion every VM off (or power off the immovable ones)
   -> host: patch / firmware / hardware repair -> reboot
   -> verify NICs, datastores, paths, version
   -> exit maintenance -> DRS rebalances -> next host""",
        example="""A firmware update is due on `esxi-01`. The cluster has three hosts at 55 percent memory each. Two hosts would run at about 83 percent, acceptable for a two-hour window but not for running two hosts in maintenance at once. One VM has an ISO from local storage connected and would stall the evacuation, so disconnect it first.

Illustrative output (not captured from a live system):

```bash
$ govc device.cdrom.eject -vm build-07
$ govc host.maintenance.enter esxi-01.example.com
$ govc host.info -host esxi-01.example.com
$ esxcli system maintenanceMode get
Enabled
```

After the reboot, one host shows two storage paths instead of four. Do not exit maintenance yet: with no VMs on it this is the cheap moment to fix cabling or driver problems. Once four paths are back, exit and watch DRS place VMs on it.""",
        commands="""govc host.info -host esxi-01.example.com          # current usage and state
govc host.maintenance.enter esxi-01.example.com   # waits until evacuation completes
govc host.maintenance.exit esxi-01.example.com
esxcli system version get                         # confirm the new build
esxcli storage core path list | grep -c 'State: active'   # same count as before the work
esxcli network nic list                           # all uplinks Up at full speed
govc tasks                                        # what is still running""",
        machine="vmware-host-maintenance",
        run=("vc vm placement",),
        failures=(
            ("Entering maintenance mode stays at a low percentage", "List VMs still powered on and their migration errors", "Fix or power off each VM that cannot migrate"),
            ("A VM will not migrate because of a connected device", "Read the compatibility error for the device named", "Disconnect the local ISO or passthrough device"),
            ("Surviving hosts balloon or swap during the window", "esxtop memory view on the remaining hosts", "Power off non-essential VMs or postpone until capacity exists"),
            ("vSAN objects report reduced availability during maintenance", "Check vSAN health and resync status", "Wait for resynchronisation to finish before touching another host"),
        ),
        real="""Patching a cluster is a scheduled change with a pre-check script (health, capacity, snapshots, backup windows, rules), one host at a time and a stop condition if anything looks wrong. vSphere Lifecycle Manager performs the evacuate, remediate and return cycle for the whole cluster, while server firmware may come from the hardware vendor's plug-in. Monitoring is told about the expected host outage so it does not page, and the hardware console must be reachable in case the host does not come back. Storage and network teams are informed because link-down alerts will appear on their switches.""" + _VC,
        quiz=(
            ("What must be true before maintenance mode completes?", "No powered-on VMs remain on the host", ("All datastores are unmounted", "vCenter has been rebooted", "Snapshots exist for every VM"), "The host must be empty of running workloads."),
            ("Which vSAN option rebuilds all data elsewhere first?", "Full data migration", ("Ensure accessibility", "No data migration", "Quick boot"), "It keeps redundancy at the cost of time and space."),
            ("Why verify paths and NICs before exiting maintenance?", "Problems are cheap to fix while no VM depends on the host", ("Exiting deletes the hardware logs", "DRS cannot run until NICs are renamed", "vMotion requires a reboot afterwards"), "Once VMs return, a fix means moving them again."),
        ),
    ),
}
