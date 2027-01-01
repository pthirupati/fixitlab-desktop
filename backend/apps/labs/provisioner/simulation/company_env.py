"""What one technology of an environment can ask about the others.

An environment is one lab session. Each engine keeps its own state; a console or the terminal that depends on another
technology asks here and never reads that engine's state itself. Three rules keep graded labs safe:

- Only an engine that already has state in this environment is read. Nothing is created by asking.
- A machine counts as down only after it *went* down in this environment (``note_changes``, called by ``sim_store``
  on every save). A fault a console was seeded with is not carried into another technology.
- A lookup only answers what the asker does not know itself: local accounts and ``/etc/hosts`` still win.
"""
from __future__ import annotations

import time
import zlib
from contextlib import contextmanager
from contextvars import ContextVar

from . import sim_store
from .sim_graph import MACHINE_KINDS, short_name

LEDGER = "outages"
# What the platforms did to their machines, in order: the guest of a machine (the terminal) applies it.
MACHINE_EVENTS = "machine_events"
MAX_MACHINE_EVENTS = 300
# Engines whose "down" means the machine itself is gone. A Kubernetes node that is NotReady still answers ssh (that is
# how it is repaired), and a backup client or scrape target that is down says nothing about the machine.
POWER_ENGINES = ("vmware", "datacenter", "dcgpu", "aws", "azure", "gcp", "openstack", "baremetal")
_POWER_KINDS = tuple(k for k in MACHINE_KINDS if k not in ("k8s_node", "backup_client"))
# Which physical server of the data center floor each cluster node runs on. Cluster nodes and floor servers have
# different names, so this is the one place that says they are the same hardware.
PLACEMENT = {
    "node1": "db-prod-01", "node2": "app-prod-01", "node3": "gpu-node-01",
    "cp-1": "db-prod-01", "worker-1": "app-prod-01", "worker-2": "gpu-node-01", "gpu-worker-1": "gpu-node-01",
    "gpu-worker-2": "gpu-h100-02",  # racked when the environment's cluster has that node
}


def graded(env_id, engine: str) -> bool:
    return bool(_state(env_id, engine).get("graded"))


def _state(env_id, engine: str) -> dict:
    """The saved state of ``engine`` here, or {}."""
    sim_store._load_engines()
    return (sim_store.load(str(env_id), engine) or {}).get("state") or {}


# ── machines that went down ──────────────────────────────────────────────

def _ledger(env_id) -> dict:
    return sim_store.load(str(env_id), LEDGER) or {}


def note_changes(env_id: str, engine: str, old: dict[str, dict], new: dict[str, dict]) -> bool:
    """Record machines of ``engine`` that went down or were removed while up, and forget those that came back.
    ``old`` and ``new`` are {resource id: row} before and after one save."""
    if engine not in POWER_ENGINES:
        return False
    old, new = _by_machine(old), _by_machine(new)
    _note_machine_events(env_id, engine, old, new)
    ledger = _ledger(env_id)
    before = dict(ledger)
    for ident in set(old) | set(new):
        was, now = old.get(ident), new.get(ident)
        row = now or was
        if row["kind"] not in _POWER_KINDS:
            continue
        went = was is not None and was["status"] != "down" and (now is None or now["status"] == "down")
        unplugged = (was is not None and now is not None and now["status"] != "down"
                     and (was["attrs"] or {}).get("link") is not False and (now["attrs"] or {}).get("link") is False)
        if went or unplugged:
            ledger[ident] = {"engine": engine, "name": row["name"], "ip": str((was["attrs"] or {}).get("ip") or ""),
                             "removed": now is None, "at": (before.get(ident) or {}).get("at") or time.time(),
                             **({"link": True} if unplugged else {})}
        elif now is not None and now["status"] != "down" and (now["attrs"] or {}).get("link") is not False:
            ledger.pop(ident, None)
    if ledger != before:
        sim_store.save(env_id, LEDGER, ledger)
    return ledger != before


def _by_machine(rows: dict[str, dict]) -> dict[str, dict]:
    """The rows keyed by the engine's own id of the machine where it has one, so a rename is not a delete."""
    return {f"{r['engine']}:{r['kind']}:{r['attrs']['uid']}" if r["attrs"].get("uid") else i: r
            for i, r in rows.items()}


def _note_machine_events(env_id, engine: str, old: dict, new: dict) -> None:
    found = []
    gone = {short_name(e.get("name")) for e in outages(env_id) if e.get("removed")}
    for key in list(old) + [k for k in new if k not in old]:
        was, now = old.get(key), new.get(key)
        if (now or was)["kind"] not in _POWER_KINDS:
            continue
        if was is None:
            # A new machine under the name of one that was deleted: it starts from a boot of its own.
            made = {"engine": engine, "name": now["name"], "uid": str(now["attrs"].get("uid") or ""),
                    "ip": str(now["attrs"].get("ip") or "")}
            found.append({**made, "op": "new"})  # monitoring discovers it
            if now["status"] != "down" and short_name(now["name"]) in gone:
                found.append({**made, "op": "boot"})
            continue
        a, b = was["attrs"], (now or was)["attrs"]
        base = {"engine": engine, "name": was["name"], "uid": str(a.get("uid") or ""), "ip": str(a.get("ip") or "")}
        if now is None:
            found.append({**base, "op": "off", "removed": True})
            continue
        # Before any boot of the same save: a restored disk is what the machine then starts from.
        for snap in [s for s in b.get("snapshots") or [] if s not in (a.get("snapshots") or [])]:
            found.append({**base, "op": "snapshot", "snapshot": snap})
        if (b.get("reverts") or 0) > (a.get("reverts") or 0):
            found.append({**base, "op": "revert", "snapshot": b.get("reverted_to")})
        if now["status"] == "down" and was["status"] != "down":
            found.append({**base, "op": "off", "suspended": bool(b.get("suspended"))})
        # A new boot: the platform restarted it, or it runs again after being off (resuming from suspend is not one).
        if now["status"] != "down" and ((b.get("boots") or 0) > (a.get("boots") or 0)
                                        or (was["status"] == "down" and not a.get("suspended"))):
            found.append({**base, "op": "boot"})
        elif now["status"] != "down" and was["status"] == "down":
            found.append({**base, "op": "resume"})
        if (a.get("cpu"), a.get("mem_mb")) != (b.get("cpu"), b.get("mem_mb")) and b.get("cpu") and b.get("mem_mb"):
            found.append({**base, "op": "hardware", "cpu": b["cpu"], "mem_mb": b["mem_mb"]})
        if a.get("ip") and b.get("ip") and a["ip"] != b["ip"]:
            found.append({**base, "op": "ip", "new_ip": str(b["ip"])})
        if (a.get("link") is False) != (b.get("link") is False):
            found.append({**base, "op": "link_down" if b.get("link") is False else "link_up"})
        had_nics, has_nics = dict(a.get("nics") or []), dict(b.get("nics") or [])
        found += [{**base, "op": "nic_remove", "nic": n} for n in had_nics if had_nics[n] != has_nics.get(n)]
        found += [{**base, "op": "nic_add", "nic": n, "nic_ip": str(has_nics[n])}
                  for n in has_nics if has_nics[n] != had_nics.get(n)]
        had, has = dict(a.get("disks") or []), dict(b.get("disks") or [])
        found += [{**base, "op": "disk_add", "disk": d, "size_gb": has[d]} for d in has if d not in had]
        found += [{**base, "op": "disk_remove", "disk": d} for d in had if d not in has]
    add_machine_events(env_id, found)


def add_machine_events(env_id, found: list[dict]) -> None:
    """Append what was done to machines, for their guests to apply."""
    if not found:
        return
    log = sim_store.load(str(env_id), MACHINE_EVENTS) or {"seq": 0, "events": []}
    for event in found:
        log["seq"] += 1
        log["events"].append({**event, "seq": log["seq"], "at": time.time()})
    log["events"] = log["events"][-MAX_MACHINE_EVENTS:]
    sim_store.save(env_id, MACHINE_EVENTS, log)


def machine_events(env_id, after: int = 0) -> list[dict]:
    if not env_id:
        return []
    sim_store._load_engines()
    log = sim_store.load_or_remember(str(env_id), MACHINE_EVENTS, {"seq": 0, "events": []})
    return [e for e in log["events"] if e["seq"] > after]


def forget_engine(env_id, engine: str) -> None:
    """The console's state is gone (lab reset or released): so are the faults it reported."""
    ledger = _ledger(env_id)
    kept = {k: v for k, v in ledger.items() if v.get("engine") != engine}
    if kept != ledger:
        sim_store.save(str(env_id), LEDGER, kept)
    from . import event_bus

    event_bus.forget_source(env_id, engine)


def outages(env_id) -> list[dict]:
    """Machines that went down here: by a platform, by the terminal or by an injected fault."""
    from . import event_bus

    return [*_ledger(env_id).values(), *event_bus.power_outages(env_id)] if env_id else []


def outage(env_id, ref: str) -> dict | None:
    """Why the machine called ``ref`` (host name, FQDN or address) is down here, or None."""
    from .company_machines import canonical

    ref = str(ref or "").strip()
    if not env_id or not ref:
        return None
    name = canonical(ref)
    for entry in outages(env_id):
        if ref == entry.get("ip") or name == canonical(entry.get("name")):
            state = "removed" if entry.get("removed") else "off the network" if entry.get("link") else "down"
            return {**entry, "reason": f"{entry['engine']} reports {entry['name']} {state}"}
    return None


def node_outage(env_id, node: str) -> dict | None:
    """``outage`` for a Kubernetes node: the node itself, or the floor server it runs on."""
    hit = outage(env_id, node)
    if hit:
        return hit
    host = PLACEMENT.get(short_name(node))
    hit = outage(env_id, host) if host else None
    return hit if hit and hit["engine"] == "datacenter" else None


# ── identity: the Windows domain ─────────────────────────────────────────

def directory_user(env_id, name: str) -> dict | None:
    """The Active Directory account called ``name`` (also as CORP\\name or name@domain), with the uid and groups a
    domain-joined Linux server would give it, or None."""
    short = str(name or "").split("\\")[-1].split("@")[0].lower()
    if not env_id or not short or short == "root":
        return None
    world = _state(env_id, "windows").get("world") or {}
    user = next((u for u in (world.get("ad") or {}).get("users") or [] if str(u.get("name", "")).lower() == short), None)
    if not user:
        return None
    groups = [g.lower() for g in user.get("groups") or []] or ["domain users"]
    primary = "domain users" if "domain users" in groups else groups[0]
    return {
        "name": str(user["name"]).lower(), "display": user.get("display") or user["name"],
        "enabled": bool(user.get("enabled", True)), "locked": bool(user.get("locked")),
        "uid": _sssd_id(short), "gid": _sssd_id(primary),
        "group": primary, "groups": [(primary, _sssd_id(primary))] + [(g, _sssd_id(g)) for g in groups if g != primary],
    }


def _sssd_id(name: str) -> int:
    """A stable id in the range SSSD maps domain SIDs into."""
    return 1_800_000_000 + zlib.crc32(name.encode()) % 100_000_000


def passwd_line(user: dict) -> str:
    """The `getent passwd` line SSSD returns for a domain account."""
    return (f"{user['name']}:*:{user['uid']}:{user['gid']}:{user['display']}:"
            f"/home/{user['name']}@corp.fixitlab.local:/bin/bash")


def id_output(user: dict, args: list[str]) -> str:
    """What `id [-u|-g|-G] [-n] USER` prints for a domain account."""
    flags = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))
    named = "n" in flags
    if "u" in flags:
        return user["name"] if named else str(user["uid"])
    if "g" in flags:
        return user["group"] if named else str(user["gid"])
    if "G" in flags:
        return " ".join(n if named else str(i) for n, i in user["groups"])
    groups = ",".join(f"{i}({n})" for n, i in user["groups"])
    return f"uid={user['uid']}({user['name']}) gid={user['gid']}({user['group']}) groups={groups}"


def login_refusal(env_id, name: str) -> str:
    """Why the domain refuses a sign-in of ``name``, or "" (also for a name the domain does not know)."""
    user = directory_user(env_id, name)
    if not user:
        return ""
    if not user["enabled"]:
        return "account disabled in Active Directory"
    return "account locked out in Active Directory" if user["locked"] else ""


# ── DNS: the domain's zones ──────────────────────────────────────────────

def dns_lookup(env_id, name: str) -> str | None:
    """The address the environment's DNS server gives for ``name``: its A and CNAME records, by full or short name."""
    wanted = str(name or "").strip().lower().rstrip(".")
    if not env_id or not wanted:
        return None
    world = _state(env_id, "windows").get("world") or {}
    records: dict[str, tuple[str, str]] = {}
    for rec in world.get("dns_records") or []:  # the DNS manager of the console
        zone = str(rec.get("zone") or "").lower()
        records[f"{str(rec.get('name', '')).lower()}.{zone}"] = (rec.get("type", "A"), str(rec.get("data") or ""))
    zones = ((world.get("win") or {}).get("dns") or {}).get("zones") or {}
    for key, zone in zones.items():  # the zones PowerShell edits
        for rec in zone.get("records") or []:
            fqdn = f"{str(rec.get('name', '')).lower()}.{str(zone.get('name') or key).lower()}"
            records[fqdn] = (rec.get("type", "A"), str(rec.get("data") or ""))
    for _ in range(5):
        hit = records.get(wanted) or (None if "." in wanted else next(
            (v for k, v in records.items() if k.split(".")[0] == wanted), None))
        if not hit:
            from .company_machines import address

            return address(env_id, wanted)
        if hit[0] == "CNAME":
            wanted = hit[1].lower().rstrip(".")
        else:
            return hit[1] if hit[0] == "A" else None
    return None


# ── firewall: the cloud rules in front of a machine ──────────────────────

def _ssh_port_in(low, high) -> bool:
    return int(low or 0) <= 22 <= int(high or 0)


def ssh_firewall(env_id, ip: str) -> str:
    """What in the cloud consoles stops TCP 22 to the instance at ``ip``, or "". Only for practice consoles: a graded
    lab's world is judged by its own checks."""
    if not env_id or not ip:
        return ""
    for engine, check in (("aws", _aws_blocks), ("azure", _azure_blocks), ("gcp", _gcp_blocks),
                          ("openstack", _openstack_blocks)):
        state = _state(env_id, engine)
        if state and not state.get("graded"):
            blocked = check(state, ip)
            if blocked:
                return blocked
    return ""


def _aws_blocks(state: dict, ip: str) -> str:
    instance = next((i for i in state.get("instances") or []
                     if i.get("privateIp") == ip and i.get("state") != "terminated"), None)
    ids = (instance or {}).get("securityGroups") or []
    groups = [g for g in state.get("securityGroups") or [] if g.get("id") in ids]
    for group in groups:
        for rule in group.get("inbound") or []:
            protocol = str(rule.get("protocol", "")).upper()
            if protocol in ("ALL", "-1") or (protocol == "TCP" and _ssh_port_in(rule.get("from"), rule.get("to"))):
                return ""
    if not groups:
        return ""
    return f"no inbound rule for TCP 22 in security group {', '.join(str(g.get('name') or g.get('id')) for g in groups)}"


def _azure_blocks(state: dict, ip: str) -> str:
    vm = next((v for v in state.get("vms") or [] if v.get("private_ip") == ip), None)
    nsg = next((n for n in state.get("nsgs") or [] if vm and n.get("name") == vm.get("nsg")), None)
    if not nsg:
        return ""
    for rule in sorted(nsg.get("rules") or [], key=lambda r: int(r.get("priority") or 0)):
        ports = str(rule.get("destination_port") or "")
        low, _, high = ports.partition("-")
        covers = ports == "*" or (low.isdigit() and _ssh_port_in(low, high if high.isdigit() else low))
        if covers and rule.get("direction") == "Inbound" and str(rule.get("protocol", "")).upper() in ("TCP", "*"):
            if rule.get("access") == "Allow":
                return ""
            return f"rule {rule.get('name')} of network security group {nsg.get('name')} denies TCP 22"
    return ""


def _gcp_blocks(state: dict, ip: str) -> str:
    vm = next((i for i in state.get("instances") or [] if i.get("internal_ip") == ip), None)
    if not vm:
        return ""
    tags = set(vm.get("tags") or [])
    rules = [r for r in state.get("firewall_rules") or []
             if r.get("direction", "INGRESS") == "INGRESS" and r.get("network") in (None, vm.get("network"))
             and (not r.get("target_tags") or tags & set(r["target_tags"])) and not r.get("disabled")
             and _gcp_covers_ssh(r.get("protocols"))]
    for rule in sorted(rules, key=lambda r: (int(r.get("priority") or 1000), r.get("action") != "DENY")):
        if rule.get("action") == "ALLOW":
            return ""
        return f"firewall rule {rule.get('name')} denies TCP 22"
    return ""


def _gcp_covers_ssh(protocols) -> bool:
    for part in str(protocols or "").replace(" ", "").split(","):
        if part in ("all", "tcp"):
            return True
        if part.startswith("tcp:"):
            low, _, high = part[4:].partition("-")
            if low.isdigit() and _ssh_port_in(low, high or low):
                return True
    return False


def _openstack_blocks(state: dict, ip: str) -> str:
    vm = next((i for i in state.get("instances") or [] if i.get("private_ip") == ip), None)
    names = (vm or {}).get("security_groups") or []
    groups = [g for g in state.get("security_groups") or [] if g.get("name") in names or g.get("id") in names]
    if not groups:
        return ""
    for group in groups:
        for rule in group.get("rules") or []:
            if rule.get("direction") == "ingress" and rule.get("protocol") in ("tcp", "any") and (
                    rule.get("port_min") is None or _ssh_port_in(rule["port_min"], rule.get("port_max"))):
                return ""
    return f"no ingress rule for TCP 22 in security group {', '.join(g['name'] for g in groups)}"


sim_store.register(LEDGER, prefix="sim_outages")
sim_store.register(MACHINE_EVENTS, prefix="sim_machine_events")


# ── the one machine behind the lab's terminal ────────────────────────────

_elsewhere: ContextVar[bool] = ContextVar("sim_elsewhere", default=False)


@contextmanager
def another_machine():
    """What is done inside is to machines the lab's terminal does not run on (Terraform removing what it made)."""
    token = _elsewhere.set(True)
    try:
        yield
    finally:
        _elsewhere.reset(token)


def lab_machine(session_id, *refs) -> bool:
    """Whether any of ``refs`` (host name, address, instance id) is the machine the lab's terminal runs on. The older
    console-to-terminal bridges act only for that machine; every other machine is served by the machine events.
    A session with no server of its own (a console alone) has nothing to mistake it for."""
    from .server_identity import get_primary

    if _elsewhere.get():
        return False
    primary = get_primary(str(session_id)) or {}
    tags = primary.get("tags") or {}
    if tags.get("role") != "primary":
        return True
    mine = {short_name(primary.get("hostname") or ""), short_name(tags.get("name") or ""),
            str(tags.get("instance_id") or ""), str(primary.get("primary_ip") or "")} - {""}
    return any(ref and (str(ref) in mine or short_name(str(ref)) in mine) for ref in refs)
