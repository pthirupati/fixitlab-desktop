"""Linux short guides: command line, permissions, processes and systemd, accounts and sudo, storage."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "linux-command-line-basics": Entry(
        explain="""A shell is an ordinary program that turns a line of text into processes. When you press Enter, Bash does not hand your line to the command as typed. It first splits it into words, then expands variables (`$HOME`), command substitutions (`$(date +%F)`) and filename patterns (`*.log`), sets up any redirections, and only then searches the directories in `PATH` for the program. Most beginner surprises come from that order: a command never sees `*.log`, it sees the list of matching names, or the literal pattern if nothing matched.

#### Three streams

Every process starts with standard input (0), standard output (1) and standard error (2). `>` redirects output, `2>` redirects errors, `>>` appends, and `|` connects the output of one program to the input of the next. Small tools that read and write text therefore combine into reports nobody wrote a program for: filter with `grep`, cut a column with `awk`, then `sort` and `uniq -c` to count.

#### Exit status

Each command returns a number. Zero means success, anything else is a failure whose meaning the program defines. `$?` holds the last one, `&&` runs the next command only on success and `||` only on failure. Scripts, cron jobs, CI pipelines and configuration tools all make decisions from this number, which is why a script that prints an error and exits 0 is a real bug.

#### Working safely on servers

Look before you change: `ls` the pattern before you `rm` it, quote variables (`"$dir"`), and use `--` before names that may start with a dash. Know which host and account you are on. A shell does exactly what was typed, as whoever you currently are, with no undo.""",
        diagram="""you type:  grep -i error /var/log/app/*.log | sort | uniq -c > report.txt
                 |
   bash: split words -> expand $vars and *.log -> open redirections -> find in PATH
                 |
   grep (stdout) ==pipe==> sort (stdout) ==pipe==> uniq -c (stdout) ==> report.txt
      \\ stderr ------------------------------------------------------> terminal""",
        example="""**Which client is hammering the web server?** The access log has one request per line and the client address in the first field. Do not open the file in an editor. Build the answer one stage at a time, checking the output of each before adding the next: `head` to learn the format, `awk '{print $1}'` for the address, `sort` so equal lines sit together, `uniq -c` to count them, and `sort -rn` to put the largest first. `uniq` only collapses adjacent duplicates, so leaving out the first `sort` gives wrong counts without any error.

Illustrative output (not captured from a live system):

```bash
$ awk '{print $1}' /var/log/httpd/access_log | sort | uniq -c | sort -rn | head -3
   8412 192.0.2.44
    311 10.0.4.12
    298 10.0.4.13
$ grep -c ' 404 ' /var/log/httpd/access_log
1207
```

One address has about 27 times the traffic of the next. The two 10.x addresses look like your own load balancers or monitors, so the outlier is the one to examine: check what it requests before deciding whether it is a crawler, a broken client or an attack.""",
        commands="""pwd; id; hostname                      # confirm where you are, who you are and which server
ls -lah /var/log                        # sizes and hidden entries; look for unexpectedly large files
find /etc -type f -mtime -1             # configuration changed in the last day
grep -rn "Listen" /etc/httpd/           # file name and line number of each match
tail -F /var/log/messages               # follow a log and survive rotation
type -a python3                         # which executable or alias actually runs
echo "exit=$?"                          # status of the command just run
man 5 crontab                           # section 5 documents file formats""",
        failures=(
            ("bash: somecommand: command not found", "type -a somecommand and echo $PATH; rpm -qf or dnf provides for the package", "Install the package or call the program by its full path"),
            ("rm or mv fails on a file name containing spaces", "ls -b shows the spaces in the name", "Quote the path or variable so the shell keeps it as one word"),
            ("bash: /etc/motd: Permission denied after using sudo echo text > /etc/motd", "The redirection is opened by your unprivileged shell, not by sudo", "Pipe the text into sudo tee for the protected file"),
            ("A command seems to hang with no prompt", "Press Ctrl-C; check whether it was waiting on standard input, such as grep with no file", "Give the command a file argument or a piped input"),
        ),
        real="""In a company most shell work happens over SSH through a bastion host, with the session often recorded for audit, and the account coming from Active Directory or another identity provider. A command typed twice is a candidate for a script; a script used by the team belongs in Git, reviewed, and then run by Ansible or a CI job instead of by hand. The same skills carry over directly: a Dockerfile `RUN` line, a Kubernetes `kubectl exec` session, a cloud-init script and a Jenkins or GitHub Actions step are all shell. At scale the risk is not a wrong command on one machine but the same wrong command on two hundred, so teams test on one host, then a small group, then the rest.""",
        quiz=(
            ("Who expands *.log in the command rm *.log?", "The shell, before rm starts", ("The rm program itself", "The filesystem driver", "The terminal emulator"), "rm receives the list of matching names."),
            ("What does cmd1 && cmd2 do?", "Runs cmd2 only if cmd1 exits with status 0", ("Runs both at the same time", "Runs cmd2 only if cmd1 fails", "Pipes cmd1 output into cmd2"), "&& tests the exit status."),
            ("Why is sort needed before uniq -c?", "uniq only merges lines that are next to each other", ("uniq can only read sorted files by permission", "sort removes the duplicates for uniq", "uniq -c counts words unless sorted"), "Unsorted input yields several partial counts."),
        ),
        machine="linux-find-your-way",
        run=("ls -la /srv/handover",),
    ),
    "linux-file-permissions-ownership-deep-dive": Entry(
        explain="""Every file has an owning user, an owning group and a mode. When a process opens a file, the kernel picks exactly one class for it: owner if the process user ID matches, otherwise group if any of its groups match, otherwise other. It then checks only that class. An owner with mode `0077` is refused even though everyone else is allowed.

#### Directories

On a directory, read lists names, write creates, deletes and renames entries, and execute allows passing through to reach something inside. Deleting a file is therefore controlled by the parent directory, not by the file. Opening `/srv/app/conf/db.yml` needs execute on `/`, `/srv`, `/srv/app` and `/srv/app/conf`.

#### Special bits

Setuid runs a program with the file owner's user ID, setgid on a program uses its group, and setgid on a directory makes new files inherit the directory's group. The sticky bit on a shared directory such as `/tmp` lets only the file owner, the directory owner or root delete or rename an entry.

#### Defaults, ACLs and attributes

New files start from the mode the program requests (usually `0666` for files, `0777` for directories) minus the `umask`. POSIX ACLs add named users and groups; the ACL mask caps what those entries and the owning group can actually do, and a `+` at the end of `ls -l` says an ACL exists. Attributes such as `chattr +i` (immutable) stop even root from modifying the file until removed. SELinux is a separate, later check: correct modes with a wrong label are still denied.""",
        diagram="""open("/srv/app/db.yml", read)
  |
  +-- execute on /, /srv, /srv/app ?         no -> EACCES
  +-- UID == owner ?      yes -> use owner bits only
  +-- in owning group ?   yes -> use group bits (ACL entries and mask apply here)
  +-- otherwise           use other bits
  +-- SELinux: process type may read file type ?   no -> EACCES + AVC in audit log""",
        example="""**A deploy user writes releases, the web server only reads them.** Avoid `chmod -R 777`. Make `deploy` the owner, give the group `apache` read access, and set the setgid bit so every new release keeps the group. Apply different modes to directories and files: `u=rwX,g=rX,o=` uses capital `X`, which adds execute only to directories and to files already executable.

Illustrative output (not captured from a live system):

```bash
$ sudo chown -R deploy:apache /srv/site
$ sudo chmod -R u=rwX,g=rX,o= /srv/site
$ sudo find /srv/site -type d -exec chmod g+s {} +
$ namei -l /srv/site/index.html
f: /srv/site/index.html
dr-xr-xr-x root   root   /
drwxr-xr-x root   root   srv
drwxr-s--- deploy apache site
-rw-r----- deploy apache index.html
```

`namei -l` shows the whole chain at once, so a missing execute bit in a parent is visible immediately. If Apache still answers 403 with this listing, the remaining suspect is the SELinux label: `ls -Z` should show a web content type such as `httpd_sys_content_t`.""",
        commands="""namei -l /path/to/file                    # ownership and mode of every directory on the way
stat -c '%A %a %U:%G %n' /path            # symbolic and octal mode together
getfacl /path                             # named entries and the effective mask
setfacl -m u:auditor:r-- /path/report     # grant one extra reader without changing the group
setfacl -d -m g:web:rwX /srv/shared       # default ACL inherited by new files
lsattr /etc/resolv.conf                   # an i flag means immutable
find / -xdev -perm -4000 -type f          # setuid programs: compare with a known baseline
ls -Z /srv/site                           # SELinux context""",
        failures=(
            ("Permission denied although the file is mode 644", "namei -l on the full path to find a directory without execute", "Add execute on the parent directory that blocks traversal"),
            ("rm: cannot remove 'x': Operation not permitted, even as root", "lsattr shows the i or a attribute", "Clear the attribute with chattr before changing the file"),
            ("A named ACL grants rw but the user can only read", "getfacl shows an effective comment caused by the mask", "Raise the ACL mask with setfacl -m m::rw"),
            ("sshd ignores a key and the client sees Permission denied (publickey)", "ls -ld on the home directory, .ssh and authorized_keys; read /var/log/secure", "Remove group and other write access along the key file path"),
        ),
        real="""At company scale permissions are declared, not typed. Ansible `file`, `copy` and `template` tasks set owner, group and mode so a rebuilt server matches the old one, and a drift run with `--check --diff` shows hand edits. Groups come from the directory service, so access follows the joiner and leaver process. Security teams baseline setuid files and world-writable paths and alert on changes with a file integrity tool such as AIDE, and auditd watches sensitive files. The same model reappears elsewhere: NFS exports rely on matching UIDs and GIDs across hosts, a Kubernetes pod's `runAsUser` and `fsGroup` decide who can write a mounted volume, and a CI runner that leaves root-owned files in a workspace will break the next unprivileged job.""",
        quiz=(
            ("A file is owned by dana with mode 0044. Can dana read it?", "No, only the owner bits are checked for the owner", ("Yes, through the other bits", "Yes, through the group bits", "Only with the sticky bit set"), "The kernel chooses one class and stops."),
            ("What decides whether you may delete a file?", "Write and execute permission on its parent directory", ("Write permission on the file itself", "The file's setuid bit", "Read permission on the file"), "Deleting removes a directory entry."),
            ("What does the setgid bit do on a directory?", "New entries inherit the directory's group", ("Programs inside run as root", "Only owners may delete entries", "Files become immutable"), "It keeps shared folders shared."),
        ),
        machine="linux-permissions",
        run=("ls -l /opt/deploy",),
    ),
    "linux-processes-systemd-services": Entry(
        explain="""A process is a running program with a process ID, a parent, an owner and a state. It is created by `fork` and becomes another program with `exec`. When it exits it stays as a zombie until its parent collects the status. The states worth knowing in `ps` are `R` (runnable), `S` (sleeping), `D` (uninterruptible wait, usually storage or NFS, and signals are not delivered until it returns), `T` (stopped) and `Z`.

#### Signals

`SIGTERM` (15) asks a program to finish and can be handled, so it can flush data. `SIGKILL` (9) cannot be caught and leaves no chance to clean up. `SIGHUP` is used by many daemons to reload configuration.

#### What systemd adds

systemd is PID 1 and manages units. For each service it creates a control group, so every child process is tracked even if it daemonises, and resource limits apply to the whole group. A unit file has `[Unit]` for dependencies and ordering, `[Service]` for how to run, and `[Install]` for what `enable` should link.

Requirement and ordering are separate. `Wants=` and `Requires=` say which units to pull in; `After=` says when to start. `Requires=` without `After=` starts both in parallel. `Type=` tells systemd when a service is ready: `simple` as soon as the process is forked, `notify` when it says so, `oneshot` when it exits, `forking` when the parent exits.

Vendor units live in `/usr/lib/systemd/system`. Local changes go in `/etc/systemd/system`, ideally as a drop-in created by `systemctl edit`, so package updates do not overwrite them.""",
        diagram="""boot -> kernel -> systemd (PID 1) -> default.target
                                        |
              network-online.target <---+---> myapp.service
                                               |  cgroup system.slice/myapp.service
                                               +-- main process (User=myapp)
                                               |     +-- worker 1, worker 2
                                               +-- stdout/stderr -> journald""",
        example="""**An API must start after the network and restart after a crash, but not loop forever.** Write a unit, not a `nohup` line. `Restart=on-failure` with `RestartSec=5` recovers from crashes, and the start limit in `[Unit]` stops a broken build from restarting endlessly.

```ini
[Unit]
Description=Orders API
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
User=orders
ExecStart=/opt/orders/bin/api --config /etc/orders/api.yml
Restart=on-failure
RestartSec=5
MemoryMax=1G

[Install]
WantedBy=multi-user.target
```

Illustrative output (not captured from a live system):

```bash
$ sudo systemctl daemon-reload && sudo systemctl enable --now orders
Created symlink /etc/systemd/system/multi-user.target.wants/orders.service → /etc/systemd/system/orders.service.
$ systemctl is-active orders
active
```""",
        commands="""ps -eo pid,ppid,user,stat,pcpu,rss,cmd --sort=-pcpu | head   # who is busy and in what state
systemctl status name                      # state, main PID, cgroup members and last log lines
systemctl cat name                         # the effective unit including drop-ins
systemctl show name -p Restart -p MemoryMax -p NRestarts
journalctl -u name -b --no-pager           # this boot's log for one unit
systemctl --failed                         # everything currently broken
systemd-analyze verify /etc/systemd/system/name.service   # catch unit file mistakes""",
        failures=(
            ("status=203/EXEC in systemctl status", "ls -l the ExecStart path and check its first line", "Correct the path, execute bit or interpreter line"),
            ("Start request repeated too quickly", "journalctl -u for the first error before the restarts", "Fix the crash, then run systemctl reset-failed"),
            ("Unit changed on disk warning and the old settings still apply", "systemctl status prints the warning", "Run systemctl daemon-reload and restart the service"),
            ("kill -9 has no effect and the process stays in state D", "cat /proc/PID/stack and check storage or NFS errors in dmesg", "Restore the storage or network path the process is waiting on"),
        ),
        real="""Services are delivered by packages or by Ansible, which templates the unit, reloads systemd through a handler and enables it, so a rebuild needs no memory of what was done by hand. CI builds the artifact and the deployment job restarts the unit, then checks `is-active` and an HTTP health endpoint before moving to the next host. Prometheus node_exporter can expose unit states and a failed unit becomes an alert; journald is forwarded by a log shipper to a central store because a rebuilt host loses local logs. The same ideas return in containers: a Kubernetes liveness probe and restart policy play the role of `Restart=`, and resource limits there are the same control groups.""",
        quiz=(
            ("A unit has Requires=db.service but no After=. What happens at start?", "Both units are started in parallel", ("The database always starts first", "The unit refuses to load", "The database is never started"), "Requirement and ordering are independent."),
            ("Why prefer SIGTERM before SIGKILL?", "The process can handle it and shut down cleanly", ("SIGTERM is faster to deliver", "SIGKILL only works on zombies", "SIGTERM also removes the unit"), "SIGKILL cannot be caught."),
            ("Where should you override a setting in a packaged unit?", "In a drop-in created with systemctl edit", ("In the file under /usr/lib/systemd/system", "In /etc/rc.local", "In the service's journal"), "Package updates replace vendor files."),
        ),
        machine="linux-systemd-services",
        run=("journalctl -u metrics-agent --no-pager",),
    ),
    "linux-users-groups-sudo": Entry(
        explain="""The kernel knows numbers, not names. A process carries a user ID, a primary group ID and supplementary group IDs, and every permission check uses those. Names are looked up through the Name Service Switch (`/etc/nsswitch.conf`), which may consult local files, then SSSD talking to LDAP or Active Directory. `getent passwd alice` asks the same way the system does; reading `/etc/passwd` alone misses directory users.

#### Local files

`/etc/passwd` holds name, UID, primary GID, home and shell. `/etc/shadow` holds password hashes and ageing and is readable only by root. `/etc/group` lists supplementary members. Defaults for new accounts come from `/etc/login.defs`, `/etc/default/useradd` and `/etc/skel`.

#### Sessions

Group membership is read when a session is created. After `usermod -aG`, existing shells and already running services keep the old list until they are restarted or the user logs in again.

#### sudo

`sudo` runs a command as another user after matching a rule of the form `who host=(runas) command`. It logs each use, which is why it beats sharing the root password. Put rules in `/etc/sudoers.d/` and edit them with `visudo`, which refuses to save a syntax error that could otherwise disable sudo completely. Be careful what you allow: an editor, a pager, `find`, or a script the user can modify all give a full root shell.

PAM sits beneath logins and sudo and enforces password quality, lockout and access rules.""",
        diagram="""login (ssh)            name lookup                    privilege
   |                       |                              |
  PAM ---> account ok?   NSS: files, sss ---> AD / LDAP    sudo
   |                       |                              |  /etc/sudoers, sudoers.d
 session: UID, GID, supplementary groups  ------------->  match rule -> run as root
   |                                                      |
 shell                                              log to journal / secure""",
        example="""**The on-call group may restart one service and read its logs, nothing more.** Grant the group, not individuals, so joiners and leavers only change membership. Use full paths and exact arguments, and validate the file before relying on it.

Illustrative output (not captured from a live system):

```bash
$ sudo visudo -cf /etc/sudoers.d/oncall
/etc/sudoers.d/oncall: parsed OK
$ sudo -l -U alice
User alice may run the following commands on web01:
    (root) /usr/bin/systemctl restart orders, /usr/bin/journalctl -u orders
```

The file contains `%oncall ALL=(root) /usr/bin/systemctl restart orders, /usr/bin/journalctl -u orders`. `journalctl` may open a pager that can start a shell, so add the `NOEXEC:` tag or have people use `--no-pager` in an exact allowed command such as `/usr/bin/journalctl -u orders --no-pager`. A name containing a dot or ending in `~` in `/etc/sudoers.d` is skipped, a common reason a new rule appears to do nothing.""",
        commands="""getent passwd alice; id alice            # how the system resolves the account and its groups
sudo useradd -m -G oncall alice          # create with a home directory and an extra group
sudo usermod -aG docker alice            # append; -G without -a replaces the list
sudo chage -l alice                      # password and account expiry
sudo usermod -L alice; sudo usermod -e 1 alice   # lock the password and expire the account
sudo -l                                  # what you may run here
sudo visudo -cf /etc/sudoers.d/file      # syntax check
sudo grep sudo /var/log/secure           # who ran what (RHEL family)""",
        failures=(
            ("alice is not in the sudoers file.  This incident will be reported.", "sudo -l -U alice and id alice", "Add the user to the group that has the rule and log in again"),
            ("New group membership is not effective", "Compare id in the old shell with id alice", "End the session or restart the service that runs as the user"),
            ("A locked leaver can still log in with an SSH key", "Check authorized_keys and chage -l for an account expiry", "Expire the account and remove its keys"),
            ("sudo reports a parse error in a sudoers file", "visudo -c names the file and line", "Repair the file through pkexec, a root console or rescue boot"),
        ),
        real="""Most companies keep human accounts in Active Directory or an IdP and join Linux hosts with `realm join`, which configures SSSD. HR events then create and disable accounts in one place, and sudo rights attach to directory groups. Local accounts remain for services (no login shell) and a break-glass administrator whose password is vaulted and whose use raises an alert. Ansible deploys the sudoers fragments with `validate: /usr/sbin/visudo -cf %s`, and sudo and SSH events flow to the SIEM. Access reviews compare group membership with who still needs it. At scale the common failures are duplicated UIDs breaking NFS ownership, a directory outage that only cached credentials survive, and personal keys left on hosts after people leave.""",
        quiz=(
            ("Why must usermod -aG include -a?", "Without it the listed groups replace all supplementary groups", ("Without it the user is deleted", "It sets the primary group", "It applies the change to open sessions"), "-a means append."),
            ("Which command also shows users that come from a directory service?", "getent passwd", ("cat /etc/passwd", "cat /etc/shadow", "ls /home"), "getent follows nsswitch.conf."),
            ("Why is allowing sudo vim on one file dangerous?", "The editor can start a root shell", ("vim cannot write as root", "sudo ignores editors", "It disables logging for all users"), "Use sudoedit for file editing."),
        ),
        machine="linux-users-groups",
        run=("id sam",),
    ),
    "linux-disks-lvm-filesystems": Entry(
        explain="""A disk appears as a block device such as `/dev/sdb` or `/dev/nvme1n1`. On it you may create a partition table (GPT today), then either a filesystem directly or an LVM physical volume. A filesystem turns blocks into files and directories, and mounting attaches it at a directory.

#### LVM

LVM adds a layer between disks and filesystems. Physical volumes are pooled into a volume group, measured in extents (4 MiB by default), and logical volumes are carved from the pool. A volume can grow while mounted and can span disks, and you can add a disk without moving data. A linear volume that spans two disks is lost if either fails: LVM is flexibility, not redundancy, unless you use RAID volumes or a redundant array underneath.

#### XFS and ext4

XFS is the RHEL default. It grows online with `xfs_growfs` and cannot shrink. ext4 grows online with `resize2fs` and shrinks only when unmounted. `lvextend -r` resizes the filesystem in the same step.

#### Mounting at boot

`/etc/fstab` should use a UUID or an LVM path, because `/dev/sdX` names can change between boots. A missing device listed without `nofail` can drop the server into emergency mode. Network filesystems also need `_netdev`. Test with `mount -a` and `findmnt --verify` while you still have a shell.

#### Capacity

A filesystem can run out of blocks or of inodes, and a deleted file that a process still holds open keeps its space until the process closes it.""",
        diagram="""/dev/sdb     /dev/sdc            disks (or cloud volumes)
   PV           PV                pvcreate
    \\           /
     VG  vg_data                  vgcreate / vgextend: a pool of extents
    /           \\
 lv_app       lv_logs   (free)    lvcreate / lvextend
   XFS          XFS               mkfs.xfs / xfs_growfs
  /srv/app   /var/log/app         mount, persisted in /etc/fstab""",
        example="""**`/srv/app` is 92 percent full and a new 100 GB disk has been attached.** Confirm which device is new and empty before writing to it: `lsblk -f` must show no filesystem and no mount point. Then add it to the pool and grow the volume and filesystem together. Leave some of the group unallocated for snapshots and the next emergency.

Illustrative output (not captured from a live system):

```bash
$ lsblk -f /dev/sdc
NAME FSTYPE LABEL UUID MOUNTPOINTS
sdc
$ sudo pvcreate /dev/sdc && sudo vgextend vg_data /dev/sdc
  Physical volume "/dev/sdc" successfully created.
  Volume group "vg_data" successfully extended
$ sudo lvextend -r -L +60G /dev/vg_data/lv_app
$ df -h /srv/app
Filesystem                  Size  Used Avail Use% Mounted on
/dev/mapper/vg_data-lv_app  160G   92G   68G  58% /srv/app
```

No unmount or restart was needed. On a cloud VM where the existing volume was enlarged instead, the steps are `growpart` (if partitioned), `pvresize`, then `lvextend -r`.""",
        commands="""lsblk -f                        # devices, filesystems, mount points: check before any write
pvs; vgs; lvs -a -o +devices    # free space in the pool and where each volume lives
df -hT; df -i                   # space and inode use per filesystem
du -xsh /var/* | sort -h        # largest directories without crossing filesystems
lsof +L1                        # deleted files still held open
blkid /dev/vg_data/lv_app       # UUID for fstab
findmnt --verify                # check fstab before rebooting
smartctl -H /dev/sda            # drive health on physical hardware""",
        failures=(
            ("No space left on device while df -h shows free space", "df -i on that filesystem", "Remove or archive the large number of small files"),
            ("df shows full but du totals far less", "lsof +L1 for deleted open files", "Restart or signal the process holding the deleted file"),
            ("Server boots into emergency mode after an fstab edit", "journalctl -xb names the mount unit that failed", "Correct or comment the fstab line, then run systemctl daemon-reload and mount -a"),
            ("lvextend succeeded but the filesystem size did not change", "Compare lvs with df -h", "Grow the filesystem with xfs_growfs or resize2fs"),
        ),
        real="""In a company the disk usually comes from somewhere else: a SAN LUN from the storage team (with multipath), a virtual disk from VMware, or a volume that Terraform attaches to a cloud instance. Ansible then creates the volume group, filesystem and mount using the `community.general` and `ansible.posix` modules, so the layout is reproducible. Prometheus node_exporter supplies size, free space and inode metrics, and alerting on the predicted time to full gives more warning than a fixed percentage. Separate volumes for `/var/log` and application data stop one noisy component filling the root filesystem. Snapshots help with a risky change but live in the same group and on the same disks, so they are not backups.""",
        quiz=(
            ("Why use a UUID in /etc/fstab rather than /dev/sdb1?", "Device letters can change between boots", ("UUIDs mount faster", "XFS refuses device names", "UUIDs encrypt the filesystem"), "A UUID follows the filesystem."),
            ("Which statement about XFS is true?", "It can be grown online but not shrunk", ("It can be shrunk while mounted", "It must be unmounted to grow", "It cannot live on a logical volume"), "Plan sizes with that in mind."),
            ("What does a linear logical volume across two disks give you?", "More capacity, with loss of data if either disk fails", ("A mirrored copy of the data", "Automatic backups", "Striping with parity protection"), "LVM alone is not redundancy."),
        ),
        machine="linux-lvm-extend",
        run=("lsblk", "vgs", "df -h /data"),
    ),
}
