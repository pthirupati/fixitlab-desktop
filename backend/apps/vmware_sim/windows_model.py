"""Graded Windows Server model: the state the graded labs are judged on.

`world["win"]` is added only to graded lab sessions (see `windows_labs.py`); legacy presets never see it. Everything a
fix touches is modelled with the rule Windows itself applies:

  * Active Directory: lockout (a user is only unlocked for good when the SOURCE of the bad passwords is gone), expired
    password vs disabled account vs expired account, domain password policy.
  * DNS: zones with dynamic-record time stamps, aging and scavenging, a client resolver cache, zone transfer settings.
  * DHCP: AD authorisation, scope range/lease duration, leases that fill a scope, clients waiting for an address.
  * Group Policy: LSDOU, link order, Enforced, Block Inheritance, security filtering, link enabled, per-client applied
    state that only refreshes on gpupdate.
  * Services: dependencies and the logon account; the SCM error you would really get.
  * Files/shares: NTFS ACL evaluation in canonical order (explicit deny, explicit allow, inherited deny, inherited
    allow) intersected with share permissions.
  * Windows Defender Firewall: Block beats Allow, rule scoping, profile state; RDP needs rule + registry + service.
  * IIS: binding uniqueness, site/app-pool start rules, host-header routing.
  * Volumes/event logs: free space from the file tree, log retention and the "log full" state.

Time is a simulated clock that moves a little with every learner command, so "it locks again in a couple of minutes"
is reproducible and testable. Nothing here is measured from a real server (see each lab's `limitations`).
"""

from __future__ import annotations

import calendar
import fnmatch
import time

DOMAIN = "corp.fixitlab.local"
NETBIOS = "CORP"
BASE_DN = "DC=corp,DC=fixitlab,DC=local"
T0 = calendar.timegm((2026, 10, 26, 9, 0, 0))
DAY = 86400

# NTFS right masks
R, W, X, D, P = 1, 2, 4, 8, 16
RIGHTS = {"Read": R | X, "ReadAndExecute": R | X, "Write": W, "Modify": R | W | X | D, "FullControl": R | W | X | D | P,
          "ListDirectory": R | X}
SHARE_RIGHTS = {"Read": R | X, "Change": R | W | X | D, "Full": R | W | X | D | P}


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def human(ts: float) -> str:
    t = time.gmtime(ts)
    hr = t.tm_hour % 12 or 12
    return f"{t.tm_mon}/{t.tm_mday}/{t.tm_year} {hr}:{t.tm_min:02d}:{t.tm_sec:02d} {'AM' if t.tm_hour < 12 else 'PM'}"


def ip_to_int(ip: str) -> int:
    a = [int(x) for x in ip.split(".")]
    return (a[0] << 24) | (a[1] << 16) | (a[2] << 8) | a[3]


def int_to_ip(n: int) -> str:
    return ".".join(str((n >> s) & 255) for s in (24, 16, 8, 0))


def valid_ip(ip: str) -> bool:
    try:
        parts = ip.split(".")
        return len(parts) == 4 and all(0 <= int(p) <= 255 for p in parts)
    except Exception:
        return False


def in_cidr(ip: str, cidr: str) -> bool:
    if cidr in ("Any", "*", "", None):
        return True
    try:
        base, _, bits = cidr.partition("/")
        bits = int(bits or 32)
        mask = (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF
        return (ip_to_int(ip) & mask) == (ip_to_int(base) & mask)
    except Exception:
        return False


# ── seed ────────────────────────────────────────────────────────────────────────

def _svc(name, display, status="running", startup="automatic", depends=None, logon="LocalSystem", **extra):
    d = {"name": name, "display": display, "status": status, "startup": startup, "depends_on": list(depends or []),
         "logon": logon}
    d.update(extra)
    return d


def _host(ip, kind, services=None, **extra):
    now = float(T0)
    h = {"ip": ip, "kind": kind, "services": services or [], "tasks": [], "volumes": [],
         "fs": {d: {"type": "dir", "size": 0, "mtime": now - 90 * DAY} for d in (
             "C:\\Users", "C:\\Users\\Administrator", "C:\\Users\\Administrator\\Documents", "C:\\Temp", "C:\\Windows\\Temp", "C:\\inetpub")},
         "events": {"Application": [], "Security": [], "System": []}, "reachable": True,
         "boot": {"at": now - 12 * DAY, "count": 0}, "procs": [], "arp": [], "pending_reboot": []}
    h.update(extra)
    return h


def ensure_win(world: dict, console: str = "WIN-SRV-APP01") -> dict:
    """Add the graded model to `world` once (a healthy baseline; each lab breaks its own part)."""
    if world.get("win"):
        return world["win"]
    users = world.setdefault("ad", {}).setdefault("users", [])
    for u in users:
        u.setdefault("pwd_last_set", T0 - 20 * DAY)
        u.setdefault("password_never_expires", False)
        u.setdefault("account_expires", 0)
        u.setdefault("bad_logon_count", 0)
        u.setdefault("lockout_time", 0)
        u.setdefault("upn", f"{u['name']}@{DOMAIN}")
    groups = world["ad"].setdefault("groups", [])
    for g in ("Contractors", "Finance-RW", "Finance-RO", "HR-Staff", "Eng-Staff", "Eng-Workstations", "Server-Admins"):
        if not any(x["name"] == g for x in groups):
            groups.append({"name": g, "scope": "Global", "description": f"{g} (lab)"})
    win = {
        "clock": float(T0), "console": console, "cwd": "C:\\Users\\Administrator", "evidence": [], "seq": 0,
        "relock_after": {},
        "policy": {"min_len": 12, "max_age_days": 60, "history": 24, "complexity": True, "lockout_threshold": 5,
                   "lockout_duration_min": 30, "observation_min": 30},
        "hosts": {
            "DC01": _host("10.0.1.10", "dc", [_svc("NTDS", "Active Directory Domain Services"),
                                              _svc("DNS", "DNS Server"), _svc("Netlogon", "Netlogon")], pdc=True,
                          modules=["ActiveDirectory", "DnsServer", "GroupPolicy"]),
            "DC02": _host("10.0.1.11", "dc", [_svc("NTDS", "Active Directory Domain Services"),
                                              _svc("DNS", "DNS Server")], modules=["ActiveDirectory", "DnsServer", "GroupPolicy"]),
            "WIN-SRV-APP01": _host("10.0.1.15", "member"),
            "FS01": _host("10.0.1.20", "member", [_svc("LanmanServer", "Server")]),
            "WS-ENG-04": _host("10.0.2.44", "client", [_svc("Spooler", "Print Spooler")]),
            "ADMIN-WS01": _host("10.0.2.10", "client"),
        },
        "computers": {
            "WS-ENG-04": {"dn": f"CN=WS-ENG-04,OU=Engineering,OU=Workstations,{BASE_DN}", "groups": [], "applied": None,
                          "applied_at": 0},
            "FS01": {"dn": f"CN=FS01,OU=Servers,{BASE_DN}", "groups": [], "applied": None, "applied_at": 0},
            "WIN-SRV-APP01": {"dn": f"CN=WIN-SRV-APP01,OU=Servers,{BASE_DN}", "groups": [], "applied": None, "applied_at": 0},
        },
        "dns": {"scavenging": {"state": False, "interval_h": 0, "refresh_h": 168, "norefresh_h": 168, "last": 0},
                "zones": {}, "cache": {}},
        "dhcp": {"authorized": True, "service_aware": True, "scopes": {}, "waiting": [], "dc_list": []},
        "gpo": {"computer_gpos_checked": True},
        "shares": {}, "acl": {}, "firewall": {"profiles": {"Domain": True, "Private": True, "Public": True}, "rules": []},
        "registry": {}, "iis": {"sites": [], "pools": []}, "eventlog_cfg": {}, "dism": {},
    }
    world["win"] = win
    from . import windows_boot
    windows_boot.seed_boot(win)
    return win


# ── clock, events ───────────────────────────────────────────────────────────────

def advance(win: dict, seconds: float) -> None:
    win["clock"] = win["clock"] + seconds


def add_event(win: dict, host: str, log: str, eid: int, level: str, source: str, msg: str, data: dict | None = None,
              ts: float | None = None) -> None:
    h = win["hosts"].setdefault(host, _host("0.0.0.0", "client"))
    ev = {"id": eid, "log": log, "level": level, "source": source, "ts": win["clock"] if ts is None else ts,
          "msg": msg, "data": data or {}}
    win["seq"] += 1
    ev["rid"] = win["seq"]
    h["events"].setdefault(log, []).insert(0, ev)
    cap = h["events"][log]
    if len(cap) > 400:
        del cap[400:]


def record_evidence(win: dict, kind: str, **fields) -> None:
    ev = win.setdefault("evidence", [])
    ev.append({"kind": kind, "at": win["clock"], **fields})
    del ev[:-200]


def saw(win: dict, kind: str, **match) -> bool:
    for e in win.get("evidence", []):
        if e["kind"] != kind:
            continue
        if all(str(e.get(k, "")).lower() == str(v).lower() for k, v in match.items()):
            return True
    return False


# ── lookups ─────────────────────────────────────────────────────────────────────

def host_obj(win: dict, name: str) -> dict | None:
    n = (name or "").strip().lower().split(".")[0]
    for k, v in win["hosts"].items():
        if k.lower() == n:
            return v
    return None


def host_name(win: dict, name: str) -> str | None:
    n = (name or "").strip().lower().split(".")[0]
    for k in win["hosts"]:
        if k.lower() == n:
            return k
    return None


def host_services(world: dict, name: str) -> list[dict]:
    win = world["win"]
    if (host_name(win, name) or "").lower() == world["computer_name"].lower() or name in ("", ".", "localhost"):
        return world["services"]
    h = host_obj(win, name)
    return h["services"] if h else []


def find_user(world: dict, name: str) -> dict | None:
    n = (name or "").split("\\")[-1].split("@")[0].lower()
    for u in world["ad"]["users"]:
        if u["name"].lower() == n:
            return u
    return None


def user_groups(world: dict, sam: str) -> set[str]:
    u = find_user(world, sam)
    return {g.lower() for g in (u or {}).get("groups", [])}


def is_member(world: dict, sam: str, group: str) -> bool:
    return group.lower() in user_groups(world, sam)


def find_service(world: dict, host: str, name: str) -> dict | None:
    n = (name or "").lower()
    for s in host_services(world, host):
        if s["name"].lower() == n or s["display"].lower() == n:
            return s
    return None


# ── Active Directory ────────────────────────────────────────────────────────────

def password_expired(world: dict, user: dict) -> bool:
    if user.get("password_never_expires"):
        return False
    if user.get("must_change_pw"):
        return True
    age = world["win"]["policy"]["max_age_days"]
    return world["win"]["clock"] - float(user.get("pwd_last_set") or 0) > age * DAY


def account_expired(world: dict, user: dict) -> bool:
    exp = float(user.get("account_expires") or 0)
    return exp > 0 and world["win"]["clock"] > exp


def can_authenticate(world: dict, user: dict | None) -> tuple[bool, str]:
    if not user:
        return False, "no such account"
    if not user.get("enabled"):
        return False, f"{user['name']} is disabled"
    if user.get("locked"):
        return False, f"{user['name']} is locked out"
    if account_expired(world, user):
        return False, f"{user['name']}'s account has expired"
    if password_expired(world, user) and not user.get("must_change_pw"):
        return False, f"{user['name']}'s password has expired"
    return True, ""


def check_password(world: dict, sam: str, pw: str) -> str:
    """'' when acceptable, else the message Windows gives."""
    p = world["win"]["policy"]
    bad = len(pw) < p["min_len"]
    if p["complexity"] and not bad:
        classes = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw), any(c.isdigit() for c in pw),
                       any(not c.isalnum() for c in pw)])
        bad = classes < 3 or sam.lower() in pw.lower()
    return ("The password does not meet the length, complexity, or history requirement of the domain." if bad else "")


def lockout_sources(world: dict) -> list[dict]:
    """Every place that is presenting a user's stale password right now."""
    win = world["win"]
    out = []
    for hname, h in win["hosts"].items():
        for t in h.get("tasks", []):
            if t.get("stale_password") and t.get("state") in ("Ready", "Running") and t.get("run_as"):
                out.append({"user": t["run_as"].split("\\")[-1].lower(), "host": hname, "kind": "task", "name": t["name"]})
        for s in host_services(world, hname):
            if s.get("stale_password") and s.get("startup") != "disabled" and s.get("logon", "").lower().startswith("corp\\"):
                out.append({"user": s["logon"].split("\\")[-1].lower(), "host": hname, "kind": "service", "name": s["name"]})
        for m in h.get("mapped", []):
            if m.get("stale_password"):
                out.append({"user": m["user"].lower(), "host": hname, "kind": "mapped", "name": m["drive"]})
    return out


def unlock_user(world: dict, sam: str) -> None:
    u = find_user(world, sam)
    u["locked"] = False
    u["bad_logon_count"] = 0
    u["lockout_time"] = 0
    world["win"]["relock_after"][u["name"].lower()] = world["win"]["clock"] + 120


def _lock(world: dict, win: dict, u: dict, src: dict | None) -> None:
    u["locked"] = True
    u["lockout_time"] = win["clock"]
    u["bad_logon_count"] = win["policy"]["lockout_threshold"]
    caller = (src or {}).get("host", "")
    for _ in range(min(3, win["policy"]["lockout_threshold"])):
        add_event(win, "DC01", "Security", 4771, "Information", "Microsoft-Windows-Security-Auditing",
                  f"Kerberos pre-authentication failed.\n\nAccount Information:\n\tSecurity ID:\t\t{NETBIOS}\\{u['name']}\n\t"
                  f"Account Name:\t\t{u['name']}\n\nNetwork Information:\n\tClient Address:\t\t::ffff:{(host_obj(win, caller) or {}).get('ip', '')}\n\t"
                  "Failure Code:\t\t0x18", {"user": u["name"], "caller": caller, "code": "0x18"}, ts=win["clock"] - 5)
    add_event(win, "DC01", "Security", 4740, "Information", "Microsoft-Windows-Security-Auditing",
              f"A user account was locked out.\n\nSubject:\n\tSecurity ID:\t\tSYSTEM\n\tAccount Name:\t\tDC01$\n\nAccount That Was Locked Out:\n\t"
              f"Security ID:\t\t{NETBIOS}\\{u['name']}\n\tAccount Name:\t\t{u['name']}\n\nAdditional Information:\n\t"
              f"Caller Computer Name:\t{caller}", {"user": u["name"], "caller": caller})


SETTLE_HOOKS: list = []


def settle(world: dict) -> None:
    """Things that happen by themselves as time passes: lockouts, DHCP leases for waiting clients."""
    win = world.get("win")
    if not win:
        return
    pol = win["policy"]
    srcs = lockout_sources(world)
    for u in world["ad"]["users"]:
        key = u["name"].lower()
        mine = [s for s in srcs if s["user"] == key]
        if u.get("locked"):
            if win["clock"] - float(u.get("lockout_time") or 0) >= pol["lockout_duration_min"] * 60 > 0:
                unlock_user(world, key)
                win["relock_after"][key] = win["clock"] + 60
            continue
        if mine and u.get("enabled") and pol["lockout_threshold"] > 0 and win["clock"] >= win["relock_after"].get(key, 0):
            _lock(world, win, u, mine[0])
    dhcp_demand(world)
    from . import windows_boot
    windows_boot.settle_hosts(world)
    for hook in SETTLE_HOOKS:
        hook(world)


# ── DNS ─────────────────────────────────────────────────────────────────────────

def zone(win: dict, name: str) -> dict | None:
    n = (name or "").lower().rstrip(".")
    for k, z in win["dns"]["zones"].items():
        if k.lower() == n:
            return z
    return None


def zone_of(win: dict, fqdn: str) -> tuple[dict | None, str]:
    f = fqdn.lower().rstrip(".")
    best = None
    for k, z in win["dns"]["zones"].items():
        if (f == k.lower() or f.endswith("." + k.lower())) and (best is None or len(k) > len(best[0])):
            best = (k, z)
    if not best:
        return None, f
    rel = "@" if f == best[0].lower() else f[: -(len(best[0]) + 1)]
    return best[1], rel


def stale_dynamic(win: dict, z: dict, rec: dict) -> bool:
    if not rec.get("ts"):
        return False
    age = z.get("aging", {})
    window = (age.get("refresh_h", 168) + age.get("norefresh_h", 168)) * 3600
    return win["clock"] - rec["ts"] > window


def dns_scavenge(win: dict) -> int:
    sc = win["dns"]["scavenging"]
    removed = 0
    if sc["interval_h"] <= 0:
        return 0
    for z in win["dns"]["zones"].values():
        if not z.get("aging", {}).get("enabled") or win["clock"] < z["aging"].get("avail", 0):
            continue
        keep = []
        for r in z["records"]:
            if stale_dynamic(win, z, r):
                removed += 1
            else:
                keep.append(r)
        z["records"] = keep
    sc["last"] = win["clock"]
    return removed


def external_lookup(win: dict, fqdn: str) -> list[dict]:
    """Names outside every zone are resolved through the forwarders (only in labs that model them)."""
    d = win["dns"]
    if "forwarders" not in d or not d.get("recursion", True):
        return []
    ip = d.get("external", {}).get(fqdn.lower().rstrip("."))
    if not ip:
        return []
    up = d.get("upstream", {})
    if any(up.get(f, {}).get("up") for f in d["forwarders"]):
        return [{"name": fqdn.lower().rstrip("."), "type": "A", "data": ip, "ttl": 300}]
    return []


def dns_query(win: dict, fqdn: str, rtype: str = "A", _depth: int = 0) -> list[dict]:
    z, rel = zone_of(win, fqdn)
    if not z:
        return external_lookup(win, fqdn)
    if z.get("type") == "Secondary" and z.get("status") == "expired":
        return []
    out = [r for r in z["records"] if r["name"].lower() == rel and r["type"] in (rtype, "CNAME")]
    res = []
    for r in out:
        if r["type"] == "CNAME" and rtype != "CNAME" and _depth < 5:
            res.append(r)
            res += dns_query(win, r["data"].rstrip("."), rtype, _depth + 1)
        else:
            res.append(r)
    return res


def dns_resolve(win: dict, fqdn: str, rtype: str = "A", use_cache: bool = True) -> tuple[list[dict], bool]:
    """(answers, from_cache). Resolve-DnsName/ping use the client cache; nslookup does not."""
    key = fqdn.lower().rstrip(".")
    cache = win["dns"]["cache"]
    if use_cache and key in cache and cache[key]["exp"] > win["clock"]:
        return [{"name": key, "type": "A", "data": ip, "ttl": int(cache[key]["exp"] - win["clock"])}
                for ip in cache[key]["data"]], True
    ans = dns_query(win, key, rtype)
    if use_cache and ans:
        cache[key] = {"data": [a["data"] for a in ans if a["type"] == "A"], "exp": win["clock"] + 1200}
    return ans, False


# ── DHCP ────────────────────────────────────────────────────────────────────────

def scope_pool(sc: dict) -> list[str]:
    lo, hi = ip_to_int(sc["start"]), ip_to_int(sc["end"])
    excl = []
    for a, b in sc.get("exclusions", []):
        excl.append((ip_to_int(a), ip_to_int(b)))
    res_ips = {r["ip"] for r in sc.get("reservations", [])}
    leased = {ls["ip"] for ls in sc.get("leases", [])}
    out = []
    for n in range(lo, hi + 1):
        ip = int_to_ip(n)
        if any(a <= n <= b for a, b in excl) or ip in leased or ip in res_ips:
            continue
        out.append(ip)
    return out


def scope_stats(sc: dict) -> dict:
    lo, hi = ip_to_int(sc["start"]), ip_to_int(sc["end"])
    total = hi - lo + 1
    excl = 0
    for a, b in sc.get("exclusions", []):
        a, b = max(ip_to_int(a), lo), min(ip_to_int(b), hi)
        if b >= a:
            excl += b - a + 1
    in_use = len(sc.get("leases", [])) + len(sc.get("reservations", []))
    free = max(0, total - excl - in_use)
    usable = max(1, total - excl)
    return {"free": free, "in_use": in_use, "pct": round(100.0 * in_use / usable, 2), "total": total, "excluded": excl}


def dhcp_serving(world: dict) -> tuple[bool, str]:
    d = world["win"]["dhcp"]
    svc = find_service(world, world["computer_name"], "DHCPServer")
    if svc is None or svc["status"] != "running":
        return False, "the DHCP Server service is not running"
    if not d.get("service_aware"):
        return False, "the DHCP service has not re-checked its authorisation in Active Directory (restart the service)"
    return True, ""


def dhcp_demand(world: dict) -> None:
    win = world["win"]
    d = win["dhcp"]
    if not d.get("waiting") or not d.get("authorized"):
        return
    ok, _ = dhcp_serving(world)
    if not ok:
        return
    still = []
    for w in d["waiting"]:
        sc = d["scopes"].get(w["scope"])
        if not sc or sc.get("state") != "Active":
            still.append(w)
            continue
        pool = scope_pool(sc)
        if not pool:
            still.append(w)
            continue
        sc.setdefault("leases", []).append({"ip": pool[0], "name": w["name"], "mac": w["mac"],
                                            "expires": win["clock"] + sc["lease_h"] * 3600})
        d.setdefault("served", []).append(w["name"])
    d["waiting"] = still


# ── Group Policy ────────────────────────────────────────────────────────────────

def _ou_path(dn: str) -> str:
    """CN=PC,OU=Engineering,OU=Workstations,DC=... -> corp.fixitlab.local/Workstations/Engineering ('' container)."""
    parts = [p.strip() for p in dn.split(",")]
    ous = [p[3:] for p in parts if p.upper().startswith("OU=")]
    cn_container = next((p[3:] for p in parts[1:] if p.upper().startswith("CN=")), "")
    path = "/".join(reversed(ous))
    if not ous and cn_container:
        return f"{DOMAIN}/{cn_container}"
    return f"{DOMAIN}/{path}" if path else DOMAIN


def computer_path(win: dict, name: str) -> str:
    c = win["computers"].get(name) or {}
    return _ou_path(c.get("dn", ""))


def containers_chain(path: str) -> list[str]:
    parts = [p for p in path.strip("/").split("/") if p]
    return ["/".join(parts[: i + 1]) for i in range(len(parts))]


def gpo_principals(world: dict, comp: str) -> set[str]:
    c = world["win"]["computers"].get(comp, {})
    return {g.lower() for g in c.get("groups", [])} | {"authenticated users", "domain computers", "everyone", f"{comp.lower()}$"}


def gpo_access(world: dict, gpo: dict, comp: str) -> tuple[bool, str]:
    """(applies, reason) for the computer-side security filter."""
    who = gpo_principals(world, comp)
    perms = gpo.get("permissions", [])
    read = apply = False
    for p in perms:
        if p["principal"].lower() in who:
            lvl = p["level"]
            if lvl in ("GpoApply",):
                read = apply = True
            elif lvl in ("GpoRead",):
                read = True
            elif lvl in ("GpoEdit", "GpoEditDeleteModifySecurity"):
                read = True
    if not (read and apply):
        return False, "Denied (Security)"
    return True, ""


def rsop_for_computer(world: dict, comp: str) -> dict:
    """Computer-configuration RSoP: applied GPOs in order (lowest precedence first), denied list, winning settings."""
    gp = world.get("group_policy", {})
    path = computer_path(world["win"], comp)
    chain = containers_chain(path)
    low = [c.lower() for c in chain]
    blocked_from = 0
    for depth, cont in enumerate(chain):
        for c in gp.get("containers", []):
            if (c.get("path") or "").strip("/").lower() == cont.lower() and c.get("block_inheritance"):
                blocked_from = max(blocked_from, depth)
    normal, enforced, denied = [], [], []
    for g in gp.get("gpos", []):
        links = [l for l in g.get("links", []) if l.strip("/").lower() in low]
        if not links:
            continue
        if g.get("status") != "Enabled":
            denied.append({"name": g["name"], "reason": "Disabled (GPO)"})
            continue
        if g.get("link_enabled") is False:
            denied.append({"name": g["name"], "reason": "Disabled (Link)"})
            continue
        link = links[0]
        depth = low.index(link.strip("/").lower())
        entry = (depth, -int(g.get("link_order", 1)), g, link)
        if not g.get("enforced") and depth < blocked_from:
            denied.append({"name": g["name"], "reason": "Blocked (Inheritance)"})
            continue
        ok, why = gpo_access(world, g, comp)
        if not ok:
            denied.append({"name": g["name"], "reason": why})
            continue
        (enforced if g.get("enforced") else normal).append(entry)
    normal.sort(key=lambda e: (e[0], e[1]))
    enforced.sort(key=lambda e: (e[0], e[1]), reverse=True)
    applied = normal + enforced
    winning: dict[str, dict] = {}
    for _, _, g, link in applied:
        for s in g.get("settings", []):
            if s.get("enabled", True) and s.get("scope", "computer") == "computer":
                winning[s["key"]] = {"value": s["value"], "gpo": g["name"], "link": link, "reg": s.get("reg")}
    return {"computer": comp, "path": path, "applied": [{"name": g["name"], "link": l, "enforced": bool(g.get("enforced")),
                                                          "precedence": i + 1}
                                                         for i, (_, _, g, l) in enumerate(reversed(applied))],
            "denied": denied, "settings": winning}


def gpupdate(world: dict, comp: str) -> None:
    win = world["win"]
    c = win["computers"][comp]
    c["applied"] = rsop_for_computer(world, comp)
    c["applied_at"] = win["clock"]
    # registry-backed policy settings are written to the computer (and removed again when no GPO delivers them any more)
    from . import windows_sys as _ws
    now_keys = []
    for st in c["applied"]["settings"].values():
        reg = st.get("reg")
        if reg:
            val = st["value"]
            if reg.get("type") in ("DWord", "QWord"):
                try:
                    val = int(val)
                except (TypeError, ValueError):
                    pass
            _ws.reg_set(win, comp, reg["path"], reg["name"], val, reg.get("type", "String"))
            now_keys.append([reg["path"], reg["name"]])
    for path, name in c.get("policy_keys", []):
        if [path, name] not in now_keys:
            _ws.reg_delete_value(win, comp, path, name)
    c["policy_keys"] = now_keys


# ── files, shares, ACL ──────────────────────────────────────────────────────────

def norm_principal(p: str) -> str:
    return (p or "").split("\\")[-1].lower()


def token_for(world: dict, sam: str) -> set[str]:
    return user_groups(world, sam) | {"everyone", "authenticated users", sam.lower(), "domain users"}


def ntfs_access(world: dict, sam: str, path: str) -> int:
    """Allowed-bit mask from the ACL on `path`, evaluated in Windows canonical order."""
    acl = world["win"]["acl"].get(path, {"aces": []})
    token = token_for(world, sam)
    aces = [a for a in acl["aces"] if norm_principal(a["principal"]) in token]
    order = sorted(aces, key=lambda a: (a.get("inherited", False), 0 if a["type"] == "Deny" else 1))
    allowed = denied = 0
    for a in order:
        m = RIGHTS.get(a["rights"], 0)
        if a["type"] == "Deny":
            denied |= m & ~allowed
        else:
            allowed |= m & ~denied
    return allowed


def share_access(world: dict, sam: str, share: dict) -> int:
    token = token_for(world, sam)
    allowed = denied = 0
    for a in share["perms"]:
        if norm_principal(a["account"]) in token:
            m = SHARE_RIGHTS.get(a["right"], 0)
            if a["type"] == "Deny":
                denied |= m
            else:
                allowed |= m
    return allowed & ~denied


def effective_access(world: dict, sam: str, share_name: str) -> int:
    sh = world["win"]["shares"].get(share_name)
    if not sh:
        return 0
    return share_access(world, sam, sh) & ntfs_access(world, sam, sh["path"])


# ── firewall / network ─────────────────────────────────────────────────────────

def tcp_test(world: dict, src_host: str, dst_host: str, port: int) -> tuple[bool, str]:
    """Would src_host reach dst_host:port? (firewall rules + listener on the destination)."""
    win = world["win"]
    dst = host_obj(win, dst_host)
    src = host_obj(win, src_host)
    if not dst or not src:
        return False, "name could not be resolved"
    if (host_name(win, dst_host) or "").lower() != world["computer_name"].lower():
        return True, ""  # other hosts are not modelled at port level
    if port == 3389:
        deny = win["registry"].get("HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\fDenyTSConnections", 0)
        ts = find_service(world, world["computer_name"], "TermService")
        if int(deny) == 1 or (ts and ts["status"] != "running"):
            return False, "no listener on the port (Remote Desktop is not enabled / TermService stopped)"
    fw = win["firewall"]
    prof = {"DomainAuthenticated": "Domain"}.get(win["hosts"][world["computer_name"]].get("net_profile", "DomainAuthenticated"), win["hosts"][world["computer_name"]].get("net_profile", "Domain"))
    if not fw["profiles"].get(prof, True):
        return True, ""
    matched = []
    for r in fw["rules"]:
        if not r.get("enabled") or r.get("direction") != "Inbound" or prof not in r.get("profiles", ["Any"]) and "Any" not in r.get("profiles", []):
            continue
        if r.get("protocol", "TCP") != "TCP":
            continue
        lp = str(r.get("local_port", "Any"))
        if lp not in ("Any", str(port)):
            continue
        if not in_cidr(src["ip"], r.get("remote", "Any")):
            continue
        matched.append(r)
    if any(r["action"] == "Block" for r in matched):
        return False, "blocked by a Block rule"
    if any(r["action"] == "Allow" for r in matched):
        return True, ""
    return False, "no inbound Allow rule matches (default inbound action is Block)"


# ── IIS ─────────────────────────────────────────────────────────────────────────

def iis_site(win: dict, name: str) -> dict | None:
    for s in win["iis"]["sites"]:
        if s["name"].lower() == (name or "").lower():
            return s
    return None


def iis_pool(win: dict, name: str) -> dict | None:
    for p in win["iis"]["pools"]:
        if p["name"].lower() == (name or "").lower():
            return p
    return None


def iis_conflict(win: dict, site: dict) -> dict | None:
    for other in win["iis"]["sites"]:
        if other is site or other["state"] != "Started":
            continue
        for b in site["bindings"]:
            for ob in other["bindings"]:
                if (b["protocol"], b["port"], b["host"].lower(), b["ip"]) == (ob["protocol"], ob["port"], ob["host"].lower(), ob["ip"]):
                    return other
    return None


def http_get(world: dict, url: str) -> tuple[int, str]:
    win = world["win"]
    rest = url.split("://", 1)[-1]
    hostport, _, _path = rest.partition("/")
    host, _, port = hostport.partition(":")
    port = int(port or (443 if url.startswith("https") else 80))
    scheme = "https" if url.startswith("https") else "http"
    if host.replace(".", "").isdigit():
        ip = host
    else:
        ans, _ = dns_resolve(win, host)
        ips = [a["data"] for a in ans if a["type"] == "A"]
        if not ips:
            return 0, "The remote name could not be resolved: '%s'" % host
        ip = ips[0]
    if ip != win["hosts"][world["computer_name"]]["ip"]:
        return 200, "(not modelled)"
    ok, why = tcp_test(world, "ADMIN-WS01", world["computer_name"], port) if port == 3389 else (True, "")
    started = [s for s in win["iis"]["sites"] if s["state"] == "Started"]
    best = None
    for s in started:
        for b in s["bindings"]:
            if b["protocol"] == scheme and b["port"] == port and (b["host"] == "" or b["host"].lower() == host.lower()):
                score = 2 if b["host"] else 1
                if best is None or score > best[0]:
                    best = (score, s)
    if not best:
        return 0, "Unable to connect to the remote server"
    pool = iis_pool(win, best[1].get("pool", ""))
    if pool and pool["state"] != "Started":
        return 503, "Service Unavailable"
    return 200, best[1].get("content", best[1]["name"])


# ── event-log / volume helpers ──────────────────────────────────────────────────

def fs_dir_entries(fs: dict, path: str) -> list[tuple[str, dict]]:
    p = path.rstrip("\\") + "\\"
    out = {}
    for k, v in fs.items():
        if k.lower().startswith(p.lower()) and k.lower() != p.lower():
            rest = k[len(p):]
            first = rest.split("\\", 1)[0]
            full = p + first
            if "\\" in rest:
                out.setdefault(first, {"type": "dir", "size": 0, "mtime": v.get("mtime", 0), "path": full})
            else:
                out[first] = dict(v, path=full)
    return sorted(out.items(), key=lambda kv: kv[0].lower())


def fs_find(fs: dict, path: str) -> list[str]:
    """Wildcard match on full paths (case-insensitive)."""
    pat = path.lower()
    return [k for k in fs if fnmatch.fnmatch(k.lower(), pat)]


def volume_free_gb(host: dict, letter: str) -> float:
    for v in host.get("volumes", []):
        if v["letter"].lower() == letter.lower():
            used_files = sum(f.get("size", 0) for p, f in host["fs"].items()
                             if p[:2].lower() == letter.lower() and f.get("type") == "file") / 1e9
            return round(max(0.0, v["size_gb"] - v["base_used_gb"] - used_files), 2)
    return 0.0
