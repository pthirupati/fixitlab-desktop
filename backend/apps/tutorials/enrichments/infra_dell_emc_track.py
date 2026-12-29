"""Dell EMC PowerMax track: storage groups, masking views, front-end ports and SnapVX copies."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-dellemc-storage-groups": Entry(
        explain="""PowerMax presents thin volumes drawn from a shared Storage Resource Pool. You rarely manage volumes one by one: the **storage group** is the unit for presentation, performance targets, snapshots and replication.

#### What a storage group carries

- **Members**: the thin devices an application uses (data, redo, archive).
- **Service level**: a performance objective such as Diamond, Gold or Optimized. The array places and prioritises data to meet it; Optimized means no explicit target.
- **Parent and child groups**: a parent can contain child groups, so database data and logs can have separate service levels and snapshots while a single masking view presents them all.

#### Capacity arithmetic

Volumes are thin. The sum of their advertised sizes can exceed physical capacity (subscription). The array fills as hosts write, and data reduction changes the ratio again. So watch effective used capacity of the pool, not the list of volume sizes.

#### Design choices

Group by application and lifecycle, not by host: what you snapshot and replicate together must be in one group, because consistency is taken across the group. Name groups predictably (application, environment, role). A volume should belong to exactly the groups it needs; adding it to a group that is already in a masking view makes it visible to those hosts immediately, which is both the convenience and the danger.

The same actions exist in Unisphere, in the Solutions Enabler command line (`symsg`, `symdev`) and in the REST API, which is what Ansible and Terraform modules drive.""",
        diagram="""Storage Resource Pool (physical capacity)
        |  thin allocation on write
   thin volumes
        |
  parent SG: SG_app01
     |-- child SG_app01_data  (Diamond)
     '-- child SG_app01_log   (Platinum)
        |
   masking view -> host group + port group""",
        example="""A team asks for a development database: 100 GB data and 50 GB logs, no strict latency requirement. Create a parent group with two children so logs can later be snapshotted or tuned separately, choose Gold rather than Diamond because it is development, and create the volumes in the children. Nothing is visible to any host until a masking view exists, so this step is safe to do in advance.

Illustrative output (not captured from a live system):

```bash
$ symsg -sid 001 create SG_dev_data -srp SRP_1 -slo Gold
$ symdev -sid 001 create -tdev -cap 100 -captype gb -sg SG_dev_data -N 1
$ symsg -sid 001 show SG_dev_data
Name: SG_dev_data
  Devices (1):
```

Before creating, check the pool's effective used capacity and subscription. At 45 percent used, 150 GB is noise; at 88 percent the right answer is a capacity conversation first, because a full pool affects every application on the array, not just the newcomer. Record the owner and environment in the ticket so the group can be reclaimed when the project ends.""",
        commands="""symcfg list                                   # arrays this management host can see
symcfg -sid 001 list -srp                     # pool capacity, used and subscribed
symsg -sid 001 list                           # storage groups and whether they are masked
symsg -sid 001 show SG_db_prod                # member devices of one group
symsg -sid 001 set -sg SG_dev_data -slo Silver      # change the service level without moving data by hand
symaccess -sid 001 list view                  # which groups are presented to whom""",
        failures=(
            ("New volume appears on production hosts unexpectedly", "Whether the storage group is already part of a masking view", "Remove it from the group and add it to the correct unmasked group"),
            ("Application misses latency targets", "Service level of the group and array performance data", "Set a suitable service level for the group holding the hot data"),
            ("Pool capacity alert although volumes look reasonable", "Effective used and subscribed capacity of the resource pool", "Reclaim unused volumes and snapshots or add capacity"),
            ("Database copy from snapshots will not open consistently", "Whether data and log volumes were in the snapshotted group", "Put all dependent volumes under one parent group and snapshot that"),
        ),
        real="""Storage requests arrive as tickets with size, growth, performance need and host names. Routine ones are automated through Ansible's Dell PowerMax collection or the Terraform provider against the Unisphere REST API, so naming and service levels stay consistent. The same request triggers fabric zoning, the masking view, host multipath configuration by Ansible, filesystem or ASM setup, backup registration and monitoring. CloudIQ or Unisphere alerts feed the monitoring system for pool capacity and response time. Reclaim is the neglected half: quarterly reviews look for groups with no masking view or no recent I/O, and deletion goes through change control with a snapshot kept for a grace period, because deleted devices cannot be brought back.""",
        quiz=(
            ("Why group data and log volumes under one parent storage group?", "Snapshots of the parent are consistent across all of them", ("It doubles their performance", "It removes the need for zoning", "It makes them thick provisioned"), "Consistency is taken across the group."),
            ("What does thin provisioning mean for capacity planning?", "Physical use grows with writes, so watch the pool", ("Each volume reserves its full size at once", "Volumes cannot be larger than the pool", "Snapshots become free forever"), "Subscription can exceed physical capacity."),
            ("When do volumes in a storage group become visible to a host?", "When a masking view includes the group", ("As soon as they are created", "After the first snapshot", "When the service level is set"), "Masking is the presentation step."),
        ),
    ),
    "track-dellemc-masking-view": Entry(
        explain="""Access to a PowerMax volume requires two independent permissions. The **fabric** must let the host adapter talk to the array port (FC zoning, or routing and CHAP for iSCSI). The **array** must let that initiator see that volume (masking). Either one alone gives nothing.

#### The three parts of a view

- **Initiator group** (host): the WWPNs or IQNs of one server, or a host group of cluster nodes that must share the same disks.
- **Port group**: the front-end ports used, chosen on two different directors so one can fail.
- **Storage group**: the volumes.

The view joins them and assigns LUN addresses.

#### Making the host see it

The operating system does not notice on its own reliably, so rescan the SCSI bus, then check multipathing. With two adapters zoned to two array ports each you should see several paths to one device with the same WWN. Use the multipath device (for example `/dev/mapper/mpathX` or a PowerPath pseudo device), never one of the underlying `sdX` paths.

#### Safety

Presenting one non-cluster-aware filesystem to two hosts corrupts it, because each caches metadata as if it were the only writer. Verify WWPNs from the host itself, not from an old spreadsheet: a swapped adapter changes them. Boot-from-SAN LUNs and cluster quorum disks deserve their own care, and removing a view cuts access instantly, so unmount first.""",
        diagram="""host HBA (WWPN) --zone--> FC switch --zone--> array port FA-1D
                                                   |
   masking view:  initiator group  +  port group  +  storage group
                                                   |
                         LUN -> host rescan -> multipath device""",
        example="""`db01` sees no LUN. The fabric shows both WWPNs logged in to the array ports, so zoning is done. `symaccess list view` has no entry containing db01: masking is the missing half. Create the initiator group from WWPNs read on the host, reuse the database port group, and create the view.

Illustrative output (not captured from a live system):

```bash
$ cat /sys/class/fc_host/host*/port_name
0x10000090fa000001
0x10000090fa000002
$ symaccess -sid 001 create -name db01_ig -type initiator -wwn 10000090fa000001
$ symaccess -sid 001 -name db01_ig -type initiator add -wwn 10000090fa000002
$ symaccess -sid 001 create view -name MV_db01 -sg SG_db_prod -pg PG_db -ig db01_ig
$ sudo rescan-scsi-bus.sh
$ sudo multipath -ll
mpatha (360000970000197900001533030300041) dm-2 EMC,SYMMETRIX
size=500G features='1 queue_if_no_path' hwhandler='0' wp=rw
```

Below that header there should be one path line per adapter and port combination, all `active ready`. One path where four are expected means a zone or port is missing, even though the disk works.""",
        commands="""symaccess -sid 001 list logins                   # which WWPNs have logged in to which ports
symaccess -sid 001 list view -name MV_db01 -detail  # group, ports, initiators and LUN addresses
cat /sys/class/fc_host/host*/port_name           # host WWPNs, the source of truth
cat /sys/class/fc_host/host*/port_state          # Online when the link is up
sudo rescan-scsi-bus.sh                          # from sg3_utils, discover new LUNs
sudo multipath -ll                               # path count and state per device""",
        failures=(
            ("Host login not listed on the array", "symaccess list logins and the switch name server", "Fix FC zoning or the cable before touching masking"),
            ("Login present but no disk after rescan", "Whether the view contains that initiator group and storage group", "Create or correct the masking view and rescan"),
            ("Only one path to the device", "Zones per adapter and ports in the port group", "Add the missing zone or port so two independent paths exist"),
            ("Filesystem corruption after adding a second server to a view", "Which hosts see the volume and whether a cluster filesystem is used", "Remove the second host and restore from a consistent copy"),
        ),
        real="""A new database server touches four teams: server builds it, network or SAN zones it, storage masks it, and the DBA lays out ASM or filesystems. Automation joins these: Ansible reads the WWPNs, Terraform or Ansible creates the zone on the Brocade or Cisco MDS switches and the masking view through the array API, then configures multipath and udev rules. The change record lists WWPNs, ports and volumes, and a second person reviews anything that shares a volume with another host. Monitoring watches path state on the host and port state on array and switch. Decommissioning reverses the order: unmount, remove multipath devices, delete the view, then the zones, so no stale paths linger.""",
        quiz=(
            ("Which two things must both allow access before a host sees a LUN?", "Fabric zoning and array masking", ("DNS records and export policies", "Snapshot policy and service level", "RAID level and host filesystem"), "One without the other presents nothing."),
            ("Which device should the database use on a multipathed host?", "The multipath device", ("The first sd path", "The fastest sd path", "The switch port name"), "A single path device fails with its path."),
            ("Why read WWPNs from the server rather than an old record?", "Adapter replacement changes them", ("They change at each reboot", "The array renames them daily", "Zoning generates new ones"), "Mask the hardware that is actually there."),
        ),
    ),
    "track-dellemc-ports-offline": Entry(
        explain="""Hosts reach the array through front-end director ports. Each port is a shared resource: many hosts log in to it, so one port going down affects all of them, and two going down takes out every host whose port group contains only those two.

#### What redundancy requires

Two host adapters, two fabrics that share no switch, and array ports on at least two different directors. Draw each path end to end; if any single box or cable appears in all of them, there is a single point of failure.

#### Why ports go offline

A deliberate maintenance action not reversed, a director fault or replacement, a failed optic or cable, a disabled switch port, or a zoning change. The array port state and the switch port state together say which side to look at.

#### What the host does meanwhile

Multipath software marks paths failed and uses the rest. With none left, behaviour depends on settings: `queue_if_no_path` holds I/O until a path returns, so processes hang in uninterruptible sleep; without it, I/O errors reach the filesystem, which may remount read-only and the database may crash. After paths return, check the application: a filesystem that went read-only stays that way until remounted.

#### Recovery order

Restore the port, confirm the link and login at the switch, rescan or wait for path checkers to reinstate, count paths, then check the application. Finally find out why both failed together, because independent failures of two redundant ports are rare and a shared cause is likely.""",
        diagram="""db01 HBA0 --> fabric A switch --> FA-1D:5 --.
                                            >-- port group PG_db --> LUNs
db01 HBA1 --> fabric B switch --> FA-2D:5 --'
both array ports offline = 0 paths, even with healthy hosts and switches""",
        example="""At 14:05 the database on `db01` stops responding. `multipath -ll` shows every path failed, on both fabrics at once. Two fabrics failing together rarely means the fabrics; it means something common to both: the array ports, or the host. The array shows FA-1D:5 and FA-2D:5 offline, and the change log shows a port maintenance task at 14:00 that listed both directors in one step. Bring them online, one then the other, watching logins return.

Illustrative output (not captured from a live system):

```bash
$ sudo multipath -ll | grep -c 'failed faulty'
4
$ symcfg -sid 001 -fa 1D -p 5 online
$ symcfg -sid 001 -fa 2D -p 5 online
$ sudo multipath -ll | grep -c 'active ready'
4
$ journalctl -k | grep -ci 'read-only'
0
```

The zero matters: no filesystem remounted read-only, so the database can resume. The follow-up is procedural: maintenance on redundant components must be split into separate steps with a path check between them.""",
        commands="""symcfg -sid 001 list -fa all -port                 # status of each front-end director port
symaccess -sid 001 list logins -dirport 1D:5       # which hosts are logged in to one port
symaccess -sid 001 show PG_db -type port           # ports in the group serving the database
sudo multipath -ll                                 # path states on the host
cat /sys/class/fc_host/host*/port_state            # host adapter link
dmesg -T | egrep -i 'multipath|rport|I/O error'    # when paths dropped and returned
# on a Brocade switch
switchshow""",
        failures=(
            ("All paths down on every host of the port group", "Array port status and recent change records", "Bring the array ports online and confirm logins"),
            ("Array port online but shows no logins", "Switch port state, optics and zoning", "Re-enable or repair the switch side of the link"),
            ("Paths restored but the application still errors", "Kernel log for a read-only remount and database alert log", "Remount the filesystem or restart the database after a consistency check"),
            ("Processes hang in D state during a path outage", "multipath features for queue_if_no_path", "Restore a path, and set a queueing policy the application team has agreed"),
        ),
        real="""Path loss should page at the first failed path, while the service still works. Host agents (node_exporter textfile scripts or a vendor tool) report multipath state to Prometheus; switches send SNMP traps; Unisphere raises port alerts. SAN maintenance follows one-fabric-at-a-time rules: confirm every host has healthy paths on the other side before disabling anything, a check worth automating with Ansible across the estate and attaching to the change. Cluster software (Oracle Grid Infrastructure, Pacemaker, VMware HA) may evict or restart nodes when storage disappears, so an array event can look like a server crash. Post-incident, add the two-director check to the port group design review.""",
        quiz=(
            ("Paths fail on both fabrics at the same second. What is the likeliest area?", "Something common to both, such as the array ports or the host", ("A coincidence of two cable faults", "The DNS server", "One switch in fabric A"), "Independent paths fail independently unless something is shared."),
            ("What does queue_if_no_path do when every path is lost?", "Holds I/O until a path returns", ("Fails I/O immediately", "Redirects I/O to local disk", "Removes the device"), "Applications appear hung rather than erroring."),
            ("When should the first alert fire?", "At the first lost path", ("When the last path is lost", "After the database restarts", "Only during business hours"), "That is when there is still time to act."),
        ),
    ),
    "track-dellemc-snapvx-test-copy": Entry(
        explain="""SnapVX takes space-efficient point-in-time snapshots of a storage group. Snapshots are **targetless**: creating one needs no second set of volumes. Changed data is written elsewhere and the snapshot keeps pointing at the original tracks.

#### Using a copy without risking the source

You never mount a snapshot directly. You **link** it to a target storage group of equal or larger volumes, and mask that group to the test host. Writes by the test host go to the target; the snapshot and production stay unchanged. A linked target can be relinked to a newer snapshot to refresh the test data.

- **Link without copy** (default): the target shares tracks with the snapshot; unlinking makes its contents unusable.
- **Link with copy**: tracks are copied so the target becomes a full independent volume once the copy completes, at the price of capacity and copy time.

Each new snapshot with the same name creates another **generation**, 0 being the newest. A time to live can expire them automatically, and secure snapshots cannot be removed before expiry.

#### Consistency and data handling

A snapshot of a group is consistent across its volumes, so the copy looks like a server that lost power: a database recovers from it, provided all its files are in the group. For an application-consistent copy, quiesce or use the database's backup mode as the vendor advises. Production data in test is still production data: mask or scrub personal information before people get access, and give the copy an end date.""",
        diagram="""SG_db_prod ----establish----> snapshot pre_upgrade (gen 0)
     |                                 |
 production host                     link
                                       v
                                 SG_db_test ---> masking view ---> test host
writes on test stay in SG_db_test; production is untouched""",
        example="""The DBA wants to rehearse a schema upgrade on real data. Production is 500 GB, the test window is three days. A no-copy link costs only what the test changes, so it fits. Create the snapshot with a time to live, build matching target volumes, link, mask to `dbtest01`, and after linking run the database recovery there. Then run the data masking job before the developers connect.

Illustrative output (not captured from a live system):

```bash
$ symsnapvx -sid 001 -sg SG_db_prod establish -name pre_upgrade -ttl -delta 3
$ symsnapvx -sid 001 -sg SG_db_prod -lnsg SG_db_test -snapshot_name pre_upgrade -generation 0 link
$ symsnapvx -sid 001 -sg SG_db_prod list -linked -detail
$ symsnapvx -sid 001 -sg SG_db_prod -lnsg SG_db_test -snapshot_name pre_upgrade -generation 0 unlink
```

Two checks before linking: the target volumes are at least as large as the source volumes, and `SG_db_test` is not masked to any production host. Linking overwrites whatever is on the target, so a wrong target group destroys that group's data. After the rehearsal, unmount on the test host first, then unlink, and let the snapshot expire.""",
        commands="""symsnapvx -sid 001 -sg SG_db_prod list -detail           # generations, age and expiry
symsnapvx -sid 001 -sg SG_db_prod list -linked -detail   # which targets depend on which snapshot
symsg -sid 001 show SG_db_test                           # target device count and sizes
symaccess -sid 001 list view -detail                     # confirm the target is masked only to test
symsnapvx -sid 001 -sg SG_db_prod -lnsg SG_db_test -snapshot_name pre_upgrade -generation 0 relink   # refresh the test copy
symcfg -sid 001 list -srp                                # capacity while snapshots accumulate""",
        failures=(
            ("Link fails because the target is too small", "Device sizes and count in source and target groups", "Create target volumes at least as large as each source volume"),
            ("Database on the test copy will not recover", "Whether all data and log volumes were in the snapshot", "Snapshot the parent group containing every database volume"),
            ("Test host overwrote data it should not have reached", "Masking views and filesystem mounts on the test host", "Mask only the linked target group to test and never production volumes"),
            ("Pool fills up over several weeks", "Old generations without expiry and long-lived links", "Set a time to live and terminate snapshots nobody uses"),
        ),
        real="""Refreshing test from production is usually a scheduled pipeline: Ansible or a Jenkins job stops the test database, relinks to last night's snapshot, rescans, mounts, renames the instance, runs masking scripts and only then reopens access. Nothing is granted to developers before masking succeeds. Snapshots also serve as a fast rollback before upgrades, but they live on the same array, so SRDF replication and a backup product such as Commvault or PowerProtect Data Manager still carry disaster recovery. Secure snapshots are part of ransomware protection. Capacity of the resource pool is monitored because busy sources with old snapshots grow steadily.""",
        quiz=(
            ("How does a test host use a SnapVX snapshot?", "Through a target storage group the snapshot is linked to", ("By mounting the snapshot name directly", "By masking the production group to it", "By copying files over NFS"), "Snapshots are targetless until linked."),
            ("Where do the test host's writes go?", "To the linked target, leaving source and snapshot unchanged", ("Into the production volumes", "Into the snapshot itself", "They are discarded at once"), "That is what makes rehearsal safe."),
            ("A consistent snapshot of a running database resembles what?", "A server that lost power, needing crash recovery", ("A cleanly shut down database", "An exported logical dump", "An empty database with the schema"), "Recovery replays the logs."),
        ),
    ),
}
