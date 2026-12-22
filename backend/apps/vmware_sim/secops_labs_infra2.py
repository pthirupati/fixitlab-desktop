"""Security labs 27-30: sshd hardening, a default-deny firewall (IPv4 and IPv6), auditd tamper evidence, least-privilege sudoers.

Each is graded by running the learner's file through a deterministic model of the target (`secops_hostmodels`): an sshd_config
evaluator with an algorithm negotiation model, an iptables-restore evaluator, an audit.rules evaluator and a sudoers evaluator."""

from __future__ import annotations

import ipaddress
import re

from . import secops_hostmodels as H
from .secops_labs import register_lab

# ══ 27. sshd_config ══════════════════════════════════════════════════════════════════════════════════════════════════════

SSH_CONF = '''\
# /etc/ssh/sshd_config - bastion01 (OpenSSH 8.9, Ubuntu 22.04)
Port 22
HostKey /etc/ssh/ssh_host_ed25519_key
PermitRootLogin yes
PasswordAuthentication yes
PubkeyAuthentication yes
PermitEmptyPasswords yes
UsePAM yes
KbdInteractiveAuthentication yes
MaxAuthTries 10
LoginGraceTime 2m
X11Forwarding yes
AllowTcpForwarding yes
AllowAgentForwarding yes
Ciphers aes128-cbc,3des-cbc,aes256-cbc,aes128-ctr
MACs hmac-md5,hmac-sha1,hmac-sha2-256
KexAlgorithms diffie-hellman-group1-sha1,diffie-hellman-group14-sha1,diffie-hellman-group14-sha256
LogLevel QUIET
Subsystem sftp /usr/lib/openssh/sftp-server
'''
SSH_POLICY = '''\
# SSH policy for bastion01

Accounts (see users.txt): alice (staff, key), deploy (CI, key, from the CI network 10.9.0.0/24 only), backup (backup server 10.9.0.7, key, SFTP only),
bob (contractor, password only, no access any more), kiosk (empty password, no access), root (no remote login).

1. No root login. No password logins of any kind: PasswordAuthentication no AND keyboard-interactive/PAM off (with UsePAM yes, KbdInteractiveAuthentication yes
   still accepts passwords). No empty passwords.
2. Cryptography: only strong algorithms. The default lists still contain SHA-1 MACs and key exchange, so write explicit Ciphers, MACs and KexAlgorithms lines.
   Allowed: AES-CTR/GCM and ChaCha20; HMAC-SHA2 (ETM preferred); curve25519, ECDH NIST curves, DH group14-sha256 and larger. Refused: any CBC cipher, 3DES, MD5/SHA-1 MACs,
   DH group1 and group14-sha1. Our CI runner image is old but supports aes128-ctr, hmac-sha2-256 and diffie-hellman-group14-sha256: it must keep working.
3. Who may log in: only alice, deploy (from 10.9.0.0/24) and backup (from 10.9.0.0/24). backup gets SFTP only: ForceCommand internal-sftp, a ChrootDirectory, no forwarding, no TTY.
4. Hygiene: MaxAuthTries 3 or less, LoginGraceTime 30 seconds or less, no X11/agent/TCP forwarding for anyone, ClientAliveInterval 300 or less with ClientAliveCountMax 2 or less,
   LogLevel VERBOSE (records key fingerprints).
5. Keep Port 22, the host key and the sftp Subsystem. `sshd -t` must pass.

Tools: `sshd -t`, `sshd -T [-C user=alice,addr=10.9.0.5]`, `ssh-sim <user> [--method key|password|kbd] [--from <ip>] [--sftp] [--command <cmd>] [--client <profile>]`, `ssh-audit`.
Client profiles: legacy-appliance, ci-runner-old, modern-laptop.
'''
SSH_USERS_TXT = '''\
user      authentication available         notes
root      key, password                    must never log in remotely
alice     key (ed25519), password          staff, sudo
deploy    key                              CI runners from 10.9.0.0/24
backup    key                              backup server 10.9.0.7, SFTP only (needs chroot /srv/backup)
bob       password                         contractor, contract ended
kiosk     empty password                   old lobby machine, decommissioned
'''
INTERNET, CI_NET, CI_IP = "198.51.100.10", "10.9.0.0/24", "10.9.0.5"


def _ssh(state):
    return state["files"].get("sshd_config", "")


def _sec(v: str) -> int:
    m = re.fullmatch(r"(\d+)([smhdw]?)", str(v).strip().lower())
    if not m:
        return 10 ** 9
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[m.group(2)]


def ssh_t1(state):
    text = _ssh(state)
    _g, _m, errs = H.parse_sshd(text)
    if errs:
        return False, f"sshd -t: line {errs[0][0]}: {errs[0][1]}"
    for method in ("key", "password", "kbd"):
        ok, why = H.ssh_attempt(text, "root", method, "10.9.0.5")
        if ok:
            return False, f"root can log in over SSH with {method} ({why}): PermitRootLogin no"
    for user in ("alice", "bob"):
        for method in ("password", "kbd"):
            ok, why = H.ssh_attempt(text, user, method, INTERNET)
            if ok:
                return False, f"{user} can log in with a password via {'keyboard-interactive (PAM)' if method == 'kbd' else 'PasswordAuthentication'}: {why}" + (" - with UsePAM yes, KbdInteractiveAuthentication must be no as well" if method == "kbd" else "")
    for method in ("password", "kbd"):
        ok, _w = H.ssh_attempt(text, "kiosk", method, INTERNET)
        if ok:
            return False, "an account with an empty password can log in: PermitEmptyPasswords no"
    ok, why = H.ssh_attempt(text, "alice", "key", INTERNET)
    if not ok:
        return False, f"alice's key login no longer works ({why}): do not lock the admins out"
    ok, why = H.ssh_attempt(text, "deploy", "key", CI_IP)
    if not ok:
        return False, f"the CI runner (deploy, key, 10.9.0.5, old client) can no longer log in: {why}"
    return True, ""


def ssh_t2(state):
    text = _ssh(state)
    eff = H.effective_sshd(text, "alice", INTERNET)
    for key, label in (("ciphers", "cipher"), ("macs", "MAC"), ("kexalgorithms", "key exchange")):
        bad = [a for a in eff[key].split(",") if H.WEAK[key].search(a)]
        if bad:
            return False, f"weak {label} algorithms are still offered: {', '.join(bad)}" + (" (the default list is used because no explicit line is set)" if key not in {k for k in ("ciphers", "macs", "kexalgorithms") if re.search(rf"(?im)^\s*{H.SSHD_KEYWORDS[key]}\s", text)} else "")
    ok, why = H.ssh_negotiate(eff, H.CLIENTS["legacy-appliance"])
    if ok:
        return False, "the legacy appliance (CBC, MD5, group1) can still negotiate a session"
    for name in ("ci-runner-old", "modern-laptop"):
        ok, why = H.ssh_negotiate(eff, H.CLIENTS[name])
        if not ok:
            return False, f"the {name} client can no longer connect: {why}"
    return True, ""


def ssh_t3(state):
    text = _ssh(state)
    ok, why = ssh_t1(state)
    if not ok:
        return False, "finish the login rules first: " + why
    ok, why = ssh_t2(state)
    if not ok:
        return False, "finish the cryptography first: " + why
    for method in ("key", "password", "kbd"):
        for addr in (INTERNET, CI_IP):
            ok, why = H.ssh_attempt(text, "bob", method, addr)
            if ok:
                return False, "bob (the ended contract) can still reach a session: restrict logins with AllowUsers"
    ok, why = H.ssh_attempt(text, "deploy", "key", INTERNET)
    if ok:
        return False, "deploy can log in from the internet: allow it only from 10.9.0.0/24 (AllowUsers deploy@10.9.0.* or a Match Address block)"
    ok, why = H.ssh_attempt(text, "backup", "key", INTERNET, sftp=True)
    if ok:
        return False, "backup can connect from the internet: only the backup network 10.9.0.0/24"
    ok, why = H.ssh_attempt(text, "backup", "key", "10.9.0.7", sftp=True)
    if not ok:
        return False, f"backup can no longer use SFTP from the backup server: {why}"
    ok, why = H.ssh_attempt(text, "backup", "key", "10.9.0.7", command="id")
    if ok:
        return False, f"backup can get a shell or run a command ({why}): ForceCommand internal-sftp in a `Match User backup` block"
    eff_b = H.effective_sshd(text, "backup", "10.9.0.7")
    if not eff_b.get("chrootdirectory"):
        return False, "backup's SFTP session is not chrooted: add ChrootDirectory /srv/backup in its Match block"
    eff = H.effective_sshd(text, "alice", INTERNET)
    checks = [(int(eff["maxauthtries"]) <= 3, "MaxAuthTries must be 3 or less"), (_sec(eff["logingracetime"]) <= 30, "LoginGraceTime must be 30 seconds or less"),
              (eff["x11forwarding"] == "no", "X11Forwarding no"), (eff["allowtcpforwarding"] in ("no", "local") and eff["allowtcpforwarding"] == "no", "AllowTcpForwarding no"),
              (eff["allowagentforwarding"] == "no", "AllowAgentForwarding no"), (0 < int(eff["clientaliveinterval"]) <= 300, "ClientAliveInterval between 1 and 300"),
              (int(eff["clientalivecountmax"]) <= 2, "ClientAliveCountMax 2 or less"), (eff["loglevel"].upper() == "VERBOSE", "LogLevel VERBOSE")]
    for good, msg in checks:
        if not good:
            return False, msg
    return True, ""


def ssh_collateral(state):
    text = _ssh(state)
    eff = H.effective_sshd(text, "alice", INTERNET)
    if eff["port"] != "22":
        return False, "keep Port 22"
    g, _m, _e = H.parse_sshd(text)
    if "hostkey" not in g:
        return False, "keep the HostKey line"
    if not any("sftp" in s for s in eff.get("subsystem", [])):
        return False, "keep the sftp Subsystem (the backup job needs it)"
    return True, ""


def _need(fn):
    def run(state, args):
        return fn(state, args)
    return run


def _sshd_cmd(state, args):
    flat: list[str] = []
    for a in args:
        flat += [f"-{c}" for c in a[1:]] if re.fullmatch(r"-[tT][a-zA-Z]+", a) else [a]
    path = flat[flat.index("-f") + 1] if "-f" in flat and flat.index("-f") + 1 < len(flat) else "sshd_config"
    path = path.rsplit("/", 1)[-1] if path.startswith("/etc/ssh/") else path
    text = state["files"].get(path)
    if text is None:
        return 255, f"sshd: Can't open config file {path}: No such file or directory"
    if "-t" in flat:
        _g, _m, errs = H.parse_sshd(text)
        if errs:
            n, msg = errs[0]
            return 255, f"/etc/ssh/sshd_config line {n}: {msg}\n/etc/ssh/sshd_config: terminating, {len(errs)} bad configuration options"
        return 0, ""
    if "-T" in flat:
        user, addr = "", INTERNET
        if "-C" in flat:
            spec = flat[flat.index("-C") + 1] if flat.index("-C") + 1 < len(flat) else ""
            for part in spec.split(","):
                k, _, v = part.partition("=")
                if k == "user":
                    user = v
                if k == "addr":
                    addr = v
        eff = H.effective_sshd(text, user, addr)
        rows = []
        for k in sorted(eff):
            v = eff[k]
            for item in (v if isinstance(v, list) else [v]):
                rows.append(f"{k} {item}")
        return 0, "\n".join(rows)
    return 2, "usage: sshd -t [-f file] | sshd -T [-C user=U,addr=A] [-f file]"


def _systemctl_ssh(state, args):
    verbs = [a for a in args if not a.startswith("-")]
    if len(verbs) < 2 or verbs[0] not in ("reload", "restart", "status") or verbs[1] not in ("sshd", "ssh", "sshd.service", "ssh.service"):
        return 1, "systemctl: this lab models `systemctl reload|restart sshd` only (it re-reads sshd_config like the real unit)"
    _g, _m, errs = H.parse_sshd(_ssh(state))
    if verbs[0] == "status":
        return 0, "ssh.service - OpenBSD Secure Shell server\n   Active: active (running)  [model]"
    if errs:
        return 1, f"Job for ssh.service failed because the control process exited with error code.\nsshd: /etc/ssh/sshd_config line {errs[0][0]}: {errs[0][1]}"
    return 0, f"ssh.service {verbs[0]}ed: the effective configuration is now the one `sshd -T` prints (model: no daemon runs)"


def _ssh_sim(state, args):
    if not args:
        return 2, "usage: ssh-sim <user> [--method key|password|kbd] [--from <ip>] [--sftp] [--command <cmd>] [--client legacy-appliance|ci-runner-old|modern-laptop]"
    user, opts = args[0], args[1:]

    def opt(name, default):
        return opts[opts.index(name) + 1] if name in opts and opts.index(name) + 1 < len(opts) else default
    client = opt("--client", None)
    if client is not None and client not in H.CLIENTS:
        return 2, "unknown client profile; try legacy-appliance, ci-runner-old or modern-laptop"
    ok, msg = H.ssh_attempt(_ssh(state), user, opt("--method", "key"), opt("--from", INTERNET), opt("--command", None), "--sftp" in opts, client)
    return (0 if ok else 255), (f"{user}@bastion01: {msg}" if ok else f"{user}@bastion01: {msg}")


def _ssh_audit(state, args):
    eff = H.effective_sshd(_ssh(state), "alice", INTERNET)
    rows = [f"# algorithm review of the effective configuration", f"ciphers: {eff['ciphers']}", f"macs:    {eff['macs']}", f"kex:     {eff['kexalgorithms']}"]
    rows += H.sshd_findings(_ssh(state)) or ["(pass) no weak algorithms"]
    for name, c in H.CLIENTS.items():
        ok, why = H.ssh_negotiate(eff, c)
        rows.append(f"client {name:<17} {'connects (' + why + ')' if ok else 'REFUSED: ' + why}")
    return 0, "\n".join(rows)


def register_ssh():
    register_lab(
        "sec-sshd-config-hardening", tech="security", title="bastion01: harden sshd without locking out the people and jobs that need it",
        ticket=("The audit found root and password logins on the bastion, empty passwords accepted, CBC/3DES/MD5/SHA-1 algorithms, no login restrictions and generous retry limits. "
                "Harden sshd_config to the policy. Beware: with UsePAM yes, switching off PasswordAuthentication alone still lets passwords in through keyboard-interactive, "
                "and the CI runner (old client, 10.9.0.5) and the backup job (SFTP from 10.9.0.7) must keep working."),
        files={"sshd_config": SSH_CONF, "POLICY.md": SSH_POLICY, "users.txt": SSH_USERS_TXT}, readonly=("POLICY.md", "users.txt"),
        tasks=[
            ("t1", "Root cannot log in, no password works (not even keyboard-interactive), empty passwords are refused, and alice's key and the CI runner's key still work",
             "PermitRootLogin no; PasswordAuthentication no; KbdInteractiveAuthentication no (UsePAM yes keeps PAM passwords alive otherwise); PermitEmptyPasswords no.", ssh_t1),
            ("t2", "Only strong ciphers, MACs and key exchange are offered; the legacy appliance is refused, the old CI runner and a modern laptop connect",
             "Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com,aes128-gcm@openssh.com,aes256-ctr,aes128-ctr; MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com,hmac-sha2-512,hmac-sha2-256; KexAlgorithms curve25519-sha256,ecdh-sha2-nistp256,diffie-hellman-group14-sha256.", ssh_t2),
            ("t3", "Only alice, deploy and backup log in (deploy and backup only from 10.9.0.0/24), backup is SFTP-only and chrooted, and the retry, timeout, forwarding and logging settings meet the policy",
             "AllowUsers alice deploy@10.9.0.* backup@10.9.0.*; Match User backup / ForceCommand internal-sftp / ChrootDirectory /srv/backup / AllowTcpForwarding no / PermitTTY no; MaxAuthTries 3; LoginGraceTime 30; X11Forwarding no; AllowTcpForwarding no; ClientAliveInterval 300; ClientAliveCountMax 2; LogLevel VERBOSE.", ssh_t3),
        ],
        constraints=[ssh_collateral],
        limits=["A model of sshd_config (first value wins, a matching Match block overrides the global value, User/Group/Address criteria), of user and address restrictions, of root and authentication-method rules including PAM keyboard-interactive, and of algorithm negotiation for three client profiles; it is not OpenSSH and does not open a socket.",
                "The accounts, keys and passwords are synthetic; the algorithm lists are the ones in the OpenSSH 8.9 manual pages, shortened to the names the lab uses.",
                "ChrootDirectory ownership rules (root-owned, not group-writable) and the real ForceCommand environment are not modelled."],
        commands={"sshd": (_sshd_cmd, "sshd -t [-f file] | sshd -T [-C user=U,addr=A]   test and print the effective configuration"),
                  "ssh-sim": (_ssh_sim, "ssh-sim <user> [--method key|password|kbd] [--from IP] [--sftp] [--command CMD] [--client PROFILE]"),
                  "ssh-audit": (_ssh_audit, "ssh-audit   review algorithms and show which client profiles can connect"),
                  "systemctl": (_systemctl_ssh, "systemctl reload|restart sshd   apply (checks the configuration first)")},
        toolbar=(("sshd -t", "sshd -t"), ("ssh-audit", "ssh-audit"), ("root key", "ssh-sim root --method key --from 10.9.0.5"), ("alice password", "ssh-sim alice --method kbd"), ("backup shell", "ssh-sim backup --command id --from 10.9.0.7")),
        open_file="sshd_config", grading="Graded by evaluating your sshd_config for every account, method, source address and client profile in POLICY.md.")


# ══ 28. iptables: default deny, IPv4 and IPv6 ════════════════════════════════════════════════════════════════════════════

FW4 = '''\
# /etc/iptables/rules.v4 - web01 (loaded at boot by netfilter-persistent)
*filter
:INPUT ACCEPT [0:0]
:FORWARD ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
-A INPUT -s 10.0.0.0/8 -j ACCEPT
-A INPUT -p tcp --dport 22 -j ACCEPT
-A INPUT -p tcp --dport 80 -j ACCEPT
-A INPUT -p tcp --dport 443 -j ACCEPT
-A INPUT -p tcp --dport 5432 -j ACCEPT
-A INPUT -p tcp --dport 9100 -j ACCEPT
-A INPUT -p tcp --dport 1024:65535 -j ACCEPT
COMMIT
'''
FW6 = '''\
# /etc/iptables/rules.v6
*filter
:INPUT ACCEPT [0:0]
:FORWARD ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
COMMIT
'''
FW_POLICY = '''\
# Firewall policy for web01 (a single host, not a router)

Services listening on this host and who may reach them:
  22/tcp    sshd          management network 10.0.0.0/8 only (IPv6: fd00::/8)
  80,443    nginx         everyone, IPv4 and IPv6
  5432/tcp  postgres      the app subnet 10.20.0.0/16 only
  9100/tcp  node_exporter the monitoring host 10.30.0.5 only
  6379/tcp  redis         this host only (loopback)
  ICMP echo (ping) is allowed from anywhere; ICMPv6 neighbour discovery and echo must keep working or IPv6 stops.

Rules of the ruleset:
  - INPUT policy DROP and FORWARD policy DROP in both rules.v4 and rules.v6; OUTPUT stays ACCEPT.
  - Accept ESTABLISHED,RELATED first, drop INVALID before anything accepts it, accept the loopback interface.
  - No broad allows (whole networks, port ranges): open exactly the services above.
  - Log what is dropped, rate limited: -m limit --limit 5/min -j LOG --log-prefix "fw-drop: " as the last INPUT rule.
Tools: `iptables-restore --test rules.v4` (syntax), `fw-matrix` (every probe against both files), `fw-test [-6] <tcp|udp|icmp|icmpv6> <src> [dport]
[--state S] [--iif lo] [--icmp-type NAME]`, `iptables -S [-6]`.
'''
FW_PROBES = [
    # id, description, family, proto, src, dport, state, icmp type, iif, expect
    ("established", "reply traffic of an outgoing connection", 4, "tcp", "203.0.113.9", 51234, "ESTABLISHED", None, "eth0", "ACCEPT"),
    ("invalid", "an INVALID packet to the HTTPS port", 4, "tcp", "203.0.113.9", 443, "INVALID", None, "eth0", "DROP"),
    ("loopback", "local traffic", 4, "tcp", "127.0.0.1", 6379, "NEW", None, "lo", "ACCEPT"),
    ("ssh-internet", "SSH from the internet", 4, "tcp", "203.0.113.9", 22, "NEW", None, "eth0", "DROP"),
    ("ssh-mgmt", "SSH from the management network", 4, "tcp", "10.1.2.3", 22, "NEW", None, "eth0", "ACCEPT"),
    ("http", "HTTP from the internet", 4, "tcp", "203.0.113.9", 80, "NEW", None, "eth0", "ACCEPT"),
    ("https", "HTTPS from the internet", 4, "tcp", "203.0.113.9", 443, "NEW", None, "eth0", "ACCEPT"),
    ("ping", "ping from the internet", 4, "icmp", "203.0.113.9", 0, "NEW", "echo-request", "eth0", "ACCEPT"),
    ("pg-app", "PostgreSQL from the app subnet", 4, "tcp", "10.20.1.5", 5432, "NEW", None, "eth0", "ACCEPT"),
    ("pg-internet", "PostgreSQL from the internet", 4, "tcp", "203.0.113.9", 5432, "NEW", None, "eth0", "DROP"),
    ("pg-mgmt", "PostgreSQL from a management address (not the app subnet)", 4, "tcp", "10.1.2.3", 5432, "NEW", None, "eth0", "DROP"),
    ("metrics-prom", "node_exporter from the monitoring host", 4, "tcp", "10.30.0.5", 9100, "NEW", None, "eth0", "ACCEPT"),
    ("metrics-other", "node_exporter from another address", 4, "tcp", "203.0.113.9", 9100, "NEW", None, "eth0", "DROP"),
    ("metrics-mgmt", "node_exporter from a management address", 4, "tcp", "10.1.2.3", 9100, "NEW", None, "eth0", "DROP"),
    ("redis-internet", "Redis from the internet", 4, "tcp", "203.0.113.9", 6379, "NEW", None, "eth0", "DROP"),
    ("redis-app", "Redis from the app subnet", 4, "tcp", "10.20.1.5", 6379, "NEW", None, "eth0", "DROP"),
    ("highport", "an unexpected high port", 4, "tcp", "203.0.113.9", 31337, "NEW", None, "eth0", "DROP"),
    ("v6-http", "HTTPS over IPv6", 6, "tcp", "2001:db8::50", 443, "NEW", None, "eth0", "ACCEPT"),
    ("v6-redis", "Redis over IPv6", 6, "tcp", "2001:db8::50", 6379, "NEW", None, "eth0", "DROP"),
    ("v6-ssh-internet", "SSH over IPv6 from the internet", 6, "tcp", "2001:db8::50", 22, "NEW", None, "eth0", "DROP"),
    ("v6-ssh-mgmt", "SSH over IPv6 from the management ULA", 6, "tcp", "fd00:10::5", 22, "NEW", None, "eth0", "ACCEPT"),
    ("v6-nd", "IPv6 neighbour discovery", 6, "icmpv6", "fe80::1", 0, "NEW", "neighbour-solicitation", "eth0", "ACCEPT"),
    ("v6-echo", "IPv6 ping", 6, "icmpv6", "2001:db8::50", 0, "NEW", "echo-request", "eth0", "ACCEPT"),
    ("v6-established", "IPv6 reply traffic", 6, "tcp", "2001:db8::50", 51234, "ESTABLISHED", None, "eth0", "ACCEPT"),
]
GROUPS = {"t1": ("established", "invalid", "loopback", "ssh-internet", "ssh-mgmt", "ping", "highport"),
          "t2": ("http", "https", "pg-app", "pg-internet", "pg-mgmt", "metrics-prom", "metrics-other", "metrics-mgmt", "redis-internet", "redis-app"),
          "t3": ("v6-http", "v6-redis", "v6-ssh-internet", "v6-ssh-mgmt", "v6-nd", "v6-echo", "v6-established")}


def _fw_sets(state):
    out = {}
    for fam, path in ((4, "rules.v4"), (6, "rules.v6")):
        try:
            out[fam] = H.parse_iptables(state["files"].get(path, ""), v6=fam == 6)
        except H.FwError as exc:
            return None, f"{path}: line {exc.line}: {exc}"
    return out, ""


def _probe(sets, p):
    pid, _d, fam, proto, src, dport, st, icmp, iif, _e = p
    icmp_n = None
    if icmp:
        icmp_n = (H.ICMP6_TYPES if proto == "icmpv6" else H.ICMP_TYPES)[icmp]
    return H.fw_probe(sets[fam], proto, src, dport, st, icmp_n, iif)


def _fw_group(state, group):
    sets, err = _fw_sets(state)
    if sets is None:
        return False, err
    for p in FW_PROBES:
        if p[0] not in GROUPS[group]:
            continue
        got, why = _probe(sets, p)
        if got != p[-1]:
            return False, f"{p[1]}: {got} (expected {p[-1]}) - {why}"
    return True, ""


def fw_t1(state):
    sets, err = _fw_sets(state)
    if sets is None:
        return False, err
    for fam in (4,):
        ch = sets[fam]["chains"]
        if ch["INPUT"]["policy"] != "DROP":
            return False, "rules.v4: the INPUT policy is ACCEPT: make it DROP (default deny)"
        if ch.get("FORWARD", {}).get("policy") != "DROP":
            return False, "rules.v4: this host is not a router: FORWARD policy DROP"
    return _fw_group(state, "t1")


def fw_t2(state):
    ok, why = fw_t1(state)
    if not ok:
        return False, "finish the default-deny baseline first: " + why
    return _fw_group(state, "t2")


def fw_t3(state):
    ok, why = fw_t2(state)
    if not ok:
        return False, "finish the IPv4 service rules first: " + why
    sets, err = _fw_sets(state)
    ch6 = sets[6]["chains"]
    if ch6["INPUT"]["policy"] != "DROP" or ch6.get("FORWARD", {}).get("policy") != "DROP":
        return False, "rules.v6 still accepts everything: INPUT and FORWARD policy DROP there too (IPv6 is a second front door)"
    ok, why = _fw_group(state, "t3")
    if not ok:
        return False, why
    for fam, name in ((4, "rules.v4"), (6, "rules.v6")):
        rules = sets[fam]["chains"]["INPUT"]["rules"]
        if not rules or rules[-1]["target"] != "LOG" or not rules[-1]["limit"]:
            return False, f"{name}: log the drops, rate limited, as the last INPUT rule: -A INPUT -m limit --limit 5/min -j LOG --log-prefix \"fw-drop: \""
    return True, ""


def fw_collateral(state):
    sets, err = _fw_sets(state)
    if sets is None:
        return False, err
    for fam, name in ((4, "rules.v4"), (6, "rules.v6")):
        if sets[fam]["chains"].get("OUTPUT", {}).get("policy") != "ACCEPT":
            return False, f"{name}: OUTPUT must stay ACCEPT (the host makes DNS, NTP and package-mirror requests)"
    return True, ""


def _fw_restore_test(state, args):
    args = list(args)
    if "<" in args and args.index("<") + 1 < len(args):
        path = args[args.index("<") + 1]
    else:
        path = next((a for a in args if not a.startswith("-")), "")
    path = path.rsplit("/", 1)[-1]
    if path not in ("rules.v4", "rules.v6") or path not in state["files"]:
        return 2, "usage: iptables-restore --test rules.v4   (ip6tables-restore --test rules.v6); `--test < rules.v4` works too"
    if "--test" not in args and "-t" not in args:
        return 0, f"{path}: loaded into the model (nothing is applied to a kernel; the file is what is graded)"
    try:
        H.parse_iptables(state["files"][path], v6=path.endswith("v6"))
    except H.FwError as exc:
        return 1, f"iptables-restore: line {exc.line} failed\n{exc}\nError occurred at line: {exc.line}"
    return 0, f"{path}: syntax ok"


def _fw_list_v6(state, args):
    return _fw_list(state, list(args) + ["-6"])


def _fw_list(state, args):
    path = "rules.v6" if "-6" in args else "rules.v4"
    try:
        rs = H.parse_iptables(state["files"][path])
    except H.FwError as exc:
        return 1, f"{path}: line {exc.line}: {exc}"
    rows = []
    for name, ch in rs["chains"].items():
        rows.append(f"-P {name} {ch['policy']}" if ch["policy"] else f"-N {name}")
    for name, ch in rs["chains"].items():
        for r in ch["rules"]:
            rows.append(r["text"])
    return 0, "\n".join(rows)


def _fw_test(state, args):
    v6 = "-6" in args
    pos = [a for a in args if a != "-6"]
    opts = {}
    flat = []
    i = 0
    while i < len(pos):
        if pos[i] in ("--state", "--iif", "--icmp-type") and i + 1 < len(pos):
            opts[pos[i]] = pos[i + 1]
            i += 2
        else:
            flat.append(pos[i])
            i += 1
    if len(flat) < 2:
        return 2, "usage: fw-test [-6] <tcp|udp|icmp|icmpv6> <src> [dport] [--state S] [--iif lo] [--icmp-type NAME]"
    proto, src = flat[0], flat[1]
    if proto not in ("tcp", "udp", "icmp", "icmpv6"):
        return 2, f"fw-test: unknown protocol {proto} (tcp, udp, icmp, icmpv6)"
    try:
        addr = ipaddress.ip_address(src)
    except ValueError:
        return 2, f"fw-test: {src} is not an IP address"
    if (addr.version == 6) != v6:
        return 2, f"fw-test: {src} is an IPv{addr.version} address: " + ("drop -6" if addr.version == 4 else "add -6")
    dport = int(flat[2]) if len(flat) > 2 and flat[2].isdigit() else 0
    path = "rules.v6" if v6 else "rules.v4"
    try:
        rs = H.parse_iptables(state["files"][path])
    except H.FwError as exc:
        return 1, f"{path}: line {exc.line}: {exc}"
    table = H.ICMP6_TYPES if proto == "icmpv6" else H.ICMP_TYPES
    icmp = table.get(opts.get("--icmp-type", "")) if proto.startswith("icmp") else None
    v, why = H.fw_probe(rs, proto, src, dport, opts.get("--state", "NEW"), icmp, opts.get("--iif", "eth0"))
    return 0, f"{v}  ({why})"


def _fw_matrix(state, args):
    sets, err = _fw_sets(state)
    if sets is None:
        return 1, err
    rows, bad = [], 0
    for p in FW_PROBES:
        got, why = _probe(sets, p)
        ok = got == p[-1]
        bad += not ok
        rows.append(f"{'ok  ' if ok else 'FAIL'}  {p[1]:<58} {got:<6} (want {p[-1]})" + ("" if ok else f"\n        {why}"))
    rows.append(f"\n{len(FW_PROBES) - bad}/{len(FW_PROBES)} probes as the policy requires")
    return (1 if bad else 0), "\n".join(rows)


def register_firewall():
    register_lab(
        "sec-firewall-default-deny-ipv6", tech="security", title="web01: a default-deny firewall that covers IPv4 and IPv6 and exposes exactly the services",
        ticket=("A scan from the internet reached SSH, PostgreSQL, Redis and node_exporter on web01: the ruleset accepts everything by policy, trusts all of 10.0.0.0/8 and a whole high-port range, "
                "and rules.v6 does not exist in practice. Write the persistent rulesets to POLICY.md: default deny, stateful basics, exact service exposure and IPv6 parity, "
                "without breaking replies, ping or IPv6 neighbour discovery."),
        files={"rules.v4": FW4, "rules.v6": FW6, "POLICY.md": FW_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "INPUT and FORWARD default to DROP; established replies, loopback and ping work; INVALID packets and SSH from the internet are dropped; SSH from 10.0.0.0/8 works",
             ":INPUT DROP / :FORWARD DROP; -A INPUT -m conntrack --ctstate INVALID -j DROP; -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT; -A INPUT -i lo -j ACCEPT; -A INPUT -p icmp --icmp-type echo-request -j ACCEPT; -A INPUT -s 10.0.0.0/8 -p tcp --dport 22 -j ACCEPT", fw_t1),
            ("t2", "80 and 443 are open to everyone, PostgreSQL only to 10.20.0.0/16, node_exporter only to 10.30.0.5, Redis to nobody, and no broad allow remains",
             "-A INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT; -A INPUT -s 10.20.0.0/16 -p tcp --dport 5432 -j ACCEPT; -A INPUT -s 10.30.0.5 -p tcp --dport 9100 -j ACCEPT; delete the 10.0.0.0/8 and 1024:65535 accept rules.", fw_t2),
            ("t3", "rules.v6 mirrors the policy (DROP defaults, web open, SSH only from fd00::/8, neighbour discovery and echo accepted) and both files log drops with a rate limit",
             "ip6tables: -A INPUT -p ipv6-icmp -j ACCEPT (neighbour discovery needs it), -A INPUT -s fd00::/8 -p tcp --dport 22 -j ACCEPT; last rule -A INPUT -m limit --limit 5/min -j LOG --log-prefix \"fw-drop: \"", fw_t3),
        ],
        constraints=[fw_collateral],
        limits=["An iptables-restore evaluator for the filter table: -p, -s, -d, -i, --dport/--dports/multiport, conntrack/state, --icmp-type, -m limit, user chains with RETURN and the LOG, ACCEPT, DROP, REJECT targets; first matching rule decides, then the chain policy.",
                "The files are graded as persisted (what netfilter-persistent loads at boot); nothing is loaded into a kernel, there is no conntrack table and rate limits are not played out over time."],
        commands={"iptables-restore": (_fw_restore_test, "iptables-restore --test rules.v4   check the syntax"), "ip6tables-restore": (_fw_restore_test, "ip6tables-restore --test rules.v6"),
                  "iptables": (_fw_list, "iptables -S [-6]   list the persisted rules"), "ip6tables": (_fw_list_v6, "ip6tables -S   list the persisted IPv6 rules"), "fw-test": (_fw_test, "fw-test [-6] <proto> <src> [dport] [--state S] [--iif IF] [--icmp-type NAME]"),
                  "fw-matrix": (_fw_matrix, "fw-matrix   run every probe of the policy against both files")},
        toolbar=(("fw-matrix", "fw-matrix"), ("test rules.v4", "iptables-restore --test rules.v4"), ("test rules.v6", "ip6tables-restore --test rules.v6"), ("redis from internet", "fw-test tcp 203.0.113.9 6379")),
        open_file="rules.v4", grading="Graded by evaluating 24 probe packets (IPv4 and IPv6, states, ICMP types, interfaces) against your two rule files, and by checking the defaults and logging.")


# ══ 29. auditd ═══════════════════════════════════════════════════════════════════════════════════════════════════════════

AUD_RULES = '''\
## /etc/audit/audit.rules - db01
-D
-b 320
-a never,exit -F arch=b64 -S execve
-w /etc/passwd -p r -k identity
-w /etc/shadow -p r
-a always,exit -F arch=b64 -S mount -k mounts
-e 1
'''
AUD_CONF = '''\
# /etc/audit/auditd.conf (excerpt)
log_file = /var/log/audit/audit.log
log_group = root
max_log_file = 8
num_logs = 5
max_log_file_action = ROTATE
space_left = 75
space_left_action = SYSLOG
admin_space_left = 50
admin_space_left_action = SUSPEND
disk_full_action = SUSPEND
disk_error_action = SUSPEND
'''
AUD_POLICY = '''\
# Audit policy for db01 (what must be recorded, and how the record is protected)

Each event below must be recorded under its key so `ausearch -k <key>` finds it:
  identity     writes to /etc/passwd, /etc/shadow, /etc/group, /etc/gshadow
  sudoers      writes to /etc/sudoers and anything in /etc/sudoers.d/
  sshd         writes to /etc/ssh/sshd_config
  audit-log    writes to /var/log/audit/ (someone cleaning their tracks)
  audit-tools  execution of /sbin/auditctl
  exec         every program started by a logged-in person (auid >= 1000, auid != 4294967295), 64-bit AND 32-bit binaries
  modules      kernel module load and unload (init_module, finit_module, delete_module)
  time-change  changes to the system clock (adjtimex, settimeofday, clock_settime)
  mounts       mount operations by people (auid >= 1000)
  perm_mod     permission and ownership changes by people (chmod/chown families, setxattr)
  delete       file deletion and rename by people (unlink, unlinkat, rename, renameat)
Background noise of system services (auid unset = 4294967295) must NOT be recorded for execve.

Protection of the record: the rules end with -e 2 (immutable until reboot), the buffer is at least 8192, the failure mode is 1 (printk), and the audit configuration
keeps logs and stops the machine rather than lose evidence: max_log_file_action = keep_logs, space_left_action = email, admin_space_left_action = halt,
disk_full_action = halt, disk_error_action = halt.
Tools: `augenrules --check` (syntax), `auditctl -l` (rules), `audit-sim <event>|all` (replay an event), `ausearch -k <key>` (what was recorded).
'''
AUD_EVENTS = [
    ("shadow-edit", "root edits /etc/shadow", {"path": "/etc/shadow", "access": "w"}, "identity"),
    ("passwd-useradd", "useradd writes /etc/passwd", {"path": "/etc/passwd", "access": "w"}, "identity"),
    ("group-edit", "groupadd writes /etc/group", {"path": "/etc/group", "access": "w"}, "identity"),
    ("gshadow-edit", "gpasswd writes /etc/gshadow", {"path": "/etc/gshadow", "access": "w"}, "identity"),
    ("sudoers-edit", "visudo writes /etc/sudoers", {"path": "/etc/sudoers", "access": "w"}, "sudoers"),
    ("sudoers-d", "a new file in /etc/sudoers.d/", {"path": "/etc/sudoers.d/90-backdoor", "access": "w"}, "sudoers"),
    ("sshd-config", "sshd_config is changed", {"path": "/etc/ssh/sshd_config", "access": "w"}, "sshd"),
    ("audit-log-wipe", "audit.log is truncated", {"path": "/var/log/audit/audit.log", "access": "w"}, "audit-log"),
    ("auditctl-run", "auditctl is run to change the rules", {"path": "/sbin/auditctl", "access": "x"}, "audit-tools"),
    ("exec-nc", "alice runs /usr/bin/nc (64-bit)", {"syscall": "execve", "arch": "b64", "auid": 1001, "uid": 1001, "exe": "/usr/bin/nc"}, "exec"),
    ("exec-32bit", "alice runs a 32-bit binary", {"syscall": "execve", "arch": "b32", "auid": 1001, "uid": 1001, "exe": "/opt/legacy/tool32"}, "exec"),
    ("exec-sudo-root", "alice runs a command through sudo (uid 0, auid 1001)", {"syscall": "execve", "arch": "b64", "auid": 1001, "uid": 0, "exe": "/usr/bin/cat"}, "exec"),
    ("exec-service-noise", "systemd-journald starts a helper (no login session)", {"syscall": "execve", "arch": "b64", "auid": 4294967295, "uid": 0, "exe": "/usr/lib/systemd/systemd-journald"}, None),
    ("module-load", "insmod loads a kernel module", {"syscall": "finit_module", "arch": "b64", "auid": 1001, "uid": 0, "exe": "/usr/sbin/insmod"}, "modules"),
    ("module-unload", "rmmod unloads a kernel module", {"syscall": "delete_module", "arch": "b64", "auid": 1001, "uid": 0, "exe": "/usr/sbin/rmmod"}, "modules"),
    ("clock-set", "the system clock is set", {"syscall": "settimeofday", "arch": "b64", "auid": 1001, "uid": 0, "exe": "/usr/bin/date"}, "time-change"),
    ("mount-usb", "alice mounts a USB disk", {"syscall": "mount", "arch": "b64", "auid": 1001, "uid": 0, "exe": "/usr/bin/mount"}, "mounts"),
    ("chmod-etc", "alice changes a file's permissions", {"syscall": "fchmodat", "arch": "b64", "auid": 1001, "uid": 1001, "exe": "/usr/bin/chmod"}, "perm_mod"),
    ("file-delete", "alice deletes a file", {"syscall": "unlinkat", "arch": "b64", "auid": 1001, "uid": 1001, "exe": "/usr/bin/rm"}, "delete"),
]
AUD_GROUPS = {"t1": [e for e in AUD_EVENTS if "path" in e[2]], "t2": [e for e in AUD_EVENTS if "syscall" in e[2]]}


def _aud_rules(state):
    try:
        return H.parse_audit_rules(state["files"].get("audit.rules", "")), ""
    except H.AuditError as exc:
        return None, f"audit.rules line {exc.line}: {exc}"


def _aud_check(state, events):
    rules, err = _aud_rules(state)
    if rules is None:
        return False, err
    ev_rules = [dict(r) for r in rules]
    for name, desc, ev, key in events:
        keys = H.audit_logged(_apply_arch_default(ev_rules), ev)
        if key is None:
            if keys:
                return False, f"{desc} is recorded (key {keys[0]}) but service noise must not be"
        elif key not in keys:
            return False, f"{desc} is not recorded under the key `{key}`" + (f" (recorded as {', '.join(keys)})" if keys else " (no rule matches)")
    return True, ""


def _apply_arch_default(rules):
    """A syscall rule without -F arch= applies to the native (64-bit) ABI only."""
    out = []
    for r in rules:
        if r["kind"] == "a" and r["syscalls"] and not any(f[0] == "arch" for f in r["fields"]):
            r = {**r, "fields": [("arch", "=", "b64")] + list(r["fields"])}
        out.append(r)
    return out


def aud_t1(state):
    return _aud_check(state, AUD_GROUPS["t1"])


def aud_t2(state):
    ok, why = aud_t1(state)
    if not ok:
        return False, "finish the file watches first: " + why
    return _aud_check(state, AUD_GROUPS["t2"])


def aud_t3(state):
    ok, why = aud_t2(state)
    if not ok:
        return False, "finish the syscall rules first: " + why
    rules, err = _aud_rules(state)
    ctl = [r for r in rules if r["kind"] == "ctl"]
    if not ctl or ctl[0]["opt"] != "-D":
        return False, "the first line must be -D (start from an empty rule set)"
    if rules[-1] != ctl[-1] or not (rules[-1]["opt"] == "-e" and rules[-1]["val"] == "2"):
        return False, "the last line must be -e 2: the rules become immutable until reboot (rules after it are ignored)"
    b = next((int(r["val"]) for r in ctl if r["opt"] == "-b"), 0)
    if b < 8192:
        return False, f"-b {b}: the backlog buffer is too small, events are lost under load: use at least -b 8192"
    f = next((r["val"] for r in ctl if r["opt"] == "-f"), None)
    if f != "1":
        return False, "add -f 1: on failure the audit system logs to the kernel log (-f 0 is silent, -f 2 panics)"
    conf = H.parse_auditd_conf(state["files"].get("auditd.conf", ""))
    for key, want in (("max_log_file_action", "keep_logs"), ("space_left_action", "email"), ("admin_space_left_action", "halt"), ("disk_full_action", "halt"), ("disk_error_action", "halt")):
        if conf.get(key) != want:
            return False, f"auditd.conf: {key} = {conf.get(key, '(unset)')}, the policy needs {want}"
    return True, ""


def aud_collateral(state):
    rules, err = _aud_rules(state)
    if rules is None:
        return False, err
    never = [r for r in rules if r["kind"] == "a" and r["action"] == "never" and not r["fields"] and r["syscalls"]]
    if never:
        return False, "a `never` rule without conditions suppresses a whole syscall for everyone"
    if not any(r["kind"] == "w" for r in rules):
        return False, "the file watches were removed"
    return True, ""


def _aud_augenrules(state, args):
    rules, err = _aud_rules(state)
    if rules is None:
        n = int(re.search(r"line (\d+)", err).group(1))
        return 1, f"/usr/sbin/augenrules: There was an error in line {n} of /etc/audit/audit.rules\n{err}"
    return 0, f"No change\n{len(rules)} rules parsed"


def _aud_list(state, args):
    rules, err = _aud_rules(state)
    if rules is None:
        return 1, err
    out = []
    for r in rules:
        if r["kind"] == "w":
            out.append(f"-w {r['path']} -p {r['perm']}" + (f" -k {r['key']}" if r["key"] else ""))
        elif r["kind"] == "a":
            out.append(f"-a {r['action']},{r['list']}" + "".join(f" -F {a}{b}{c}" for a, b, c in r["fields"]) + (" -S " + ",".join(r["syscalls"]) if r["syscalls"] else "") + (f" -k {r['key']}" if r["key"] else ""))
        else:
            out.append(f"{r['opt']} {r['val']}" if r["val"] else r["opt"])
    return 0, "\n".join(out)


def _aud_sim(state, args):
    rules, err = _aud_rules(state)
    if rules is None:
        return 1, err
    names = [e[0] for e in AUD_EVENTS]
    pick = AUD_EVENTS if not args or args[0] == "all" else [e for e in AUD_EVENTS if e[0] == args[0]]
    if not pick:
        return 2, "unknown event; choose one of: all, " + ", ".join(names)
    mem = state.setdefault("world", {}).setdefault("audit_events", [])
    out = []
    for name, desc, ev, _k in pick:
        keys = H.audit_logged(_apply_arch_default(rules), ev)
        out.append(f"{name:<20} {desc:<56} -> " + (f"recorded (key {', '.join(keys)})" if keys else "not recorded"))
        for k in keys:
            mem.append({"event": name, "key": k, "desc": desc})
    return 0, "\n".join(out)


def _aud_ausearch(state, args):
    key = args[args.index("-k") + 1] if "-k" in args and args.index("-k") + 1 < len(args) else None
    mem = state.get("world", {}).get("audit_events", [])
    rows = [m for m in mem if key is None or m["key"] == key]
    if not rows:
        return 1, "<no matches>  (replay an event with audit-sim first)"
    return 0, "\n".join(f"type=SYSCALL msg=audit(…): key=\"{m['key']}\"  # {m['desc']}" for m in rows)


def register_audit():
    register_lab(
        "sec-auditd-tamper-evidence", tech="security", title="db01: audit rules that record what matters and protect the record",
        ticket=("After an incident nobody could say who edited sudoers or loaded a kernel module: db01 audits reads of /etc/passwd instead of writes, nothing for /etc/shadow writes, "
                "a blanket rule discards every execve, nothing covers kernel modules, time or deletions, 32-bit binaries are invisible and the rules can be changed at runtime. "
                "Write audit.rules and auditd.conf to POLICY.md so each event is recorded under its key and the record is tamper-evident."),
        files={"audit.rules": AUD_RULES, "auditd.conf": AUD_CONF, "POLICY.md": AUD_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "Writes to the identity files, sudoers and sudoers.d, sshd_config, the audit log and execution of auditctl are recorded under identity, sudoers, sshd, audit-log and audit-tools",
             "-w /etc/passwd -p wa -k identity (also shadow, group, gshadow); -w /etc/sudoers -p wa -k sudoers; -w /etc/sudoers.d/ -p wa -k sudoers; -w /etc/ssh/sshd_config -p wa -k sshd; -w /var/log/audit/ -p wa -k audit-log; -w /sbin/auditctl -p x -k audit-tools", aud_t1),
            ("t2", "People's execve (64- and 32-bit), module loading, clock changes, mounts, permission changes and deletions are recorded under their keys while service noise is not",
             "-a always,exit -F arch=b64 -S execve -F auid>=1000 -F auid!=4294967295 -k exec (repeat with arch=b32); -S init_module,finit_module,delete_module -k modules; -S adjtimex,settimeofday,clock_settime -k time-change; -S mount -F auid>=1000 -k mounts; -S chmod,fchmodat,chown,setxattr ... -k perm_mod; -S unlink,unlinkat,rename,renameat ... -k delete. Remove the unconditional never rule.", aud_t2),
            ("t3", "The rules start with -D and end with -e 2, use -b 8192 or more and -f 1, and auditd.conf keeps logs and halts rather than lose evidence",
             "-D first; -b 8192; -f 1; -e 2 as the very last line. auditd.conf: max_log_file_action = keep_logs, space_left_action = email, admin_space_left_action = halt, disk_full_action = halt, disk_error_action = halt.", aud_t3),
        ],
        constraints=[aud_collateral],
        limits=["An audit.rules evaluator (file watches with permissions and keys, exit rules with -F field comparisons, never/always, first matching never rule suppresses, rules after -e 2 ignored, a rule with syscalls and no arch applies to 64-bit only) and a replay of 18 events; it is not the kernel audit subsystem.",
                "auditd.conf is checked for the five retention and failure actions only; log rotation, remote forwarding and log permissions are not modelled."],
        commands={"augenrules": (_aud_augenrules, "augenrules --check   parse audit.rules"), "auditctl": (_aud_list, "auditctl -l   list the rules"),
                  "audit-sim": (_aud_sim, "audit-sim <event>|all   replay an event against your rules"), "ausearch": (_aud_ausearch, "ausearch -k <key>   events recorded by audit-sim")},
        toolbar=(("augenrules --check", "augenrules --check"), ("auditctl -l", "auditctl -l"), ("audit-sim all", "audit-sim all"), ("ausearch exec", "ausearch -k exec")),
        open_file="audit.rules", grading="Graded by replaying 18 events (file writes, syscalls by people and by services, 64- and 32-bit) against your rules and by checking the control lines and auditd.conf.")


# ══ 30. sudoers ══════════════════════════════════════════════════════════════════════════════════════════════════════════

SUDO_MAIN = '''\
Defaults    env_reset
Defaults    env_keep += "LD_PRELOAD HOME"
Defaults    !use_pty

root    ALL=(ALL:ALL) ALL
%wheel  ALL=(ALL) NOPASSWD: ALL

@includedir /etc/sudoers.d
'''
SUDO_OPS = '''\
# the ops team: manage nginx and the app
%ops    ALL=(root) NOPASSWD: /usr/bin/vim /etc/nginx/*, /usr/bin/systemctl *, /bin/chown * /srv/app
'''
SUDO_DEPLOY = '''\
# CI deploy user
deploy  ALL=(appsvc) NOPASSWD: /srv/deploy/*.sh
'''
SUDO_POLICY = '''\
# sudo policy for web01

People: alice (administrator, group wheel), opsbob (ops team, group ops), deploy (CI service account), carol (contractor, no sudo at all).

1. Administrators (wheel) may run anything as root, but must type their password. No NOPASSWD: ALL.
2. The ops team may, WITHOUT a password and as root, only:
     systemctl restart|reload|status nginx        systemctl restart|status app
     sudoedit /etc/nginx/nginx.conf               chown -R appsvc:appsvc /srv/app
   Nothing else. In particular no editor with a shell escape (vim), no systemctl with a wildcard (it can start any unit or edit unit files), no chown with a wildcard
   (--reference= reads another file's owner).
3. deploy runs only /srv/deploy/release.sh and /srv/deploy/rollback.sh, as appsvc (not root), without a password.
4. Defaults: env_reset stays, LD_PRELOAD is not kept (remove it from env_keep), use_pty, secure_path set, logfile="/var/log/sudo.log", timestamp_timeout of 5 minutes or less.
5. `visudo -c` must parse everything.
Tools: `visudo -c`, `sudo-sim <user> <command...>` (decision, runas, whether a password is asked, and shell-escape warnings), `sudo-l <user>`.
'''
SUDO_FILES = ("sudoers", "sudoers.d/ops", "sudoers.d/deploy")
SUDO_PROBES = [
    # user, argv, expect allowed, expect passwd (None = n/a)
    ("alice", ["/usr/bin/id"], True, True), ("alice", ["/bin/bash"], True, True),
    ("carol", ["/usr/bin/id"], False, None), ("carol", ["/bin/bash"], False, None),
    ("opsbob", ["/bin/bash"], False, None), ("opsbob", ["/usr/bin/vim", "/etc/nginx/nginx.conf"], False, None),
    ("opsbob", ["/usr/bin/systemctl", "restart", "nginx"], True, False), ("opsbob", ["/usr/bin/systemctl", "reload", "nginx"], True, False),
    ("opsbob", ["/usr/bin/systemctl", "status", "nginx"], True, False), ("opsbob", ["/usr/bin/systemctl", "restart", "app"], True, False), ("opsbob", ["/usr/bin/systemctl", "status", "app"], True, False),
    ("opsbob", ["sudoedit", "/etc/nginx/nginx.conf"], True, False), ("opsbob", ["/bin/chown", "-R", "appsvc:appsvc", "/srv/app"], True, False),
    ("opsbob", ["/usr/bin/systemctl", "restart", "ssh"], False, None), ("opsbob", ["/usr/bin/systemctl", "edit", "nginx"], False, None),
    ("opsbob", ["/usr/bin/systemctl", "start", "evil.service"], False, None), ("opsbob", ["/bin/chown", "--reference=/etc/shadow", "/srv/app"], False, None),
    ("opsbob", ["/usr/bin/systemctl", "restart", "nginx", "--now"], False, None),
    ("deploy", ["/srv/deploy/release.sh"], True, False), ("deploy", ["/srv/deploy/rollback.sh"], True, False),
    ("deploy", ["/srv/deploy/evil.sh"], False, None), ("deploy", ["/bin/bash"], False, None),
]
SUDO_TASK = {"t1": ("alice", "carol"), "t2": ("opsbob",), "t3": ("deploy",)}


def _sudo_files(state):
    return {p: state["files"].get(p, "") for p in SUDO_FILES if p in state["files"]}


def _sudo_parsed(state):
    try:
        return H.parse_sudoers(_sudo_files(state)), ""
    except H.SudoersError as exc:
        return None, f"visudo: {exc.file}:{exc.line}: {exc}"


def _sudo_probes(state, users):
    parsed, err = _sudo_parsed(state)
    if parsed is None:
        return False, err
    for user, argv, want_allowed, want_pw in SUDO_PROBES:
        if user not in users:
            continue
        d = H.sudo_decision(parsed, user, argv)
        cmd = " ".join(argv)
        if d["allowed"] != want_allowed:
            return False, f"{user} {'cannot run' if want_allowed else 'can run'} `{cmd}`" + (f" (rule {d['rule']})" if d["allowed"] else "")
        if d["allowed"] and want_pw is not None and d["passwd"] != want_pw:
            return False, f"{user}: `{cmd}` {'asks for' if d['passwd'] else 'does not ask for'} a password, the policy says it should{'' if want_pw else ' not'}"
        if d["allowed"] and d.get("escape") and user != "alice":
            return False, f"{user}: `{cmd}` is allowed but {d['escape']}"
        if d["allowed"] and user == "deploy" and d["runas"] != "appsvc":
            return False, "deploy must run its scripts as appsvc, not root"
    return True, ""


def sudo_t1(state):
    parsed, err = _sudo_parsed(state)
    if parsed is None:
        return False, err
    for r in parsed["rules"]:
        if r["who"] in ("%wheel", "wheel") and any(s["cmd"] == "ALL" and not s["passwd"] for s in r["specs"]):
            return False, f"{r['file']}:{r['line']}: wheel has NOPASSWD: ALL: administrators must type their password"
    return _sudo_probes(state, SUDO_TASK["t1"])


def sudo_t2(state):
    ok, why = sudo_t1(state)
    if not ok:
        return False, "finish the administrator rules first: " + why
    return _sudo_probes(state, SUDO_TASK["t2"])


def sudo_t3(state):
    ok, why = sudo_t2(state)
    if not ok:
        return False, "finish the ops rules first: " + why
    ok, why = _sudo_probes(state, SUDO_TASK["t3"])
    if not ok:
        return False, why
    parsed, _e = _sudo_parsed(state)
    flat = [item for _scope, item in parsed["defaults"]]
    keep = " ".join(i for i in flat if i.startswith("env_keep"))
    if "LD_PRELOAD" in keep:
        return False, "Defaults env_keep still keeps LD_PRELOAD: a caller could inject a library into root's command"
    if "env_reset" not in flat or "!env_reset" in flat:
        return False, "env_reset must be on"
    if "use_pty" not in flat or "!use_pty" in flat:
        return False, "Defaults use_pty (a command run through sudo gets its own pseudo-terminal, which blocks terminal injection)"
    if not any(i.startswith("secure_path") for i in flat):
        return False, "Defaults secure_path=... so a caller's PATH is never used"
    if not any(i.startswith("logfile") and "/var/log/sudo.log" in i for i in flat):
        return False, 'Defaults logfile="/var/log/sudo.log"'
    tt = next((i for i in flat if i.startswith("timestamp_timeout")), None)
    if tt is None or int(re.search(r"=\s*(-?\d+)", tt).group(1)) > 5 or int(re.search(r"=\s*(-?\d+)", tt).group(1)) < 0:
        return False, "Defaults timestamp_timeout=5 (or less, not negative): cached credentials must expire"
    return True, ""


def sudo_collateral(state):
    parsed, err = _sudo_parsed(state)
    if parsed is None:
        return False, err
    d = H.sudo_decision(parsed, "alice", ["/usr/bin/id"])
    if not d["allowed"]:
        return False, "administrators lost sudo: alice must still run commands as root (with a password)"
    if not any(r["who"] == "root" for r in parsed["rules"]):
        return False, "keep the root rule"
    return True, ""


def _visudo(state, args):
    try:
        parsed = H.parse_sudoers(_sudo_files(state))
    except H.SudoersError as exc:
        return 1, f"visudo: {exc.file}:{exc.line}:1: {exc}\n>>> {exc.file}: syntax error near line {exc.line} <<<\nparse error in {exc.file} near line {exc.line}"
    return 0, "\n".join(f"{p}: parsed OK" for p in SUDO_FILES if p in state["files"]) + f"\n{len(parsed['rules'])} rules"


def _sudo_sim(state, args):
    if len(args) < 2:
        return 2, "usage: sudo-sim <user> <command> [args...]"
    parsed, err = _sudo_parsed(state)
    if parsed is None:
        return 1, err
    user, argv = args[0], args[1:]
    d = H.sudo_decision(parsed, user, argv)
    if not d["allowed"]:
        return 1, f"Sorry, user {user} is not allowed to execute '{' '.join(argv)}' as root on web01."
    rows = [f"{user} may run it as {d['runas']} ({d['rule']}; {'asks for a password' if d['passwd'] else 'NOPASSWD'})"]
    if d.get("escape"):
        rows.append("WARNING: " + d["escape"])
    return 0, "\n".join(rows)


def _sudo_l(state, args):
    parsed, err = _sudo_parsed(state)
    if parsed is None:
        return 1, err
    user = args[0] if args else "alice"
    groups = H.SUDO_USERS.get(user, [user])
    rows = [f"User {user} may run the following commands on web01:"]
    for r in parsed["rules"]:
        if H._who_matches(r["who"], user, groups, parsed["aliases"]):
            for s in r["specs"]:
                rows.append(f"    ({r['runas']}) {'' if s['passwd'] else 'NOPASSWD: '}{'NOEXEC: ' if s['noexec'] else ''}{s['cmd']}    [{r['file']}:{r['line']}]")
    return 0, "\n".join(rows) if len(rows) > 1 else f"User {user} is not allowed to run sudo on web01."


def _sudo_cmd(state, args):
    if "-l" in args and ("-U" in args or "--other-user" in args):
        flag = "-U" if "-U" in args else "--other-user"
        i = args.index(flag) + 1
        return _sudo_l(state, [args[i]] if i < len(args) else [])
    if "-l" in args:
        return _sudo_l(state, [])
    return 2, "sudo: this lab models `sudo -l -U <user>`; to try a command use `sudo-sim <user> <command...>`"


def register_sudo():
    register_lab(
        "sec-sudoers-least-privilege", tech="security", title="web01: sudoers that gives each team what it needs and no root shell",
        ticket=("A contractor's laptop was used to read /etc/shadow through sudo: the wheel group has NOPASSWD: ALL, the ops team's `vim /etc/nginx/*` is a root shell (:!sh), "
                "`systemctl *` can start any unit, `chown * /srv/app` accepts --reference=, the deploy user can run any .sh file, and LD_PRELOAD survives into root's environment. "
                "Rewrite the sudoers files to POLICY.md: keep what each team legitimately does, remove everything else."),
        files={"sudoers": SUDO_MAIN, "sudoers.d/ops": SUDO_OPS, "sudoers.d/deploy": SUDO_DEPLOY, "POLICY.md": SUDO_POLICY}, readonly=("POLICY.md",),
        tasks=[
            ("t1", "wheel members run commands as root only with their password, and a contractor with no rule has no sudo",
             "%wheel ALL=(ALL) ALL   (no NOPASSWD:); carol must not match any rule.", sudo_t1),
            ("t2", "ops can restart, reload and check nginx, restart and check app, sudoedit nginx.conf and chown /srv/app without a password, and can do nothing else (no vim, no systemctl wildcard, no chown --reference)",
             "%ops ALL=(root) NOPASSWD: /usr/bin/systemctl restart nginx, /usr/bin/systemctl reload nginx, /usr/bin/systemctl status nginx, ..., sudoedit /etc/nginx/nginx.conf, /bin/chown -R appsvc\\:appsvc /srv/app  (a colon in an argument is written \\:).", sudo_t2),
            ("t3", "deploy runs only release.sh and rollback.sh as appsvc, and Defaults are hardened (no LD_PRELOAD, use_pty, secure_path, logfile, timestamp_timeout <= 5)",
             "deploy ALL=(appsvc) NOPASSWD: /srv/deploy/release.sh, /srv/deploy/rollback.sh; Defaults env_keep += \"HOME\"; Defaults use_pty; Defaults secure_path=\"...\"; Defaults logfile=\"/var/log/sudo.log\"; Defaults timestamp_timeout=5", sudo_t3),
        ],
        constraints=[sudo_collateral],
        limits=["A sudoers evaluator: User/Cmnd aliases, Defaults, runas, PASSWD/NOPASSWD/NOEXEC tags, command matching with exact arguments and wildcards (a * also matches spaces and options), negation, and the last-matching-rule-wins order across /etc/sudoers and /etc/sudoers.d/. Shell-escape warnings use a fixed list of programs known to run others (GTFOBins style).",
                "visudo's syntax checking is approximated (one syntax error message); host and Runas aliases are accepted but not evaluated."],
        commands={"visudo": (_visudo, "visudo -c   check every sudoers file"), "sudo-sim": (_sudo_sim, "sudo-sim <user> <command...>   decision, runas, password and escape warnings"),
                  "sudo-l": (_sudo_l, "sudo-l <user>   what the rules allow (sudo -l)"), "sudo": (_sudo_cmd, "sudo -l -U <user>   list a user's rules")},
        toolbar=(("visudo -c", "visudo -c"), ("sudo-l opsbob", "sudo-l opsbob"), ("ops vim", "sudo-sim opsbob /usr/bin/vim /etc/nginx/nginx.conf"), ("ops restart nginx", "sudo-sim opsbob /usr/bin/systemctl restart nginx"), ("carol id", "sudo-sim carol /usr/bin/id")),
        open_file="sudoers.d/ops", grading="Graded by evaluating 23 command lines for four people (decision, runas, password, shell-escape and wildcard risk) and by checking Defaults.")


register_ssh()
register_firewall()
register_audit()
register_sudo()
