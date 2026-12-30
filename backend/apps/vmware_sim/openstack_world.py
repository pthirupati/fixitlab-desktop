"""World model behind the graded OpenStack labs (release modelled: 2024.1 "Caracal").

The legacy console in `openstack_engine` keeps a flat list of resources and lets every action succeed. A graded lab
needs the causal rules a real operator fights with, so this module adds them for sessions with `state["graded"]`:

* Nova: quota check (403 at the API, no instance is created), flavor-vs-image `min_disk`/`min_ram`, a scheduler that
  filters on enabled+up compute services and free vCPU/RAM ("No valid host was found" leaves an instance in ERROR
  that still counts against quota), live migration with a host check.
* Neutron: subnet gateway / DHCP / allocation pools (exhausted pool, gateway/pool conflict), router gateway and
  interfaces, floating IPs that can only be associated through a router that reaches the external network, security
  group rules and an outside-in reachability probe (`probe`) computed from all of it.
* Cinder: create / create-from-snapshot / extend (volume must be `available`) / snapshot (`--force` when in-use).
* Glance: visibility, `shared` images that need members to be added and accepted.
* Keystone: users, roles, per-project assignments; non-admin callers need `member` to write, any role to read.
* Heat: a stack whose parameters are validated against the cloud; failures carry a Heat-style reason.

Everything is an in-memory model. It is NOT a real OpenStack deployment: no hypervisor, no message bus, no real
network path. Each lab lists its simplifications in `limitations`.
"""

from __future__ import annotations

import ipaddress
import random
import time
from typing import Any

RELEASE = "2024.1 (Caracal)"
BASTION_IP = "203.0.113.10"
MGMT_CIDR = "203.0.113.0/24"
VCPU_RATIO = 4.0
PENDING_SECONDS = 3

_HEX = "0123456789abcdef"

FLAVORS = {
    "m1.tiny": {"vcpus": 1, "ram_gb": 1, "disk_gb": 10},
    "m1.small": {"vcpus": 1, "ram_gb": 2, "disk_gb": 20},
    "m1.medium": {"vcpus": 2, "ram_gb": 4, "disk_gb": 40},
    "m1.large": {"vcpus": 4, "ram_gb": 8, "disk_gb": 80},
    "m1.xlarge": {"vcpus": 8, "ram_gb": 16, "disk_gb": 160},
}

# actions this module owns in a graded session
OWNED = {
    "create_instance", "delete_instance", "start_instance", "stop_instance", "reboot_instance", "resize_instance",
    "attach_volume", "detach_volume", "create_volume", "extend_volume", "delete_volume", "create_volume_snapshot",
    "delete_volume_snapshot", "set_subnet", "set_router_gateway", "add_router_interface", "remove_router_interface",
    "allocate_floating_ip", "associate_floating_ip", "disassociate_floating_ip", "create_security_group",
    "add_security_group_rule", "delete_security_group_rule", "set_image", "share_image", "set_image_member_status",
    "role_add", "role_remove", "set_quota", "set_compute_service", "live_migrate", "create_heat_stack",
    "update_heat_stack", "delete_heat_stack", "probe",
    "release_floating_ip", "create_keypair", "delete_keypair", "create_network", "create_subnet", "create_router",
    "set_router", "add_server_sg", "remove_server_sg", "create_project", "create_user", "set_user",
    "create_flavor", "delete_flavor", "set_flavor",
}
REFUSED = {"clear_failure", "inject_failure", "reset_server_state", "reset_state"}


def _hex(n: int) -> str:
    return "".join(random.choice(_HEX) for _ in range(n))


def uuid() -> str:
    return f"{_hex(8)}-{_hex(4)}-{_hex(4)}-{_hex(4)}-{_hex(12)}"


def now_iso(offset: float = 0.0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + offset))


def err(message: str) -> dict:
    return {"ok": False, "error": message}


def ok(message: str, **extra: Any) -> dict:
    return {"ok": True, "message": message, **extra}


# ── world construction ──────────────────────────────────────────────────────

def subnet(name: str, cidr: str, *, gateway: str | None = "auto", dhcp: bool = True,
           pools: list[tuple[str, str]] | None = None) -> dict:
    net = ipaddress.ip_network(cidr)
    gw = str(net.network_address + 1) if gateway == "auto" else gateway
    if pools is None:
        pools = [(str(net.network_address + 10), str(net.network_address + 200))]
    return {"id": uuid(), "name": name, "cidr": cidr, "gateway": gw, "enable_dhcp": dhcp,
            "pools": [{"start": a, "end": b} for a, b in pools]}


def network(name: str, project: str, subnets: list[dict], *, external: bool = False, shared: bool = False) -> dict:
    return {"id": uuid(), "name": name, "project": project, "status": "ACTIVE", "external": external,
            "shared": shared, "subnets": subnets}


def base_world(state: dict) -> None:
    """Replace the demo cloud with a healthy baseline the labs then break. Keeps session/events/v2 containers."""
    prod = "fixitlab-prod"
    ids = {n: uuid() for n in ("fixitlab-prod", "payments", "analytics", "platform", "admin")}
    state["release"] = RELEASE
    state["project"] = {"id": ids[prod], "name": prod, "domain": "Default"}
    state["projects"] = [{"id": i, "name": n} for n, i in ids.items()]
    state["roles"] = ["admin", "member", "reader"]
    state["users"] = [{"name": n, "default_project": p, "enabled": True} for n, p in
                      (("admin", "admin"), ("deploy-bot", "payments"), ("alice", "analytics"),
                       ("platform-svc", "platform"), ("ops-oncall", prod))]
    state["role_assignments"] = [{"user": "admin", "project": "admin", "role": "admin"},
                                 {"user": "admin", "project": prod, "role": "admin"},
                                 {"user": "ops-oncall", "project": prod, "role": "member"},
                                 {"user": "alice", "project": "analytics", "role": "member"},
                                 {"user": "platform-svc", "project": "platform", "role": "member"}]
    big = {"instances": 20, "cores": 80, "ram_gb": 256, "volumes": 20, "gigabytes": 1000, "floatingips": 5}
    state["quotas"] = {n: dict(big) for n in ids}
    state["quotas"][prod] = {"instances": 10, "cores": 40, "ram_gb": 128, "volumes": 10, "gigabytes": 500,
                             "floatingips": 3}
    state["flavors"] = [{"name": k, **v} for k, v in FLAVORS.items()]
    state["hosts"] = [{"name": f"compute-0{i}", "service": "nova-compute", "zone": "nova", "status": "enabled",
                       "state": "up", "disabled_reason": "", "vcpus": 16, "ram_gb": 64} for i in (1, 2, 3)]
    pub = network("public", "admin", [subnet("public-subnet", "172.24.4.0/24", pools=[("172.24.4.100", "172.24.4.200")])],
                  external=True, shared=True)
    state["networks"] = [pub, network("private", prod, [subnet("private-subnet", "10.0.0.0/24")])]
    state["routers"] = [{"id": uuid(), "name": "router1", "project": prod, "status": "ACTIVE",
                         "external_network": "public", "admin_state": True, "ha": False, "distributed": False,
                         "interfaces": [{"subnet": "private-subnet", "ip": "10.0.0.1"}], "routes": []}]
    state["images"] = [
        {"id": uuid(), "name": n, "status": "active", "size_gb": s, "visibility": "public", "owner": "admin",
         "min_disk": d, "min_ram": r, "members": [], "disk_format": "qcow2"}
        for n, s, d, r in (("cirros-0.6.2", 1, 1, 64), ("ubuntu-22.04", 8, 10, 512), ("rhel-9", 10, 10, 1024))]
    state["security_groups"] = [
        {"id": uuid(), "name": "default", "project": prod,
         "rules": [_rule("egress", "any", None, None, "0.0.0.0/0")]},
        {"id": uuid(), "name": "web", "project": prod,
         "rules": [_rule("ingress", "tcp", 80, 80, "0.0.0.0/0"), _rule("ingress", "tcp", 443, 443, "0.0.0.0/0")]},
    ]
    state["keypairs"] = [{"name": "lab-key", "fingerprint": "SHA256:abc123def456", "type": "ssh"}]
    state["floating_ips"] = []
    state["instances"] = []
    state["volumes"] = []
    state["volume_snapshots"] = []
    state["heat_stacks"] = []
    state["probes"] = []
    state["load_balancers"] = []
    state["server_groups"] = []
    state["object_containers"] = []
    state["lab_facts"] = {}
    state["broken"] = {}
    add_instance(state, "web-01", "m1.medium", "ubuntu-22.04", "private", project=prod, host="compute-01",
                 sgs=["web"])
    refresh(state)


def _rule(direction: str, proto: str, lo: int | None, hi: int | None, remote: str) -> dict:
    return {"id": uuid(), "direction": direction, "ethertype": "IPv4", "protocol": proto, "port_min": lo,
            "port_max": hi, "remote": remote}


def add_instance(state: dict, name: str, flavor: str, image: str, net: str, *, project: str, host: str,
                 sgs: list[str] | None = None, ip: str | None = None, status: str = "ACTIVE",
                 created_by: str = "admin", key_name: str = "") -> dict:
    """Seed helper: an instance that is already running (no transition)."""
    nets = _net(state, net, None)
    sub = nets["subnets"][0] if nets else None
    addr = ip or (alloc_ip(state, sub) if sub else None)
    inst = {"id": uuid(), "name": name, "project": project, "status": status, "flavor": flavor, "image": image,
            "network": net, "subnet": sub["name"] if sub else "", "private_ip": addr or "",
            "gateway": sub["gateway"] if sub and sub.get("enable_dhcp") else None,
            "host": host, "power_state": "Running" if status == "ACTIVE" else "NOSTATE",
            "floating_ip": "", "security_groups": sgs or ["default"], "key_name": key_name, "fault": None,
            "created": now_iso(-86400), "created_by": created_by, "power_cycles": 0, "lab_managed": False}
    state["instances"].append(inst)
    return inst


def add_volume(state: dict, name: str, size: int, *, project: str, attach: str | None = None,
               device: str = "/dev/vdb", snapshot: str = "") -> dict:
    vol = {"id": uuid(), "name": name, "project": project, "size_gb": size, "status": "available",
           "attached_to": None, "device": None, "bootable": False, "type": "__DEFAULT__", "source_snapshot": snapshot}
    if attach:
        vol.update(status="in-use", attached_to=attach, device=device)
    state["volumes"].append(vol)
    return vol


def add_snapshot(state: dict, name: str, volume: dict, created: str, **extra: Any) -> dict:
    snap = {"id": uuid(), "name": name, "volume": volume["name"], "volume_id": volume["id"], "size_gb": volume["size_gb"],
            "status": "available", "created": created, "project": volume.get("project"), "seed": True, **extra}
    state["volume_snapshots"].append(snap)
    return snap


# ── lookups and identity ────────────────────────────────────────────────────

def ctx_of(state: dict, p: dict) -> dict:
    user = (p.get("as_user") or "admin").strip()
    proj = (p.get("as_project") or state["project"]["name"]).strip()
    return {"user": user, "project": proj, "admin": user == "admin"}


def _roles(state: dict, user: str, project: str) -> set[str]:
    return {a["role"] for a in state.get("role_assignments", []) if a["user"] == user and a["project"] == project}


def authz(state: dict, ctx: dict, *, write: bool, policy: str = "") -> dict | None:
    """None when allowed, else the HTTP-shaped error a Keystone-scoped caller would see."""
    me = next((u for u in state.get("users", []) if u["name"] == ctx["user"]), None)
    if me is None:
        return err(f"The request you have made requires authentication. (HTTP 401) — unknown user '{ctx['user']}'")
    if not me.get("enabled", True):
        return err(f"The request you have made requires authentication. (HTTP 401): the account of user '{ctx['user']}' is disabled")
    if not any(pr["name"] == ctx["project"] for pr in state.get("projects", [])):
        return err(f"No project with a name or ID of '{ctx['project']}' exists.")
    if ctx["admin"]:
        return None
    roles = _roles(state, ctx["user"], ctx["project"])
    if not roles:
        return err(f"The request you have made requires authentication. (HTTP 401): user '{ctx['user']}' has no role "
                   f"on project '{ctx['project']}'")
    if write and not roles & {"member", "admin"}:
        return err(f"Policy doesn't allow {policy or 'this action'} to be performed. (HTTP 403)")
    return None


def need_admin(ctx: dict, policy: str) -> dict | None:
    return None if ctx["admin"] else err(f"Policy doesn't allow {policy} to be performed. (HTTP 403)")


def _find(items: list[dict], ident: str, ctx: dict, *, key: str = "project") -> dict | None:
    for r in items:
        if r.get("id") == ident and (ctx["admin"] or r.get(key) == ctx["project"]):
            return r
    for r in items:
        if r.get("name") == ident and r.get(key) == ctx["project"]:
            return r
    return None


def _net(state: dict, ident: str, ctx: dict | None) -> dict | None:
    for n in state.get("networks", []):
        if ident in (n["id"], n["name"]) and (ctx is None or ctx["admin"] or n.get("project") == ctx["project"]
                                               or n.get("shared") or n.get("external")):
            return n
    return None


def find_subnet(state: dict, ident: str) -> tuple[dict | None, dict | None]:
    for n in state.get("networks", []):
        for s in n["subnets"]:
            if ident in (s["id"], s["name"]):
                return n, s
    return None, None


def find_image(state: dict, ident: str, ctx: dict) -> dict | None:
    for im in state.get("images", []):
        if ident not in (im["id"], im["name"]):
            continue
        if im.get("visibility") in ("public", "community") or im.get("owner") == ctx["project"] or ctx["admin"] and ident == im["id"]:
            return im
        if any(m["project"] == ctx["project"] and m["status"] == "accepted" for m in im.get("members", [])):
            return im
    return None


def find_host(state: dict, name: str) -> dict | None:
    return next((h for h in state.get("hosts", []) if h["name"] == name), None)


def flavor_of(state: dict, name: str) -> dict | None:
    return next((f for f in state.get("flavors", []) if f["name"] == name), None)


# ── capacity, quota, IPs ────────────────────────────────────────────────────

def _live(inst: dict) -> bool:
    return inst.get("status") != "DELETED"


def host_usage(state: dict, host: str, *, skip: str = "") -> tuple[int, float]:
    cores = ram = 0
    for i in state.get("instances", []):
        if i.get("host") == host and i.get("status") != "ERROR" and i.get("id") != skip:
            fl = flavor_of(state, i["flavor"]) or {}
            cores += fl.get("vcpus", 0)
            ram += fl.get("ram_gb", 0)
    return cores, ram


def schedule(state: dict, flavor: dict, *, skip: str = "", exclude: tuple[str, ...] = ()) -> str | None:
    best, best_free = None, -1.0
    for h in state.get("hosts", []):
        if h["name"] in exclude or h["status"] != "enabled" or h["state"] != "up":
            continue
        cores, ram = host_usage(state, h["name"], skip=skip)
        if cores + flavor["vcpus"] > h["vcpus"] * VCPU_RATIO or ram + flavor["ram_gb"] > h["ram_gb"]:
            continue
        free = h["ram_gb"] - ram
        if free > best_free:
            best, best_free = h["name"], free
    return best


def quota_usage(state: dict, project: str) -> dict:
    cores = ram = n = 0
    for i in state.get("instances", []):
        if i.get("project") == project:
            fl = flavor_of(state, i["flavor"]) or {}
            n += 1
            cores += fl.get("vcpus", 0)
            ram += fl.get("ram_gb", 0)
    vols = [v for v in state.get("volumes", []) if v.get("project") == project]
    return {"instances": n, "cores": cores, "ram_gb": ram, "volumes": len(vols),
            "gigabytes": sum(v["size_gb"] for v in vols) + sum(
                s["size_gb"] for s in state.get("volume_snapshots", []) if s.get("project") == project),
            "floatingips": sum(1 for f in state.get("floating_ips", []) if f.get("project") == project)}


def _over_quota(state: dict, project: str, resource: str, requested: int) -> str | None:
    limit = state.get("quotas", {}).get(project, {}).get(resource)
    used = quota_usage(state, project)[resource]
    if limit is not None and limit >= 0 and used + requested > limit:
        nice = {"ram_gb": "ram"}.get(resource, resource)
        return f"Quota exceeded for {nice}: Requested {requested}, but already used {used} of {limit} {nice}"
    return None


def _used_ips(state: dict, sub: dict) -> set[str]:
    used = {i["private_ip"] for i in state.get("instances", []) if i.get("subnet") == sub["name"] and i.get("private_ip")}
    used |= {x["ip"] for r in state.get("routers", []) for x in r.get("interfaces", []) if x["subnet"] == sub["name"]}
    if sub.get("gateway"):
        used.add(sub["gateway"])
    return used


def alloc_ip(state: dict, sub: dict) -> str | None:
    used = _used_ips(state, sub)
    for pool in sub.get("pools", []):
        cur, end = ipaddress.ip_address(pool["start"]), ipaddress.ip_address(pool["end"])
        while cur <= end:
            if str(cur) not in used:
                return str(cur)
            cur += 1
    return None


def pool_size(sub: dict) -> int:
    return sum(int(ipaddress.ip_address(p["end"])) - int(ipaddress.ip_address(p["start"])) + 1 for p in sub.get("pools", []))


# ── derived views ───────────────────────────────────────────────────────────

def refresh(state: dict) -> None:
    hv = []
    for h in state.get("hosts", []):
        cores, ram = host_usage(state, h["name"])
        vms = sum(1 for i in state["instances"] if i.get("host") == h["name"] and i.get("status") != "ERROR")
        hv.append({"hostname": h["name"], "type": "QEMU", "vcpus_used": cores, "vcpus": h["vcpus"],
                   "ram_used_gb": ram, "ram_gb": h["ram_gb"], "vms": vms,
                   "status": "up" if h["state"] == "up" and h["status"] == "enabled" else
                   ("disabled" if h["status"] == "disabled" else "down"),
                   "disabled_reason": h.get("disabled_reason", "")})
    state["hypervisors"] = hv
    for i in state.get("instances", []):
        fip = next((f for f in state.get("floating_ips", []) if f.get("instance") == i["id"]), None)
        i["floating_ip"] = fip["address"] if fip else ""
    state["quota_usage"] = {p["name"]: quota_usage(state, p["name"]) for p in state.get("projects", [])}
    for im in state.get("images", []):
        im["shared_with"] = [m["project"] for m in im.get("members", [])]


def settle(state: dict) -> bool:
    """Apply finished BUILD / REBOOT / MIGRATING transitions."""
    changed = False
    for inst in state.get("instances", []):
        tr = inst.get("_transition")
        if tr and time.time() - tr.get("started_ts", 0) >= PENDING_SECONDS:
            inst["status"], inst["power_state"] = tr["status"], tr["power_state"]
            if tr.get("fault"):
                inst["fault"] = tr["fault"]
            inst.pop("_transition", None)
            changed = True
    for st in state.get("heat_stacks", []):
        srv = st.get("server")
        if srv and st.get("status") in ("CREATE_COMPLETE", "UPDATE_COMPLETE"):
            inst = next((i for i in state["instances"] if i["id"] == srv), None)
            if inst is None:
                st["status"], st["reason"] = "CHECK_FAILED", "server resource was deleted outside Heat"
    if changed:
        refresh(state)
    return changed


# ── Nova ────────────────────────────────────────────────────────────────────

def _launch(state: dict, ctx: dict, name: str, flavor: str, image: str, net: str, sgs: list[str],
            key_name: str = "") -> tuple[dict | None, str | None]:
    fl = flavor_of(state, flavor)
    if not fl:
        return None, f"No Flavor found for '{flavor}'"
    im = find_image(state, image, ctx)
    if not im:
        return None, f"Image {image} could not be found. (HTTP 404)"
    if im["status"] != "active":
        return None, f"Image {im['name']} is not active. (HTTP 400)"
    if fl["disk_gb"] < im.get("min_disk", 0):
        return None, "Flavor's disk is too small for requested image. (HTTP 400)"
    if fl["ram_gb"] * 1024 < im.get("min_ram", 0):
        return None, "Flavor's memory is too small for requested image. (HTTP 400)"
    nw = _net(state, net, ctx)
    if not nw or nw.get("external") and not ctx["admin"]:
        return None, f"No Network found for '{net}'"
    for g in sgs:
        if not any(s["name"] == g and s.get("project") == ctx["project"] for s in state["security_groups"]):
            return None, f"Security group {g} not found. (HTTP 400)"
    if key_name and not any(k["name"] == key_name for k in state.get("keypairs", [])):
        return None, "Invalid key_name provided. (HTTP 400)"
    for res, req in (("instances", 1), ("cores", fl["vcpus"]), ("ram_gb", fl["ram_gb"])):
        msg = _over_quota(state, ctx["project"], res, req)
        if msg:
            return None, msg + " (HTTP 403)"
    inst = {"id": uuid(), "name": name, "project": ctx["project"], "status": "BUILD", "flavor": flavor,
            "image": im["name"], "network": nw["name"], "subnet": "", "private_ip": "", "gateway": None, "host": "",
            "power_state": "NOSTATE", "floating_ip": "", "security_groups": sgs or ["default"], "key_name": key_name,
            "fault": None, "created": now_iso(), "created_by": ctx["user"], "power_cycles": 0, "lab_managed": True}
    fault = None
    host = schedule(state, fl)
    sub = nw["subnets"][0] if nw["subnets"] else None
    if host is None:
        fault = {"code": 500, "message": "No valid host was found. There are not enough hosts available.",
                 "created": now_iso()}
    else:
        inst["host"] = host
        addr = alloc_ip(state, sub) if sub else None
        if addr is None:
            inst["host"] = ""
            fault = {"code": 500, "message": f"Build of instance {inst['id']} aborted: Failed to allocate the network(s) "
                     f"- no more IP addresses available on network {nw['id']}.", "created": now_iso()}
        else:
            inst.update(subnet=sub["name"], private_ip=addr, gateway=sub["gateway"] if sub.get("enable_dhcp") else None)
    inst["_transition"] = {"started_ts": time.time(), "status": "ERROR" if fault else "ACTIVE",
                           "power_state": "NOSTATE" if fault else "Running", "fault": fault}
    state["instances"].append(inst)
    return inst, None


def _inst(state: dict, p: dict, ctx: dict, *keys: str) -> dict | None:
    ident = next((p.get(k) for k in (*keys, "instance_id", "instance", "name") if p.get(k)), "")
    return _find(state["instances"], str(ident), ctx)


def _vm_state_conflict(inst: dict, op: str) -> dict | None:
    if inst["status"] in ("ERROR", "BUILD"):
        return err(f"Cannot '{op}' instance {inst['id']} while it is in vm_state {inst['status'].lower()} (HTTP 409)")
    return None


def a_create_instance(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="os_compute_api:servers:create")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return err("A server name is required")
    sgs = p.get("security_groups") or ([p["security_group"]] if p.get("security_group") else ["default"])
    inst, msg = _launch(state, ctx, name, p.get("flavor") or "m1.small", p.get("image") or "ubuntu-22.04",
                        p.get("network") or "private", list(sgs), p.get("key_name") or "")
    if msg:
        return err(msg)
    return ok(f"Instance {name} is building", instance=inst)


def a_delete_instance(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="os_compute_api:servers:delete")
    if e:
        return e
    inst = _inst(state, p, ctx)
    if not inst:
        return err("No server with a name or ID exists.")
    for v in state["volumes"]:
        if v.get("attached_to") == inst["id"]:
            v.update(status="available", attached_to=None, device=None)
    for f in state["floating_ips"]:
        if f.get("instance") == inst["id"]:
            f.update(instance=None, status="DOWN")
    state["instances"] = [i for i in state["instances"] if i["id"] != inst["id"]]
    return ok(f"Deleted server {inst['name']}", bridge={"op": "delete"})


def a_power(state: dict, p: dict, ctx: dict, action: str) -> dict:
    e = authz(state, ctx, write=True, policy=f"os_compute_api:servers:{action.split('_')[0]}")
    if e:
        return e
    inst = _inst(state, p, ctx)
    if not inst:
        return err("No server with a name or ID exists.")
    op = action.split("_")[0]
    bad = _vm_state_conflict(inst, op)
    if bad:
        return bad
    if op == "start":
        inst.update(status="ACTIVE", power_state="Running")
        inst["power_cycles"] += 1
    elif op == "stop":
        inst.update(status="SHUTOFF", power_state="Shutdown")
        inst["power_cycles"] += 1
    else:  # hard reboot re-reads the DHCP lease
        inst["power_cycles"] += 1
        _, sub = find_subnet(state, inst.get("subnet", ""))
        if sub:
            inst["gateway"] = sub["gateway"] if sub.get("enable_dhcp") else None
        inst.update(status="REBOOT", power_state="Running")
        inst["_transition"] = {"started_ts": time.time(), "status": "ACTIVE", "power_state": "Running"}
    return ok(f"Server {inst['name']}: {op} accepted", bridge={"op": "restart" if op == "reboot" else op})


def a_resize(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="os_compute_api:servers:resize")
    if e:
        return e
    inst = _inst(state, p, ctx)
    fl = flavor_of(state, p.get("flavor") or "")
    if not inst:
        return err("No server with a name or ID exists.")
    if not fl:
        return err(f"No Flavor found for '{p.get('flavor')}'")
    bad = _vm_state_conflict(inst, "resize")
    if bad:
        return bad
    cores, ram = host_usage(state, inst["host"], skip=inst["id"])
    h = find_host(state, inst["host"]) or {}
    if cores + fl["vcpus"] > h.get("vcpus", 0) * VCPU_RATIO or ram + fl["ram_gb"] > h.get("ram_gb", 0):
        return err("No valid host was found. Resize needs more capacity than host " + inst["host"] + " has free.")
    inst["flavor"] = fl["name"]
    return ok(f"Resized {inst['name']} to {fl['name']}", bridge={"op": "resize", "flavor": fl["name"]})


def a_live_migrate(state: dict, p: dict, ctx: dict) -> dict:
    e = need_admin(ctx, "os_compute_api:os-migrate-server:migrate_live")
    if e:
        return e
    inst = _inst(state, p, ctx)
    if not inst:
        return err("No server with a name or ID exists.")
    if inst["status"] != "ACTIVE":
        return err(f"Cannot 'os-migrateLive' instance {inst['id']} while it is in vm_state {inst['status'].lower()} (HTTP 409)")
    fl = flavor_of(state, inst["flavor"]) or {}
    dest = p.get("host") or ""
    if dest:
        h = find_host(state, dest)
        if not h:
            return err(f"Compute host {dest} could not be found. (HTTP 404)")
        if h["name"] == inst["host"]:
            return err("Cannot live migrate a server to the host it is already on. (HTTP 400)")
        if h["status"] != "enabled" or h["state"] != "up":
            return err(f"Compute service of {dest} is unavailable at this time. (HTTP 400)")
        cores, ram = host_usage(state, dest)
        if cores + fl.get("vcpus", 0) > h["vcpus"] * VCPU_RATIO or ram + fl.get("ram_gb", 0) > h["ram_gb"]:
            return err(f"Unable to migrate {inst['id']} to {dest}: Lack of memory (free {h['ram_gb'] - ram} GB, "
                       f"needs {fl.get('ram_gb')} GB).")
    else:
        dest = schedule(state, fl, skip=inst["id"], exclude=(inst["host"],))
        if not dest:
            return err("No valid host was found. There are not enough hosts available.")
    inst["host"] = dest
    inst["status"], inst["power_state"] = "MIGRATING", "Running"
    inst["_transition"] = {"started_ts": time.time(), "status": "ACTIVE", "power_state": "Running"}
    return ok(f"Live migration of {inst['name']} to {dest} started (no downtime)")


def a_set_compute_service(state: dict, p: dict, ctx: dict) -> dict:
    e = need_admin(ctx, "os_compute_api:os-services:update")
    if e:
        return e
    h = find_host(state, p.get("host") or "")
    if not h or (p.get("service") or "nova-compute") != "nova-compute":
        return err(f"Compute service {p.get('service') or 'nova-compute'} of host {p.get('host')} could not be found. (HTTP 404)")
    if p.get("disable") and p.get("enable"):
        return err("--enable and --disable are mutually exclusive")
    if p.get("disable"):
        h["status"], h["disabled_reason"] = "disabled", str(p.get("reason") or "")
    elif p.get("enable"):
        if p.get("reason"):
            return err("Cannot specify option --disable-reason without --disable specified.")
        h["status"], h["disabled_reason"] = "enabled", ""
    else:
        return err("Specify --enable or --disable")
    return ok(f"nova-compute on {h['name']} is now {h['status']}")


# ── Neutron ─────────────────────────────────────────────────────────────────

def _gw_conflict(sub: dict, gw: str | None, pools: list[dict]) -> str | None:
    net = ipaddress.ip_network(sub["cidr"])
    if gw:
        try:
            g = ipaddress.ip_address(gw)
        except ValueError:
            return f"Invalid input for gateway_ip. Reason: '{gw}' is not a valid IP address."
        if g not in net:
            return f"Gateway ip {gw} is not in subnet {sub['cidr']}. (HTTP 400)"
        for pl in pools:
            if ipaddress.ip_address(pl["start"]) <= g <= ipaddress.ip_address(pl["end"]):
                return (f"Gateway ip {gw} conflicts with allocation pool {pl['start']}-{pl['end']}. (HTTP 409)")
    for pl in pools:
        try:
            a, b = ipaddress.ip_address(pl["start"]), ipaddress.ip_address(pl["end"])
        except ValueError:
            return "Invalid allocation pool address"
        if a not in net or b not in net or a > b:
            return f"Invalid input for allocation_pools. Reason: Start or end IP of pool {pl['start']}-{pl['end']} is outside subnet {sub['cidr']}."
    return None


def a_set_subnet(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="update_subnet")
    if e:
        return e
    nw, sub = find_subnet(state, p.get("subnet") or "")
    if not sub or nw.get("project") not in (ctx["project"], "admin") and not ctx["admin"]:
        return err(f"No subnet with a name or ID of '{p.get('subnet')}' exists.")
    gw, pools = sub["gateway"], list(sub["pools"])
    if "gateway" in p and p["gateway"] not in (None, ""):
        gw = None if str(p["gateway"]).lower() == "none" else str(p["gateway"])
    if p.get("no_allocation_pool") or p.get("allocation_pool") or p.get("pools"):
        pools = [] if p.get("no_allocation_pool") else pools
        spec = p.get("allocation_pool")
        if spec:
            parts = dict(kv.split("=", 1) for kv in str(spec).split(",") if "=" in kv)
            if "start" not in parts or "end" not in parts:
                return err("--allocation-pool needs start=<ip>,end=<ip>")
            pools = pools + [{"start": parts["start"], "end": parts["end"]}]
        for pl in p.get("pools") or []:
            pools.append({"start": str(pl.get("start")), "end": str(pl.get("end"))})
    msg = _gw_conflict(sub, gw, pools)
    if msg:
        return err(msg)
    sub["gateway"], sub["pools"] = gw, pools
    if p.get("dhcp") is not None and p.get("dhcp") != "":
        sub["enable_dhcp"] = str(p["dhcp"]).lower() in ("true", "1", "yes")
    return ok(f"Updated subnet {sub['name']}")


def _router(state: dict, ident: str, ctx: dict) -> dict | None:
    return _find(state["routers"], str(ident), ctx)


def a_set_router_gateway(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="update_router")
    if e:
        return e
    r = _router(state, p.get("router") or p.get("name") or "", ctx)
    if not r:
        return err(f"No router with a name or ID of '{p.get('router') or p.get('name')}' exists.")
    net = (p.get("network") or "").strip()
    if not net:
        r["external_network"] = None
        return ok(f"Router {r['name']} external gateway cleared")
    nw = _net(state, net, ctx)
    if not nw or not nw.get("external"):
        return err(f"Network {net} is not an external network. (HTTP 400)")
    r["external_network"] = nw["name"]
    return ok(f"Router {r['name']} now routes to {nw['name']}")


def a_add_router_interface(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="add_router_interface")
    if e:
        return e
    r = _router(state, p.get("router") or p.get("name") or "", ctx)
    if not r:
        return err("Router not found")
    nw, sub = find_subnet(state, p.get("subnet") or "")
    if not sub or nw.get("project") != ctx["project"] and not ctx["admin"]:
        return err(f"No subnet with a name or ID of '{p.get('subnet')}' exists.")
    if not sub.get("gateway"):
        return err("Bad router request: Subnet for router interface must have a gateway IP. (HTTP 400)")
    if any(x["subnet"] == sub["name"] for rr in state["routers"] for x in rr["interfaces"]):
        return err(f"Router already has a port on subnet {sub['name']}. (HTTP 400)")
    r["interfaces"].append({"subnet": sub["name"], "ip": sub["gateway"]})
    return ok(f"Added subnet {sub['name']} to router {r['name']} at {sub['gateway']}")


def a_remove_router_interface(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="remove_router_interface")
    if e:
        return e
    r = _router(state, p.get("router") or p.get("name") or "", ctx)
    if not r:
        return err("Router not found")
    before = len(r["interfaces"])
    r["interfaces"] = [x for x in r["interfaces"] if p.get("subnet") not in (x["subnet"],)]
    if len(r["interfaces"]) == before:
        return err("Router interface for that subnet not found. (HTTP 404)")
    return ok(f"Removed subnet {p.get('subnet')} from router {r['name']}")


def a_allocate_fip(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="create_floatingip")
    if e:
        return e
    pool = p.get("pool") or p.get("network") or "public"
    nw = _net(state, pool, ctx)
    if not nw or not nw.get("external"):
        return err(f"No external network named '{pool}' was found. (HTTP 404)")
    msg = _over_quota(state, ctx["project"], "floatingips", 1)
    if msg:
        return err("Quota exceeded for resources: ['floatingip']. (HTTP 409)")
    used = {f["address"] for f in state["floating_ips"]}
    cur = ipaddress.ip_address(nw["subnets"][0]["pools"][0]["start"])
    end = ipaddress.ip_address(nw["subnets"][0]["pools"][0]["end"])
    while str(cur) in used and cur <= end:
        cur += 1
    if cur > end:
        return err("No more IP addresses available on network " + nw["id"])
    fip = {"id": uuid(), "address": str(cur), "pool": nw["name"], "status": "DOWN", "instance": None,
           "project": ctx["project"]}
    state["floating_ips"].append(fip)
    return ok(f"Allocated floating IP {fip['address']}", floating_ip=fip)


def _fip(state: dict, ident: str, ctx: dict) -> dict | None:
    return next((f for f in state["floating_ips"] if ident in (f["address"], f["id"]) and
                 (ctx["admin"] or f.get("project") == ctx["project"])), None)


def a_associate_fip(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="update_floatingip")
    if e:
        return e
    fip = _fip(state, str(p.get("address") or p.get("floating_ip") or ""), ctx)
    inst = _inst(state, p, ctx)
    if not fip:
        return err("No floating IP with that address or ID exists. (HTTP 404)")
    if not inst:
        return err("No server with a name or ID exists.")
    if fip.get("instance"):
        return err(f"Cannot associate floating IP {fip['address']}: it is already associated. (HTTP 409)")
    if any(f.get("instance") == inst["id"] for f in state["floating_ips"]):
        return err(f"Server {inst['name']} already has a floating IP on its port. (HTTP 409)")
    if not inst.get("private_ip"):
        return err(f"Server {inst['name']} has no fixed IP to associate. (HTTP 400)")
    reach = [r for r in state["routers"] if r["external_network"] == fip["pool"]
             and any(x["subnet"] == inst["subnet"] for x in r["interfaces"])]
    if not reach:
        return err(f"External network {fip['pool']} is not reachable from subnet {inst['subnet']}. Therefore, cannot "
                   f"associate Port of {inst['name']} with Floating IP {fip['address']}: no router with an external "
                   f"gateway on {fip['pool']} has an interface on that subnet. (HTTP 400)")
    fip.update(instance=inst["id"], status="ACTIVE")
    return ok(f"Associated {fip['address']} with {inst['name']}")


def a_disassociate_fip(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="update_floatingip")
    if e:
        return e
    fip = _fip(state, str(p.get("address") or ""), ctx)
    if not fip:
        return err("No floating IP with that address or ID exists. (HTTP 404)")
    fip.update(instance=None, status="DOWN")
    return ok(f"Disassociated {fip['address']}")


def _sg(state: dict, ident: str, ctx: dict) -> dict | None:
    return _find(state["security_groups"], str(ident), ctx)


def a_create_sg(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="create_security_group")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name or _sg(state, name, ctx):
        return err(f"Security group '{name}' already exists or is empty. (HTTP 409)")
    sg = {"id": uuid(), "name": name, "project": ctx["project"], "rules": [_rule("egress", "any", None, None, "0.0.0.0/0")]}
    state["security_groups"].append(sg)
    return ok(f"Created security group {name}", id=sg["id"])


def a_add_sg_rule(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="create_security_group_rule")
    if e:
        return e
    sg = _sg(state, p.get("name") or p.get("sg_id") or "", ctx)
    if not sg:
        return err("Security group not found")
    proto = str(p.get("protocol") or "tcp").lower()
    if proto in ("any", "none", ""):
        proto = "any"
    lo = hi = None
    if proto in ("tcp", "udp"):
        try:
            lo = int(p.get("port_min") or p.get("port") or 0)
            hi = int(p.get("port_max") or p.get("port") or lo)
        except (TypeError, ValueError):
            return err("Invalid port range. (HTTP 400)")
        if not (1 <= lo <= hi <= 65535):
            return err("Invalid value for port: ports must be 1-65535 and min <= max. (HTTP 400)")
    remote = str(p.get("remote") or "0.0.0.0/0")
    try:
        ipaddress.ip_network(remote, strict=False)
    except ValueError:
        return err(f"Invalid input for remote_ip_prefix: '{remote}' is not a valid CIDR. (HTTP 400)")
    rule = _rule(p.get("direction") or "ingress", proto, lo, hi, remote)
    for r in sg["rules"]:
        if all(r[k] == rule[k] for k in ("direction", "protocol", "port_min", "port_max", "remote")):
            return err(f"Security group rule already exists. Rule id is {r['id']}. (HTTP 409)")
    sg["rules"].append(rule)
    return ok(f"Added rule to {sg['name']}", rule=rule)


def a_delete_sg_rule(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="delete_security_group_rule")
    if e:
        return e
    rid = str(p.get("rule_id") or "")
    for sg in state["security_groups"]:
        if sg.get("project") == ctx["project"] or ctx["admin"]:
            for r in sg["rules"]:
                if r["id"] == rid:
                    sg["rules"].remove(r)
                    return ok(f"Deleted rule {rid}")
    return err(f"No rule with ID '{rid}' exists. (HTTP 404)")


def _sg_allows(state: dict, inst: dict, proto: str, port: int | None, src: str) -> bool:
    s = ipaddress.ip_address(src)
    for gname in inst.get("security_groups", []):
        sg = next((x for x in state["security_groups"] if x["name"] == gname and x.get("project") == inst["project"]), None)
        for r in (sg or {}).get("rules", []):
            if r["direction"] != "ingress" or s not in ipaddress.ip_network(r["remote"], strict=False):
                continue
            if r["protocol"] == "any" or r["protocol"] == proto and (
                    proto == "icmp" or port is not None and r["port_min"] <= port <= r["port_max"]):
                return True
    return False


def reach(state: dict, src: str, dst: str, proto: str, port: int | None) -> tuple[bool, str]:
    """Would a packet from `src` (outside the cloud) reach `dst` on proto/port? Reasons name the layer that drops it."""
    fip = next((f for f in state["floating_ips"] if f["address"] == dst), None)
    if fip is None:
        if any(i.get("private_ip") == dst for i in state["instances"]):
            return False, f"{dst} is a fixed IP on a tenant network: no route from outside, it needs a floating IP"
        return False, f"{dst} is not a floating IP in this cloud"
    inst = next((i for i in state["instances"] if i["id"] == fip.get("instance")), None)
    if inst is None:
        return False, f"floating IP {dst} is not associated with any server"
    if inst["status"] != "ACTIVE":
        return False, f"{inst['name']} is {inst['status']}: nothing answers"
    if not any(r["external_network"] == fip["pool"] and r["admin_state"] and
               any(x["subnet"] == inst["subnet"] for x in r["interfaces"]) for r in state["routers"]):
        return False, (f"no router connects subnet {inst['subnet']} to external network {fip['pool']} "
                       f"(missing external gateway or interface)")
    if not _sg_allows(state, inst, proto, port, src):
        what = "ICMP echo" if proto == "icmp" else f"{proto}/{port}"
        return False, f"security group(s) {','.join(inst['security_groups'])} drop {what} from {src}"
    return True, f"{inst['name']} answered"


def a_probe(state: dict, p: dict, ctx: dict) -> dict:
    proto = str(p.get("protocol") or "tcp").lower()
    port = None if proto == "icmp" else (int(p["port"]) if p.get("port") else 22)
    src = p.get("source") or BASTION_IP
    good, why = reach(state, src, str(p.get("target") or ""), proto, port)
    seq = len(state["probes"]) + 1
    state["probes"].append({"seq": seq, "src": src, "dst": p.get("target"), "protocol": proto, "port": port,
                            "ok": good, "reason": why, "target_instance": next(
                                (i["name"] for i in state["instances"] if i["floating_ip"] == p.get("target")), "")})
    del state["probes"][:-200]
    return {"ok": True, "message": ("reachable: " if good else "NOT reachable: ") + why, "reachable": good}


# ── Cinder ──────────────────────────────────────────────────────────────────

def _vol(state: dict, ident: str, ctx: dict) -> dict | None:
    return _find(state["volumes"], str(ident), ctx)


def _snap(state: dict, ident: str, ctx: dict) -> dict | None:
    return _find(state["volume_snapshots"], str(ident), ctx)


def a_attach(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="os_compute_api:os-volumes-attachments:create")
    if e:
        return e
    vol = _vol(state, p.get("volume_id") or p.get("volume") or p.get("name") or "", ctx)
    inst = _inst(state, p, ctx)
    if not vol:
        return err("Volume not found")
    if not inst:
        return err("No server with a name or ID exists.")
    bad = _vm_state_conflict(inst, "attach_volume")
    if bad:
        return bad
    if vol["status"] != "available":
        return err(f"Invalid volume: Volume {vol['id']} status must be available or downloading to reserve, but the "
                   f"current status is {vol['status']}. (HTTP 400)")
    taken = {v["device"] for v in state["volumes"] if v.get("attached_to") == inst["id"]}
    device = p.get("device") or next(f"/dev/vd{c}" for c in "bcdefgh" if f"/dev/vd{c}" not in taken)
    if device in taken:
        return err(f"Invalid volume: device {device} is already in use on {inst['name']}. (HTTP 409)")
    vol.update(status="in-use", attached_to=inst["id"], device=device)
    return ok(f"Attached {vol['name']} to {inst['name']} at {device}", device=device,
              bridge={"op": "attach", "volume": vol["name"], "size": vol["size_gb"], "device": device})


def a_detach(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="os_compute_api:os-volumes-attachments:delete")
    if e:
        return e
    vol = _vol(state, p.get("volume_id") or p.get("volume") or p.get("name") or "", ctx)
    if not vol:
        return err("Volume not found")
    if vol["status"] != "in-use":
        return err(f"Invalid volume: Volume {vol['id']} status must be in-use to detach, current status is {vol['status']}. (HTTP 400)")
    device = vol["device"]
    vol.update(status="available", attached_to=None, device=None)
    return ok(f"Detached {vol['name']}", bridge={"op": "detach", "device": device})


def a_create_volume(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="volume:create")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return err("A volume name is required")
    snap = None
    if p.get("snapshot"):
        snap = _snap(state, p["snapshot"], ctx)
        if not snap:
            return err(f"Snapshot {p['snapshot']} could not be found. (HTTP 404)")
        if snap["status"] != "available":
            return err("Invalid snapshot: Snapshot status must be available. (HTTP 400)")
    try:
        size = int(p.get("size_gb") or p.get("size") or (snap["size_gb"] if snap else 0))
    except (TypeError, ValueError):
        return err("Invalid size. (HTTP 400)")
    if size < 1:
        return err("--size is required unless --snapshot is given. (HTTP 400)")
    if snap and size < snap["size_gb"]:
        return err(f"Invalid input received: Volume size cannot be smaller than the snapshot size ({snap['size_gb']}G). (HTTP 400)")
    for res, req in (("volumes", 1), ("gigabytes", size)):
        if _over_quota(state, ctx["project"], res, req):
            lim = state["quotas"][ctx["project"]][res]
            return err(f"VolumeSizeExceedsAvailableQuota: Requested volume or snapshot exceeds allowed {res} quota "
                       f"(limit {lim}). (HTTP 413)")
    vol = add_volume(state, name, size, project=ctx["project"], snapshot=snap["id"] if snap else "")
    vol["source_volume"] = snap["volume_id"] if snap else ""
    return ok(f"Created volume {name} ({size} GiB)", volume=vol)


def a_extend(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="volume:extend")
    if e:
        return e
    vol = _vol(state, p.get("volume") or p.get("name") or "", ctx)
    if not vol:
        return err("Volume not found")
    try:
        size = int(p.get("size_gb") or p.get("size") or 0)
    except (TypeError, ValueError):
        return err("Invalid size. (HTTP 400)")
    if vol["status"] != "available":
        return err(f"Invalid volume: Volume status must be available to extend, but it is {vol['status']}. (HTTP 400)")
    if size <= vol["size_gb"]:
        return err("New size for extend must be greater than current size. (HTTP 400)")
    if _over_quota(state, ctx["project"], "gigabytes", size - vol["size_gb"]):
        return err("VolumeSizeExceedsAvailableQuota: Requested volume or snapshot exceeds allowed gigabytes quota. (HTTP 413)")
    vol["size_gb"] = size
    return ok(f"Extended {vol['name']} to {size} GiB (the guest filesystem still has to be grown inside the instance)")


def a_delete_volume(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="volume:delete")
    if e:
        return e
    vol = _vol(state, p.get("volume") or p.get("name") or "", ctx)
    if not vol:
        return err("Volume not found")
    if vol["status"] != "available":
        return err(f"Invalid volume: Volume status must be available or error, but current status is: {vol['status']}. (HTTP 400)")
    if any(s["volume_id"] == vol["id"] for s in state["volume_snapshots"]):
        return err("Invalid volume: Volume still has dependent snapshots. (HTTP 400)")
    state["volumes"] = [v for v in state["volumes"] if v["id"] != vol["id"]]
    return ok(f"Deleted volume {vol['name']}")


def a_snapshot(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="volume:create_snapshot")
    if e:
        return e
    vol = _vol(state, p.get("volume") or "", ctx)
    if not vol:
        return err("Volume not found")
    name = (p.get("snapshot_name") or p.get("name") or "").strip()
    if not name:
        return err("A snapshot name is required")
    if vol["status"] == "in-use" and not str(p.get("force", "")).lower() in ("true", "1", "yes"):
        return err(f"Invalid volume: Volume {vol['id']} status must be available, but current status is: in-use. (HTTP 400)")
    if vol["status"] not in ("available", "in-use"):
        return err(f"Invalid volume: Volume status is {vol['status']}. (HTTP 400)")
    if _over_quota(state, ctx["project"], "gigabytes", vol["size_gb"]):
        return err("SnapshotLimitExceeded: gigabytes quota exceeded. (HTTP 413)")
    snap = add_snapshot(state, name, vol, now_iso())
    snap["seed"] = False
    return ok(f"Created snapshot {name}", snapshot=snap)


def a_delete_snapshot(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="volume:delete_snapshot")
    if e:
        return e
    snap = _snap(state, p.get("snapshot") or p.get("name") or "", ctx)
    if not snap:
        return err("Snapshot not found")
    state["volume_snapshots"] = [s for s in state["volume_snapshots"] if s["id"] != snap["id"]]
    return ok(f"Deleted snapshot {snap['name']}")


# ── Glance ──────────────────────────────────────────────────────────────────

def _image_any(state: dict, ident: str) -> dict | None:
    return next((i for i in state["images"] if ident in (i["id"], i["name"])), None)


def a_set_image(state: dict, p: dict, ctx: dict) -> dict:
    im = _image_any(state, str(p.get("image") or ""))
    if not im or not (ctx["admin"] or im["owner"] == ctx["project"] or im["visibility"] in ("public", "community")):
        return err(f"No image with a name or ID of '{p.get('image')}' exists.")
    if not (ctx["admin"] or im["owner"] == ctx["project"]):
        return err("You are not permitted to modify this image. (HTTP 403)")
    vis = str(p.get("visibility") or "").lower()
    if vis not in ("private", "shared", "public", "community"):
        return err("visibility must be one of private, shared, community, public. (HTTP 400)")
    if vis in ("public",) and not ctx["admin"]:
        return err("You are not authorized to publicize image. (HTTP 403)")
    im["visibility"] = vis
    return ok(f"Image {im['name']} is now {vis}")


def a_share_image(state: dict, p: dict, ctx: dict) -> dict:
    im = _image_any(state, str(p.get("image") or ""))
    if not im or not (ctx["admin"] or im["owner"] == ctx["project"]):
        return err(f"No image with a name or ID of '{p.get('image')}' exists.")
    if im["visibility"] != "shared":
        return err("Only shared images have members. Set the image visibility to shared first. (HTTP 403)")
    proj = next((x for x in state["projects"] if str(p.get("project")) in (x["name"], x["id"])), None)
    if not proj:
        return err(f"No project with a name or ID of '{p.get('project')}' exists.")
    if any(m["project"] == proj["name"] for m in im["members"]):
        return err("Image member already exists. (HTTP 409)")
    im["members"].append({"project": proj["name"], "status": "pending"})
    return ok(f"Shared {im['name']} with {proj['name']} (membership pending until that project accepts)")


def a_member_status(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="modify_member")
    if e:
        return e
    im = _image_any(state, str(p.get("image") or ""))
    status = str(p.get("status") or "").lower()
    if status not in ("accepted", "rejected", "pending"):
        return err("status must be accepted, rejected or pending. (HTTP 400)")
    member = next((m for m in (im or {}).get("members", []) if m["project"] == ctx["project"]), None)
    if im is None or member is None:
        return err(f"Image {p.get('image')} has not been shared with project {ctx['project']}. (HTTP 404)")
    member["status"] = status
    return ok(f"Membership of {ctx['project']} on {im['name']} is {status}")


# ── Keystone / quotas ───────────────────────────────────────────────────────

def a_role(state: dict, p: dict, ctx: dict, add: bool) -> dict:
    e = need_admin(ctx, "identity:create_grant" if add else "identity:revoke_grant")
    if e:
        return e
    user = next((u for u in state["users"] if u["name"] == p.get("user")), None)
    proj = next((x for x in state["projects"] if p.get("project") in (x["name"], x["id"])), None)
    if not user:
        return err(f"No user with a name or ID of '{p.get('user')}' exists.")
    if not proj:
        return err(f"No project with a name or ID of '{p.get('project')}' exists.")
    if p.get("role") not in state["roles"]:
        return err(f"No role with a name or ID of '{p.get('role')}' exists.")
    row = {"user": user["name"], "project": proj["name"], "role": p["role"]}
    if add:
        if row not in state["role_assignments"]:
            state["role_assignments"].append(row)
        return ok(f"Granted {p['role']} to {user['name']} on {proj['name']}")
    if row not in state["role_assignments"]:
        return err(f"Could not find role assignment {p['role']} for {user['name']} on {proj['name']}. (HTTP 404)")
    state["role_assignments"].remove(row)
    return ok(f"Revoked {p['role']} from {user['name']} on {proj['name']}")


def a_set_quota(state: dict, p: dict, ctx: dict) -> dict:
    e = need_admin(ctx, "os_compute_api:os-quota-sets:update")
    if e:
        return e
    proj = next((x for x in state["projects"] if p.get("project") in (x["name"], x["id"])), None)
    if not proj:
        return err(f"No project with a name or ID of '{p.get('project')}' exists.")
    changed = []
    for key in ("instances", "cores", "ram_gb", "volumes", "gigabytes", "floatingips"):
        if p.get(key) not in (None, ""):
            state["quotas"][proj["name"]][key] = int(p[key])
            changed.append(key)
    if not changed:
        return err("No quota value given")
    return ok(f"Updated quota {', '.join(changed)} for {proj['name']}")


# ── Heat ────────────────────────────────────────────────────────────────────

def _stack(state: dict, ident: str, ctx: dict) -> dict | None:
    return _find(state["heat_stacks"], str(ident), ctx)


def _stack_apply(state: dict, ctx: dict, st: dict, verb: str) -> None:
    """(Re)build the stack's single OS::Nova::Server from its parameters and record a Heat-style status."""
    old = st.get("server")
    if old:
        state["instances"] = [i for i in state["instances"] if i["id"] != old]
        for v in state["volumes"]:
            if v.get("attached_to") == old:
                v.update(status="available", attached_to=None, device=None)
        st["server"] = ""
    pr = st["parameters"]
    inst, msg = _launch(state, {**ctx, "project": st["project"]}, f"{st['name']}-web_server", pr.get("flavor", ""),
                        pr.get("image", ""), pr.get("network", "private"), ["default"], pr.get("key_name", ""))
    if msg:
        reason = msg
        for pat, cls in (("No Flavor", "FlavorNotFound"), ("Invalid key_name", "BadRequest"),
                         ("Image", "ImageNotFound"), ("Quota", "OverLimit"), ("No Network", "NetworkNotFound")):
            if msg.startswith(pat):
                reason = f"{cls}: resources.web_server: {msg}"
                break
        st.update(status=f"{verb}_FAILED", reason=f"Resource {verb} failed: {reason}")
        st["resources"] = [{"name": "web_server", "type": "OS::Nova::Server", "status": f"{verb}_FAILED"}]
    else:
        st["server"] = inst["id"]
        st.update(status=f"{verb}_COMPLETE", reason=f"Stack {verb} completed successfully")
        st["resources"] = [{"name": "web_server", "type": "OS::Nova::Server", "status": f"{verb}_COMPLETE"}]
    st["updated"] = now_iso()


def a_create_stack(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="heat:create")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name or _stack(state, name, ctx):
        return err(f"The Stack ({name}) already exists or has no name. (HTTP 409)")
    params = {"image": "ubuntu-22.04", "flavor": "m1.small", "network": "private", "key_name": "lab-key",
              **(p.get("parameters") or {})}
    st = {"id": uuid(), "name": name, "project": ctx["project"], "status": "CREATE_IN_PROGRESS", "reason": "",
          "created": now_iso(), "updated": now_iso(), "parameters": params, "resources": [], "server": ""}
    state["heat_stacks"].append(st)
    _stack_apply(state, ctx, st, "CREATE")
    return ok(f"Stack {name}: {st['status']}") if not st["status"].endswith("FAILED") else {
        "ok": True, "message": f"Stack {name}: {st['status']} — run `openstack stack failures list {name}`"}


def a_update_stack(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="heat:update")
    if e:
        return e
    st = _stack(state, p.get("name") or "", ctx)
    if not st:
        return err("The Stack was not found. (HTTP 404)")
    st["parameters"] = {**st["parameters"], **(p.get("parameters") or {})}
    _stack_apply(state, ctx, st, "UPDATE")
    return {"ok": True, "message": f"Stack {st['name']}: {st['status']}"}


def a_delete_stack(state: dict, p: dict, ctx: dict) -> dict:
    e = authz(state, ctx, write=True, policy="heat:delete")
    if e:
        return e
    st = _stack(state, p.get("name") or "", ctx)
    if not st:
        return err("Stack not found")
    if st.get("server"):
        a_delete_instance(state, {"instance_id": st["server"]}, {**ctx, "admin": True})
    state["heat_stacks"] = [s for s in state["heat_stacks"] if s["id"] != st["id"]]
    return ok(f"Deleted stack {st['name']}")


# ── dispatch ────────────────────────────────────────────────────────────────

def act(state: dict, action: str, p: dict) -> dict | None:
    """Run a graded action; None when this module does not own it (the legacy/v2 handlers apply)."""
    if action in REFUSED:
        from .graded_labs import GRADED_REFUSAL
        return err(GRADED_REFUSAL)
    if action not in OWNED:
        return None
    ctx = ctx_of(state, p)
    e = authz(state, ctx, write=False)
    if e:
        return e
    table = {
        "create_instance": a_create_instance, "delete_instance": a_delete_instance, "resize_instance": a_resize,
        "attach_volume": a_attach, "detach_volume": a_detach, "create_volume": a_create_volume,
        "extend_volume": a_extend, "delete_volume": a_delete_volume, "create_volume_snapshot": a_snapshot,
        "delete_volume_snapshot": a_delete_snapshot, "set_subnet": a_set_subnet,
        "set_router_gateway": a_set_router_gateway, "add_router_interface": a_add_router_interface,
        "remove_router_interface": a_remove_router_interface, "allocate_floating_ip": a_allocate_fip,
        "associate_floating_ip": a_associate_fip, "disassociate_floating_ip": a_disassociate_fip,
        "create_security_group": a_create_sg, "add_security_group_rule": a_add_sg_rule,
        "delete_security_group_rule": a_delete_sg_rule, "set_image": a_set_image, "share_image": a_share_image,
        "set_image_member_status": a_member_status, "set_quota": a_set_quota,
        "set_compute_service": a_set_compute_service, "live_migrate": a_live_migrate,
        "create_heat_stack": a_create_stack, "update_heat_stack": a_update_stack, "delete_heat_stack": a_delete_stack,
        "probe": a_probe,
    }
    from .openstack_world_ext import ACTIONS as EXT
    if action in EXT:
        res = EXT[action](state, p, ctx)
    elif action in ("start_instance", "stop_instance", "reboot_instance"):
        res = a_power(state, p, ctx, action)
    elif action == "role_add":
        res = a_role(state, p, ctx, True)
    elif action == "role_remove":
        res = a_role(state, p, ctx, False)
    else:
        res = table[action](state, p, ctx)
    refresh(state)
    return res
