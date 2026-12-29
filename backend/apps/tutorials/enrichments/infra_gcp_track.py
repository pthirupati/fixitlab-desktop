"""Google Cloud track lessons: depth beyond the walkthrough."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-gcp-disks-and-snapshots": Entry(
        explain="""The lab creates a disk and a snapshot. A created disk is still unusable until the guest sees it, and a single manual snapshot is not a backup plan.

#### From cloud disk to mounted filesystem
Creating a disk allocates a block device; `attach-disk` connects it to a VM in the same zone; inside the guest you format it once and mount it. The stable path is `/dev/disk/by-id/google-DEVICENAME`, while `/dev/sdb` can change. A disk can be grown online, followed by growing the partition or filesystem; it cannot be shrunk.

#### Choosing the type
`pd-standard`, `pd-balanced`, `pd-ssd` and Hyperdisk differ in IOPS and throughput. For Persistent Disk, performance grows with size up to limits set by the VM, so a very small disk can be slow. A **regional** disk replicates synchronously across two zones.

#### Snapshots
Snapshots are incremental and stored independently of the disk, so they survive its deletion and can create disks in other zones or regions. Deleting an old snapshot is safe: blocks still needed by later ones are kept. A **snapshot schedule** (resource policy) provides frequency and retention. For consistency, flush and freeze the filesystem or stop the writer before taking one.""",
        diagram="""disk data-1 (zone us-central1-a) --attach--> VM web01 --> mkfs once --> mount /mnt/data
   |
   +-- schedule daily 02:00, keep 14 --> snapshots (incremental)
                                             --> new disk in any zone""",
        example="""**Putting `data-1` to work.** Attach it with a device name you will recognise, format only if it is empty, and mount by UUID.

Illustrative output (not captured from a live system):

```bash
$ sudo blkid /dev/disk/by-id/google-data1        # prints nothing: no filesystem yet
$ sudo mkfs.ext4 -m 0 /dev/disk/by-id/google-data1
$ sudo mkdir -p /mnt/data && sudo mount -o discard,defaults /dev/disk/by-id/google-data1 /mnt/data
$ df -h /mnt/data
Filesystem      Size  Used Avail Use% Mounted on
/dev/sdb        9.8G   24K  9.8G   1% /mnt/data
```

Always run `blkid` first: `mkfs` on a disk restored from a snapshot would destroy the data you wanted. Add an `/etc/fstab` entry using the UUID with `nofail`, so a detached disk does not stop the boot. Then attach a daily snapshot schedule, because the manual snapshot from the lab will be out of date tomorrow.""",
        commands="""gcloud compute instances attach-disk web01 --disk=data-1 --device-name=data1 --zone=us-central1-a
gcloud compute resource-policies create snapshot-schedule daily-14 --region=us-central1 --daily-schedule --start-time=02:00 --max-retention-days=14
gcloud compute disks add-resource-policies data-1 --resource-policies=daily-14 --zone=us-central1-a
gcloud compute disks resize data-1 --size=50GB --zone=us-central1-a   # then: sudo resize2fs /dev/sdb
gcloud compute snapshots list --filter="sourceDisk~data-1" --sort-by=creationTimestamp
lsblk -f   # inside the VM: filesystems, UUIDs and mount points""",
        machine="gcp-disks-and-snapshots",
        run=("gcloud compute instances list", "gcloud compute disks list"),
        failures=(
            ("Attach fails because disk and instance are in different zones", "Zone of each resource", "Create a disk from a snapshot in the instance's zone and attach that"),
            ("Disk was resized but df shows the old size", "lsblk for device and partition sizes", "Grow the partition if present and then resize the filesystem"),
            ("VM stops at boot after a data disk was removed", "Serial port output and the fstab entry", "Mount optional data disks with nofail and UUID in fstab"),
            ("The resource is in use by another resource when deleting a disk", "The users field of the disk", "Detach the disk from the instance before deleting it"),
        ),
        real="""Terraform declares disks and snapshot schedules together, so no stateful disk exists without backup; Ansible formats and mounts them idempotently. Monitoring through the Ops Agent alerts on filesystem usage well before 100 percent. Restore drills create a disk from a snapshot in another zone and check the application's data. Databases still take their own backups, since a disk snapshot alone gives no point-in-time recovery. Cost reviews remove unattached disks only after a final snapshot and an owner's agreement.""",
        quiz=(
            ("Does a snapshot survive deletion of its source disk?", "Yes, it is stored independently", ("No, it is deleted too", "Only for one hour", "Only if attached"), "That is what makes it useful for recovery."),
            ("What must you check before running mkfs on an attached disk?", "That it does not already hold a filesystem", ("That it has an external IP", "That the snapshot is deleted", "That the VM is preemptible"), "Formatting destroys existing data."),
            ("Can a Persistent Disk be shrunk?", "No, only grown", ("Yes, online", "Yes, when detached", "Only regional disks"), "Copy data to a smaller disk instead."),
        ),
    ),
    "track-gcp-private-google-access": Entry(
        explain="""The lab turns on Private Google Access for one subnet. It helps to see what that does and what it does not.

#### Three separate needs
A private VM may need **Google APIs** (Private Google Access), the **rest of the internet** such as package mirrors (Cloud NAT), and **inbound administration** (IAP). Enabling one gives none of the others.

Private Google Access lets VMs with only internal addresses reach Google API endpoints from that subnet. It is a property of the subnet, so VMs elsewhere are unaffected. It needs a route to the Google API ranges through the default internet gateway, egress firewall rules that permit TCP 443, and DNS that resolves the API names. Some organisations point `*.googleapis.com` at `private.googleapis.com` (`199.36.153.8/30`) or `restricted.googleapis.com` (`199.36.153.4/30`), the latter for use with VPC Service Controls.

#### Network and permission are different errors
A timeout means no path. A `403` means the path works and IAM refused the VM's service account. Fix each where it belongs. Flow is still subject to access scopes on older instances and to VPC Service Controls perimeters.""",
        diagram="""report01 (10.128.16.4, no external IP) in subnet-private
    --443--> storage.googleapis.com     needs: Private Google Access on the subnet
    --443--> deb.debian.org             needs: Cloud NAT
  you --IAP 35.235.240.0/20 --22--> report01   needs: firewall rule + tunnel role""",
        example="""**After the change, a different error appears.** The path now works but the request is refused.

Illustrative output (not captured from a live system):

```bash
$ gcloud compute networks subnets describe subnet-private --region=us-central1 \\
    --format="value(privateIpGoogleAccess)"
True
$ gcloud storage ls gs://fixitlab-prod-finance        # run on report01
ERROR: (gcloud.storage.ls) HTTPError 403: compute@... does not have storage.objects.list access ...
```

Do not add an external IP: it would change nothing about permissions and would expose the machine. Either the account should not read that bucket, or grant `roles/storage.objectViewer` on it. Note the lab uses `gsutil`, which is the legacy tool; `gcloud storage` is its replacement and takes similar verbs.

Separately, `apt-get update` on the same VM still hangs, as expected: that needs Cloud NAT.""",
        commands="""gcloud compute networks subnets describe subnet-private --region=us-central1 --format="value(privateIpGoogleAccess,ipCidrRange)"
gcloud compute routers create nat-router --network=vpc-prod --region=us-central1
gcloud compute routers nats create nat1 --router=nat-router --region=us-central1 --auto-allocate-nat-external-ips --nat-all-subnet-ip-ranges
curl -sS -o /dev/null -w "%{http_code} %{remote_ip}\\n" https://storage.googleapis.com   # on the VM: any code proves the path
getent hosts storage.googleapis.com     # which address the name resolves to
gcloud compute firewall-rules list --filter="direction=EGRESS"   # anything blocking 443""",
        machine="gcp-private-google-access",
        run=("gcloud compute instances list",),
        failures=(
            ("Google APIs still time out with Private Google Access on", "Egress deny rules, the default route and DNS answers", "Allow egress on 443 to the Google API ranges and restore the route"),
            ("Request is prohibited by organization's policy, vpcServiceControlsUniqueIdentifier", "Audit log entry for the perimeter violation", "Ask for an approved ingress or egress rule in the service perimeter"),
            ("Package installs hang on the private VM", "Whether Cloud NAT covers the subnet", "Add Cloud NAT for general internet egress"),
            ("IAP tunnel fails with 4033 not authorized", "The user's IAP tunnel role on the instance or project", "Grant the IAP-secured Tunnel User role to the administrator group"),
        ),
        real="""Organisations deny external IPs by organization policy and make Private Google Access part of the subnet Terraform module, with Cloud NAT and IAP firewall rules alongside. Hybrid networks forward DNS for Google APIs so on-premises hosts use the private ranges over VPN or Interconnect. VPC Service Controls then limits which projects data can move to, which stops a stolen credential from copying a bucket elsewhere. Flow logs and NAT logs show who talks outward. A request to "just add a public IP" is answered with the matching private path.""",
        quiz=(
            ("Private Google Access is configured on what?", "A subnet", ("A single VM", "A bucket", "A service account"), "It applies to VMs in that subnet."),
            ("A private VM gets 403 from Cloud Storage. What is wrong?", "Permissions, not the network path", ("Missing Cloud NAT", "No external IP", "The subnet is too small"), "A response arrived, so connectivity works."),
            ("Which gives private VMs access to third-party websites?", "Cloud NAT", ("Private Google Access", "IAP", "A private DNS zone"), "NAT provides general egress."),
        ),
    ),
    "track-gcp-guardrails": Entry(
        explain="""The lab adds three guardrails: SSH only from IAP, deletion protection and a database backup. Guardrails are only real when you know what they fail to stop.

#### The firewall rule adds, it does not remove
Allow rules are additive. Creating a narrow IAP rule does not close an existing rule that allows SSH from `0.0.0.0/0`; you must delete or disable that one. In the lab, `allow-ssh-iap` already existed with the same ports, so a review should also remove duplicates. IAP also requires the IAM role for tunnelling, which gives a second, identity-based gate with audit records.

#### Deletion protection
It blocks deleting the instance until someone turns it off. It does not stop a stop, reset, disk detach or data loss inside the guest, and a principal with update permission can disable it. Restrict that permission and use project **liens** to protect whole projects.

#### Backups
An on-demand backup is a restore point before a change. Cloud SQL also needs automated backups and point-in-time recovery, and `deletion protection` on the instance. A backup is proven by restoring it.

Prefer preventive controls (organization policy, hierarchical firewall) to reminders, and detective controls to catch drift.""",
        diagram="""admin --identity--> IAP --35.235.240.0/20:22--> web01 [deletion protection]
internet --22--> web01        must be denied: no broad allow rule left
sql-prod: automated backups + PITR + on-demand backup before change""",
        example="""**Auditing the guardrails.** Check for the thing that would defeat them.

Illustrative output (not captured from a live system):

```bash
$ gcloud compute firewall-rules list --filter="sourceRanges:0.0.0.0/0 AND direction=INGRESS" \\
    --format="table(name,network,allowed[].map().firewall_rule().list())"
NAME           NETWORK   ALLOWED
default-allow-ssh  default   tcp:22
$ gcloud sql instances describe sql-prod \\
    --format="value(settings.backupConfiguration.enabled,settings.deletionProtectionEnabled)"
False    False
```

Two gaps: a forgotten default network still exposes SSH, and the database has only the manual backups people remember to take. Delete the unused default network (or its rule), enable scheduled backups and PITR, and turn on deletion protection. Finally add the organization policy that skips default network creation in new projects.""",
        commands="""gcloud compute firewall-rules delete default-allow-ssh      # after confirming nothing relies on it
gcloud projects add-iam-policy-binding fixitlab-prod-247319 --member=group:sre@example.com --role=roles/iap.tunnelResourceAccessor
gcloud compute instances describe web01 --zone=us-central1-a --format="value(deletionProtection)"
gcloud sql instances patch sql-prod --backup-start-time=02:00 --enable-point-in-time-recovery
gcloud sql instances patch sql-prod --deletion-protection
gcloud alpha resource-manager liens list                    # project deletion locks""",
        machine="gcp-guardrails",
        run=("gcloud sql instances list",),
        failures=(
            ("SSH is still reachable from the internet after adding the IAP rule", "All ingress allow rules for port 22, including other priorities", "Delete or disable the broad allow rule that remains"),
            ("IAP tunnel returns failed to connect to backend", "Firewall rule for the IAP range and whether sshd is running", "Allow the IAP range to the port on that instance's targets"),
            ("Instance cannot be deleted during an approved decommission", "deletionProtection on the instance", "Disable deletion protection as a recorded step of the change"),
            ("Backup restore overwrote newer production data", "Target instance used by the restore", "Restore into a new instance or clone and copy the needed data"),
        ),
        real="""Guardrails are declared once and inherited: organization policies skip default networks and external IPs, hierarchical firewall policies deny SSH from the internet, and Terraform modules set deletion protection and backups. Security Command Center flags open ports and public resources, and log alerts fire when protection is disabled or a firewall rule changes. Access to disable a protection is just-in-time and reviewed. Exceptions have an expiry date. Each protection has a documented way to lift it, because an emergency is a bad time to discover one.""",
        quiz=(
            ("Does a new restrictive allow rule close an older broad one?", "No, the broad rule must be removed or overridden by a deny", ("Yes, the newest wins", "Yes, the narrowest wins", "Only after a reboot"), "Allows are additive."),
            ("What does deletion protection stop?", "Deleting the instance", ("Stopping it", "Detaching disks", "Deleting files inside it"), "Other changes remain possible."),
            ("Why take an on-demand backup before a schema change?", "It gives a known restore point just before the risk", ("It speeds the migration", "It replaces PITR", "It blocks writes"), "You know exactly which state you can return to."),
        ),
    ),
    "track-gcp-snapshot-restore": Entry(
        explain="""The lab picks a snapshot, builds a disk and swaps it in. The judgement around those steps is what makes a restore succeed.

#### Choosing the copy
You need the newest snapshot taken **before the damage began**, not before it was noticed. Logs, checksums and application errors establish that time; silent corruption can start days earlier. Compare snapshot timestamps with their time zone (UTC in most tooling). Anything written after the chosen snapshot is missing from the restored disk, so tell the data owner the size of that gap before cutting over.

#### Restoring safely
Restore into a **new disk**, and inspect it on a separate VM or mounted read-only before putting it into service. Stop the application and unmount the old filesystem before detaching, or the guest will keep cached writes. Keep the damaged disk: it may hold records written after the snapshot and the evidence of what happened.

#### After the swap
Attach with the same **device name** so `/dev/disk/by-id/google-...` and `fstab` keep working. A disk restored from a snapshot has the same filesystem UUID as its source, so do not mount both by UUID on one machine. Blocks are loaded as they are used, so early performance can be lower. Then validate data, restart, monitor and record the recovery point and time achieved.""",
        diagram="""01:00 nightly 1023   01:00 nightly 1024   01:00 nightly 1025   01:40 errors begin
                                          (check whether the 25th copy is clean)
snapshot -> new disk -> verify read-only on a test VM -> stop app -> unmount
         -> detach old (keep) -> attach new with device-name data1 -> mount -> validate""",
        example="""**Do not trust the name of a snapshot.** Errors began at 01:40 on the 25th. Whether `app-data-nightly-1025` predates that depends on when it actually ran and in which time zone, so read the creation timestamp.

Illustrative output (not captured from a live system):

```bash
$ gcloud compute snapshots list --filter="sourceDisk~app-data" \\
    --format="table(name,creationTimestamp)" --sort-by=creationTimestamp
NAME                   CREATION_TIMESTAMP
app-data-nightly-1023  2026-10-23T02:00:04.000-07:00
app-data-nightly-1024  2026-10-24T02:00:03.000-07:00
app-data-nightly-1025  2026-10-25T02:00:05.000-07:00
```

In this example the timestamps are UTC-7, and the errors were recorded at 01:40 in the same zone, so the copy of the 25th ran 20 minutes after the damage and contains it. The 24th is the right one, leaving almost 24 hours of changes to recover from transaction logs or the damaged disk.""",
        commands="""gcloud compute snapshots describe app-data-nightly-1024 --format="value(creationTimestamp,status,storageBytes)"
gcloud compute disks create app-data-check --source-snapshot=app-data-nightly-1024 --zone=us-central1-a
gcloud compute instances attach-disk verify01 --disk=app-data-check --zone=us-central1-a --device-name=check
sudo mount -o ro,noload /dev/disk/by-id/google-check /mnt/check   # ext4: read without replaying the journal
sudo umount /mnt/data1        # on web01, after stopping the application and before detaching
sudo fsck -n /dev/disk/by-id/google-data1   # report problems without changing, filesystem unmounted""",
        machine="gcp-snapshot-restore",
        run=("gcloud compute snapshots list",),
        failures=(
            ("Restored disk contains the same corruption", "Snapshot creation timestamp against the first error", "Restore from an earlier snapshot taken before the first bad write"),
            ("mount fails with wrong fs type or duplicate UUID", "lsblk -f for the filesystem type and UUIDs", "Mount the correct partition and avoid mounting source and copy by the same UUID"),
            ("Application starts with an empty directory", "findmnt for the data path and the device name used", "Mount the restored disk at the expected path before starting the application"),
            ("The device name is already in use when attaching", "Disks currently attached to the instance", "Detach the old disk first or use a free device name and update fstab"),
        ),
        real="""Production restores run from a written runbook under an incident: one person leads, the recovery point is agreed with the business owner, and the damaged disk is preserved for root cause. Snapshot schedules are Terraform, monitoring alerts when a scheduled snapshot fails, and periodic drills restore into an isolated project to prove the data and measure time. Databases add point-in-time recovery from their own logs to close the gap between snapshots. Copies in another location, protected from the production admins, cover deliberate deletion.""",
        quiz=(
            ("Which snapshot should be restored after corruption?", "The newest one taken before the damage began", ("The newest one available", "The oldest one", "The largest one"), "Later copies contain the damage."),
            ("Why keep the damaged disk?", "It may hold later data and evidence", ("It speeds the restored disk", "Snapshots require it", "It cannot be detached"), "Delete it only after review."),
            ("Why attach the restored disk with the old device name?", "Paths and mount configuration keep working", ("It copies missing data", "It restores snapshots faster", "It changes the zone"), "The by-id path depends on the device name."),
        ),
    ),
}
