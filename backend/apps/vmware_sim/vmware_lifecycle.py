"""Taking things out of the vCenter inventory: disconnecting and removing a host, deleting a cluster or a distributed
switch. The refusals follow vSphere's: a host leaves only from maintenance mode or when disconnected, and a switch that
machines or VMkernel adapters still use cannot be deleted. A cluster has to be empty here before it can be deleted.

`handle` returns None for anything it does not deal with, and `dirty` in a result means the state must be saved.
"""
from __future__ import annotations

# What may still be done to a host that was disconnected on purpose.
_ON_DISCONNECTED = ("reconnect_host", "remove_host")


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _done(message: str, task: str, target: str) -> dict:
    return {"ok": True, "message": message, "task": task, "target": target, "dirty": True}


def _host(state: dict, payload: dict) -> dict | None:
    wanted = (payload.get("host_id"), payload.get("host_name"))
    return next((h for h in state.get("hosts", []) if h.get("id") == wanted[0] or h.get("name") == wanted[1]), None)


def refusal(state: dict, action: str, payload: dict) -> dict | None:
    """vCenter cannot manage a disconnected host or the machines registered on it."""
    gone = {h.get("id"): h for h in state.get("hosts", []) if h.get("user_disconnected")}
    if not gone or action in _ON_DISCONNECTED or action == "guest_exec":
        return None
    named = {payload.get(k) for k in ("host_id", "host_name", "host", "target_host", "target_host_id")} - {None, ""}
    host = next((h for h in gone.values() if h.get("id") in named or h.get("name") in named), None)
    if host is None:
        vm_refs = {payload.get(k) for k in ("vm_id", "vm_name")} - {None, ""}
        vm = next((v for v in state.get("vms", []) if v.get("id") in vm_refs or v.get("name") in vm_refs), None)
        host = gone.get(vm.get("host_id")) if vm else None
    if host is None:
        return None
    return _err(f"Host {host['name']} is disconnected. Reconnect it first.")


def cluster_members(state: dict, datacenter: dict, cluster: dict) -> list[dict]:
    """The hosts of a cluster. A host of the datacenter that no cluster lists belongs to its first cluster."""
    clusters = datacenter.get("clusters") or []
    listed = {h for c in clusters for h in c.get("hosts") or []}
    first = bool(clusters) and clusters[0] is cluster
    return [h for h in state.get("hosts", [])
            if (h.get("datacenter_id") or "dc-prod") == datacenter.get("id")
            and (h.get("id") in (cluster.get("hosts") or []) or (first and h.get("id") not in listed))]


def _disconnect(state: dict, payload: dict) -> dict:
    host = _host(state, payload)
    if not host:
        return _err("Host not found")
    if host.get("status") != "connected":
        return _err(f"{host['name']} is not connected")
    host.update(status="disconnected", connection_state="disconnected", user_disconnected=True)
    return _done(f"{host['name']} disconnected. Its virtual machines keep running but cannot be managed.", "Disconnect Host", host["name"])


def _reconnect(state: dict, payload: dict) -> dict | None:
    host = _host(state, payload)
    if not host or not host.get("user_disconnected"):
        return None
    host.pop("user_disconnected")
    host.update(status="connected", connection_state="connected")
    return _done(f"{host['name']} reconnected", "Reconnect Host", host["name"])


def _remove_host(state: dict, payload: dict) -> dict:
    host = _host(state, payload)
    if not host:
        return _err("Host not found")
    if len(state["hosts"]) < 2:
        return _err("This is the only host in the inventory; the lab needs one")
    registered = [v for v in state.get("vms", []) if v.get("host_id") == host["id"]]
    if host.get("status") == "connected":
        if not host.get("maintenance"):
            return _err(f"Put {host['name']} into maintenance mode (or disconnect it) before removing it")
        running = [v["name"] for v in registered if v.get("power") == "poweredOn"]
        if running:
            return _err(f"{host['name']} still runs {', '.join(running)}. Migrate or power off the virtual machines first.")
    hid = host["id"]
    state["hosts"] = [h for h in state["hosts"] if h is not host]
    state["vms"] = [v for v in state.get("vms", []) if v.get("host_id") != hid]
    for dc in state.get("datacenters", []):
        for cluster in dc.get("clusters") or []:
            cluster["hosts"] = [h for h in cluster.get("hosts") or [] if h != hid]
    names = {v.get("name") for v in registered}
    ids = {v.get("id") for v in registered}
    for ds in state.get("datastores", []):
        for key in ("hosts", "mounted_hosts"):
            if isinstance(ds.get(key), list):
                ds[key] = [h for h in ds[key] if h != hid]
        if isinstance(ds.get("host_status"), dict):
            ds["host_status"].pop(hid, None)
        if isinstance(ds.get("vms"), list):
            ds["vms"] = [v for v in ds["vms"] if v not in ids and v not in names]
    for switch in state.get("vswitches", []):
        if isinstance(switch.get("hosts"), list):
            switch["hosts"] = [h for h in switch["hosts"] if h != hid]
    vsan = state.get("vsan") or {}
    if vsan.get("disk_groups"):
        vsan["disk_groups"] = [g for g in vsan["disk_groups"] if g.get("host") != host.get("name")]
    state["alarms"] = [a for a in state.get("alarms", []) if a.get("entity") not in names | {host.get("name")}]
    extra = f" and {len(registered)} virtual machine(s) registered on it" if registered else ""
    return _done(f"Removed {host['name']}{extra} from the inventory. Files on shared datastores are kept.", "Remove Host", host["name"])


def _delete_cluster(state: dict, payload: dict) -> dict:
    wanted = (payload.get("cluster_id"), payload.get("name"))
    for dc in state.get("datacenters", []):
        if payload.get("datacenter_id") and dc.get("id") != payload["datacenter_id"]:
            continue
        for cluster in dc.get("clusters") or []:
            if not ((wanted[0] and cluster.get("id") == wanted[0]) or (wanted[1] and cluster.get("name") == wanted[1])):
                continue
            members = cluster_members(state, dc, cluster)
            if members:
                return _err(f"{cluster['name']} still has {', '.join(h['name'] for h in members)}. Remove the hosts first.")
            dc["clusters"] = [c for c in dc["clusters"] if c is not cluster]
            state["resource_pools"] = [p for p in state.get("resource_pools", []) if p.get("parent") != cluster["name"]]
            if state.get("cluster") == cluster["name"]:
                state["cluster"] = next((c["name"] for d in state["datacenters"] for c in d.get("clusters") or []), "")
            return _done(f"Cluster '{cluster['name']}' deleted", "Delete Cluster", cluster["name"])
    return _err("Cluster not found")


def _delete_dvs(state: dict, payload: dict) -> dict | None:
    wanted = (payload.get("vswitch_id") or payload.get("id"), payload.get("name"))
    switch = next((v for v in state.get("vswitches", []) if v.get("id") == wanted[0] or v.get("name") == wanted[1]), None)
    if not switch or switch.get("type") != "distributed":
        return None  # standard switches are the engine's
    name = switch["name"]
    groups = [n for n in state.get("networks", []) if n.get("switch") == name or n.get("name") in (switch.get("portgroups") or [])]
    ids = {n.get("id") for n in groups}
    users = [v["name"] for v in [*state.get("vms", []), *state.get("templates", [])]
             if v.get("network_id") in ids or any(nic.get("network_id") in ids for nic in v.get("nics") or [])]
    if users:
        return _err(f"{name} is in use by {', '.join(users)}. Move their network adapters to another network first.")
    adapters = [f"{h['name']} {k['name']}" for h in state.get("hosts", []) for k in h.get("vmks") or [] if k.get("switch") == name]
    if adapters:
        return _err(f"{name} is in use by VMkernel adapters ({', '.join(adapters)})")
    state["vswitches"] = [v for v in state["vswitches"] if v is not switch]
    state["networks"] = [n for n in state.get("networks", []) if n.get("id") not in ids]
    for host in state.get("hosts", []):
        for nic in host.get("vmnics") or []:
            if nic.get("switch") == name:
                nic["switch"] = ""
    return _done(f"Distributed switch '{name}' and its {len(groups)} port group(s) deleted", "Delete Distributed Switch", name)


HANDLERS = {"disconnect_host": _disconnect, "reconnect_host": _reconnect, "remove_host": _remove_host,
            "delete_cluster": _delete_cluster, "remove_vswitch": _delete_dvs}


def handle(state: dict, action: str, payload: dict) -> dict | None:
    handler = HANDLERS.get(action)
    return handler(state, payload) if handler else None
