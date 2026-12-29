"""RHEL Linux: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "rhel-linux-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-rhel-subscription-and-repositories": Entry(
        explain="""RHEL packages are free of licence keys inside the operating system, but the content is not public: a system gets updates only after it proves who it is to a content service. That service is either Red Hat's CDN or a Red Hat Satellite server inside your network.

`subscription-manager register` sends an organisation ID and an activation key (or a user name and password). The service returns an **identity certificate** in `/etc/pki/consumer`. It then issues an **entitlement certificate** in `/etc/pki/entitlement`, which dnf presents over TLS when it downloads. The plugin writes the list of available repositories to `/etc/yum.repos.d/redhat.repo`; you switch them on and off with `subscription-manager repos`, not by editing that file, because it is regenerated.

Current subscriptions use Simple Content Access: once registered, a system can reach the content the organisation owns without attaching a particular subscription to it, so older runbooks with `attach --auto` steps are obsolete.

Two repositories matter on every host: **BaseOS** (the core system) and **AppStream** (applications, languages, databases). **CodeReady Builder** adds development headers and is off by default. Third-party repositories such as EPEL are not supported by Red Hat.

Design choices are about control. Registering straight to the CDN is simple but every host pulls whatever is newest, over the internet. Satellite keeps a local copy, freezes it into versioned **content views** and promotes them from dev to production, so both tiers install identical packages. You can also pin the minor release with `subscription-manager release --set`, which combined with Extended Update Support keeps a host on one minor version while still receiving selected fixes.""",
        diagram="""Red Hat CDN  --sync-->  Satellite (content view v12: Dev -> Test -> Prod)
                              |  HTTPS, client certificate
          +-------------------+-------------------+
          |                                       |
   web01  subscription-manager             db01  subscription-manager
   /etc/pki/consumer      identity         release locked to a minor version
   /etc/pki/entitlement   content access
   /etc/yum.repos.d/redhat.repo  ->  dnf""",
        example="""A new host `web07` must build from a Kickstart file without anyone typing a password. Use an activation key, which carries the repository selection and can be revoked without changing any user's account.

Illustrative output (not captured from a live system):

```bash
$ sudo subscription-manager register --org=1234567 --activationkey=rhel9-web
The system has been registered with ID: 6c0d...e41a
$ sudo subscription-manager repos --list-enabled | grep 'Repo ID'
Repo ID:   rhel-9-for-x86_64-baseos-rpms
Repo ID:   rhel-9-for-x86_64-appstream-rpms
$ sudo dnf repolist
repo id                             repo name
rhel-9-for-x86_64-appstream-rpms    Red Hat Enterprise Linux 9 for x86_64 - AppStream (RPMs)
rhel-9-for-x86_64-baseos-rpms       Red Hat Enterprise Linux 9 for x86_64 - BaseOS (RPMs)
```

A developer then asks for a `-devel` package that dnf cannot find. The answer is CodeReady Builder, not a random download: `subscription-manager repos --enable codeready-builder-for-rhel-9-x86_64-rpms`. Record that in the activation key or the Ansible role, otherwise the next rebuild of `web07` will not have it.""",
        commands="""sudo subscription-manager status          # overall registration state
sudo subscription-manager identity        # which organisation and system ID this host is
sudo subscription-manager repos --list-enabled   # what dnf is allowed to use
sudo subscription-manager release --show  # is the host pinned to a minor release
sudo dnf clean all && sudo dnf repolist -v       # refetch metadata and show base URLs
timedatectl                               # a wrong clock makes certificates look invalid""",
        failures=(
            ("This system is not registered with an entitlement server", "subscription-manager identity prints no system ID", "Register the host with the organisation ID and an activation key"),
            ("Cloned VMs replace each other in the portal", "Several hosts show the same identity output", "Run subscription-manager clean in the template and register each clone at first boot"),
            ("dnf fails with a certificate or TLS error against the content server", "timedatectl, and check the CA configured in /etc/rhsm/rhsm.conf", "Correct the clock or install the Satellite or proxy CA certificate"),
            ("A needed -devel package is reported as not found", "subscription-manager repos --list-enabled lacks CodeReady Builder", "Enable the CodeReady Builder repository for this release and architecture"),
        ),
        real="""Nobody registers hosts by hand. Terraform or VMware templates create the machine, Kickstart or cloud-init registers it with an activation key from a secret store, and Ansible (often the `redhat.rhel_system_roles.rhc` role) keeps registration and repositories correct. Satellite content views are published on a schedule and promoted after the test tier has run them for a while; a change ticket names the content view version, which makes rollback and audit concrete. Monitoring checks two things: hosts that have not checked in recently and hosts with outstanding security errata. At scale the usual problems are orphaned records left by destroyed VMs, an expired manifest on the Satellite that stops new content, and disk filling up on Satellite or its Capsule servers. CI image builds register, install, and unregister so no identity is baked into the image.""",
        quiz=(
            ("Which file should you not edit to enable a Red Hat repository?", "/etc/yum.repos.d/redhat.repo, because it is regenerated", ("/etc/sysctl.conf, because it is read-only", "/etc/dnf/dnf.conf, because dnf ignores it", "/etc/hosts, because the CDN uses IP addresses"), "Use subscription-manager repos --enable; the file is rewritten by the plugin."),
            ("Why put a Satellite server between hosts and the CDN?", "To serve a frozen, tested set of packages to each tier", ("To remove the need for registration", "To compile packages locally from source", "To replace dnf with a different package manager"), "Content views give identical, versioned content to hosts."),
            ("What does an activation key give you in automated builds?", "Registration without a personal password, with preset options", ("A permanent licence file baked into the image", "Root access to the Satellite server", "An offline copy of all repositories"), "Keys can be scoped and revoked independently of users."),
        ),
    ),
    _P + "02-package-management-with-dnf": Entry(
        explain="""**RPM** is the package format and the local database of what is installed: files, permissions, checksums, scripts and dependencies. **DNF** sits above it: it reads repository metadata, solves the dependency graph, downloads, verifies GPG signatures and hands the set to RPM as one transaction. (`yum` still exists on RHEL 8 and later as a name for dnf.)

Every transaction is recorded. `dnf history` lists them and `dnf history undo <id>` reverses one, but undo only works if the older package versions are still available in a repository. It is not a filesystem snapshot: package scripts that changed data are not reverted.

**BaseOS** content lives for the life of the major release. **AppStream** can offer several versions of a runtime; on RHEL 8 and 9 some are delivered as *module streams* (`dnf module list nodejs`), where you enable one stream and dnf follows it. RHEL 10 no longer uses modules, so there you pick a differently named package.

Kernels are installed side by side rather than replaced (`installonly_limit`, 3 by default), which is why you can boot the previous one.

Security updates carry advisory data. `dnf updateinfo` lists advisories by severity, and `dnf update --security` limits a change to packages that fix them. Red Hat **backports** fixes: the upstream version number often does not change, only the release suffix, so a scanner that compares version strings produces false alarms. Check the package changelog or the CVE page.

For reproducibility, the versionlock plugin holds a package, and a Satellite content view freezes the whole repository. Freezing the repository scales far better than locking packages host by host.""",
        diagram="""repo metadata (repomd) --> dnf solver --> download --> GPG check
                                                          |
                                                          v
                                   rpm transaction (scripts, files)
                                     |                    |
                                     v                    v
                               rpm database         dnf history (undo/redo)""",
        example="""An auditor's scanner reports that `openssl` on `web01` is "older than the fixed upstream version". Before upgrading anything, read what the installed package actually contains.

Illustrative output (not captured from a live system):

```bash
$ rpm -q openssl
openssl-3.0.7-27.el9.x86_64
$ rpm -q --changelog openssl | grep -m2 CVE
- Fix CVE-2023-3446 ...
- Fix CVE-2023-2975 ...
$ dnf updateinfo list --security openssl
RHSA-2024:0001  Moderate/Sec.  openssl-3.0.7-30.el9.x86_64
$ sudo dnf history | head -3
ID     | Command line              | Date and time    | Action(s) | Altered
    42 | update --security -y      | 2026-03-02 02:10 | Upgrade   |   11
```

The changelog shows fixes are backported, so the version string alone proves nothing. The `updateinfo` line shows there is still a newer advisory: apply that one with `dnf update --advisory=<id>`, record the transaction ID, and restart services that loaded the old library. The advisory number above is a placeholder; use the one your repositories report.""",
        commands="""dnf provides '*/bin/semanage'        # which package ships a missing command
rpm -qf /usr/sbin/sshd               # which installed package owns a file
rpm -V openssh-server                # files changed since install (S size, 5 digest, M mode)
dnf updateinfo summary               # outstanding advisories by type
dnf history info last                # exactly what the last transaction changed
dnf repoquery --requires --resolve httpd   # what a package pulls in""",
        failures=(
            ("Error: Failed to download metadata for repo", "dnf repolist -v for the URL, then curl it and check the clock and proxy", "Fix network, proxy or registration, then run dnf clean all"),
            ("Problem: nothing provides a required package during install", "dnf repoquery the missing name and list enabled repositories", "Enable the repository that ships the dependency instead of forcing the install"),
            ("GPG check FAILED for a package", "rpm -K on the downloaded file and compare the repo gpgkey setting", "Import the vendor's correct signing key and keep gpgcheck enabled"),
            ("A kernel upgrade fails with no space left on /boot", "df -h /boot and rpm -q kernel-core", "Remove the oldest kernels with dnf, keeping the running one and one fallback"),
        ),
        real="""Production hosts point at Satellite or an internal mirror, never directly at whatever is newest. Ansible's `dnf` module declares which packages must be present; golden images built with Image Builder or Packer carry the base set, and pipelines rebuild them monthly. A change record lists the content view version and the dnf transaction ID. Monitoring exports pending security errata and reboot-required state so that drift is visible. Common large-fleet problems are a hand-added third-party repository that drags in incompatible libraries, packages locked years ago and forgotten, and hosts whose dnf database is out of step after a transaction was killed mid-way (check with `dnf check`). Vulnerability management tools should be configured to use Red Hat's OVAL or CSAF data so backported fixes are recognised.""",
        quiz=(
            ("Why can a patched RHEL package still show an old upstream version number?", "Red Hat backports the fix and changes only the release suffix", ("The scanner reads the wrong architecture", "RPM never records version numbers", "Updates apply only after a second reboot"), "Check the changelog or advisory rather than the version alone."),
            ("What limits dnf history undo?", "The older package versions must still be available", ("It only works on the first transaction", "It needs an LVM snapshot to run", "It can reverse removals but not upgrades"), "Undo downloads and reinstalls previous versions; data changes by scripts stay."),
            ("Which command answers which package installed /usr/sbin/sshd?", "rpm -qf /usr/sbin/sshd", ("dnf search sshd", "rpm -qa sshd", "dnf history sshd"), "-qf queries the package that owns a file."),
        ),
    ),
    _P + "03-systemd-targets-and-services": Entry(
        explain="""systemd is PID 1. It reads **unit files** describing services, sockets, timers, mounts and targets, builds a dependency graph, and starts as much as it can in parallel. A **target** is a named group of units: `multi-user.target` is a normal server, `graphical.target` adds a desktop, `rescue.target` and `emergency.target` are for repair.

Two relationships are often confused. `Wants=` and `Requires=` pull another unit in; `After=` and `Before=` only order them. A service that needs the network up usually needs both `Wants=network-online.target` and `After=network-online.target`.

Unit files from packages live in `/usr/lib/systemd/system`. Local changes go in `/etc/systemd/system`, which takes precedence. Use `systemctl edit name` to create a drop-in rather than copying the whole file, so package updates still apply. Run `systemctl daemon-reload` after editing by hand.

`Type=` tells systemd when a service counts as started: `simple` as soon as it forks, `exec` once the binary has executed, `notify` when the program says it is ready, `forking` for classic daemons, `oneshot` for tasks that finish. A wrong type causes dependants to start too early or systemd to wait until timeout.

`Restart=on-failure` with `RestartSec=` handles crashes; a start rate limit stops a crash loop from spinning. Each service runs in its own control group, so `MemoryMax=`, `CPUQuota=` and `TasksMax=` contain it, and stopping the unit kills all its processes. Sandboxing options such as `ProtectSystem=`, `NoNewPrivileges=` and `User=` reduce what a compromised daemon can do. Logs go to the journal; it survives reboot only if `/var/log/journal` exists or `Storage=persistent` is set.""",
        diagram="""firmware -> bootloader -> kernel + initramfs -> systemd (PID 1)
   default.target -> multi-user.target
        |-- basic.target (mounts, swap, devices)
        |-- network-online.target
        |       '-- orders-api.service  (Wants= and After=)
        |-- sshd.service
        '-- timers.target -> backup.timer -> backup.service""",
        example="""`orders-api` was just deployed and will not start. Read the status before touching anything; the exit code systemd reports says which stage failed.

Illustrative output (not captured from a live system):

```bash
$ systemctl status orders-api
x orders-api.service - Orders API
     Loaded: loaded (/etc/systemd/system/orders-api.service; enabled)
     Active: failed (Result: exit-code)
    Process: 4121 ExecStart=/opt/orders/bin/api (code=exited, status=203/EXEC)
$ ls -lZ /opt/orders/bin/api
-rw-r--r--. 1 orders orders unconfined_u:object_r:usr_t:s0 18M api
```

`203/EXEC` means systemd could not execute the file at all, so application logs will be empty. Here the execute bit is missing: the pipeline copied the artifact without it. Fix the deploy step (`install -m 0755`), not just the host. After that, add resilience with a drop-in:

```bash
$ sudo systemctl edit orders-api
[Service]
Restart=on-failure
RestartSec=5
MemoryMax=1G
$ sudo systemctl restart orders-api && systemctl is-active orders-api
active
```""",
        commands="""systemctl --failed                     # anything broken since boot
journalctl -u orders-api -b -n 50      # the service's own messages this boot
systemctl cat orders-api               # unit file plus every drop-in actually in effect
systemctl show -p Restart,MemoryMax orders-api   # effective property values
systemd-analyze verify /etc/systemd/system/orders-api.service   # syntax and references
systemd-analyze critical-chain         # what delayed boot
systemctl get-default                  # which target the host boots into""",
        failures=(
            ("Main process exited with status=203/EXEC", "ls -l the ExecStart path and check its shebang line and SELinux label", "Correct the path, execute permission or interpreter line of the program"),
            ("Start request repeated too quickly", "journalctl -u for the first failure before the rate limit", "Fix the underlying crash, then run systemctl reset-failed and start again"),
            ("Edited unit file has no effect", "systemctl status warns that the unit changed on disk", "Run systemctl daemon-reload and restart the service"),
            ("Service starts before the network address exists at boot", "systemd-analyze critical-chain and the unit's After= lines", "Add Wants and After on network-online.target to the unit"),
        ),
        real="""Application teams ship the unit file in the same repository as the code, and Ansible's `systemd_service` module installs it, reloads and enables it, so a rebuilt host is identical. CI can run `systemd-analyze verify` before release. Monitoring watches unit state (node_exporter has a systemd collector) and restart counts, because `Restart=` can hide a crash loop behind a service that looks active. The journal is forwarded by rsyslog or an agent to Loki, Splunk or Elasticsearch, since local logs disappear with the host. At scale the recurring problems are units copied wholesale into `/etc` that silently ignore vendor fixes, missing resource limits that let one service starve the node, and containers: on RHEL, Podman workloads are commonly managed as systemd units through Quadlet, so the same tooling covers both.""",
        quiz=(
            ("What does After=network-online.target do on its own?", "It orders the units but does not pull the target in", ("It starts the network service immediately", "It restarts the unit when the network changes", "It makes the unit depend on DNS resolving"), "Ordering and requirement are separate; add Wants= as well."),
            ("Why use systemctl edit instead of editing the vendor unit file?", "A drop-in survives package updates and holds only your changes", ("It applies the change without any reload", "It is the only way to set the User option", "It disables SELinux for that unit"), "Files under /usr/lib are replaced on upgrade."),
            ("A service exits with 203/EXEC and its log is empty. Why is the log empty?", "The program never started, so it could not log anything", ("journald drops messages from failed units", "The log level is set too high", "Errors go only to the kernel ring buffer"), "systemd failed at the exec step."),
        ),
    ),
    _P + "04-firewalld-and-selinux": Entry(
        explain="""Two independent layers decide whether a network service works on RHEL. **firewalld** filters packets; it manages nftables rules in the kernel. **SELinux** is mandatory access control: it checks every access by a process against policy, whatever the file permissions say. A request must pass both.

firewalld groups rules into **zones**. A packet is matched to a zone first by source address, then by incoming interface, otherwise the default zone. Each zone lists allowed services, ports and rich rules. There is a **runtime** configuration (in force now) and a **permanent** one (loaded at reload or boot). Either add with `--permanent` and then `--reload`, or test at runtime and save with `--runtime-to-permanent`.

SELinux gives every process and object a label `user:role:type:level`; the common targeted policy mostly cares about the **type**. `httpd_t` may read `httpd_sys_content_t` but not `user_home_t`. Ports are labelled too, so a daemon cannot bind an unexpected one. **Booleans** switch common optional permissions such as letting a web server open network connections.

Modes are enforcing, permissive (log only) and disabled. Permissive is a diagnostic step, and can be applied to one domain with `semanage permissive -a` instead of the whole host. Turning SELinux off also means new files are not labelled, so re-enabling requires a full relabel.

Denials are recorded as **AVC** records in the audit log. Read them before changing policy: the usual answer is a label, a port type or a boolean. A custom module generated with `audit2allow` is the last resort, and it must be reviewed because it grants exactly what was attempted, including anything an attacker attempted.""",
        diagram="""client 192.0.2.10 -> eth0
      |  firewalld: source match -> zone, else interface zone
      v  allowed port/service?  --no--> rejected
   kernel socket
      |  SELinux: may httpd_t bind/read this type?  --no--> EACCES + AVC log
      v
   httpd (httpd_t) -> /srv/site (httpd_sys_content_t)
                   -> db01:5432  (boolean httpd_can_network_connect)""",
        example="""nginx on `web01` returns `502 Bad Gateway` after being pointed at an application on port 8500. The application answers `curl` from the same host, and the firewall is irrelevant because the connection never leaves the machine.

Illustrative output (not captured from a live system):

```bash
$ sudo ausearch -m AVC -ts recent | tail -1
type=AVC msg=audit(...): avc:  denied  { name_connect } for  pid=1802 comm="nginx" dest=8500 scontext=system_u:system_r:httpd_t:s0 tcontext=system_u:object_r:unreserved_port_t:s0 tclass=tcp_socket permissive=0
$ getsebool httpd_can_network_connect
httpd_can_network_connect --> off
```

Read the record: source type `httpd_t`, action `name_connect`, target port type. Two reasonable fixes exist. The boolean allows the web server to connect anywhere, which is broad. Labelling the one port is narrower: `semanage port -a -t http_port_t -p tcp 8500`. Choose the narrow one when the backend is a single known port, the boolean when backends are remote and varied. Do not use `setenforce 0` as the fix; it also removes protection from every other service.""",
        commands="""sudo firewall-cmd --get-active-zones            # which zone each interface or source is in
sudo firewall-cmd --list-all --zone=public      # what is allowed there right now
sudo firewall-cmd --list-all --permanent        # what returns after a reload
sestatus                                        # mode and policy
sudo ausearch -m AVC -ts recent                 # denials, newest window
ls -Z /srv/site && matchpathcon /srv/site       # current label against expected label
sudo semanage boolean -l | grep httpd           # optional permissions and their meaning""",
        failures=(
            ("Port works until the next reload or reboot", "Compare --list-all with --list-all --permanent", "Add the rule with --permanent and reload firewalld"),
            ("403 Forbidden although file permissions are correct", "ls -Z on the path and ausearch -m AVC", "Record the right file context with semanage fcontext and run restorecon"),
            ("Service fails with permission denied binding to its port", "semanage port -l for the port and the AVC record", "Add the port to the service's SELinux port type with semanage port"),
            ("Files moved from a home directory are unreadable by the service", "ls -Z shows user_home_t on the moved files", "Run restorecon on the destination so the files get the path's default label"),
        ),
        real="""Security baselines such as CIS require enforcing mode and a default-deny inbound policy, so both are checked by OpenSCAP scans. Teams express rules as code with the `firewall` and `selinux` RHEL system roles, which makes a rule reviewable in a pull request and repeatable on rebuild. Host firewalls complement cloud security groups and datacentre firewalls: the network team controls who can reach the subnet, firewalld controls what the host accepts if something inside is compromised. AVC records are shipped to the SIEM; a burst of denials from a web server domain is a useful intrusion signal. The usual failures at scale are hand-added runtime rules that vanish at patch reboot, and vendor installers that ask to disable SELinux, which should become a ticket for a policy module or boolean instead.""",
        quiz=(
            ("A service is allowed in firewalld but still cannot bind its new port. What is the likely layer?", "SELinux port labelling", ("The DNS resolver", "The package database", "The routing table"), "firewalld filters traffic; SELinux controls which ports a domain may bind."),
            ("Why is audit2allow a last resort?", "It grants whatever was denied without judging if it should be", ("It only works while SELinux is disabled", "It deletes the existing policy modules", "Its modules expire at the next reboot"), "Review the AVC first; labels and booleans usually solve it."),
            ("What is the difference between permanent and runtime firewalld configuration?", "Permanent is loaded on reload; runtime is what is enforced now", ("Permanent applies to IPv4 and runtime to IPv6", "Runtime rules are stricter than permanent ones", "Permanent rules need no root access"), "A --permanent change alone is not active yet."),
        ),
    ),
    _P + "05-storage-and-lvm-on-rhel": Entry(
        explain="""Block storage on RHEL is layered. A disk or SAN LUN is marked as a **physical volume** (PV). PVs are pooled into a **volume group** (VG). From the pool you carve **logical volumes** (LV), and on an LV you make a filesystem, XFS by default, and mount it. The value is that the layers can change independently: add a disk to the VG, extend an LV and grow its filesystem while applications keep running.

LVM allocates in fixed **extents**. A linear LV uses space on one PV after another; `--type raid1` or striping changes that. A classic snapshot records changed blocks into a reserved area and becomes invalid if that area fills. **Thin provisioning** promises more space than exists, with thin snapshots that are cheap, but a full thin pool corrupts or freezes writers, so it must be monitored.

XFS grows online with `xfs_growfs` and cannot be shrunk. ext4 grows online and shrinks only unmounted. `lvextend -r` grows the volume and filesystem in one step.

For persistence, `/etc/fstab` should refer to filesystem UUIDs or `/dev/mapper/vg-lv` names, never `/dev/sdX`, which can change between boots. A wrong fstab line can drop the host into emergency mode; `nofail` suits data volumes that must not block boot.

RHEL 9 and later keep a **devices file** (`/etc/lvm/devices/system.devices`) listing which disks LVM may use, so a disk moved from another host may be ignored until you add it with `lvmdevices --adddev`.

LVM is not a backup or, in its linear form, redundancy: losing one PV loses the volumes on it. Redundancy comes from the array, RAID or replication.""",
        diagram="""/dev/sdb        /dev/sdc         (disks or SAN LUNs via multipath)
   | pvcreate      | pvcreate
   +------ vg_data (pool of extents) ------+
              |                    |       '-- free space kept for emergencies
        lv_pgdata (XFS)      lv_logs (XFS)
              |                    |
          /var/lib/pgsql      /var/log/app        <- /etc/fstab by UUID""",
        example="""`/var/lib/pgsql` on `db01` is at 92 percent. There is a new 200 GiB LUN but the database cannot be stopped.

Illustrative output (not captured from a live system):

```bash
$ df -h /var/lib/pgsql
Filesystem                     Size  Used Avail Use% Mounted on
/dev/mapper/vg_data-lv_pgdata  200G  184G   16G  92% /var/lib/pgsql
$ sudo pvcreate /dev/sdc && sudo vgextend vg_data /dev/sdc
  Physical volume "/dev/sdc" successfully created.
  Volume group "vg_data" successfully extended
$ sudo lvextend -r -L +100G vg_data/lv_pgdata
$ df -h /var/lib/pgsql
/dev/mapper/vg_data-lv_pgdata  300G  186G  115G  62% /var/lib/pgsql
```

Add only 100 GiB, not the whole LUN. XFS cannot give space back, and the unused 100 GiB can go to whichever volume fills next. Before touching anything, confirm the new device really is empty with `lsblk -f` and `wipefs /dev/sdc` (which only lists signatures when given no options): `pvcreate` on the wrong LUN destroys another system's data.""",
        commands="""lsblk -f                              # devices, filesystems, mount points: identify the right disk
sudo pvs && sudo vgs && sudo lvs -a -o +devices   # pool, free space, where each LV lives
df -hT && df -i                       # space and inodes per filesystem, with type
findmnt --verify                      # check /etc/fstab before rebooting
sudo lvs -o lv_name,data_percent,metadata_percent   # thin pool fill level
sudo multipath -ll                    # every SAN path up""",
        failures=(
            ("df shows the same size after lvextend", "lvs shows the new LV size but df the old filesystem size", "Grow the filesystem with xfs_growfs, or use lvextend with the -r option"),
            ("Host boots into emergency mode after an fstab change", "journalctl -b for the failed mount unit", "Fix the fstab entry from the emergency shell and test with mount -a"),
            ("No space left on device although df shows free space", "df -i shows all inodes used", "Delete or archive the mass of small files that consumed the inodes"),
            ("Disk moved from another RHEL 9 host shows no volume group", "lsblk sees the disk but pvs does not list it", "Add the device with lvmdevices --adddev and activate the volume group"),
        ),
        real="""The storage team presents LUNs from an array such as NetApp or Dell EMC, or the cloud team attaches volumes with Terraform; Ansible's `storage` system role then builds VG, LV, filesystem and fstab entry. Separate volumes for `/var`, `/var/log`, `/var/lib` and databases stop one noisy log from filling the root filesystem, and CIS benchmarks ask for that split. Prometheus node_exporter provides filesystem space and inode metrics; alert on projected time to full, not only on a percentage. SAN hosts run device-mapper-multipath so a failed path does not stop I/O, and the multipath device, not an underlying `sdX`, is what becomes the PV. Backups run through Commvault, Veeam or database-native tools; an LVM snapshot is only a short-lived consistency point for them. Common incidents are full thin pools and snapshots left for months.""",
        quiz=(
            ("Why leave free space in a volume group rather than allocating everything?", "XFS cannot shrink, so spare space is the only flexibility", ("LVM refuses to create a full volume group", "Filesystems run faster only when the group is empty", "The kernel needs it for swap files"), "Grow volumes on demand from the free pool."),
            ("What happens when a classic LVM snapshot area fills up?", "The snapshot becomes invalid and unusable", ("The origin volume is deleted", "The snapshot grows without limit", "Writes to the origin are rejected"), "The origin keeps working; the snapshot is lost unless autoextended."),
            ("Why should fstab use UUIDs instead of /dev/sdb1?", "Kernel device names can change between boots", ("UUIDs make mounts faster", "sdX names are not allowed by systemd", "UUIDs encrypt the filesystem"), "Stable identifiers avoid mounting the wrong disk."),
        ),
    ),
    _P + "06-sssd-and-identity-integration": Entry(
        explain="""Local accounts do not scale: leavers keep access and every host drifts. RHEL hosts instead use a central directory, most often Active Directory or Red Hat Identity Management (IdM, based on FreeIPA), through **SSSD**.

SSSD is a daemon between the operating system and the directory. **NSS** asks it who a user is and which groups they have; **PAM** asks it to authenticate and authorise a login. Kerberos proves the password without sending it to every service, LDAP supplies identity data, and SSSD caches both so that known users can still log in during an outage when `cache_credentials` is enabled.

`realm join` discovers the domain through DNS SRV records, creates a computer account, writes a host keytab at `/etc/krb5.keytab`, generates `/etc/sssd/sssd.conf` (which must be owned by root with mode 0600) and enables SSSD. `authselect` manages the PAM and NSS configuration; editing those files by hand is overwritten.

With the AD provider, POSIX IDs are by default computed from the Windows SID, so every host derives the same UID without changing AD. Choosing `ldap_id_mapping = false` uses POSIX attributes stored in the directory instead. Mixing the two across a fleet breaks NFS ownership.

Authentication is not authorisation. A freshly joined host may allow every domain user to log in; restrict it with `realm permit -g` or AD group policy, and grant sudo to groups through `/etc/sudoers.d`. Three prerequisites cause most join failures: DNS pointing at the domain's servers, clocks within the Kerberos tolerance (5 minutes by default) and reachable ports.""",
        diagram="""ssh alice@web01
   sshd -> PAM -> SSSD ------ Kerberos (88) ------> domain controller
          NSS -> SSSD ------ LDAP (389/636) ------> domain controller
                   |                                (found via DNS SRV)
                 local cache (offline logins)
   /etc/krb5.keytab  = this host's own credential
   sudoers: %linux-admins -> root commands""",
        example="""`web01` must accept logins from the `linux-admins` AD group only.

Illustrative output (not captured from a live system):

```bash
$ sudo dnf install -y realmd sssd adcli oddjob oddjob-mkhomedir
$ realm discover ad.example.com
ad.example.com
  type: kerberos
  realm-name: AD.EXAMPLE.COM
  configured: no
$ sudo realm join -U joinadmin ad.example.com
$ sudo realm deny --all
$ sudo realm permit -g linux-admins@ad.example.com
$ id alice@ad.example.com
uid=1234401105(alice@ad.example.com) gid=1234400513(domain users@ad.example.com) groups=...,1234401201(linux-admins@ad.example.com)
```

Run `realm discover` first: if it fails, the problem is DNS, and no join option will help. Deny everything before permitting the group, so access is a deliberate list. Then add `/etc/sudoers.d/linux-admins` with `%linux-admins@ad.example.com ALL=(ALL) ALL` and validate it with `visudo -cf`. Keep one local break-glass account whose password is vaulted, for the day the directory is unreachable and nothing is cached.""",
        commands="""realm list                               # joined domain and who may log in
sudo sssctl domain-status ad.example.com  # online or offline, which server
sudo sssctl user-checks alice@ad.example.com   # NSS and PAM results for one user
sudo adcli testjoin                       # is the computer account still valid
sudo klist -kt /etc/krb5.keytab           # host principals in the keytab
sudo sss_cache -E                         # expire cached entries after a group change
journalctl -u sssd -b                     # provider errors""",
        failures=(
            ("realm discover reports no such realm", "dig SRV _ldap._tcp.ad.example.com from the host", "Point the host's DNS resolvers at servers that serve the AD zone"),
            ("Kerberos reports Clock skew too great", "chronyc tracking on the host and compare with the domain controller", "Synchronise time with chrony against the domain's time source"),
            ("A user's new group membership is not visible on the host", "id shows the old list while the directory shows the new one", "Expire the SSSD cache with sss_cache and start a new login session"),
            ("SSSD fails to start after editing its configuration", "journalctl -u sssd and ls -l /etc/sssd/sssd.conf", "Set sssd.conf to root ownership with mode 0600 and correct the syntax error"),
        ),
        real="""Joining is automated: Ansible runs after provisioning, using a delegated service account that may only join computers into one organisational unit, with its password pulled from Vault. Decommissioning removes the computer object. Access follows HR: the identity governance system adds people to AD groups, and hosts grant login and sudo to those groups, never to individuals. SSH keys for AD users are often replaced by Kerberos single sign-on or by short-lived certificates through a privileged access tool. Logins and sudo use are forwarded to the SIEM. At scale the failures are overly broad access filters, enumeration switched on against a huge directory, stale computer accounts, keytabs broken by cloning a joined VM, and a firewall change that blocks the Kerberos ports to one datacentre.""",
        quiz=(
            ("What lets a cached user log in when the domain controller is unreachable?", "SSSD credential caching", ("The host keytab alone", "A copy of the user in /etc/passwd", "Kerberos ticket forwarding"), "cache_credentials stores a hash from an earlier successful login."),
            ("Why must a joined VM not be cloned?", "Clones share one computer account and keytab, which then conflict", ("Cloning disables PAM permanently", "The clone loses its package database", "SSSD cannot run on virtual hardware"), "Join at first boot, after cloning."),
            ("A user authenticates but should not be allowed on this server. What controls that?", "The access provider rules, for example realm permit", ("The Kerberos ticket lifetime", "The LDAP port number", "The UID mapping range"), "Authentication proves identity; authorisation is separate."),
        ),
    ),
    _P + "07-kernel-tuning-and-kdump": Entry(
        explain="""Kernel behaviour is changed at three levels. **Runtime parameters** under `/proc/sys` are read and written with `sysctl` and made persistent in `/etc/sysctl.d/*.conf`. **Boot parameters** on the kernel command line are managed with `grubby` and need a reboot. **tuned** applies a named profile (`throughput-performance`, `latency-performance`, `virtual-guest` and others) that sets many of these together and keeps them applied.

Tune from a measured problem, not from a list found online. Each setting trades something: a low `vm.swappiness` keeps anonymous memory resident longer at the expense of file cache; large socket buffers cost memory per connection; static huge pages (`vm.nr_hugepages`) help large databases but the reserved memory is unavailable to everything else.

**kdump** is how you find out why a kernel died. A slice of RAM is reserved at boot (`crashkernel=`) for a second kernel. On a panic the running kernel jumps into it with `kexec`; that small environment copies the dead kernel's memory to disk or to NFS or SSH, filtered and compressed by `makedumpfile`, then reboots. The result lands in `/var/crash` by default and is analysed with the `crash` tool plus the matching `kernel-debuginfo` package.

Without a reservation or with a full target there is no dump, and you find out only after the crash you needed it for. So test it in a maintenance window. Hangs do not panic by themselves; for those you may enable `kernel.hung_task_panic`, or trigger an NMI from the BMC with `kernel.unknown_nmi_panic` set, deliberately choosing a reboot with evidence over a frozen host.""",
        diagram="""boot: kernel cmdline crashkernel=... -> reserves RAM for capture kernel
      kdump.service loads capture kernel + initramfs into that region
panic -> kexec into capture kernel -> makedumpfile (filter, compress)
      -> /var/crash/<host-date>/vmcore   (or NFS / SSH target)
      -> reboot -> analyse: crash vmlinux(debuginfo) vmcore""",
        example="""A database host rebooted overnight and `/var/crash` is empty. Prove that kdump can work before the next event.

Illustrative output (not captured from a live system):

```bash
$ sudo kdumpctl status
kdump: Kdump is operational
$ grep -o 'crashkernel=[^ ]*' /proc/cmdline
crashkernel=1G-4G:192M,4G-64G:256M,64G-:512M
$ grep -E '^(path|core_collector)' /etc/kdump.conf
path /var/crash
core_collector makedumpfile -l --message-level 7 -d 31
$ df -h /var
/dev/mapper/rhel-var   10G  9.6G  410M  96% /var
```

The service is fine, but the target has 410 MB free on a host with hundreds of gigabytes of RAM; even filtered, a dump can be several gigabytes. Move the target to a larger volume or to a remote share, then run `kdumpctl restart`. Finally test with `echo c > /proc/sysrq-trigger` in a maintenance window. That command crashes the machine immediately, so drain it from the cluster first.""",
        commands="""sudo tuned-adm active && tuned-adm recommend   # current and suggested profile
sysctl vm.swappiness net.core.somaxconn        # read values before changing
sudo sysctl --system                           # load every sysctl.d file and show the order
sudo grubby --info=DEFAULT                     # kernel arguments for the default entry
sudo kdumpctl status                           # capture kernel loaded
sudo kdumpctl showmem                          # memory reserved for the capture kernel
ls -l /var/crash                               # dumps already collected""",
        failures=(
            ("kdump service fails with no memory reserved for crash kernel", "cat /proc/cmdline for a crashkernel argument", "Add a crashkernel reservation with grubby and reboot"),
            ("A panic produces no vmcore although kdump is enabled", "Check free space on the dump target and the console log of the capture kernel", "Point kdump.conf at a target with enough space and test it again"),
            ("A sysctl value reverts after reboot", "sysctl --system output shows which file applied last", "Put the setting in a higher-numbered file under /etc/sysctl.d"),
            ("A manually set value is changed back while the host runs", "tuned-adm active and the profile's tuned.conf", "Create a custom tuned profile that includes your setting"),
        ),
        real="""Kernel settings are part of the build: Ansible's `kernel_settings` system role or a custom tuned profile is applied per host class (database, hypervisor, gateway), reviewed in Git, and tested with a benchmark before rollout. Vendors such as SAP and Oracle publish required values, which become the profile. kdump is enabled in the golden image and its target is monitored; a new file in `/var/crash` should raise a ticket, because an automatic reboot otherwise hides the event. vmcores contain memory, including passwords and customer data, so they are access-controlled and shared with Red Hat support only through the proper case upload. Correlate with BMC logs (iDRAC or iLO) to separate hardware faults, such as machine check errors, from software panics. At scale, forgotten one-off `sysctl -w` changes are the classic source of hosts that behave differently.""",
        quiz=(
            ("Why does kdump need memory reserved at boot?", "The capture kernel must run without touching the dead kernel's memory", ("The dump file is kept permanently in RAM", "sysctl cannot run without it", "It speeds up normal disk writes"), "The reserved region is never used by the running system."),
            ("What is the risk of setting vm.nr_hugepages very high?", "The reserved memory is unavailable to other processes", ("The kernel stops using swap forever", "Filesystems become read-only", "The CPU frequency is locked"), "Static huge pages are carved out up front."),
            ("Where should a persistent sysctl setting go?", "A file under /etc/sysctl.d", ("/proc/sys directly", "/etc/fstab", "The package's file in /usr/lib/sysctl.d"), "/proc/sys writes vanish at reboot and vendor files are replaced."),
        ),
    ),
    _P + "08-auditd-and-compliance": Entry(
        explain="""Application logs say what a program chose to report. The **Linux audit system** records what actually happened at the kernel boundary: who opened a file, ran a command, changed an account or was denied by SELinux. Rules live in the kernel; matching events go to `auditd`, which writes `/var/log/audit/audit.log`.

There are two main rule types. A **watch** follows a path: `-w /etc/passwd -p wa -k identity` records writes and attribute changes and tags them with a key. A **syscall rule** matches calls with filters, for example every `execve` by a real user. The `auid` (login UID) stays with a session through `sudo` and `su`, so you can name the person behind a root action.

Permanent rules go in `/etc/audit/rules.d/*.rules` and are compiled and loaded with `augenrules --load`. A final `-e 2` locks the configuration until reboot, so an intruder cannot quietly remove rules.

Volume is the design problem. Auditing every syscall floods disks and the kernel backlog queue. Choose events that answer real questions: identity files, sudoers, SSH configuration, kernel modules, time changes, privilege escalation. In `auditd.conf` decide what happens when space runs low; some regimes require halting the host rather than losing records.

Compliance adds two more tools. **OpenSCAP** evaluates the host against a profile such as CIS or STIG from the `scap-security-guide` package and produces a report. **AIDE** keeps a database of file checksums and reports changes. None of these proves security; they provide evidence that controls exist and record when something deviated.""",
        diagram="""process -> syscall -> kernel audit rules (match) -> backlog queue
                                                    |
                                                  auditd -> audit.log
                                                    |
                                   log forwarder -> SIEM (alerts, retention)
scheduled: oscap (CIS profile) -> HTML report     aide --check -> changes""",
        example="""Someone changed `/etc/sudoers.d/` on `web01` and the team needs to know who.

Illustrative output (not captured from a live system):

```bash
$ cat /etc/audit/rules.d/50-priv.rules
-w /etc/sudoers -p wa -k priv_change
-w /etc/sudoers.d/ -p wa -k priv_change
$ sudo augenrules --load
$ sudo ausearch -k priv_change -i | grep -E 'type=(SYSCALL|PATH)' | tail -2
type=PATH msg=audit(...): item=1 name=/etc/sudoers.d/90-temp ... nametype=CREATE
type=SYSCALL msg=audit(...): arch=x86_64 syscall=openat success=yes ... auid=alice uid=root ... comm=vim key=priv_change
```

`uid=root` alone would be useless; `auid=alice` shows that Alice logged in and then became root. The rule only records from the moment it is loaded, so it must be in the baseline before the incident. If the file was changed by configuration management, `auid` is that automation account, and the matching change should exist in Git. An unexplained `auid` is the finding.""",
        commands="""sudo auditctl -s                  # enabled state, lost events and backlog
sudo auditctl -l                  # rules loaded in the kernel
sudo ausearch -k priv_change -i   # events for one key, IDs translated to names
sudo aureport --auth --summary    # authentication activity
sudo oscap info /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml   # available profiles
sudo oscap xccdf eval --profile xccdf_org.ssgproject.content_profile_cis --report /root/cis.html /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml
sudo aide --check                 # files changed since the baseline database""",
        failures=(
            ("Kernel log shows audit backlog limit exceeded", "auditctl -s for the lost counter and ausearch for the noisiest key", "Narrow the noisy rules and raise the backlog limit in the rules file"),
            ("New rules are not loaded after editing rules.d", "auditctl -s shows the configuration is locked", "Reboot the host, because an immutable rule set cannot be changed live"),
            ("systemctl restart auditd is refused", "systemctl cat auditd shows manual stop is disallowed", "Reload rules with augenrules, or restart using the service command"),
            ("Remediation from a compliance scan breaks an application", "Compare the failed rule with what the application needs", "Tailor the profile with a documented exception and test remediation before rollout"),
        ),
        real="""The security team owns the baseline and the platform team implements it: Ansible applies audit rules and hardening, Image Builder can build images against a SCAP profile, and Satellite or a scheduled job collects reports. Events are forwarded off the host immediately, because an intruder with root can edit local files. The SIEM alerts on a short list, such as audit configuration changes, new privileged accounts and kernel module loads. Retention is set by the regulation (for example PCI DSS asks for a year). Exceptions are tracked with an owner and an expiry date rather than silently disabled rules. At scale the pain is event volume and cost, `/var/log/audit` filling on busy hosts, and auditors asking for evidence over time, which only scheduled, stored scan results can give.""",
        quiz=(
            ("What does the auid field add to an audit event?", "It identifies the original login user even after sudo", ("It is the audit daemon's process ID", "It numbers events in sequence", "It gives the SELinux type"), "The login UID follows the session."),
            ("What is the effect of ending the rules with -e 2?", "Rules cannot be changed until the next reboot", ("Every event is written twice", "auditd stops logging after two days", "Only two rules are loaded"), "It protects the configuration from tampering at runtime."),
            ("Why forward audit logs off the host?", "A user with root could alter or delete local logs", ("auditd cannot write to local disks", "SELinux blocks reading them locally", "Local logs omit user names"), "Central copies preserve evidence."),
        ),
    ),
    _P + "09-patching-and-lifecycle": Entry(
        explain="""A RHEL major release has a published lifecycle of about ten years of standard support, split into a Full Support phase and a Maintenance phase. Minor releases (9.3, 9.4) arrive regularly, and unless you subscribe to **Extended Update Support** (EUS) for particular minors, fixes are delivered for the current one only. So "we never update minors" quietly means "we stopped receiving fixes".

Errata come as security (RHSA), bug fix (RHBA) and enhancement (RHEA) advisories. `dnf update --security` limits a change to packages with security advisories.

Installing a package does not load it. Running processes keep the old library in memory and the old kernel keeps running until reboot. `needs-restarting` (from `dnf-utils`) reports both. **kpatch** live patching covers selected kernel CVEs without a reboot, as a way to delay, not avoid, the next one.

A safe process is: inventory, test on a representative tier, freeze content, patch production in waves behind load balancer drains, verify health, and keep a way back. The way back may be the previous kernel in GRUB, `dnf history undo`, or, most reliably, a VM snapshot or an LVM snapshot taken just before (Boom can create bootable LVM snapshots).

Major upgrades use **Leapp**: `leapp preupgrade` produces a report of inhibitors without changing anything, and `leapp upgrade` performs the move through a special boot. It supports only adjacent majors. Many teams rebuild on the new release and migrate the workload instead, which is cleaner when the host is described as code.""",
        diagram="""advisory -> Satellite content view v13
   -> Dev (day 0) -> Test (day 3) -> Prod wave 1 (day 7) -> wave 2 (day 9)
per host: drain from LB -> snapshot -> dnf update --security -> reboot
          -> health check -> return to LB     (fail: stop the wave, revert)""",
        example="""Sixty web hosts need a kernel and glibc fix. Patching all at once would take the site down, so patch ten at a time behind the load balancer. On one host the sequence is as follows.

Illustrative output (not captured from a live system):

```bash
$ dnf updateinfo summary
    14 Security notice(s)
         3 Important Security notice(s)
$ sudo dnf update -y --security
$ sudo needs-restarting -r
Core libraries or services have been updated since boot-up:
  * glibc
  * kernel
Reboot is required to fully utilize these updates.
$ sudo systemctl reboot
$ uname -r
5.14.0-427.el9.x86_64
$ curl -fsS http://localhost/healthz
ok
```

The batch size comes from capacity: if the site survives with 50 of 60 hosts, ten is the maximum, with no slack for an unrelated failure, so eight is safer. Ansible's `serial` keyword expresses the wave and `max_fail_percentage: 0` stops the rollout at the first bad host.""",
        commands="""cat /etc/redhat-release && uname -r        # release and running kernel
dnf updateinfo list --security             # outstanding security advisories
dnf update --assumeno --security           # preview the transaction without applying
sudo needs-restarting -r                   # exit status 1 means reboot required
sudo needs-restarting -s                   # services still using old files
sudo grubby --default-kernel               # which kernel will boot next
sudo leapp preupgrade                      # major upgrade report: /var/log/leapp/leapp-report.txt""",
        failures=(
            ("Scanner still reports the kernel CVE after patching", "uname -r differs from the newest installed kernel-core", "Reboot into the new kernel and check the default boot entry"),
            ("No updates offered although fixes exist upstream", "subscription-manager release --show reveals an old pinned minor", "Unset or advance the release lock, or obtain EUS coverage for that minor"),
            ("Host does not come back after reboot", "Watch the BMC or VM console for the boot error", "Boot the previous kernel from GRUB, or revert the snapshot"),
            ("leapp preupgrade reports inhibitors", "Read /var/log/leapp/leapp-report.txt for each inhibitor's remediation", "Resolve every inhibitor and rerun the preupgrade until it is clean"),
        ),
        real="""Patching is a calendar, not an event: a monthly cycle with an emergency path for actively exploited flaws. Change management approves the content view version and wave plan once, then Ansible Automation Platform executes it. Before each wave the job checks monitoring and backups; during it, alerts for the drained hosts are silenced in Alertmanager; after it, a report of kernel versions and remaining errata goes to the security team. Database and cluster nodes are patched one at a time with a controlled failover (Pacemaker `standby`). The long tail is what hurts: hosts excluded once and forgotten, applications certified only on an old minor, and reboots deferred indefinitely. An SLA such as critical within 14 days, measured from Satellite or scanner data, keeps the tail visible.""",
        quiz=(
            ("After dnf updates glibc, why might processes still be vulnerable?", "They keep the old library mapped until restarted", ("dnf only downloads glibc and never installs it", "glibc is loaded from the network each time", "The update applies at the next subscription refresh"), "Restart services or reboot."),
            ("What does leapp preupgrade change on the system's release?", "Nothing; it only reports what would block the upgrade", ("It upgrades the kernel only", "It removes third-party packages", "It switches repositories permanently"), "It is an assessment step."),
            ("What should decide the size of a patching wave behind a load balancer?", "How many hosts can be out while still meeting demand", ("The number of advisories in the update", "The size of the downloaded packages", "The alphabetical order of host names"), "Capacity headroom sets the batch size."),
        ),
    ),
    _P + "10-enterprise-rhel-operations": Entry(
        explain="""Running ten RHEL hosts is administration; running two thousand is an engineering system. The aim is that any host can be rebuilt from definitions and that differences between hosts are intentional.

The lifecycle has stages. **Provision** with a Kickstart file or a golden image built by Image Builder or Packer; RHEL also offers *image mode*, where the OS is built and updated as a bootable container image with `bootc`. **Configure** with Ansible, using the RHEL system roles for time, storage, network, SELinux, firewall and logging so the same playbook works across major releases. **Content** comes from Satellite content views. **Observe** with metrics, logs and Red Hat Insights, which analyses uploaded system data for known problems and CVEs. **Retire** by removing the host from directory, monitoring, Satellite and backup.

Availability is designed above the single host: stateless services behind load balancers, databases replicated, and Pacemaker with fencing where a shared resource must fail over. A cluster without working fencing risks two nodes writing the same data.

Support is part of operations. `sos report` collects configuration and logs for a support case; `sar` from sysstat or Performance Co-Pilot gives history so you can compare the bad hour with a normal one.

The trade-off to manage is standardisation against flexibility. A small number of host profiles, each with an owner, is maintainable; per-team snowflakes are not. Exceptions should be recorded with a reason and an end date, and drift should be detected by running configuration in check mode on a schedule.""",
        diagram="""Git (kickstart, playbooks, inventory)
   | CI: lint, test on a throwaway VM
   v
provision (Terraform/vSphere + image) -> configure (Ansible) -> in service
   content: Satellite     identity: AD/IdM     secrets: Vault
   observe: node_exporter/PCP -> Prometheus; rsyslog -> SIEM; Insights
   retire: remove from DNS, IdM, Satellite, monitoring, backup""",
        example="""Users report that `app03` is slow every night while `app01` and `app02`, built the same way, are not. Compare before theorising.

Illustrative output (not captured from a live system):

```bash
$ ansible-playbook site.yml --limit app03 --check --diff
TASK [kernel settings] ... changed: [app03]
-vm.swappiness = 60
+vm.swappiness = 10
$ sar -B -s 01:00:00 -e 02:00:00 | tail -1
Average:    812.4  9021.7  ...
$ sudo sos report --batch --case-id 01234567
Your sosreport has been generated and saved in:
  /var/tmp/sosreport-app03-....tar.xz
```

Check mode shows `app03` drifted from the role: somebody changed a kernel setting by hand. `sar` shows the paging activity in the bad hour, which gives a reason rather than a guess. Apply the playbook, then compare the same window the next night. If the values matched and the host still differed, open a case and attach the sos report; review it first, as it can contain host names, addresses and configuration your policy restricts.""",
        commands="""sudo sos report --batch          # support bundle, review before sharing
sudo insights-client --status    # is the host reporting to Insights
sar -u -r -b                     # today's CPU, memory and I/O history
systemctl --failed               # broken units
sudo pcs status                  # cluster membership, resources, fencing
ansible-playbook site.yml --check --diff --limit app03   # drift without changing anything""",
        failures=(
            ("Cluster resource will not fail over after a node dies", "pcs status shows the failed fence action", "Repair and test the fence device so the dead node can be confirmed off"),
            ("Configuration run reports changes on every execution", "Run twice with --diff and find the non-idempotent task", "Replace shell tasks with modules or add creates and changed_when conditions"),
            ("Retired hosts still alert and appear in inventory", "Compare the hypervisor list with monitoring and Satellite", "Add deregistration from every system to the decommission playbook"),
            ("One host behaves differently from its identical peers", "Check-mode diff, rpm list comparison and sar history", "Reapply the baseline and remove the manual change that caused drift"),
        ),
        real="""A platform team offers a small catalogue: a base host, a database host, a container host, each defined in Git with an owner. Requests arrive through a service portal or a Terraform module, and the pipeline registers the machine in DNS and the CMDB, joins it to AD or IdM, subscribes it to Satellite and adds it to Prometheus service discovery. Ansible Automation Platform runs scheduled drift checks and patch workflows with approvals and keeps the job log as audit evidence. SLOs belong to services rather than hosts, so one dead node behind a balancer is a ticket, not a page. What goes wrong at scale is knowledge held by one person, certificates and subscriptions that expire unnoticed, and automation with a very wide blast radius; limit it with `serial`, canary groups and a tested rollback.""",
        quiz=(
            ("Why does a failover cluster need fencing?", "To guarantee a failed node cannot still write shared data", ("To encrypt traffic between nodes", "To balance load evenly across nodes", "To speed up package installation"), "Without it two nodes may both believe they are active."),
            ("What is the safest way to find drift on a production host?", "Run the configuration in check mode with diff", ("Reinstall the host and compare", "Apply the playbook immediately", "Read the shell history"), "It reports differences without changing anything."),
            ("What should happen to a host-specific exception?", "Record it with a reason, owner and expiry", ("Apply it by hand so it stays local", "Copy it to every host profile", "Disable drift detection for the fleet"), "Untracked exceptions become snowflakes."),
        ),
    ),
}
