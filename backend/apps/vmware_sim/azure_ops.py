"""Azure model used by the graded `az-*` labs: evaluators and operations over the Azure engine state.

Everything here is DERIVED from resource state, never from a "fixed" flag:
  * NSG evaluation (priority order, subnet NSG + NIC NSG, service tags, port ranges),
  * effective routes, next hop, peering state (Connected only when BOTH sides exist), reachability,
  * storage firewall / service endpoint / SAS / shared-key / data-plane RBAC,
  * Key Vault permission model (RBAC vs access policy),
  * Azure RBAC with scope containment and wildcard actions,
  * web/function app health from app settings, metric alert evaluation, illustrative billing.

The operations (`apply`) are only reached for sessions where `state["graded"]` is true, so the behaviour of every
non-graded Azure session (cross-cloud labs, Terraform bridge, legacy labs) is unchanged. All numbers (prices,
metrics) are an illustrative training model, not Azure measurements; each lab states its simplifications.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import random
import time
from typing import Any, Callable

from apps.labs.provisioner.simulation import company_env
from .azure_engine import SUBSCRIPTION_ID as SUB

ADMIN_PRINCIPAL = "admin@fixitlab.onmicrosoft.com"
ADMIN_IP = "203.0.113.25"            # the office address used by the lab scenarios (TEST-NET-3)
LB_PROBE_IP = "168.63.129.16"        # Azure platform address behind the AzureLoadBalancer tag
CLOUD_SHELL_IP = "40.78.229.10"      # Cloud Shell egress: outside every VNet
PRIVATE_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]

VM_PRICE_HR = {  # illustrative USD per hour
    "Standard_B1s": 0.0104, "Standard_B2s": 0.0416, "Standard_B2ms": 0.0832, "Standard_D2s_v5": 0.096,
    "Standard_D4s_v5": 0.192, "Standard_D8s_v5": 0.384, "Standard_E2s_v5": 0.126, "Standard_F2s_v2": 0.085,
}
DISK_PRICE_GB = {"Premium_SSD_LRS": 0.132, "Standard_SSD_LRS": 0.075, "StandardSSD_LRS": 0.075, "Standard_LRS": 0.045}


def rid_sub() -> str:
    return f"/subscriptions/{SUB}"


def rid_rg(rg: str) -> str:
    return f"{rid_sub()}/resourceGroups/{rg}"


def rid(rg: str, provider: str, kind: str, name: str) -> str:
    return f"{rid_rg(rg)}/providers/{provider}/{kind}/{name}"


def _hex(n: int = 8) -> str:
    return "".join(random.choice("0123456789abcdef") for _ in range(n))


def now_iso(offset_s: float = 0.0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + offset_s))


# ── evidence: what the learner looked at (so a task can require diagnosis) ───────────────────────────────────────
def record_evidence(state: dict, kind: str, **fields: Any) -> None:
    if not state.get("graded"):
        return
    seq = int(state.get("az_ev_seq") or 0) + 1
    state["az_ev_seq"] = seq
    ev = state.setdefault("az_evidence", [])
    ev.append({"seq": seq, "kind": kind, **fields})
    del ev[:-200]


def evidence(state: dict, kind: str, **match: Any) -> list[dict]:
    return [e for e in state.get("az_evidence") or []
            if e.get("kind") == kind and all(e.get(k) == v for k, v in match.items())]


def last_seq(state: dict) -> int:
    return int(state.get("az_ev_seq") or 0)


# ── lookups ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _by_name(items: list[dict] | None, name: str) -> dict | None:
    return next((i for i in items or [] if i.get("name") == name), None)


def vm_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("vms"), name)


def nsg_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("nsgs"), name)


def vnet_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("vnets"), name)


def disk_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("disks"), name)


def sa_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("storage_accounts"), name)


def kv_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("key_vaults"), name)


def app_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("web_apps"), name) or _by_name(state.get("function_apps"), name)


def subnet_of(state: dict, vnet: str, subnet: str) -> dict | None:
    v = vnet_of(state, vnet)
    return _by_name((v or {}).get("subnets"), subnet)


def vm_subnet(state: dict, vm: dict) -> dict | None:
    return subnet_of(state, vm.get("vnet") or "", vm.get("subnet") or "")


def last_segment(value: str) -> str:
    return (value or "").rstrip("/").split("/")[-1]


# ── addresses, ports, protocols ──────────────────────────────────────────────────────────────────────────────────
def _spaces(vnet: dict | None) -> list:
    raw = (vnet or {}).get("address_space") or []
    raw = [raw] if isinstance(raw, str) else raw
    out = []
    for r in raw:
        try:
            out.append(ipaddress.ip_network(str(r).strip(), strict=False))
        except ValueError:
            pass
    return out


def in_vnet(state: dict, vnet_name: str, ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in n for n in _spaces(vnet_of(state, vnet_name)))


def connected_peers(state: dict, vnet_name: str) -> list[str]:
    v = vnet_of(state, vnet_name)
    return [p["remote_vnet"] for p in (v or {}).get("peerings") or [] if p.get("state") == "Connected"]


def is_public(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not any(addr in n for n in PRIVATE_NETS) and str(addr) != LB_PROBE_IP


def addr_match(state: dict, spec: Any, ip: str, vnet_name: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    parts = [p.strip() for p in str(spec if spec not in (None, "") else "*").split(",")]
    for part in parts:
        if part in ("*", "Any", "0.0.0.0/0"):
            return True
        if part == "VirtualNetwork":
            if in_vnet(state, vnet_name, ip) or any(in_vnet(state, p, ip) for p in connected_peers(state, vnet_name)):
                return True
        elif part == "Internet":
            if is_public(ip) and not in_vnet(state, vnet_name, ip):
                return True
        elif part == "AzureLoadBalancer":
            if ip == LB_PROBE_IP:
                return True
        else:
            try:
                if addr in ipaddress.ip_network(part, strict=False):
                    return True
            except ValueError:
                pass
    return False


def valid_addr_spec(spec: str) -> bool:
    for part in [p.strip() for p in str(spec).split(",") if p.strip()]:
        if part in ("*", "Any", "Internet", "VirtualNetwork", "AzureLoadBalancer"):
            continue
        try:
            ipaddress.ip_network(part, strict=False)
        except ValueError:
            return False
    return bool(str(spec).strip())


def port_match(spec: Any, port: int | str) -> bool:
    try:
        p = int(port)
    except (TypeError, ValueError):
        return False
    for part in [s.strip() for s in str(spec if spec not in (None, "") else "*").split(",")]:
        if part in ("*", "Any"):
            return True
        if "-" in part:
            lo, _, hi = part.partition("-")
            if lo.strip().isdigit() and hi.strip().isdigit() and int(lo) <= p <= int(hi):
                return True
        elif part.isdigit() and int(part) == p:
            return True
    return False


def valid_port_spec(spec: str) -> bool:
    parts = [s.strip() for s in str(spec).split(",") if s.strip()]
    if not parts:
        return False
    for part in parts:
        if part in ("*", "Any"):
            continue
        lo, sep, hi = part.partition("-")
        if not (lo.isdigit() and 0 <= int(lo) <= 65535):
            return False
        if sep and not (hi.isdigit() and int(lo) <= int(hi) <= 65535):
            return False
    return True


def proto_match(rule_proto: Any, proto: str) -> bool:
    rp = str(rule_proto or "*").lower()
    return rp in ("*", "any") or rp == (proto or "tcp").lower()


# ── network security groups ──────────────────────────────────────────────────────────────────────────────────────
def default_rules() -> list[dict]:
    base = {"protocol": "*", "destination_port": "*", "system": True}
    return [
        {**base, "name": "AllowVnetInBound", "priority": 65000, "direction": "Inbound", "access": "Allow",
         "source": "VirtualNetwork", "destination": "VirtualNetwork"},
        {**base, "name": "AllowAzureLoadBalancerInBound", "priority": 65001, "direction": "Inbound", "access": "Allow",
         "source": "AzureLoadBalancer", "destination": "*"},
        {**base, "name": "DenyAllInBound", "priority": 65500, "direction": "Inbound", "access": "Deny",
         "source": "*", "destination": "*"},
        {**base, "name": "AllowVnetOutBound", "priority": 65000, "direction": "Outbound", "access": "Allow",
         "source": "VirtualNetwork", "destination": "VirtualNetwork"},
        {**base, "name": "AllowInternetOutBound", "priority": 65001, "direction": "Outbound", "access": "Allow",
         "source": "*", "destination": "Internet"},
        {**base, "name": "DenyAllOutBound", "priority": 65500, "direction": "Outbound", "access": "Deny",
         "source": "*", "destination": "*"},
    ]


def rule_decide(state: dict, nsg: dict, direction: str, proto: str, remote_ip: str, port: int,
                vnet_name: str) -> tuple[str, str]:
    rules = sorted((r for r in nsg.get("rules") or [] if (r.get("direction") or "Inbound") == direction),
                   key=lambda r: int(r.get("priority", 65500)))
    for r in rules:
        remote_spec = r.get("source", "*") if direction == "Inbound" else r.get("destination", "*")
        if (proto_match(r.get("protocol"), proto) and addr_match(state, remote_spec, remote_ip, vnet_name)
                and port_match(r.get("destination_port"), port)):
            return r.get("access", "Deny"), r.get("name", "?")
    return "Deny", "(implicit deny)"


def _layers(state: dict, vm: dict, direction: str) -> list[tuple[str, dict]]:
    sn = vm_subnet(state, vm)
    subnet_nsg = nsg_of(state, (sn or {}).get("nsg") or "") if sn else None
    nic_nsg = nsg_of(state, vm.get("nic_nsg") or "")
    layers = []
    if subnet_nsg:
        layers.append(("subnet", subnet_nsg))
    if nic_nsg:
        layers.append(("nic", nic_nsg))
    return layers if direction == "Inbound" else list(reversed(layers))


def ip_flow(state: dict, vm: dict, direction: str, proto: str, remote_ip: str, port: int) -> dict:
    """Azure Network Watcher 'IP flow verify': first deny in the evaluation chain wins."""
    evaluated = []
    for layer, nsg in _layers(state, vm, direction):
        access, rule = rule_decide(state, nsg, direction, proto, remote_ip, port, vm.get("vnet") or "")
        evaluated.append({"layer": layer, "nsg": nsg["name"], "rule": rule, "access": access})
        if access == "Deny":
            return {"access": "Deny", "rule": rule, "nsg": nsg["name"], "layer": layer, "evaluated": evaluated}
    last = evaluated[-1] if evaluated else {"rule": "(no network security group)", "nsg": "", "layer": "none"}
    return {"access": "Allow", "rule": last["rule"], "nsg": last["nsg"], "layer": last["layer"], "evaluated": evaluated}


def vm_reachable_from(state: dict, vm: dict, src_ip: str, port: int, proto: str = "TCP") -> tuple[bool, str]:
    """Would a NEW inbound connection from src_ip reach the VM? (power state + NSG chain; routing is separate.)"""
    if vm.get("power_state") != "running":
        return False, f"{vm['name']} is {vm.get('power_state')}"
    flow = ip_flow(state, vm, "Inbound", proto, src_ip, port)
    if flow["access"] != "Allow":
        return False, f"denied by rule {flow['rule']} in {flow['nsg']} ({flow['layer']} NSG)"
    return True, f"allowed by rule {flow['rule']}"


# ── routing and peering ──────────────────────────────────────────────────────────────────────────────────────────
def refresh_peerings(state: dict) -> None:
    """A peering is Connected only when the remote VNet has a peering back; otherwise it stays Initiated."""
    for v in state.get("vnets") or []:
        for p in v.get("peerings") or []:
            remote = vnet_of(state, p.get("remote_vnet") or "")
            back = any(q.get("remote_vnet") == v["name"] for q in (remote or {}).get("peerings") or [])
            p["state"] = "Connected" if back else "Initiated"


def route_table_of(state: dict, name: str) -> dict | None:
    return _by_name(state.get("route_tables"), name)


def effective_routes(state: dict, vnet_name: str, subnet_name: str) -> list[dict]:
    routes: list[dict] = []
    v = vnet_of(state, vnet_name)
    for n in _spaces(v):
        routes.append({"prefix": str(n), "source": "Default", "next_hop_type": "VnetLocal", "next_hop_ip": "", "name": "", "state": "Active"})
    for peer in connected_peers(state, vnet_name):
        for n in _spaces(vnet_of(state, peer)):
            routes.append({"prefix": str(n), "source": "Default", "next_hop_type": "VNetPeering", "next_hop_ip": "", "name": peer, "state": "Active"})
    routes.append({"prefix": "0.0.0.0/0", "source": "Default", "next_hop_type": "Internet", "next_hop_ip": "", "name": "", "state": "Active"})
    sn = subnet_of(state, vnet_name, subnet_name)
    rt = route_table_of(state, (sn or {}).get("route_table") or "")
    for r in (rt or {}).get("routes") or []:
        try:
            pfx = str(ipaddress.ip_network(r["prefix"], strict=False))
        except (ValueError, KeyError):
            continue
        for d in routes:
            if d["source"] == "Default" and d["prefix"] == pfx:
                d["state"] = "Invalid"
        routes.append({"prefix": pfx, "source": "User", "next_hop_type": r.get("next_hop_type", "None"),
                       "next_hop_ip": r.get("next_hop_ip", ""), "name": r.get("name", ""), "state": "Active"})
    return routes


def next_hop(state: dict, vnet_name: str, subnet_name: str, dest_ip: str) -> dict | None:
    try:
        dst = ipaddress.ip_address(dest_ip)
    except ValueError:
        return None
    best, best_key = None, None
    for r in effective_routes(state, vnet_name, subnet_name):
        if r["state"] != "Active":
            continue
        net = ipaddress.ip_network(r["prefix"], strict=False)
        if dst not in net:
            continue
        key = (-net.prefixlen, 0 if r["source"] == "User" else 1)
        if best is None or key < best_key:
            best, best_key = r, key
    return best


def forward_ok(state: dict, vm: dict, dest_ip: str) -> tuple[bool, str]:
    hop = next_hop(state, vm.get("vnet") or "", vm.get("subnet") or "", dest_ip)
    if hop is None:
        return False, f"no route to {dest_ip}"
    label = f"route {hop['name'] or hop['prefix']} ({hop['source']}, next hop {hop['next_hop_type']})"
    if hop["next_hop_type"] == "None":
        return False, f"{label} drops the traffic (black hole)"
    private = not is_public(dest_ip)
    if hop["next_hop_type"] == "Internet" and private:
        return False, f"{label}: a private address {dest_ip} is not routable through the Internet next hop"
    return True, label


def connection_test(state: dict, src_name: str, dst: str, port: int, proto: str = "TCP") -> dict:
    """Network Watcher connection troubleshoot between two lab VMs (or a VM and a private IP)."""
    src = vm_of(state, src_name)
    if not src:
        return {"reachable": False, "reason": f"source VM {src_name} not found", "steps": []}
    dst_vm = vm_of(state, dst) or next((v for v in state.get("vms") or [] if v.get("private_ip") == dst), None)
    dst_ip = dst_vm["private_ip"] if dst_vm else dst
    steps: list[str] = []
    if src.get("power_state") != "running":
        return {"reachable": False, "reason": f"{src_name} is {src.get('power_state')}", "steps": steps}
    out = ip_flow(state, src, "Outbound", proto, dst_ip, port)
    steps.append(f"outbound {out['access']} ({out['rule']})")
    if out["access"] != "Allow":
        return {"reachable": False, "reason": f"outbound denied by {out['rule']} in {out['nsg']}", "steps": steps}
    ok, why = forward_ok(state, src, dst_ip)
    steps.append(f"route out: {why}")
    if not ok:
        return {"reachable": False, "reason": why, "steps": steps}
    if not dst_vm:
        return {"reachable": True, "reason": "route exists; destination is not a lab VM", "steps": steps}
    if dst_vm.get("power_state") != "running":
        return {"reachable": False, "reason": f"{dst_vm['name']} is {dst_vm.get('power_state')}", "steps": steps}
    ok, why = forward_ok(state, dst_vm, src["private_ip"])
    steps.append(f"route back: {why}")
    if not ok:
        return {"reachable": False, "reason": f"return path: {why}", "steps": steps}
    inb = ip_flow(state, dst_vm, "Inbound", proto, src["private_ip"], port)
    steps.append(f"inbound {inb['access']} ({inb['rule']})")
    if inb["access"] != "Allow":
        return {"reachable": False, "reason": f"inbound denied by {inb['rule']} in {inb['nsg']} ({inb['layer']})", "steps": steps}
    return {"reachable": True, "reason": "connection succeeded", "steps": steps}


# ── RBAC ─────────────────────────────────────────────────────────────────────────────────────────────────────────
ROLE_DEFS: dict[str, dict[str, list[str]]] = {
    "Owner": {"actions": ["*"], "notActions": [], "dataActions": [], "notDataActions": []},
    "Contributor": {"actions": ["*"], "dataActions": [], "notDataActions": [],
                    "notActions": ["Microsoft.Authorization/*/Delete", "Microsoft.Authorization/*/Write",
                                   "Microsoft.Authorization/elevateAccess/Action"]},
    "Reader": {"actions": ["*/read"], "notActions": [], "dataActions": [], "notDataActions": []},
    "User Access Administrator": {"actions": ["*/read", "Microsoft.Authorization/*"], "notActions": [],
                                  "dataActions": [], "notDataActions": []},
    "Virtual Machine Contributor": {
        "actions": ["Microsoft.Compute/virtualMachines/*", "Microsoft.Compute/disks/*", "Microsoft.Compute/snapshots/*",
                    "Microsoft.Network/networkInterfaces/*", "Microsoft.Network/publicIPAddresses/read",
                    "Microsoft.Network/virtualNetworks/read", "Microsoft.Network/networkSecurityGroups/join/action",
                    "Microsoft.Authorization/*/read", "Microsoft.Resources/subscriptions/resourceGroups/read"],
        "notActions": [], "dataActions": [], "notDataActions": []},
    "Network Contributor": {"actions": ["Microsoft.Network/*", "Microsoft.Authorization/*/read"], "notActions": [],
                            "dataActions": [], "notDataActions": []},
    "Monitoring Contributor": {"actions": ["Microsoft.Insights/*", "*/read"], "notActions": [], "dataActions": [], "notDataActions": []},
    "Website Contributor": {"actions": ["Microsoft.Web/sites/*", "Microsoft.Web/serverFarms/read", "*/read"],
                            "notActions": [], "dataActions": [], "notDataActions": []},
    "Storage Blob Data Reader": {
        "actions": ["Microsoft.Storage/storageAccounts/blobServices/containers/read"], "notActions": [],
        "dataActions": ["Microsoft.Storage/storageAccounts/blobServices/containers/read",
                        "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read"], "notDataActions": []},
    "Storage Blob Data Contributor": {
        "actions": ["Microsoft.Storage/storageAccounts/blobServices/containers/*"], "notActions": [],
        "dataActions": ["Microsoft.Storage/storageAccounts/blobServices/containers/*"], "notDataActions": []},
    "Storage Blob Data Owner": {"actions": ["Microsoft.Storage/storageAccounts/blobServices/containers/*"],
                                "notActions": [], "dataActions": ["Microsoft.Storage/storageAccounts/blobServices/containers/*"],
                                "notDataActions": []},
    "Key Vault Secrets User": {
        "actions": ["Microsoft.KeyVault/vaults/*/read"], "notActions": [],
        "dataActions": ["Microsoft.KeyVault/vaults/secrets/getSecret/action",
                        "Microsoft.KeyVault/vaults/secrets/readMetadata/action"], "notDataActions": []},
    "Key Vault Secrets Officer": {"actions": ["Microsoft.KeyVault/vaults/*/read"], "notActions": [],
                                  "dataActions": ["Microsoft.KeyVault/vaults/secrets/*"], "notDataActions": []},
    "Key Vault Reader": {"actions": ["Microsoft.KeyVault/*/read"], "notActions": [], "dataActions": [], "notDataActions": []},
    "Key Vault Administrator": {"actions": ["Microsoft.KeyVault/*"], "notActions": [],
                                "dataActions": ["Microsoft.KeyVault/vaults/*"], "notDataActions": []},
}
PRIVILEGED_ROLES = ("Owner", "Contributor", "User Access Administrator", "Key Vault Administrator", "Storage Blob Data Owner")


def scope_contains(parent: str, child: str) -> bool:
    p, c = (parent or "").rstrip("/").lower(), (child or "").rstrip("/").lower()
    return bool(p) and (c == p or c.startswith(p + "/"))


def _matches(patterns: list[str], op: str) -> bool:
    return any(fnmatch.fnmatchcase(op.lower(), pat.lower()) for pat in patterns)


def role_grants(role: str, op: str, data: bool) -> bool:
    d = ROLE_DEFS.get(role)
    if not d:
        return False
    allow, deny = (d["dataActions"], d["notDataActions"]) if data else (d["actions"], d["notActions"])
    return _matches(allow, op) and not _matches(deny, op)


def rbac_check(state: dict, principal: str, op: str, scope: str, data: bool = False) -> tuple[bool, dict | None]:
    for ra in state.get("role_assignments") or []:
        if ra.get("principal") == principal and scope_contains(ra.get("scope", ""), scope) and role_grants(ra.get("role", ""), op, data):
            return True, ra
    return False, None


def vm_scope(state: dict, vm: dict) -> str:
    return rid(vm.get("resource_group") or "", "Microsoft.Compute", "virtualMachines", vm["name"])


def valid_scope(state: dict, scope: str) -> str | None:
    """Return an error message when the scope is not a real scope in this subscription."""
    s = (scope or "").rstrip("/")
    if not s.lower().startswith(rid_sub().lower()):
        return f"The scope '{scope}' is not in subscription {SUB}."
    rest = s[len(rid_sub()):].strip("/").split("/")
    if rest == [""]:
        return None
    if rest[0].lower() != "resourcegroups" or len(rest) < 2:
        return f"The scope '{scope}' is not a valid scope."
    rgs = {g["name"].lower() for g in state.get("resource_groups") or []}
    if rest[1].lower() not in rgs:
        return f"ResourceGroupNotFound: Resource group '{rest[1]}' could not be found."
    return None


# ── storage ──────────────────────────────────────────────────────────────────────────────────────────────────────
BLOB_DATA = {"read": "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read",
             "list": "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read",
             "write": "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write",
             "delete": "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/delete"}
SAS_LETTER = {"read": "r", "list": "l", "write": "w", "delete": "d"}


def storage_network_allows(state: dict, sa: dict, source: dict) -> tuple[bool, str]:
    if sa.get("public_network_access") == "Disabled":
        return False, "public network access is disabled on the account"
    if (sa.get("network_default_action") or "Allow") == "Allow":
        return True, "default action is Allow"
    if source.get("vm"):
        vm = vm_of(state, source["vm"])
        if not vm:
            return False, "source VM not found"
        sn = vm_subnet(state, vm)
        listed = any(r.get("vnet") == vm.get("vnet") and r.get("subnet") == vm.get("subnet") for r in sa.get("vnet_rules") or [])
        if listed and "Microsoft.Storage" in ((sn or {}).get("service_endpoints") or []):
            return True, f"allowed by virtual network rule for {vm.get('vnet')}/{vm.get('subnet')}"
        if listed:
            return False, f"subnet {vm.get('subnet')} has no Microsoft.Storage service endpoint, so traffic leaves with a private address the rule cannot match"
        return False, f"subnet {vm.get('subnet')} is not in the account's virtual network rules"
    ip = source.get("ip", "")
    for cidr in sa.get("ip_rules") or []:
        try:
            if ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False):
                return True, f"allowed by IP rule {cidr}"
        except ValueError:
            pass
    return False, f"client {ip} is not in the account's IP rules"


def storage_access(state: dict, account: str, *, source: dict, auth: dict, op: str = "read") -> dict:
    sa = sa_of(state, account)
    if not sa:
        return {"ok": False, "status": 404, "code": "ResourceNotFound", "message": f"Storage account '{account}' not found"}
    ok, why = storage_network_allows(state, sa, source)
    if not ok:
        return {"ok": False, "status": 403, "code": "AuthorizationFailure",
                "message": "This request is not authorized to perform this operation.", "detail": f"network: {why}"}
    kind = auth.get("kind")
    if kind == "key":
        if sa.get("allow_shared_key_access", True) is False:
            return {"ok": False, "status": 403, "code": "KeyBasedAuthenticationNotPermitted",
                    "message": "Key based authentication is not permitted on this storage account."}
        return {"ok": True, "status": 200, "code": "OK", "message": "Authorized with the account key"}
    if kind == "sas":
        tok = next((t for t in sa.get("sas_tokens") or [] if t.get("id") == auth.get("token")), None)
        if not tok:
            return {"ok": False, "status": 403, "code": "AuthenticationFailed", "message": "Server failed to authenticate the request. Make sure the value of the Authorization header is formed correctly including the signature."}
        now = now_iso()
        if not (tok.get("start", "") <= now <= tok.get("expiry", "")):
            return {"ok": False, "status": 403, "code": "AuthenticationFailed",
                    "message": "Server failed to authenticate the request. Make sure the value of the Authorization header is formed correctly including the signature.",
                    "detail": f"Signature not valid in the specified time frame: Start [{tok.get('start')}] - Expiry [{tok.get('expiry')}] - Current [{now}]"}
        if SAS_LETTER.get(op, "?") not in tok.get("permissions", ""):
            return {"ok": False, "status": 403, "code": "AuthorizationPermissionMismatch",
                    "message": "This request is not authorized to perform this operation using this permission.",
                    "detail": f"SAS permissions '{tok.get('permissions')}' do not include '{SAS_LETTER.get(op)}' ({op})"}
        return {"ok": True, "status": 200, "code": "OK", "message": f"Authorized by SAS {tok['id']}"}
    if kind == "entra":
        principal = auth.get("principal") or ""
        granted, ra = rbac_check(state, principal, BLOB_DATA.get(op, BLOB_DATA["read"]), rid(sa["resource_group"], "Microsoft.Storage", "storageAccounts", sa["name"]), data=True)
        if not granted:
            return {"ok": False, "status": 403, "code": "AuthorizationPermissionMismatch",
                    "message": "This request is not authorized to perform this operation using this permission.",
                    "detail": f"{principal} has no role with data action {BLOB_DATA.get(op)} at the account scope. Management roles such as Owner and Contributor do not grant blob data access."}
        return {"ok": True, "status": 200, "code": "OK", "message": f"Authorized by {ra['role']} at {ra['scope']}"}
    return {"ok": False, "status": 401, "code": "NoAuthenticationInformation", "message": "Server failed to authenticate the request. Authentication information is not given in the correct format."}


# ── Key Vault ────────────────────────────────────────────────────────────────────────────────────────────────────
KV_OPS = {"getSecret": ("Microsoft.KeyVault/vaults/secrets/getSecret/action", "get"),
          "listSecrets": ("Microsoft.KeyVault/vaults/secrets/readMetadata/action", "list"),
          "setSecret": ("Microsoft.KeyVault/vaults/secrets/setSecret/action", "set")}


def kv_access(state: dict, vault: str, principal: str, op: str = "getSecret") -> dict:
    kv = kv_of(state, vault)
    if not kv:
        return {"ok": False, "status": 404, "code": "VaultNotFound", "message": f"Key vault '{vault}' not found"}
    action, perm = KV_OPS.get(op, KV_OPS["getSecret"])
    scope = rid(kv["resource_group"], "Microsoft.KeyVault", "vaults", kv["name"])
    if kv.get("rbac_authorization"):
        granted, ra = rbac_check(state, principal, action, scope, data=True)
        if granted:
            return {"ok": True, "status": 200, "code": "OK", "message": f"Authorized by {ra['role']} at {ra['scope']}"}
        return {"ok": False, "status": 403, "code": "Forbidden",
                "message": "Caller is not authorized to perform action on resource.",
                "detail": f"Caller: {principal}\nAction: '{action}'\nResource: '{scope}'\nAssignment: (not found)\n"
                          f"Permission model: Azure RBAC (access policies on this vault are ignored)"}
    for pol in kv.get("access_policies") or []:
        if pol.get("principal") == principal and perm in (pol.get("secret_permissions") or []):
            return {"ok": True, "status": 200, "code": "OK", "message": f"Authorized by access policy for {principal}"}
    return {"ok": False, "status": 403, "code": "Forbidden",
            "message": f"The user, group or application '{principal}' does not have secrets {perm} permission on key vault '{kv['name']};location={kv.get('location')}'.",
            "detail": "Permission model: vault access policy"}


# ── apps, monitoring, billing ────────────────────────────────────────────────────────────────────────────────────
def setting(app: dict, name: str) -> str | None:
    for s in app.get("app_settings") or []:
        if s.get("name") == name:
            return s.get("value")
    return None


def app_health(state: dict, app: dict, scheme: str = "https") -> dict:
    """Probe result for a web app or function app, derived from app settings and linked resources."""
    logs: list[str] = []
    if app.get("state") == "Stopped":
        return {"status": 403, "message": "Error 403 - This web app is stopped.", "logs": ["site is stopped"]}
    if app.get("kind") == "function":
        worker = setting(app, "FUNCTIONS_WORKER_RUNTIME")
        if worker != app.get("code_language"):
            logs.append(f"Did not find functions with language [{worker}].")
        acct = _storage_account_name(setting(app, "AzureWebJobsStorage") or "")
        if not acct or not sa_of(state, acct):
            logs.append(f"Microsoft.Azure.WebJobs.Host: Storage account '{acct or '(none)'}' could not be reached. Host is offline.")
        if logs:
            return {"status": 503, "message": "Function host is not running", "logs": logs}
        return {"status": 200, "message": "Function host is running", "logs": ["Host started", "Queue trigger listening"]}
    cport = int(app.get("container_port") or 80)
    wport = setting(app, "WEBSITES_PORT")
    expected = int(wport) if (wport or "").isdigit() else 80
    if expected != cport:
        logs.append(f"Container {app['name']} didn't respond to HTTP pings on port: {expected}, failing site start. "
                    f"(the container listens on {cport})")
        return {"status": 503, "message": "Service Unavailable", "logs": logs}
    db = setting(app, "DB_HOST") or ""
    ready = {s.get("fqdn") for s in state.get("sql_servers") or [] if s.get("state") == "Ready"}
    if app.get("needs_db") and db not in ready:
        logs.append(f"Unhandled exception: getaddrinfo ENOTFOUND {db or '(DB_HOST not set)'}")
        return {"status": 500, "message": "Internal Server Error", "logs": logs}
    if scheme == "http" and app.get("https_only"):
        return {"status": 301, "message": "Moved Permanently to https", "logs": ["HTTPS Only is on: redirecting"]}
    return {"status": 200, "message": "OK", "logs": ["Container started", f"Listening on {cport}"]}


def _storage_account_name(conn: str) -> str:
    for part in conn.split(";"):
        if part.strip().lower().startswith("accountname="):
            return part.split("=", 1)[1].strip()
    return ""


def vm_metric(state: dict, vm: dict, metric: str) -> float | None:
    from .azure_engine import VM_SIZES
    if vm.get("power_state") != "running":
        return None
    w = vm.get("workload") or {}
    size = VM_SIZES.get(vm.get("size"), {})
    if metric == "Percentage CPU" and "cpu_demand_vcpus" in w:
        return round(min(100.0, 100.0 * w["cpu_demand_vcpus"] / max(1, size.get("vcpus", 1))), 1)
    if metric == "Memory Used %" and "mem_demand_gb" in w:
        return round(min(100.0, 100.0 * w["mem_demand_gb"] / max(0.5, size.get("ram_gb", 1))), 1)
    return (vm.get("metrics") or {}).get(metric)


_OPS = {"GreaterThan": lambda a, b: a > b, "GreaterThanOrEqual": lambda a, b: a >= b,
        "LessThan": lambda a, b: a < b, "LessThanOrEqual": lambda a, b: a <= b, "Equals": lambda a, b: a == b}


def alert_states(state: dict) -> list[dict]:
    mon = state.get("monitor") or {}
    out = []
    for rule in mon.get("alert_rules") or []:
        row = {"name": rule["name"], "enabled": bool(rule.get("enabled")), "state": "Disabled", "fired_on": [],
               "notified": [], "reason": ""}
        if not rule.get("enabled"):
            row["reason"] = "the rule is disabled"
            out.append(row)
            continue
        row["state"] = "Normal"
        for scope in rule.get("scopes") or []:
            vm = vm_of(state, last_segment(scope))
            if not vm:
                continue
            val = vm_metric(state, vm, rule.get("metric", "Percentage CPU"))
            if val is not None and _OPS.get(rule.get("operator", "GreaterThan"), _OPS["GreaterThan"])(val, float(rule.get("threshold", 0))):
                row["fired_on"].append(vm["name"])
        if row["fired_on"]:
            row["state"] = "Fired"
            for gname in rule.get("action_groups") or []:
                g = _by_name(mon.get("action_groups"), gname)
                for rc in (g or {}).get("receivers") or []:
                    if rc.get("enabled", True):
                        row["notified"].append(f"{rc.get('type', 'email')}:{rc.get('address')}")
            if not row["notified"]:
                row["reason"] = "fired, but no enabled receiver is reachable through its action groups"
        else:
            row["reason"] = "the condition is not met on any resource in scope"
        out.append(row)
    return out


def billing(state: dict) -> dict:
    """Illustrative monthly estimate (730 h): compute only while allocated; disks and static IPs always."""
    items, total = [], 0.0
    for vm in state.get("vms") or []:
        allocated = vm.get("power_state") != "deallocated"
        cost = round(VM_PRICE_HR.get(vm.get("size"), 0.05) * 730, 2) if allocated else 0.0
        items.append({"resource": vm["name"], "type": "Virtual machine compute", "state": vm.get("power_state"), "monthly": cost})
        total += cost
    for d in state.get("disks") or []:
        cost = round(DISK_PRICE_GB.get(d.get("sku"), 0.075) * float(d.get("size_gb") or 0), 2)
        items.append({"resource": d["name"], "type": "Managed disk", "state": d.get("state"), "monthly": cost})
        total += cost
    for p in state.get("public_ips") or []:
        billed = p.get("allocation") == "Static" or bool(p.get("ip"))
        cost = 3.65 if billed else 0.0
        items.append({"resource": p["name"], "type": f"Public IP ({p.get('allocation')})", "state": "in use" if p.get("attached_to") else "idle", "monthly": cost})
        total += cost
    return {"items": items, "total": round(total, 2), "note": "Illustrative training prices, not Azure rates."}


def vm_compute_monthly(state: dict, name: str) -> float:
    for it in billing(state)["items"]:
        if it["resource"] == name and it["type"] == "Virtual machine compute":
            return it["monthly"]
    return 0.0


def views(state: dict) -> dict:
    apps = {a["name"]: app_health(state, a, "https") for a in (state.get("web_apps") or []) + (state.get("function_apps") or []) if a.get("lab_app")}
    for f in state.get("function_apps") or []:
        if f.get("lab_app") and f.get("queue"):
            apps[f["name"]]["queue_depth"] = 0 if apps[f["name"]]["status"] == 200 else f["queue"]["depth"]
    metrics = {v["name"]: {"cpu": vm_metric(state, v, "Percentage CPU"), "memory": vm_metric(state, v, "Memory Used %")} for v in state.get("vms") or []}
    return {
        "metrics": metrics,
        "app_health": apps,
        "billing": billing(state),
        "alerts": alert_states(state),
        "roles": sorted(ROLE_DEFS),
    }


# ══ operations ═══════════════════════════════════════════════════════════════════════════════════════════════════
def _err(msg: str, code: str = "") -> dict:
    return {"ok": False, "error": f"{code}: {msg}" if code else msg}


def _ok(msg: str, **extra: Any) -> dict:
    return {"ok": True, "message": msg, **extra}


def _vm_arg(state: dict, p: dict) -> dict | None:
    return vm_of(state, p.get("vm_name") or p.get("name") or p.get("vm_id") or "")


def _bridge(session_id: str | None, vm: dict, op: str) -> None:
    if not session_id:
        return
    try:
        from apps.labs.provisioner.simulation import azure_bridge
        if company_env.lab_machine(session_id, vm.get("name"), vm.get("private_ip")):
            azure_bridge.record_vm_power(str(session_id), op)
    except Exception:
        pass


def _release_dynamic_ips(state: dict, vm: dict) -> None:
    for p in state.get("public_ips") or []:
        if p.get("attached_to") == vm["name"] and p.get("allocation") == "Dynamic":
            p["ip"] = ""
    if not any(p.get("attached_to") == vm["name"] and p.get("ip") for p in state.get("public_ips") or []):
        vm["public_ip"] = None


def _assign_dynamic_ips(state: dict, vm: dict) -> None:
    for p in state.get("public_ips") or []:
        if p.get("attached_to") == vm["name"] and not p.get("ip"):
            p["ip"] = f"20.{random.randint(60, 200)}.{random.randint(1, 250)}.{random.randint(1, 250)}"
            vm["public_ip"] = p["ip"]


def op_vm_power(state: dict, p: dict, *, mode: str, session_id: str | None = None) -> dict:
    vm = _vm_arg(state, p)
    if not vm:
        return _err("Virtual machine not found", "ResourceNotFound")
    cur = vm.get("power_state")
    if mode == "start":
        if cur == "running":
            return _ok(f"{vm['name']} is already running")
        vm["power_state"] = "running"
        _assign_dynamic_ips(state, vm)
        _bridge(session_id, vm, "start")
        return _ok(f"Started {vm['name']}")
    if mode == "restart":
        if cur != "running":
            return _err(f"Cannot restart {vm['name']}: it is {cur}", "OperationNotAllowed")
        _bridge(session_id, vm, "restart")
        return _ok(f"Restarted {vm['name']}")
    if mode == "stop":  # `az vm stop`: the OS shuts down but the compute stays allocated and billed
        if cur != "running":
            return _ok(f"{vm['name']} is already {cur}")
        vm["power_state"] = "stopped"
        _bridge(session_id, vm, "stop")
        return _ok(f"Stopped {vm['name']} (OS shut down). Compute is still allocated and still billed: use deallocate to release it.")
    if mode == "deallocate":
        if cur == "deallocated":
            return _ok(f"{vm['name']} is already deallocated")
        vm["power_state"] = "deallocated"
        _release_dynamic_ips(state, vm)
        _bridge(session_id, vm, "stop")
        return _ok(f"Deallocated {vm['name']}. Compute billing stops; disks and static public IPs are still billed; dynamic public IPs are released.")
    return _err(f"unknown power mode {mode}")


def op_resize_vm(state: dict, p: dict, *, session_id: str | None = None) -> dict | None:
    from .azure_engine import VM_SIZES
    vm = _vm_arg(state, p)
    if not vm:
        return _err("Virtual machine not found", "ResourceNotFound")
    size = p.get("size") or ""
    if size not in VM_SIZES:
        return _err(f"The size '{size}' is not available in {vm.get('location')}", "SkuNotAvailable")
    if vm.get("power_state") not in ("running", "stopped", "deallocated"):
        return _err("VM must be running, stopped or deallocated to resize", "OperationNotAllowed")
    old = vm["size"]
    vm["size"] = size
    note = " The running VM restarts to apply the new size." if vm.get("power_state") == "running" and old != size else ""
    try:
        from apps.labs.provisioner.simulation import azure_bridge
        if company_env.lab_machine(session_id, vm.get("name"), vm.get("private_ip")):
            azure_bridge.record_vm_resize(str(session_id), VM_SIZES[size])
    except Exception:
        pass
    return _ok(f"Resized {vm['name']} from {old} to {size}.{note}", size=size)


def op_attach_disk(state: dict, p: dict, *, session_id: str | None = None) -> dict:
    vm = vm_of(state, p.get("vm_name") or p.get("vm_id") or "")
    disk = disk_of(state, p.get("disk_name") or p.get("disk_id") or "")
    if not vm or not disk:
        return _err("Virtual machine or disk not found", "ResourceNotFound")
    if disk.get("state") == "Attached":
        return _err(f"Disk '{disk['name']}' is already attached to {disk.get('attached_to')}", "OperationNotAllowed")
    if disk.get("location") and vm.get("location") and disk["location"] != vm["location"]:
        return _err(f"Disk '{disk['name']}' is in {disk['location']} and the VM is in {vm['location']}", "OperationNotAllowed")
    if vm.get("zone") and str(disk.get("zone") or "") != str(vm["zone"]):
        return _err(f"Disk '{disk['name']}' is in availability zone '{disk.get('zone') or 'none'}' but VM '{vm['name']}' is in zone '{vm['zone']}'. "
                    "A zonal VM can only attach disks from its own zone: snapshot the disk and create a copy in the VM's zone.", "OperationNotAllowed")
    luns = vm.setdefault("data_disk_luns", {})
    used = {int(v["lun"]) for v in luns.values()}
    lun = p.get("lun")
    lun = int(lun) if str(lun).isdigit() else next(i for i in range(64) if i not in used)
    if lun in used:
        return _err(f"LUN {lun} is already in use on {vm['name']}", "OperationNotAllowed")
    caching = p.get("caching") or "None"
    if caching not in ("None", "ReadOnly", "ReadWrite"):
        return _err(f"Invalid caching '{caching}'")
    disk["state"], disk["attached_to"], disk["caching"] = "Attached", vm["name"], caching
    vm.setdefault("data_disks", []).append(disk["name"])
    luns[disk["name"]] = {"lun": lun, "caching": caching}
    try:
        from apps.labs.provisioner.simulation import azure_bridge
        if company_env.lab_machine(session_id, vm.get("name"), vm.get("private_ip")):
            azure_bridge.record_disk_attach(str(session_id), disk["name"], size_gb=disk.get("size_gb", 128), vm=vm["name"])
    except Exception:
        pass
    return _ok(f"Attached {disk['name']} to {vm['name']} at LUN {lun} (caching {caching})")


def op_detach_disk(state: dict, p: dict) -> dict:
    disk = disk_of(state, p.get("disk_name") or p.get("disk_id") or "")
    if not disk:
        return _err("Disk not found", "ResourceNotFound")
    if disk.get("state") != "Attached":
        return _err(f"Disk '{disk['name']}' is not attached", "OperationNotAllowed")
    if disk.get("os_disk"):
        return _err("The OS disk cannot be detached", "OperationNotAllowed")
    vm = vm_of(state, disk.get("attached_to") or "")
    if vm:
        vm["data_disks"] = [d for d in vm.get("data_disks") or [] if d != disk["name"]]
        (vm.get("data_disk_luns") or {}).pop(disk["name"], None)
    disk["state"], disk["attached_to"] = "Unattached", None
    return _ok(f"Detached {disk['name']}")


def op_resize_disk(state: dict, p: dict) -> dict:
    disk = disk_of(state, p.get("disk_name") or p.get("name") or "")
    if not disk:
        return _err("Disk not found", "ResourceNotFound")
    try:
        new = int(p.get("size_gb"))
    except (TypeError, ValueError):
        return _err("--size-gb is required and must be a number")
    if new < int(disk.get("size_gb") or 0):
        return _err("Shrinking a disk is not supported. Disk size can only grow.", "OperationNotAllowed")
    if new > 32767:
        return _err("Disk size exceeds the maximum of 32767 GiB", "InvalidParameter")
    vm = vm_of(state, disk.get("attached_to") or "") if disk.get("state") == "Attached" else None
    if vm and vm.get("power_state") != "deallocated":
        if disk.get("os_disk"):
            return _err(f"Cannot resize the OS disk '{disk['name']}' while VM '{vm['name']}' is {vm['power_state']}. "
                        "Deallocate the VM first (az vm deallocate), resize, then start it.", "OperationNotAllowed")
        if new > 4095 >= int(disk.get("size_gb") or 0):
            return _err("Growing a data disk of 4 TiB or less beyond 4 TiB requires the VM to be deallocated and the disk detached.", "OperationNotAllowed")
    old = disk["size_gb"]
    disk["size_gb"] = new
    return _ok(f"Resized {disk['name']} from {old} GiB to {new} GiB. Grow the partition and filesystem inside the guest to use it.")


def op_create_disk(state: dict, p: dict) -> dict:
    name = (p.get("name") or "").strip()
    if not name:
        return _err("Disk name is required")
    if disk_of(state, name):
        return _err(f"Disk '{name}' already exists", "ResourceAlreadyExists")
    rg = p.get("resource_group") or (state.get("resource_groups") or [{}])[0].get("name")
    size, src = p.get("size_gb"), None
    if p.get("source_snapshot"):
        src = _by_name(state.get("snapshots"), p["source_snapshot"])
        if not src:
            return _err(f"Snapshot '{p['source_snapshot']}' not found", "ResourceNotFound")
        size = size or src.get("size_gb")
        if int(size) < int(src.get("size_gb") or 0):
            return _err("The disk cannot be smaller than the snapshot it is created from", "InvalidParameter")
    size = int(size or 128)
    disk = {"id": f"disk-{_hex()}", "name": name, "resource_group": rg, "size_gb": size,
            "sku": p.get("sku") or "Standard_SSD_LRS", "state": "Unattached", "attached_to": None, "os_disk": False,
            "location": p.get("location") or (src or {}).get("location") or "eastus",
            "zone": str(p.get("zone")) if p.get("zone") else None, "source_snapshot": (src or {}).get("name"),
            "tags": dict((src or {}).get("tags") or {})}
    state.setdefault("disks", []).append(disk)
    return _ok(f"Created disk {name} ({size} GiB" + (f", from snapshot {src['name']}" if src else "") + (f", zone {disk['zone']}" if disk["zone"] else "") + ")", disk=disk)


def op_snapshot_disk(state: dict, p: dict) -> dict:
    disk = disk_of(state, p.get("disk_name") or p.get("disk_id") or "")
    if not disk:
        return _err("Disk not found", "ResourceNotFound")
    name = (p.get("name") or f"{disk['name']}-snap").strip()
    if _by_name(state.get("snapshots"), name):
        return _err(f"Snapshot '{name}' already exists", "ResourceAlreadyExists")
    snap = {"id": f"snap-{_hex()}", "name": name, "source_disk": disk["name"], "size_gb": disk.get("size_gb"),
            "created": now_iso(), "resource_group": disk.get("resource_group"), "location": disk.get("location"),
            "tags": dict(disk.get("tags") or {})}
    state.setdefault("snapshots", []).append(snap)
    return _ok(f"Created snapshot {name} from {disk['name']}", snapshot=snap)


def op_delete_disk(state: dict, p: dict) -> dict:
    """`az disk delete`: only an unattached, unlocked data disk can be deleted (snapshots survive)."""
    disk = disk_of(state, p.get("disk_name") or p.get("name") or p.get("disk_id") or "")
    if not disk:
        return _err("Disk not found", "ResourceNotFound")
    if disk.get("state") == "Attached" or disk.get("attached_to"):
        return _err(f"Disk '{disk['name']}' is attached to {disk.get('attached_to')}: detach it before deleting it", "OperationNotAllowed")
    from . import cloud_delete
    lock = cloud_delete.azure_lock(state, disk.get("resource_group") or "", disk["name"])
    if lock:
        return _err(cloud_delete.locked_error(lock, f"disk '{disk['name']}'")["error"], "ScopeLocked")
    if disk.get("lock"):
        return _err(f"The scope '{rid(disk.get('resource_group') or '', 'Microsoft.Compute', 'disks', disk['name'])}' cannot perform delete operation because "
                    f"the resource has a {disk['lock']} lock. Remove the lock first (it was placed by the owner of the data).", "ScopeLocked")
    state["disks"] = [d for d in state.get("disks") or [] if d is not disk]
    return _ok(f"Deleted disk {disk['name']} ({disk.get('size_gb')} GiB). Snapshots taken from it are kept.")


# NSG operations ---------------------------------------------------------------------------------------------------
def _nsg_arg(state: dict, p: dict) -> dict | None:
    return nsg_of(state, p.get("nsg_name") or p.get("nsg_id") or p.get("nsg") or "")


def _rule_fields(p: dict, base: dict | None = None) -> tuple[dict | None, str]:
    r = dict(base or {})
    for key, alias in (("source", ("source", "source_address_prefix", "source_address_prefixes")),
                       ("destination_port", ("destination_port", "port", "destination_port_range", "destination_port_ranges")),
                       ("destination", ("destination", "destination_address_prefix"))):
        for a in alias:
            if p.get(a) not in (None, ""):
                r[key] = ",".join(p[a]) if isinstance(p[a], list) else str(p[a])
                break
    for key in ("direction", "access", "protocol"):
        if p.get(key):
            r[key] = {"tcp": "TCP", "udp": "UDP", "icmp": "ICMP", "*": "*", "any": "*", "allow": "Allow", "deny": "Deny",
                      "inbound": "Inbound", "outbound": "Outbound"}.get(str(p[key]).lower(), str(p[key]))
    if p.get("priority") not in (None, ""):
        try:
            r["priority"] = int(p["priority"])
        except (TypeError, ValueError):
            return None, "Priority must be a number between 100 and 4096"
    pr = int(r.get("priority", 0) or 0)
    if not 100 <= pr <= 4096:
        return None, "Priority must be a number between 100 and 4096 (the 65000+ range is reserved for default rules)"
    if r.get("access") not in ("Allow", "Deny") or r.get("direction") not in ("Inbound", "Outbound"):
        return None, "access must be Allow or Deny and direction Inbound or Outbound"
    r.setdefault("source", "*")
    r.setdefault("destination", "*")
    r.setdefault("destination_port", "*")
    r.setdefault("protocol", "*")
    if not valid_addr_spec(r["source"]) or not valid_addr_spec(r["destination"]):
        return None, "Source and destination must be *, a service tag, an IP or a CIDR block"
    if not valid_port_spec(r["destination_port"]):
        return None, "Destination port must be a port, a range such as 80-90, a comma list, or *"
    return r, ""


def op_add_nsg_rule(state: dict, p: dict) -> dict:
    nsg = _nsg_arg(state, p)
    if not nsg:
        return _err("Network security group not found", "ResourceNotFound")
    name = (p.get("name") or "").strip()
    if not name:
        return _err("Rule name is required")
    if _by_name(nsg["rules"], name):
        return _err(f"A rule named '{name}' already exists in {nsg['name']}", "ResourceAlreadyExists")
    rule, why = _rule_fields({"direction": "Inbound", "access": "Allow", **p})
    if rule is None:
        return _err(why, "InvalidParameter")
    clash = next((r for r in nsg["rules"] if r.get("direction") == rule["direction"] and int(r.get("priority", 0)) == rule["priority"]), None)
    if clash:
        return _err(f"Priority {rule['priority']} is already used by rule '{clash['name']}'. Two rules with the same priority and direction conflict.", "SecurityRuleConflict")
    rule["name"] = name
    nsg["rules"].append(rule)
    return _ok(f"Added rule {name} to {nsg['name']}", rule=rule)


def op_update_nsg_rule(state: dict, p: dict) -> dict:
    nsg = _nsg_arg(state, p)
    if not nsg:
        return _err("Network security group not found", "ResourceNotFound")
    rule = _by_name(nsg["rules"], p.get("name") or "")
    if not rule:
        return _err(f"Rule '{p.get('name')}' not found in {nsg['name']}", "ResourceNotFound")
    if rule.get("system"):
        return _err("Default rules cannot be modified. Override them with a rule of higher priority.", "SecurityRuleParameterContainsDefault")
    upd, why = _rule_fields(p, rule)
    if upd is None:
        return _err(why, "InvalidParameter")
    clash = next((r for r in nsg["rules"] if r is not rule and r.get("direction") == upd["direction"] and int(r.get("priority", 0)) == upd["priority"]), None)
    if clash:
        return _err(f"Priority {upd['priority']} is already used by rule '{clash['name']}'.", "SecurityRuleConflict")
    rule.update(upd)
    return _ok(f"Updated rule {rule['name']} in {nsg['name']}", rule=rule)


def op_remove_nsg_rule(state: dict, p: dict) -> dict:
    nsg = _nsg_arg(state, p)
    if not nsg:
        return _err("Network security group not found", "ResourceNotFound")
    rule = _by_name(nsg["rules"], p.get("name") or "")
    if not rule:
        return _err(f"Rule '{p.get('name')}' not found", "ResourceNotFound")
    if rule.get("system"):
        return _err("Default rules cannot be deleted.", "SecurityRuleParameterContainsDefault")
    nsg["rules"].remove(rule)
    return _ok(f"Removed rule {rule['name']} from {nsg['name']}")


def op_associate_nsg(state: dict, p: dict) -> dict:
    name = p.get("nsg_name") or ""
    name = "" if name in ("None", "none", "null") else name
    nsg = nsg_of(state, name) if name else None
    if name and not nsg:
        return _err(f"Network security group '{name}' not found", "ResourceNotFound")
    if p.get("vm_name"):
        vm = vm_of(state, p["vm_name"])
        if not vm:
            return _err("Virtual machine not found", "ResourceNotFound")
        vm["nic_nsg"] = name
        return _ok(f"{'Associated ' + name + ' with' if name else 'Removed the NSG from'} the network interface of {vm['name']}")
    sn = subnet_of(state, p.get("vnet") or "", p.get("subnet") or "")
    if not sn:
        return _err("Subnet not found", "ResourceNotFound")
    sn["nsg"] = name
    for v in state.get("vms") or []:
        if v.get("vnet") == p.get("vnet") and v.get("subnet") == p.get("subnet"):
            v["nsg"] = name
    return _ok(f"{'Associated ' + name + ' with' if name else 'Removed the NSG from'} subnet {p['subnet']}")


def op_update_subnet(state: dict, p: dict) -> dict:
    sn = subnet_of(state, p.get("vnet") or "", p.get("subnet") or p.get("name") or "")
    if not sn:
        return _err("Subnet not found", "ResourceNotFound")
    msgs = []
    if "service_endpoints" in p and p["service_endpoints"] is not None:
        eps = p["service_endpoints"]
        eps = [e.strip() for e in (eps.split(",") if isinstance(eps, str) else eps) if e.strip()]
        ok_names = ("Microsoft.Storage", "Microsoft.KeyVault", "Microsoft.Sql", "Microsoft.Web", "Microsoft.AzureCosmosDB")
        bad = [e for e in eps if e not in ok_names]
        if bad:
            return _err(f"Unknown service endpoint {bad[0]}. Known: {', '.join(ok_names)}", "InvalidParameter")
        sn["service_endpoints"] = eps
        msgs.append(f"service endpoints = {', '.join(eps) or '(none)'}")
    if "route_table" in p and p["route_table"] is not None:
        rt = p["route_table"]
        if rt and not route_table_of(state, rt):
            return _err(f"Route table '{rt}' not found", "ResourceNotFound")
        sn["route_table"] = rt
        msgs.append(f"route table = {rt or '(none)'}")
    if not msgs:
        return _err("Nothing to update")
    return _ok(f"Updated subnet {sn['name']}: " + "; ".join(msgs))


def op_create_peering(state: dict, p: dict) -> dict:
    v, remote = vnet_of(state, p.get("vnet") or ""), vnet_of(state, p.get("remote_vnet") or "")
    if not v or not remote:
        return _err("Virtual network not found", "ResourceNotFound")
    if v is remote:
        return _err("A virtual network cannot be peered with itself", "InvalidParameter")
    name = (p.get("name") or f"peer-{v['name']}-to-{remote['name']}").strip()
    if any(q["name"] == name for q in v.get("peerings") or []) or any(q["remote_vnet"] == remote["name"] for q in v.get("peerings") or []):
        return _err(f"{v['name']} already has a peering to {remote['name']} or one named {name}", "ResourceAlreadyExists")
    for a in _spaces(v):
        for b in _spaces(remote):
            if a.overlaps(b):
                return _err(f"Cannot create peering: address spaces {a} and {b} overlap", "VnetAddressSpacesOverlap")
    v.setdefault("peerings", []).append({
        "name": name, "remote_vnet": remote["name"], "state": "Initiated",
        "allow_vnet_access": str(p.get("allow_vnet_access", True)).lower() != "false",
        "allow_forwarded_traffic": str(p.get("allow_forwarded_traffic", False)).lower() == "true"})
    refresh_peerings(state)
    st = next(q for q in v["peerings"] if q["name"] == name)["state"]
    return _ok(f"Created peering {name} on {v['name']}: {st}" + ("" if st == "Connected" else f". It stays Initiated until {remote['name']} has a peering back to {v['name']}."))


def op_delete_peering(state: dict, p: dict) -> dict:
    v = vnet_of(state, p.get("vnet") or "")
    if not v:
        return _err("Virtual network not found", "ResourceNotFound")
    before = len(v.get("peerings") or [])
    v["peerings"] = [q for q in v.get("peerings") or [] if q["name"] != p.get("name")]
    if len(v["peerings"]) == before:
        return _err("Peering not found", "ResourceNotFound")
    refresh_peerings(state)
    return _ok(f"Deleted peering {p.get('name')}")


def op_add_route(state: dict, p: dict) -> dict:
    rt = route_table_of(state, p.get("route_table") or "")
    if not rt:
        return _err("Route table not found", "ResourceNotFound")
    name, prefix = (p.get("name") or "").strip(), (p.get("prefix") or p.get("address_prefix") or "").strip()
    try:
        prefix = str(ipaddress.ip_network(prefix, strict=False))
    except ValueError:
        return _err("Address prefix must be a CIDR such as 10.0.0.0/16", "InvalidParameter")
    nh = {"virtualappliance": "VirtualAppliance", "none": "None", "internet": "Internet", "vnetlocal": "VnetLocal",
          "virtualnetworkgateway": "VirtualNetworkGateway"}.get(str(p.get("next_hop_type") or "").lower())
    if not name or not nh:
        return _err("Route name and a valid next hop type (VirtualAppliance, None, Internet, VnetLocal, VirtualNetworkGateway) are required", "InvalidParameter")
    if nh == "VirtualAppliance" and not p.get("next_hop_ip"):
        return _err("A VirtualAppliance route needs --next-hop-ip-address", "InvalidParameter")
    if _by_name(rt["routes"], name):
        return _err(f"Route '{name}' already exists", "ResourceAlreadyExists")
    rt["routes"].append({"name": name, "prefix": prefix, "next_hop_type": nh, "next_hop_ip": p.get("next_hop_ip") or ""})
    return _ok(f"Added route {name} ({prefix} -> {nh}) to {rt['name']}")


def op_delete_route(state: dict, p: dict) -> dict:
    rt = route_table_of(state, p.get("route_table") or "")
    if not rt:
        return _err("Route table not found", "ResourceNotFound")
    before = len(rt["routes"])
    rt["routes"] = [r for r in rt["routes"] if r["name"] != p.get("name")]
    if len(rt["routes"]) == before:
        return _err("Route not found", "ResourceNotFound")
    return _ok(f"Deleted route {p.get('name')} from {rt['name']}")


def op_create_route_table(state: dict, p: dict) -> dict:
    name = (p.get("name") or "").strip()
    if not name or route_table_of(state, name):
        return _err("A new route table name is required", "InvalidParameter")
    state.setdefault("route_tables", []).append({"name": name, "resource_group": p.get("resource_group") or (state.get("resource_groups") or [{}])[0].get("name"), "routes": []})
    return _ok(f"Created route table {name}")


# Diagnostics (Network Watcher) --------------------------------------------------------------------------------
def op_ip_flow_verify(state: dict, p: dict) -> dict:
    vm = _vm_arg(state, p)
    if not vm:
        return _err("Virtual machine not found", "ResourceNotFound")
    direction = "Outbound" if str(p.get("direction", "Inbound")).lower() == "outbound" else "Inbound"
    proto = str(p.get("protocol") or "TCP").upper()
    remote = str(p.get("remote_ip") or "").strip()
    try:
        ipaddress.ip_address(remote)
        port = int(p.get("local_port") or p.get("port"))
    except (ValueError, TypeError):
        return _err("A valid remote IP address and local port are required", "InvalidParameter")
    res = ip_flow(state, vm, direction, proto, remote, port)
    record_evidence(state, "ip_flow", vm=vm["name"], direction=direction, protocol=proto, remote=remote, port=port,
                    access=res["access"], rule=res["rule"], nsg=res["nsg"], layer=res["layer"])
    msg = f"Access: {res['access']}  RuleName: {res['rule']}" + (f"  (NSG {res['nsg']}, {res['layer']} level)" if res["nsg"] else "")
    return _ok(msg, result=res)


def op_test_connectivity(state: dict, p: dict) -> dict:
    try:
        port = int(p.get("port"))
    except (TypeError, ValueError):
        return _err("A destination port is required", "InvalidParameter")
    res = connection_test(state, p.get("source_vm") or "", p.get("dest") or p.get("dest_vm") or p.get("dest_ip") or "", port, str(p.get("protocol") or "TCP").upper())
    record_evidence(state, "connectivity", src=p.get("source_vm"), dest=p.get("dest") or p.get("dest_vm") or p.get("dest_ip"), port=port, reachable=res["reachable"], reason=res["reason"])
    return _ok(("Reachable: " if res["reachable"] else "Unreachable: ") + res["reason"], result=res)


def op_next_hop(state: dict, p: dict) -> dict:
    vm = _vm_arg(state, p)
    if not vm:
        return _err("Virtual machine not found", "ResourceNotFound")
    dest = str(p.get("dest_ip") or p.get("dest") or "")
    hop = next_hop(state, vm.get("vnet") or "", vm.get("subnet") or "", dest)
    record_evidence(state, "next_hop", vm=vm["name"], dest=dest, hop=(hop or {}).get("next_hop_type"), route=(hop or {}).get("name"))
    if not hop:
        return _ok(f"NextHopType: None  (no route to {dest})", result=None)
    return _ok(f"NextHopType: {hop['next_hop_type']}  RouteTableId: {hop['name'] or 'system route'}  Prefix: {hop['prefix']}  Source: {hop['source']}", result=hop)


def op_effective_routes(state: dict, p: dict) -> dict:
    vm = _vm_arg(state, p)
    if not vm:
        return _err("Virtual machine not found", "ResourceNotFound")
    rows = effective_routes(state, vm.get("vnet") or "", vm.get("subnet") or "")
    record_evidence(state, "effective_routes", vm=vm["name"])
    return _ok(f"{len(rows)} effective routes for {vm['name']}", routes=rows)


# Storage ----------------------------------------------------------------------------------------------------------
def op_update_storage(state: dict, p: dict) -> dict:
    sa = sa_of(state, p.get("account") or p.get("name") or "")
    if not sa:
        return _err("Storage account not found", "ResourceNotFound")
    changed = []
    if p.get("network_default_action"):
        v = str(p["network_default_action"]).capitalize()
        if v not in ("Allow", "Deny"):
            return _err("default action must be Allow or Deny", "InvalidParameter")
        sa["network_default_action"] = v
        changed.append(f"default action {v}")
    for key, label in (("allow_shared_key_access", "shared key access"), ("allow_blob_public_access", "blob public access")):
        if p.get(key) is not None:
            sa[key] = str(p[key]).lower() == "true"
            changed.append(f"{label} {sa[key]}")
    if p.get("public_network_access"):
        v = str(p["public_network_access"]).capitalize()
        if v not in ("Enabled", "Disabled"):
            return _err("public network access must be Enabled or Disabled", "InvalidParameter")
        sa["public_network_access"] = v
        changed.append(f"public network access {v}")
    if not changed:
        return _err("Nothing to update")
    return _ok(f"Updated {sa['name']}: " + "; ".join(changed))


def op_storage_network_rule(state: dict, p: dict) -> dict:
    sa = sa_of(state, p.get("account") or "")
    if not sa:
        return _err("Storage account not found", "ResourceNotFound")
    mode = p.get("op") or "add"
    if p.get("subnet"):
        vnet = p.get("vnet") or ""
        sn = subnet_of(state, vnet, p["subnet"])
        if not sn:
            return _err(f"Subnet {vnet}/{p['subnet']} not found", "ResourceNotFound")
        rules = sa.setdefault("vnet_rules", [])
        entry = {"vnet": vnet, "subnet": p["subnet"]}
        if mode == "add":
            if "Microsoft.Storage" not in (sn.get("service_endpoints") or []):
                return _err(f"Failed to add the virtual network rule: subnet {p['subnet']} has no Microsoft.Storage service endpoint.", "SubnetsHaveNoServiceEndpointsConfigured")
            if entry not in rules:
                rules.append(entry)
            return _ok(f"Added virtual network rule {vnet}/{p['subnet']} to {sa['name']}")
        sa["vnet_rules"] = [r for r in rules if r != entry]
        return _ok(f"Removed virtual network rule {vnet}/{p['subnet']}")
    if p.get("ip"):
        try:
            ipaddress.ip_network(p["ip"], strict=False)
        except ValueError:
            return _err("Invalid IP address or CIDR", "InvalidParameter")
        rules = sa.setdefault("ip_rules", [])
        if mode == "add":
            if p["ip"] not in rules:
                rules.append(p["ip"])
            return _ok(f"Added IP rule {p['ip']} to {sa['name']}")
        sa["ip_rules"] = [r for r in rules if r != p["ip"]]
        return _ok(f"Removed IP rule {p['ip']}")
    return _err("Give --subnet (with --vnet-name) or --ip-address")


def op_generate_sas(state: dict, p: dict) -> dict:
    sa = sa_of(state, p.get("account") or "")
    if not sa:
        return _err("Storage account not found", "ResourceNotFound")
    kind = "user-delegation" if str(p.get("kind") or "").lower() in ("user-delegation", "user_delegation", "login") else "service"
    if kind == "service" and sa.get("allow_shared_key_access", True) is False:
        return _err("Key based authentication is not permitted on this storage account, so an account-key SAS cannot be signed. Use a user delegation SAS (--as-user --auth-mode login).", "KeyBasedAuthenticationNotPermitted")
    perms = "".join(sorted(set(str(p.get("permissions") or "r")), key=lambda c: "racwdl".find(c)))
    if not perms or any(c not in "racwdl" for c in perms):
        return _err("Permissions must be letters from racwdl", "InvalidParameter")
    expiry = str(p.get("expiry") or "")
    if len(expiry) < 20 and p.get("expiry_hours"):
        expiry = now_iso(float(p["expiry_hours"]) * 3600)
    if not expiry:
        return _err("An expiry is required (--expiry)", "InvalidParameter")
    start = str(p.get("start") or now_iso(-300))
    if expiry <= start:
        return _err("The expiry must be after the start time", "InvalidParameter")
    if kind == "user-delegation" and expiry > now_iso(7 * 86400 + 60):
        return _err("A user delegation SAS can be valid for at most 7 days", "InvalidParameter")
    tid = f"sas-{_hex(6)}"
    tok = {"id": tid, "container": p.get("container") or "", "permissions": perms, "start": start, "expiry": expiry,
           "protocol": p.get("protocol") or "https", "kind": kind,
           "token": f"sv=2022-11-02&sr=c&sp={perms}&se={expiry}&spr=https&sig=SIMULATED-{tid}"}
    sa.setdefault("sas_tokens", []).append(tok)
    return _ok(f"Generated SAS {tid} for container {tok['container'] or '*'} (permissions {perms}, expires {expiry})", sas=tok)


def op_storage_probe(state: dict, p: dict) -> dict:
    src = {"vm": p["source_vm"]} if p.get("source_vm") else {"ip": p.get("source_ip") or CLOUD_SHELL_IP}
    auth = {"kind": p.get("auth") or "entra", "principal": p.get("principal") or "", "token": p.get("sas")}
    res = storage_access(state, p.get("account") or "", source=src, auth=auth, op=p.get("operation") or "read")
    record_evidence(state, "storage_probe", account=p.get("account"), source=src.get("vm") or src.get("ip"), auth=auth["kind"],
                    principal=auth["principal"], token=p.get("sas"), op=p.get("operation") or "read", ok=res["ok"], code=res["code"])
    msg = f"HTTP {res['status']} {res['code']}: {res['message']}" + (f" ({res['detail']})" if res.get("detail") else "")
    return {"ok": True, "message": msg, "result": res}


# Key Vault / RBAC ---------------------------------------------------------------------------------------------------
def op_update_keyvault(state: dict, p: dict) -> dict:
    kv = kv_of(state, p.get("vault") or p.get("name") or "")
    if not kv:
        return _err("Key vault not found", "ResourceNotFound")
    if p.get("rbac_authorization") is None:
        return _err("Nothing to update")
    kv["rbac_authorization"] = str(p["rbac_authorization"]).lower() == "true"
    return _ok(f"Key vault {kv['name']} now uses {'Azure role-based access control' if kv['rbac_authorization'] else 'vault access policy'}")


def op_kv_set_policy(state: dict, p: dict) -> dict:
    kv = kv_of(state, p.get("vault") or "")
    if not kv:
        return _err("Key vault not found", "ResourceNotFound")
    principal = (p.get("principal") or "").strip()
    perms = p.get("secret_permissions") or []
    perms = perms.split(",") if isinstance(perms, str) else perms
    perms = [x.strip().lower() for x in perms if x.strip()]
    if not principal or any(x not in ("get", "list", "set", "delete", "backup", "restore", "recover", "purge") for x in perms):
        return _err("A principal and valid secret permissions are required", "InvalidParameter")
    pol = next((x for x in kv.setdefault("access_policies", []) if x["principal"] == principal), None)
    if pol:
        pol["secret_permissions"] = perms
    else:
        kv["access_policies"].append({"principal": principal, "secret_permissions": perms})
    note = "" if not kv.get("rbac_authorization") else " NOTE: this vault uses Azure RBAC, so access policies are stored but ignored."
    return _ok(f"Access policy for {principal} on {kv['name']}: {', '.join(perms)}.{note}")


def op_kv_delete_policy(state: dict, p: dict) -> dict:
    kv = kv_of(state, p.get("vault") or "")
    if not kv:
        return _err("Key vault not found", "ResourceNotFound")
    before = len(kv.get("access_policies") or [])
    kv["access_policies"] = [x for x in kv.get("access_policies") or [] if x["principal"] != p.get("principal")]
    return _ok("Access policy removed") if len(kv["access_policies"]) < before else _err("Access policy not found", "ResourceNotFound")


def op_kv_probe(state: dict, p: dict) -> dict:
    res = kv_access(state, p.get("vault") or "", p.get("principal") or "", p.get("operation") or "getSecret")
    record_evidence(state, "kv_probe", vault=p.get("vault"), principal=p.get("principal"), ok=res["ok"], op=p.get("operation") or "getSecret")
    return {"ok": True, "message": f"HTTP {res['status']} {res['code']}: {res['message']}" + (f"\n{res['detail']}" if res.get("detail") else ""), "result": res}


def op_assign_role(state: dict, p: dict) -> dict:
    principal = (p.get("principal") or "").strip()
    role = (p.get("role") or "").strip()
    scope = (p.get("scope") or rid_sub()).strip()
    if not principal:
        return _err("Principal is required")
    if role not in ROLE_DEFS:
        return _err(f"No role definition named '{role}' was found", "RoleDefinitionDoesNotExist")
    bad = valid_scope(state, scope)
    if bad:
        return _err(bad, "InvalidScope")
    if any(r["principal"] == principal and r["role"] == role and r["scope"].lower() == scope.lower() for r in state.get("role_assignments") or []):
        return _err("The role assignment already exists.", "RoleAssignmentExists")
    ra = {"id": f"ra-{_hex()}", "principal": principal, "role": role, "scope": scope}
    state.setdefault("role_assignments", []).append(ra)
    return _ok(f"Assigned {role} to {principal} at {scope}", role_assignment=ra)


def op_check_access(state: dict, p: dict) -> dict:
    principal, op = p.get("principal") or "", p.get("action") or ""
    scope = p.get("scope") or rid_sub()
    bad = valid_scope(state, scope)
    if bad:
        return _err(bad, "InvalidScope")
    data = bool(p.get("data"))
    ok, ra = rbac_check(state, principal, op, scope, data=data)
    record_evidence(state, "check_access", principal=principal, action=op, scope=scope, allowed=ok)
    return _ok(f"{principal} {'CAN' if ok else 'CANNOT'} perform {op} at {scope}" + (f" (via {ra['role']} at {ra['scope']})" if ra else ""), allowed=ok)


# Apps ------------------------------------------------------------------------------------------------------------
def op_set_app_settings(state: dict, p: dict) -> dict:
    app = app_of(state, p.get("app") or p.get("name") or "")
    if not app:
        return _err("App not found", "ResourceNotFound")
    settings = p.get("settings") or {}
    lst = app.setdefault("app_settings", [])
    for k, v in settings.items():
        row = next((s for s in lst if s["name"] == k), None)
        if row:
            row["value"] = str(v)
        else:
            lst.append({"name": k, "value": str(v)})
    for k in p.get("remove") or []:
        app["app_settings"] = [s for s in app["app_settings"] if s["name"] != k]
    return _ok(f"Updated {len(settings)} setting(s) on {app['name']}; the app restarted to apply them")


def op_update_web_app(state: dict, p: dict) -> dict:
    app = _by_name(state.get("web_apps"), p.get("name") or "")
    if not app:
        return _err("Web app not found", "ResourceNotFound")
    for key in ("https_only", "always_on"):
        if p.get(key) is not None:
            app[key] = str(p[key]).lower() == "true"
    return _ok(f"Updated {app['name']}: HTTPS only {app.get('https_only')}, Always On {app.get('always_on')}")


def op_restart_app(state: dict, p: dict) -> dict:
    app = app_of(state, p.get("app") or p.get("name") or "")
    if not app:
        return _err("App not found", "ResourceNotFound")
    app["state"] = "Running"
    return _ok(f"Restarted {app['name']}")


def op_app_probe(state: dict, p: dict) -> dict:
    app = app_of(state, p.get("app") or p.get("name") or "")
    if not app:
        return _err("App not found", "ResourceNotFound")
    scheme = "http" if str(p.get("scheme")).lower() == "http" else "https"
    res = app_health(state, app, scheme)
    record_evidence(state, "app_probe", app=app["name"], scheme=scheme, status=res["status"])
    return {"ok": True, "message": f"{scheme}://{app['name']}.azurewebsites.net -> HTTP {res['status']} {res['message']}", "result": res}


def op_app_logs(state: dict, p: dict) -> dict:
    app = app_of(state, p.get("app") or p.get("name") or "")
    if not app:
        return _err("App not found", "ResourceNotFound")
    res = app_health(state, app, "https")
    record_evidence(state, "app_logs", app=app["name"], status=res["status"])
    return {"ok": True, "message": "\n".join(res["logs"]) or "(no log lines)", "result": res}


# Monitor -----------------------------------------------------------------------------------------------------------
def op_update_alert_rule(state: dict, p: dict) -> dict:
    mon = state.setdefault("monitor", {})
    rule = _by_name(mon.get("alert_rules"), p.get("name") or "")
    if not rule:
        return _err("Alert rule not found", "ResourceNotFound")
    if p.get("enabled") is not None:
        rule["enabled"] = str(p["enabled"]).lower() == "true"
    for sc in p.get("add_scopes") or []:
        vm = vm_of(state, last_segment(sc))
        if not vm:
            return _err(f"Scope '{sc}' is not a resource in this subscription", "ResourceNotFound")
        full = vm_scope(state, vm)
        if full not in rule["scopes"]:
            rule["scopes"].append(full)
    for sc in p.get("remove_scopes") or []:
        rule["scopes"] = [s for s in rule["scopes"] if last_segment(s) != last_segment(sc)]
    if p.get("threshold") not in (None, ""):
        try:
            rule["threshold"] = float(p["threshold"])
        except (TypeError, ValueError):
            return _err("Threshold must be a number", "InvalidParameter")
    if p.get("operator"):
        if p["operator"] not in _OPS:
            return _err(f"Operator must be one of {', '.join(_OPS)}", "InvalidParameter")
        rule["operator"] = p["operator"]
    for g in p.get("add_action_groups") or []:
        if not _by_name(mon.get("action_groups"), g):
            return _err(f"Action group '{g}' not found", "ResourceNotFound")
        if g not in rule["action_groups"]:
            rule["action_groups"].append(g)
    for g in p.get("remove_action_groups") or []:
        rule["action_groups"] = [x for x in rule["action_groups"] if x != g]
    return _ok(f"Updated alert rule {rule['name']}")


def op_update_action_group(state: dict, p: dict) -> dict:
    mon = state.setdefault("monitor", {})
    g = _by_name(mon.get("action_groups"), p.get("name") or "")
    if not g:
        return _err("Action group not found", "ResourceNotFound")
    add = p.get("add_receiver")
    if add:
        addr = str(add.get("address") or "").strip()
        if add.get("type", "email") == "email" and ("@" not in addr or " " in addr):
            return _err("An email receiver needs a valid address", "InvalidParameter")
        if _by_name(g["receivers"], add.get("name") or ""):
            return _err(f"Receiver '{add.get('name')}' already exists", "ResourceAlreadyExists")
        g["receivers"].append({"name": add.get("name") or f"rcv-{_hex(4)}", "type": add.get("type", "email"), "address": addr, "enabled": True})
    if p.get("remove_receiver"):
        g["receivers"] = [r for r in g["receivers"] if r["name"] != p["remove_receiver"]]
    if p.get("enable_receiver"):
        r = _by_name(g["receivers"], p["enable_receiver"])
        if not r:
            return _err("Receiver not found", "ResourceNotFound")
        r["enabled"] = True
    return _ok(f"Updated action group {g['name']}")


OPS: dict[str, Callable[..., dict]] = {
    "add_nsg_rule": op_add_nsg_rule, "update_nsg_rule": op_update_nsg_rule, "remove_nsg_rule": op_remove_nsg_rule,
    "associate_nsg": op_associate_nsg, "update_subnet": op_update_subnet, "create_peering": op_create_peering,
    "delete_peering": op_delete_peering, "add_route": op_add_route, "delete_route": op_delete_route,
    "create_route_table": op_create_route_table, "ip_flow_verify": op_ip_flow_verify,
    "test_connectivity": op_test_connectivity, "next_hop_query": op_next_hop, "effective_routes_query": op_effective_routes,
    "detach_disk": op_detach_disk, "resize_disk": op_resize_disk, "create_disk": op_create_disk, "delete_disk": op_delete_disk,
    "snapshot_disk": op_snapshot_disk, "update_storage": op_update_storage, "storage_network_rule": op_storage_network_rule,
    "generate_sas": op_generate_sas, "storage_probe": op_storage_probe, "update_keyvault": op_update_keyvault,
    "kv_set_policy": op_kv_set_policy, "kv_delete_policy": op_kv_delete_policy, "kv_probe": op_kv_probe,
    "assign_role": op_assign_role, "check_access": op_check_access, "set_app_settings": op_set_app_settings,
    "update_web_app": op_update_web_app, "restart_app": op_restart_app, "app_probe": op_app_probe,
    "app_logs": op_app_logs, "update_alert_rule": op_update_alert_rule, "update_action_group": op_update_action_group,
}


def apply(state: dict, action: str, payload: dict, *, session_id: str | None = None) -> dict | None:
    """Graded-session handler. None means "not mine": the engine's own handler runs."""
    if action in ("start_vm", "restart_vm"):
        return op_vm_power(state, payload, mode="start" if action == "start_vm" else "restart", session_id=session_id)
    if action == "vm_action":
        mode = {"start": "start", "stop": "deallocate", "restart": "restart"}.get(payload.get("op") or "start")
        return op_vm_power(state, payload, mode=mode or "start", session_id=session_id)
    if action == "stop_vm":
        return op_vm_power(state, payload, mode="stop", session_id=session_id)
    if action == "deallocate_vm":
        return op_vm_power(state, payload, mode="deallocate", session_id=session_id)
    if action == "resize_vm":
        return op_resize_vm(state, payload, session_id=session_id)
    if action == "attach_disk":
        return op_attach_disk(state, payload, session_id=session_id)
    fn = OPS.get(action)
    if fn:
        res = fn(state, payload)
        if res.get("ok"):
            refresh_peerings(state)
        return res
    return None
