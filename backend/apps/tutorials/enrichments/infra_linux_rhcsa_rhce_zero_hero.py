"""Linux: RHCSA + RHCE level (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "linux-rhcsa-rhce-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-filesystem-users-and-permissions": Entry(
        explain="""This module is the RHEL administrator's version of access control: not only who owns a file, but how a rebuilt, audited server keeps the same answer. RHEL follows the Filesystem Hierarchy Standard with a merged `/usr` (`/bin` is a link to `/usr/bin`). Configuration belongs in `/etc`, variable data in `/var`, runtime state in `/run` (memory backed, empty after reboot), and add-on software in `/opt`.

#### Collaborative directories

The classic RHCSA task is a team folder: a group, a directory owned by that group, mode `2770`. Setgid makes new files inherit the group. It does not set their permissions; those still depend on the creator's umask, so a user with umask `0022` produces files the team can read but not edit. A default ACL solves that, because when a directory has one, it is used in place of the umask for new entries.

#### Password and account policy

`/etc/login.defs` sets ageing defaults for accounts created afterwards; `chage` changes existing ones. Password quality is enforced by `pam_pwquality` through `/etc/security/pwquality.conf`, and lockout after failures by `pam_faillock`. On RHEL, `authselect` manages the PAM stack, so editing files under `/etc/pam.d` by hand is liable to be overwritten.

#### Ownership across hosts

Ownership is stored as numbers. Restore a backup or mount NFS on a host where UID 1001 belongs to someone else and that person now owns the files. Central identity (FreeIPA, Active Directory through SSSD) or explicitly assigned UIDs prevent it.""",
        diagram="""group atlas (GID 5001)
   dana ----\\                        /srv/atlas   drwxrws---  root:atlas
   sam  -----+--> create file -----> report.md    group atlas (from setgid)
                                                  mode from default ACL, not umask
   others ------> no execute on /srv/atlas -> cannot even list it""",
        example="""**Exam-style request:** members of `atlas` must create and edit each other's files in `/srv/atlas`; an `auditor` account may only read; nobody else gets in. Setgid plus `chmod 2770` covers ownership. Two default ACL entries cover editing and the auditor, without adding the auditor to the writing group. Test as the real users: root bypasses these checks, so testing as root proves nothing.

Illustrative output (not captured from a live system):

```bash
$ sudo chgrp atlas /srv/atlas && sudo chmod 2770 /srv/atlas
$ sudo setfacl -m u:auditor:rx,d:u:auditor:rX,d:g:atlas:rwX /srv/atlas
$ sudo -u dana touch /srv/atlas/plan.md
$ getfacl -c /srv/atlas/plan.md
user::rw-
user:auditor:r-x                #effective:r--
group::rwx                      #effective:rw-
group:atlas:rwx                 #effective:rw-
mask::rw-
other::---
```

The `#effective` comment is the mask at work: a new regular file is created without execute, so the mask is `rw-` and the group cannot execute it. That is expected, not a fault.""",
        commands="""sudo groupadd -g 5001 atlas && sudo useradd -u 5101 -G atlas dana   # fixed IDs match across hosts
sudo chage -M 90 -W 7 dana           # maximum password age and warning period
sudo faillock --user dana            # failed logins counted by pam_faillock
sudo faillock --user dana --reset    # unlock after the cause is understood
authselect current                   # which profile manages PAM
getfacl -R /srv/atlas > /root/atlas.acl   # record ACLs; restore with setfacl --restore
find /srv -nouser -o -nogroup        # files owned by IDs that no longer resolve""",
        failures=(
            ("Teammates can read new files in the shared folder but cannot edit them", "ls -l shows rw-r--r-- and getfacl shows no default entries", "Add a default ACL granting the group rw on the directory"),
            ("A correct password is rejected after several bad attempts", "faillock --user NAME shows recorded failures", "Reset the faillock counter and find the client retrying an old password"),
            ("Files show a bare number instead of a user name after a restore", "ls -ln and getent passwd for that number", "Reassign ownership with chown or align UIDs through central identity"),
            ("A manual edit to /etc/pam.d/system-auth disappears", "authselect current shows the active profile", "Make the change through authselect features or a custom profile"),
        ),
        real="""Enterprises enrol RHEL hosts in Red Hat Identity Management or Active Directory, so groups and often sudo and host access rules are managed centrally. Ansible system roles and the `ansible.builtin.user`, `ansible.posix.acl` and `community.general.sudoers` modules apply the local remainder. Compliance scans with OpenSCAP check ageing, lockout and world-writable paths against a CIS or STIG profile, and drift is remediated by rerunning automation, not by hand. Shared storage is where mistakes surface: a NetApp NFS export consulted by several hosts needs consistent UIDs, and backup software restores numeric ownership exactly as it found it.""",
        quiz=(
            ("A directory has a default ACL. What happens to the creator's umask for new files in it?", "The default ACL is used instead of the umask", ("The umask is applied twice", "The umask removes the default ACL", "Only root's umask is applied"), "This is why default ACLs fix shared folders."),
            ("Why should access tests run as the real user?", "root bypasses ordinary permission checks", ("root cannot read ACLs", "sudo resets the file mode", "Only users can run getfacl"), "A root test always succeeds."),
            ("Which tool owns the PAM configuration on RHEL?", "authselect", ("visudo", "pwconv", "tuned-adm"), "It generates the PAM files from a profile."),
        ),
        machine="linux-shared-directory",
    ),
    _P + "02-systemd-journals-and-boot": Entry(
        explain="""A RHEL boot is a chain where each stage finds and starts the next. Firmware (UEFI or BIOS) loads the boot loader; on UEFI with Secure Boot that is shim, then GRUB2. GRUB loads the kernel and an initramfs. The initramfs contains the drivers and tools needed to find the real root filesystem (LVM, RAID, LUKS, multipath), mounts it, and hands over to systemd, which activates `default.target` and everything it depends on.

Knowing the chain tells you where a failure is. No GRUB menu is firmware or boot loader. A `dracut` emergency shell means the root device was not found. An emergency mode after the root mounts is usually `/etc/fstab`. A login prompt with a service missing is a unit problem.

#### Changing boot behaviour

Press `e` in GRUB for a one-time change to the kernel line, for example `systemd.unit=rescue.target`. For permanent changes use `grubby`, and `systemctl set-default` for the target. To recover a lost root password, the documented method interrupts boot (`rd.break`), remounts `/sysroot` read-write, changes the password in a chroot and creates `/.autorelabel` so SELinux labels are repaired; details differ between releases, so rehearse it on your version.

#### Journals

journald collects kernel, service stdout/stderr and syslog messages with indexed fields. On RHEL the journal is kept in `/run/log/journal` by default and is lost at reboot, while rsyslog writes text files such as `/var/log/messages`. Set `Storage=persistent` to keep journals and use `journalctl -b -1` to read the previous boot.""",
        diagram="""UEFI -> shim -> GRUB2 -> kernel + initramfs -> root filesystem -> systemd (PID 1)
  |               |                |                  |                |
firmware      edit with 'e'     dracut shell      /etc/fstab      default.target
settings      grubby            (no root dev)     emergency mode   units, journald
                                                                      |
                                              /run/log/journal (volatile) or
                                              /var/log/journal (persistent)""",
        example="""**A server rebooted overnight and nobody knows why.** First make sure evidence will survive next time, then read what exists. `last -x` shows reboot and shutdown records: a shutdown entry before the reboot suggests an orderly restart, and its absence suggests a crash or power loss.

Illustrative output (not captured from a live system):

```bash
$ sudo mkdir -p /var/log/journal && sudo systemctl restart systemd-journald && sudo journalctl --flush
$ journalctl --list-boots
 -1 6c0f... Mon 2026-03-02 08:00:12 UTC—Tue 2026-03-03 02:14:55 UTC
  0 a91d... Tue 2026-03-03 02:17:40 UTC—Tue 2026-03-03 09:30:01 UTC
$ journalctl -b -1 -p err -n 3 --no-pager
Mar 03 02:14:55 app01 kernel: watchdog: BUG: soft lockup - CPU#3 stuck for 22s!
```

The log stops abruptly with a kernel lockup and no shutdown sequence, so this is not a patching job or an operator. Next step is the hardware log in the server's BMC and, if kdump was configured, a dump under `/var/crash`.""",
        commands="""systemctl get-default                       # multi-user.target on servers
systemd-analyze blame | head                # slowest units at boot
systemd-analyze critical-chain              # what actually delayed the default target
journalctl -b -p warning --no-pager         # this boot, warnings and worse
journalctl -u sshd --since "1 hour ago"     # one unit in a time window
journalctl --disk-usage                     # size of stored journals; cap with SystemMaxUse=
grubby --info=DEFAULT                       # kernel arguments of the default entry
findmnt --verify                            # fstab errors before they stop a boot""",
        failures=(
            ("You are in emergency mode. After logging in, type journalctl -xb", "journalctl -xb for the failed mount unit", "Correct the fstab entry or add nofail for a non-essential device"),
            ("dracut-initqueue timeout and a drop to the dracut shell", "Check the root= and rd.lvm.lv= arguments against the devices that exist", "Rebuild the initramfs with the needed driver or fix the root device argument"),
            ("journalctl -b -1 reports no persistent journal or previous boot", "Check whether /var/log/journal exists", "Set persistent journal storage and restart systemd-journald"),
            ("A service starts before its network address exists and fails to bind", "journalctl -u shows cannot assign requested address", "Add Wants and After for network-online.target to the unit"),
        ),
        real="""Remote access to the console is what makes boot recovery possible: an iDRAC or iLO virtual console on hardware, the VMware console, or a cloud serial console, so check it works before you need it. Kernel arguments are set by the build (Kickstart, image builder or Ansible), not typed on each host. Journals or rsyslog are forwarded to a central platform such as Splunk or an Elastic stack, and monitoring alerts on unexpected reboots by watching boot time. Patch windows reboot in small groups behind a load balancer and verify `systemctl --failed` is empty before the next group.""",
        quiz=(
            ("Boot drops to a dracut shell. Which stage failed?", "The initramfs could not find the root filesystem", ("The login service crashed", "The firewall blocked boot", "A user unit failed to start"), "dracut runs before the real root is mounted."),
            ("Why might journalctl -b -1 show nothing on a default RHEL install?", "The journal is stored under /run and is lost at reboot", ("journald only logs errors", "The previous boot is encrypted", "rsyslog deletes the journal hourly"), "Persistence has to be enabled."),
            ("How do you add a kernel argument permanently on RHEL?", "grubby --update-kernel=ALL --args=...", ("Press e at the GRUB menu", "systemctl set-default", "Edit /proc/cmdline"), "Editing in GRUB lasts one boot."),
        ),
        machine="linux-failed-service",
        run=("journalctl -u reportd --no-pager",),
    ),
    _P + "03-storage-lvm-and-raid": Entry(
        explain="""RAID and LVM solve different problems and are often stacked. RAID keeps a service running through a disk failure; LVM lets you allocate and resize capacity. Neither protects against deletion or corruption, which only backups do.

#### RAID levels

RAID 0 stripes with no redundancy. RAID 1 mirrors and survives the loss of one member of a pair. RAID 5 spreads one parity block per stripe and survives one failure; RAID 6 survives two. RAID 10 stripes across mirrors and is the usual choice for write-heavy databases, because parity RAID pays a read-modify-write penalty on small writes. During a rebuild the array is slower and more exposed, and large disks make rebuilds long.

#### Linux software RAID and LVM

`mdadm` builds arrays such as `/dev/md0`; state is visible in `/proc/mdstat`. Put a physical volume on the array and manage space with LVM above it. LVM can also create RAID volumes itself (`lvcreate --type raid1`). On servers with a hardware RAID controller, the OS sees one logical disk and you monitor the array with the vendor tool or the BMC, not `mdadm`.

#### Snapshots, thin provisioning and swap

A classic LVM snapshot stores original blocks as they change; if its space fills it becomes invalid. Thin pools allocate on write and can be overcommitted, so monitor data and metadata use, because a full pool causes I/O errors for every volume in it. Swap can be its own logical volume, enabled through `/etc/fstab` with `swapon -a`.""",
        diagram="""disk sda     disk sdb            disk sdc     disk sdd
     \\_________/                      \\_________/
     md0 (RAID1)                       md1 (RAID1)       mdadm
          PV                                PV
            \\______________ VG vg_db ______/             LVM
                  /             |          \\
              lv_data        lv_wal       lv_swap
               XFS            XFS          swap""",
        example="""**Replace a failed mirror member without downtime.** `/proc/mdstat` shows `[U_]`: one half is missing. Identify the physical disk by serial number before anyone pulls it, because removing the healthy one turns a warning into an outage. Mark and remove the bad member, swap the disk, copy the partition table if the disks are partitioned, add the new member and watch the resync.

Illustrative output (not captured from a live system):

```bash
$ cat /proc/mdstat
md0 : active raid1 sdb1[1](F) sda1[0]
      104790016 blocks super 1.2 [2/1] [U_]
$ sudo mdadm /dev/md0 --remove /dev/sdb1
mdadm: hot removed /dev/sdb1 from /dev/md0
$ sudo mdadm /dev/md0 --add /dev/sdb1
mdadm: added /dev/sdb1
$ cat /proc/mdstat
md0 : active raid1 sdb1[2] sda1[0]
      104790016 blocks super 1.2 [2/1] [U_]
      [==>..................]  recovery = 12.4% (13004800/104790016) finish=7.6min speed=200000K/sec
```

The array stays `[U_]` until recovery completes. Do not reboot or pull anything else until it reads `[UU]`.""",
        commands="""sudo mdadm --create /dev/md0 --level=1 --raid-devices=2 /dev/sdb /dev/sdc   # new mirror
sudo mdadm --detail /dev/md0                      # state, failed and spare members
sudo mdadm --detail --scan                        # lines to record in /etc/mdadm.conf
sudo lvcreate -s -n lv_data_snap -L 5G /dev/vg_db/lv_data   # snapshot before a risky change
sudo lvs -o lv_name,lv_attr,data_percent,metadata_percent   # snapshot and thin pool fill
sudo smartctl -i /dev/sdb                         # serial number to match the physical disk
swapon --show                                     # active swap""",
        failures=(
            ("/proc/mdstat shows [U_] for an array", "mdadm --detail to name the failed or removed member", "Replace that disk and add it back so the array can resync"),
            ("A snapshot shows as invalid or 100 percent in lvs", "lvs data_percent for the snapshot", "Remove the snapshot and recreate it with more space or a shorter life"),
            ("I/O errors on several thin volumes at once", "lvs shows the thin pool data or metadata at 100 percent", "Extend the thin pool and set up automatic extension and alerts"),
            ("The array assembles under a different name such as md127 after reboot", "mdadm --detail --scan compared with /etc/mdadm.conf", "Record the array in mdadm.conf and rebuild the initramfs"),
        ),
        real="""Physical database servers usually have the storage team or the hardware vendor in the loop: the BMC raises a predictive disk failure, a ticket is opened, and the part is swapped under change control. Virtual and cloud hosts rarely run software RAID because the SAN, vSphere datastore or cloud volume already provides redundancy; LVM is still used for layout. Monitoring watches md state and thin pool fill through node_exporter or vendor agents. Automation creates layouts with the RHEL `storage` system role, so a replacement server matches, and backup tooling (Commvault, Veeam or similar) covers what RAID cannot.""",
        quiz=(
            ("Which failure does a RAID 1 array protect against?", "Loss of one mirrored disk", ("Accidental file deletion", "Filesystem corruption by a bug", "Loss of the whole server"), "Deletions are mirrored immediately."),
            ("Why is RAID 10 preferred over RAID 5 for heavy small writes?", "It avoids the parity read-modify-write penalty", ("It uses fewer disks", "It survives any two failures", "It needs no rebuild"), "Parity must be recalculated on each small write."),
            ("What happens when a classic LVM snapshot runs out of space?", "The snapshot becomes invalid", ("The origin volume is deleted", "The origin becomes read-only", "LVM always grows it by itself"), "Autoextension applies only if configured."),
        ),
        machine="linux-lvm-extend",
        run=("lsblk", "vgs"),
    ),
    _P + "04-networking-and-firewalld": Entry(
        explain="""Host networking on RHEL is owned by NetworkManager. The thing you configure is a connection profile (addresses, gateway, DNS, bond or VLAN settings); a device is the interface the profile is activated on. RHEL 9 stores new profiles as keyfiles in `/etc/NetworkManager/system-connections`, and the old `ifcfg` files are deprecated. Change profiles with `nmcli` or `nmtui`: an address added with `ip addr add` disappears at reboot.

#### Following a packet

For an outbound connection the host resolves the name (`/etc/nsswitch.conf`, `/etc/hosts`, then DNS), picks a route by longest prefix match, resolves the next hop's MAC address, and sends. For an inbound one the frame arrives, nftables rules written by firewalld accept or reject it, and a process must be listening on that address and port.

#### firewalld zones

A packet is assigned to a zone by source address first, then by incoming interface, else the default zone. Each zone lists allowed services, ports and rich rules. Runtime and permanent configurations are separate. Services (`--add-service=https`) are clearer than bare port numbers. A rich rule can restrict by source, for example SSH only from a management subnet.

#### Redundancy

Bonding joins interfaces for failover (`active-backup`, which needs nothing special from the switch) or aggregation (`802.3ad`, which needs LACP on the switch). Teaming is deprecated in RHEL 9 in favour of bonding.

The Service and Ingress ideas from Kubernetes are a different layer; on a single host think profiles, routes, sockets and zones.""",
        diagram="""client -> network -> NIC bond0 (ens1 + ens2)
                          |
              firewalld: source match? -> zone "mgmt"  (ssh)
                         else interface -> zone "public" (https)
                          |
              nftables accept -> socket listening on 0.0.0.0:443 -> httpd
return path: route table -> default via 10.20.0.1 dev bond0""",
        example="""**Configure a static address and publish HTTPS only, with SSH limited to the operations network.** Work from a console or keep a timed escape: changing the address of the interface you are connected through drops the session. Make the profile change, activate it, verify routes, then tighten the firewall in runtime first and save only after a new SSH login succeeds.

Illustrative output (not captured from a live system):

```bash
$ sudo nmcli con mod ens3 ipv4.method manual ipv4.addresses 10.20.0.15/24 ipv4.gateway 10.20.0.1 ipv4.dns 10.20.0.53
$ sudo nmcli con up ens3
$ ip route
default via 10.20.0.1 dev ens3 proto static metric 100
10.20.0.0/24 dev ens3 proto kernel scope link src 10.20.0.15 metric 100
$ sudo firewall-cmd --permanent --zone=internal --add-source=10.50.0.0/24
success
$ sudo firewall-cmd --permanent --zone=public --add-service=https
success
$ sudo firewall-cmd --permanent --zone=public --remove-service=ssh
success
$ sudo firewall-cmd --reload
success
```

The `internal` zone already allows ssh, so matching sources keep access while everyone else loses it.""",
        commands="""nmcli -f NAME,DEVICE,AUTOCONNECT con show     # which profile is on which interface
nmcli -g ipv4.addresses,ipv4.gateway,ipv4.dns con show ens3
ip -br addr; ip route get 192.0.2.10          # address list and the route actually chosen
ss -tulpn                                     # listening address, port and process
firewall-cmd --get-active-zones               # zone per interface and source
firewall-cmd --list-all --zone=public         # what that zone admits
cat /proc/net/bonding/bond0                   # active slave and link state
tcpdump -ni any port 443 -c 20                # does the packet arrive at all""",
        failures=(
            ("An address set with ip addr add vanishes after reboot", "nmcli con show for the profile's saved addresses", "Save the address in the NetworkManager connection profile"),
            ("Connection refused from a remote client while the service runs", "ss -tlnp shows it bound to 127.0.0.1", "Configure the service to listen on the external address"),
            ("No route to host from a client although the server answers ping", "firewall-cmd --list-all for the active zone", "Allow the service in the zone that matches that traffic"),
            ("An 802.3ad bond comes up with only one active link", "cat /proc/net/bonding/bond0 for partner details", "Configure LACP on the matching switch ports"),
        ),
        real="""A server's addressing normally comes from IPAM and is written by the build: Kickstart, cloud-init or the RHEL `network` and `firewall` system roles. The network team owns VLANs and switch LACP, so bonding problems are solved jointly. Host firewalls are one layer beside network ACLs, security groups and load balancers; when a port is unreachable, check each in path order and use `tcpdump` to prove where the packet stops. Firewall changes are reviewed in Git, and monitoring probes the service port from outside, since a local check cannot see a blocked rule.""",
        quiz=(
            ("How does firewalld choose a zone for an incoming packet?", "By source address first, then by interface", ("By the destination port number", "By interface only", "By the order zones were created"), "A source binding wins over the interface."),
            ("Which bond mode needs no switch configuration for failover?", "active-backup", ("802.3ad", "balance-rr with LACP", "A VLAN trunk"), "Only one link carries traffic at a time."),
            ("What does Connection refused usually tell you?", "The host was reached but nothing accepts on that port", ("DNS failed to resolve the name", "The cable is unplugged", "The route is missing"), "A refusal is a reply from the far end."),
        ),
        machine="linux-firewalld",
        run=("firewall-cmd --list-all",),
    ),
    _P + "05-selinux-and-apparmor": Entry(
        explain="""Ordinary permissions are discretionary: whoever owns a file decides who may use it, and a compromised root process is unstoppable. SELinux and AppArmor are mandatory access control. A system policy limits what each confined program may do, whatever its user.

#### SELinux (RHEL family)

Every process and object has a context `user:role:type:level`. Day to day the type matters: a process in `httpd_t` may read `httpd_sys_content_t` and may bind `http_port_t`, and little else. Three tools cover most cases. File labels: record a rule with `semanage fcontext`, apply it with `restorecon`. Ports: `semanage port`. Optional behaviour: booleans such as `httpd_can_network_connect`. A custom policy module from `audit2allow` is the last resort, after reading what it would allow.

A file created in a directory inherits the directory's type, but a file moved with `mv` keeps its old label, a classic cause of a sudden 403.

#### Modes

Enforcing blocks and logs. Permissive only logs. Disabled applies nothing and files go unlabelled, so re-enabling needs a relabel. On RHEL 9 use the `selinux=0` kernel argument if it truly must be disabled; setting it in `/etc/selinux/config` alone is deprecated. To debug one service, make only its domain permissive with `semanage permissive -a`.

#### AppArmor (Ubuntu, SUSE)

AppArmor attaches profiles to program paths and lists allowed files and capabilities by path. It has enforce and complain modes. It is simpler to read than SELinux, but the rules follow paths rather than labels stored on objects.""",
        diagram="""process httpd (httpd_t)
   | open /srv/site/index.html
   v
DAC check (owner, mode, ACL)  --fail--> EACCES
   | pass
   v
SELinux policy: may httpd_t read var_t ?  --no--> EACCES + AVC in audit.log
                                   |
             fix: semanage fcontext (label rule) -> restorecon (apply)""",
        example="""**nginx is moved to port 8085 and will not start.** The configuration tests clean, and the error is `bind() to 0.0.0.0:8085 failed (13: Permission denied)`. Error 13 on a high port is not the usual privileged port problem, so look for an AVC, then label the port instead of switching enforcement off.

Illustrative output (not captured from a live system):

```bash
$ sudo ausearch -m AVC -ts recent | tail -1
type=AVC msg=audit(1767000000.123:812): avc:  denied  { name_bind } for  pid=2210 comm="nginx" src=8085 scontext=system_u:system_r:httpd_t:s0 tcontext=system_u:object_r:unreserved_port_t:s0 tclass=tcp_socket permissive=0
$ sudo semanage port -a -t http_port_t -p tcp 8085
$ sudo systemctl restart nginx && ss -tlnp | grep 8085
LISTEN 0 511 0.0.0.0:8085 0.0.0.0:* users:(("nginx",pid=2240,fd=6))
```

Read the AVC as a sentence: source `httpd_t` was denied `name_bind` on a TCP socket whose port type is `unreserved_port_t`. If `semanage port -a` says the port is already defined, use `-m` to modify it. The firewall is a separate step.""",
        commands="""getenforce; sestatus                        # current and configured mode
ls -Z /srv/site; ps -eZ | grep nginx        # file and process types
matchpathcon /srv/site/index.html           # what the label should be
sudo ausearch -m AVC,USER_AVC -ts today     # denials
sudo sealert -a /var/log/audit/audit.log    # explanations, if setroubleshoot-server is installed
getsebool -a | grep httpd                   # switches available for the web server
sudo semanage fcontext -l -C                # local label rules only
sudo aa-status                              # AppArmor hosts: loaded profiles and modes""",
        failures=(
            ("403 Forbidden although modes and ownership are right", "ls -Z shows a type such as user_home_t or var_t on the content", "Add an fcontext rule for the web content type and run restorecon"),
            ("Web application logs Permission denied connecting to its database", "ausearch shows a name_connect denial for httpd_t", "Enable the matching boolean persistently with setsebool -P"),
            ("A chcon fix is undone after a relabel", "semanage fcontext -l -C has no rule for the path", "Record the label with semanage fcontext so it survives"),
            ("Nothing works until setenforce 0 but no AVC appears", "semodule -DB to show suppressed dontaudit denials", "Reproduce the denial with dontaudit disabled, fix it, then run semodule -B"),
        ),
        real="""Hardening baselines such as CIS and STIG require enforcing mode, and auditors check it, so the professional habit is to fix labels and booleans in automation. Ansible offers `community.general.sefcontext`, `ansible.posix.seboolean` and `community.general.seport`, or the RHEL `selinux` system role. AVC counts are shipped with other logs so a new denial after a release is noticed. Containers lean on it too: Podman and OpenShift run containers as `container_t` with per-container categories, which is why volume mounts need the right label. Vendors that tell you to disable SELinux should be asked for their required contexts instead.""",
        quiz=(
            ("A file moved from a home directory into the web root gives 403. Why?", "mv keeps the original SELinux label", ("mv removes all permissions", "The web server caches home files", "SELinux blocks every moved file forever"), "restorecon applies the label the path should have."),
            ("Which change makes a non-standard web port acceptable to SELinux?", "Adding the port to http_port_t with semanage port", ("Opening it in firewalld", "Running the server as root", "Changing the file context of the config"), "Port types are part of policy."),
            ("How can you debug one service without weakening the whole host?", "Make only its domain permissive", ("Set SELinux to disabled", "Set the host to permissive", "Delete the audit log"), "semanage permissive -a adds one domain."),
        ),
        machine="rhel-selinux-web-content",
        run=("getenforce", "ls -Z /srv/site"),
    ),
    _P + "06-containers-and-podman-basics": Entry(
        explain="""A container is a normal Linux process with a restricted view. Namespaces give it its own process tree, network, mounts and user IDs; control groups limit CPU and memory; SELinux, seccomp and dropped capabilities narrow what it can ask of the kernel. An image is a stack of read-only layers, and the running container adds a thin writable layer that is discarded with the container.

#### How Podman differs

Podman has no central daemon: the `podman` command starts containers as its own child processes through `conmon` and an OCI runtime (`crun` or `runc`). It runs rootless well. A user namespace maps root inside the container to your own UID outside, and other container UIDs to the ranges in `/etc/subuid` and `/etc/subgid`. An escape therefore lands as an unprivileged user.

Rootless has consequences: ports below 1024 need a sysctl change or a proxy, and files written to a mounted directory may appear owned by a high subordinate UID. `podman unshare` lets you inspect and change them from inside the namespace.

#### Persistence and services

Keep data in named volumes or bind mounts. On SELinux hosts add `:Z` (private to one container) or `:z` (shared) so the content is relabelled; never apply that to system directories or a whole home. To run containers as services, write a Quadlet `.container` file (Podman 4.4 and later); `podman generate systemd` is deprecated. A rootless user's services stop at logout unless lingering is enabled.

The Pod, Deployment and ReplicaSet terms belong to Kubernetes. Podman has pods, but no controller that replaces them.""",
        diagram="""registry --pull--> image layers (read-only)
                        |
 user 'svc' -> podman -> conmon -> crun -> container process
   |                                        | UID 0 inside = 'svc' outside
   |                                        | volume ./data:/var/lib/pg:Z
   +-- ~/.config/containers/systemd/db.container -> systemd --user -> db.service""",
        example="""**Run a web server as an unprivileged account that survives reboot.** Publish 8080 (not 80), mount content read-only with a private label, and let systemd own the lifecycle.

`~/.config/containers/systemd/web.container`:

```ini
[Container]
Image=registry.access.redhat.com/ubi9/httpd-24
PublishPort=8080:8080
Volume=%h/site:/var/www/html:ro,Z

[Service]
Restart=always

[Install]
WantedBy=default.target
```

Illustrative output (not captured from a live system):

```bash
$ loginctl enable-linger $USER
$ systemctl --user daemon-reload
$ systemctl --user start web.service
$ podman ps --format '{{.Names}} {{.Status}} {{.Ports}}'
systemd-web Up 12 seconds 0.0.0.0:8080->8080/tcp
```

Quadlet generates the service, so there is no `systemctl enable` step; the `[Install]` section is applied by the generator. Log in as the user properly (SSH or `machinectl shell`), because `su` does not set up the user's systemd session.""",
        commands="""podman info --format '{{.Host.Security.Rootless}}'   # confirm rootless
grep "$USER" /etc/subuid /etc/subgid               # subordinate ID ranges must exist
podman logs -f web                                 # container stdout and stderr
podman inspect web --format '{{.State.ExitCode}}'  # why it stopped
podman unshare ls -ln ~/data                       # ownership as the container sees it
podman system df                                   # image and volume disk use
journalctl --user -u web.service -b                # service log for a Quadlet unit""",
        failures=(
            ("Permission denied reading a bind-mounted directory", "ls -Z on the host path and ausearch for AVC", "Mount with :Z or :z so the content gets a container label"),
            ("rootlessport cannot expose privileged port 80", "sysctl net.ipv4.ip_unprivileged_port_start", "Publish a port above 1023 and put a proxy or firewall redirect in front"),
            ("The container stops when you log out", "loginctl show-user for Linger", "Enable lingering for the service account"),
            ("Data is gone after the container is recreated", "podman inspect shows no volume on the data path", "Mount a named volume or host directory at the data path"),
        ),
        real="""On single hosts Podman runs agents, internal tools and edge services without a root daemon. Images are built in CI with Buildah or Podman, scanned, signed and pushed to an internal registry such as Quay or Artifactory, and hosts pull pinned digests instead of `latest`. Ansible (`containers.podman` collection) places the Quadlet files. Monitoring scrapes the application and watches the generated unit. When a workload needs scheduling across many hosts, self-healing and rolling updates, the same OCI image moves to Kubernetes or OpenShift, where the CRI-O runtime runs it.""",
        quiz=(
            ("In a rootless container, who is UID 0 on the host?", "The user who started the container", ("The host root account", "The nobody account", "The registry service account"), "User namespaces remap the ID."),
            ("What does the :Z volume option do?", "Relabels the content for private use by that container", ("Compresses the volume", "Makes the mount read-only", "Encrypts data at rest"), "Use it only on directories dedicated to the container."),
            ("What is the current way to run a Podman container as a systemd service?", "A Quadlet .container file", ("podman run in /etc/rc.local", "A cron @reboot line", "A Kubernetes Deployment"), "Quadlet generates the unit."),
        ),
    ),
    _P + "07-ansible-ad-hoc-and-playbooks": Entry(
        explain="""Ansible configures hosts from a control node over SSH, with no agent on the targets (they need Python for most modules). An inventory lists hosts and groups; variables attach to them through `group_vars` and `host_vars`. A module does one job and is written to be idempotent: it compares the current state with the requested one and changes only the difference.

#### Ad-hoc and playbooks

An ad-hoc command runs one module once (`ansible web -m ansible.builtin.service -a "name=httpd state=restarted" -b`), good for inspection and urgent actions. A playbook records plays, tasks and handlers in Git, so the change can be reviewed and repeated.

A play maps a group to tasks. A task that reports `changed` can notify a handler, which runs once at the end of the play, however many tasks notified it. If a later task fails on that host, the handler does not run and the next run sees no change, so the service keeps old configuration; `--force-handlers` or `meta: flush_handlers` address this.

#### What the RHCE exam expects

EX294 expects inventories, variables, facts, loops, conditionals, handlers, roles, templates, collections, Vault and error handling with `block`/`rescue`, working from documentation on the machine (`ansible-doc`). Use fully qualified collection names such as `ansible.posix.firewalld`.

Variable precedence is a common trap: role defaults are weakest, inventory variables override them, and `-e` on the command line beats everything.""",
        diagram="""git repo: inventory, group_vars, playbook, roles
                |
          control node  --ssh + sudo-->  web01  web02   (group web)
                |                        db01           (group db)
   for each task: run on up to 'forks' hosts -> ok / changed / failed
   changed --notify--> handler queue --end of play--> restart once""",
        example="""**Install a web server on the `web` group, open the firewall and restart only when configuration changes.** Preview first with `--check --diff`, then limit the first real run to one host.

```yaml
- hosts: web
  become: true
  tasks:
    - name: Install Apache
      ansible.builtin.dnf: {name: httpd, state: present}
    - name: Virtual host
      ansible.builtin.template: {src: site.conf.j2, dest: /etc/httpd/conf.d/site.conf, mode: "0644"}
      notify: Restart httpd
    - name: Open HTTPS
      ansible.posix.firewalld: {service: https, permanent: true, immediate: true, state: enabled}
    - name: Run at boot
      ansible.builtin.service: {name: httpd, state: started, enabled: true}
  handlers:
    - name: Restart httpd
      ansible.builtin.service: {name: httpd, state: restarted}
```

Illustrative output (not captured from a live system):

```bash
$ ansible-playbook -i inventory web.yml --limit web01
PLAY RECAP *********************************************************
web01   : ok=6    changed=4    unreachable=0    failed=0    skipped=0
$ ansible-playbook -i inventory web.yml --limit web01
web01   : ok=5    changed=0    unreachable=0    failed=0    skipped=0
```

The second run is the proof of idempotence: nothing changed, so the handler did not run.""",
        commands="""ansible-inventory -i inventory --graph          # groups and membership as Ansible sees them
ansible web -i inventory -m ansible.builtin.ping -b   # login, Python and privilege escalation
ansible web -m ansible.builtin.setup -a 'filter=ansible_distribution*'   # facts
ansible-doc ansible.posix.firewalld             # options and examples offline
ansible-playbook web.yml --syntax-check
ansible-playbook web.yml --check --diff         # what would change
ansible-vault encrypt group_vars/web/vault.yml  # keep secrets out of plain text""",
        failures=(
            ("UNREACHABLE! Failed to connect to the host via ssh", "ssh manually with the same user and key; check ansible_host", "Fix the inventory address, user or key distribution"),
            ("Missing sudo password", "Check become settings and the sudo rule for the remote user", "Supply --ask-become-pass or grant the automation account the needed sudo rule"),
            ("couldn't resolve module/action 'ansible.posix.firewalld'", "ansible-galaxy collection list", "Install the collection named in requirements.yml"),
            ("A command task reports changed on every run", "Read the task: command and shell cannot know current state", "Use a purpose-built module or add creates or changed_when"),
        ),
        real="""Teams keep playbooks and roles in Git, run `ansible-lint` and Molecule tests in CI, and execute production runs from Ansible Automation Platform or AWX, which holds credentials, records who ran what and schedules drift checks. Terraform or a VMware template creates the machine, a dynamic inventory plugin discovers it, and Ansible configures it. Secrets come from Vault files or an external manager such as HashiCorp Vault. At scale use `serial` for rolling changes with a health check between batches and `max_fail_percentage` to stop early, and remember that `--check` cannot predict the effect of every task.""",
        quiz=(
            ("When does a notified handler run?", "Once, at the end of the play", ("Immediately after each notifying task", "Before the first task", "Only when run with --check"), "Flush explicitly if it must run earlier."),
            ("Which variable source wins over all others?", "Extra vars given with -e", ("Role defaults", "group_vars/all", "Inventory host variables"), "Extra vars have the highest precedence."),
            ("What does a second run with changed=0 show?", "The playbook is idempotent for that host", ("No task was executed", "The host was unreachable", "Check mode was on"), "Tasks ran and found the state already correct."),
        ),
        machine="ansible-first-playbook",
        run=("ansible all -m ping",),
    ),
    _P + "08-performance-tuning-and-cgroups": Entry(
        explain="""Tuning starts with a question (what is slow, since when, by how much) and a measurement, never with a kernel parameter copied from a blog. Check each resource for utilisation, saturation and errors: CPU, memory, disk and network.

#### Reading the signals

Load average counts runnable tasks and tasks in uninterruptible sleep, so high load with idle CPUs often means storage. In `vmstat`, a persistent `r` above the CPU count means CPU queueing, `b` means blocked on I/O, and non-zero `si`/`so` means active swapping. Low "free" memory is normal because Linux uses spare memory for cache; `available` is the useful figure. Pressure stall information in `/proc/pressure/` says how much time tasks waited for CPU, memory or I/O.

#### Tuning tools

`tuned` applies profiles such as `throughput-performance`, `latency-performance` or `virtual-guest`. Single settings go in `/etc/sysctl.d/`. `nice` and `ionice` influence priority.

#### Control groups

RHEL 9 uses cgroup v2 by default. systemd places each service in a group under a slice. `CPUWeight=` divides CPU only under contention; `CPUQuota=` is a hard ceiling even on an idle machine. `MemoryHigh=` throttles and reclaims when exceeded, while `MemoryMax=` is the hard limit at which the kernel OOM killer acts inside that group. These are the same controls container runtimes and Kubernetes use.""",
        diagram="""-.slice
 |-- system.slice
 |     |-- postgresql.service   CPUWeight=800  MemoryHigh=12G
 |     `-- backup.service       CPUWeight=50   MemoryMax=2G   IOWeight=50
 `-- user.slice
       `-- user-1000.slice
 weights matter only when CPU is contended; max values always apply""",
        example="""**The database slows down every night at 01:00.** `sar` history shows I/O wait rising exactly when the backup job starts, while CPU stays moderate. The goal is not to stop the backup but to keep it from crowding out the database. Put it in its own service with low weights and a memory ceiling, then compare the same graphs the next night.

Illustrative output (not captured from a live system):

```bash
$ sar -u -s 00:55:00 -e 01:15:00
01:00:01        CPU     %user   %nice %system %iowait  %steal   %idle
01:10:01        all     18.20    0.00    7.90   41.30    0.00   32.60
$ sudo systemctl set-property backup.service CPUWeight=50 IOWeight=50 MemoryHigh=2G
$ systemctl show backup.service -p CPUWeight -p IOWeight -p MemoryHigh
CPUWeight=50
IOWeight=50
MemoryHigh=2147483648
```

I/O weights take effect only where the I/O controller and scheduler support proportional sharing, so verify with `iostat`; if the device is simply saturated, a bandwidth cap (`IOReadBandwidthMax=`) or a different schedule is the answer.""",
        commands="""uptime; nproc                               # load compared with CPU count
vmstat 1 5                                  # r, b, si, so, wa
free -h                                     # read the available column
iostat -xz 1 5                              # await and %util per device (sysstat)
cat /proc/pressure/io                       # time stalled waiting for I/O
systemd-cgtop                               # resource use by service
tuned-adm active; tuned-adm recommend       # current and suggested profile
journalctl -k | grep -i 'out of memory'     # OOM killer history""",
        failures=(
            ("Out of memory: Killed process appears in the kernel log", "journalctl -k and check whether it names a cgroup limit", "Raise the unit memory limit or fix the leak that reaches it"),
            ("High load average while CPUs are mostly idle", "ps for tasks in state D and iostat latency", "Fix the slow storage or network filesystem the tasks wait on"),
            ("A service is slow on an otherwise idle host", "cat cpu.stat in its cgroup for throttled time", "Remove or raise the CPUQuota that is throttling it"),
            ("A sysctl tuning value is gone after reboot", "Look for it under /etc/sysctl.d", "Persist the setting in a sysctl.d file and load it with sysctl --system"),
        ),
        real="""Tuning is driven by history, so hosts ship metrics to Prometheus or Performance Co-Pilot and Grafana, and `sysstat` keeps local data. A change is one variable at a time, with a baseline, a load test in staging and a rollback. Ansible applies the tuned profile and drop-ins per server role, so databases and web nodes differ deliberately. Virtualised guests need the hypervisor view too: CPU ready time on ESXi or `%steal` in the guest points outside the OS. In Kubernetes the same cgroup behaviour appears as CPU throttling from limits and OOMKilled pods.""",
        quiz=(
            ("How do CPUWeight and CPUQuota differ?", "Weight shares under contention, quota is a hard ceiling", ("Weight is a ceiling, quota a share", "They are two names for one limit", "Weight applies to memory only"), "An idle host lets a low-weight unit use everything."),
            ("free shows very little free memory but a large available figure. What does it mean?", "Memory is used by reclaimable cache and is not short", ("The system is about to run out of memory", "Swap is disabled", "The kernel has a leak"), "Cache is given back on demand."),
            ("Which vmstat columns show active swapping?", "si and so", ("r and b", "us and sy", "bi and in"), "They count memory swapped in and out per second."),
        ),
        machine="linux-cpu-limits",
        run=("ps aux --sort=-%cpu",),
    ),
    _P + "09-kernel-kdump-and-upgrades": Entry(
        explain="""The kernel is upgraded differently from other packages: `dnf` installs a new kernel beside the old ones (up to `installonly_limit`, 3 by default on RHEL) and adds a boot entry. The running kernel changes only at reboot, and the previous one stays available as the fallback. `uname -r` shows what runs; `rpm -q kernel-core` shows what is installed.

Red Hat backports fixes, so the version number alone does not say whether a CVE is fixed. Check the advisory or `rpm -q --changelog`.

#### kdump

When the kernel panics it cannot reliably write its own memory to disk. kdump reserves memory at boot (`crashkernel=`), loads a second capture kernel into it, and on panic jumps into that kernel with `kexec`. The capture kernel saves the crashed memory image (`vmcore`) to `/var/crash` or to a remote NFS or SSH target, then reboots. Without the reservation or the running `kdump` service there is nothing to analyse afterwards. `makedumpfile` compresses and drops free and cache pages so the dump is far smaller than RAM. Analysis uses `crash` with the matching `kernel-debuginfo`.

#### Modules and live patching

Third-party modules (storage, security agents, GPU drivers) must match the new kernel, through DKMS or vendor kABI-compatible packages, and be signed when Secure Boot is on. `kpatch` applies selected security fixes to the running kernel, which postpones a reboot but does not replace it.""",
        diagram="""boot: kernel A reserves crashkernel= memory -> kdump.service loads capture kernel
                                                       |
panic in kernel A --kexec--> capture kernel -> write vmcore -> /var/crash or NFS
                                                       |
                                                    reboot
upgrade: dnf installs kernel B beside A -> new default entry -> reboot -> B (A = fallback)""",
        example="""**Patch a kernel on an application server with a way back.** Confirm the current kernel, that kdump is armed and that `/boot` has room. Update, reboot inside the window and check the version, failed units and third-party modules. If the application misbehaves, set the old kernel as default and reboot, instead of uninstalling under pressure.

Illustrative output (not captured from a live system):

```bash
$ sudo kdumpctl status
kdump: Kdump is operational
$ uname -r
5.14.0-427.13.1.el9_4.x86_64
$ sudo dnf update -y 'kernel*' && sudo reboot
$ uname -r
5.14.0-427.40.1.el9_4.x86_64
$ systemctl --failed
  UNIT LOAD ACTIVE SUB DESCRIPTION
0 loaded units listed.
```

To fall back: `sudo grubby --set-default /boot/vmlinuz-5.14.0-427.13.1.el9_4.x86_64`, then reboot, and confirm with `grubby --default-kernel`. The next kernel update will change the default again, so record why the host is pinned.""",
        commands="""uname -r; rpm -q kernel-core              # running versus installed
needs-restarting -r                       # whether a reboot is required (yum-utils or dnf-utils)
grubby --default-kernel                   # what boots next
cat /proc/cmdline                         # crashkernel= must be present for kdump
kdumpctl status; kdumpctl estimate        # armed, and recommended reservation
grep -v '^#' /etc/kdump.conf              # dump target and core_collector
df -h /boot /var/crash                    # room for a new kernel and a dump
dmesg -T | grep -iE 'taint|unsigned'      # module problems after boot""",
        failures=(
            ("No vmcore was written after a panic", "kdumpctl status and grep crashkernel /proc/cmdline", "Reserve crashkernel memory, enable kdump and test it in a window"),
            ("The kernel update fails needing more space on the /boot filesystem", "df -h /boot and rpm -q kernel-core", "Remove old unused kernels with dnf and keep the running one"),
            ("A storage or security module is missing after the reboot", "modinfo for the module against uname -r", "Boot the previous kernel and install a module built for the new one"),
            ("The server still reports the old kernel after patching", "grubby --default-kernel and uptime", "Set the new entry as default and reboot the server"),
        ),
        real="""Fleets patch in rings: test, a few canaries, then production in batches, orchestrated by Red Hat Satellite for content and Ansible for the steps, with a change ticket and a rollback note. Content views freeze the package set so what was tested is what ships. Before rebooting, the load balancer drains the node and monitoring is silenced for that host only. VM snapshots add a fallback but are not a substitute for backups, and should be deleted afterwards. Testing kdump with `echo c > /proc/sysrq-trigger` crashes the machine on purpose, so it belongs in a planned window. Dumps can contain secrets from memory, so restrict who can read them.""",
        quiz=(
            ("Why does kdump boot a second kernel?", "The crashed kernel cannot be trusted to save its own memory", ("The first kernel has no disk driver", "To apply the newest patch", "To keep services running during the crash"), "The capture kernel runs in reserved memory."),
            ("After dnf installs a new kernel, when is it in use?", "After the next reboot", ("Immediately", "After restarting systemd", "After the next login"), "uname -r shows the running one."),
            ("What does kpatch live patching change?", "Selected fixes in the running kernel without a reboot", ("All packages without restarts", "The boot loader entry", "The initramfs contents only"), "A full kernel update still needs a reboot."),
        ),
    ),
    _P + "10-production-incidents-and-leapp": Entry(
        explain="""An incident is handled in an order: confirm the impact, stabilise the service, find the cause, then fix it properly. Gather evidence before restarting anything that will destroy it, change one thing at a time, and keep a timeline. Ask what changed: a deployment, a patch, a certificate expiry, a full disk, a firewall rule.

#### In-place major upgrades with Leapp

Leapp upgrades RHEL one major version at a time (7 to 8, 8 to 9), only from supported source releases. It is a staged process. `leapp preupgrade` inspects the system and writes a report without changing it. Each finding has a risk level, and an **inhibitor** stops the upgrade until resolved. Some questions must be answered in an answer file with `leapp answer`. `leapp upgrade` downloads packages and prepares a special initramfs; the reboot then performs the package transaction offline, followed by further boots and checks.

Typical blockers are third-party or unsigned kernel modules, removed drivers, deprecated network or authentication settings, custom repositories and too little free space. Third-party software is not upgraded by Leapp unless its repositories and vendor support allow it.

#### Rollback

There is no supported downgrade. Rollback means restoring a VM snapshot or a tested backup, or keeping the old server and switching traffic back. For many estates building a new RHEL 9 host with automation and migrating to it is safer than upgrading in place; in-place wins when state is hard to move.""",
        diagram="""RHEL 8 (latest supported minor, fully patched)
   -> backup / snapshot
   -> leapp preupgrade -> /var/log/leapp/leapp-report.txt -> fix inhibitors (repeat)
   -> leapp upgrade -> reboot into upgrade initramfs -> packages replaced -> reboot
   -> RHEL 9 -> validate services, SELinux, network -> delete snapshot after soak
                      \\-- problem --> restore snapshot""",
        example="""**Pre-upgrade run on an application VM.** The report lists an inhibitor about `pam_pkcs11`, which was removed in RHEL 9, plus warnings about third-party packages. Confirm with the application and security owners that smart card login is not used before answering, then run the pre-upgrade again until no inhibitor remains.

Illustrative output (not captured from a live system):

```bash
$ sudo leapp preupgrade
Upgrade has been inhibited due to the following problems:
    1. Missing required answers in the answer file
$ grep -E 'Risk Factor|Title' /var/log/leapp/leapp-report.txt | head -2
Risk Factor: high (inhibitor)
Title: Missing required answers in the answer file
$ sudo leapp answer --section remove_pam_pkcs11_module_check.confirm=True
$ sudo leapp preupgrade
```

Only after a clean report: take the snapshot, stop the application so the snapshot and data are consistent, run `leapp upgrade`, reboot and watch the console. The host is unreachable over SSH for much of the upgrade, so console access is required. Afterwards check `cat /etc/redhat-release`, `systemctl --failed` and the application's own health test.""",
        commands="""sudo dnf update -y && sudo reboot            # start from a fully patched supported release
sudo dnf install -y leapp-upgrade            # upgrade tooling and data
sudo leapp preupgrade                        # read-only assessment
less /var/log/leapp/leapp-report.txt         # resolve every inhibitor, review high risks
sudo leapp upgrade                           # prepare, then reboot when told
cat /etc/redhat-release; uname -r            # confirm the new release
rpm -qa | grep el8                           # leftovers from the old release to review
systemctl --failed; journalctl -p err -b     # what broke""",
        failures=(
            ("Upgrade has been inhibited due to the following problems", "Read the inhibitor entries in leapp-report.txt and their remediation", "Resolve each inhibitor and rerun preupgrade until it is clean"),
            ("The upgrade stops for lack of disk space", "df -h on /, /var and /boot and the leapp report", "Extend the named filesystem before retrying the upgrade"),
            ("An application fails after the upgrade because a library or runtime changed", "journalctl for the unit and ldd on the binary", "Restore the snapshot, then obtain a build supported on the new release"),
            ("SSH is unavailable long after the upgrade reboot", "Watch the VM or BMC console for the upgrade progress or an emergency shell", "Use the console log to fix the fault or restore from the snapshot"),
        ),
        real="""Upgrades are programmes, not commands: inventory hosts by application, run `preupgrade` fleet-wide through Satellite, Red Hat Insights or Ansible, and group identical findings so each is solved once. Application owners sign off on support for the target release, and monitoring, backup, antivirus and storage agents are checked first because they break upgrades most often. Each wave has a change ticket with a go or no-go point and a timed rollback. During incidents the same discipline applies: one incident lead, one channel, status updates on a schedule, and a blameless review that turns the cause into an alert, a test or an automation change.""",
        quiz=(
            ("What does an inhibitor in a Leapp report mean?", "The upgrade will not proceed until it is resolved", ("A warning that can be ignored", "A package that will be updated first", "A service that will be stopped"), "Preupgrade lists them before any change."),
            ("How do you roll back a completed Leapp upgrade?", "Restore the snapshot or backup taken beforehand", ("Run leapp downgrade", "Boot the old kernel from GRUB", "Run dnf history undo"), "There is no supported in-place downgrade."),
            ("Before restarting a hung service during an incident you should", "Capture the logs and state that the restart would destroy", ("Upgrade the operating system", "Disable SELinux", "Clear the journal"), "Evidence is needed to find the cause."),
        ),
    ),
}
