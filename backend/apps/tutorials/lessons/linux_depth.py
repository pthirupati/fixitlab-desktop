"""Linux and RHEL incident lessons on the graded labs' broken machines: diagnose, repair, verify.

The machine is built by the lab's own setup, and the repair task passes only when every state check of that lab passes,
including its "nothing else was damaged" constraint."""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_labs

from .track_kit import lesson, see, task

# A diagnostic may well report the fault with a failing exit status (curl 60: certificate, sshd -t 255: bad config).
_ANY = (0, 1, 2, 3, 4, 60, 255)


def _incident(lab, slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world,
              look, look_how, fix_title, fix_say, fix, hints, verify, verify_how, quiz, minutes=25):
    def setup(env) -> None:
        linux_labs.apply_lab(lab, env.state)

    def repaired(env):
        ok, message = linux_labs.validate_linux_lab(env.state, lab)
        return ok, "" if ok else message

    return lesson(
        slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world,
        (see("look", "Collect the evidence", "Read the state before changing anything.", look, how=look_how, ok_codes=_ANY),
         task("repair", fix_title, fix_say, repaired, fix, hints),
         see("verify", "Prove the repair", "Check the result.", verify, how=verify_how)),
        quiz, setup=setup, hostname="rhel-prod-01", minutes=minutes)


LINUX_INODES = _incident(
    "lx-inode-exhaustion-spool",
    "linux-inode-exhaustion", "Linux", "intermediate", "No space left, but the disk is mostly empty",
    "Recognise inode exhaustion, delete only stale files and schedule the cleanup.",
    "A filesystem needs free blocks for data and a free inode for every file. Running out of either stops writes.",
    "A library with empty shelves but no catalogue cards left.",
    "Monitoring that watches only percentage full never sees this coming.",
    ["inode | the record that describes one file", "block | where file contents live", "df -i | inode usage", "purge job | scheduled cleanup"],
    "flowchart LR\n  app[\"sessions, one file each\"] --> ino[\"inode table full\"] --> err[\"No space left on device\"]",
    ["inode table | one entry per file | no new files", "find with -mtime | selects by age | live files deleted", "cron purge | keeps it from returning | the incident repeats"],
    ["No space left but df -h is low | df -i | find the directory with very many files",
     "rm: argument list too long | the shell expands every name | use find -delete",
     "Problem returns | no scheduled cleanup | add a purge with a safe age"],
    "Alert on inode usage as well as bytes.",
    ["df -h /var", "df -i /var"], "Bytes are fine while inode use is near 100 percent.",
    "Delete stale sessions and schedule the purge",
    "Remove session files older than 30 days and add a daily cron job that keeps doing it.",
    ["find /var/spool/app/sessions -type f -mtime +30 -delete",
     "printf '30 3 * * * root find /var/spool/app/sessions -type f -mtime +30 -delete\\n' > /etc/cron.d/session-purge"],
    ["Never delete the pending queue.", "A file in /etc/cron.d needs a user field."],
    ["df -i /var", "cat /etc/cron.d/session-purge"], "Inode use has dropped and the job is on disk.",
    ("Which command shows inode use?", ["df -h", "df -i", "du -s", "free -m"], 1, "-i switches df to inodes."))


LINUX_DEPENDENCY = _incident(
    "lx-unit-user-and-dependency",
    "linux-unit-dependencies", "Linux", "intermediate", "A service blocked by its dependency and its account",
    "Unmask a required unit, create the missing service account and enable the service.",
    "A unit can require other units and run as a particular user. Both must exist before it starts.",
    "A shop that cannot open until the power is on and the manager has arrived.",
    "The error you see is often one level away from the cause.",
    ["Requires= | a unit this one cannot run without", "masked | linked to nothing so it cannot start", "system account | a login-less user for a service",
     "enable | start at boot"],
    "flowchart LR\n  batchd -->|Requires| redis[\"redis-batch\"]\n  batchd -->|User=| acct[\"svc-batch\"]",
    ["dependency | must start first | the service never starts", "service account | limits rights | the unit fails with a user error", "enable | survives reboot | gone after patching"],
    ["Unit is masked | systemctl status | unmask it", "Failed to determine user credentials | journalctl -u | create the account",
     "Gone after reboot | systemctl is-enabled | enable it"],
    "Create service accounts with no shell; people never log in with them.",
    ["systemctl status batchd", "systemctl status redis-batch", "journalctl -u batchd"], "The queue unit is masked.",
    "Repair the chain", "Unmask the queue, create svc-batch as a system account, start and enable batchd.",
    ["systemctl unmask redis-batch", "useradd -r -s /sbin/nologin svc-batch", "systemctl start batchd", "systemctl enable batchd"],
    ["Do not remove Requires= from the unit.", "useradd -r creates a system account."],
    ["systemctl is-active batchd redis-batch", "id svc-batch"], "Both units are active and the account exists.",
    ("What does masking a unit do?", ["Hides its logs", "Makes it impossible to start", "Enables it", "Restarts it"], 1,
     "A masked unit points to /dev/null."))


LINUX_CPU = _incident(
    "lx-proc-cpu-hog",
    "linux-cpu-limits", "Linux", "advanced", "A process takes the whole CPU and returns when killed",
    "Find the unit behind a busy process and cap it through systemd without stopping the job.",
    "systemd keeps each service in a control group, where its CPU share can be limited.",
    "Giving one noisy guest a smaller table instead of throwing them out.",
    "Killing a supervised process just starts another copy.",
    ["cgroup | a group of processes with shared limits", "CPUQuota | the most CPU time a unit may use", "drop-in | a file that adds to a unit",
     "Restart= | systemd starting it again"],
    "flowchart LR\n  unit[\"renderd.service\"] --> cg[\"cgroup with CPUQuota\"] --> worker[\"busy worker\"]",
    ["unit | owns the processes | you fight the symptom", "quota | protects neighbours | database latency", "persistence | keeps the cap | back after reboot"],
    ["Killed process returns | systemctl status on its PID | limit or fix the unit", "Other services slow | ps sorted by CPU | cap the offender",
     "Limit lost | where it was set | use set-property so it is saved"],
    "A cap buys time; raise the underlying bug with the owning team.",
    ["ps aux --sort=-%cpu", "systemctl status renderd"], "A worker belonging to renderd uses most of a CPU.",
    "Cap the service", "Set a 50 percent CPU quota on renderd, keeping it running.",
    ["systemctl set-property renderd CPUQuota=50%"],
    ["Do not kill the database.", "set-property applies now and persists."],
    ["systemctl show renderd -p CPUQuotaPerSecUSec", "ps aux --sort=-%cpu"], "The quota is recorded and the worker is throttled.",
    ("Why did kill -9 not help?", ["Wrong signal", "The service manager started it again", "The PID was wrong", "CPU was broken"], 1,
     "Act on the unit, not the process."))


LINUX_SSH_KEY = _incident(
    "lx-ssh-key-auth-refused",
    "linux-ssh-key-troubleshooting", "Linux", "advanced", "sshd refuses a key that looks right",
    "Fix ownership, modes, the key file and its SELinux label until the login works.",
    "sshd trusts a key file only if nobody else could have changed it.",
    "A signature card is only accepted if it has been kept in a locked drawer.",
    "Key login failures give the client almost no reason; the server logs do.",
    ["authorized_keys | the public keys allowed in", "StrictModes | refuse loosely protected files", "SELinux type | what sshd may read",
     "secure log | where the reason is written"],
    "flowchart LR\n  ci[\"CI private key\"] --> sshd --> checks[\"modes, owner, label\"] --> file[\"authorized_keys\"]",
    ["home and .ssh modes | protect the file | key ignored", "one key per line | parsable | the wrapped key is unreadable", "ssh_home_t | allowed to sshd | denial in the audit log"],
    ["Permission denied (publickey) | /var/log/secure | fix modes and owner", "Modes right, still refused | ls -Z | restorecon",
     "One key works, another not | the line breaks | put each key on one line"],
    "Manage authorized_keys with configuration management, not by pasting.",
    ["ls -ld /home/deploy /home/deploy/.ssh", "ls -lZ /home/deploy/.ssh/authorized_keys", "tail -n 20 /var/log/secure"],
    "Look for bad ownership or modes and the label on the key file.",
    "Repair the key file", "Keep the laptop key, add the whole CI key on one line, then fix owner, modes and label.",
    ["grep deploy@laptop /home/deploy/.ssh/authorized_keys > /tmp/ak.new", "cat /root/ci/id_ed25519.pub >> /tmp/ak.new",
     "cat /tmp/ak.new > /home/deploy/.ssh/authorized_keys", "chown deploy:deploy /home/deploy/.ssh/authorized_keys",
     "chmod 600 /home/deploy/.ssh/authorized_keys", "chmod 755 /home/deploy", "restorecon -R /home/deploy/.ssh"],
    ["Do not turn StrictModes off.", "Build the new file from the good line and the public key."],
    ["ssh -i /root/ci/id_ed25519 deploy@localhost true", "ls -lZ /home/deploy/.ssh/authorized_keys"], "The login succeeds.",
    ("Where do you read why sshd refused a key?", ["The client only", "The server's secure log", "/etc/hosts", "dmesg only"], 1,
     "The server logs the reason."))


LINUX_SSHD = _incident(
    "lx-sshd-hardening-dropin",
    "linux-sshd-hardening", "Linux", "advanced", "Harden sshd without locking yourself out",
    "Fix a broken configuration, remove an overriding drop-in and apply a baseline safely.",
    "sshd reads drop-in files in order and the first value it sees wins.",
    "The first note pinned to the board is the one everybody follows.",
    "A baseline that looks applied but is overridden fails the audit and the server.",
    ["drop-in | a file in sshd_config.d", "first value wins | later duplicates are ignored", "sshd -t | test the configuration", "reload | apply without dropping sessions"],
    "flowchart TB\n  main[\"sshd_config Include\"] --> d0[\"00 legacy\"] --> d1[\"10 hardening\"] --> eff[\"effective settings\"]",
    ["syntax test | catches errors | sshd fails to restart", "file order | decides the winner | baseline ignored", "AllowGroups | restricts who logs in | administrators locked out"],
    ["sshd -t fails | read the line number | correct the option name", "Setting has no effect | sshd -T shows effective values | remove or out-order the earlier file",
     "Locked out | an open session | check group membership before reload"],
    "Keep a session open while you change sshd, and test a second login before closing it.",
    ["sshd -t", "ls /etc/ssh/sshd_config.d", "sshd -T"], "The test reports a bad option and a legacy file sorts first.",
    "Apply the baseline", "Fix the typo, remove the legacy file, write the baseline, test and reload.",
    ["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config",
     "rm -f /etc/ssh/sshd_config.d/00-legacy-access.conf",
     "printf 'PermitRootLogin no\\nPasswordAuthentication no\\nMaxAuthTries 4\\nX11Forwarding no\\nClientAliveInterval 300\\n"
     "AllowGroups sshusers\\n' > /etc/ssh/sshd_config.d/10-hardening.conf", "sshd -t", "systemctl reload sshd"],
    ["Run sshd -t before every reload.", "Use a low number so your file is read early."],
    ["sshd -T", "systemctl is-active sshd"], "The effective settings match the baseline.",
    ("Two files set PermitRootLogin. Which wins?", ["The last read", "The first read", "The main file always", "Neither"], 1,
     "sshd keeps the first value."))


LINUX_INTRUSION = _incident(
    "lx-ir-trojaned-curl-suid",
    "linux-incident-response-host", "Linux", "production", "Clean up after a trojaned binary and persistence",
    "Verify packages, remove an attacker's files, scheduled job and key, and keep the evidence.",
    "Attackers replace trusted tools, hide privileged files and arrange to come back.",
    "Changing the locks, then looking for the spare key left under the mat.",
    "Removing only the alarm that fired leaves the other ways in.",
    ["rpm -V | compare files with the package database", "setuid | runs as the file's owner", "persistence | a way to return", "evidence | logs kept for the investigation"],
    "flowchart LR\n  attacker --> curl[\"replaced curl\"]\n  attacker --> suid[\"hidden setuid shell\"]\n  attacker --> cron[\"cron job\"]\n  attacker --> key[\"ssh key\"]",
    ["package check | finds changed binaries | trojan stays", "setuid search | finds hidden root shells | attacker stays root", "key review | closes access | they log back in"],
    ["rpm -V reports a change | is it a config or a binary | reinstall only the binary's package", "File owned by no package | rpm -qf | remove after recording it",
     "It comes back | cron and authorized_keys | remove every persistence"],
    "On a real incident, isolate and image the host first, and rebuild it afterwards.",
    ["rpm -V curl", "find / -perm -4000 -type f", "cat /etc/cron.d/sysupdate", "cat /root/.ssh/authorized_keys"],
    "A changed curl, a setuid file no package owns, a cron entry and an unknown key.",
    "Remove every foothold", "Reinstall curl, remove the hidden file, the cron job and the attacker's key.",
    ["dnf reinstall -y curl", "rm -f /usr/local/bin/.update", "rm -f /etc/cron.d/sysupdate",
     "sed -i '/backup@update-svc/d' /root/.ssh/authorized_keys"],
    ["Do not clear /var/log/secure.", "Keep the operations key."],
    ["rpm -V curl", "cat /root/.ssh/authorized_keys"], "rpm reports nothing for the binary and only known keys remain.",
    ("Why keep the logs?", ["They save space", "They are the evidence of what happened", "sshd requires them", "For speed"], 1,
     "The investigation needs them."), minutes=30)


LINUX_CA = _incident(
    "lx-tls-internal-ca-trust",
    "linux-internal-ca-trust", "Linux", "production", "Trust the company's own certificate authority",
    "Install a corporate root certificate so tools verify internal HTTPS without switching checks off.",
    "A certificate is trusted when it is signed by an authority the machine already knows.",
    "A visitor badge is accepted only if the guard knows who issued it.",
    "Turning verification off hides the next real attack.",
    ["root CA | the top of a trust chain", "anchors | the directory of extra trusted roots", "trust bundle | the generated list tools read",
     "curl error 60 | the chain could not be verified"],
    "flowchart LR\n  ca[\"corporate root\"] --> anchors --> upd[\"update-ca-trust\"] --> bundle[\"system bundle\"] --> curl",
    ["anchors file | your added root | still untrusted", "update-ca-trust | rebuilds the bundle | the file has no effect", "verification | protects the connection | interception goes unnoticed"],
    ["curl: (60) | openssl or curl -v | install the issuing root", "Added file, same error | bundle not rebuilt | run update-ca-trust",
     "Only one tool fails | it has its own store | configure that tool"],
    "Distribute the root through configuration management so new hosts have it from the start.",
    ["curl https://repo.corp.example/", "ls /root/corp-root-ca.pem"], "curl reports that it cannot verify the certificate.",
    "Install the root", "Copy the CA into the anchors directory and rebuild the trust bundle.",
    ["cp /root/corp-root-ca.pem /etc/pki/ca-trust/source/anchors/", "update-ca-trust extract"],
    ["Never use -k as the fix.", "The bundle is generated; do not edit it."],
    ["curl https://repo.corp.example/", "ls /etc/pki/ca-trust/source/anchors"], "The request succeeds with verification on.",
    ("Where do extra trusted roots go on RHEL?", ["/etc/ssl/private", "/etc/pki/ca-trust/source/anchors", "/root", "/var/lib"], 1,
     "Then run update-ca-trust."))


# =========================================================================== RHEL
RHEL_TIME = _incident(
    "lx-chrony-corp-ntp",
    "rhel-time-synchronisation", "RHEL", "intermediate", "Authentication fails because the clock drifted",
    "Point chronyd at the company's time servers, enable it and correct the offset.",
    "Servers agree on time through NTP. chronyd is the client and server for it on RHEL.",
    "Everyone setting their watch to the same station clock.",
    "Kerberos, certificates and log correlation all break when clocks disagree.",
    ["NTP | the time synchronisation protocol", "chronyd | the time daemon", "offset | how far the clock is wrong", "makestep | jump the clock when the error is large"],
    "flowchart LR\n  s1[\"ntp1.corp.example\"] --> chronyd --> clock[\"system clock\"]\n  s2[\"ntp2.corp.example\"] --> chronyd",
    ["server lines | where time comes from | blocked source, no sync", "enabled chronyd | keeps time after reboot | drift returns", "makestep | fixes large offsets | slow correction for hours"],
    ["Clock skew too great | chronyc tracking | restore synchronisation", "No selected source | chronyc sources | use reachable servers",
     "Offset stays | no makestep | allow an initial step"],
    "Monitor the offset, not only whether the daemon is running.",
    ["chronyc sources", "chronyc tracking", "systemctl status chronyd"], "The daemon is off and the offset is minutes.",
    "Configure and start chronyd", "Replace the public pool with the two corporate servers, allow a step and enable the daemon.",
    ["sed -i '/^pool /d' /etc/chrony.conf", "echo 'server ntp1.corp.example iburst' >> /etc/chrony.conf",
     "echo 'server ntp2.corp.example iburst' >> /etc/chrony.conf", "echo 'makestep 1.0 3' >> /etc/chrony.conf",
     "systemctl enable --now chronyd"],
    ["Keep the drift file line.", "Do not add an allow line; this host is only a client."],
    ["chronyc sources", "chronyc tracking"], "A source is marked ^* and the offset is under a second.",
    ("What does ^* mean in chronyc sources?", ["Unreachable", "The currently selected server", "A local clock", "An error"], 1,
     "It is the source in use."))


RHEL_LVM = _incident(
    "lx-lvm-grow-xfs-ext4",
    "rhel-grow-logical-volumes", "RHEL", "advanced", "Grow two full volumes while they are mounted",
    "Read free space in the volume group and grow an XFS and an ext4 filesystem online.",
    "A logical volume can be made bigger from free space, and its filesystem grown to match.",
    "Enlarging a room, then laying the new floor so it can be walked on.",
    "Growing only the volume leaves the filesystem, and the alert, unchanged.",
    ["volume group | a pool of disk space", "logical volume | a slice of the pool", "extend | make it bigger", "-r | resize the filesystem too"],
    "flowchart LR\n  vg[\"volume group free space\"] --> lv1[\"lv_reports xfs\"]\n  vg --> lv2[\"lv_archive ext4\"]",
    ["VG free space | the limit | extend fails", "filesystem resize | what applications see | df unchanged", "size plan | shares the pool | one volume takes all"],
    ["df unchanged after lvextend | lvs against df | resize the filesystem or use -r", "Insufficient free space | vgs | add a disk or reduce the request",
     "XFS cannot shrink | plan sizes first | grow in steps"],
    "Leave some space free in the group for the next emergency.",
    ["df -h /srv/reports /srv/archive", "vgs", "lvs"], "Both mounts are nearly full and the group has 12 GiB free.",
    "Extend both", "Add 7 GiB to lv_reports and 4 GiB to lv_archive, growing each filesystem.",
    ["lvextend -L +7G -r /dev/vg_apps/lv_reports", "lvextend -L +4G -r /dev/vg_apps/lv_archive"],
    ["-r does the filesystem step for both types.", "Do not give one volume all the free space."],
    ["df -h /srv/reports /srv/archive", "vgs"], "Both mounts are below 75 percent.",
    ("Which filesystem cannot be shrunk?", ["ext4", "XFS", "Both can", "Neither can grow"], 1, "XFS only grows."))


RHEL_SSH_PORT = _incident(
    "lx-ssh-port-2222-selinux",
    "rhel-move-ssh-port", "RHEL", "advanced", "Move sshd to another port through SELinux and the firewall",
    "Change the port in sshd, SELinux and firewalld so the restart succeeds and clients connect.",
    "Three separate guards care about a port: the service configuration, SELinux and the firewall.",
    "Moving a shop entrance: new door, updated licence and a new sign.",
    "Changing only the configuration leaves a service that will not start, on a remote machine.",
    ["port label | the SELinux type of a port", "semanage | edit SELinux policy settings", "permanent rule | survives a reload", "sshd -t | test before restart"],
    "flowchart LR\n  cfg[\"sshd_config Port 2222\"] --> se[\"SELinux ssh_port_t\"] --> fw[\"firewalld 2222/tcp\"] --> client",
    ["sshd config | which port | still on 22", "SELinux label | permission to bind | restart fails", "firewall | reachability | connection times out"],
    ["Restart fails with permission denied | ausearch or journal | label the port", "Service up but unreachable | firewall-cmd --list-all | open the port",
     "Works until reload | runtime only rule | add --permanent then reload"],
    "Keep the old session open until a new login on the new port works.",
    ["grep Port /etc/ssh/sshd_config", "semanage port -l | grep ssh", "firewall-cmd --list-all"], "Port 22 is configured, labelled and open.",
    "Move the port", "Set Port 2222, label it, open it, remove the ssh service and restart sshd.",
    ["sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config", "sshd -t", "semanage port -a -t ssh_port_t -p tcp 2222",
     "firewall-cmd --permanent --add-port=2222/tcp", "firewall-cmd --permanent --remove-service=ssh", "firewall-cmd --reload",
     "systemctl restart sshd"],
    ["SELinux stays enforcing.", "Reload firewalld after permanent changes."],
    ["ss -ltnp", "firewall-cmd --list-all"], "sshd listens on 2222 and the firewall allows it.",
    ("Why does sshd fail to bind the new port before semanage?",
     ["The firewall blocks binding", "SELinux only lets it bind ports labelled for ssh", "Ports above 1024 are forbidden", "sshd is hard-coded"], 1,
     "The label is the permission."))


RHEL_PATCH = _incident(
    "lx-cve-openssl-restart",
    "rhel-security-advisory-restart", "RHEL", "production", "Patch a library and restart what still uses it",
    "Record the advisories, apply the security update and restart the service holding the old library.",
    "Updating a library on disk does not change programs that already loaded it.",
    "New brake pads in the box do nothing until they are fitted.",
    "A patched package with an unrestarted service is still vulnerable.",
    ["advisory | a published fix", "security update | only packages with fixes", "pinned package | held at a version on purpose", "loaded library | the copy in memory"],
    "flowchart LR\n  scan[\"updateinfo\"] --> update[\"dnf update --security\"] --> disk[\"new openssl-libs\"]\n  disk --> restart[\"restart payments-api\"]",
    ["scan report | evidence | nothing to show the auditor", "security filter | limits change | unplanned upgrades", "restart | loads the fix | still vulnerable"],
    ["Package fixed, scanner still alerts | service start time | restart the consumer", "Unexpected upgrades | plain dnf update | use --security",
     "Pinned runtime changed | check the exclude list | respect the pin"],
    "Plan restarts with the service owner and verify health afterwards.",
    ["dnf updateinfo list --security", "rpm -q openssl-libs", "systemctl status payments-api"], "An advisory is listed for openssl.",
    "Record, patch and restart", "Save the scan, apply security updates and restart payments-api.",
    ["mkdir -p /root/security", "dnf updateinfo list --security > /root/security/scan-report.txt", "dnf update --security -y",
     "systemctl restart payments-api"],
    ["Keep the pinned runtime.", "The report must exist before the change."],
    ["rpm -q openssl-libs", "systemctl is-active payments-api"], "The new version is installed and the service is active.",
    ("Why restart after updating openssl-libs?",
     ["dnf requires it", "Running processes keep the old library in memory", "To rotate logs", "To free disk"], 1,
     "The fix applies when the library is loaded again."))


RHEL_ZONES = _incident(
    "lx-fw-zone-ops-source",
    "rhel-firewalld-source-zones", "RHEL", "production", "Keep management ports for the operations network only",
    "Use a source zone so ssh and Cockpit are reachable only from operations, and web stays public.",
    "firewalld groups rules into zones, and traffic can be sorted into a zone by where it comes from.",
    "A staff entrance and a public entrance to the same building.",
    "Management ports open to the internet are attacked within minutes.",
    ["zone | a named set of allowed traffic", "source | an address range bound to a zone", "runtime | active now", "permanent | what returns after reload"],
    "flowchart LR\n  ops[\"10.20.5.0/24\"] --> internal[\"internal zone: ssh, cockpit\"]\n  world[\"everyone else\"] --> public[\"public zone: http, https\"]",
    ["source binding | selects the zone | operations locked out", "service removal | closes exposure | still open to all", "reload | makes permanent live | the two differ"],
    ["Operations cannot log in | firewall-cmd --get-active-zones | bind the source first", "Change lost | runtime only | use --permanent then --reload",
     "Still exposed | list public zone | remove the service there"],
    "Add the source before removing ssh from public, or you cut your own session.",
    ["firewall-cmd --get-active-zones", "firewall-cmd --zone=public --list-all"], "ssh and cockpit are allowed in the public zone.",
    "Separate management from public", "Bind the ops subnet to internal, remove management from public and add https.",
    ["firewall-cmd --permanent --zone=internal --add-source=10.20.5.0/24", "firewall-cmd --permanent --zone=public --remove-service=ssh",
     "firewall-cmd --permanent --zone=public --remove-service=cockpit", "firewall-cmd --permanent --zone=public --add-service=https",
     "firewall-cmd --reload"],
    ["Do all changes with --permanent, then reload once.", "Do not touch trusted or drop."],
    ["firewall-cmd --get-active-zones", "firewall-cmd --zone=public --list-all"], "internal has the source and public offers only web services.",
    ("A packet comes from a source bound to the internal zone. Which rules apply?",
     ["Public", "Internal", "Both always", "None"], 1, "A source binding takes precedence over the interface's zone."))


LESSONS = (LINUX_INODES, LINUX_DEPENDENCY, LINUX_CPU, LINUX_SSH_KEY, LINUX_SSHD, LINUX_INTRUSION, LINUX_CA, RHEL_TIME, RHEL_LVM,
           RHEL_SSH_PORT, RHEL_PATCH, RHEL_ZONES)
