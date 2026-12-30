"""Commvault track: offline clients, onboarding, retention and copies, restore verification."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-commvault-client-offline": Entry(
        explain="""A Commvault environment has three roles. The **CommServe** holds the configuration and job database and schedules work. A **MediaAgent** moves data to storage and usually hosts the deduplication database. A **client** runs agents for the data types being protected. "Offline" means the CommServe cannot complete a readiness check to the client's services.

#### Where the break can be

- The server is down or was rebuilt.
- The Commvault services on the client are stopped, often after patching.
- Name resolution differs: the CommServe resolves the client to an old address, or the client cannot resolve the CommServe.
- A firewall change blocks the ports. The default service port is 8400, and many sites use a tunnel port (8403 by default) with one-way or proxy topologies.
- Certificates or registration no longer match after a restore or clone.

#### Why the readiness check comes first

Work outward: host reachable, services running, names correct both ways, ports open, then product logs. Restarting services fixes the common case and teaches nothing if something else stopped them, so read why.

#### After it returns

Online is not protected. While the client was offline, scheduled jobs failed, so the newest recovery point is from before the outage. Run a backup, choose incremental if the chain is intact and full if the client was rebuilt, confirm it completed without skipped files, and tell the owner the gap. Alerting on "no successful backup in N hours" catches this better than watching job failures, because a job that never starts produces no failure.""",
        diagram="""CommServe  --control (tunnel/service ports)-->  client services (cvd ...)
    |                                              |  data agents read files/DB
    |  job control                                 v
    '------------------------------------->  MediaAgent --> disk / cloud library""",
        example="""`db01` has shown offline since last night's patching. It pings, so the host is up. The services are not running after the reboot, and the service is not enabled to start. Start it, check readiness from the console, then look at the age of the last good backup: 31 hours, against an agreed 24 hour objective. Run a backup now and record the breach.

Illustrative output (not captured from a live system):

```bash
$ sudo commvault status
$ sudo commvault restart
$ cvping commserve.example.com 8400
$ tail -n 3 /var/log/commvault/Log_Files/cvd.log
```

`commvault status` lists each service with a running or down state; `cvping` reports whether the port answered. Older releases use the `simpana` command in place of `commvault`. If services run and the port test fails, the problem is between the machines, and restarting again will not help. If the port test succeeds but the console still shows the client not ready, read `cvd.log` for a name mismatch or certificate message before reinstalling anything.""",
        commands="""sudo commvault status                        # client services and their state
sudo commvault restart                       # restart them after you know why they stopped
getent hosts commserve.example.com           # what the client resolves the CommServe to
cvping commserve.example.com 8400            # service port reachability (use your tunnel port if configured)
ls /var/log/commvault/Log_Files/             # cvd.log for connectivity, clBackup.log for jobs
ss -ltnp | grep -E '840[0-9]'                # is the client listening""",
        failures=(
            ("Client not ready: unable to connect to the service port", "cvping from CommServe and MediaAgent, then firewall rules", "Open the required ports or correct the network topology settings"),
            ("Services stopped again after every reboot", "Service enablement and startup messages", "Enable the service at boot and repair the startup error"),
            ("Client shows offline after an address or host name change", "Forward and reverse resolution on both sides", "Correct DNS or the client network name in the CommCell"),
            ("Client online but backups still missing", "Schedule association and job history", "Associate the subclient with a schedule or plan and run a backup"),
        ),
        real="""Backup coverage is reconciled against the inventory: a weekly job compares the CMDB or cloud and vCenter inventory with registered clients and flags servers that exist and are not protected. Patching automation (Ansible) checks Commvault services after reboot, and monitoring watches the process as well as the SLA report. CommCell alerts are forwarded to the ticket system, and ownership is clear: platform owns the client, the backup team owns CommServe and MediaAgents, network owns the path. Logins use AD groups with multi-factor authentication, and the CommServe database has its own disaster recovery backup copied off site, because losing it turns every restore into an emergency.""",
        quiz=(
            ("A client is back online after a day. Is the data protected?", "Only after a new backup completes successfully", ("Yes, the schedule backfills the missed jobs", "Yes, the MediaAgent cached the changes", "Only after the CommServe reboots"), "Recovery points come from completed jobs."),
            ("Which alert catches a client that silently stopped running jobs?", "No successful backup within the expected period", ("A job failed with an error", "Low space on the library", "A user logged in to the console"), "A job that never runs never fails."),
            ("Services run but the port test from the MediaAgent fails. What next?", "Check firewall rules and name resolution", ("Reinstall the database", "Increase retention", "Restart the services repeatedly"), "The fault is between the hosts."),
        ),
    ),
    "track-commvault-onboard-client": Entry(
        explain="""Onboarding turns a server into something you can restore. Installing an agent is only the first step.

#### The pieces to define

- **Agents**: file system, plus database or application agents (SQL Server, Oracle, PostgreSQL, virtual server) so that data is captured consistently. Copying a running database's files does not give a reliable restore.
- **Subclient**: which content, with which filters. The default subclient takes what no other subclient claims.
- **Policy or plan**: storage, retention, and schedule. Older configurations use storage policies and schedules; current releases group these in plans.
- **Pre and post scripts**: quiesce or dump an application where no agent exists.

#### Choosing content

Start from what you would need to rebuild: configuration, data, and anything not recreated by automation. Exclude caches, temporary files and package trees, which cost capacity and lengthen restores. Review exclusions carefully; an over-broad pattern silently removes data from protection.

#### Backup levels

A full copies everything. An incremental copies changes since the last backup of any level. A differential copies changes since the last full. **Synthetic full** builds a new full on the MediaAgent from existing backups, sparing the client.

Finish by running the first backup, reading its log for skipped files, and restoring something to an alternate location. Then record RPO and RTO with the owner, so the schedule matches a stated need and not a habit.""",
        diagram="""server -> install agent(s) -> register with CommServe
                                  |
          subclient: content + filters + pre/post scripts
                                  |
          plan/storage policy: target, retention, schedule
                                  |
          first full -> check skipped files -> test restore""",
        example="""`app02` is new: application code deployed by CI, configuration in Git, and 80 GB of user uploads with a local PostgreSQL database. Code is reproducible, so protect uploads and `/etc` with the file system agent, and use the PostgreSQL agent (or a scripted `pg_dump` into a protected directory) for the database. The agreed RPO is 4 hours for the database and 24 for files, so database logs or dumps run every 4 hours and files nightly.

Illustrative output (not captured from a live system):

```bash
$ sudo commvault status
$ qlogin -cs commserve.example.com -u backupadmin
$ qlist client
$ qoperation backup -c app02 -a Q_LINUX_FS -s appdata -t Q_FULL
$ qlogout
```

The backup command returns a job ID; follow it to completion in Command Center or with the job commands. Commvault lists `qoperation backup` as deprecated in favour of `qoperation execute -af <template>.xml`; it still works, but use the XML form in new scripts. Then restore one upload and one `/etc` file to `/tmp/restore-test` and compare checksums. Record that test in the onboarding ticket. A server is "onboarded" when a restore worked, not when the agent installed.""",
        commands="""sudo commvault list                        # installed Commvault instance on this client
sudo commvault status                      # services running after install
qlogin -cs commserve.example.com -u backupadmin   # authenticate the command line
qlist client                               # confirm the client registered
qlist subclient -c app02 -a Q_LINUX_FS     # subclients and their names
qoperation backup -c app02 -a Q_LINUX_FS -s appdata -t Q_FULL   # first full
sha256sum /srv/uploads/sample.pdf /tmp/restore-test/sample.pdf  # prove the restored file matches""",
        failures=(
            ("Install succeeds but the client never appears", "Client log, port reachability and the CommServe name used at install", "Correct the CommServe address or firewall and register again"),
            ("Database restores but will not start", "Whether files were copied while the database was running", "Use the database agent or a scripted dump instead of raw file copy"),
            ("Important directory missing from the backup", "Subclient content and filter list against the job's file list", "Add the path or remove the over-broad filter and run a new backup"),
            ("First full overruns the night window", "Throughput by phase in the job details", "Schedule the first full separately or add streams and use synthetic fulls later"),
        ),
        real="""Onboarding is part of the server build pipeline: Terraform creates the VM with a backup tag, Ansible installs the agent with a silent response file and associates it with a plan chosen by that tag, and the pipeline does not mark the server ready until the first job succeeds. For virtual machines the virtual server agent protects from the hypervisor without an agent inside the guest, with application agents added where databases need them. Kubernetes and cloud databases have their own integrations or native snapshots. Retention classes are agreed with legal and finance, not invented per server, and coverage reports go to the service owners each month.""",
        quiz=(
            ("Why use a database agent rather than copying the data files?", "It captures a consistent state the database can restore", ("It compresses better than any other agent", "It needs no CommServe", "It removes the need for retention"), "Files changing during the copy are not consistent."),
            ("What does a differential backup contain?", "Changes since the last full", ("Changes since the last backup of any type", "All data every time", "Only deleted files"), "Incremental is the one since the previous backup."),
            ("When is onboarding complete?", "After a successful restore test", ("After the agent is installed", "After the schedule is created", "After the client shows online"), "Only a restore proves the chain."),
        ),
    ),
    "track-commvault-retention-and-copies": Entry(
        explain="""Retention decides how long you can go back, and copies decide what you can survive.

#### How retention is evaluated

Commvault retention has two numbers: **days** and **cycles**. A cycle is a full plus the incrementals or differentials that depend on it. Data is eligible to age only when both are satisfied, so a client that stops backing up keeps its last cycles instead of losing everything by calendar. Eligible is not removed: the **data aging** job prunes it, and with deduplication, space is freed only when no remaining job references a block.

#### Copies

A storage policy (or plan) has a primary copy and can have secondary copies. An **auxiliary copy** job replicates jobs to the secondary target, with its own, often longer, retention. **Extended** or selective retention keeps weekly, monthly or yearly fulls.

The 3-2-1 idea: three copies, two kinds of media or systems, one off site. Ransomware adds a requirement: at least one copy the backup administrator's stolen password cannot delete, through object lock or immutable storage, or an air gap.

#### Costs and traps

Longer retention multiplies capacity and, for cloud targets, storage and retrieval charges. Aux copies lag when bandwidth is low, and until a job is copied it exists in one place only. Disabled policies and schedules protect nothing while the console still looks configured. The CommServe database needs its own backup: without it, the media is much harder to use.""",
        diagram="""client -> primary copy (dedup disk, 14 days, 2 cycles)
              |  auxiliary copy job
              v
          secondary copy (cloud/object lock, 90 days)
data aging: days AND cycles met -> job eligible -> pruned when unreferenced""",
        example="""Requirement: restore any day in the last two weeks quickly, keep a monthly for a year, survive the loss of the site. Primary: deduplicated disk, 14 days and 2 cycles. Secondary: cloud object storage with immutability, 30 days plus monthly fulls kept 365 days. Weekly synthetic full, daily incrementals. A full of 2 TB with 3 percent daily change means about 60 GB of new data a day before deduplication, so two weeks of change is under 1 TB plus the fulls, which deduplicate heavily against each other.

Illustrative output (not captured from a live system):

```bash
$ qlogin -cs commserve.example.com -u backupadmin
$ qoperation auxcopy -sp Gold-Retention-30d
$ qlist storagepolicy
$ qlogout
```

The aux copy returns a job ID. Watch the backlog (data not yet copied) rather than only job status: a job can succeed nightly and still fall further behind. Set an alert when the newest copied recovery point is older than the off-site objective.""",
        commands="""qlist storagepolicy                                # policies defined in the CommCell
qlist job -c web01                                  # job history for one client
qoperation auxcopy -sp Gold-Retention-30d           # start copying jobs to the secondary copy
qoperation agedata                                  # start a data aging job after a retention change
du -sh /mnt/disklib                                 # physical use of a disk library mount
aws s3api get-object-lock-configuration --bucket example-backups   # confirm immutability on an S3 target""",
        failures=(
            ("Library keeps growing after retention was shortened", "Data aging job history, cycles setting and dedup references", "Run data aging and check that cycle retention is also satisfied"),
            ("Secondary copy is days behind", "Aux copy backlog and throughput", "Give the copy more bandwidth or streams and schedule it more often"),
            ("Old restore point is gone when an auditor asks", "Retention and extended retention on each copy", "Add extended retention for monthly or yearly fulls going forward"),
            ("Backups configured but nothing ran for a week", "Whether the schedule, plan or client activity is disabled", "Enable the schedule or activity and run a catch-up backup"),
        ),
        real="""Retention is a written standard agreed with legal, security and the data owners, then implemented as a few named plans, not dozens of bespoke ones. Changes to retention or deletion of copies go through change control and, in hardened setups, need a second administrator. Capacity and aux copy backlog are trended in reports and alerting. Object lock on the cloud bucket is created by Terraform with a lock period matching the copy's retention, and the bucket account is separate from production. Recovery exercises include rebuilding the CommServe from its disaster recovery backup, and restoring from the secondary copy, since that is the one you will use on the worst day.""",
        quiz=(
            ("Retention is 14 days and 2 cycles. A client stopped backing up 40 days ago. What remains?", "The last two cycles, because both conditions must be met", ("Nothing, everything passed 14 days", "Only the last incremental", "All backups ever taken"), "Cycles protect against ageing out all copies."),
            ("Why keep an immutable or air-gapped copy?", "An attacker with admin access cannot delete it", ("It restores faster than local disk", "It needs no retention setting", "It removes the need for full backups"), "Ransomware targets backups."),
            ("What moves jobs from the primary copy to a secondary one?", "An auxiliary copy job", ("Data aging", "A synthetic full", "A restore job"), "Aux copy replicates jobs."),
        ),
    ),
    "track-commvault-restore-verify": Entry(
        explain="""A completed backup job proves that data was written, not that it is usable. Corruption can be captured faithfully: a damaged application file, an encrypted filesystem, or a database that was already broken all back up "successfully".

#### What verification means at each level

- **Data verification** in Commvault reads stored backup data and checks it can be retrieved intact.
- **Restore test** brings data back to an isolated location.
- **Application check** opens it: database recovery plus consistency check, a web app starting, checksums or row counts matching expectations.

Only the last answers the question the business cares about.

#### Choosing a recovery point

When the newest point fails, walk backwards until one verifies. The cost is data: everything between that point and the failure is lost unless logs or other sources can replay it. That is a decision for the data owner, given in hours and examples, not an operator's private choice. For databases, restore the full or differential and then apply logs up to just before the damage (point in time).

#### Restore safely

Restore to an alternate host or path first, so the evidence and any salvageable current data survive. For a suspected intrusion, restore into an isolated network and scan before reconnecting, because the backup may contain the attacker's tooling. Measure how long the restore takes: that number, not the hope in a plan, is your recovery time.""",
        diagram="""points:  t-3 (clean)   t-2 (clean)   t-1 (corrupt)   now
                            |             x
                     restore to isolated host -> verify -> owner accepts loss
                            |
                     cut over, then recover missing data from logs""",
        example="""`web01` content was damaged by a bad deploy at 23:40; the 02:00 backup captured the damage, so restoring it "succeeds" and fails verification. The previous night's point predates the deploy. Restoring it loses 24 hours of uploads. The owner agrees, and the uploads of the last day are recovered from the object store's version history, shrinking the real loss to nearly nothing.

Illustrative output (not captured from a live system):

```bash
$ qlogin -cs commserve.example.com -u backupadmin
$ qlist job -c web01
$ sha256sum -c /root/manifest.sha256 --quiet
/srv/www/assets/app.js: FAILED
sha256sum: WARNING: 1 computed checksum did NOT match
```

A checksum manifest generated at release time turns "does it look right" into a yes or no. Restore to `/srv/restore-test` in Command Center, choosing the point in time before 23:40, run the manifest there, and only then switch the web server to the restored tree. Afterwards shorten the gap: take a backup or snapshot immediately before each deployment.""",
        commands="""qlist job -c web01                         # which recovery points exist and their status
sha256sum -c manifest.sha256 --quiet        # prints only files that do not match
diff -rq /srv/www /srv/restore-test         # what differs from the current tree
pg_restore --list dump.pgc | head           # a custom-format PostgreSQL dump is readable
pg_amcheck -d restored_db                   # check heap and index consistency (PostgreSQL 14 and later)
date -r /srv/restore-test/index.html        # confirm the restored files predate the damage""",
        failures=(
            ("Restore job completes but the data is corrupt", "Application level checks and the backup time against the damage time", "Restore an earlier point taken before the damage"),
            ("No clean recovery point remains within retention", "Retention settings and any secondary or extended copies", "Use a longer-retention copy and then extend retention for this data"),
            ("Restore overwrote the only copy of newer data", "Restore destination and job options", "Restore to an alternate location and merge only after checking"),
            ("Restore takes far longer than the recovery objective", "Which copy and media were read and the throughput achieved", "Keep a fast local copy for recent points and rehearse the restore"),
        ),
        real="""Restore tests are scheduled work with an owner: a monthly pipeline restores a database to a scratch host, runs recovery and checks, records the duration and tears the host down, with Terraform creating the host and Ansible running the checks. A failed test opens an incident like any production fault. Monitoring compares the age of the last verified restore per system, not only the last backup. During a real incident the incident commander records which point was chosen and who accepted the loss. After a security event, restores go into an isolated recovery network with the security team scanning first, and identity systems such as AD are recovered before the servers that depend on them.""",
        quiz=(
            ("The backup job reported success. What has that proved?", "Data was written, not that it is usable", ("The application will start from it", "The source was healthy", "The restore time meets the objective"), "Verify by restoring and checking."),
            ("Why restore to an alternate location first?", "Current data and evidence are preserved until the copy is verified", ("Alternate restores skip verification", "It is the only way retention works", "It shortens the backup window"), "Never overwrite before you know the copy is good."),
            ("Who decides to accept losing a day of data?", "The data or service owner", ("The backup software", "The on-call operator alone", "The network team"), "It is a business decision."),
        ),
    ),
}
