# Simulation realism: consequences of actions

An action that reports success must be visible everywhere a real system would show it. This file lists the places
where that was not true, what was done, and what remains. The probes are permanent tests:

- `backend/tests/test_realism_linux.py` (base Linux terminal)
- `backend/tests/test_realism_linux_graded.py` (graded Linux, RHEL and shell-script terminal)
- `backend/tests/test_realism_packages.py` (one package database, and the state and column checks of the base terminal)
- `backend/tests/test_realism_package_hosts.py` (the package model on the GPU node, AI hall hosts, containers and pods; Linux command formats and exit codes)
- `backend/tests/test_realism_playgrounds.py` (Docker and Kubernetes playgrounds)
- `backend/tests/test_realism_iac_cloud.py` (Terraform terminal, OpenStack and AWS consoles)
- `backend/tests/test_realism_shell_text.py` (checksum verification, grep -f, quoting)
- `backend/tests/test_realism_consoles.py` (Azure, GCP, NetApp, Dell EMC, Commvault, Windows sandbox, data center, networking lab, Docker and Kubernetes graded engines, VMware)

## Fixed

| Area | Action | What did not happen |
| --- | --- | --- |
| Linux (base) | service stop, start, kill | ps, pgrep, ss and status kept a constant PID and time |
| Linux (base) | mask; delete sshd_config | the service still started |
| Linux (base) | useradd, userdel -r, su -c, crontab | no home directory, command ignored, crontab lost |
| Linux (base) | stop firewalld | firewall-cmd still answered |
| Linux (base) | write, fallocate, dd, delete | df never changed; a full disk still accepted writes |
| Linux (base) | link down, broken resolv.conf | routes stayed, names still resolved |
| Linux (base) | sysctl, journal, logger | /proc/sys unchanged, fixed journal dates, nothing logged |
| Linux (base) | reboot, session reload | only uptime reset; runtime changes and saved values wrong |
| Linux terminals | md5sum, sha1sum, sha256sum -c | the option was ignored and the command exited 0 whatever the files held |
| Linux terminals | grep -f | ignored in the base terminal, refused in graded labs |
| Linux terminals | backticks inside single quotes | the quoted command ran |
| Bare metal terminal | ipmitool sel list, info, clear | a placeholder line; now lists power, boot and hardware events |
| Bare metal terminal | other ipmitool commands | "executed" whatever was typed; now says not supported |
| AWS CLI | iam list-attached-user-policies and role policies | customer policies shown with an AWS-managed ARN |
| Linux (graded) | enable a package service | no process or listening socket although curl answered |
| Linux (graded) | stop, then start sshd or nginx | PID stayed in ps; start reported success and did nothing |
| Linux (graded) | start without a config file | silent success |
| Linux (graded) | is-active with several units | one answer |
| Linux (graded) | dd past the free space | wrote nothing and left df unchanged |
| Linux (graded) | link down | ip route still listed the routes |
| Linux (graded) | journal | a fixed date, different from status and /var/log/messages |
| Linux (graded) | reboot | sysctl -w survived; process start times were constant |
| Docker playground | ports, exec, volume and network rm, events, daemon stop | placeholder or missing behaviour; now the lab engine |
| Kubernetes playground | replicas, endpoints, delete by label, bad image, events, drain | wrong or missing; now the lab engine |
| Terraform terminal | ls, editing .tf files | files not on disk, terminal edits never reached plan |
| Terraform terminal | state list, state show, show, output | reported as unknown commands |
| Terraform terminal | fmt, import, workspace and others | now say they are not supported |
| OpenStack console | delete instance | volume stayed in-use, floating IP stayed associated |
| OpenStack CLI | help listed `volume create` | the command does not exist |
| AWS console | stop or start a terminated instance | the instance came back |
| AWS console | terminate instance | root volume and Elastic IP stayed attached |
| Linux terminals | mkfs and mount of a disk added to the machine | df reported 1.0G whatever the size of the disk |
| Azure console | delete a VM | its public IP stayed associated with the deleted VM |
| Azure console | restart a stopped VM | the VM started |
| Azure graded labs | start, stop, restart, deallocate | the power change never reached the lab terminal |
| GCP console | delete an instance | the boot disk stayed behind |
| GCP console | reset a stopped instance | the instance started |
| NetApp | unmap, offline or delete a LUN's volume, stop its SVM | the host kept the block device; now gone at the next rescan |
| Dell EMC | unmask, delete zone, take ports offline | the host kept the block device; now gone at the next rescan |
| Commvault | restore | restored files were empty; a restore to an unreachable client succeeded |
| Windows sandbox | disabled, locked or deleted account signs in | the sign-in succeeded |
| Windows sandbox | remove a role | its service kept running |
| Data center AI hall | reboot or power cycle a server | uptime stayed at 12 days |
| Linux terminals | dnf, yum, rpm install or remove | files, unit, user, which, version flag and history did not follow the package database |
| Linux terminals | apt on a Red Hat guest, rpm on an Ubuntu guest | both families answered; only the guest's own tools are there now |
| Linux (base, Ubuntu guest) | apt, apt-cache, dpkg, purge | dpkg missing, no history, a removed package could not be purged |
| Linux terminals | pip install and uninstall | placeholder versions, no command on PATH, Python 3.11 beside an RPM saying 3.9 |
| Linux terminals | node and npm after installing them | "command not available"; npm now installs, lists and removes (JavaScript is not executed) |
| Linux (base) | dnf update, check-update, list installed NAME, --version | check-update patched the host; the kernel did not change at reboot |
| Linux (base) | useradd -G, groupadd, usermod -aG a missing group, passwd -S | groups ignored or invented; duplicate group ids |
| Linux (base) | modprobe, rmmod, modinfo, modules-load.d | commands missing |
| Linux (base) | timedatectl set-timezone | acknowledged and ignored |
| Linux (base) | ls -ld, ps -ef, df -T and -i and /boot, umount status, tar czf, systemctl status, ip addr, ps VSZ and RSS | wrong columns, values or exit codes |
| Linux (base) | vgs, lvs, pvs, fdisk -l | 40G + 8G in a 48G group with 8G free; a disk listed that lsblk did not show; wrong partition sizes |
| Linux (base) | /etc/fstab, /etc/selinux/config | missing |
| GPU node, AI hall hosts | apt, apt-get, apt-cache, dpkg, dpkg-query | their own package lists; on the hall hosts no root needed, no history, no command added |
| Containers, pods, CI and security runners | apt-get, dpkg, apk, pip | installs were not tracked; now they need root (apt, apk), a package list (`apt-get update`) and `-y`, and stay in that container, pod or job |
| Linux terminals | lsblk -f, ls -l, stat, mount | columns missing, one fixed file date, no pseudo file systems |
| Linux (base) | rpm -q and dpkg -s for git and vim | the commands answered but the database did not list them |
| Linux (base) | grep, find, mkdir, rm, useradd, df PATH, ps -p, uname with a bad option, tar, free -h, ss, w | exit status, message or columns differed from the manual |
| Linux terminals | ln -s, ls -d, chown -R | ln copied the file, ls -d listed contents, chown -R changed nothing |
| Linux terminals | tar -tzf, tar -x | absolute names listed; extraction went back to the original place instead of -C or the working directory |

## Command formats checked

Compared with the public manual pages (man7.org and the GNU tar manual): grep(1), find(1), free(1), ss(8), tar, useradd(8),
rm(1), mkdir(1), w(1), lsblk(8), systemctl(1) (exit codes 0, 3 and 4), ls(1) (exit status), ps(1) (columns), findmnt(8)
(exit status), df(1). Also run and read, with no manual text to compare against (their pages do not state the output
format): du, top, uptime, ip addr, netstat, journalctl, chmod, stat, id, uname.

## Remaining

| Area | Behaviour | Reason |
| --- | --- | --- |
| Linux terminals | public names resolve with dig but ping cannot reach the internet | no internet underlay is modelled, by design |
| Linux (base) | `date` does not jump after `sleep` | the clock is the host's real clock |
| Linux (base) | mkfs and other less used storage commands | not audited |
| Terraform terminal, then `destroy` | Lab Server can report that the host is powered off | power synchronisation between consoles and terminal is owned by separate work |
| Platform console reboot, guest uptime | not covered here | owned by separate work |
| Bare metal (apart from ipmitool) | not probed | |
| Azure, GCP | only VM, disk, address and power paths probed; IAM, NSG and firewall, storage and platform services rely on their lab tests | |
| NetApp, Dell EMC, Commvault | only block presentation and restore paths probed; replication, snapshots and jobs rely on their lab tests | |
| Windows graded labs, networking lab, data center facility, VMware | only the probes listed above; otherwise their lab tests | |
| Linux terminals | an installed program the terminal has no model for says it is installed and that running it is not modelled | each tool needs its own behaviour |
| Linux terminals | man pages of installed packages carry a summary only | no manual text is shipped |
| Mesh, Nmap, CI workstation, SecOps workbench, AWX and networking-lab terminals | apt and dpkg are refused | they are restricted tool consoles, not general hosts |
| Kubernetes node shell (`ssh` to a node) | apt handles kubeadm, kubelet and kubectl only | the node models only the cluster packages |
| GPU node and AI hall hosts | dependency names of some packages follow the Red Hat family (nginx brings openssl-libs and pcre2) | the shared catalog has one dependency list |
| Containers, pods and CI runners | apt, apk and pip print a shorter transcript than the real tools; a program they install may not answer a version flag | each tool needs its own behaviour |
