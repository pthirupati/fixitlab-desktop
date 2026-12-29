"""RHEL track: production depth beyond each lesson walkthrough."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-rhel-packages-and-services": Entry(
        explain="""The lesson installs one package and starts one unit. In production the same two verbs carry more questions: which build of the package, from which repository, what did the install change, and how do you know the service really works.

An RPM is more than files. It carries a signature, dependencies and scripts that run before and after install. A server package such as `httpd` creates a service account, drops a unit file in `/usr/lib/systemd/system` and configuration under `/etc/httpd`. RPM marks configuration files specially: if you edited one and the new package ships a different default, you keep yours and get a `.rpmnew` beside it, or yours is saved as `.rpmsave`. Checking for those files after an upgrade prevents a service running with stale settings.

RHEL deliberately does **not** enable most network services when they are installed. `enable` creates the symlinks that start a unit at boot; `start` starts it now; `--now` does both. `mask` links a unit to `/dev/null` so nothing, including dependencies, can start it, which is stronger than disable.

"Active" only means systemd sees a running main process. A server can be active while returning errors, listening on the wrong address or blocked by firewalld. Verify in layers: unit state, listening socket, a local request, then a request from another machine.

Configuration should be validated before a restart (`apachectl configtest`, `nginx -t`, `sshd -t`), and `reload` preferred over `restart` when the service supports it, because existing connections survive.""",
        diagram="""dnf install httpd
   |-- files: /usr/sbin/httpd, /etc/httpd/, unit file
   |-- account apache
   '-- recorded in rpm db and dnf history
systemctl enable --now -> symlink in multi-user.target.wants + start
verify: is-active -> ss -ltnp -> curl localhost -> curl from a client""",
        example="""After a routine update, `web01` serves the default page instead of the intranet. The service is active, so look at what the update did to configuration.

Illustrative output (not captured from a live system):

```bash
$ systemctl is-active httpd
active
$ sudo rpm -V httpd
S.5....T.  c /etc/httpd/conf/httpd.conf
$ sudo find /etc/httpd -name '*.rpmnew' -o -name '*.rpmsave'
/etc/httpd/conf.d/welcome.conf.rpmnew
$ sudo apachectl configtest
Syntax OK
$ curl -sI http://localhost/ | head -1
HTTP/1.1 403 Forbidden
```

`rpm -V` shows the main file differs from what was shipped, which is expected for a local change (`c` marks a configuration file). The `.rpmnew` file says the package offered a new welcome configuration that was not applied. Compare the two, merge deliberately and reload. The lesson is that "the update broke it" is answered by three pieces of evidence: `dnf history info`, `rpm -V` and the leftover configuration files.""",
        commands="""rpm -ql httpd | head                 # which files the package installed
rpm -qc httpd                        # its configuration files
rpm -q --scripts httpd               # what runs at install and removal
dnf history info last                # what the last transaction changed
systemctl cat httpd                  # effective unit with drop-ins
sudo ss -ltnp | grep ':80'           # who is listening
sudo systemctl reload httpd          # apply config without dropping connections""",
        failures=(
            ("httpd fails with Address already in use", "ss -ltnp shows which process holds port 80", "Stop or reconfigure the other process that owns the port"),
            ("Service is active but clients cannot connect", "curl locally works, then check firewall-cmd --list-all", "Allow the service in firewalld permanently and reload"),
            ("A new default in configuration is ignored after upgrade", "Look for rpmnew files under the service's etc directory", "Merge the rpmnew changes into the live configuration and reload"),
            ("Someone keeps starting a service that must stay off", "systemctl list-dependencies --reverse shows what pulls it in", "Mask the unit so neither users nor dependencies can start it"),
        ),
        real="""Package and service state is declared, not typed: an Ansible role installs the package with the `dnf` module, templates the configuration with a `validate` command, and uses a handler to reload only when the file changed. Versions come from a Satellite content view so test and production match. Prometheus watches the unit through node_exporter and probes the URL with blackbox_exporter, because a process check alone misses a broken page. The load balancer's health check is the final gate during deployments. Common fleet problems are packages installed by hand on one node of a pair, leftover `.rpmnew` files, and services enabled by habit that widen the attack surface; periodic listening-port inventory catches the last one.""",
        quiz=(
            ("What does systemctl mask add beyond disable?", "Nothing can start the unit, even as a dependency", ("The package is removed from disk", "The unit starts only after a reboot", "Its logs are no longer kept"), "A masked unit links to /dev/null."),
            ("You edited httpd.conf and an update ships a new default. What usually happens?", "Your file is kept and the new one appears as rpmnew", ("Your file is silently deleted", "The update refuses to install", "Both files are merged automatically"), "RPM protects modified configuration files."),
            ("A unit is active. What has been proven?", "Its main process is running, not that requests succeed", ("Clients can reach it through the firewall", "Its configuration matches the repository", "It will start at the next boot"), "Probe the service itself as well."),
        ),
    ),
    "track-rhel-selinux-web-content": Entry(
        explain="""The lesson fixes one directory and one boolean. To handle the next case you need the model behind them.

Policy rules are about types: a **domain** (the type of a process) is allowed particular actions on particular object types. A file gets its type when it is created, usually by inheriting from the parent directory, and a few programs apply special transitions. This explains the classic trap: `mv` keeps the file's old label, while `cp` creates a new file that takes the destination's label.

The expected label for a path comes from the **file context database**. `semanage fcontext` adds a local rule to it; `restorecon` writes that label onto files. `chcon` changes a file without recording why, so the next relabel reverts it. When two paths should be treated alike, an equivalence rule (`semanage fcontext -a -e /var/www /srv/site`) reuses a whole tree of rules.

Web content has several types: `httpd_sys_content_t` for read-only files, `httpd_sys_rw_content_t` for directories the application may write. Making the whole site writable because uploads failed is exactly the mistake SELinux exists to contain.

Booleans toggle prepared sections of policy. `httpd_can_network_connect` allows any outbound TCP connection; narrower ones such as `httpd_can_network_connect_db` allow only database ports. Always pick the narrowest.

Some denials are hidden by `dontaudit` rules. If something fails with no AVC but works in permissive mode, `semodule -DB` temporarily disables those rules so the denial is logged; `semodule -B` restores them.""",
        diagram="""semanage fcontext -> local rules + policy defaults = expected label
                                   | restorecon writes it
                                   v
httpd_t --read------> httpd_sys_content_t      /srv/site/pages
httpd_t --read/write-> httpd_sys_rw_content_t  /srv/site/uploads
httpd_t --write------X httpd_sys_content_t     -> AVC denied""",
        example="""Uploads to the intranet fail after the content was labelled correctly for reading. The fix is a second, narrower rule for the upload directory only.

Illustrative output (not captured from a live system):

```bash
$ sudo ausearch -m AVC -ts recent -c httpd | tail -1
type=AVC msg=audit(...): avc:  denied  { write } for  pid=2210 comm="httpd" name="uploads" scontext=system_u:system_r:httpd_t:s0 tcontext=unconfined_u:object_r:httpd_sys_content_t:s0 tclass=dir permissive=0
$ sudo semanage fcontext -a -t httpd_sys_rw_content_t '/srv/site/uploads(/.*)?'
$ sudo restorecon -Rv /srv/site/uploads
Relabeled /srv/site/uploads from unconfined_u:object_r:httpd_sys_content_t:s0 to unconfined_u:object_r:httpd_sys_rw_content_t:s0
$ matchpathcon /srv/site/uploads
/srv/site/uploads	system_u:object_r:httpd_sys_rw_content_t:s0
```

The more specific path rule wins for the subdirectory, so the pages stay read-only. Ordinary permissions still apply: the directory must also be writable by the `apache` user. Both checks must pass, and fixing only one gives the same "permission denied".""",
        commands="""sudo semanage fcontext -l -C                 # only the local rules added on this host
sudo semanage boolean -l -C                  # only booleans changed from default
ps -eZ | grep httpd                          # the domain the server really runs in
sudo restorecon -Rvn /srv/site               # -n shows what would change, without changing
sudo ausearch -m AVC -ts today -c httpd      # today's denials for the web server
sealert -a /var/log/audit/audit.log          # explanations, needs setroubleshoot-server""",
        failures=(
            ("Uploads fail while pages are served normally", "ausearch shows a denied write on a httpd_sys_content_t directory", "Label only the upload directory httpd_sys_rw_content_t and restorecon it"),
            ("Files moved into the web root give 403", "ls -Z shows the label from their original location", "Run restorecon on the moved files to apply the path's label"),
            ("A request fails but no AVC is logged, yet permissive mode fixes it", "Run semodule -DB and reproduce to expose hidden denials", "Fix the revealed label or boolean, then restore dontaudit rules with semodule -B"),
            ("Labels are wrong again after a full relabel", "semanage fcontext -l -C has no rule for the path", "Replace the earlier chcon with a recorded semanage fcontext rule"),
        ),
        real="""Web hosts are built with the `selinux` system role, which carries the fcontext rules, port labels and booleans in Git next to the virtual host configuration, so a rebuild reproduces them. Security scans check that the mode is enforcing and flag permissive domains. Deployment pipelines end with `restorecon` on the release directory, because artifacts unpacked into `/tmp` and moved keep the wrong type. Shared content on NFS behaves differently: the mount carries one context, and policy uses booleans such as `httpd_use_nfs`. AVC records reach the SIEM, where a web server suddenly being denied access to `/etc/shadow` is an incident and not a configuration task.""",
        quiz=(
            ("Why does a file moved with mv keep causing 403 while a copied one works?", "mv keeps the old label; cp takes the destination directory's", ("mv removes read permission from the file", "cp disables SELinux for the new file", "mv changes the file's owner to root"), "Relabel moved files with restorecon."),
            ("An application must write to one subdirectory of the web root. What is correct?", "Label that subdirectory httpd_sys_rw_content_t", ("Label the whole site as writable", "Set SELinux permissive for the host", "Change the files to mode 777"), "Grant the narrowest access that works."),
            ("What does restorecon -n do?", "Shows what would be relabelled without doing it", ("Relabels without recursion", "Removes all local context rules", "Sets the no-execute bit"), "It is a safe preview."),
        ),
    ),
    "track-rhel-time-synchronisation": Entry(
        explain="""A computer clock drifts, so it must be corrected continuously. `chronyd` polls several time sources, estimates the offset and the rate error of the local oscillator, and corrects mainly by **slewing**: running the clock slightly fast or slow so time never jumps backwards. A large error would take a long time to slew, so `makestep 1.0 3` allows an immediate jump if the offset exceeds one second during the first three updates.

NTP is hierarchical. Stratum 1 servers are attached to reference clocks such as GPS; each hop adds one. A company normally runs a few internal servers that sync to external or hardware sources, and all other hosts sync to those. That limits firewall exposure (UDP 123) and, more importantly, makes every internal system agree with each other.

Use several sources. With one, a wrong server is followed blindly; with two, chrony cannot tell which is wrong; three or four let it reject a false one.

In virtual machines, avoid two agents fighting: either the hypervisor tools or NTP should own the clock, and for vSphere guests the usual guidance is NTP in the guest with periodic tools sync off. Domain-joined hosts should follow the same source as the domain controllers, since Kerberos tolerates only limited skew (5 minutes by default).

Reading `chronyc sources`: `^*` is the selected source, `^+` an acceptable one that is combined, `^-` one excluded from the calculation, `^?` unreachable or not yet judged. The `Reach` column is an octal shift register; `377` means the last eight polls all answered. In `chronyc tracking`, *System time* shows the remaining offset.""",
        diagram="""GPS / trusted external NTP (stratum 1)
          |  UDP 123 through the edge firewall
 ntp1.corp.example   ntp2.corp.example   ntp3.corp.example
          \\                |                /
        chronyd on every host and domain controller
                    |
          system clock -> Kerberos, TLS validity, log order""",
        example="""Users of one rack cannot log in and logs from those hosts appear "in the future" in the SIEM. chronyd is running, so check whether it actually synchronises.

Illustrative output (not captured from a live system):

```bash
$ chronyc sources
MS Name/IP address         Stratum Poll Reach LastRx Last sample
===============================================================================
^? ntp1.corp.example             0   8     0     -     +0ns[   +0ns] +/-    0ns
^? ntp2.corp.example             0   8     0     -     +0ns[   +0ns] +/-    0ns
$ chronyc tracking | grep -E 'Stratum|Leap'
Stratum         : 0
Leap status     : Not synchronised
$ sudo tcpdump -ni any udp port 123 -c 3
... IP 10.20.7.11.43210 > 10.20.0.11.123: NTPv4, Client, length 48
```

Reach 0 with requests leaving and no replies means the path or the server, not the client configuration: here a new ACL between the rack and the NTP VLAN. After the network fix, Reach climbs and `^*` appears. If the offset is still large, `chronyc makestep` corrects it at once; do that deliberately, because a jump can upset databases and clusters.""",
        commands="""chronyc sources -v        # each source with the legend for the symbols
chronyc tracking          # offset, frequency error, stratum and leap status
chronyc sourcestats       # quality of each source over time
timedatectl               # synchronised flag and time zone
sudo chronyc makestep     # step the clock now, after considering running services
journalctl -u chronyd     # steps, source changes and unreachable servers""",
        failures=(
            ("All sources show ^? with Reach 0", "tcpdump udp port 123 shows requests without replies", "Open UDP 123 to the NTP servers and check the server allows this subnet"),
            ("chronyd is synchronised but the offset returns after every VM migration", "Hypervisor tools time sync is also enabled", "Disable hypervisor periodic time sync and leave chrony in charge"),
            ("An internal NTP server answers nobody", "Its chrony.conf has no allow directive", "Add an allow line for the client subnets and open the ntp service in firewalld"),
            ("Logs are correct in UTC but appear hours off to an operator", "timedatectl shows a different time zone", "Set the intended time zone with timedatectl and keep the clock in UTC"),
        ),
        real="""Time is infrastructure: the network or platform team runs internal NTP servers, sometimes with GPS appliances, and every build applies the `timesync` system role pointing at them. node_exporter exposes offset and synchronisation status, and the alert is on offset beyond a small threshold, not on whether the daemon runs. Kubernetes certificates, AD logins, TLS validation, distributed databases and incident timelines all depend on it, so a clock fault often appears first as an unrelated authentication error. Environments needing sub-microsecond accuracy, such as trading or telecom, use PTP with hardware timestamping instead of NTP. A common mistake at scale is pointing thousands of hosts at public pool servers through one NAT address.""",
        quiz=(
            ("What does Reach 377 in chronyc sources indicate?", "The last eight polls were all answered", ("The source is 377 milliseconds away", "377 samples have been discarded", "The stratum of the server is three"), "Reach is an octal register of recent polls."),
            ("Why does chrony normally slew rather than step the clock?", "So time never jumps backwards for running applications", ("Stepping requires a reboot", "Slewing is faster for large errors", "NTP forbids setting the time"), "makestep permits a jump only in limited cases."),
            ("Why configure at least three or four time sources?", "So a single wrong source can be identified and ignored", ("So each CPU core has its own source", "So one can be used for the time zone", "So polling stops after the first"), "Selection needs a majority."),
        ),
    ),
    "track-rhel-custom-port-firewall": Entry(
        explain="""Publishing a port touches more than the two commands in the lesson; think of the whole path: the program must listen on the right address, SELinux must let it bind there, the host firewall must accept the packet, and every network device between client and host must pass it.

Listening address matters as much as port. `127.0.0.1:8088` is reachable only from the host itself, whatever firewalld says. `ss -ltnp` shows which it is.

SELinux labels ports by type. `semanage port -a` adds an unassigned port to a type. If the port already belongs to another type you get `ValueError: Port ... already defined`, and `-m` modifies it instead. Check first what currently owns it, since relabelling takes it away from that purpose.

In firewalld, a bare `--add-port` works but says nothing about intent. A **service definition** (`firewall-cmd --permanent --new-service=intranet`, then add its port) makes rules readable. A **rich rule** restricts by source, for example allowing 8088 only from a load balancer subnet, which is usually better than opening it to everyone.

Failure symptoms tell the layer apart. "Connection refused" means a reply came back: nothing is listening, or a device actively rejected it. A timeout means the packet or reply was dropped. firewalld's default zone rejects rather than drops, so a client often sees "No route to host" when the port is simply not opened.""",
        diagram="""client -> cloud/security group -> datacentre firewall -> host eth0
   -> firewalld zone rule (8088 allowed, maybe only from 10.0.5.0/24)
   -> socket listening on 0.0.0.0:8088  (not 127.0.0.1)
   -> SELinux: httpd_t may name_bind http_port_t""",
        example="""An internal app must be reachable on 8088 from the load balancers `10.0.5.0/24` and nobody else.

Illustrative output (not captured from a live system):

```bash
$ sudo ss -ltnp | grep 8088
LISTEN 0  511  0.0.0.0:8088  0.0.0.0:*  users:(("httpd",pid=3301,fd=4))
$ sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="10.0.5.0/24" port port="8088" protocol="tcp" accept'
success
$ sudo firewall-cmd --reload
success
$ sudo firewall-cmd --list-rich-rules
rule family="ipv4" source address="10.0.5.0/24" port port="8088" protocol="tcp" accept
$ curl -m3 -sS http://web01.example.com:8088/   # from an unlisted host
curl: (7) Failed to connect to web01.example.com port 8088: No route to host
```

Test both directions of the requirement: success from a balancer and failure from elsewhere. Make sure there is no broader `--add-port=8088/tcp` left from testing, because it would allow everyone regardless of the rich rule.""",
        commands="""sudo ss -ltnp | grep 8088                  # listening address and owner
sudo semanage port -l | grep -w 8088       # which SELinux type already has the port
sudo firewall-cmd --list-all               # services, ports and rich rules in the zone
sudo firewall-cmd --get-active-zones       # make sure you edit the zone that applies
curl -v http://web01.example.com:8088/     # test from a client, not from the server
sudo tcpdump -ni any tcp port 8088         # do packets arrive at all""",
        failures=(
            ("Works with curl on the server but refused from clients", "ss shows the program listening on 127.0.0.1 only", "Change the listen directive to the external address and reload the service"),
            ("semanage port -a fails with port already defined", "semanage port -l shows another type owns the port", "Modify the existing label with semanage port -m or choose a free port"),
            ("Rule was added but has no effect on the interface", "get-active-zones shows the interface in a different zone", "Add the rule to the zone that the interface or source actually uses"),
            ("tcpdump on the host sees no packets from the client", "Capture on the host while the client retries", "Open the port on the upstream security group or network firewall"),
        ),
        real="""A port request normally produces several changes owned by different teams: a security group or datacentre firewall rule, a load balancer pool and health check, the host firewall, and the SELinux label. Keeping the host part in Ansible and the network part in Terraform, referenced from one ticket, prevents half-configured services. Port choices are registered so two applications do not collide on shared hosts. Scanners report unexpected open ports, and blackbox probes confirm the intended ones from the client's side of the network. The frequent failure at scale is a temporary "open to all" rule made during troubleshooting and never removed, which only a comparison of live rules against code will find.""",
        quiz=(
            ("A client gets a timeout but tcpdump on the server shows nothing. Where is the problem?", "Upstream of the host, in the network path", ("In the SELinux port label", "In the web server's configuration", "In the file permissions"), "Packets that never arrive cannot be blocked by the host."),
            ("Why restrict a backend port with a rich rule?", "Only the load balancers need to reach it", ("Rich rules are faster than port rules", "Ports above 1024 require rich rules", "It removes the need for SELinux"), "Least exposure by source."),
            ("A service listens on 127.0.0.1. What does opening the firewall achieve?", "Nothing for remote clients", ("Remote access on all interfaces", "Access only for IPv6 clients", "An automatic change of listen address"), "Loopback listeners are not reachable from the network."),
        ),
    ),
    "track-rhel-grow-logical-volumes": Entry(
        explain="""The lesson grows volumes from free space. The surrounding decisions are what make it safe in production.

First, find why it filled. Growth from data is expected; growth from a runaway log, a forgotten dump or deleted files still held open is not, and adding space only postpones the next alert. `du -xhd1` finds large trees on one filesystem, and `lsof +L1` lists deleted files that processes still hold, whose space returns only when the process closes them.

Second, find where the space will come from. If the volume group has none, you add a disk (`pvcreate`, `vgextend`) or enlarge an existing virtual disk. An enlarged disk is not used automatically: the kernel must rescan it, the partition may need growing, then `pvresize` tells LVM.

Third, know the filesystem. `lvextend -r` calls the right tool; by hand it is `xfs_growfs <mountpoint>` for XFS and `resize2fs <device>` for ext4. XFS cannot shrink, so over-allocation is permanent without a backup and restore. ext4 keeps a reserved block percentage for root (5 percent by default), which is why `df` can show no space for users while space remains.

Inodes are a separate limit. XFS allocates them dynamically up to a maximum; ext4 fixes the number at creation, so millions of tiny files can exhaust it, and growing the volume adds inodes only in proportion.

Finally, growth is online but not risk free: verify the backup, take the change through the usual record, and confirm the application recovered, since some databases stay read-only after a full disk until restarted or told to resume.""",
        diagram="""df alert -> why did it grow? (du, lsof +L1)
        -> free extents in VG? --no--> add or enlarge disk -> pvresize/vgextend
        -> yes: lvextend -r -> filesystem grows while mounted
        -> df, application health, forecast next fill date""",
        example="""The volume group has no free extents and the virtual disk was just enlarged from 100 to 200 GiB on the hypervisor. The PV is a whole disk, `/dev/sdb`.

Illustrative output (not captured from a live system):

```bash
$ lsblk /dev/sdb
NAME                 MAJ:MIN RM  SIZE RO TYPE MOUNTPOINTS
sdb                    8:16   0  100G  0 disk
|-vg_apps-lv_reports 253:2    0   60G  0 lvm  /srv/reports
`-vg_apps-lv_archive 253:3    0   40G  0 lvm  /srv/archive
$ echo 1 | sudo tee /sys/class/block/sdb/device/rescan
1
$ sudo pvresize /dev/sdb
  Physical volume "/dev/sdb" changed
  1 physical volume(s) resized or updated / 0 physical volume(s) not resized
$ sudo lvextend -r -L +30G vg_apps/lv_reports
$ sudo vgs vg_apps
  VG      #PV #LV #SN Attr   VSize    VFree
  vg_apps   1   2   0 wz--n- <200.00g <70.00g
```

Without the rescan the kernel still believes the disk is 100 GiB and `pvresize` changes nothing. Keep the remaining 70 GiB free and set an alert based on growth rate.""",
        commands="""df -hT /srv/reports /srv/archive       # size, use and filesystem type
sudo du -xhd1 /srv/reports | sort -h    # largest directories on this filesystem only
sudo lsof +L1                           # deleted files still held open
sudo vgs -o +vg_free && sudo pvs        # where free extents exist
echo 1 | sudo tee /sys/class/block/sdb/device/rescan   # notice an enlarged SCSI disk
sudo pvresize /dev/sdb                  # let LVM use the new size""",
        failures=(
            ("Usage stays high after deleting large log files", "lsof +L1 lists deleted files still open", "Restart or signal the process that holds the deleted file"),
            ("pvresize reports success but vgs shows no new space", "lsblk still shows the old disk size", "Rescan the device, and grow the partition if the PV is on one"),
            ("xfs_growfs says the path is not a mounted XFS filesystem", "findmnt shows the type and mount point", "Run it against the mount point of an XFS filesystem, or use resize2fs for ext4"),
            ("A request is made to shrink an oversized XFS volume", "df shows low use on a large XFS filesystem", "Back up, recreate a smaller filesystem and restore the data"),
        ),
        real="""Capacity is handled before the page: Prometheus `predict_linear` on filesystem free space raises a ticket days ahead. In VMware or cloud estates, Terraform owns the disk size, so enlarge it there first; a manual console change will be reverted or flagged as drift on the next plan. Ansible then rescans and runs the `storage` role so the size in code matches the host. Databases get their own volumes and their DBA is told before and after. Recurring problems are log rotation missing for a new application, core dumps filling `/var`, and teams allocating the whole volume group to whoever shouted last.""",
        quiz=(
            ("A filesystem is full, but du totals far less than df reports used. What is likely?", "Deleted files are still open by a process", ("The volume group is inactive", "The inode table is corrupt", "df counts swap as used space"), "lsof +L1 finds them."),
            ("After enlarging a virtual disk, what must happen before LVM can use the space?", "The kernel sees the new size, then pvresize runs", ("The volume group is deleted and recreated", "The filesystem is reformatted", "The host is removed from monitoring"), "Partitions must also be grown when used."),
            ("Why investigate the cause before extending?", "A runaway log would simply fill the new space too", ("lvextend requires a written reason", "Extending erases the old files", "XFS can only be grown once"), "Fix the growth, then size the volume."),
        ),
    ),
    "track-rhel-move-ssh-port": Entry(
        explain="""Changing the SSH port is a small edit with a large consequence: a mistake locks you out of the machine you are working on. The lesson gives the order; this adds the reasons and the traps on real RHEL.

`sshd -t` checks syntax only. To see the settings that will actually apply, use `sshd -T`, which prints the effective configuration after all includes. RHEL 9 reads `/etc/ssh/sshd_config.d/*.conf` through an Include near the top of the main file, and for most keywords **the first value found wins**, so a drop-in can override what you edit lower down. Putting your own numbered drop-in file is cleaner than editing the vendor file. `Port` is one of the settings that accumulates: two Port lines make sshd listen on both, which is useful for a safe migration.

That gives a no-risk plan: listen on 22 **and** 2222, open and label 2222, prove a new login works, only then remove 22. An existing session survives a restart of sshd, but do not rely on it as the only way back; confirm console access through the hypervisor or BMC first.

If socket activation is in use (common on some other distributions, optional on RHEL), the port is set on the `.socket` unit instead.

A different port is not a security control. It reduces noise from automated scans, nothing more. Real protection is key or certificate authentication, `PasswordAuthentication no`, `PermitRootLogin no` or `prohibit-password`, restricting source networks and monitoring failed logins. Weigh the port change against what it costs: every client, firewall, jump host, inventory file and monitoring check must now know the new number.""",
        diagram="""phase 1: sshd Port 22 + Port 2222 ; SELinux ssh_port_t 2222 ; fw 22, 2222
phase 2: new login on 2222 verified from client and automation
phase 3: remove Port 22 ; remove ssh service from firewalld ; reload
safety net throughout: console / BMC access, old session open""",
        example="""Migrate `bastion01` without a window where no port works.

Illustrative output (not captured from a live system):

```bash
$ printf 'Port 22\nPort 2222\n' | sudo tee /etc/ssh/sshd_config.d/10-port.conf
Port 22
Port 2222
$ sudo sshd -t && sudo sshd -T | grep '^port'
port 22
port 2222
$ sudo semanage port -a -t ssh_port_t -p tcp 2222
$ sudo firewall-cmd --permanent --add-port=2222/tcp && sudo firewall-cmd --reload
$ sudo systemctl restart sshd
$ sudo ss -ltnp | grep sshd
LISTEN 0 128 0.0.0.0:22    0.0.0.0:* users:(("sshd",pid=911,fd=3))
LISTEN 0 128 0.0.0.0:2222  0.0.0.0:* users:(("sshd",pid=911,fd=5))
```

Now test `ssh -p 2222 admin@bastion01` from the laptop and run the automation against it. Update Ansible's `ansible_port` and monitoring. Only after that, delete the `Port 22` line, restart, and remove the `ssh` service from firewalld. Each phase is reversible on its own.""",
        commands="""sudo sshd -t                        # syntax check, silent when correct
sudo sshd -T | grep -E '^(port|permitrootlogin|passwordauthentication)'   # effective values
ls /etc/ssh/sshd_config.d/          # drop-ins that are read before later lines
sudo semanage port -l | grep ssh    # ports sshd may bind
ssh -p 2222 -v admin@bastion01      # test from a client before closing 22
journalctl -u sshd -n 20            # bind errors and failed logins""",
        failures=(
            ("A setting edited in sshd_config is ignored", "sshd -T shows another value set by a drop-in file", "Change it in a drop-in that is read first, since the first value wins"),
            ("sshd restarts but listens only on 22", "sshd -T shows no new port line", "Uncomment or add the Port directive in a file sshd includes"),
            ("Ansible cannot reach the host after the move", "The inventory still uses port 22", "Set ansible_port for the host or group to the new port"),
            ("You are locked out after the restart", "Connect through the hypervisor or BMC console and read journalctl -u sshd", "Restore the previous configuration from the console and restart sshd"),
        ),
        real="""In a managed estate nobody changes SSH on one host by hand: the sshd settings, port label and firewall rules live in the `ssh`, `selinux` and `firewall` system roles, rolled out with `serial` and a connection test before the next batch. Access usually goes through a bastion or privileged access gateway with session recording, so servers accept SSH only from that subnet, which protects far more than an unusual port. Key distribution comes from the directory or short-lived certificates issued by a CA such as Vault's SSH engine. Failed-login and new-key events go to the SIEM. The change record must include the console path used if the rollout goes wrong.""",
        quiz=(
            ("How can you move the SSH port with no point where access depends on one untested setting?", "Listen on both ports, test the new one, then remove the old", ("Change the port and reboot immediately", "Disable SELinux until clients update", "Stop the firewall during the change"), "Run both in parallel, then retire one."),
            ("Which command shows the settings sshd will actually use?", "sshd -T", ("sshd -t", "ssh -V", "systemctl show sshd"), "-T prints the effective configuration; -t only tests it."),
            ("What security benefit does a non-standard SSH port give?", "Less automated scan noise, but no real access control", ("It encrypts the session more strongly", "It blocks password guessing entirely", "It removes the need for keys"), "Use keys, source restrictions and monitoring."),
        ),
    ),
    "track-rhel-security-patch-window": Entry(
        explain="""A patch window is a controlled change with a time limit. The commands are easy; the engineering is in deciding what is in scope, how you will know it worked and when you will give up and roll back.

Before the window: confirm a restorable backup or snapshot, capture the current state (kernel, package list, failed units, listening ports, application health), preview the transaction with `--assumeno`, and check free space in `/boot` and `/var`. A preview that wants to remove packages is a stop condition.

`--security` selects the packages that carry security advisories and moves them to the latest version. `--security` with `upgrade-minimal` moves them only to the version that contains the fix, which changes less. Advisory or CVE selectors (`--advisory`, `--cve`) narrow further for an emergency.

After: services need restarting and usually the host needs rebooting. Decide this beforehand, not at the end of the window. Compare the after state with the before state and treat any new failed unit or missing listening port as a failure even if nobody has complained.

Rollback options differ in strength. `dnf history undo` reverses the transaction if older packages are available, but Red Hat does not support downgrading some core components such as glibc or SELinux policy across minor releases. Booting the previous kernel reverts only the kernel. A snapshot reverts everything, including data written since, which is unacceptable for a database. Choose per host type and write it into the change.

Set a decision time: for example, if health checks are not green 30 minutes before the window ends, roll back.""",
        diagram="""T-1d: preview, snapshot plan, approvals
T0:   drain -> snapshot -> before-state file
      -> dnf upgrade --security -> reboot
      -> after-state file -> diff -> health checks
         pass -> undrain, record history ID
         fail or decision time reached -> revert, undrain, reschedule""",
        example="""Capture state in a form that can be compared mechanically, rather than reading two terminal scrolls.

Illustrative output (not captured from a live system):

```bash
$ cat /root/state.sh
{ uname -r; systemctl --failed --no-legend; ss -ltnH | awk '{print $4}' | sort; } 2>&1
$ sudo bash /root/state.sh > /root/before.txt
$ sudo dnf upgrade --security --assumeno | tail -4
Transaction Summary
Install   3 Packages
Upgrade  17 Packages
Operation aborted.
$ sudo dnf upgrade -y --security && sudo systemctl reboot
$ sudo bash /root/state.sh > /root/after.txt
$ diff /root/before.txt /root/after.txt
1c1
< 5.14.0-362.el9.x86_64
---
> 5.14.0-427.el9.x86_64
```

The only difference is the kernel, which is the intended change. A missing `0.0.0.0:443` line or a new failed unit would appear in the same diff. Record the transaction ID from `dnf history` in the ticket along with both files.""",
        commands="""dnf upgrade --security --assumeno         # preview; look for removals
df -h /boot /var                          # room for new kernels and packages
sudo dnf upgrade-minimal --security       # smallest change that includes the fixes
sudo dnf history info last                # the evidence for the ticket
sudo needs-restarting -r                  # reboot required
systemctl --failed                        # compare with the before state""",
        failures=(
            ("The preview wants to remove packages", "Read the Removing section of the transaction summary", "Stop, find the dependency conflict and fix the repository set before patching"),
            ("The transaction fails partway with a scriptlet error", "dnf history info last and /var/log/dnf.rpm.log", "Run dnf check, resolve duplicates and complete or undo the transaction"),
            ("The application is broken after patching and the window is closing", "Health check still failing at the agreed decision time", "Execute the written rollback and restore service before investigating further"),
            ("Snapshot revert loses data written after it was taken", "Compare database timestamps with the snapshot time", "Use package or kernel rollback for stateful hosts and fail over to a replica"),
        ),
        real="""The window is run by automation: an Ansible Automation Platform workflow drains the host from the load balancer, silences its alerts, snapshots through the vSphere or cloud API, patches, reboots, verifies and undrains, stopping the whole run on the first failure. The CAB approves a standard change once for this workflow instead of each host. Snapshots are deleted after a few days, because old VM snapshots degrade storage performance. The security team reads compliance from Satellite or the scanner rather than from screenshots. The hard cases at scale are clusters that must be patched one member at a time and applications that need their owner present to validate.""",
        quiz=(
            ("Why agree a rollback decision time before the window?", "So a failing change is reverted while there is still time", ("So dnf downloads faster", "So the snapshot can be skipped", "So no health checks are needed"), "Debugging past the window extends the outage."),
            ("What is the risk of rolling back a database host with a VM snapshot?", "Data written after the snapshot is lost", ("The kernel cannot boot again", "The package database is removed", "The subscription is cancelled"), "A snapshot reverts disk state, including data."),
            ("Which preview result should stop the change?", "The transaction lists packages to be removed", ("The transaction upgrades a kernel", "The transaction installs a dependency", "The transaction is larger than last month's"), "Unexpected removals can take out required software."),
        ),
    ),
    "track-rhel-security-advisory-restart": Entry(
        explain="""Shared libraries are mapped into a process when it starts. When dnf replaces `libssl.so` on disk, the running process still maps the old, now deleted, file. The package database says fixed; the memory says otherwise. A scanner that checks only installed versions will agree with the database and miss it.

Find affected processes by looking for deleted mappings: `needs-restarting -s` lists services, and `/proc/<pid>/maps` shows entries marked `(deleted)`. Kernel fixes need a reboot (or kpatch for supported CVEs); fixes in glibc, and libraries used by systemd itself or D-Bus, are also best handled by rebooting rather than chasing each process.

Some software escapes the package manager entirely. A statically linked Go binary, a Python wheel bundling its own OpenSSL, or a container image keeps its own copy, and `dnf update` on the host does nothing for it. Those need a rebuild and redeploy, so an inventory of what is inside application artifacts (an SBOM) matters as much as host patching.

Severity is not the same as risk. Read the advisory: whether the vulnerable code path is used, whether the service is exposed, and whether exploitation is known. That decides whether to use the emergency path or the normal cycle.

Version holds complicate things. A pinned or excluded package stays unpatched by design; the hold needs an owner and a plan, and the security team must see it as an accepted risk rather than discover it.""",
        diagram="""advisory -> dnf update openssl-libs -> new file on disk
                                          |
process started earlier still maps old inode "(deleted)"
                                          |
needs-restarting -s -> restart unit -> maps new library -> verify
containers / static binaries: rebuild image -> redeploy""",
        example="""The library was updated yesterday, yet the service may still be running old code.

Illustrative output (not captured from a live system):

```bash
$ rpm -q --last openssl-libs | head -1
openssl-libs-3.0.7-27.el9.x86_64              Tue 03 Mar 2026 02:11:09
$ systemctl show -p ActiveEnterTimestamp payments-api
ActiveEnterTimestamp=Mon 12 Jan 2026 09:14:55
$ sudo grep -c 'libssl.*(deleted)' /proc/$(systemctl show -p MainPID --value payments-api)/maps
4
$ sudo needs-restarting -s
payments-api.service
sshd.service
$ sudo systemctl restart payments-api sshd
$ sudo needs-restarting -s
$
```

The service started weeks before the library was installed and still maps the deleted file. After restarting, the list is empty and the new process has no deleted mappings. Restart `payments-api` through its normal drain procedure, since in-flight payments matter more than closing the ticket five minutes sooner.""",
        commands="""dnf updateinfo info --security openssl     # advisory text and CVE list
rpm -q --changelog openssl-libs | grep -m5 CVE   # fixes included in the installed build
sudo needs-restarting -s                    # services using replaced files
sudo needs-restarting -r                    # whether a reboot is advised
sudo lsof +c0 | grep -E 'DEL.*libssl'       # processes holding the old library
systemctl show -p ActiveEnterTimestamp payments-api   # started before or after the fix""",
        failures=(
            ("Package is fixed but the service still runs the old library", "needs-restarting -s lists the service", "Restart the service after draining it, then confirm the list is empty"),
            ("Scanner flags an application that bundles its own OpenSSL", "Find libssl inside the application directory or image layers", "Rebuild the application or image with the fixed library and redeploy"),
            ("Security update is skipped for a package", "Check exclude lines in dnf.conf and the versionlock list", "Raise the hold with its owner and either test and release it or record the risk"),
            ("Restarting the service fails after the update", "journalctl -u for library or cipher errors", "Fix the incompatible setting, or undo the transaction and escalate the exposure"),
        ),
        real="""Vulnerability management feeds this: a scanner (Tenable, Qualys, Insights) opens findings with an SLA by severity, and Ansible runs a playbook that patches, then restarts units reported by `needs-restarting`, with a handler per application so the drain is correct. Change approval for critical, actively exploited flaws follows an expedited path agreed in advance. Container images are rescanned in the registry and rebuilt by CI on a new base image; admission policy can block stale ones from deploying. The audit trail needs the advisory ID, the transaction ID and proof of the restart. The recurring gap across large estates is exactly this last step: patched on disk, vulnerable in memory for months.""",
        quiz=(
            ("Why can a host be 'patched' and still exploitable?", "Running processes still use the old library in memory", ("dnf keeps both libraries active on purpose", "The advisory applies only after registration", "Scanners modify the installed package"), "Restart or reboot to load the fix."),
            ("Does updating openssl on the host fix a statically linked binary?", "No, the binary carries its own copy and must be rebuilt", ("Yes, after a reboot", "Yes, after restarting the service", "Only if SELinux is enforcing"), "Static code is not loaded from the host's libraries."),
            ("What shows a process is still using a replaced file?", "A mapping marked deleted in /proc/PID/maps", ("A higher process ID than before", "A zero exit status from rpm", "A missing entry in /etc/fstab"), "The old inode stays until unmapped."),
        ),
    ),
    "track-rhel-firewalld-source-zones": Entry(
        explain="""firewalld decides which zone handles each new connection before it looks at any rule. A **source binding** (an address range or ipset attached to a zone) takes priority over the **interface binding**; anything unmatched goes to the default zone. So one interface can present different services to different networks.

A source zone is exclusive. Traffic from `10.20.5.0/24` is evaluated by `internal` only, so `internal` must allow **everything** that network needs, including the web service they also use; rules in `public` do not apply to them as a fallback in the way people expect. Newer firewalld releases have zone priorities and may let unmatched traffic continue to the next zone in some configurations, so test from each network rather than assuming.

Each zone has a **target**: the default behaviour for traffic no rule matches (`default` rejects, `DROP` discards silently, `ACCEPT` allows). Binding a source to `trusted` accepts everything, which is rarely what you want.

For many ranges, define an **ipset** and bind that, so adding an operations subnet is one line instead of a rule change. **Policies** (`firewall-cmd --new-policy`) control traffic between zones, for forwarding hosts.

Changing this remotely is dangerous. Two safety nets exist: `--timeout=` on a runtime rule removes it automatically, and `firewall-cmd --reload` discards any runtime-only change, returning to the saved configuration. A useful technique is to schedule a reload or stop with `systemd-run --on-active=5m`, then cancel it after confirming access.

Host rules are one layer. Management interfaces should also be restricted by the network itself and ideally sit on a separate management VLAN or interface.""",
        diagram="""new connection
  source matches a bound range? --yes--> that zone (internal: ssh, cockpit)
          | no
  interface bound to a zone?    --yes--> that zone (public: http, https)
          | no
  default zone
  inside the zone: rules -> otherwise the zone target (reject by default)""",
        example="""Operations gets a second subnet. Use an ipset so the list can grow, and test the change at runtime with a safety timer.

Illustrative output (not captured from a live system):

```bash
$ sudo systemd-run --on-active=10m --unit=fw-undo firewall-cmd --reload
Running timer as unit: fw-undo.timer
$ sudo firewall-cmd --permanent --new-ipset=opsnets --type=hash:net
success
$ sudo firewall-cmd --permanent --ipset=opsnets --add-entry=10.20.5.0/24 --add-entry=10.30.8.0/24
success
$ sudo firewall-cmd --permanent --zone=internal --add-source=ipset:opsnets
success
$ sudo firewall-cmd --reload
success
$ sudo firewall-cmd --info-zone=internal | grep -E 'sources|services'
  sources: 10.20.5.0/24 ipset:opsnets
  services: cockpit dhcpv6-client mdns samba-client ssh
```

The output shows two things to clean up: the old direct source is now redundant, and `internal` ships with services nobody asked for. Remove them. Once a login from both subnets works and one from elsewhere fails, cancel the timer with `systemctl stop fw-undo.timer`.""",
        commands="""sudo firewall-cmd --get-active-zones                     # sources and interfaces per zone
sudo firewall-cmd --info-zone=internal                   # everything that zone allows
sudo firewall-cmd --get-zone-of-source=10.20.5.0/24      # where a range is bound
sudo firewall-cmd --get-default-zone                     # where unmatched traffic goes
sudo firewall-cmd --check-config                         # validate permanent files
sudo nft list ruleset | less                             # what the kernel really enforces""",
        failures=(
            ("Operations loses access to the web application after being bound to internal", "info-zone internal lacks http and https", "Add every service that network needs to its source zone"),
            ("Binding a source fails with a zone conflict", "get-zone-of-source shows another zone already has the range", "Remove the range from the old zone before adding it to the new one"),
            ("A remote change cuts your own SSH session", "Console access shows the source is not allowed in any zone", "Use a timed reload as a safety net and add access before removing it"),
            ("Ports published by Docker stay reachable despite firewalld zones", "Docker inserts its own forwarding rules for published ports", "Publish to a specific address or filter in Docker's user chain"),
        ),
        real="""Management access is designed with the network team: a bastion or VPN range is the only source for SSH and Cockpit, encoded in an ipset managed by the `firewall` system role so that one pull request updates the fleet. Cloud security groups enforce the same intent outside the host, which covers the day someone stops firewalld. External attack-surface scans confirm from the internet that management ports are closed; internal scans confirm them from user networks. Changes are rolled out in batches with a connectivity check, because a wrong source list applied to every host at once removes the team's own access, and recovery through consoles does not scale.""",
        quiz=(
            ("Which wins when a packet matches both a source zone and the interface's zone?", "The source zone", ("The interface zone", "Whichever was created last", "The default zone"), "Source bindings are evaluated first."),
            ("What does adding --timeout to a runtime rule give you?", "The rule removes itself automatically after the period", ("The rule becomes permanent after the period", "Connections are limited to that duration", "The firewall restarts after the period"), "It is a safety net for risky tests."),
            ("Why is binding a network to the trusted zone risky?", "It accepts all traffic from that network", ("It blocks all traffic from that network", "It disables logging on the host", "It removes the permanent configuration"), "trusted has an ACCEPT target."),
        ),
    ),
}
