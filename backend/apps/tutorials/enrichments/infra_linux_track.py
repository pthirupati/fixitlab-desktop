"""Linux track tutorials: production depth beyond the interactive lesson."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-linux-cron": Entry(
        explain="""The lesson makes one job run. In production the harder questions are what happens when it runs late, twice, silently fails or does not run at all.

#### Where schedules live

A user crontab (`crontab -e`) has five time fields and a command. `/etc/crontab` and files in `/etc/cron.d` add a user field. Scripts dropped into `/etc/cron.daily` and its siblings are run by `run-parts`, on RHEL through `anacron`, which catches up a daily job after the machine was off. Plain cron does not catch up.

#### The environment trap

cron starts jobs with a very small environment: a short `PATH`, the shell `/bin/sh` and no profile files. In a crontab line an unescaped `%` means newline, so `date +%F` must be written `date +\\%F`. When both day of month and day of week are restricted, the job runs when **either** matches.

#### systemd timers

A timer unit activates a service unit. It adds journal logging, dependencies, resource limits, `Persistent=true` to run a missed calendar event after boot, `RandomizedDelaySec=` to spread a fleet, and it will not start a second copy while the service is still active. cron remains simple and universal.

#### Reliability

Make jobs idempotent, guard long ones with `flock`, give them a timeout, and alert when no success has been recorded within the expected window. Local time with daylight saving can skip or repeat a run, so servers are often kept on UTC.""",
        diagram="""schedule            runner                 evidence
/etc/cron.d  --> crond --> /bin/sh -c   --> /var/log/cron (that it started)
                              |          --> your log / mail (what happened)
x.timer      --> systemd --> x.service  --> journal + exit status
                              |
                 success metric / heartbeat --> alert if it is missing""",
        example="""**The nightly report sometimes runs for more than 24 hours and two copies corrupt the output.** Converting it to a timer gives overlap protection, a time limit and a log in one change.

```ini
# /etc/systemd/system/report.service
[Service]
Type=oneshot
ExecStart=/opt/report/run.sh
TimeoutStartSec=6h

# /etc/systemd/system/report.timer
[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
RandomizedDelaySec=10m

[Install]
WantedBy=timers.target
```

Illustrative output (not captured from a live system):

```bash
$ systemd-analyze calendar '*-*-* 02:30:00' | head -2
Normalized form: *-*-* 02:30:00
    Next elapse: Wed 2026-03-04 02:30:00 UTC
$ sudo systemctl daemon-reload && sudo systemctl enable --now report.timer
Created symlink /etc/systemd/system/timers.target.wants/report.timer → /etc/systemd/system/report.timer.
```

For a oneshot service the start timeout bounds the whole run. Remove the old cron entry in the same change, or the job runs twice.""",
        commands="""cat /etc/cron.d/nightly-backup             # time fields, then user, then command
grep CRON /var/log/cron | tail             # did crond start it
run-parts --test /etc/cron.daily           # which daily scripts would run (Debian syntax)
systemctl list-timers --all                # last and next run of every timer
journalctl -u report.service --since yesterday
systemd-analyze calendar 'Mon..Fri 06:00'  # check an expression before using it
flock -n /run/lock/report.lock /opt/report/run.sh   # skip if already running""",
        failures=(
            ("A cron line containing date +%F runs a broken command", "The cron log shows the command cut at the percent sign", "Escape each percent sign with a backslash"),
            ("A job scheduled for 02:30 is skipped or runs twice around a clock change", "Check the server time zone and the transition date", "Run the server on UTC or move the job outside the changed hour"),
            ("Two copies of a slow job run at once", "ps shows overlapping start times", "Guard the job with flock or convert it to a timer"),
            ("A job missed while the host was powered off never runs", "Compare last run time with the outage window", "Use a timer with Persistent=true or an anacron directory"),
        ),
        real="""Schedules are deployed by configuration management (`ansible.builtin.cron` or templated timer units) so a rebuilt server does not lose them, and undocumented personal crontabs are found during audits and migrations. Each job reports success to monitoring, for example a timestamp metric for node_exporter's textfile collector, and the alert fires on age. Fleet-wide jobs are jittered so hundreds of hosts do not hit a repository or database in the same second. When a job must run once per cluster, not once per host, it moves to Kubernetes CronJobs, Jenkins or a workflow scheduler.""",
        quiz=(
            ("A cron entry has 0 6 1 * 1. When does it run?", "At 06:00 on the 1st and on every Monday", ("Only when the 1st is a Monday", "Every hour on Mondays", "At 01:06 each day"), "Restricted day fields are combined with either."),
            ("What does Persistent=true add to a calendar timer?", "A missed run is started after the machine is back", ("The timer survives deletion", "Output is stored forever", "The job restarts on failure"), "It stores the last trigger time."),
            ("Why alert on the age of the last success?", "A job that never starts produces no failure", ("Failures are always silent in logs", "cron cannot return exit codes", "Monitoring cannot read logs"), "Absence is its own fault."),
        ),
    ),
    "track-linux-firewalld": Entry(
        explain="""The lesson shows runtime against permanent. Production use adds zones, sources, services and safe change.

firewalld is a front end that writes nftables rules on current RHEL. A **zone** is a policy for a set of traffic. Selection is by source address binding first, then interface, then the default zone, so one host can treat its management subnet differently from everyone else on the same interface. Return packets of established connections are accepted, so you write rules for who may start a conversation.

#### Services over ports

A service definition is an XML file naming ports, for example `https`. Custom applications can have their own (`firewall-cmd --permanent --new-service=orders`), which makes `--list-all` readable months later.

#### Rich rules

When zone plus service is not precise enough, a rich rule matches source, service and action, and can log or reject. Keep them few; a source-bound zone is usually clearer than many rich rules.

#### Reject, drop and safety

A zone's default target rejects unmatched traffic with an ICMP message; `DROP` discards silently, which slows scanners and also slows your own debugging. For a risky change, `--timeout` applies a runtime rule that removes itself. `--runtime-to-permanent` saves a tested runtime state as a whole, including anything temporary someone else added, so review the list first. `--panic-on` drops all traffic, including your session.

Container engines also write rules, and a published Docker port can bypass the zone rules you expect.""",
        diagram="""packet -> source in a zone? ---yes--> zone "ops"    : ssh, cockpit
             | no
             v
          interface zone ----------> zone "public" : https
             | none
             v
          default zone             unmatched -> reject (or DROP by target)""",
        example="""**Restrict PostgreSQL to the two application subnets.** Do not open 5432 in `public`. Create a zone bound to those sources, so the rule reads as intent, and verify from both an allowed and a disallowed client.

Illustrative output (not captured from a live system):

```bash
$ sudo firewall-cmd --permanent --new-zone=appdb
success
$ sudo firewall-cmd --permanent --zone=appdb --add-source=10.0.1.0/24 --add-source=10.0.3.0/24
success
$ sudo firewall-cmd --permanent --zone=appdb --add-service=postgresql
success
$ sudo firewall-cmd --reload && firewall-cmd --get-active-zones
success
appdb
  sources: 10.0.1.0/24 10.0.3.0/24
public
  interfaces: eth0
```

A trap: traffic from those subnets now uses **only** the `appdb` zone. If application servers also need SSH or a metrics port, add it there too, or monitoring from those addresses stops. PostgreSQL itself still needs `listen_addresses` and `pg_hba.conf` to permit the same clients.""",
        commands="""firewall-cmd --get-active-zones                 # which zones actually see traffic
firewall-cmd --zone=appdb --list-all            # runtime view of one zone
firewall-cmd --permanent --zone=appdb --list-all   # what survives a reload
firewall-cmd --add-service=http --timeout=300   # temporary rule for a test
firewall-cmd --get-log-denied                   # enable with --set-log-denied=all while debugging
firewall-cmd --check-config                     # validate permanent configuration
nft list ruleset | less                         # the rules the kernel really has""",
        failures=(
            ("Monitoring from one subnet stops after adding a source zone", "get-active-zones shows the subnet now maps to the new zone", "Add the monitoring service to that source zone as well"),
            ("A published container port is reachable although no zone allows it", "nft list ruleset shows rules added by the container engine", "Bind the published port to a specific address or filter in the engine's chain"),
            ("Error: INVALID_ZONE or a new zone is not found", "A zone created with --permanent is not yet in runtime", "Reload firewalld after creating the zone"),
            ("SSH session freezes and new logins fail after a change", "Use the console and list the active zone for your source", "Restore ssh in the matching zone from the console and test before saving"),
        ),
        real="""Firewall policy is defined per server role in Ansible (`ansible.posix.firewalld` or the RHEL `firewall` system role) and reviewed as code, so a manual port opening is reverted or reported by the next run. The host firewall sits inside network controls: a data centre firewall or cloud security group created by Terraform, then firewalld. A connection request therefore often needs two changes owned by two teams. Compliance requires a justification for each open port, and monitoring probes from outside confirm both that needed ports answer and that others do not.""",
        quiz=(
            ("A client's subnet is bound to zone A, and the interface is in zone B. Which rules apply?", "Zone A only", ("Zone B only", "Both zones combined", "The default zone"), "Source bindings take precedence."),
            ("What does --timeout=300 do with --add-port?", "Adds a runtime rule that expires after five minutes", ("Delays the rule for five minutes", "Makes the rule permanent later", "Closes idle connections"), "It is a safe way to test."),
            ("What is the risk of --runtime-to-permanent?", "It saves every runtime rule, including temporary ones", ("It deletes all zones", "It enables panic mode", "It only saves services"), "Review the runtime list first."),
        ),
        machine="linux-firewalld",
        run=("firewall-cmd --list-all",),
    ),
    "track-linux-inode-exhaustion": Entry(
        explain="""Past the lesson's cleanup, the useful skill is preventing recurrence and understanding why different filesystems behave differently.

ext4 creates a fixed number of inodes when the filesystem is made, set by the bytes-per-inode ratio. It cannot be raised later: you free inodes, or make a new filesystem with a smaller ratio (`mkfs.ext4 -i` or a `news` style profile) and copy the data. XFS allocates inodes dynamically from free space, limited by `imaxpct`, which `xfs_growfs -m` can raise. Growing the filesystem adds inodes on both.

#### What consumes them

Web session files, mail and print spools, per-request cache entries, `node_modules` trees, container image layers and unrotated per-run log files. Each costs one inode however small it is.

#### Finding the directory

`du --inodes` counts entries rather than bytes. A directory that once held millions of entries keeps a large size itself (seen with `ls -ld`), and on ext4 it does not shrink after deletion.

#### Deleting at scale

`rm dir/*` fails with `Argument list too long`, and listing with `ls` sorts everything first. `find -delete` streams through entries. On a busy host add `ionice` so cleanup does not starve the application, and make sure the age filter cannot match files still in use. `systemd-tmpfiles` can expire old files declaratively.""",
        diagram="""filesystem
  data blocks  [#########...................]  df -h  -> 35 percent
  inodes       [##########################]    df -i  -> 100 percent
                    |
         one per file, dir, symlink -> "No space left on device" on create""",
        example="""**An alert says writes fail on a mail relay while `/var` is one third used.** Confirm it is inodes, then descend level by level with inode counts instead of guessing. Check what creates the files before deleting any: a mail queue holds undelivered messages.

Illustrative output (not captured from a live system):

```bash
$ df -i /var
Filesystem                 Inodes   IUsed IFree IUse% Mounted on
/dev/mapper/vg-var        1310720 1310720     0  100% /var
$ sudo du --inodes -x --max-depth=2 /var | sort -n | tail -3
 1204332 /var/spool/postfix
 1291870 /var/spool
 1310709 /var
$ mailq | tail -1
-- 912345 Kbytes in 601982 Requests.
```

The queue is the symptom: something is generating mail that cannot be delivered, perhaps a script mailing every failure. Stop the source and fix delivery first. Delete queued messages (with `postsuper`) only after the mail owner agrees, since deletion loses them for good. Extending the logical volume would buy time, not fix it.""",
        commands="""df -i                                          # inode use per filesystem
du --inodes -x --max-depth=2 /var | sort -n | tail     # where the entries are
ls -ld /var/spool/app/sessions                 # a huge directory size hints at many entries
find DIR -xdev -type f -mtime +7 | wc -l       # count before deleting
ionice -c3 find DIR -type f -mtime +7 -delete  # low priority cleanup
tune2fs -l /dev/vg/var | grep -i inode         # ext4 inode totals
xfs_info /var | grep imaxpct                   # XFS inode space limit""",
        failures=(
            ("bash: /usr/bin/rm: Argument list too long", "The glob expands to millions of names", "Delete through find with -delete"),
            ("The ext4 filesystem needs more inodes permanently", "tune2fs -l shows the fixed inode count", "Extend the filesystem, or rebuild it with a lower bytes-per-inode ratio"),
            ("Cleanup job runs but usage does not fall", "Compare the job's path and age filter with where files are created", "Correct the path or retention in the purge job"),
            ("Queue directories refill immediately after deletion", "Watch which process creates the files with auditd or lsof", "Stop or fix the producing process before cleaning again"),
        ),
        real="""Good monitoring alerts on inode use as well as bytes; node_exporter exposes both, and a Prometheus rule on `node_filesystem_files_free` catches it early. Applications that write one file per item are a design smell that the owning team should know about: a database, object store or Redis often fits better. Container hosts hit the same wall through many image layers, where `docker system prune` or the kubelet's image garbage collection applies, and `docker system df` shows what is reclaimable. Purge policies belong in Ansible so every host of that role cleans up the same way.""",
        quiz=(
            ("Can you add inodes to an existing ext4 filesystem without changing its size?", "No, the count is fixed when it is created", ("Yes, with tune2fs -i", "Yes, by remounting", "Yes, with chattr"), "Growing the filesystem adds some."),
            ("Why does find -delete succeed where rm * fails?", "find does not build one huge argument list", ("find bypasses permissions", "rm cannot delete small files", "find uses no inodes"), "It processes entries as it reads them."),
            ("Which command finds the directory holding the most files?", "du --inodes", ("du -h", "df -h", "lsblk -f"), "It counts entries instead of bytes."),
        ),
        machine="linux-inode-exhaustion",
        run=("df -h /var", "df -i /var"),
    ),
    "track-linux-unit-dependencies": Entry(
        explain="""The lesson repairs one chain. To debug any chain you need to separate four relationships that systemd keeps independent.

| Directive | Effect |
|---|---|
| `Wants=` | pull the other unit in; carry on if it fails |
| `Requires=` | pull it in; this unit fails to start if it fails and is stopped if it is explicitly stopped |
| `BindsTo=` | stronger: stop if the other unit disappears for any reason |
| `After=` / `Before=` | ordering only, no pulling in |

So `Requires=` normally comes with `After=`. `RequiresMountsFor=` adds both for the mounts behind a path, which stops a service writing into an empty mount point. `Condition...=` checks cause a unit to be skipped quietly, while `Assert...=` fail loudly.

#### Masked, disabled, static

Disabled means not linked to start at boot, but it can still be started or pulled in. Masked links the unit to `/dev/null`, so nothing can start it. Static units have no `[Install]` section and are started only by others.

#### Readiness

`After=` waits until systemd considers the other unit started. With `Type=simple` that is immediately after fork, not when the database accepts connections. Use a dependency that supports `Type=notify`, socket activation, or retry in the application. Retrying is the only approach that also works when the database is on another host.

#### Accounts

`User=` must resolve before the process runs (`status=217/USER`). Packages can declare accounts with `sysusers.d`, and `DynamicUser=yes` allocates a temporary one.""",
        diagram="""thumbgen.service
  Requires=redis-batch   -> pull in       (masked -> start fails)
  After=redis-batch      -> order         (without it: parallel start)
  User=svc-batch         -> NSS lookup    (missing -> 217/USER)
  RequiresMountsFor=/srv/batch -> srv-batch.mount first""",
        example="""**After a reboot the worker starts before its NFS share is mounted and writes reports to the local disk underneath.** Nothing errors, and the files vanish from view once the share mounts. Tie the unit to the path, then prove the dependency exists.

Illustrative output (not captured from a live system):

```bash
$ sudo systemctl edit worker.service      # add: [Unit] RequiresMountsFor=/srv/reports
$ systemctl list-dependencies worker.service | grep mount
● ├─-.mount
● ├─srv-reports.mount
$ systemctl show worker -p After --value | tr ' ' '\\n' | grep reports
srv-reports.mount
```

Also add `_netdev` to the NFS line in `/etc/fstab` so it is ordered after the network. Recover the misplaced files by stopping the worker, unmounting the share and looking in the now visible local directory. A monitoring check that the path is a mount point (`findmnt /srv/reports`) catches a recurrence that a disk usage graph would not.""",
        commands="""systemctl list-dependencies thumbgen                 # what it pulls in
systemctl list-dependencies --reverse redis-batch  # who depends on this
systemctl show thumbgen -p Requires -p Wants -p After -p User
systemctl is-enabled redis-batch                   # masked, disabled, enabled or static
systemd-analyze critical-chain thumbgen              # what delayed it at boot
systemd-analyze verify /etc/systemd/system/thumbgen.service
systemctl list-jobs                                # jobs waiting during a slow boot""",
        failures=(
            ("Failed to start: Unit redis-batch.service is masked", "systemctl is-enabled shows masked", "Unmask the unit after confirming why it was masked"),
            ("status=217/USER in systemctl status", "getent passwd for the User= value", "Create the missing service account"),
            ("The service fails at boot but starts fine by hand later", "journalctl -b shows it ran before its database or mount was ready", "Add ordering and requirement on the needed unit, with restart on failure"),
            ("Found ordering cycle in the journal and a unit is skipped", "systemd-analyze verify and read the cycle listed", "Remove the Before or After line that closes the loop"),
        ),
        real="""Unit files and drop-ins are shipped by packages or Ansible, with a `daemon-reload` handler, so dependencies are the same on every host. When someone masks a unit during an incident it should be in the ticket, or a later deploy fails mysteriously. Dependencies on things off the host, such as a database or an API, are handled by application retries and health checks, since systemd only knows local units. The same problem appears in Kubernetes, which has no startup ordering between Deployments and relies on readiness probes, init containers and retry logic.""",
        quiz=(
            ("Which directive controls start order?", "After=", ("Requires=", "Wants=", "WantedBy="), "Requirement directives do not order."),
            ("A disabled unit is listed in another unit's Requires=. What happens?", "It is started as a dependency", ("The start is refused", "It is skipped silently", "It becomes masked"), "Disabled only affects boot linking."),
            ("Why is After= not proof that a database accepts connections?", "A simple service counts as started as soon as it forks", ("After= is ignored for databases", "systemd waits only five milliseconds", "After= only applies to timers"), "Readiness needs notify support or retries."),
        ),
        machine="linux-unit-dependencies",
        run=("journalctl -u thumbgen",),
    ),
    "track-linux-cpu-limits": Entry(
        explain="""The lesson caps one service. Deciding **which** limit, and telling whether it helps, is the production skill.

cgroup v2 offers two CPU controls. `CPUQuota=` is bandwidth: the group may use so much CPU time per period, and is paused until the next period once spent. `50%` means half of one CPU; `200%` means two CPUs' worth. `CPUWeight=` (default 100) only matters when CPUs are contended, sharing time between sibling groups in proportion. `AllowedCPUs=` pins a unit to particular cores.

Quota protects neighbours predictably but wastes idle capacity and adds latency to bursty, threaded programs: many threads can spend the whole budget early in a period and then all wait. Weight keeps the machine busy and still protects important services under load. For background work, a low weight is often the better first choice.

#### Persistence

`systemctl set-property` applies immediately and writes a drop-in under `/etc/systemd/system.control/`; `--runtime` makes it last only until reboot. Configuration management may not know about that file, so move a lasting limit into the managed unit.

#### Throttling versus fault

A quota hides a runaway loop without fixing it. Profile the process (`perf top`, a language profiler or thread dumps) and give the owning team the evidence. If the CPU is burned in the kernel (`%sy`) or lost to the hypervisor (`%st`), a user-space quota is the wrong tool.""",
        diagram="""CPUQuota=50%  (period 100 ms)
  |####......|####......|####......|   runs 50 ms, throttled 50 ms, even if idle

CPUWeight: renderd=50 , api=400       only under contention
  renderd ~1/9 of CPU , api ~8/9      alone, either may use 100 percent""",
        example="""**After capping the renderer at 50 percent, its queue grows and users complain.** The cap protected the database but is now the bottleneck during quiet hours when the host is idle. Check the throttle counters, then switch to a weight, with a generous ceiling as a safety net.

Illustrative output (not captured from a live system):

```bash
$ cat /sys/fs/cgroup/system.slice/renderd.service/cpu.stat | grep -E 'nr_periods|nr_throttled'
nr_periods 36000
nr_throttled 35120
$ sudo systemctl set-property renderd CPUQuota=300% CPUWeight=20
$ systemctl show renderd -p CPUQuotaPerSecUSec -p CPUWeight
CPUQuotaPerSecUSec=3s
CPUWeight=20
```

Throttled in 35120 of 36000 periods means it wanted more CPU almost all the time. With weight 20 against the database's default 100 it yields under contention and runs freely on an idle eight-core host, up to three CPUs. Confirm with database latency over the next busy period, not only with renderer throughput.""",
        commands="""systemd-cgtop                                   # CPU by service, not by process
pidstat -u 1 5                                  # per-process CPU over time
top -H -p PID                                   # which threads are busy
cat /sys/fs/cgroup/system.slice/NAME.service/cpu.stat   # nr_throttled and throttled_usec
systemctl cat NAME                              # shows drop-ins written by set-property
sudo systemctl set-property --runtime NAME CPUQuota=100%   # trial until reboot
sudo perf top -p PID                            # where the cycles go""",
        failures=(
            ("Capped service has high latency while the host is idle", "cpu.stat shows nr_throttled rising", "Replace the tight quota with a lower weight and a higher ceiling"),
            ("The limit disappears after the next configuration run", "systemctl cat shows which drop-ins exist", "Define the limit in the unit file that automation manages"),
            ("set-property succeeds but a child keeps using full CPU", "systemctl status PID shows it belongs to another cgroup", "Apply the limit to the unit or slice that actually contains the process"),
            ("Load stays high although the capped unit uses little CPU", "ps for D state tasks and vmstat wa and st columns", "Investigate I/O wait or hypervisor contention instead of CPU caps"),
        ),
        real="""Shared hosts put batch work in its own slice with a low weight so it can never starve the request path, set in Ansible or the unit shipped with the application. Monitoring graphs throttled time next to latency, because a quiet CPU graph can hide heavy throttling. Kubernetes uses the same mechanisms: CPU limits become quota and requests influence weight, so a pod can be throttled while its node is idle. On VMware or cloud hosts, check steal or CPU ready time before blaming the guest.""",
        quiz=(
            ("What does CPUQuota=200% allow?", "Up to two CPUs' worth of time", ("Twice the clock speed", "200 threads", "All CPUs at double priority"), "Percentages are relative to one CPU."),
            ("When does CPUWeight have an effect?", "Only when groups compete for CPU", ("Only when the host is idle", "Only at boot", "Whenever memory is low"), "It is a proportional share."),
            ("A large nr_throttled value means", "the group often hit its quota and had to wait", ("the CPU is overheating", "processes were killed", "memory was swapped"), "It counts throttled periods."),
        ),
        machine="linux-cpu-limits",
        run=("ps aux --sort=-%cpu",),
    ),
    "track-linux-ssh-key-troubleshooting": Entry(
        explain="""Public key login is a conversation, and each half fails differently. The client offers a public key; the server looks for it in the account's authorised keys; if found, the client proves possession by signing data tied to this session. The private key never leaves the client (or its agent).

So a refusal can be on either side.

**Client:** the wrong key or user is offered, the private key file is too open and is ignored, or an agent offers many keys and the server disconnects with `Too many authentication failures` before reaching the right one. `ssh -vvv` shows which keys are offered; `IdentitiesOnly yes` restricts them.

**Server:** `StrictModes` rejects a home, `.ssh` or key file writable by others or owned by the wrong account; the SELinux label is wrong; `AllowUsers` or `AllowGroups` excludes the account; the account is expired or locked by PAM; or `AuthorizedKeysFile` points elsewhere. `sshd -T -C user=deploy,host=x,addr=10.0.0.5` prints the settings that apply to that user, including `Match` blocks.

#### Algorithms

Newer OpenSSH releases disable the SHA-1 `ssh-rsa` signature by default. An RSA key still works with `rsa-sha2-256` or `512`, but very old clients or servers may fail. Ed25519 avoids the issue. RHEL crypto policies can also restrict algorithms system-wide.

#### Host keys

`REMOTE HOST IDENTIFICATION HAS CHANGED` is the other direction: the server's identity differs from `known_hosts`. Verify why before removing the old entry.""",
        diagram="""client                                   server (sshd)
  offer public key  ------------------->  AllowGroups? account valid (PAM)?
                                          path modes / owner ok? (StrictModes)
                                          SELinux lets sshd read the file?
                    <-------------------  key listed: prove it
  sign with private key  -------------->  verify signature -> session""",
        example="""**A CI job can no longer log in after a server rebuild, though the key is present.** Run the client verbosely to see the offer, and read the server log at the same moment. Increasing the server's `LogLevel` to `VERBOSE` temporarily records key fingerprints.

Illustrative output (not captured from a live system):

```bash
$ ssh -v -o IdentitiesOnly=yes -i ci_key release@app01 true 2>&1 | grep -E 'Offering|denied'
debug1: Offering public key: ci_key ED25519 SHA256:Qm3x... explicit
release@app01: Permission denied (publickey).
$ sudo grep sshd /var/log/secure | tail -1
Mar 03 09:12:01 app01 sshd[5120]: Authentication refused: bad ownership or modes for directory /home/release
$ stat -c '%a %U %n' /home/release
775 deploy /home/release
$ sudo chmod 755 /home/release
```

The key was never the problem: the rebuild script created the home directory group-writable. Fix the script too, or the next rebuild brings it back. Compare fingerprints with `ssh-keygen -lf` when you suspect the wrong key.""",
        commands="""ssh -vvv user@host                      # which keys are offered and which methods remain
ssh-keygen -lf ~/.ssh/id_ed25519.pub     # fingerprint to compare with the server
ssh-keygen -lf /home/release/.ssh/authorized_keys   # a broken line is not listed
sudo sshd -T -C user=deploy,host=app01,addr=10.0.0.5 | grep -Ei 'authorizedkeys|allow|pubkey'
sudo journalctl -u sshd --since "10 min ago"
ssh-add -l                               # keys the agent will offer
ssh-keygen -R app01                      # remove an old host key after verifying the change""",
        failures=(
            ("Received disconnect: Too many authentication failures", "ssh -v shows many agent keys offered", "Set IdentitiesOnly and name the right identity file"),
            ("WARNING: UNPROTECTED PRIVATE KEY FILE!", "ls -l the private key on the client", "Set the private key to mode 600"),
            ("User not allowed because none of user's groups are listed in AllowGroups", "id the user and sshd -T for allowgroups", "Add the account to a permitted group"),
            ("REMOTE HOST IDENTIFICATION HAS CHANGED", "Compare the server's host key fingerprint through the console", "Remove the old known_hosts entry only after verifying the new key"),
        ),
        real="""Static keys pile up: nobody knows whose line 14 is. Mature estates manage `authorized_keys` from Ansible or a directory (SSSD can serve keys from IdM or AD), or issue short-lived SSH certificates from a CA such as HashiCorp Vault, which removes per-host key files. CI systems hold private keys in their secret store with a dedicated, restricted account, and `from=` or `command=` options narrow what a key can do. Rotation and offboarding are tracked by fingerprint, and authentication failures feed the SIEM.""",
        quiz=(
            ("Where is the reason for a StrictModes refusal recorded?", "In the server's authentication log", ("In the client's known_hosts", "In the private key file", "In DNS"), "The client only sees a generic denial."),
            ("Why can an agent cause Too many authentication failures?", "Each offered key counts as an attempt", ("The agent corrupts keys", "It changes the host key", "It disables public key auth"), "IdentitiesOnly limits the offers."),
            ("What leaves the client during public key authentication?", "A signature, never the private key", ("The private key, encrypted", "The passphrase", "The known_hosts file"), "The server verifies with the public key."),
        ),
        machine="linux-ssh-key-troubleshooting",
        run=("ls -ld /home/release /home/release/.ssh", "ls -lZ /home/release/.ssh/authorized_keys"),
    ),
    "track-linux-sshd-hardening": Entry(
        explain="""The lesson applies a baseline to one broken server. Rolling it across a fleet raises different questions: who still depends on the old settings, and how to change without losing access.

#### How the configuration is evaluated

For most keywords sshd uses the **first** value it reads. On RHEL 9 the main file includes `/etc/ssh/sshd_config.d/*.conf` near the top, so drop-ins override later lines in the main file, and a low-numbered file beats a higher one. `Match` blocks then override per user, group or address. Only `sshd -T` (with `-C` for a match context) shows the truth.

#### Measure before restricting

Before disabling passwords or root login, read the logs for `Accepted password` and root sessions over several weeks. Backup software, monitoring and old automation are the usual dependants.

#### Choices

`PermitRootLogin prohibit-password` still allows root keys; `no` forbids root over SSH. `AuthenticationMethods publickey,keyboard-interactive` requires two factors when PAM is set up for it. Forwarding options (`AllowTcpForwarding`, `AllowAgentForwarding`) limit pivoting, though a user with a shell can often find other ways. Ciphers and MACs on RHEL come from system crypto policies, so change the policy instead of listing algorithms in sshd.

#### Changing safely

Validate with `sshd -t`, reload rather than restart, keep the existing session, open a second one, and have console access. Changing the port reduces log noise but is not a security control, and needs SELinux and firewall changes.""",
        diagram="""sshd_config
  Include sshd_config.d/*.conf     00-x.conf  -> first value wins
                                   10-hardening.conf
  ... remaining main file lines    (ignored if already set)
  Match Group sftponly             overrides for matching sessions only""",
        example="""**Disable password logins across 200 hosts.** First count who still uses them, fix those, then roll out in batches with validation, and confirm each batch with a fresh connection.

Illustrative output (not captured from a live system):

```bash
$ sudo grep -h 'Accepted password' /var/log/secure* | awk '{print $9}' | sort | uniq -c
     14 alice
    980 svc-backup
```

`svc-backup` logs in with a password nightly. Give it a key, confirm the next run uses it, and help `alice` set one up. Then deploy the drop-in with Ansible:

```yaml
- ansible.builtin.copy:
    dest: /etc/ssh/sshd_config.d/10-hardening.conf
    content: "PasswordAuthentication no\\nPermitRootLogin no\\n"
    mode: "0600"
    validate: /usr/sbin/sshd -t -f %s
  notify: Reload sshd
```

Use `serial` so a mistake stops after a few hosts. `validate` checks that file alone, so follow with a full `sshd -t` and check `sshd -T`: cloud images often ship an earlier-numbered drop-in that enables passwords and silently wins over yours.""",
        commands="""sudo sshd -t && echo syntax-ok                 # whole configuration
sudo sshd -T | grep -Ei 'passwordauthentication|permitrootlogin|maxauthtries'
grep -rn PasswordAuthentication /etc/ssh/       # every file that sets it
sudo sshd -T -C user=alice,host=app01,addr=10.0.0.5   # effective Match result
ssh -o PubkeyAuthentication=no alice@app01      # should now be refused
update-crypto-policies --show                   # system algorithm policy on RHEL
sudo grep 'Accepted' /var/log/secure | tail     # who still logs in and how""",
        failures=(
            ("PasswordAuthentication no is set but passwords still work", "grep every drop-in and compare with sshd -T", "Remove or out-order the earlier file that enables it"),
            ("Scheduled backups fail after the rollout", "secure log shows the backup account refused", "Give the automation account a key before enforcing"),
            ("sshd will not start after adding a Match block", "sshd -t reports a directive not allowed within Match", "Move global settings above the first Match block"),
            ("Old appliance can no longer connect with no matching host key type found", "ssh -vvv shows the algorithms each side offers", "Upgrade the client, or add a narrow, documented crypto exception"),
        ),
        real="""SSH baselines come from CIS or STIG, are applied by Ansible, and are verified by OpenSCAP or a scanner that reports drift. Access normally goes through a bastion or access proxy with multi-factor tied to the identity provider, with server firewalls allowing SSH only from it. Session logs go to the SIEM. A tested break-glass path (BMC, cloud serial console or a vaulted local account) is part of the change plan, because the one time an identity provider fails is when you need to get in.""",
        quiz=(
            ("Why can your PasswordAuthentication no be ineffective?", "An earlier file already set the value", ("sshd reads only the last file", "Drop-ins apply only to root", "Passwords ignore sshd"), "The first value wins."),
            ("Which command shows the configuration sshd will actually use?", "sshd -T", ("sshd -t", "cat sshd_config", "ssh -V"), "-t only tests syntax."),
            ("What should remain open while you reload sshd?", "An existing session, plus console access", ("The firewall panic mode", "A root password prompt on port 80", "A second sshd on the same port"), "You need a way to revert."),
        ),
        machine="linux-sshd-hardening",
        run=("ls /etc/ssh/sshd_config.d",),
    ),
    "track-linux-production-handover": Entry(
        explain="""Handover is where a server changes from somebody's project into a service others must operate at night. The test is not "it works now" but "it still works after a reboot, and a stranger can run it".

#### What must be true

- **Starts by itself:** services enabled, mounts in `fstab`, firewall rules permanent, sysctl settings in files. A real reboot is the only full proof.
- **Recoverable:** backups scheduled, stored off the host, and restored at least once. The business has agreed how much data may be lost and how long recovery may take.
- **Observable:** metrics, logs and alerts arriving centrally, with an alert that was deliberately triggered to prove it pages someone.
- **Secure:** patched, hardened, accounts from the directory, no leftover personal keys, test users or default passwords, certificates with known expiry dates.
- **Documented:** purpose, owner, dependencies, ports, runbook, escalation.
- **Reproducible:** the build exists as code. If it was configured by hand, that is the first thing to fix, since the next server or a disaster needs it.

#### Evidence over assertion

A checklist with ticked boxes proves little. Attach the command output, the restore log and the monitoring screenshot. The receiving team should be able to refuse the handover, and known gaps should be listed with owners and dates rather than hidden.

#### Capacity

Record current CPU, memory and disk use and the growth rate, so the first capacity alert is not a surprise.""",
        diagram="""build (code) -> configure -> REBOOT -> verify -> restore test -> monitoring test
                                          |
                          accept by operations? -- no --> gaps with owner and date
                                          | yes
                                       in service: runbook, on-call, backups, patching""",
        example="""**Reboot test before accepting a server.** Record what is running and listening, reboot, record again and compare. Differences are exactly the things that would have paged someone after the next patch window.

Illustrative output (not captured from a live system):

```bash
$ systemctl list-units --type=service --state=running --no-legend | awk '{print $1}' > /root/before.txt
$ sudo reboot
$ systemctl list-units --type=service --state=running --no-legend | awk '{print $1}' > /root/after.txt
$ diff /root/before.txt /root/after.txt
7d6
< orders-worker.service
$ systemctl is-enabled orders-worker
disabled
$ sudo systemctl enable --now orders-worker
```

The worker had been started by hand during testing. Enable it, then reboot again, because a fix that was not tested by a reboot is another assumption. Also compare `ss -tlnH`, `findmnt` and `firewall-cmd --list-all` the same way.""",
        commands="""systemctl list-unit-files --state=enabled      # what will come back
systemctl --failed                             # must be empty
findmnt --verify; findmnt -t xfs,ext4,nfs4     # mounts and fstab sanity
sysctl --system                                # load all persisted kernel settings
firewall-cmd --permanent --list-all            # rules that survive
chage -l root; getent passwd | awk -F: '$3>=1000'   # accounts to justify
openssl x509 -enddate -noout -in /etc/pki/tls/certs/app.crt   # certificate expiry
tar -xzf /root/app.tgz -C /tmp/restore-test    # restore, not only list (create the directory first)""",
        failures=(
            ("Service missing after the first reboot", "systemctl is-enabled for the unit", "Enable the unit and repeat the reboot test"),
            ("The backup exists but cannot restore the application", "Perform a restore into an empty location and start the app", "Include the missing data, such as a database dump or keys, in the backup"),
            ("No alert arrives when the service is stopped on purpose", "Check the target in monitoring and the alert routing", "Register the host and route its alerts to the owning team"),
            ("TLS fails months later with certificate has expired", "openssl x509 -enddate on the certificate", "Automate renewal and alert well before expiry"),
        ),
        real="""Larger organisations call this operational readiness. Terraform or a VMware template creates the host, Ansible configures it, the CMDB records owner and criticality, Prometheus or the monitoring suite discovers it, the backup team adds it to a policy, and the change record links all of it. A CI pipeline can run the readiness checks automatically and block promotion on failures. The most common gaps found later are untested restores, certificates nobody owns, and settings applied live but never written to code.""",
        quiz=(
            ("What is the strongest proof that a server survives restarts?", "Rebooting it and comparing state before and after", ("Reading the unit files", "Checking services are active now", "Asking the builder"), "Only a boot exercises the whole chain."),
            ("Why keep backups off the host?", "Losing the host must not lose the backup", ("tar cannot write locally", "Local files are not restorable", "It improves service speed"), "Both would fail together."),
            ("sysctl -w changes a value. Is it persistent?", "No, it also needs a file under /etc/sysctl.d", ("Yes, immediately", "Only for root", "Only after reload of firewalld"), "Runtime values reset at boot."),
        ),
        machine="linux-production-handover",
        run=("systemctl cat orders", "ls -l /opt/orders"),
    ),
    "track-linux-incident-response-host": Entry(
        explain="""The lesson removes a known set of footholds. A real intrusion is different: you do not know the full set, and tools on the host may lie. Response follows a sequence: prepare, identify, contain, eradicate, recover, learn.

#### Contain without destroying

Isolate at the network (security group, switch port, hypervisor) rather than powering off, which loses memory contents. Then capture volatile data first: processes, network connections, logged-in users, loaded modules, and if the security team requires it a memory image; after that disk snapshots. Record commands and times, keep hashes of collected files, and do not tidy up.

#### Do not trust the host

A replaced binary or a kernel rootkit can hide files and processes. `rpm -V` depends on the local database, which root can alter. Stronger evidence comes from a disk image examined on a clean system, network logs and logs already forwarded elsewhere.

#### Persistence hides in many places

cron directories and user crontabs, systemd services and timers, shell profiles, `authorized_keys`, new accounts and UID 0 entries, sudoers files, PAM configuration, `/etc/ld.so.preload`, and kernel modules.

#### Eradicate and recover

After a root compromise, rebuild from a trusted image and restore data, not binaries. Rotate every credential the host held or saw: keys, tokens, database passwords. Find how they got in and close it, or the new server is compromised the same way. Legal and privacy teams decide on notification.""",
        diagram="""detect -> declare -> isolate network (keep powered on)
                        |
   collect: processes, sockets, users, memory -> disk snapshot -> central logs
                        |
   scope: same indicators on other hosts?
                        |
   rebuild from image -> rotate secrets -> fix entry point -> watch for return""",
        example="""**An EDR alert shows an outbound connection from a web server to an unknown address.** Containment is approved. Before touching anything, save the volatile state to separate storage.

Illustrative output (not captured from a live system):

```bash
$ sudo ss -tnp state established | grep -v 10.0.
0      0      10.0.1.15:48122   198.51.100.77:443   users:(("kworkerd",pid=3981,fd=3))
$ sudo ls -l /proc/3981/exe
lrwxrwxrwx. 1 root root 0 Mar  3 04:10 /proc/3981/exe -> /dev/shm/.x/kworkerd (deleted)
$ sudo cp /proc/3981/exe /mnt/evidence/3981.bin && sha256sum /mnt/evidence/3981.bin
9f2c...  /mnt/evidence/3981.bin
```

A "kernel worker" with a user-space binary in `/dev/shm`, already deleted, is not a kernel thread. `/proc/PID/exe` still lets you recover it while the process lives, which is why you do not kill it first. Search the fleet's logs for the same address and hash: the question is no longer only about this host.""",
        commands="""ps -eo pid,ppid,user,lstart,cmd --sort=lstart        # recently started processes
ss -tunap                                             # connections with processes
last -Faiw | head; lastb | head                       # logins and failures
awk -F: '$3==0' /etc/passwd                           # every UID 0 account
systemctl list-timers --all; ls -la /etc/cron* /var/spool/cron
find /etc /usr/local /tmp /dev/shm -xdev -mtime -7 -type f -ls   # recent changes
cat /etc/ld.so.preload 2>/dev/null                    # unexpected preload is a red flag
rpm -Va 2>/dev/null | grep -v ' c '                   # changed non-config package files""",
        failures=(
            ("The attacker's access returns after cleanup", "Search every persistence location and authentication log again", "Rebuild the host from a trusted image and rotate its credentials"),
            ("Logs on the host have gaps for the period of interest", "Compare with the central log store", "Forward logs off the host continuously and use that copy"),
            ("Evidence was lost because the server was rebooted", "Check uptime and the incident timeline", "Make network isolation the documented containment step"),
            ("A second server is found compromised days later", "Search all hosts for the same addresses, hashes, keys and accounts", "Scope the whole estate with the indicators before closing"),
        ),
        real="""A security operations team runs this with an incident commander, using EDR and SIEM data rather than one admin's shell. The platform team isolates through vSphere or cloud APIs and takes snapshots, identity teams disable accounts and rotate secrets in the vault, and Terraform and Ansible make rebuilding quick, which is what makes "rebuild, do not clean" practical. Chain of custody matters if the case goes legal. Afterwards the entry point (an unpatched service, a leaked key, an exposed port) becomes a fleet-wide control with a scanner check.""",
        quiz=(
            ("Why isolate rather than power off a compromised host?", "Memory evidence is kept while communication is cut", ("Powering off spreads malware", "Snapshots need the network", "Logs are deleted on shutdown only"), "Volatile data disappears with power."),
            ("Why is rpm -V not conclusive after a root compromise?", "Root can alter the package database it compares against", ("It only checks config files", "It runs without permissions", "It ignores binaries"), "Verify from a trusted system."),
            ("After a root-level compromise the sound recovery is to", "rebuild from a trusted image and rotate secrets", ("delete the suspicious file and monitor", "change the root password only", "reinstall one package"), "Unknown footholds may remain."),
        ),
        machine="linux-incident-response-host",
        run=("cat /etc/cron.d/logsync", "cat /root/.ssh/authorized_keys"),
    ),
    "track-linux-internal-ca-trust": Entry(
        explain="""Installing a root certificate solves the common case. The rest of the problem is understanding the chain and which trust store each program reads.

A server presents its **leaf** certificate and should also send the **intermediate** certificates. The client builds a path to a **root** it already trusts, then checks validity dates and that the requested name appears in the Subject Alternative Name list. So there are four different failures: unknown issuer, missing intermediate, expired or not yet valid (check the clock), and name mismatch. Only the first is fixed by installing your root.

#### Trust stores are not all the same

On RHEL, `update-ca-trust` builds bundles used by OpenSSL, GnuTLS and NSS applications; Debian and Ubuntu use `/usr/local/share/ca-certificates` with `update-ca-certificates`. Java uses its own truststore (on RHEL packages it is linked to the system bundle, a vendor JDK may not be). Python `requests` uses the `certifi` bundle unless told otherwise, Node accepts `NODE_EXTRA_CA_CERTS`, and containers carry their own store from the image. Long-running processes may need a restart to reread the bundle.

#### Risk

A trusted root can vouch for **any** name, so adding one is a security decision: verify its fingerprint through a separate channel. Protect the CA private key (offline root, issuing intermediate), and plan rotation by distributing the new root well before issuing from it.""",
        diagram="""corp root CA (offline)          <- client trust store must contain this
   |
issuing intermediate CA         <- server must SEND this
   |
leaf: repo.corp.example         <- SAN must match the name, dates must be valid""",
        example="""**The root is installed, yet `curl` still reports `unable to get local issuer certificate` for one service.** Look at what the server actually sends before touching the client again.

Illustrative output (not captured from a live system):

```bash
$ openssl s_client -connect api.corp.example:443 -servername api.corp.example </dev/null 2>/dev/null | grep -E '^ [0-9] s:|^   i:|Verify return'
 0 s:CN = api.corp.example
   i:CN = Corp Issuing CA
Verify return code: 21 (unable to verify the first certificate)
```

Only one certificate arrived, and it was issued by an intermediate the client does not have. The fix is on the **server**: configure the full chain (leaf followed by intermediate), for nginx in the file named by `ssl_certificate`, and reload. Adding the intermediate to every client would work for your hosts and leave every other client broken. Rerun the command and expect two certificates and `Verify return code: 0 (ok)`. Browsers sometimes hide this fault because they cache or fetch intermediates.""",
        commands="""openssl s_client -connect host:443 -servername host -showcerts </dev/null   # what is sent
openssl x509 -in cert.pem -noout -subject -issuer -enddate -ext subjectAltName
openssl x509 -in northwind-root-ca.crt -noout -fingerprint -sha256   # verify before trusting
openssl verify -CAfile root.pem -untrusted intermediate.pem leaf.pem
sudo update-ca-trust extract                    # RHEL: rebuild bundles
trust list | grep -i -B2 -A2 'corp'             # confirm the anchor is present
REQUESTS_CA_BUNDLE=/etc/pki/tls/certs/ca-bundle.crt python3 app.py   # Python requests""",
        failures=(
            ("curl works but a Python or Java application still fails verification", "Find which trust store that runtime reads", "Point the runtime at the system bundle or import into its own store"),
            ("Verify return code 21, unable to verify the first certificate", "openssl s_client shows only the leaf being sent", "Configure the server to send the intermediate certificate"),
            ("no alternative certificate subject name matches target host name", "Read the subjectAltName of the served certificate", "Reissue the certificate with the requested name in the SAN"),
            ("certificate is not yet valid on one client only", "Compare date on that host with the certificate dates", "Synchronise the client clock with chronyd"),
        ),
        real="""The CA is usually Active Directory Certificate Services, HashiCorp Vault PKI or a commercial private CA, and the root is pushed by Ansible and baked into VM and container base images, so CI runners, Kubernetes nodes and proxies all trust internal registries and repositories from the first boot. Certificates are issued and renewed automatically where possible (ACME or cert-manager in Kubernetes), and monitoring probes expiry dates. TLS-inspecting proxies rely on the same mechanism, which is why pip, git and Docker often fail first behind them. Disabling verification with `-k` or `verify=False` should be rejected in code review.""",
        quiz=(
            ("The server sends only its leaf certificate. Where is the fix?", "On the server, by adding the intermediate to its chain", ("On each client, by disabling checks", "In DNS, by adding a record", "On the client clock"), "Servers should send the intermediates."),
            ("Why verify a root's fingerprint before installing it?", "A trusted root can vouch for any name", ("It changes the hostname", "It speeds TLS", "OpenSSL requires it to parse"), "A wrong root enables interception."),
            ("Why might an application ignore the system trust store?", "Its runtime ships a separate bundle", ("Applications never use certificates", "update-ca-trust only affects browsers", "The root must be in /root"), "Java, Python and Node may differ."),
        ),
        machine="linux-internal-ca-trust",
        run=("ls /root/northwind-root-ca.crt",),
    ),
}
