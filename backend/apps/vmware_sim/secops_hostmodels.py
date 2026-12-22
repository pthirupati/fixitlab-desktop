"""Pure models behind the host-hardening labs: an sshd_config evaluator with an algorithm negotiation model, an iptables-restore
ruleset evaluator, an audit.rules / auditd.conf evaluator and a sudoers evaluator. No I/O, no network; deterministic.

Each follows the grammar and the precedence rules of the real tool for the documented subset (sshd: first value wins, a matching
`Match` block overrides the global value; iptables: first matching rule in a chain decides, user chains with RETURN; auditd: first
matching `exit` rule decides and `-e 2` makes the rules immutable; sudo: the LAST matching rule wins, command arguments must match
exactly unless wildcards are used) and reports errors in the tool's own wording."""

from __future__ import annotations

import fnmatch
import ipaddress
import re
import shlex

# ══ sshd_config ══════════════════════════════════════════════════════════════════════════════════════════════════════════

SSHD_KEYWORDS = {k.lower(): k for k in (
    "Port", "ListenAddress", "HostKey", "PermitRootLogin", "PasswordAuthentication", "PubkeyAuthentication", "PermitEmptyPasswords", "KbdInteractiveAuthentication",
    "ChallengeResponseAuthentication", "UsePAM", "AuthenticationMethods", "AllowUsers", "DenyUsers", "AllowGroups", "DenyGroups", "MaxAuthTries", "LoginGraceTime",
    "X11Forwarding", "AllowTcpForwarding", "AllowAgentForwarding", "PermitTunnel", "GatewayPorts", "Ciphers", "MACs", "KexAlgorithms", "HostKeyAlgorithms", "LogLevel",
    "SyslogFacility", "ClientAliveInterval", "ClientAliveCountMax", "MaxSessions", "MaxStartups", "Banner", "PrintMotd", "Subsystem", "ForceCommand", "ChrootDirectory",
    "PermitUserEnvironment", "StrictModes", "HostbasedAuthentication", "IgnoreRhosts", "TCPKeepAlive", "Compression", "UseDNS", "PermitUserRC", "AcceptEnv", "AuthorizedKeysFile",
    "Protocol", "PrintLastLog", "PermitTTY")}
MATCH_ALLOWED = {"permitrootlogin", "passwordauthentication", "pubkeyauthentication", "kbdinteractiveauthentication", "challengeresponseauthentication", "allowtcpforwarding",
                 "allowagentforwarding", "x11forwarding", "forcecommand", "chrootdirectory", "authenticationmethods", "maxauthtries", "permitemptypasswords", "permittty",
                 "banner", "permittunnel", "gatewayports", "maxsessions", "clientaliveinterval", "clientalivecountmax", "allowusers", "allowgroups", "denyusers", "denygroups"}
SSH_DEFAULTS = {
    "permitrootlogin": "prohibit-password", "passwordauthentication": "yes", "pubkeyauthentication": "yes", "permitemptypasswords": "no", "kbdinteractiveauthentication": "yes",
    "usepam": "no", "maxauthtries": "6", "logingracetime": "120", "x11forwarding": "no", "allowtcpforwarding": "yes", "allowagentforwarding": "yes", "permittunnel": "no",
    "loglevel": "INFO", "clientaliveinterval": "0", "clientalivecountmax": "3", "permituserenvironment": "no", "gatewayports": "no", "strictmodes": "yes", "port": "22",
    "ciphers": "chacha20-poly1305@openssh.com,aes128-ctr,aes192-ctr,aes256-ctr,aes128-gcm@openssh.com,aes256-gcm@openssh.com",
    "macs": "umac-64-etm@openssh.com,umac-128-etm@openssh.com,hmac-sha2-256-etm@openssh.com,hmac-sha2-512-etm@openssh.com,hmac-sha1-etm@openssh.com,umac-64@openssh.com,umac-128@openssh.com,hmac-sha2-256,hmac-sha2-512,hmac-sha1",
    "kexalgorithms": "curve25519-sha256,curve25519-sha256@libssh.org,ecdh-sha2-nistp256,ecdh-sha2-nistp384,ecdh-sha2-nistp521,diffie-hellman-group-exchange-sha256,diffie-hellman-group16-sha512,diffie-hellman-group18-sha512,diffie-hellman-group14-sha256,diffie-hellman-group14-sha1",
}
LIST_KEYS = {"allowusers", "denyusers", "allowgroups", "denygroups", "hostkey", "listenaddress", "acceptenv", "subsystem"}
ALG_KEYS = {"ciphers", "macs", "kexalgorithms", "hostkeyalgorithms"}
WEAK = {"ciphers": re.compile(r"(-cbc$|^3des|^arcfour|^blowfish|^cast128|^rijndael)"), "macs": re.compile(r"(^hmac-md5|^hmac-sha1|^umac-64|^hmac-ripemd)"),
        "kexalgorithms": re.compile(r"(diffie-hellman-group1-sha1|diffie-hellman-group14-sha1|diffie-hellman-group-exchange-sha1)")}
AEAD = re.compile(r"(gcm@|chacha20)")

CLIENTS = {
    "legacy-appliance": {"ciphers": ["aes128-cbc", "3des-cbc"], "macs": ["hmac-md5", "hmac-sha1"], "kex": ["diffie-hellman-group1-sha1", "diffie-hellman-group14-sha1"]},
    "ci-runner-old": {"ciphers": ["aes128-ctr", "aes256-ctr"], "macs": ["hmac-sha2-256", "hmac-sha2-512"], "kex": ["diffie-hellman-group14-sha256", "ecdh-sha2-nistp256"]},
    "modern-laptop": {"ciphers": ["chacha20-poly1305@openssh.com", "aes256-gcm@openssh.com"], "macs": ["hmac-sha2-512-etm@openssh.com"], "kex": ["curve25519-sha256"]},
}

SSH_USERS = {
    "root": {"key": True, "password": True, "groups": ["root"]},
    "alice": {"key": True, "password": True, "groups": ["staff", "sudo"]},
    "deploy": {"key": True, "password": False, "groups": ["ci"]},
    "backup": {"key": True, "password": False, "groups": ["backup"]},
    "bob": {"key": False, "password": True, "groups": ["contractors"]},
    "kiosk": {"key": False, "password": "empty", "groups": ["kiosk"]},
}


def parse_sshd(text: str) -> tuple[dict, list, list[tuple[int, str]]]:
    """-> (global settings {kw: [values...]}, match blocks [(criteria dict, settings)], errors [(line, message)]). First occurrence wins per keyword."""
    glob: dict[str, list[str]] = {}
    matches: list[tuple[dict, dict]] = []
    errors: list[tuple[int, str]] = []
    cur = glob
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(\S+?)(?:\s*=\s*|\s+)(.*)$", line)
        kw, rest = (m.group(1), m.group(2).strip()) if m else (line, "")
        low = kw.lower()
        if low == "match":
            crit: dict[str, str] = {}
            toks = rest.split()
            if not toks or toks == ["all"]:
                crit = {"all": "all"}
            else:
                if len(toks) % 2:
                    errors.append((n, "Missing Match criteria for " + toks[-1]))
                    continue
                for i in range(0, len(toks), 2):
                    if toks[i].lower() not in ("user", "group", "address", "host", "localaddress", "localport", "rdomain"):
                        errors.append((n, f"Unsupported Match attribute {toks[i]}"))
                        break
                    crit[toks[i].lower()] = toks[i + 1]
            cur = {}
            matches.append((crit, cur))
            continue
        if low not in SSHD_KEYWORDS:
            errors.append((n, f"Bad configuration option: {kw}"))
            continue
        if cur is not glob and low not in MATCH_ALLOWED:
            errors.append((n, f"Directive '{SSHD_KEYWORDS[low]}' is not allowed within a Match block"))
            continue
        if not rest and low != "forcecommand":
            errors.append((n, f"{SSHD_KEYWORDS[low]} line {n}: missing argument."))
            continue
        vals = re.findall(r'"[^"]*"|\S+', rest)
        vals = [v.strip('"') for v in vals]
        if low in LIST_KEYS:
            cur.setdefault(low, []).extend(vals)
        elif low == "forcecommand":
            cur.setdefault(low, [rest])
        elif low not in cur:
            cur[low] = [rest.strip('"')]
    return glob, matches, errors


def _crit_match(crit: dict, user: str, groups: list[str], addr: str) -> bool:
    for key, pat in crit.items():
        if key == "all":
            continue
        if key == "user" and not any(_pat(p, user) for p in pat.split(",")):
            return False
        if key == "group" and not any(_pat(p, g) for p in pat.split(",") for g in groups):
            return False
        if key == "address":
            ok = False
            for p in pat.split(","):
                neg = p.startswith("!")
                p = p.lstrip("!")
                try:
                    hit = ipaddress.ip_address(addr) in ipaddress.ip_network(p, strict=False) if "/" in p else _pat(p, addr)
                except ValueError:
                    hit = False
                if hit:
                    ok = not neg
            if not ok:
                return False
        if key in ("host", "localaddress", "localport", "rdomain"):
            return False
    return True


def _pat(pattern: str, value: str) -> bool:
    return fnmatch.fnmatchcase(value, pattern)


def _apply_alg(default: str, spec: str) -> list[str]:
    spec = spec.strip()
    if spec[:1] in "+-^":
        items = default.split(",")
        names = [x for x in spec[1:].split(",") if x]
        if spec[0] == "+":
            return items + [n for n in names if n not in items]
        if spec[0] == "-":
            return [i for i in items if not any(fnmatch.fnmatchcase(i, n) for n in names)]
        return names + [i for i in items if i not in names]
    return [x for x in spec.split(",") if x]


def effective_sshd(text: str, user: str = "", addr: str = "198.51.100.10") -> dict:
    """The settings sshd would use for this user connecting from this address (`sshd -T -C user=...,addr=...`)."""
    glob, matches, _errs = parse_sshd(text)
    groups = SSH_USERS.get(user, {}).get("groups", [])
    eff: dict = {k: list(v) for k, v in glob.items()}
    seen: set = set()
    for crit, st in matches:
        if _crit_match(crit, user, groups, addr):
            for k, v in st.items():
                if k in seen and k not in LIST_KEYS:
                    continue
                if k in LIST_KEYS:
                    eff[k] = list(eff.get(k, [])) + list(v) if k not in seen else list(eff.get(k, [])) + list(v)
                else:
                    eff[k] = list(v)
                seen.add(k)
    out: dict = {}
    for k, default in SSH_DEFAULTS.items():
        if k in eff:
            out[k] = eff[k][0] if k not in LIST_KEYS else eff[k]
        else:
            out[k] = default
    for k in ALG_KEYS:
        if k in eff:
            out[k] = ",".join(_apply_alg(SSH_DEFAULTS.get(k, ""), eff[k][0]))
    out["usepam"] = (eff.get("usepam") or [SSH_DEFAULTS["usepam"]])[0]
    for k in LIST_KEYS:
        if k in eff:
            out[k] = eff[k]
    for k in ("forcecommand", "chrootdirectory", "authenticationmethods", "subsystem", "banner", "maxsessions", "permittty"):
        if k in eff:
            out[k] = eff[k][0] if k != "subsystem" else eff[k]
    if "challengeresponseauthentication" in eff and "kbdinteractiveauthentication" not in eff:
        out["kbdinteractiveauthentication"] = eff["challengeresponseauthentication"][0]
    return out


def ssh_negotiate(eff: dict, client: dict) -> tuple[bool, str]:
    kex = [k for k in eff["kexalgorithms"].split(",") if k in client["kex"]]
    if not kex:
        return False, "no matching key exchange method found. Their offer: " + ",".join(client["kex"])
    ciphers = [c for c in eff["ciphers"].split(",") if c in client["ciphers"]]
    if not ciphers:
        return False, "no matching cipher found. Their offer: " + ",".join(client["ciphers"])
    if not all(AEAD.search(c) for c in ciphers[:1]):
        macs = [m for m in eff["macs"].split(",") if m in client["macs"]]
        if not macs:
            return False, "no matching MAC found. Their offer: " + ",".join(client["macs"])
    return True, f"kex={kex[0]} cipher={ciphers[0]}"


def _user_allowed(eff: dict, user: str, addr: str) -> tuple[bool, str]:
    groups = SSH_USERS.get(user, {}).get("groups", [])
    for p in eff.get("denyusers", []):
        u, _, host = p.partition("@")
        if _pat(u, user) and (not host or _pat(host, addr)):
            return False, "user is in DenyUsers"
    for p in eff.get("denygroups", []):
        if any(_pat(p, g) for g in groups):
            return False, "group is in DenyGroups"
    if eff.get("allowusers"):
        ok = False
        for p in eff["allowusers"]:
            u, _, host = p.partition("@")
            if _pat(u, user) and (not host or _pat(host, addr)):
                ok = True
        if not ok:
            return False, "user is not in AllowUsers (or not from this address)"
    if eff.get("allowgroups") and not any(_pat(p, g) for p in eff["allowgroups"] for g in groups):
        return False, "no group of the user is in AllowGroups"
    return True, ""


def ssh_attempt(text: str, user: str, method: str, addr: str, command: str | None = None, sftp: bool = False, client: str | None = None) -> tuple[bool, str]:
    """method: key | password | kbd (keyboard-interactive via PAM)."""
    u = SSH_USERS.get(user)
    eff = effective_sshd(text, user, addr)
    if client is not None:
        ok, why = ssh_negotiate(eff, CLIENTS[client])
        if not ok:
            return False, "Unable to negotiate: " + why
    if u is None:
        return False, "Permission denied (publickey)"
    ok, why = _user_allowed(eff, user, addr)
    if not ok:
        return False, f"Permission denied: {why}"
    prl = eff["permitrootlogin"]
    if user == "root":
        if prl == "no":
            return False, "Permission denied (PermitRootLogin no)"
        if prl in ("prohibit-password", "without-password", "forced-commands-only") and method != "key":
            return False, "Permission denied (publickey)"
        if prl == "forced-commands-only" and not eff.get("forcecommand"):
            return False, "Permission denied (forced-commands-only: the key has no command)"
    if method == "key":
        if eff["pubkeyauthentication"] != "yes" or not u["key"]:
            return False, "Permission denied (publickey)"
    elif method == "password":
        if eff["passwordauthentication"] != "yes" or not u["password"]:
            return False, "Permission denied (password)"
        if u["password"] == "empty" and eff["permitemptypasswords"] != "yes":
            return False, "Permission denied (empty passwords are not permitted)"
    elif method == "kbd":
        if eff["kbdinteractiveauthentication"] != "yes" or eff["usepam"] != "yes" or not u["password"]:
            return False, "Permission denied (keyboard-interactive)"
        if u["password"] == "empty" and eff["permitemptypasswords"] != "yes":
            return False, "Permission denied (empty passwords are not permitted)"
    else:
        return False, "unknown method"
    am = eff.get("authenticationmethods")
    if am and am not in ("any",) and "," in am:
        return False, f"Authentication partial success: AuthenticationMethods {am} needs a second factor"
    fc = eff.get("forcecommand")
    if sftp:
        subs = " ".join(eff.get("subsystem", []))
        if "sftp" not in subs:
            return False, "subsystem request failed on channel 0 (no sftp Subsystem)"
        return True, "sftp session open" + (f" (chrooted to {eff['chrootdirectory']})" if eff.get("chrootdirectory") else "")
    if fc:
        if "internal-sftp" in fc:
            return False, "This service allows sftp connections only."
        return True, f"command forced to: {fc}"
    return True, "shell session open" + (f" (ran: {command})" if command else "")


def sshd_findings(text: str) -> list[str]:
    """Human-readable weaknesses of the effective global configuration (for `ssh-audit`)."""
    eff = effective_sshd(text, "", "198.51.100.10")
    out = []
    for k in ("ciphers", "macs", "kexalgorithms"):
        bad = [a for a in eff[k].split(",") if WEAK[k].search(a)]
        if bad:
            out.append(f"(fail) {k}: weak algorithms enabled: {', '.join(bad)}")
    return out


# ══ iptables-restore ═════════════════════════════════════════════════════════════════════════════════════════════════════

ICMP_TYPES = {"echo-request": 8, "echo-reply": 0, "destination-unreachable": 3, "time-exceeded": 11}
ICMP6_TYPES = {"echo-request": 128, "echo-reply": 129, "neighbour-solicitation": 135, "neighbour-advertisement": 136, "router-solicitation": 133, "router-advertisement": 134,
               "destination-unreachable": 1, "packet-too-big": 2, "time-exceeded": 3}
TARGETS = {"ACCEPT", "DROP", "REJECT", "LOG", "RETURN"}


class FwError(Exception):
    def __init__(self, msg: str, line: int) -> None:
        super().__init__(msg)
        self.line = line


def parse_iptables(text: str, v6: bool = False) -> dict:
    """{'chains': {name: {'policy': str|None, 'rules': [rule dict]}}, 'lines': ...}. Raises FwError in iptables-restore's words."""
    chains: dict = {}
    table = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("*"):
            table = line[1:]
            continue
        if line == "COMMIT":
            table = None
            continue
        if table is None:
            raise FwError("line is outside a table", n)
        if table != "filter":
            continue
        if line.startswith(":"):
            name, pol = line[1:].split()[:2]
            chains[name] = {"policy": None if pol == "-" else pol, "rules": []}
            continue
        try:
            toks = shlex.split(line)
        except ValueError as exc:
            raise FwError(f"parse error: {exc}", n)
        if toks[0] != "-A" or len(toks) < 2:
            raise FwError(f"Bad argument `{toks[0]}'", n)
        chain = toks[1]
        if chain not in chains:
            raise FwError(f"Chain `{chain}' does not exist (declare it with :{chain} - [0:0])", n)
        rule = {"line": n, "text": line, "proto": None, "src": None, "dst": None, "dport": None, "sport": None, "iif": None, "state": None, "limit": None, "icmp": None, "target": None, "neg": {}, "log_prefix": None}
        i, neg = 2, False
        while i < len(toks):
            t = toks[i]
            if t == "!":
                neg = True
                i += 1
                continue
            if t in ("-p", "--protocol"):
                rule["proto"], i = toks[i + 1], i + 2
            elif t in ("-s", "--source"):
                rule["src"], rule["neg"]["src"], i = toks[i + 1], neg, i + 2
            elif t in ("-d", "--destination"):
                rule["dst"], rule["neg"]["dst"], i = toks[i + 1], neg, i + 2
            elif t in ("-i", "--in-interface"):
                rule["iif"], i = toks[i + 1], i + 2
            elif t == "-o":
                i += 2
            elif t == "-m":
                i += 2
            elif t in ("--dport", "--destination-port"):
                rule["dport"], i = toks[i + 1], i + 2
            elif t == "--dports":
                rule["dport"], i = toks[i + 1], i + 2
            elif t in ("--sport", "--source-port"):
                rule["sport"], i = toks[i + 1], i + 2
            elif t in ("--ctstate", "--state"):
                rule["state"], i = set(toks[i + 1].split(",")), i + 2
            elif t == "--limit":
                rule["limit"], i = toks[i + 1], i + 2
            elif t == "--limit-burst":
                i += 2
            elif t in ("--icmp-type", "--icmpv6-type"):
                rule["icmp"], i = toks[i + 1], i + 2
            elif t == "--log-prefix":
                rule["log_prefix"], i = toks[i + 1].strip('"'), i + 2
            elif t == "--log-level":
                i += 2
            elif t == "--tcp-flags":
                i += 3
            elif t == "--syn":
                i += 1
            elif t == "-j":
                rule["target"], i = toks[i + 1], i + 2
            elif t == "--comment":
                i += 2
            else:
                raise FwError(f"unknown option \"{t}\"", n)
            neg = False
        if rule["target"] is None:
            raise FwError("no target (-j) given; a rule without one only counts packets", n)
        if rule["dport"] and rule["proto"] not in ("tcp", "udp"):
            raise FwError("unknown option \"--dport\": it needs -p tcp or -p udp", n)
        chains[chain]["rules"].append(rule)
    if "INPUT" not in chains:
        raise FwError("the filter table has no INPUT chain", 1)
    return {"chains": chains}


def _port_match(spec: str, port: int) -> bool:
    for part in spec.split(","):
        if ":" in part:
            lo, _, hi = part.partition(":")
            if int(lo or 0) <= port <= int(hi or 65535):
                return True
        elif part.isdigit() and int(part) == port:
            return True
    return False


def _rule_hits(rule: dict, pkt: dict) -> bool:
    if rule["proto"] and rule["proto"] not in ("all", pkt["proto"]) and not (rule["proto"] == "icmp" and pkt["proto"] == "icmp") and not (rule["proto"] in ("ipv6-icmp", "icmpv6") and pkt["proto"] == "icmpv6"):
        return False
    for key, field in (("src", "src"), ("dst", "dst")):
        if rule[key]:
            try:
                inside = ipaddress.ip_address(pkt[field]) in ipaddress.ip_network(rule[key], strict=False)
            except ValueError:
                inside = False
            if inside == bool(rule["neg"].get(key)):
                return False
    if rule["iif"] and rule["iif"] != pkt.get("iif", "eth0"):
        return False
    if rule["dport"] and (pkt["proto"] not in ("tcp", "udp") or not _port_match(rule["dport"], pkt["dport"])):
        return False
    if rule["state"] and pkt.get("state", "NEW") not in rule["state"]:
        return False
    if rule["icmp"]:
        table = ICMP6_TYPES if pkt["proto"] == "icmpv6" else ICMP_TYPES
        want = table.get(rule["icmp"], int(rule["icmp"]) if str(rule["icmp"]).isdigit() else -1)
        if pkt.get("icmp_type") != want:
            return False
    return True


def fw_verdict(rs: dict, pkt: dict, chain: str = "INPUT", depth: int = 0) -> tuple[str, str]:
    """(verdict, why) for a packet; verdict is ACCEPT, DROP or REJECT."""
    ch = rs["chains"][chain]
    for rule in ch["rules"]:
        if not _rule_hits(rule, pkt):
            continue
        t = rule["target"]
        if t in ("ACCEPT", "DROP", "REJECT"):
            return t, f"line {rule['line']}: {rule['text']}"
        if t == "LOG":
            continue
        if t == "RETURN":
            return "RETURN", ""
        if t in rs["chains"] and depth < 8:
            v, why = fw_verdict(rs, pkt, t, depth + 1)
            if v != "RETURN":
                return v, why
    pol = ch["policy"] or "RETURN"
    if pol == "RETURN":
        return "RETURN", ""
    return pol, f"policy of {chain}: {pol}"


def fw_probe(rs: dict, proto: str, src: str, dport: int = 0, state: str = "NEW", icmp_type: int | None = None, iif: str = "eth0") -> tuple[str, str]:
    v, why = fw_verdict(rs, {"proto": proto, "src": src, "dst": "192.0.2.10", "dport": dport, "state": state, "icmp_type": icmp_type, "iif": iif})
    return ("ACCEPT" if v == "RETURN" else v), why


# ══ auditd ═══════════════════════════════════════════════════════════════════════════════════════════════════════════════

SYSCALL_GROUPS = {"execve": {"execve", "execveat"}, "modules": {"init_module", "finit_module", "delete_module"}, "time": {"adjtimex", "settimeofday", "clock_settime", "stime"},
                  "mount": {"mount", "umount2"}, "perm": {"chmod", "fchmod", "fchmodat", "chown", "fchown", "lchown", "fchownat", "setxattr", "lsetxattr", "fsetxattr", "removexattr"},
                  "delete": {"unlink", "unlinkat", "rename", "renameat", "rmdir"}}


class AuditError(Exception):
    def __init__(self, msg: str, line: int) -> None:
        super().__init__(msg)
        self.line = line


def parse_audit_rules(text: str) -> list[dict]:
    """Rules in order: {'kind': 'w'|'a'|'ctl', ...}. Raises AuditError with auditctl's wording."""
    out = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#")[0].strip()
        if not line:
            continue
        toks = line.split()
        t0 = toks[0]
        if t0 in ("-D", "-e", "-b", "-f", "-r"):
            out.append({"kind": "ctl", "opt": t0, "val": toks[1] if len(toks) > 1 else None, "line": n})
            if t0 in ("-e", "-b", "-f", "-r") and (len(toks) < 2 or not toks[1].isdigit()):
                raise AuditError(f"Illegal value for {t0}", n)
            if t0 == "-e" and toks[1] not in ("0", "1", "2"):
                raise AuditError("Enabled must be 0, 1, or 2", n)
            continue
        if t0 == "-w":
            r = {"kind": "w", "path": toks[1] if len(toks) > 1 else "", "perm": "rwxa", "key": None, "line": n}
            i = 2
            while i < len(toks):
                if toks[i] == "-p":
                    r["perm"] = toks[i + 1]
                    if not re.fullmatch(r"[rwxa]+", toks[i + 1]):
                        raise AuditError("Permission can only contain r, w, x, or a", n)
                    i += 2
                elif toks[i] == "-k":
                    r["key"], i = toks[i + 1], i + 2
                else:
                    raise AuditError(f"unknown option {toks[i]}", n)
            if not r["path"].startswith("/"):
                raise AuditError("The path must start with '/'", n)
            out.append(r)
            continue
        if t0 == "-a":
            if len(toks) < 2:
                raise AuditError("Append rule - missing action,list", n)
            parts = toks[1].split(",")
            if sorted(parts) not in (["always", "exit"], ["exit", "never"], ["always", "task"], ["never", "task"], ["always", "user"], ["never", "user"], ["always", "exclude"], ["exclude", "never"]):
                raise AuditError("Append rule - bad action,list: " + toks[1], n)
            r = {"kind": "a", "action": "never" if "never" in parts else "always", "list": next(p for p in parts if p not in ("always", "never")), "fields": [], "syscalls": [], "key": None, "line": n}
            i = 2
            while i < len(toks):
                if toks[i] == "-F":
                    m = re.fullmatch(r"(\w+)(!=|>=|<=|=|<|>)(.+)", toks[i + 1])
                    if not m:
                        raise AuditError("-F requires field=value: " + toks[i + 1], n)
                    r["fields"].append(m.groups())
                    i += 2
                elif toks[i] == "-S":
                    r["syscalls"] += toks[i + 1].split(",")
                    i += 2
                elif toks[i] == "-k":
                    r["key"], i = toks[i + 1], i + 2
                else:
                    raise AuditError(f"unknown option {toks[i]}", n)
            if r["list"] == "exit" and not r["syscalls"] and r["action"] == "always":
                raise AuditError("Syscall name required for the exit list", n)
            out.append(r)
            continue
        raise AuditError(f"Unknown option {t0}", n)
    return out


def _field_ok(op: str, have, want: str) -> bool:
    try:
        h, w = (int(have), int(want)) if str(have).lstrip("-").isdigit() and str(want).lstrip("-").isdigit() else (str(have), str(want))
    except ValueError:
        h, w = str(have), str(want)
    return {"=": h == w, "!=": h != w, ">=": h >= w, "<=": h <= w, ">": h > w, "<": h < w}[op]


def audit_logged(rules: list[dict], ev: dict) -> list[str]:
    """Keys of the rules that record this event ([] = nothing recorded). Honours rules after `-e 2` being ignored."""
    immutable_at = next((r["line"] for r in rules if r["kind"] == "ctl" and r["opt"] == "-e" and r["val"] == "2"), None)
    keys = []
    for r in rules:
        if immutable_at is not None and r["line"] > immutable_at:
            break
        if r["kind"] == "w" and ev.get("path"):
            p = r["path"]
            hit = ev["path"] == p or (p.endswith("/") and ev["path"].startswith(p))
            if hit and any(c in r["perm"] for c in ev.get("access", "w")):
                keys.append(r["key"] or "(no key)")
        elif r["kind"] == "a" and r["list"] == "exit" and ev.get("syscall"):
            if r["syscalls"] and not any(s == "all" or s == ev["syscall"] or (s in SYSCALL_GROUPS and ev["syscall"] in SYSCALL_GROUPS[s]) for s in r["syscalls"]):
                continue
            ok = True
            for field, op, val in r["fields"]:
                have = ev.get({"auid": "auid", "uid": "uid", "arch": "arch", "exe": "exe", "path": "path"}.get(field, field))
                if have is None:
                    ok = False
                    break
                if not _field_ok(op, have, val):
                    ok = False
                    break
            if not ok:
                continue
            if r["action"] == "never":
                return keys
            keys.append(r["key"] or "(no key)")
    return keys


def parse_auditd_conf(text: str) -> dict:
    out = {}
    for raw in text.splitlines():
        line = raw.split("#")[0].strip()
        if "=" in line:
            k, _, v = line.partition("=")
            out[k.strip().lower()] = v.strip().lower()
    return out


# ══ sudoers ══════════════════════════════════════════════════════════════════════════════════════════════════════════════

SUDO_USERS = {"alice": ["alice", "wheel"], "opsbob": ["opsbob", "ops"], "deploy": ["deploy"], "carol": ["carol", "contractors"], "appsvc": ["appsvc"]}
ALWAYS_ESCAPE = {"vim", "vi", "view", "less", "more", "man", "find", "awk", "perl", "python", "python3", "tar", "zip", "nmap", "git", "ftp", "env", "bash", "sh", "dash", "zsh", "ed", "nano", "emacs"}
WILDCARD_RISK = {"chown", "chmod", "cp", "mv", "rsync", "dd", "tee", "systemctl", "journalctl", "apt", "apt-get", "mount", "scp", "ssh", "docker"}


class SudoersError(Exception):
    def __init__(self, msg: str, file: str, line: int) -> None:
        super().__init__(msg)
        self.file, self.line = file, line


def parse_sudoers(files: dict) -> dict:
    """files: {path: text} for /etc/sudoers and /etc/sudoers.d/*. -> {'defaults': [...], 'rules': [...], 'aliases': {...}}; SudoersError like `visudo -c`."""
    order = ["sudoers"] + sorted(p for p in files if p.startswith("sudoers.d/"))
    aliases = {"User_Alias": {}, "Runas_Alias": {}, "Host_Alias": {}, "Cmnd_Alias": {}}
    rules, defaults = [], []
    for path in order:
        if path not in files:
            continue
        buf, start = "", 0
        lines = []
        for n, raw in enumerate(files[path].splitlines(), 1):
            if raw.rstrip().endswith("\\"):
                buf += raw.rstrip()[:-1] + " "
                start = start or n
                continue
            lines.append((start or n, buf + raw))
            buf, start = "", 0
        for n, raw in lines:
            line = raw.split("#")[0].strip() if not raw.strip().startswith("#include") else ""
            if not line:
                continue
            if line.startswith(("@include", "#include")):
                continue
            m = re.match(r"(User_Alias|Runas_Alias|Host_Alias|Cmnd_Alias)\s+(\w+)\s*=\s*(.+)$", line)
            if m:
                aliases[m.group(1)][m.group(2)] = [x.strip() for x in m.group(3).split(",") if x.strip()]
                continue
            if line.startswith("Defaults"):
                m = re.match(r"Defaults(?:[:@!>]\S+)?\s+(.+)$", line)
                if not m:
                    raise SudoersError("syntax error", path, n)
                scope = re.match(r"Defaults([:@!>]\S+)?", line).group(1) or ""
                for item in re.findall(r'[!\w]+(?:\s*[+\-]?=\s*(?:"[^"]*"|\S+))?', m.group(1)):
                    defaults.append((scope, item.strip()))
                continue
            m = re.match(r"(\S+)\s+(\S+)\s*=\s*(?:\(([^)]*)\))?\s*(.+)$", line)
            if not m:
                raise SudoersError("syntax error", path, n)
            who, host, runas, cmds = m.groups()
            specs, tags = [], {"passwd": True, "noexec": False}
            for chunk in _split_cmds(cmds):
                chunk = chunk.strip()
                tm = re.match(r"((?:[A-Z]+:\s*)+)(.*)$", chunk)
                if tm:
                    for tg in re.findall(r"([A-Z]+):", tm.group(1)):
                        if tg == "NOPASSWD":
                            tags["passwd"] = False
                        elif tg == "PASSWD":
                            tags["passwd"] = True
                        elif tg == "NOEXEC":
                            tags["noexec"] = True
                        elif tg == "EXEC":
                            tags["noexec"] = False
                    chunk = tm.group(2).strip()
                if not chunk:
                    raise SudoersError("syntax error", path, n)
                specs.append({"cmd": chunk, "passwd": tags["passwd"], "noexec": tags["noexec"]})
            rules.append({"who": who, "host": host, "runas": (runas or "root").split(":")[0].strip() or "root", "specs": specs, "file": path, "line": n})
    return {"defaults": defaults, "rules": rules, "aliases": aliases}


def _split_cmds(s: str) -> list[str]:
    out, cur, esc = [], "", False
    for ch in s:
        if ch == "\\" and not esc:
            esc = True
            cur += ch
            continue
        if ch == "," and not esc:
            out.append(cur)
            cur = ""
        else:
            cur += ch
        esc = False
    out.append(cur)
    return out


def _who_matches(who: str, user: str, groups: list[str], aliases: dict) -> bool:
    neg = who.startswith("!")
    who = who.lstrip("!")
    if who == "ALL":
        hit = True
    elif who.startswith("%"):
        hit = who[1:] in groups
    elif who in aliases["User_Alias"]:
        hit = any(_who_matches(w, user, groups, aliases) for w in aliases["User_Alias"][who])
    else:
        hit = who == user
    return (not hit) if neg else hit


def _cmd_matches(spec: str, argv: list[str], aliases: dict) -> bool:
    if spec in aliases["Cmnd_Alias"]:
        res = False
        for s in aliases["Cmnd_Alias"][spec]:
            neg = s.startswith("!")
            if _cmd_matches(s.lstrip("!"), argv, aliases):
                res = not neg
        return res
    if spec == "ALL":
        return True
    parts = spec.split(None, 1)
    path = parts[0]
    args = parts[1] if len(parts) > 1 else None
    cmd = argv[0]
    if path.endswith("/"):
        ok = cmd.startswith(path) and "/" not in cmd[len(path):]
    elif path.startswith("sudoedit"):
        ok = cmd == "sudoedit" or cmd.startswith("sudoedit")
        return ok and (args is None or _args_match(args, " ".join(argv[1:])))
    else:
        ok = fnmatch.fnmatchcase(cmd, path)
    if not ok:
        return False
    if args is None:
        return True
    if args == '""':
        return len(argv) == 1
    return _args_match(args, " ".join(argv[1:]))


def _args_match(pattern: str, given: str) -> bool:
    """sudoers argument matching: `\\x` is a literal x (needed for , : = and \\), `*` and `?` are wildcards that also match spaces and options."""
    pat = re.sub(r"\\(.)", lambda m: f"[{m.group(1)}]" if m.group(1) in "*?[" else m.group(1), pattern)
    return fnmatch.fnmatchcase(given, pat)


def sudo_decision(parsed: dict, user: str, argv: list[str]) -> dict:
    """{'allowed': bool, 'passwd': bool, 'rule': str, 'escape': str|None} - the LAST matching rule decides, as in sudoers."""
    groups = SUDO_USERS.get(user, [user])
    decision = {"allowed": False, "passwd": True, "rule": "", "escape": None, "runas": "root"}
    for r in parsed["rules"]:
        if not _who_matches(r["who"], user, groups, parsed["aliases"]):
            continue
        for spec in r["specs"]:
            raw = spec["cmd"]
            neg = raw.startswith("!")
            if _cmd_matches(raw.lstrip("!"), argv, parsed["aliases"]):
                decision = {"allowed": not neg, "passwd": spec["passwd"], "rule": f"{r['file']}:{r['line']}", "escape": None, "runas": r["runas"], "noexec": spec["noexec"], "spec": raw}
    if decision["allowed"] and decision.get("spec") != "ALL":
        base = argv[0].rsplit("/", 1)[-1]
        spec = decision.get("spec", "")
        if base in ALWAYS_ESCAPE and not decision.get("noexec"):
            decision["escape"] = f"{base} can start other programs (shell escape) with root's rights: use sudoedit for files, or the NOEXEC tag"
        elif "*" in spec and base in WILDCARD_RISK:
            extra = next((a for a in argv[1:] if a.startswith("-") or a in ("edit", "link", "enable", "start", "restart", "stop")), None)
            decision["escape"] = f"the * in this rule lets the caller choose any arguments (for example {extra or 'extra options'}): list the exact arguments"
    return decision
