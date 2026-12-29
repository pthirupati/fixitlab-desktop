"""NetApp track: NFS access, snapshot space, volume provisioning and QoS."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-netapp-nfs-outage": Entry(
        explain="""An NFS mount from ONTAP succeeds only when every layer between the client and the files agrees. Knowing the order turns "the share is down" into a short checklist.

#### The layers

1. **Network**: the client reaches a data LIF (logical interface) of the storage VM. A LIF has an address, a home port and a current port, and can migrate to a partner node.
2. **SVM**: the storage virtual machine must be running and must have NFS among its protocols, with an NFS server created and the needed version (3, 4.0, 4.1) enabled.
3. **Namespace**: the volume must be online and mounted at a junction path. A volume with no junction path exists but cannot be reached.
4. **Export policy**: rules are checked in index order and the first rule matching the client decides. A policy with no rules denies everyone. NFS clients also need access along the path, so the SVM root volume's policy must allow at least read access for traversal.
5. **Permissions**: UNIX mode bits or NTFS ACLs, depending on the volume's security style, plus name mapping when the two meet.

#### Why the error message helps

A timeout or "no route" is network or a stopped server. "Access denied by server" is export policy. A mount that works but returns "Permission denied" on a file is the permission layer, often root being squashed to the anonymous user because the rule's superuser setting does not include the client's security flavour.

In an HA pair, a failed node's LIFs and volumes are taken over by its partner; NFSv3 clients usually just pause and resume, so a short stall during takeover is normal.""",
        diagram="""client --NFS 2049--> data LIF --> SVM (running, NFS enabled)
                                   |
                                   v
                      namespace: / -> /vol_db_data (junction)
                                   |
                      export policy rules, first match wins
                                   |
                      file permissions -> data on the aggregate""",
        example="""`app02` reports `mount.nfs: access denied by server while mounting` while `app01` mounts the same path. Same server, same volume, so the SVM and network are fine and the difference is the client. `check-access` asks ONTAP what it would decide, and shows that no rule matches `app02`: the policy lists only `app01`'s address. The fix is one rule for that host, not `0.0.0.0/0`.

Illustrative output (not captured from a live system):

```bash
$ vserver export-policy rule show -vserver svm-prod -policyname pol_db
             Policy          Rule    Access   Client
Vserver      Name            Index   Protocol Match                 RO Rule
svm-prod     pol_db          1       nfs      10.20.30.11           sys
$ vserver export-policy check-access -vserver svm-prod -volume vol_db_data -client-ip 10.20.30.12 -authentication-method sys -protocol nfs3 -access-type read-write
```

The check-access result lists each volume on the path and the rule that applied; here the last line reports access denied with no matching rule. Add rule 2 for `10.20.30.12`, run check-access again, then mount from the client and write a test file. A mount alone does not prove write access.""",
        commands="""vserver show -vserver svm-prod -fields state,allowed-protocols      # running, and nfs allowed
vserver nfs show -vserver svm-prod                                 # NFS server up, which versions enabled
network interface show -vserver svm-prod                           # LIF up, address, current node and port
volume show -vserver svm-prod -fields junction-path,state,policy   # mounted in the namespace, policy name
vserver export-policy rule show -vserver svm-prod -instance        # rule order, ro, rw and superuser
vserver export-policy check-access -vserver svm-prod -volume vol_db_data -client-ip 10.20.30.12 -authentication-method sys -protocol nfs3 -access-type read
# on the client
sudo mount -t nfs -o vers=3 svm-prod.example.com:/vol_db_data /mnt""",
        failures=(
            ("mount.nfs: access denied by server while mounting", "check-access for the client address against the volume", "Add a narrow export rule for that client and confirm rule order"),
            ("mount.nfs: Connection timed out", "LIF status, routing and firewall between client and LIF, TCP 2049", "Restore the LIF or network path, then retry the mount"),
            ("mount.nfs: mounting failed, reason given by server: No such file or directory", "Junction path in volume show", "Mount the volume into the namespace at the path clients use"),
            ("Mount works but root gets Permission denied when writing", "The superuser field of the matching export rule and the file ownership", "Grant superuser to that one host or write as the owning user"),
        ),
        real="""Exports are requested by ticket naming the client addresses and the access needed, then applied by Ansible (the netapp.ontap collection) or Terraform so rules are reviewable and repeatable. Linux clients mount through /etc/fstab or autofs managed by configuration management, and Kubernetes gets volumes from NetApp Trident, which creates them and their export settings through the ONTAP API. Identity comes from AD or LDAP so that user IDs agree on every client. Active IQ Unified Manager or Harvest with Prometheus and Grafana watch LIF state, latency and capacity. Change windows matter because an export rule edit takes effect immediately for every client that matches it, and storage administrators test with check-access before and after.""",
        quiz=(
            ("Two rules match a client: the first is read-only, the second read-write. What applies?", "The first matching rule, read-only", ("The most permissive rule", "The most specific rule", "Both, giving read-write"), "Rules are evaluated in index order."),
            ("One client gets access denied while others mount the same volume. Where do you look?", "The export policy rules for that client's address", ("Whether the SVM is running", "The aggregate free space", "The snapshot policy"), "A shared layer would affect everyone."),
            ("A volume is online but has no junction path. Can NFS clients mount it?", "No, it is not part of the namespace", ("Yes, by its volume name", "Only with NFSv4", "Only as root"), "Clients reach volumes through junction paths."),
        ),
    ),
    "track-netapp-snapshot-space": Entry(
        explain="""ONTAP's filesystem (WAFL) never overwrites a block in place: changed data goes to new blocks. A snapshot simply keeps the old block map, so creating one is instant and initially costs nothing. Cost appears later, as the live data changes or is deleted and the old blocks cannot be freed.

#### Snapshot reserve

A volume can set aside a percentage for snapshot blocks (the snapshot reserve, 5 percent by default on many volumes). The reserve is subtracted from what clients see. When snapshots outgrow it, they spill into the active filesystem space, and clients see a volume filling up although their files have not grown.

#### Why deleting one snapshot may free little

A block is released only when no snapshot and no live file refers to it. Neighbouring snapshots share most blocks, so deleting one may free only what was unique to it. Deleting a range frees more than the sum of the individual figures suggests. ONTAP can tell you the reclaimable amount for a chosen set before you delete.

#### What must not be deleted

SnapMirror and SnapVault rely on common snapshots between source and destination; removing the last common one forces a full resynchronisation. FlexClone volumes pin the snapshot they were made from. Locked (SnapLock or tamper-proof) snapshots cannot be removed until they expire.

#### Prevention

Match the snapshot policy to the change rate and the recovery requirement, enable autogrow where acceptable, and use snapshot autodelete only if losing old restore points automatically is agreed. A snapshot on the same aggregate is not a backup: copy it elsewhere.""",
        diagram="""volume (100 GB)
|<--------- active filesystem --------->|<- snapshot reserve ->|
| live blocks        | spilled snapshot | snapshot blocks      |

block freed only when:  live file AND every snapshot no longer reference it""",
        example="""`vol_web_data` is 93 percent full after a log clean-up removed 30 GB of files that freed almost nothing. The snapshot listing shows three dailies holding the deleted blocks. Before deleting, check none is a SnapMirror base (they are not: names follow the local `daily` schedule), then ask ONTAP how much the two oldest would free together. It reports enough to reach about 60 percent, so delete those two and keep the newest.

Illustrative output (not captured from a live system):

```bash
$ volume show -vserver svm-prod -volume vol_web_data -fields size,percent-used,percent-snapshot-space
vserver  volume       size  percent-snapshot-space percent-used
svm-prod vol_web_data 100GB 5%                     93%
$ volume snapshot show -vserver svm-prod -volume vol_web_data -fields size,create-time
$ volume snapshot compute-reclaimable -vserver svm-prod -volume vol_web_data -snapshots daily.old1,daily.old2
A total of 34.20GB of blocks will be freed.
```

`compute-reclaimable` needs advanced privilege (`set -privilege advanced`). Then lengthen neither retention nor size blindly: if the weekly log rotation causes the churn, moving logs to their own volume with a short snapshot policy removes the cause.""",
        commands="""volume show-space -vserver svm-prod -volume vol_web_data       # user data, snapshot reserve and spill
volume snapshot show -vserver svm-prod -volume vol_web_data    # names, sizes and age
volume snapshot policy show                                    # schedules and how many copies each keeps
volume snapshot show -fields owners                            # snapshots held by SnapMirror or clones
snapmirror show -destination-path '*'                          # relationships that depend on snapshots
volume modify -vserver svm-prod -volume vol_web_data -percent-snapshot-space 10   # adjust reserve deliberately
volume autosize -vserver svm-prod -volume vol_web_data -mode grow -maximum-size 150GB""",
        failures=(
            ("No space left on device on the client while df shows snapshots over reserve", "volume show-space for snapshot spill", "Delete agreed old snapshots or grow the volume"),
            ("Snapshot cannot be deleted because it is busy or has owners", "Owners field of volume snapshot show; clones and SnapMirror state", "Split or remove the clone, or let the mirror release it"),
            ("SnapMirror update fails for lack of a common snapshot", "Snapshot lists on source and destination", "Resynchronise from the latest common copy or re-baseline the relationship"),
            ("Deleted files are needed but the live volume no longer has them", "Look in the .snapshot directory or list snapshots by date", "Restore the single file from a snapshot with volume snapshot restore-file"),
        ),
        real="""Snapshot policy is a product decision: the application owner states how far back and how often, and storage turns that into schedules plus SnapMirror or SnapVault copies to a second cluster, often alongside a backup product such as Commvault driving array snapshots. Capacity alerts come from Unified Manager or Harvest and Prometheus at a warning level well before full, because a full volume stops databases. Terraform or Ansible sets the policy at volume creation so no volume inherits an unsuitable default. Ransomware protection relies on snapshots that attackers cannot delete, which is why tamper-proof snapshot locking and multi-admin verification matter, and why snapshot deletion on production volumes should be a two-person action.""",
        quiz=(
            ("Why is a new ONTAP snapshot almost free?", "It keeps references to existing blocks instead of copying them", ("It is compressed to nothing", "It is written to the NVRAM only", "It stores file names without data"), "Space is used only as data changes."),
            ("Deleting one daily snapshot freed very little. Why?", "Most of its blocks are shared with neighbouring snapshots", ("Deletion waits for a weekly job", "The reserve absorbs freed space", "Snapshots cannot free space"), "Only unreferenced blocks are released."),
            ("Which snapshot is dangerous to delete by hand?", "The last common one of a SnapMirror relationship", ("The newest daily of a test volume", "Any snapshot older than a week", "One with zero size"), "Losing it forces a new baseline."),
        ),
    ),
    "track-netapp-provision-nfs-volume": Entry(
        explain="""Provisioning is a set of decisions that are cheap now and awkward to change later.

#### The decisions

- **Aggregate (local tier)**: which physical pool and node serve the volume. Check free capacity and that the node is not already busy.
- **Size and guarantee**: with `-space-guarantee none` the volume is thin: it consumes aggregate space only as data is written. That is efficient and requires aggregate monitoring, because over-commitment can fill the pool and affect every volume on it.
- **Junction path**: where it appears in the SVM namespace and therefore what clients mount.
- **Security style**: `unix` for NFS-only data; `ntfs` for SMB-led shares. Mixed invites confusion about who sets permissions.
- **Export policy**: create a dedicated one per application. Editing a shared policy changes access for every volume using it.
- **Snapshot policy and reserve**: from the recovery requirement, not the default.
- **Growth**: autosize with a sensible maximum, and a QoS policy if the workload could starve others.

#### Tight exports

A rule names who (client match: one address, a subnet, a netgroup or a host name), with which protocol, and three access fields: read-only, read-write and superuser. `-rorule sys -rwrule sys -superuser none` lets listed hosts read and write as ordinary users while their root is mapped to the anonymous user. `never` in the write field gives a read-only export.

Finish with verification from a client, documentation of the owner, and protection: a volume that is not replicated or backed up is not finished.""",
        diagram="""request: owner, size, clients, recovery need
   |
   v
export policy -> rule(s) -> volume (aggregate, size, thin) -> junction /name
   |                              |
   |                              +-> snapshot policy -> SnapMirror/backup
   v
client: mount, write test file, remove it""",
        example="""The analytics team asks for 100 GB, written by one ETL server and read by two report servers. Three rules in one new policy express that exactly: the ETL host gets `rwrule sys`, the report hosts `rwrule never`. Nobody gets superuser. The volume is thin on `aggr2`, which has space, with seven daily snapshots.

Illustrative output (not captured from a live system):

```bash
$ vserver export-policy create -vserver svm-prod -policyname analytics
$ vserver export-policy rule create -vserver svm-prod -policyname analytics -clientmatch 10.30.1.10 -protocol nfs -rorule sys -rwrule sys -superuser none
$ vserver export-policy rule create -vserver svm-prod -policyname analytics -clientmatch 10.30.1.20,10.30.1.21 -protocol nfs -rorule sys -rwrule never -superuser none
$ volume create -vserver svm-prod -volume vol_analytics -aggregate aggr2 -size 100GB -junction-path /vol_analytics -policy analytics -security-style unix -space-guarantee none
[Job 214] Job succeeded: Successful
```

A newly created volume's root is owned by root, and root is squashed here, so set ownership for the ETL user (`volume modify -user -group`) or writes fail although the export is correct.""",
        commands="""storage aggregate show -fields availsize,percent-used     # where there is room
vserver export-policy show -vserver svm-prod              # existing policies, avoid reusing another team's
volume show -vserver svm-prod -volume vol_analytics -instance    # guarantee, policy, junction, security style
volume modify -vserver svm-prod -volume vol_analytics -user 1500 -group 1500   # ownership for the writer
volume autosize -vserver svm-prod -volume vol_analytics -mode grow -maximum-size 200GB
volume snapshot create -vserver svm-prod -volume vol_analytics -snapshot initial
volume show -vserver svm-prod -volume vol_analytics -fields junction-path""",
        failures=(
            ("volume create fails for insufficient space on the aggregate", "storage aggregate show for available size and guarantee type", "Pick another aggregate or create the volume thin with monitoring"),
            ("Export works for reading but the application cannot create files", "Ownership and mode of the volume root and the rwrule of the matching rule", "Set the volume owner to the application user"),
            ("Another application suddenly loses access after your change", "Which volumes use the export policy you edited", "Give the new volume its own policy and restore the shared one"),
            ("Aggregate full although every volume looks half empty", "Sum of provisioned sizes against aggregate capacity", "Move volumes or add capacity, and alert on aggregate use"),
        ),
        real="""In a mature shop nobody types these commands for routine requests. A service catalogue ticket feeds a pipeline that runs Terraform (the NetApp ONTAP provider) or Ansible, so every volume has the same naming, export pattern, snapshot policy and owner tag, and a pull request is the approval record. Kubernetes users never see ONTAP at all: Trident provisions a volume from a StorageClass when a PersistentVolumeClaim appears. The new volume is added to SnapMirror or the backup product in the same change, and to Harvest or Unified Manager dashboards automatically. Capacity reviews look at committed against physical space per aggregate every month, since thin provisioning moves the risk from the volume to the pool.""",
        quiz=(
            ("What does -superuser none do for a client's root user?", "Maps it to the anonymous user", ("Blocks the whole client", "Grants read-only access to root", "Removes the need for authentication"), "This is commonly called root squash."),
            ("Why give each application its own export policy?", "A rule change then affects only that application", ("ONTAP allows one volume per policy", "It makes the volume faster", "Snapshots require it"), "Shared policies couple unrelated teams."),
            ("What is the main risk of thin provisioning?", "The aggregate can fill while volumes appear to have free space", ("Data is stored without parity", "Snapshots are disabled", "Clients see a smaller volume"), "Watch physical capacity, not only volume use."),
        ),
    ),
    "track-netapp-qos-ceiling": Entry(
        explain="""Volumes on the same node share CPU, cache and disks. One greedy workload raises queue times for everyone, and the victim's latency climbs even though nothing about the victim changed. Quality of service limits or guarantees throughput per workload.

#### The controls

A **policy group** holds a ceiling in IOPS or bytes per second, assigned to a volume, SVM, LUN or file. A shared policy group limit applies to all its members combined; non-shared policy groups apply the limit to each member separately. **Adaptive** policy groups scale the allowance with the size of the volume, which suits fleets of similar volumes. **Floors** (minimum throughput) protect an important workload, mainly on all-flash systems.

#### Finding the real culprit

Latency is made of parts: network, frontend, data processing, disk, and QoS delay. `qos statistics latency` breaks it down. High disk time points at saturated media; high QoS delay on the victim means its own limit is throttling it. The busiest volume by IOPS is the usual suspect, but a smaller workload issuing very large blocks can consume more throughput, so look at both figures and block size.

#### Choosing a number

Start from what the batch job needs to finish inside its window: data size divided by available hours, plus margin. A ceiling that is too low turns a performance incident into a missed batch. Apply, measure the victim, and adjust. A ceiling does not add capacity; if total demand exceeds what the node can do, move a volume or add hardware.""",
        diagram="""vol_batch ----[pol_batch: max 10000 IOPS]----.
                                            >--> node CPU/cache --> aggregate disks
vol_db_data ---------------------------------'
latency = network + frontend + data + disk + QoS delay""",
        example="""At 01:00 database commits slow from about 1 ms to 9 ms. `vol_batch` shows 45,000 IOPS and `vol_db_data` 6,000. The database did not get busier; its neighbour did. The batch reads 1.2 TB and has a four-hour window. With 32 KB operations, 10,000 IOPS is roughly 320 MB/s, so 1.2 TB takes about an hour: comfortably inside the window, which makes 10,000 a safe ceiling to try.

Illustrative output (not captured from a live system):

```bash
$ qos statistics volume performance show -iterations 1
Workload            ID     IOPS       Throughput    Latency
--------------- ------ -------- ---------------- ----------
-total-              -    51000     1420.00MB/s     3.10ms
vol_batch        12001    45000     1320.00MB/s     2.70ms
vol_db_data      12002     6000      100.00MB/s     9.20ms
```

After assigning the policy, check two things: the database latency returns to its baseline, and the batch job still completes. Write down the measured values so the next person knows why the limit exists.""",
        commands="""qos statistics volume performance show -iterations 5       # IOPS, throughput and latency per workload
qos statistics volume latency show -iterations 5           # which layer the delay is in
statistics show-periodic -iterations 5                     # node CPU and disk busy while it happens
qos policy-group show                                      # existing ceilings and members
qos policy-group modify -policy-group pol_batch -max-throughput 15000iops   # adjust after measuring
volume show -vserver svm-prod -fields qos-policy-group     # which volumes are limited
volume modify -vserver svm-prod -volume vol_batch -qos-policy-group none    # roll back""",
        failures=(
            ("Policy group created but latency unchanged", "volume show for the qos-policy-group field", "Assign the policy group to the noisy volume"),
            ("Batch job misses its window after the ceiling", "Required throughput against the limit and block size", "Raise the ceiling to what the window needs or move the job"),
            ("Database still slow with the neighbour capped", "Latency breakdown for disk and node utilisation", "Move a volume to another node or aggregate with headroom"),
            ("Limiting one policy group slows several unrelated volumes", "Members of a shared policy group", "Use separate or non-shared policy groups per workload"),
        ),
        real="""Performance history lives in Unified Manager or Harvest with Grafana, so an incident starts by comparing tonight with last week rather than guessing. The database team correlates with their own wait events (Oracle log file sync, PostgreSQL write latency) to confirm storage is the cause. QoS settings are defined as code with Ansible and reviewed like firewall rules, with an owner and a reason. Batch schedules in cron, Control-M or Airflow are part of the evidence, and often the cheapest fix is to move the job. Hypervisors add their own layer (VMware Storage I/O Control) and Kubernetes can attach QoS through Trident storage classes, so agree which layer enforces limits to avoid two hidden ceilings.""",
        quiz=(
            ("Where should the ceiling go when a batch volume slows a database?", "On the batch volume", ("On the database volume", "On the SVM root volume", "On the network interface"), "Limit the cause so the victim benefits."),
            ("Two volumes share one shared policy group of 10000 IOPS. How much can they use together?", "10000 IOPS in total", ("10000 IOPS each", "20000 IOPS each", "Unlimited when one is idle"), "A shared limit is divided among members."),
            ("Victim latency is mostly disk time and the neighbour is already capped. What next?", "Move load or add disk capability", ("Lower the victim's ceiling", "Delete snapshots on the root volume", "Add more export rules"), "QoS cannot create performance."),
        ),
    ),
}
