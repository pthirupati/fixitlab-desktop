"""`az` CLI commands for graded Azure labs, on top of `azure_engine.run_command`.

Only active when the session is a graded lab (`state["graded"]`): every other session keeps the original CLI surface
exactly. Each write command goes through `azure_engine.apply_action`, so the portal, the Cloud Shell and a typed
command change the SAME engine state and are graded identically. Flag names follow the Azure CLI reference.
"""

from __future__ import annotations

import json
from typing import Callable

from . import azure_ops as ops

SHORT = {"n": "name", "g": "resource_group", "l": "location", "o": "output", "s": "size"}


def parse(tokens: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    words: list[str] = []
    flags: dict[str, list[str]] = {}
    i = 0
    while i < len(tokens) and not tokens[i].startswith("-"):
        words.append(tokens[i])
        i += 1
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if not tok.startswith("-"):
            continue
        raw = tok.lstrip("-")
        if "=" in raw:
            key, val = raw.split("=", 1)
            vals = [val]
        else:
            key, vals = raw, []
            while i < len(tokens) and (not tokens[i].startswith("-") or (len(tokens[i]) > 1 and tokens[i][1].isdigit())):
                vals.append(tokens[i])
                i += 1
        key = key.replace("-", "_")
        flags[SHORT.get(key, key)] = vals or ["true"]
    return words, flags


def one(flags: dict, *names: str) -> str:
    for n in names:
        if flags.get(n):
            return flags[n][0]
    return ""


def many(flags: dict, *names: str) -> list[str]:
    for n in names:
        if flags.get(n):
            return list(flags[n])
    return []


def _res(r: dict) -> dict:
    if r.get("ok"):
        out = {"ok": True, "rc": 0, "stdout": r.get("message", ""), "stderr": "", "message": r.get("message", "")}
        if r.get("result") is not None and isinstance(r["result"], dict) and r["result"].get("evaluated"):
            out["stdout"] += "\n" + json.dumps(r["result"]["evaluated"], indent=2)
        return out
    err = r.get("error") or "command failed"
    return {"ok": False, "rc": 1, "error": err, "stdout": "", "stderr": f"ERROR: {err}"}


def _need(flags: dict, *names: str) -> str | None:
    missing = [n for n in names if not one(flags, n)]
    return ("the following arguments are required: " + ", ".join("--" + m.replace("_", "-") for m in missing)) if missing else None


def _fail(msg: str) -> dict:
    return {"ok": False, "rc": 2, "error": msg, "stdout": "", "stderr": f"ERROR: {msg}"}


def _table(headers: list[str], rows: list[list]) -> str:
    from .azure_engine import _az_table
    return _az_table(headers, [[str(c) for c in r] for r in rows])


def _out(text: str) -> dict:
    return {"ok": True, "rc": 0, "stdout": text, "stderr": "", "message": text}


def _split_hostport(value: str) -> tuple[str, str]:
    host, _, port = value.rpartition(":")
    return host, port


Handler = Callable[[dict, str, dict], dict]


def build() -> dict[tuple[str, ...], Handler]:
    from .azure_engine import apply_action

    def act(sid: str, action: str, payload: dict) -> dict:
        return _res(apply_action(sid, action, payload))

    H: dict[tuple[str, ...], Handler] = {}

    def cmd(*words: str):
        def deco(fn: Handler) -> Handler:
            H[words] = fn
            return fn
        return deco

    # ── compute ──────────────────────────────────────────────────────────────────────────────────────────────────
    @cmd("vm", "deallocate")
    def _vm_dealloc(st, sid, f):
        return _fail(_need(f, "name")) if _need(f, "name") else act(sid, "deallocate_vm", {"vm_name": ops.last_segment(one(f, "name"))})

    @cmd("vm", "disk", "attach")
    def _vm_disk_attach(st, sid, f):
        if _need(f, "vm_name", "name"):
            return _fail(_need(f, "vm_name", "name"))
        return act(sid, "attach_disk", {"vm_name": one(f, "vm_name"), "disk_name": ops.last_segment(one(f, "name", "disk")),
                                        "lun": one(f, "lun"), "caching": one(f, "caching")})

    @cmd("vm", "disk", "detach")
    def _vm_disk_detach(st, sid, f):
        return act(sid, "detach_disk", {"disk_name": ops.last_segment(one(f, "name", "disk"))})

    @cmd("vm", "show")
    def _vm_show(st, sid, f):
        vm = ops.vm_of(st, ops.last_segment(one(f, "name")))
        if not vm:
            return _fail(f"The Resource 'Microsoft.Compute/virtualMachines/{one(f, 'name')}' was not found")
        keep = ("name", "location", "size", "zone", "power_state", "private_ip", "public_ip", "vnet", "subnet", "nsg", "nic_nsg",
                "os_disk", "data_disks", "identity")
        return _out(json.dumps({k: vm.get(k) for k in keep}, indent=2))

    @cmd("disk", "create")
    def _disk_create(st, sid, f):
        if _need(f, "name"):
            return _fail(_need(f, "name"))
        src = ops.last_segment(one(f, "source"))
        return act(sid, "create_disk", {"name": one(f, "name"), "size_gb": one(f, "size_gb"), "sku": one(f, "sku"), "zone": one(f, "zone"),
                                        "source_snapshot": src, "location": one(f, "location")})

    @cmd("disk", "update")
    def _disk_update(st, sid, f):
        if _need(f, "name", "size_gb"):
            return _fail(_need(f, "name", "size_gb"))
        return act(sid, "resize_disk", {"disk_name": ops.last_segment(one(f, "name")), "size_gb": one(f, "size_gb")})

    @cmd("disk", "delete")
    def _disk_delete(st, sid, f):
        if _need(f, "name"):
            return _fail(_need(f, "name"))
        return act(sid, "delete_disk", {"disk_name": ops.last_segment(one(f, "name"))})

    @cmd("disk", "show")
    def _disk_show(st, sid, f):
        d = ops.disk_of(st, ops.last_segment(one(f, "name")))
        if not d:
            return _fail(f"Disk '{one(f, 'name')}' was not found")
        return _out(json.dumps({k: d.get(k) for k in ("name", "size_gb", "sku", "state", "attached_to", "zone", "location", "source_snapshot", "tags")}, indent=2))

    @cmd("snapshot", "create")
    def _snap_create(st, sid, f):
        if _need(f, "name", "source"):
            return _fail(_need(f, "name", "source"))
        return act(sid, "snapshot_disk", {"disk_name": ops.last_segment(one(f, "source")), "name": one(f, "name")})

    # ── networking ───────────────────────────────────────────────────────────────────────────────────────────────
    def nsg_rule_payload(f: dict) -> dict:
        return {"nsg_name": one(f, "nsg_name"), "name": one(f, "name"), "priority": one(f, "priority"), "access": one(f, "access"),
                "direction": one(f, "direction"), "protocol": one(f, "protocol"),
                "source": ",".join(many(f, "source_address_prefixes", "source_address_prefix")),
                "destination_port": ",".join(many(f, "destination_port_ranges", "destination_port_range")),
                "destination": ",".join(many(f, "destination_address_prefixes", "destination_address_prefix"))}

    @cmd("network", "nsg", "rule", "create")
    def _rule_create(st, sid, f):
        if _need(f, "nsg_name", "name", "priority"):
            return _fail(_need(f, "nsg_name", "name", "priority"))
        return act(sid, "add_nsg_rule", nsg_rule_payload(f))

    @cmd("network", "nsg", "rule", "update")
    def _rule_update(st, sid, f):
        if _need(f, "nsg_name", "name"):
            return _fail(_need(f, "nsg_name", "name"))
        return act(sid, "update_nsg_rule", nsg_rule_payload(f))

    @cmd("network", "nsg", "rule", "show")
    def _rule_show(st, sid, f):
        n = ops.nsg_of(st, one(f, "nsg_name"))
        r = next((x for x in (n or {}).get("rules", []) if x["name"] == one(f, "name")), None)
        return _out(json.dumps(r, indent=2)) if r else _fail("The rule was not found")

    @cmd("network", "nsg", "show")
    def _nsg_show(st, sid, f):
        n = ops.nsg_of(st, one(f, "name"))
        if not n:
            return _fail(f"The Resource 'Microsoft.Network/networkSecurityGroups/{one(f, 'name')}' was not found")
        rows = [[r["priority"], r["name"], r["direction"], r["access"], r["protocol"], r.get("source", "*"), r.get("destination_port", "*")]
                for r in sorted(n["rules"], key=lambda r: (r["direction"], r["priority"]))]
        return _out(_table(["Priority", "Name", "Direction", "Access", "Protocol", "Source", "Ports"], rows))

    @cmd("network", "vnet", "subnet", "update")
    def _subnet_update(st, sid, f):
        if _need(f, "vnet_name", "name"):
            return _fail(_need(f, "vnet_name", "name"))
        vnet, sub = one(f, "vnet_name"), one(f, "name")
        out = None
        if "service_endpoints" in f:
            out = act(sid, "update_subnet", {"vnet": vnet, "subnet": sub, "service_endpoints": many(f, "service_endpoints")})
        if "route_table" in f and (out is None or out["ok"]):
            out = act(sid, "update_subnet", {"vnet": vnet, "subnet": sub, "route_table": ops.last_segment(one(f, "route_table"))})
        if "network_security_group" in f and (out is None or out["ok"]):
            out = act(sid, "associate_nsg", {"vnet": vnet, "subnet": sub, "nsg_name": ops.last_segment(one(f, "network_security_group"))})
        return out or _fail("Nothing to update: give --service-endpoints, --route-table or --network-security-group")

    @cmd("network", "vnet", "subnet", "show")
    def _subnet_show(st, sid, f):
        s = ops.subnet_of(st, one(f, "vnet_name"), one(f, "name"))
        return _out(json.dumps(s, indent=2)) if s else _fail("The subnet was not found")

    @cmd("network", "nic", "list")
    def _nic_list(st, sid, f):
        return _out(_table(["Name", "VM", "Subnet", "Nsg"], [[f"{v['name']}-nic", v["name"], v.get("subnet", ""), v.get("nic_nsg") or ""] for v in st["vms"]]))

    @cmd("network", "nic", "update")
    def _nic_update(st, sid, f):
        if _need(f, "name"):
            return _fail(_need(f, "name"))
        nic = one(f, "name")
        vm = next((v for v in st["vms"] if f"{v['name']}-nic" == nic), None)
        if not vm:
            return _fail(f"The Resource 'Microsoft.Network/networkInterfaces/{nic}' was not found")
        return act(sid, "associate_nsg", {"vm_name": vm["name"], "nsg_name": ops.last_segment(one(f, "network_security_group")) or "None"})

    @cmd("network", "nic", "show-effective-route-table")
    def _nic_routes(st, sid, f):
        nic = one(f, "name")
        vm = next((v for v in st["vms"] if f"{v['name']}-nic" == nic), None)
        if not vm:
            return _fail(f"The Resource 'Microsoft.Network/networkInterfaces/{nic}' was not found")
        r = apply_action(sid, "effective_routes_query", {"vm_name": vm["name"]})
        rows = [[x["source"], x["state"], x["prefix"], x["next_hop_type"], x["next_hop_ip"] or "-", x["name"] or "-"] for x in r.get("routes", [])]
        return _out(_table(["Source", "State", "AddressPrefix", "NextHopType", "NextHopIp", "Name"], rows))

    @cmd("network", "vnet", "peering", "create")
    def _peer_create(st, sid, f):
        if _need(f, "name", "vnet_name", "remote_vnet"):
            return _fail(_need(f, "name", "vnet_name", "remote_vnet"))
        return act(sid, "create_peering", {"name": one(f, "name"), "vnet": one(f, "vnet_name"), "remote_vnet": ops.last_segment(one(f, "remote_vnet")),
                                           "allow_vnet_access": one(f, "allow_vnet_access") or "true",
                                           "allow_forwarded_traffic": one(f, "allow_forwarded_traffic") or "false"})

    @cmd("network", "vnet", "peering", "list")
    def _peer_list(st, sid, f):
        rows = [[p["name"], v["name"], p["remote_vnet"], p["state"]] for v in st["vnets"] if not one(f, "vnet_name") or v["name"] == one(f, "vnet_name")
                for p in v.get("peerings") or []]
        return _out(_table(["Name", "Vnet", "RemoteVnet", "PeeringState"], rows))

    @cmd("network", "vnet", "peering", "delete")
    def _peer_delete(st, sid, f):
        return act(sid, "delete_peering", {"name": one(f, "name"), "vnet": one(f, "vnet_name")})

    @cmd("network", "route-table", "create")
    def _rt_create(st, sid, f):
        return _fail(_need(f, "name")) if _need(f, "name") else act(sid, "create_route_table", {"name": one(f, "name")})

    @cmd("network", "route-table", "list")
    def _rt_list(st, sid, f):
        return _out(_table(["Name", "Routes"], [[r["name"], len(r["routes"])] for r in st.get("route_tables") or []]))

    @cmd("network", "route-table", "route", "create")
    def _route_create(st, sid, f):
        if _need(f, "route_table_name", "name", "address_prefix", "next_hop_type"):
            return _fail(_need(f, "route_table_name", "name", "address_prefix", "next_hop_type"))
        return act(sid, "add_route", {"route_table": one(f, "route_table_name"), "name": one(f, "name"), "prefix": one(f, "address_prefix"),
                                      "next_hop_type": one(f, "next_hop_type"), "next_hop_ip": one(f, "next_hop_ip_address")})

    @cmd("network", "route-table", "route", "delete")
    def _route_delete(st, sid, f):
        return act(sid, "delete_route", {"route_table": one(f, "route_table_name"), "name": one(f, "name")})

    @cmd("network", "route-table", "route", "list")
    def _route_list(st, sid, f):
        rt = ops.route_table_of(st, one(f, "route_table_name"))
        return _out(_table(["Name", "AddressPrefix", "NextHopType", "NextHopIp"], [[r["name"], r["prefix"], r["next_hop_type"], r["next_hop_ip"] or "-"] for r in (rt or {}).get("routes", [])]))

    @cmd("network", "lb", "rule", "create")
    def _lb_rule_create(st, sid, f):
        if _need(f, "lb_name", "name", "frontend_port", "backend_port"):
            return _fail(_need(f, "lb_name", "name", "frontend_port", "backend_port"))
        front, back = one(f, "frontend_port"), one(f, "backend_port")
        if not (front.isdigit() and back.isdigit()):
            return _fail("--frontend-port and --backend-port must be port numbers")
        return act(sid, "create_load_balancer_rule", {"lb": one(f, "lb_name"), "rule_name": one(f, "name"), "frontend_port": front,
                                                      "backend_port": back, "protocol": one(f, "protocol") or "Tcp"})

    @cmd("network", "lb", "rule", "list")
    def _lb_rule_list(st, sid, f):
        lb = next((x for x in st.get("load_balancers") or [] if x.get("name") == one(f, "lb_name")), None)
        if not lb:
            return _fail(_need(f, "lb_name") or f"Load balancer '{one(f, 'lb_name')}' was not found")
        return _out(_table(["Name", "Protocol", "FrontendPort", "BackendPort"],
                           [[r["name"], r["protocol"], r["frontend_port"], r["backend_port"]] for r in lb.get("rules") or []]))

    @cmd("network", "watcher", "test-ip-flow")
    def _ipflow(st, sid, f):
        if _need(f, "vm", "direction", "protocol", "local", "remote"):
            return _fail(_need(f, "vm", "direction", "protocol", "local", "remote"))
        _, lport = _split_hostport(one(f, "local"))
        rip, _rp = _split_hostport(one(f, "remote"))
        return act(sid, "ip_flow_verify", {"vm_name": ops.last_segment(one(f, "vm")), "direction": one(f, "direction"), "protocol": one(f, "protocol"),
                                           "remote_ip": rip, "local_port": lport})

    @cmd("network", "watcher", "show-next-hop")
    def _nexthop(st, sid, f):
        if _need(f, "vm", "dest_ip"):
            return _fail(_need(f, "vm", "dest_ip"))
        return act(sid, "next_hop_query", {"vm_name": ops.last_segment(one(f, "vm")), "dest_ip": one(f, "dest_ip")})

    @cmd("network", "watcher", "test-connectivity")
    def _conn(st, sid, f):
        if _need(f, "source_resource", "dest_port"):
            return _fail(_need(f, "source_resource", "dest_port"))
        dest = one(f, "dest_resource") or one(f, "dest_address")
        if not dest:
            return _fail("the following arguments are required: --dest-resource or --dest-address")
        return act(sid, "test_connectivity", {"source_vm": ops.last_segment(one(f, "source_resource")), "dest": ops.last_segment(dest), "port": one(f, "dest_port")})

    @cmd("network", "public-ip", "list")
    def _pip_list(st, sid, f):
        return _out(_table(["Name", "IpAddress", "Allocation", "AssociatedTo"], [[p["name"], p.get("ip") or "-", p.get("allocation"), p.get("attached_to") or "-"] for p in st.get("public_ips") or []]))

    # ── storage ──────────────────────────────────────────────────────────────────────────────────────────────────
    @cmd("storage", "account", "show")
    def _sa_show(st, sid, f):
        sa = ops.sa_of(st, one(f, "name"))
        if not sa:
            return _fail(f"The Resource 'Microsoft.Storage/storageAccounts/{one(f, 'name')}' was not found")
        keep = ("name", "location", "sku", "network_default_action", "vnet_rules", "ip_rules", "allow_shared_key_access", "allow_blob_public_access", "public_network_access")
        return _out(json.dumps({k: sa.get(k) for k in keep}, indent=2))

    @cmd("storage", "account", "show-connection-string")
    def _sa_conn(st, sid, f):
        sa = ops.sa_of(st, one(f, "name"))
        if not sa:
            return _fail(f"The Resource 'Microsoft.Storage/storageAccounts/{one(f, 'name')}' was not found")
        return _out(json.dumps({"connectionString": f"DefaultEndpointsProtocol=https;AccountName={sa['name']};AccountKey=lab-simulated-key;EndpointSuffix=core.windows.net"}, indent=2))

    @cmd("storage", "account", "list")
    def _sa_list(st, sid, f):
        return _out(_table(["Name", "Location", "Sku", "DefaultAction"], [[s["name"], s["location"], s["sku"], s.get("network_default_action", "Allow")] for s in st.get("storage_accounts") or []]))

    @cmd("storage", "account", "update")
    def _sa_update(st, sid, f):
        if _need(f, "name"):
            return _fail(_need(f, "name"))
        return act(sid, "update_storage", {"account": one(f, "name"), "network_default_action": one(f, "default_action"),
                                           "allow_shared_key_access": one(f, "allow_shared_key_access") or None,
                                           "allow_blob_public_access": one(f, "allow_blob_public_access") or None,
                                           "public_network_access": one(f, "public_network_access")})

    @cmd("storage", "account", "network-rule", "add")
    def _nr_add(st, sid, f):
        if _need(f, "account_name"):
            return _fail(_need(f, "account_name"))
        return act(sid, "storage_network_rule", {"account": one(f, "account_name"), "op": "add", "vnet": one(f, "vnet_name"),
                                                 "subnet": ops.last_segment(one(f, "subnet")), "ip": one(f, "ip_address")})

    @cmd("storage", "account", "network-rule", "remove")
    def _nr_rm(st, sid, f):
        return act(sid, "storage_network_rule", {"account": one(f, "account_name"), "op": "remove", "vnet": one(f, "vnet_name"),
                                                 "subnet": ops.last_segment(one(f, "subnet")), "ip": one(f, "ip_address")})

    @cmd("storage", "account", "network-rule", "list")
    def _nr_list(st, sid, f):
        sa = ops.sa_of(st, one(f, "account_name"))
        if not sa:
            return _fail("Storage account not found")
        return _out(json.dumps({"defaultAction": sa.get("network_default_action"), "virtualNetworkRules": sa.get("vnet_rules"), "ipRules": sa.get("ip_rules")}, indent=2))

    @cmd("storage", "container", "generate-sas")
    def _sas(st, sid, f):
        if _need(f, "account_name", "name", "permissions", "expiry"):
            return _fail(_need(f, "account_name", "name", "permissions", "expiry"))
        as_user = "as_user" in f or one(f, "auth_mode") == "login"
        r = apply_action(sid, "generate_sas", {"account": one(f, "account_name"), "container": one(f, "name"), "permissions": one(f, "permissions"),
                                               "expiry": one(f, "expiry"), "kind": "user-delegation" if as_user else "service"})
        if not r.get("ok"):
            return _res(r)
        return _out(f'"{r["sas"]["token"]}"\n(SAS id {r["sas"]["id"]}: pass it to --sas-token as {r["sas"]["id"]})')

    @cmd("storage", "blob", "list")
    def _blob_list(st, sid, f):
        if _need(f, "account_name", "container_name"):
            return _fail(_need(f, "account_name", "container_name"))
        mode = one(f, "auth_mode")
        auth, extra = ("key", {}) if mode == "key" else ("entra", {"principal": ops.ADMIN_PRINCIPAL})
        if one(f, "sas_token"):
            auth, extra = "sas", {"sas": one(f, "sas_token")}
        r = apply_action(sid, "storage_probe", {"account": one(f, "account_name"), "auth": auth, "operation": "list", **extra})
        res = r.get("result") or {}
        if r.get("ok") and res.get("ok"):
            return _out("Name\n----\ninvoice-001.pdf\ninvoice-002.pdf")
        return _fail(f"{res.get('code', 'Error')}: {res.get('message', r.get('error'))}" + (f"\n{res['detail']}" if res.get("detail") else ""))

    # ── key vault / rbac ─────────────────────────────────────────────────────────────────────────────────────────
    @cmd("keyvault", "show")
    def _kv_show(st, sid, f):
        kv = ops.kv_of(st, one(f, "name"))
        if not kv:
            return _fail(f"The Resource 'Microsoft.KeyVault/vaults/{one(f, 'name')}' was not found")
        return _out(json.dumps({"name": kv["name"], "enableRbacAuthorization": kv.get("rbac_authorization"), "accessPolicies": kv.get("access_policies"),
                                "enableSoftDelete": kv.get("soft_delete"), "enablePurgeProtection": kv.get("purge_protection")}, indent=2))

    @cmd("keyvault", "update")
    def _kv_update(st, sid, f):
        if _need(f, "name", "enable_rbac_authorization"):
            return _fail(_need(f, "name", "enable_rbac_authorization"))
        return act(sid, "update_keyvault", {"vault": one(f, "name"), "rbac_authorization": one(f, "enable_rbac_authorization")})

    @cmd("keyvault", "set-policy")
    def _kv_setpol(st, sid, f):
        who = one(f, "object_id", "spn", "upn")
        if _need(f, "name") or not who:
            return _fail("the following arguments are required: --name, --object-id/--spn/--upn")
        return act(sid, "kv_set_policy", {"vault": one(f, "name"), "principal": who, "secret_permissions": many(f, "secret_permissions")})

    @cmd("keyvault", "delete-policy")
    def _kv_delpol(st, sid, f):
        return act(sid, "kv_delete_policy", {"vault": one(f, "name"), "principal": one(f, "object_id", "spn", "upn")})

    @cmd("keyvault", "secret", "show")
    def _kv_secret(st, sid, f):
        if _need(f, "vault_name", "name"):
            return _fail(_need(f, "vault_name", "name"))
        r = apply_action(sid, "kv_probe", {"vault": one(f, "vault_name"), "principal": ops.ADMIN_PRINCIPAL, "operation": "getSecret"})
        res = r.get("result") or {}
        if res.get("ok"):
            return _out(json.dumps({"name": one(f, "name"), "value": "<secret value hidden in the lab>"}, indent=2))
        return _fail(f"(Forbidden) {res.get('message')}\nCode: Forbidden\n{res.get('detail', '')}")

    @cmd("role", "assignment", "list")
    def _ra_list(st, sid, f):
        who, scope = one(f, "assignee"), one(f, "scope")
        rows = [[r["id"], r["principal"], r["role"], r["scope"]] for r in st.get("role_assignments") or []
                if (not who or r["principal"] == who) and (not scope or ops.scope_contains(scope, r["scope"]) or ("all" in f and ops.scope_contains(r["scope"], scope)) or "all" in f)]
        return _out(_table(["Id", "Principal", "Role", "Scope"], rows))

    @cmd("role", "assignment", "delete")
    def _ra_delete(st, sid, f):
        rid_ = one(f, "ids", "id")
        if not rid_:
            who, role, scope = one(f, "assignee"), one(f, "role"), one(f, "scope")
            hit = [r for r in st.get("role_assignments") or [] if r["principal"] == who and (not role or r["role"] == role) and (not scope or r["scope"].lower() == scope.lower())]
            if not who or len(hit) != 1:
                return _fail("Give --ids, or --assignee with --role/--scope matching exactly one assignment")
            rid_ = hit[0]["id"]
        return act(sid, "remove_role_assignment", {"id": rid_})

    @cmd("role", "definition", "list")
    def _role_defs(st, sid, f):
        return _out(_table(["RoleName", "Actions", "DataActions"], [[n, len(d["actions"]), len(d["dataActions"])] for n, d in sorted(ops.ROLE_DEFS.items())]))

    # ── apps ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def _settings(f: dict) -> dict:
        out = {}
        for kv in many(f, "settings"):
            k, _, v = kv.partition("=")
            out[k] = v
        return out

    for group, label in (("webapp", "web"), ("functionapp", "function")):
        def mk(label=label):
            @cmd(group, "config", "appsettings", "set")
            def _set(st, sid, f):
                if _need(f, "name") or not many(f, "settings"):
                    return _fail("the following arguments are required: --name/-n, --settings")
                return act(sid, "set_app_settings", {"app": one(f, "name"), "settings": _settings(f)})

            @cmd(group, "config", "appsettings", "delete")
            def _del(st, sid, f):
                return act(sid, "set_app_settings", {"app": one(f, "name"), "settings": {}, "remove": many(f, "setting_names")})

            @cmd(group, "config", "appsettings", "list")
            def _lst(st, sid, f):
                a = ops.app_of(st, one(f, "name"))
                if not a:
                    return _fail(f"The Resource 'Microsoft.Web/sites/{one(f, 'name')}' was not found")
                return _out(json.dumps([{"name": s["name"], "value": s["value"]} for s in a.get("app_settings") or []], indent=2))

            @cmd(group, "restart")
            def _restart(st, sid, f):
                return act(sid, "restart_app", {"app": one(f, "name")})

            @cmd(group, "show")
            def _show(st, sid, f):
                a = ops.app_of(st, one(f, "name"))
                if not a:
                    return _fail(f"The Resource 'Microsoft.Web/sites/{one(f, 'name')}' was not found")
                return _out(json.dumps({k: a.get(k) for k in ("name", "state", "plan", "runtime", "https_only", "always_on", "url", "code_language") if k in a}, indent=2))
        mk()

    @cmd("webapp", "update")
    def _wa_update(st, sid, f):
        return act(sid, "update_web_app", {"name": one(f, "name"), "https_only": one(f, "https_only") or None})

    @cmd("webapp", "probe")
    def _wa_probe(st, sid, f):
        return act(sid, "app_probe", {"app": one(f, "name"), "scheme": one(f, "scheme") or "https"})

    @cmd("webapp", "log", "tail")
    def _wa_logs(st, sid, f):
        return act(sid, "app_logs", {"app": one(f, "name")})

    @cmd("sql", "server", "list")
    def _sql_list(st, sid, f):
        return _out(_table(["Name", "FullyQualifiedDomainName", "State"], [[s["name"], s["fqdn"], s["state"]] for s in st.get("sql_servers") or []]))

    # ── monitor ──────────────────────────────────────────────────────────────────────────────────────────────────
    @cmd("monitor", "metrics", "alert", "list")
    def _al_list(st, sid, f):
        rows = [[r["name"], str(r.get("enabled")), ",".join(ops.last_segment(s) for s in r.get("scopes", [])), f"{r.get('metric')} {r.get('operator')} {r.get('threshold')}"] for r in (st.get("monitor") or {}).get("alert_rules", [])]
        return _out(_table(["Name", "Enabled", "Scopes", "Condition"], rows))

    @cmd("monitor", "metrics", "alert", "show")
    def _al_show(st, sid, f):
        r = ops._by_name((st.get("monitor") or {}).get("alert_rules"), one(f, "name"))
        return _out(json.dumps(r, indent=2)) if r else _fail("The alert rule was not found")

    @cmd("monitor", "metrics", "alert", "update")
    def _al_update(st, sid, f):
        if _need(f, "name"):
            return _fail(_need(f, "name"))
        p: dict = {"name": one(f, "name"), "enabled": one(f, "enabled") or None, "add_scopes": many(f, "add_scopes"),
                   "remove_scopes": many(f, "remove_scopes"), "add_action_groups": many(f, "add_actions"), "remove_action_groups": many(f, "remove_actions")}
        cond = " ".join(many(f, "condition"))
        if cond:
            import re
            m = re.match(r"^(?:avg|min|max|total)\s+(.+?)\s*(>=|<=|>|<|==)\s*([0-9.]+)$", cond.strip())
            if not m:
                return _fail('--condition must look like "avg Percentage CPU > 80"')
            p["threshold"] = m.group(3)
            p["operator"] = {">": "GreaterThan", ">=": "GreaterThanOrEqual", "<": "LessThan", "<=": "LessThanOrEqual", "==": "Equals"}[m.group(2)]
        return act(sid, "update_alert_rule", p)

    @cmd("monitor", "action-group", "list")
    def _ag_list(st, sid, f):
        return _out(_table(["Name", "Receivers"], [[g["name"], len(g["receivers"])] for g in (st.get("monitor") or {}).get("action_groups", [])]))

    @cmd("monitor", "action-group", "show")
    def _ag_show(st, sid, f):
        g = ops._by_name((st.get("monitor") or {}).get("action_groups"), one(f, "name"))
        return _out(json.dumps(g, indent=2)) if g else _fail("The action group was not found")

    @cmd("monitor", "action-group", "update")
    def _ag_update(st, sid, f):
        if _need(f, "name"):
            return _fail(_need(f, "name"))
        p: dict = {"name": one(f, "name")}
        add = many(f, "add_action")
        if add:
            if len(add) < 3 or add[0] != "email":
                return _fail("--add-action takes: email NAME ADDRESS")
            p["add_receiver"] = {"type": "email", "name": add[1], "address": add[2]}
        if one(f, "remove_action"):
            p["remove_receiver"] = one(f, "remove_action")
        return act(sid, "update_action_group", p)

    @cmd("monitor", "metrics", "list")
    def _metrics(st, sid, f):
        vm = ops.vm_of(st, ops.last_segment(one(f, "resource")))
        metric = " ".join(many(f, "metric")) or "Percentage CPU"
        if not vm:
            return _fail("The resource was not found")
        val = ops.vm_metric(st, vm, metric)
        return _out(f"{metric} (average, last 5 min) on {vm['name']}: " + ("no data (VM is not running)" if val is None else f"{val}"))

    @cmd("consumption", "usage", "list")
    def _cost(st, sid, f):
        b = ops.billing(st)
        return _out(_table(["Resource", "Type", "State", "MonthlyEstimate"], [[i["resource"], i["type"], i["state"], f"{i['monthly']:.2f}"] for i in b["items"]]) + f"\nTotal {b['total']:.2f} ({b['note']})")

    return H


_CACHE: dict[tuple[str, ...], Handler] | None = None


def handle(state: dict, session_id: str, tokens: list[str]) -> dict | None:
    """Run an extended command for a graded lab, or None when the original CLI should answer."""
    global _CACHE
    if not state.get("graded"):
        return None
    if _CACHE is None:
        _CACHE = build()
    words, flags = parse(tokens)
    for n in range(min(len(words), 4), 0, -1):
        fn = _CACHE.get(tuple(words[:n]))
        if fn:
            if "help" in flags or "h" in flags:
                return _out(f"az {' '.join(words[:n])}: see Microsoft Learn for the full flag list.")
            return fn(state, session_id, flags)
    return None
