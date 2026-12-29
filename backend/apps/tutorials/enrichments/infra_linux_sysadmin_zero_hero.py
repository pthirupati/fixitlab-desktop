"""Linux Sysadmin: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "linux-sysadmin-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-shell-navigation-and-file-hierarchy": Entry(
        explain="""Linux presents one tree starting at `/`. Disks, network shares and virtual filesystems are all attached somewhere inside it, so there are no drive letters. Knowing what each branch is for tells you where to look on a server you have never seen.

| Path | What lives there |
|---|---|
| `/etc` | configuration for this host |
| `/var` | data that grows: logs, spools, databases |
| `/usr` | installed programs and libraries |
| `/opt`, `/srv` | add-on software, data served by this host |
| `/home`, `/root` | user homes and the root user's home |
| `/tmp`, `/run` | temporary files; runtime state cleared at boot |
| `/proc`, `/sys`, `/dev` | kernel views of processes, hardware and devices |

`/proc` and `/sys` are not on disk: reading `/proc/meminfo` asks the kernel at that moment.

#### Names, links and descriptors

A directory maps names to inodes; the inode holds the metadata and points to the data. A hard link is a second name for the same inode and cannot cross filesystems. A symbolic link stores a path, can cross filesystems and can dangle when the target moves. This explains a common surprise: renaming a log does not stop a daemon writing to it, because it holds the inode open.

#### Moving efficiently

Tab completes names, `Ctrl-R` searches history, `cd -` returns to the previous directory and `$(...)` inserts a command's output. `find` searches the live tree by name, age, size and owner; `locate` searches a database that may be out of date.""",
        diagram="""/
|-- etc/     config            |-- proc/  kernel: processes   (virtual)
|-- var/     logs, spools      |-- sys/   kernel: devices     (virtual)
|-- usr/     programs          |-- dev/   device nodes
|-- home/    users             |-- run/   runtime state       (memory)
|-- opt/     vendor software   `-- mnt/data  <- another filesystem mounted here""",
        example="""**You inherit a server running "some billing application" with no documentation.** Work from the running process outward: find it, read its working directory and binary through `/proc`, then find the unit and configuration that started it. This takes two minutes and beats guessing directory names.

Illustrative output (not captured from a live system):

```bash
$ pgrep -af billing
1482 /opt/billing/bin/billingd --config /etc/billing/app.yml
$ sudo ls -l /proc/1482/cwd /proc/1482/exe
lrwxrwxrwx. 1 root root 0 Mar  3 10:00 /proc/1482/cwd -> /srv/billing
lrwxrwxrwx. 1 root root 0 Mar  3 10:00 /proc/1482/exe -> /opt/billing/bin/billingd
$ systemctl status 1482 | head -2
● billing.service - Billing daemon
     Loaded: loaded (/etc/systemd/system/billing.service; enabled; preset: disabled)
```

You now know the program (`/opt`), its configuration (`/etc`), its data (`/srv`) and how it starts. `sudo ls -l /proc/1482/fd` would also show which log files it has open. Write these four paths into the handover notes.""",
        commands="""ls -lah; ls -li file                      # details; -i shows the inode number
stat file                                 # size, inode, link count and three timestamps
find /var -xdev -type f -size +500M       # large files without crossing filesystems
find /etc -newer /var/log/lastlog         # files changed after a reference file
ln -s /opt/app-2.4 /opt/app               # version switch through a symlink
readlink -f /usr/bin/python3              # follow links to the real file
df -h /var; findmnt /var                  # which filesystem a path really lives on
man hier                                  # the hierarchy documented on the host""",
        failures=(
            ("bash: cd: /srv/App: No such file or directory", "ls the parent; names are case sensitive", "Use the exact case of the name, with Tab completion"),
            ("A symlink shows in colour as broken and opening it fails", "ls -l shows the target path; test whether it exists", "Recreate the link to the current target with ln -sfn"),
            ("A rotated log stays empty while the old file keeps growing", "lsof on the old file shows the daemon still holds it", "Signal or reload the daemon so it reopens its log"),
            ("find: paths must precede expression", "The shell expanded an unquoted pattern before find ran", "Quote the pattern given to -name"),
        ),
        real="""Consistent layout is what makes automation possible. Packages from dnf or apt put files where the hierarchy says, Ansible templates into `/etc`, backup jobs select `/etc`, `/var/lib` and `/srv`, and log shippers read `/var/log`. Teams often deploy releases into `/opt/app-<version>` and repoint a symlink, so rollback is one command. Separate filesystems for `/var`, `/var/log` and `/tmp` are standard in hardened builds so one cannot fill the root disk. Containers follow the same tree inside their image, with configuration mounted in from Kubernetes ConfigMaps and data from volumes.""",
        quiz=(
            ("Where would you look first for this host's configuration?", "/etc", ("/usr/bin", "/proc", "/dev"), "Host-specific configuration lives in /etc."),
            ("Why can a daemon keep writing to a log after it is renamed?", "It holds the open inode, not the file name", ("Rename copies the file", "The kernel caches names for a day", "Logs ignore rename"), "Names are only directory entries."),
            ("What is true of a hard link?", "It is another name for the same inode on one filesystem", ("It stores a path to the target", "It can cross filesystems", "It breaks when the first name is deleted"), "The data stays while any name remains."),
        ),
        machine="linux-find-your-way",
        run=("ls -la /srv/handover",),
    ),
    _P + "02-users-groups-and-permissions": Entry(
        explain="""Every person and service on a server should have its own identity, so that access can be granted, removed and traced. Three kinds exist in practice: `root` (UID 0, not limited by file modes), system accounts that run services and cannot log in, and human accounts. On RHEL, regular users start at UID 1000.

#### The account lifecycle

A joiner needs an account, group memberships and a way to authenticate, preferably an SSH public key. A mover changes groups, and old ones must be removed, or access piles up. A leaver must lose every path in: password, keys, sessions, cron jobs and any shared secret they knew. `userdel` alone does not end running processes, and without cleanup the files remain owned by a number that may later be reused.

#### Reading a mode

`rwxr-x---` is three groups of three: owner, group, others. In octal, read is 4, write 2, execute 1, so that is `750`. Choose the narrowest mode that works: `640` for a config containing a password, readable by the service group; `600` for a private key; `755` for a directory everyone may traverse.

#### Least privilege

Do not solve access errors with `777`, which lets any account on the host, including a compromised service, replace the file. Add a group, or an ACL for one extra user. Give administrative actions through `sudo` rules rather than the root password, so each action is logged against a person.""",
        diagram="""joiner -> account + groups + SSH key ---> access
mover  -> add new group, REMOVE old group
leaver -> expire account, remove keys, stop processes and cron, reassign files

file check:  owner? -> owner bits | in group? -> group bits | else -> other bits""",
        example="""**A contractor, `rkumar`, finishes today.** Disable first and delete later: investigation or handover may need the files. Expiring the account blocks password and key logins through PAM, then end any live sessions and check for scheduled jobs.

Illustrative output (not captured from a live system):

```bash
$ sudo usermod -L -e 1 rkumar
$ sudo chage -l rkumar | grep 'Account expires'
Account expires                                         : Jan 02, 1970
$ pgrep -u rkumar -a
2211 sshd: rkumar@pts/1
$ sudo pkill -KILL -u rkumar
$ sudo crontab -l -u rkumar
no crontab for rkumar
$ sudo find / -xdev -user rkumar -type f | head -2
/srv/reports/q1-draft.xlsx
/home/rkumar/.ssh/authorized_keys
```

Hand the report file to its new owner with `chown`. Also check shared accounts: if `rkumar`'s key is listed in `/home/deploy/.ssh/authorized_keys`, expiring the personal account changes nothing there.""",
        commands="""sudo useradd -m -c 'R Kumar' -G developers rkumar   # account with home directory
sudo install -d -m 700 -o rkumar -g rkumar /home/rkumar/.ssh
getent group developers                  # who is in the group now
lastlog -u rkumar; last rkumar | head    # recent logins
sudo gpasswd -d rkumar developers        # remove from one group
sudo useradd -r -s /sbin/nologin appsvc  # service account without a login shell
sudo grep -rl 'rkumar@' /home/*/.ssh /root/.ssh 2>/dev/null   # keys left in other accounts""",
        failures=(
            ("useradd: user 'rkumar' already exists", "getent passwd rkumar shows whether it is local or from a directory", "Reuse or rename the account after confirming whose it is"),
            ("userdel: user rkumar is currently used by process 2211", "pgrep -u rkumar -a", "Stop the user's processes before removing the account"),
            ("Service cannot read its own config after hardening", "sudo -u the service account test -r on the file", "Give the service group read access with mode 640"),
            ("A departed user still reaches the host through a shared account", "Search authorized_keys in every account for the key", "Remove the key from each shared account's authorized_keys"),
        ),
        real="""In most companies HR raises the joiner or leaver event, the identity provider or Active Directory changes the account, and Linux hosts follow through SSSD, so one disable covers hundreds of servers. What the directory does not cover is where audits find problems: local accounts, keys in `authorized_keys`, service passwords and cloud console users. Ansible manages the local ones with `ansible.builtin.user` and `ansible.posix.authorized_key` using `state: absent` for leavers. A privileged access tool or SSH certificates with short lifetimes remove the need to chase keys at all, and quarterly access reviews compare group membership with job roles.""",
        quiz=(
            ("What is the safest first step when someone leaves?", "Expire the account and remove their keys", ("Delete their home directory", "Change every file to 777", "Reboot the servers"), "Disable access first, clean up after review."),
            ("Which mode fits a config holding a password that the service group must read?", "640", ("777", "644", "600"), "Owner writes, group reads, others nothing."),
            ("Why give a service account the shell /sbin/nologin?", "Nobody can open an interactive session with it", ("The service runs faster", "It grants root rights", "It hides the process from ps"), "The service still runs under its UID."),
        ),
        machine="linux-users-groups",
        run=("id sam",),
    ),
    _P + "03-package-managers-and-services": Entry(
        explain="""A package is files plus metadata: version, dependencies, checksums, signature and scripts. The package manager resolves dependencies against configured repositories and records everything in a local database, which is how you can later ask who owns a file or whether it was altered.

The two families are RPM based (`rpm` underneath, `dnf` on top: RHEL, Fedora, Rocky, Alma) and Debian based (`dpkg` underneath, `apt` on top: Debian, Ubuntu). `apt update` refreshes the index and `apt upgrade` installs; `dnf upgrade` does both. Repository metadata and packages are signed, and turning signature checking off to get past an error removes the protection against a tampered mirror.

#### From package to running service

Installing does not always start anything. RHEL packages generally leave a new service stopped and disabled; Debian and Ubuntu packages usually start it at install. Enable and start are separate acts, and the firewall is a third.

#### Updates and configuration files

When an update ships a new version of a config file you edited, RPM keeps yours and writes the new one as `.rpmnew` (or saves yours as `.rpmsave`, depending on the package). Debian asks which to keep. A process keeps using the old library in memory until restarted, so patching without restarting leaves the vulnerability running.

#### Control

Pin or lock versions that must not drift, keep an internal mirror so all environments install identical builds, and use `dnf history` to see and, where the old packages are still available, undo a transaction.""",
        diagram="""vendor repo --mirror--> internal repo (Satellite / Artifactory / aptly)
                              |  signed metadata + packages
                          dnf / apt  -> resolve deps -> verify signature
                              |
              rpm / dpkg database + files in /usr, /etc + unit file
                              |
                  systemctl enable --now -> firewall -> health check""",
        example="""**A library has a security fix. Is the host safe after `dnf upgrade`?** Not until everything that loaded the old copy has restarted. Apply the security updates, then ask which processes still use deleted files, and restart those services in a planned order.

Illustrative output (not captured from a live system):

```bash
$ sudo dnf upgrade --security -y
Upgraded:
  openssl-1:3.0.7-28.el9_4.x86_64   openssl-libs-1:3.0.7-28.el9_4.x86_64
Complete!
$ sudo needs-restarting -s
sshd.service
nginx.service
$ sudo systemctl restart nginx sshd
$ sudo needs-restarting -s
$
```

The second, empty result is the evidence. `needs-restarting -r` also reports whether a reboot is required, as for a new kernel or glibc. Keep your current SSH session open while restarting `sshd` and test a new login.""",
        commands="""dnf repolist                               # enabled repositories
dnf info nginx; dnf list --installed nginx  # available and installed version
rpm -qf /etc/nginx/nginx.conf              # which package owns a file
rpm -V nginx                               # files changed since installation
dnf history; dnf history info last         # what changed and when
dnf updateinfo list security               # pending security advisories
apt-cache policy nginx                     # Debian family: candidate and source
systemctl list-unit-files --state=enabled  # what will start at boot""",
        failures=(
            ("Error: Failed to download metadata for repo", "curl the repository URL; check proxy, DNS, clock and subscription", "Restore access to the repository or its subscription"),
            ("GPG check FAILED", "Compare the package source and imported keys with the vendor documentation", "Import the correct vendor key from a trusted source"),
            ("Problem: nothing provides libfoo.so needed by the package", "dnf provides for the library and dnf repolist", "Enable the repository that supplies the missing dependency"),
            ("Vulnerability scanner still flags the service after patching", "needs-restarting -s lists processes on old libraries", "Restart the listed services or reboot the host"),
        ),
        real="""Production hosts rarely install straight from the internet. Red Hat Satellite, Artifactory or a mirrored repository publishes a tested snapshot, promoted from development to production, so every host gets identical versions. Ansible's `dnf` or `apt` module applies them in batches and a handler restarts services. Vulnerability scanners open tickets that are closed by the advisory and the restart, not the install alone. Container images are rebuilt from patched base images in CI and redeployed; nobody runs `dnf upgrade` inside a running container. Monitoring watches the services through each batch and stops the rollout on failures.""",
        quiz=(
            ("A library was upgraded but a service was not restarted. What is it using?", "The old library still mapped in memory", ("The new library automatically", "No library at all", "A copy from the repository"), "Processes keep what they loaded."),
            ("On RHEL, what is usually true right after installing a service package?", "The service is neither running nor enabled", ("It is running and enabled", "The firewall port is opened", "A reboot is mandatory"), "Start and enable it deliberately."),
            ("Which command tells you which package owns a file?", "rpm -qf /path", ("rpm -ql /path", "dnf history", "rpm -V /path"), "-qf queries by file."),
        ),
        machine="rhel-packages-and-services",
        run=("cat /etc/redhat-release", "dnf repolist"),
    ),
    _P + "04-processes-signals-and-systemd": Entry(
        explain="""Every program you run becomes a process with a PID and a parent. The parent is expected to collect the child's exit status; until it does, the finished child is a zombie, holding only a table entry. If the parent dies first, the child is adopted (by PID 1 or a designated subreaper).

#### Foreground, background and terminals

`command &` runs in the background, `Ctrl-Z` suspends, `bg` and `fg` resume, `jobs` lists. Closing a terminal sends `SIGHUP` to its jobs, which is why a long task started in an SSH session can die on disconnect. Use `tmux`, or better for anything recurring, a systemd unit or `systemd-run`.

#### Signals

A signal is a small message to a process. `TERM` (15) asks it to exit, `KILL` (9) removes it without cleanup, `HUP` (1) commonly reloads, `INT` (2) is Ctrl-C, `STOP` and `CONT` pause and resume. `KILL` and `STOP` cannot be caught or ignored. A process in state `D` will not act on any signal until its I/O completes.

#### Why service managers matter

With many workers and children, killing one PID rarely stops an application, and a supervisor may start it again. systemd tracks all processes of a service in one control group: `systemctl stop` sends `TERM` to them, waits for `TimeoutStopSec`, then sends `KILL`. Act on the unit whenever one exists, and find it with `systemctl status <PID>`.""",
        diagram="""shell (PID 900)
  |-- fork + exec --> job (PID 1200) --exit--> zombie --wait() by parent--> gone
  |
  terminal closes -> SIGHUP to jobs

systemd stop: SIGTERM to every PID in the unit's cgroup -> wait -> SIGKILL leftovers""",
        example="""**The batch host has 400 zombie processes.** You cannot kill a zombie: it is already dead. The bug is in the parent that is not reaping. Group the zombies by parent PID, identify that program and restart it during a safe moment; the zombies are then adopted and reaped.

Illustrative output (not captured from a live system):

```bash
$ ps -eo ppid,stat,comm | awk '$2 ~ /^Z/ {print $1}' | sort | uniq -c
    400 3121
$ ps -o pid,ppid,user,etime,cmd -p 3121
    PID    PPID USER         ELAPSED CMD
   3121       1 batch     6-04:12:09 /usr/bin/python3 /opt/batch/dispatcher.py
$ systemctl status 3121 | head -1
● dispatcher.service - Job dispatcher
$ sudo systemctl restart dispatcher
```

Zombies use almost no memory, but each holds a PID, and a large enough leak exhausts the PID limit so nothing new can start. Report the defect to the owning team with the count and the age of the parent.""",
        commands="""ps -ef --forest                        # parent and child relationships
pgrep -af nginx                        # PIDs with full command lines
top -H -p PID                          # per-thread CPU inside one process
kill -TERM PID; sleep 5; kill -0 PID   # ask politely, then check whether it remains
ls -l /proc/PID/fd                     # open files and sockets
strace -p PID -f -tt                   # what it is doing now (briefly; it slows the process)
systemctl status PID                   # which unit owns the process
systemd-run --unit=reindex /opt/job.sh # long task that survives logout""",
        failures=(
            ("A job started over SSH dies when the connection drops", "Check whether it received SIGHUP when the terminal closed", "Run it as a systemd unit or inside tmux"),
            ("A killed process reappears with a new PID", "systemctl status on the new PID names the unit", "Stop or fix the owning unit instead of the process"),
            ("fork: retry: Resource temporarily unavailable", "Compare process count with ulimit -u and the unit TasksMax", "Fix the process leak or raise the task limit that is reached"),
            ("Zombie processes keep accumulating", "Group them by parent PID with ps", "Restart or fix the parent that is not waiting on its children"),
        ),
        real="""Process problems reach on-call staff as alerts on CPU, memory, task count or a missing process. A good runbook says which unit owns it, how to collect evidence (`ps`, journal, a thread dump) and when restarting is safe, especially for databases and queue consumers where `SIGKILL` can mean recovery work or duplicated jobs. Deployment pipelines rely on clean `SIGTERM` handling to drain connections; Kubernetes does the same thing, sending `SIGTERM`, waiting the grace period and then `SIGKILL`, and a shell script as PID 1 that does not forward signals is a classic cause of slow, unclean pod shutdowns.""",
        quiz=(
            ("How do you get rid of a zombie process?", "Make its parent reap it, often by restarting the parent", ("Send it SIGKILL", "Delete its /proc directory", "Lower its nice value"), "A zombie has already exited."),
            ("Which signals cannot be caught or ignored?", "SIGKILL and SIGSTOP", ("SIGTERM and SIGHUP", "SIGINT and SIGTERM", "SIGHUP and SIGCONT"), "The kernel handles them directly."),
            ("Why does systemctl stop beat killing the main PID?", "It signals every process in the service's control group", ("It uses a stronger signal first", "It also deletes the unit", "It skips the shutdown timeout"), "Workers are not left behind."),
        ),
        machine="linux-processes",
        run=("ps aux --sort=-%cpu",),
    ),
    _P + "05-storage-partitions-and-lvm": Entry(
        explain="""Before a disk can hold files it passes through layers, and each has its own tool. Partitioning divides the device: GPT supports large disks and many partitions, while the older MBR scheme stops at 2 TiB with 512 byte sectors. A filesystem (or swap, or an LVM physical volume) then goes on a partition or a whole disk, and a mount attaches the filesystem to the tree.

#### Finding and naming a new disk

`lsblk` lists block devices and what is on them. Names such as `/dev/sdb` are assigned in discovery order and can move; `/dev/disk/by-id` and filesystem UUIDs are stable. On a virtual machine a hot-added disk may need a SCSI bus rescan before it appears.

#### Partition or whole disk for LVM

Both work. A partition makes the disk's use visible to other tools and people; a whole-disk physical volume is simpler to grow on virtual disks, since there is no partition to enlarge first.

#### The dangerous commands

`parted mklabel`, `mkfs`, `pvcreate` and `dd` destroy what is on the target and do not ask twice in every case. Verify size, serial and emptiness first; `wipefs` without options lists existing signatures without erasing them.

#### Persistence

A mount done by hand is gone after reboot. Add it to `/etc/fstab`, run `systemctl daemon-reload`, then `mount -a` while you can still fix mistakes.""",
        diagram="""/dev/sdb  --parted mklabel gpt, mkpart-->  /dev/sdb1
                                             |
              plain:  mkfs.xfs /dev/sdb1 -> mount /data -> /etc/fstab (UUID=...)
              LVM:    pvcreate -> vgcreate vg_data -> lvcreate -> mkfs -> mount""",
        example="""**A VM gets a new 50 GB disk for application data.** Identify it, partition it, format it and mount it by UUID. `lsblk` showing a disk with no partitions, no filesystem and the expected size is your permission to continue.

Illustrative output (not captured from a live system):

```bash
$ lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS /dev/sdb
NAME SIZE TYPE FSTYPE MOUNTPOINTS
sdb   50G disk
$ sudo parted -s /dev/sdb mklabel gpt mkpart data xfs 1MiB 100%
$ sudo mkfs.xfs -q /dev/sdb1
$ sudo blkid -s UUID -o value /dev/sdb1
7d3f2a10-9c1e-4b7a-a7f4-2b6c1f0e55aa
$ sudo mount -a && findmnt /data
TARGET SOURCE    FSTYPE OPTIONS
/data  /dev/sdb1 xfs    rw,relatime,seclabel,attr2,inode64,logbufs=8,logbsize=32k,noquota
```

The fstab line added before `mount -a` was `UUID=7d3f2a10-9c1e-4b7a-a7f4-2b6c1f0e55aa /data xfs defaults,nofail 0 0`. `nofail` is chosen because the server should still boot if this data disk is missing; the application unit should then require the mount (`RequiresMountsFor=/data`) so it does not write into an empty directory.""",
        commands="""lsblk -o NAME,SIZE,TYPE,FSTYPE,SERIAL,MOUNTPOINTS   # identify the disk
ls -l /dev/disk/by-id/                  # stable device names
echo "- - -" | sudo tee /sys/class/scsi_host/host*/scan   # rescan (run per host file)
sudo wipefs /dev/sdb                    # list existing signatures only
sudo parted /dev/sdb print              # partition table and type
sudo blkid /dev/sdb1                    # UUID and filesystem type
findmnt --verify                        # check fstab
sudo umount /data || sudo fuser -vm /data   # who keeps it busy""",
        failures=(
            ("umount: /data: target is busy", "fuser -vm or lsof to list processes using the mount", "Stop those processes or leave the directory before unmounting"),
            ("mount: wrong fs type, bad option, bad superblock", "blkid for the real type and dmesg for detail", "Mount with the correct filesystem type and options"),
            ("A newly attached virtual disk is not listed", "lsblk and dmesg after a bus rescan", "Rescan the SCSI host or check the disk is attached in the hypervisor"),
            ("Application data appears to vanish after reboot", "findmnt shows the directory is not mounted", "Add the filesystem to fstab by UUID and mount it"),
        ),
        real="""A ticket usually asks for capacity and a mount point, not a device. Terraform or the virtualisation team attaches the volume, Ansible creates the volume group and filesystem with `community.general.lvg`, `lvol` and `ansible.posix.mount`, and monitoring picks up the new filesystem automatically through node_exporter. Physical servers add multipath for SAN LUNs, where you use the `/dev/mapper` device and never one underlying path. Mistakes concentrate around device names: automation that hardcodes `/dev/sdb` eventually formats the wrong disk after a reboot, so select by serial or `by-id` and refuse to act on a disk that already has a signature.""",
        quiz=(
            ("Why mount by UUID instead of /dev/sdb1?", "The device name can change between boots", ("UUIDs make reads faster", "parted requires it", "It removes the need to format"), "The UUID stays with the filesystem."),
            ("Which command lists existing filesystem signatures without erasing them?", "wipefs with only the device", ("mkfs -f", "dd to the device", "parted mklabel"), "Erasing needs extra options."),
            ("What does nofail do in fstab?", "Lets boot continue if the device is missing", ("Retries writes forever", "Repairs the filesystem", "Mounts it read-only"), "Without it a missing disk can stop boot."),
        ),
        machine="linux-disk-full",
        run=("df -h /var", "du -ah /var/log"),
    ),
    _P + "06-networking-dns-and-firewalls": Entry(
        explain="""When "the application cannot connect", test the path in layers instead of guessing. Each step has one question and one tool.

1. **Link and address:** is the interface up with the right address? `ip -br link`, `ip -br addr`.
2. **Route:** which way would the packet go? `ip route get <address>`.
3. **Name:** does the name resolve to the address you expect? `getent hosts`, `dig`.
4. **Transport:** does the port answer? `nc -vz host port` or `curl -v`.
5. **Listener:** on the server, is something bound there? `ss -tlnp`.
6. **Filtering:** host firewall, network ACL, security group.

#### Name resolution

Programs resolve names through `/etc/nsswitch.conf`, normally `/etc/hosts` first and then DNS. `dig` queries DNS directly and skips the hosts file, so `dig` and the application can disagree; `getent hosts` follows the same path as most programs. `/etc/resolv.conf` is usually generated by NetworkManager or systemd-resolved, so edit the connection profile, not the file. Answers are cached for the record's TTL, which is why a DNS change is not instant.

#### Reading the failure

The error tells you the layer. `Could not resolve host` is DNS. `No route to host` or `Network is unreachable` is routing or an ICMP rejection from a firewall. `Connection refused` means the host answered and nothing accepted. A timeout means packets are silently dropped or nothing returns. A TLS error means the network already works.""",
        diagram="""app: connect("db.example.com", 5432)
  name    nsswitch: /etc/hosts -> DNS (resolver from resolv.conf)
  route   ip route: same subnet? direct : via default gateway
  filter  local output -> network ACL / firewall -> server firewalld
  listen  ss -tlnp: 10.0.2.20:5432 (not only 127.0.0.1)""",
        example="""**The web tier reports `could not connect to server: Connection timed out` for the database.** Walk the layers from the client. Name and route are fine, but the connection hangs, so something drops packets. A capture on the database server decides which side of its firewall the problem is on.

Illustrative output (not captured from a live system):

```bash
$ getent hosts db.example.com
10.0.2.20       db.example.com
$ ip route get 10.0.2.20
10.0.2.20 via 10.0.1.1 dev eth0 src 10.0.1.15 uid 1000
$ nc -vz -w 3 db.example.com 5432
Ncat: TIMEOUT.
$ sudo tcpdump -ni eth0 tcp port 5432 -c 2        # run on the database server
10:02:11.100 IP 10.0.1.15.51012 > 10.0.2.20.5432: Flags [S], seq 1184, win 64240, length 0
10:02:12.130 IP 10.0.1.15.51012 > 10.0.2.20.5432: Flags [S], seq 1184, win 64240, length 0
```

The SYN arrives and is retried with no reply, so the network delivered it and the database host is dropping it. Check `firewall-cmd --list-all` there. Had nothing appeared in the capture, the drop would be upstream.""",
        commands="""ip -br addr; ip route                       # addresses and routing table
getent hosts name; dig +short name          # system view versus DNS view
dig name @10.0.0.53                         # ask one specific server
curl -sv https://name/health -o /dev/null   # where in connect, TLS or HTTP it stops
ss -tlnp; ss -tan state established         # listeners and live connections
firewall-cmd --list-all                     # host filtering
mtr -rwc 20 name                            # loss and latency per hop
tcpdump -ni any host 10.0.2.20 -c 20        # what really crosses the interface""",
        failures=(
            ("curl: (6) Could not resolve host", "getent hosts and dig against the configured resolver", "Correct the DNS record or the resolver in the connection profile"),
            ("Connection refused", "ss -tlnp on the server for the port and bind address", "Start the service or bind it to the reachable address"),
            ("Connection timed out", "tcpdump on the destination to see whether the SYN arrives", "Open the port at whichever firewall is dropping the packets"),
            ("Works by IP address but not by name on one host only", "grep the name in /etc/hosts and compare getent with dig", "Remove the stale /etc/hosts entry"),
        ),
        real="""In a company the path crosses several owners: DNS in Active Directory, Infoblox or a cloud zone; routing and ACLs with the network team; a load balancer; then the host firewall managed by Ansible. A good ticket states source, destination, port, time and what was observed at each layer, which avoids a long argument about whose fault it is. Monitoring uses synthetic probes (for example the Prometheus blackbox exporter) from the client side. Infrastructure as code creates security groups and records in Terraform, so the review of a pull request is where a missing port should be caught.""",
        quiz=(
            ("dig returns the right address but the application uses another. What should you check?", "/etc/hosts and nsswitch.conf", ("The disk space", "The SELinux booleans", "The kernel version"), "dig bypasses the hosts file."),
            ("What does Connection refused tell you?", "The host was reached and nothing accepted on the port", ("The name did not resolve", "Packets are silently dropped", "The cable is unplugged"), "A refusal is an active reply."),
            ("Where do you make a lasting DNS server change on a NetworkManager host?", "In the connection profile", ("In /etc/resolv.conf by hand", "In /etc/hosts", "In the routing table"), "resolv.conf is regenerated."),
        ),
        machine="linux-network-dns",
    ),
    _P + "07-logs-journald-and-troubleshooting": Entry(
        explain="""Logs are the record of what a system did. Two mechanisms coexist on most servers. **journald** receives kernel messages, syslog calls and the stdout and stderr of services, and stores them as structured entries you can filter by unit, priority, time and PID. **rsyslog** writes text files under `/var/log` and forwards to remote collectors. Many applications also write their own files.

#### Priorities

Syslog severities run from 0 (emerg) through 3 (err) and 4 (warning) to 7 (debug). `journalctl -p err` shows err and worse.

#### Where to look

| Question | Source |
|---|---|
| Why did a service fail? | `journalctl -u name` |
| Hardware, driver, OOM | `journalctl -k` |
| Logins and sudo (RHEL) | `/var/log/secure` (Debian: `auth.log`) |
| Scheduled jobs | `/var/log/cron` |
| Package changes | `/var/log/dnf.log` |

#### Rotation and retention

`logrotate` renames, compresses and deletes text logs on a schedule, then signals the program to reopen its file, or uses `copytruncate`, which can lose lines written during the copy. journald limits itself with `SystemMaxUse=`. Local logs disappear with a rebuilt or compromised host, so anything that matters is forwarded.

#### Method

Start from the time of the symptom. Find the **first** error, not the loudest repeated one. Correlate with what changed. Keep hosts on synchronised time or correlation across servers is guesswork.""",
        diagram="""kernel --------\\
services stdout --> journald --> /run or /var/log/journal --> journalctl
syslog() ------/        |
                        v
                     rsyslog --> /var/log/messages, secure, cron --> logrotate
                        |
                        +--> central platform (SIEM / Loki / Elastic) --> alerts""",
        example="""**Users reported errors between 14:00 and 14:15.** Do not scroll the whole log. Ask for that window, errors first, then widen around the earliest one. The first message explains the thousands that follow.

Illustrative output (not captured from a live system):

```bash
$ journalctl --since "14:00" --until "14:15" -p err --no-pager | head -3
Mar 03 14:02:07 app01 kernel: Out of memory: Killed process 911 (postgres) total-vm:9123456kB, anon-rss:7012340kB
Mar 03 14:02:09 app01 api[1422]: ERROR db connection refused
Mar 03 14:02:10 app01 api[1422]: ERROR db connection refused
$ journalctl --since "14:00" --until "14:15" | grep -c 'db connection refused'
4180
```

The API produced 4,180 lines, but it is a victim: the kernel killed the database two seconds earlier. The next question is what consumed memory before 14:02, answered by metrics, not by more API log lines. The fix belongs on the database host: memory settings or capacity, plus automatic restart and an alert on OOM events.""",
        commands="""journalctl -u nginx -f                        # follow one unit
journalctl -p err -b --no-pager               # errors this boot
journalctl --since "2026-03-03 14:00" --until "2026-03-03 14:15"
journalctl -o verbose -n 1 -u nginx           # all fields available for filtering
journalctl --disk-usage; journalctl --vacuum-size=500M   # check and reclaim
logrotate -d /etc/logrotate.conf              # dry run that explains decisions
logger -p local0.err "test from $(hostname)"  # verify forwarding end to end
chronyc tracking                              # clock offset before comparing hosts""",
        failures=(
            ("/var fills with one enormous application log", "du on /var/log and look for a matching logrotate rule", "Add a logrotate rule with a size limit and retention"),
            ("Logs stop appearing in the file after rotation", "lsof shows the process writing to the rotated file", "Reload the service in a postrotate script so it reopens the log"),
            ("Suppressed messages from a unit appear in the journal", "The unit exceeds journald rate limiting during a burst", "Reduce the noisy logging or raise the rate limit for that unit"),
            ("Events from two servers cannot be lined up", "chronyc tracking on both hosts", "Fix time synchronisation with chronyd"),
        ),
        real="""A central platform (Splunk, Elastic, Grafana Loki or a cloud logging service) collects through an agent deployed by Ansible or as a DaemonSet in Kubernetes. Retention is set by compliance, security events also go to a SIEM, and access to logs is restricted because they can contain personal data and, by mistake, secrets. Metrics say that something is wrong and roughly where; logs say why. Alerts are built on a few meaningful patterns (OOM kill, filesystem errors, repeated authentication failures) rather than every line at error level, which teaches people to ignore them.""",
        quiz=(
            ("Which command shows only kernel messages from the journal?", "journalctl -k", ("journalctl -u kernel", "journalctl -p kern", "tail /var/log/cron"), "-k is the dmesg view."),
            ("Thousands of connection errors follow one OOM kill. Which matters most?", "The earliest event, which caused the rest", ("The most frequent message", "The most recent line", "The longest line"), "Repeats are symptoms."),
            ("Why forward logs off the host?", "They survive the host being rebuilt, broken or tampered with", ("journald cannot store text", "It frees CPU for applications", "logrotate requires a remote target"), "Central copies also allow correlation."),
        ),
        machine="linux-reading-logs",
        run=("grep -c ERROR /var/log/webshop/app.log",),
    ),
    _P + "08-shell-scripting-fundamentals": Entry(
        explain="""A script is the commands you would type, plus decisions about what to do when one fails. That second part is what separates a usable tool from a hazard.

#### Structure

Start with `#!/bin/bash` (or `#!/usr/bin/env bash`). `sh` may be a smaller shell without arrays or `[[ ]]`. Arguments are `$1`, `$2`, all of them `"$@"`, their count `$#`. Test with `[[ -f $file ]]`, loop with `for f in ./*.conf; do ... done`, and group logic into functions.

#### Quoting

Unquoted `$var` is split on whitespace and then pattern-expanded. Write `"$var"` almost always. `rm -rf $DIR/*` with an empty `DIR` becomes `rm -rf /*`; `"${DIR:?}"` aborts instead.

#### Failing properly

`set -euo pipefail` makes many mistakes fatal: a failing command, an unset variable, a failure inside a pipeline. It is a safety net with holes: `-e` is ignored in conditions such as `if cmd` or `cmd || true`, so check important results explicitly. Use `trap 'cleanup' EXIT` for temporary files (created with `mktemp`), send errors to stderr, and exit non-zero so cron, CI and monitoring notice.

#### Safety for operations

Make scripts safe to run twice, take a `--dry-run` option for destructive work, lock with `flock` if two runs must not overlap, and lint with ShellCheck. When a script grows complex data structures or manages many hosts, move to Python or Ansible.""",
        diagram="""cron / operator -> script
     |  parse args -> validate (exists? empty? root?) -> lock (flock)
     |  work in mktemp dir ---- error ----> trap: clean up, exit non-zero
     |  publish result with mv (atomic on one filesystem)
     v
   log to stdout/stderr -> journal -> alert on non-zero exit""",
        example="""**Back up a configuration directory every night without ever leaving a half-written archive.** Write to a temporary name, verify it, then rename. The reader of the backup directory only ever sees complete files.

```bash
#!/bin/bash
set -euo pipefail
src=${1:?usage: backup.sh SOURCE DEST}
dest=${2:?usage: backup.sh SOURCE DEST}
tmp=$(mktemp "$dest/.partial.XXXXXX")
trap 'rm -f "$tmp"' EXIT
tar -czf "$tmp" -C "$src" .
tar -tzf "$tmp" > /dev/null
mv "$tmp" "$dest/$(basename "$src")-$(date +%F).tar.gz"
echo "backup of $src ok"
```

Illustrative output (not captured from a live system):

```bash
$ sudo ./backup.sh /etc/nginx /var/backups
backup of /etc/nginx ok
$ ./backup.sh /etc/nginx
./backup.sh: line 4: 2: usage: backup.sh SOURCE DEST
```

The second run stops before doing anything. Cron entries should not embed `date +%F` directly, since `%` is special in a crontab; keeping it inside the script avoids that. Finally restore one archive into a scratch directory to prove the backup is usable.""",
        commands="""bash -n script.sh                 # syntax check without running
shellcheck script.sh              # quoting and logic mistakes (install ShellCheck)
bash -x script.sh                 # print each command as it runs
./script.sh; echo $?              # confirm the exit status callers will see
flock -n /run/lock/job.lock ./script.sh     # refuse to overlap with a running copy
printf '%q\\n' "$var"              # show hidden spaces or control characters
file script.sh                    # reports CRLF line terminators""",
        failures=(
            ("/bin/bash^M: bad interpreter: No such file or directory", "file reports CRLF line terminators", "Convert the line endings to Unix format"),
            ("A loop breaks on file names with spaces", "bash -x shows one name split into two words", "Iterate over a glob and quote the variable"),
            ("The script reports success although a command in a pipe failed", "Check for pipefail; a pipeline returns the last command's status", "Enable set -o pipefail or test each stage"),
            ("Works interactively but not from cron", "Compare PATH, working directory and environment under cron", "Use absolute paths and set the needed variables in the script"),
        ),
        real="""Operational scripts live in Git with review and a ShellCheck step in CI, are deployed by Ansible to a known path, and are scheduled with systemd timers or cron with output captured. Each one states who owns it. Secrets are read from a vault or a protected file, never written into the script or passed on the command line where `ps` shows them. Monitoring alerts on both failure and absence: a backup that never ran produces no error. At fleet scale, loops of `ssh` in a script give way to Ansible or a job runner that handles parallelism, partial failure and audit.""",
        quiz=(
            ("What does set -u change?", "Using an unset variable is an error", ("Upper-cases variables", "Runs commands as another user", "Unsets all variables"), "It catches misspelled names."),
            ("Why write to a temporary file and then mv it into place?", "Readers never see a partially written result", ("mv compresses the file", "It avoids needing permissions", "tar requires two names"), "Rename is atomic within a filesystem."),
            ("Why quote \"$var\"?", "To stop word splitting and pattern expansion", ("To export the variable", "To make it read-only", "To convert it to a number"), "Unquoted values are processed again."),
        ),
        machine="shell-loops-and-backups",
        run=("ls", "cat web.conf"),
    ),
    _P + "09-security-hardening-and-selinux-basics": Entry(
        explain="""Hardening reduces what an attacker can reach and what they can do after getting in. It is a baseline applied to every server and checked continuously, not a one-off list.

#### Layers

**Surface:** install the minimum, stop unused services, allow only needed ports. **Identity:** individual accounts, key or certificate login, no direct root SSH, multi-factor at the bastion, sudo for elevation. **Patching:** regular updates with restarts. **Containment:** service accounts, SELinux enforcing, systemd sandboxing such as `ProtectSystem=strict`, `NoNewPrivileges=yes` and `PrivateTmp=yes`. **Detection:** auditd rules, file integrity checking, central logs. **Recovery:** backups an attacker on the host cannot delete.

#### SELinux in one page

SELinux gives every process and file a label and allows only what policy permits, even for root processes. If a web server is compromised, it still cannot read the SSH keys in a home directory. `getenforce` shows the mode. When something is denied, look for the AVC in the audit log and correct the label (`restorecon`) or the policy switch (boolean). Do not disable it.

#### Trade-offs

Each control can break something. Apply a baseline to a test host, run the application's tests, then roll out, and record every exception with an owner and a review date. Keep a tested way in (console, break-glass account) before tightening login rules.""",
        diagram="""internet -> network firewall -> bastion (MFA) -> host firewall -> sshd (keys, no root)
                                                                     |
                  service account -> SELinux domain -> systemd sandbox -> data
                                                                     |
                        auditd + logs -> SIEM          backups -> separate account""",
        example="""**Sandbox a small internal web service that was running as root.** Measure first with `systemd-analyze security`, add restrictions one group at a time, and test the application after each. It needs to write only to its own state directory.

```ini
[Service]
User=reportsvc
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
StateDirectory=reportsvc
```

Illustrative output (not captured from a live system):

```bash
$ systemd-analyze security reportsvc | tail -1
→ Overall exposure level for reportsvc.service: 9.6 UNSAFE
$ sudo systemctl daemon-reload && sudo systemctl restart reportsvc
$ systemd-analyze security reportsvc | tail -1
→ Overall exposure level for reportsvc.service: 6.4 MEDIUM
$ journalctl -u reportsvc -n 1 --no-pager
Mar 03 11:00:04 app01 reportsvc[2011]: OSError: [Errno 30] Read-only file system: '/opt/report/cache'
```

The error is the sandbox working. Move the cache under `/var/lib/reportsvc` rather than loosening `ProtectSystem`. The score is a guide to exposure, not proof of security.""",
        commands="""ss -tulpn                                   # every listening service needs a reason
systemctl list-units --type=service --state=running
sshd -T | grep -Ei 'permitrootlogin|passwordauthentication'   # effective SSH settings
getenforce; sudo ausearch -m AVC -ts today  # mode and denials
find / -xdev -perm -4000 -type f            # setuid programs
sudo auditctl -w /etc/sudoers -p wa -k sudoers      # watch changes (persist in rules.d)
dnf updateinfo list security                # outstanding advisories
systemd-analyze security name               # sandbox review of a unit""",
        failures=(
            ("Application fails only after hardening with Read-only file system", "journalctl for the path and compare with ProtectSystem", "Grant the one writable directory the service needs"),
            ("Locked out of SSH after disabling password login", "Use the console and read /var/log/secure", "Install and test a key before turning password authentication off"),
            ("Scan reports a port nobody recognises", "ss -tulpn for the owning process and rpm -qf for its package", "Remove or disable the unused service and close its port"),
            ("Someone set SELinux to disabled to fix an outage", "sestatus and the configuration change history", "Re-enable through permissive mode, relabel, fix denials and enforce"),
        ),
        real="""Companies choose a published baseline (CIS Benchmarks or DISA STIG), build it into golden images with Packer or image builder, enforce it with Ansible and verify it with OpenSCAP or a vulnerability platform. Findings become tickets with deadlines based on severity, and exceptions are approved by security with expiry dates. Authentication ties into the identity provider with multi-factor at the entry point, secrets live in a vault, and audit events go to the SIEM where the security operations team watches them. The same principles carry to containers (non-root user, read-only root filesystem, dropped capabilities) and to cloud IAM.""",
        quiz=(
            ("What does SELinux add when a service is compromised?", "It limits what the process may access whatever its user", ("It encrypts the disk", "It patches the vulnerability", "It blocks all network traffic"), "Policy confines the domain."),
            ("Before disabling SSH password authentication you must", "confirm key login works and a console path exists", ("disable the firewall", "delete the root account", "set SELinux permissive"), "Otherwise a mistake locks everyone out."),
            ("Why keep backups outside the server's own credentials?", "An attacker with root on it must not be able to destroy them", ("It makes restores faster", "tar requires a second host", "SELinux blocks local backups"), "Recovery must survive compromise."),
        ),
        machine="linux-sshd-hardening",
        run=("ls /etc/ssh/sshd_config.d",),
    ),
    _P + "10-production-runbooks-and-on-call-drills": Entry(
        explain="""A runbook is what a competent person who has never seen this service can follow at 3 a.m. It answers, in order: what the alert means, how to confirm the impact, how to diagnose, what is safe to do, how to verify recovery, and who to call when it is not enough.

#### What a good entry contains

The exact alert name, commands that can be pasted, the expected output for healthy and unhealthy states, the risk of each action, a rollback, and an escalation contact by role. Mark read-only steps apart from steps that change things. Put the date and owner on it; a stale runbook is worse than none because people trust it.

#### Running an incident

Someone leads: they coordinate and decide, others investigate. Communicate on a schedule, even if the news is "still investigating". **Mitigate before diagnosing fully** when users are affected: roll back, fail over, add capacity or shed load, after saving the evidence. Afterwards write a blameless review: timeline, contributing causes, and actions with owners and dates.

#### Drills

A procedure that was never exercised is a guess. Rehearse restores, failovers and console access on a schedule. A restore drill measures two numbers the business cares about: how much data is lost (compare with the recovery point objective) and how long it takes (the recovery time objective).

Reduce future pages: every alert should need a human action. Automate the fixes that are always the same.""",
        diagram="""alert -> acknowledge -> confirm impact -> open incident channel, assign lead
                                             |
                       runbook: diagnose (read only) -> mitigate (change, noted)
                                             |                 |
                                     not resolved: escalate    verify -> close
                                                                         |
                                           review -> actions -> update runbook, alerts""",
        example="""**Drill: `FilesystemAlmostFull` on `/var` of app01.** The runbook starts read-only, decides between three known causes, and only then acts. The on-call engineer follows it as written and records where it was unclear.

Illustrative output (not captured from a live system):

```bash
$ df -h /var; df -i /var
Filesystem                  Size  Used Avail Use% Mounted on
/dev/mapper/rhel-var         20G   19G  1.1G  95% /var
Filesystem                  Inodes IUsed IFree IUse% Mounted on
/dev/mapper/rhel-var      10485760 122880 10362880    2% /var
$ sudo du -xh --max-depth=2 /var | sort -h | tail -2
14G     /var/log/app
19G     /var
$ sudo lsof +L1 | wc -l
0
```

Bytes, not inodes; no deleted open files; one application log directory holds most of the data. Runbook action: run the rotation for that service (`logrotate -f /etc/logrotate.d/app`), which needs free space for compression, so confirm the 1.1 GB is enough or extend the volume first. Verify usage falls, then raise the follow-up: why did rotation not run, and why did the alert fire at 95 percent instead of on the growth rate?""",
        commands="""uptime; systemctl --failed                  # first look: load, reboot, broken units
df -h; df -i; free -h                       # capacity
journalctl -p err --since "30 min ago"      # recent errors
last -x reboot shutdown | head              # unexpected restarts
dnf history | head; rpm -qa --last | head   # what changed recently
ss -s                                       # connection counts
sudo sosreport                              # support bundle for escalation (sos report on newer releases)
script -a /root/incident-$(date +%F).log    # record the terminal session""",
        failures=(
            ("The runbook command fails because paths or names changed", "Compare the runbook with the current unit and configuration", "Update the runbook as part of every change that affects it"),
            ("Two responders change the server at the same time", "Read the incident channel and the session list from who", "Name one incident lead who approves every change"),
            ("A restart fixes the symptom and the cause is lost", "Check whether logs, dumps or process state were saved first", "Capture evidence as a mandatory runbook step before restarting"),
            ("Backup restore is found to be unusable during an outage", "Review when a restore was last performed and verified", "Schedule regular restore drills with a recorded result"),
        ),
        real="""Alerts from Prometheus Alertmanager or a monitoring suite page through PagerDuty or a similar tool, with the runbook link in the alert itself. Incidents and changes are tracked in ServiceNow or Jira, and responders check the change calendar first. Repeated manual fixes become Ansible playbooks or automation triggered from the alert, with guard rails. Runbooks live in Git next to the service and are reviewed like code. Teams measure pages per shift, time to mitigate and repeat incidents, and treat a noisy alert as a defect to fix, because tired responders miss the real one.""",
        quiz=(
            ("Users are affected and a rollback is available, but the cause is unknown. What comes first?", "Save evidence quickly and roll back to restore service", ("Keep debugging until the cause is certain", "Reboot every server", "Close the alert"), "Mitigation precedes full diagnosis."),
            ("What makes an alert worth paging someone for?", "It requires a timely human action", ("It contains the word error", "It fires frequently", "It comes from a new server"), "Everything else belongs on a dashboard or ticket."),
            ("What does a restore drill prove?", "The data can be recovered and how long it takes", ("The backup job exit code", "The disk is healthy", "The firewall is correct"), "Only a restore tests a backup."),
        ),
        machine="linux-disk-full",
        run=("df -h /var",),
    ),
}
