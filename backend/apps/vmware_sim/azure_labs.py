"""Graded Microsoft Azure labs on the Azure portal engine.

Same contract as `graded_labs` / `datacenter_labs`: a lab is a planted fault in the engine's own resource model plus a
checklist of tasks. Every task is a predicate over engine state (NSG rules, routes, role assignments, app settings,
disk and VM state...), never the legacy `broken` flag. The lab passes only when EVERY task holds AND every constraint
(collateral damage such as opening SSH to the Internet, deleting a disk, or granting Owner) holds. Predicates fail
closed. Family modules register their labs at import time:

    from . import azure_labs as al
    al.LABS.register("az-xyz", title=..., ticket=..., setup=fn(state), tasks=[(id, text, hint, pred)], constraints=[pred])

Everything is a training model, not Azure: prices, metrics and timings are illustrative and every lab states its
simplifications in `limitations`.
"""

from __future__ import annotations

from typing import Any

from . import azure_ops as ops
from . import graded_labs

LABS = graded_labs.LabSet("azure", families=("azure_labs_net", "azure_labs_compute", "azure_labs_ident", "azure_labs_app", "azure_labs_more", "azure_labs_practice"))

RG = "rg-fixitlab-prod"
REGION = "eastus"
ADMIN = "admin@fixitlab.onmicrosoft.com"

LIMITS = ["A training model of the Azure portal and CLI: it was never compared with a real subscription, rule/route evaluation covers the "
          "cases these labs need (no application security groups, BGP, or Azure Firewall policy), changes apply instantly, and prices and metrics "
          "are illustrative."]


def ok(cond: bool, why: str = "") -> tuple[bool, str]:
    return bool(cond), "" if cond else why


# ── world builders ───────────────────────────────────────────────────────────────────────────────────────────────
def reset_world(state: dict) -> None:
    """Replace the generic seeded subscription with an empty, coherent one; each lab then adds only what it needs."""
    for key in ("vms", "disks", "nsgs", "vnets", "public_ips", "load_balancers", "storage_accounts", "key_vaults", "snapshots",
                "route_tables", "vmss", "app_service_plans", "web_apps", "function_apps", "container_apps_envs",
                "container_apps", "vpn_gateways", "firewalls", "cosmos_accounts", "aks_clusters", "sql_servers",
                "activity_log", "events", "az_evidence"):
        state[key] = []
    state["az_ev_seq"] = 0
    state["resource_groups"] = [{"name": RG, "location": REGION, "resources": 0}]
    state["role_assignments"] = [{"id": "ra-admin-owner", "principal": ADMIN, "role": "Owner", "scope": ops.rid_sub()}]
    state["monitor"] = {"action_groups": [], "alert_rules": []}
    state["broken"] = {}
    state["_preset_applied"] = True


def rule(name: str, priority: int, access: str, port: str, source: str = "*", proto: str = "TCP",
         direction: str = "Inbound", destination: str = "*") -> dict:
    return {"name": name, "priority": priority, "direction": direction, "access": access, "protocol": proto,
            "source": source, "destination": destination, "destination_port": port}


def add_nsg(state: dict, name: str, rules: list[dict] | None = None) -> dict:
    nsg = {"id": f"nsg-{name}", "name": name, "resource_group": RG, "location": REGION, "attached_to": [],
           "rules": list(rules or []) + ops.default_rules()}
    state["nsgs"].append(nsg)
    return nsg


def add_vnet(state: dict, name: str, space: str, subnets: list[tuple[str, str, str]]) -> dict:
    v = {"name": name, "resource_group": RG, "location": REGION, "address_space": space, "peerings": [],
         "subnets": [{"name": n, "address_prefix": p, "nsg": nsg, "service_endpoints": [], "route_table": ""} for n, p, nsg in subnets]}
    state["vnets"].append(v)
    return v


def add_disk(state: dict, name: str, size_gb: int, sku: str = "Standard_SSD_LRS", *, attached_to: str | None = None,
             os_disk: bool = False, zone: str | None = None, tags: dict | None = None) -> dict:
    d = {"id": f"disk-{name}", "name": name, "resource_group": RG, "size_gb": size_gb, "sku": sku,
         "state": "Attached" if attached_to else "Unattached", "attached_to": attached_to, "os_disk": os_disk,
         "location": REGION, "zone": zone, "tags": dict(tags or {})}
    state["disks"].append(d)
    return d


def add_vm(state: dict, name: str, ip: str, *, vnet: str, subnet: str, size: str = "Standard_B2s", zone: str | None = None,
           pip: tuple[str, str] | None = None, state_power: str = "running", nic_nsg: str = "", identity: str = "",
           os_gb: int = 30, os_used_gb: float = 6.0, workload: dict | None = None, tags: dict | None = None) -> dict:
    sn = ops.subnet_of(state, vnet, subnet) or {}
    vm = {"id": f"vm-{name}", "name": name, "resource_group": RG, "location": REGION, "size": size, "os": "Ubuntu 22.04 LTS",
          "power_state": state_power, "provisioning_state": "Succeeded", "private_ip": ip, "public_ip": None,
          "vnet": vnet, "subnet": subnet, "nsg": sn.get("nsg", ""), "nic_nsg": nic_nsg, "os_disk": f"{name}_OsDisk",
          "data_disks": [], "data_disk_luns": {}, "_transition": None, "zone": zone, "identity": identity,
          "os_used_gb": os_used_gb, "workload": workload or {}, "tags": dict(tags or {}), "lab_managed": False}
    state["vms"].append(vm)
    add_disk(state, f"{name}_OsDisk", os_gb, "Premium_SSD_LRS", attached_to=name, os_disk=True, zone=zone)
    if pip:
        pname, alloc = pip
        public = f"20.62.{len(state['public_ips']) + 10}.{len(state['public_ips']) + 4}"
        state["public_ips"].append({"id": f"pip-{pname}", "name": pname, "resource_group": RG, "ip": public if state_power != "deallocated" or alloc == "Static" else "",
                                    "sku": "Standard", "allocation": alloc, "attached_to": name})
        vm["public_ip"] = public if state_power != "deallocated" or alloc == "Static" else None
    return vm


def add_storage(state: dict, name: str, *, default_action: str = "Allow", containers: list[str] | None = None,
                shared_key: bool = True) -> dict:
    sa = {"id": f"sa-{name}", "name": name, "resource_group": RG, "location": REGION, "sku": "Standard_LRS", "kind": "StorageV2",
          "access_tier": "Hot", "https_only": True, "network_default_action": default_action, "vnet_rules": [], "ip_rules": [],
          "allow_shared_key_access": shared_key, "allow_blob_public_access": False, "public_network_access": "Enabled",
          "sas_tokens": [], "blob_containers": [{"name": c, "public_access": "None", "blobs": 4} for c in containers or ["data"]]}
    state["storage_accounts"].append(sa)
    return sa


def add_keyvault(state: dict, name: str, *, rbac: bool, secrets: list[str]) -> dict:
    kv = {"id": f"kv-{name}", "name": name, "resource_group": RG, "location": REGION, "sku": "standard",
          "rbac_authorization": rbac, "access_policies": [], "soft_delete": True, "purge_protection": True,
          "secrets": [{"name": s, "enabled": True, "content_type": "text"} for s in secrets], "certificates": []}
    state["key_vaults"].append(kv)
    return kv


def assign(state: dict, principal: str, role: str, scope: str) -> None:
    state["role_assignments"].append({"id": f"ra-{len(state['role_assignments']):02d}-{principal[:6]}", "principal": principal, "role": role, "scope": scope})


def refresh(state: dict) -> None:
    ops.refresh_peerings(state)


# ── shared predicates ────────────────────────────────────────────────────────────────────────────────────────────
def vm_running(name: str):
    def pred(st: dict) -> tuple[bool, str]:
        vm = ops.vm_of(st, name)
        return ok(bool(vm) and vm["power_state"] == "running", f"{name} is {vm['power_state'] if vm else 'missing'}; it must be running")
    return pred


def not_deleted(*names: str):
    def pred(st: dict) -> tuple[bool, str]:
        for n in names:
            if not ops.vm_of(st, n):
                return False, f"{n} was deleted: only the faulted configuration may be changed"
        return True, ""
    return pred


def disks_kept(*names: str):
    def pred(st: dict) -> tuple[bool, str]:
        for n in names:
            if not ops.disk_of(st, n):
                return False, f"disk {n} was deleted: data must be kept"
        return True, ""
    return pred


def rule_exists(nsg: str, name: str, why: str):
    def pred(st: dict) -> tuple[bool, str]:
        n = ops.nsg_of(st, nsg)
        return ok(bool(n) and any(r["name"] == name for r in n["rules"]), why)
    return pred


def evidence_seen(kind: str, why: str, **match: Any):
    def pred(st: dict) -> tuple[bool, str]:
        return ok(bool(ops.evidence(st, kind, **match)), why)
    return pred


def lab_slug_state(state: dict) -> str:
    return state.get("lab_slug") or ""
