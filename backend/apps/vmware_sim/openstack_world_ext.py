"""More actions for the graded OpenStack world: the day-to-day operator verbs the first ten labs did not need.

Kept beside `openstack_world` (which dispatches to `ACTIONS` here) so each verb is one small function with the same
contract: `fn(state, params, ctx) -> {"ok": bool, "message"|"error": str}`. Every verb is reachable from the
`openstack` CLI (`openstack_cli`) and from the console's Operations page; the grader reads only the resulting state.

Modelled: Neutron network / subnet / router creation and the router admin state, floating-IP release, security groups
added to or removed from a running server, Nova key pairs, Keystone project / user creation and disabling a user.
Not modelled: real key material (a key pair is only a registered name and fingerprint), per-port security groups,
router high availability, password or token handling.
"""

from __future__ import annotations

import ipaddress
from typing import Any

from . import openstack_world as W

DEFAULT_QUOTA = {"instances": 10, "cores": 20, "ram_gb": 50, "volumes": 10, "gigabytes": 1000, "floatingips": 10}


def _flag(p: dict, key: str) -> bool:
    return str(p.get(key, "")).lower() in ("true", "1", "yes")


def a_release_fip(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="delete_floatingip")
    if e:
        return e
    fip = W._fip(state, str(p.get("address") or p.get("floating_ip") or ""), ctx)
    if not fip:
        return W.err("No floating IP with that address or ID exists. (HTTP 404)")
    state["floating_ips"] = [f for f in state["floating_ips"] if f["id"] != fip["id"]]
    return W.ok(f"Released floating IP {fip['address']} back to the pool")


def a_create_keypair(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="os_compute_api:os-keypairs:create")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return W.err("A key pair name is required")
    if any(k["name"] == name for k in state["keypairs"]):
        return W.err(f"Key pair '{name}' already exists. (HTTP 409)")
    state["keypairs"].append({"name": name, "fingerprint": "SHA256:" + W._hex(22), "type": "ssh", "owner": ctx["user"]})
    return W.ok(f"Key pair {name} registered (the simulator keeps only the name and fingerprint, no key material)")


def a_delete_keypair(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="os_compute_api:os-keypairs:delete")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not any(k["name"] == name for k in state["keypairs"]):
        return W.err(f"No keypair with a name or ID of '{name}' exists.")
    state["keypairs"] = [k for k in state["keypairs"] if k["name"] != name]
    return W.ok(f"Deleted key pair {name}")


def a_create_network(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="create_network")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return W.err("A network name is required")
    if any(n["name"] == name and n["project"] == ctx["project"] for n in state["networks"]):
        return W.err(f"Network '{name}' already exists in this project. (HTTP 409)")
    state["networks"].append(W.network(name, ctx["project"], []))
    return W.ok(f"Created network {name} (it has no subnet yet: create one with `openstack subnet create`)")


def a_create_subnet(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="create_subnet")
    if e:
        return e
    nw = W._net(state, str(p.get("network") or ""), ctx)
    if not nw or nw.get("project") != ctx["project"] and not ctx["admin"]:
        return W.err(f"No network with a name or ID of '{p.get('network')}' exists.")
    name = (p.get("name") or "").strip()
    cidr = str(p.get("cidr") or p.get("subnet_range") or "").strip()
    if not name or not cidr:
        return W.err("A subnet name and --subnet-range are required")
    try:
        net = ipaddress.ip_network(cidr, strict=True)
    except ValueError:
        return W.err(f"Invalid input for cidr: '{cidr}' is not a valid CIDR. (HTTP 400)")
    if net.version != 4 or net.prefixlen > 29:
        return W.err("Only IPv4 subnets with a prefix of /29 or larger are modelled. (HTTP 400)")
    if any(s["name"] == name for n in state["networks"] for s in n["subnets"]):
        return W.err(f"Subnet '{name}' already exists. (HTTP 409)")
    for n in state["networks"]:
        for s in n["subnets"]:
            if n["project"] == ctx["project"] and ipaddress.ip_network(s["cidr"]).overlaps(net):
                return W.err(f"Requested subnet with cidr: {cidr} for network: {nw['name']} overlaps with another subnet "
                             f"{s['name']} ({s['cidr']}). (HTTP 400)")
    gw = "auto"
    if p.get("gateway") not in (None, ""):
        gw = None if str(p["gateway"]).lower() == "none" else str(p["gateway"])
    sub = W.subnet(name, cidr, gateway=gw, dhcp=not _flag(p, "no_dhcp"))
    msg = W._gw_conflict(sub, sub["gateway"], sub["pools"])
    if msg:
        return W.err(msg)
    nw["subnets"].append(sub)
    return W.ok(f"Created subnet {name} ({cidr}) on {nw['name']}, gateway {sub['gateway'] or 'none'}")


def a_create_router(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="create_router")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return W.err("A router name is required")
    if any(r["name"] == name and r["project"] == ctx["project"] for r in state["routers"]):
        return W.err(f"Router '{name}' already exists. (HTTP 409)")
    state["routers"].append({"id": W.uuid(), "name": name, "project": ctx["project"], "status": "ACTIVE",
                             "external_network": None, "admin_state": True, "ha": False, "distributed": False,
                             "interfaces": [], "routes": []})
    return W.ok(f"Created router {name} (no gateway and no interfaces yet)")


def a_set_router(state: dict, p: dict, ctx: dict) -> dict:
    e = W.authz(state, ctx, write=True, policy="update_router")
    if e:
        return e
    r = W._router(state, p.get("router") or p.get("name") or "", ctx)
    if not r:
        return W.err(f"No router with a name or ID of '{p.get('router') or p.get('name')}' exists.")
    if _flag(p, "enable") == _flag(p, "disable"):
        return W.err("Specify exactly one of --enable or --disable")
    r["admin_state"] = _flag(p, "enable")
    r["status"] = "ACTIVE" if r["admin_state"] else "DOWN"
    return W.ok(f"Router {r['name']} is now administratively {'up' if r['admin_state'] else 'down'}")


def _server_sg(state: dict, p: dict, ctx: dict, add: bool) -> dict:
    e = W.authz(state, ctx, write=True, policy="os_compute_api:os-security-groups:" + ("add" if add else "remove"))
    if e:
        return e
    inst = W._inst(state, p, ctx)
    if not inst:
        return W.err("No server with a name or ID exists.")
    name = str(p.get("security_group") or p.get("group") or "")
    sg = next((s for s in state["security_groups"] if name in (s["name"], s["id"]) and s["project"] == inst["project"]), None)
    if not sg:
        return W.err(f"No security group with a name or ID of '{name}' exists.")
    have = inst["security_groups"]
    if add:
        if sg["name"] in have:
            return W.err(f"Server {inst['name']} already has security group {sg['name']}. (HTTP 409)")
        have.append(sg["name"])
        return W.ok(f"Added security group {sg['name']} to {inst['name']}")
    if sg["name"] not in have:
        return W.err(f"Security group {sg['name']} is not attached to {inst['name']}. (HTTP 404)")
    have.remove(sg["name"])
    return W.ok(f"Removed security group {sg['name']} from {inst['name']}")


def a_add_server_sg(state: dict, p: dict, ctx: dict) -> dict:
    return _server_sg(state, p, ctx, True)


def a_remove_server_sg(state: dict, p: dict, ctx: dict) -> dict:
    return _server_sg(state, p, ctx, False)


def a_create_project(state: dict, p: dict, ctx: dict) -> dict:
    e = W.need_admin(ctx, "identity:create_project")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return W.err("A project name is required")
    if any(x["name"] == name for x in state["projects"]):
        return W.err(f"Conflict occurred attempting to store project - it is not permitted to have two projects named '{name}'. (HTTP 409)")
    state["projects"].append({"id": W.uuid(), "name": name})
    state["quotas"][name] = dict(DEFAULT_QUOTA)
    return W.ok(f"Created project {name} with the default quotas")


def a_create_user(state: dict, p: dict, ctx: dict) -> dict:
    e = W.need_admin(ctx, "identity:create_user")
    if e:
        return e
    name = (p.get("name") or "").strip()
    if not name:
        return W.err("A user name is required")
    if any(u["name"] == name for u in state["users"]):
        return W.err(f"Conflict occurred attempting to store user - Duplicate entry '{name}'. (HTTP 409)")
    proj = p.get("project") or ""
    if proj and not any(x["name"] == proj for x in state["projects"]):
        return W.err(f"No project with a name or ID of '{proj}' exists.")
    state["users"].append({"name": name, "default_project": proj, "enabled": True})
    return W.ok(f"Created user {name} (it has no role on any project until you grant one)")


def a_set_user(state: dict, p: dict, ctx: dict) -> dict:
    e = W.need_admin(ctx, "identity:update_user")
    if e:
        return e
    user = next((u for u in state["users"] if u["name"] == p.get("user") or u["name"] == p.get("name")), None)
    if not user:
        return W.err(f"No user with a name or ID of '{p.get('user') or p.get('name')}' exists.")
    if _flag(p, "enable") == _flag(p, "disable"):
        return W.err("Specify exactly one of --enable or --disable")
    if user["name"] == "admin" and _flag(p, "disable"):
        return W.err("Refusing to disable the admin account: nobody could administer the cloud. (HTTP 403)")
    user["enabled"] = _flag(p, "enable")
    return W.ok(f"User {user['name']} is now {'enabled' if user['enabled'] else 'disabled'}")


def a_create_flavor(state: dict, p: dict, ctx: dict) -> dict:
    e = W.need_admin(ctx, "os_compute_api:os-flavor-manage:create")
    if e:
        return e
    name = str(p.get("name") or "").strip()
    if not name:
        return W.err("Flavor name is required")
    if W.flavor_of(state, name):
        return W.err(f"Flavor with name {name} already exists. (HTTP 409)")
    try:
        vcpus, ram, disk = int(p.get("vcpus") or 1), int(p.get("ram_gb") or 0), int(p.get("disk_gb") or 0)
    except (TypeError, ValueError):
        return W.err("vCPUs, RAM and disk must be whole numbers (HTTP 400)")
    if vcpus < 1 or ram < 1 or disk < 0:
        return W.err("Invalid input: vCPUs and RAM must be positive (HTTP 400)")
    state["flavors"].append({"name": name, "vcpus": vcpus, "ram_gb": ram, "disk_gb": disk, "properties": {}})
    return W.ok(f"Created flavor {name}")


def a_delete_flavor(state: dict, p: dict, ctx: dict) -> dict:
    e = W.need_admin(ctx, "os_compute_api:os-flavor-manage:delete")
    if e:
        return e
    name = str(p.get("name") or "")
    if not W.flavor_of(state, name):
        return W.err(f"No flavor with a name or ID of '{name}' exists.")
    state["flavors"] = [f for f in state["flavors"] if f["name"] != name]
    return W.ok(f"Deleted flavor {name} (running servers keep the sizes they were built with)")


def a_set_flavor(state: dict, p: dict, ctx: dict) -> dict:
    e = W.need_admin(ctx, "os_compute_api:os-flavor-extra-specs:create")
    if e:
        return e
    flavor = W.flavor_of(state, str(p.get("name") or ""))
    if not flavor:
        return W.err(f"No flavor with a name or ID of '{p.get('name')}' exists.")
    key, eq, value = str(p.get("property") or "").partition("=")
    if not (key and eq and value):
        return W.err("A property in the form key=value is required")
    flavor.setdefault("properties", {})[key.strip()] = value.strip()
    return W.ok(f"Set {key.strip()} on flavor {flavor['name']}")


ACTIONS: dict[str, Any] = {
    "create_flavor": a_create_flavor, "delete_flavor": a_delete_flavor, "set_flavor": a_set_flavor,
    "release_floating_ip": a_release_fip, "create_keypair": a_create_keypair, "delete_keypair": a_delete_keypair,
    "create_network": a_create_network, "create_subnet": a_create_subnet, "create_router": a_create_router,
    "set_router": a_set_router, "add_server_sg": a_add_server_sg, "remove_server_sg": a_remove_server_sg,
    "create_project": a_create_project, "create_user": a_create_user, "set_user": a_set_user,
}
