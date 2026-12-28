"""Project what a graded Terraform lab created into the matching cloud console and the lab terminal.

A graded lab keeps its cloud in `state["tfw"]["cloud"]`, and that store alone is what the grader reads. This module copies it,
one way, into the AWS / Azure / Google console engines and vCenter for the same lab session, and registers the instances as
SSH peers of the lab terminal. It never writes to `tfw`, so nothing done in a console can change a grade.

Rows it writes carry `managedBy: terraform`; a projection replaces exactly those, so anything created by hand in a console
stays. Power state and uploaded objects are kept across re-applies for the same resource.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from django.core.cache import cache

logger = logging.getLogger(__name__)

MARK = "terraform"
VM_NOTE = "Managed by Terraform"
REGION = "us-east-1"
_PROVIDER_OF_PREFIX = {"aws": "aws", "azurerm": "azure", "google": "gcp", "vsphere": "vmware"}
_SSH_USER = {"aws": "ec2-user", "azure": "azureuser", "gcp": "ubuntu", "vmware": "root"}


def applies_to(slug: str | None) -> bool:
    from . import terraform_labs
    return terraform_labs.LABS.has_lab(slug)


def _provider(rtype: str) -> str:
    return _PROVIDER_OF_PREFIX.get(str(rtype).split("_")[0], "")


def _objects(tf_state: dict) -> list[dict]:
    """Cloud objects of the lab as [{type, address, attrs}], oldest first."""
    from . import terraform_graded
    tfw = tf_state.get("tfw") or {}
    addresses = {(e["type"], str(e.get("id"))): a for a, e in terraform_graded.current_state_obj(tf_state)["resources"].items()}
    rows = sorted((tfw.get("cloud") or {}).values(), key=lambda r: r.get("gen", 0))
    return [{"type": r["type"], "attrs": r["attrs"], "address": addresses.get((r["type"], str(r["attrs"].get("id"))), "")}
            for r in rows]


def _digest(objs: list[dict]) -> str:
    return hashlib.blake2b(json.dumps(objs, sort_keys=True, default=str).encode(), digest_size=16).hexdigest()


def _of(objs: list[dict], *types: str) -> list[dict]:
    return [o for o in objs if o["type"] in types]


def _seg(value: Any) -> str:
    return str(value or "").rstrip("/").split("/")[-1]


def _label(o: dict) -> str:
    a = o["attrs"]
    tags = a.get("tags") if isinstance(a.get("tags"), dict) else {}
    return str(tags.get("Name") or a.get("name") or (o["address"].split(".", 1)[-1] if o["address"] else "") or a.get("id"))


def _hex(*parts: Any, n: int = 17) -> str:
    return hashlib.blake2b("|".join(map(str, parts)).encode(), digest_size=16).hexdigest()[:n]


def _replace_rows(state: dict, key: str, rows: list[dict]) -> None:
    """Swap the Terraform-owned rows of one collection, leaving hand-made rows alone."""
    state[key] = [r for r in state.get(key) or [] if r.get("managedBy") != MARK] + [{**r, "managedBy": MARK} for r in rows]


def _previous(state: dict, key: str, field: str = "id") -> dict:
    return {r.get(field): r for r in state.get(key) or [] if r.get("managedBy") == MARK}


# ── AWS ──────────────────────────────────────────────────────────────────────

_AWS_EMPTY = ("instances", "volumes", "snapshots", "elasticIps", "keyPairs", "amis", "s3Buckets", "natGateways", "vpcEndpoints",
              "iamUsers", "iamGroups", "iamRoles", "iamPolicies", "cwAlarms", "cwDashboards", "loadBalancers", "targetGroups",
              "autoScalingGroups", "logGroups", "git_history", "importImageTasks")


def _aws_account(session_id: str, slug: str) -> dict | None:
    """The session's AWS console world, made into an account that holds only the default VPC and Terraform's objects."""
    from . import aws_engine as ae
    entry = ae._load(session_id)
    if entry and entry["state"].get("terraform_managed"):
        return entry
    if entry and entry["state"].get("graded"):
        return None  # a graded AWS lab owns this world (cross-technology labs)
    state = ae._base_state()
    ae.ensure_v2(state)
    for key in _AWS_EMPTY:
        state[key] = []
    state["securityGroups"] = [g for g in state.get("securityGroups") or [] if g.get("name") == "default"]
    for resources in (state.get("genericResources") or {}).values():
        for name in resources:
            resources[name] = []
    state["goal"] = {"title": "Terraform-managed AWS account", "objective": "What your Terraform configuration created is listed here."}
    state["broken"], state["terraform_managed"] = {}, True
    return {"session_id": str(session_id), "scenario_slug": slug, "state": state}


def _sg_rules(rows: list[dict], sg_id: str) -> list[dict]:
    out = []
    for i, rule in enumerate(rows):
        lo, hi = rule.get("from_port"), rule.get("to_port")
        proto = str(rule.get("protocol") or "tcp")
        sources = list(rule.get("cidr_blocks") or []) + list(rule.get("security_groups") or [])
        for j, source in enumerate(sources or [""]):
            out.append({"id": f"sgr-{_hex(sg_id, i, j, lo, hi, source, n=10)}", "type": "All traffic" if proto == "-1" else "Custom",
                        "protocol": "All" if proto == "-1" else proto.upper(), "from": lo, "to": hi, "source": source,
                        "description": rule.get("description") or ""})
    return out


def _generic(state: dict, service: str, resource: str, rows: list[dict]) -> None:
    bucket = state.setdefault("genericResources", {}).setdefault(service, {})
    _replace_rows(bucket, resource, rows)


def _aws_rows(state: dict, objs: list[dict]) -> list[dict]:
    """Rewrite the Terraform-owned AWS rows; returns the instance rows (for SSH registration)."""
    subnets = {o["attrs"]["id"]: o["attrs"] for o in _of(objs, "aws_subnet")}
    before_inst, before_bkt = _previous(state, "instances"), _previous(state, "s3Buckets", "name")

    _replace_rows(state, "vpcs", [{"id": a["id"], "region": REGION, "name": _label(o), "cidr": a.get("cidr_block"), "state": "available",
                                   "isDefault": False, "dnsHostnames": bool(a.get("enable_dns_hostnames")),
                                   "dnsSupport": a.get("enable_dns_support") is not False, "tenancy": "default"}
                                  for o in _of(objs, "aws_vpc") for a in [o["attrs"]]])
    _replace_rows(state, "subnets", [{"id": a["id"], "region": REGION, "name": _label(o), "vpcId": a.get("vpc_id"),
                                      "cidr": a.get("cidr_block"), "az": a.get("availability_zone"), "availableIps": 251,
                                      "mapPublicIp": bool(a.get("map_public_ip_on_launch")), "isDefault": False}
                                     for o in _of(objs, "aws_subnet") for a in [o["attrs"]]])
    _replace_rows(state, "internetGateways", [{"id": a["id"], "region": REGION, "name": _label(o), "vpcId": a.get("vpc_id"),
                                               "state": "attached" if a.get("vpc_id") else "detached"}
                                              for o in _of(objs, "aws_internet_gateway") for a in [o["attrs"]]])

    tables = []
    vpc_cidr = {o["attrs"]["id"]: o["attrs"].get("cidr_block") for o in _of(objs, "aws_vpc")}
    for o in _of(objs, "aws_route_table"):
        a = o["attrs"]
        routes = [{"dest": vpc_cidr.get(a.get("vpc_id")) or "local", "target": "local"}]
        routes += [{"dest": r["attrs"].get("destination_cidr_block"),
                    "target": r["attrs"].get("nat_gateway_id") or r["attrs"].get("gateway_id")}
                   for r in _of(objs, "aws_route") if r["attrs"].get("route_table_id") == a["id"]]
        tables.append({"id": a["id"], "region": REGION, "name": _label(o), "vpcId": a.get("vpc_id"), "main": False, "routes": routes,
                       "associations": [x["attrs"].get("subnet_id") for x in _of(objs, "aws_route_table_association")
                                        if x["attrs"].get("route_table_id") == a["id"]]})
    _replace_rows(state, "routeTables", tables)

    _replace_rows(state, "natGateways", [{"id": a["id"], "region": REGION, "subnetId": a.get("subnet_id"),
                                          "vpcId": (subnets.get(a.get("subnet_id")) or {}).get("vpc_id"),
                                          "allocationId": a.get("allocation_id"), "publicIp": a.get("public_ip"), "state": "available"}
                                         for o in _of(objs, "aws_nat_gateway") for a in [o["attrs"]]])
    _replace_rows(state, "elasticIps", [{"allocationId": a["id"], "region": REGION, "publicIp": a.get("public_ip"),
                                         "associationId": "", "instanceId": "", "domain": a.get("domain") or "vpc"}
                                        for o in _of(objs, "aws_eip") for a in [o["attrs"]]])

    groups = []
    for o in _of(objs, "aws_security_group"):
        a = o["attrs"]
        extra = [r["attrs"] for r in _of(objs, "aws_security_group_rule") if r["attrs"].get("security_group_id") == a["id"]]
        sides = {}
        for side in ("ingress", "egress"):
            rules = list(a.get(side) or [])
            rules += [{**r, "security_groups": [r["source_security_group_id"]] if r.get("source_security_group_id") else []}
                      for r in extra if r.get("type") == side]
            sides[side] = _sg_rules(rules, a["id"] + side)
        groups.append({"id": a["id"], "region": REGION, "name": a.get("name"), "description": a.get("description") or "",
                       "vpcId": a.get("vpc_id") or "", "inbound": sides["ingress"], "outbound": sides["egress"]})
    _replace_rows(state, "securityGroups", groups)

    instances, volumes, names = [], [], set()
    for o in _of(objs, "aws_instance"):
        a = o["attrs"]
        name, base, n = _label(o), _label(o), 1
        while name in names:
            n += 1
            name = f"{base}-{n}"
        names.add(name)
        old = before_inst.get(a["id"]) or {}
        tags = dict(a.get("tags") or {})
        volume = f"vol-0{_hex(a['id'], 'root')}"
        row = {"id": a["id"], "region": REGION, "name": name, "state": old.get("state") or "running", "amiId": a.get("ami"),
               "os": "amazon-linux-2023", "type": a.get("instance_type"), "az": a.get("availability_zone"),
               "subnetId": a.get("subnet_id") or "", "vpcId": (subnets.get(a.get("subnet_id")) or {}).get("vpc_id") or "",
               "publicIp": a.get("public_ip") or "", "privateIp": a.get("private_ip") or "", "keyName": a.get("key_name") or "",
               "securityGroups": list(a.get("vpc_security_group_ids") or []), "iamRole": a.get("iam_instance_profile") or "",
               "monitoring": "enabled" if a.get("monitoring") else "disabled", "rootDevice": "/dev/xvda", "rootVolume": volume,
               "launchTime": old.get("launchTime") or "", "statusChecks": old.get("statusChecks") or "2/2", "tenancy": "default",
               "architecture": "x86_64", "tags": tags, "terraformAddress": o["address"]}
        if old.get("_transition"):
            row["_transition"] = old["_transition"]
        instances.append(row)
        volumes.append({"id": volume, "region": REGION, "size": 8, "type": "gp3", "state": "in-use", "az": row["az"],
                        "encrypted": False, "attachedTo": a["id"], "device": "/dev/xvda", "created": ""})
    _replace_rows(state, "instances", instances)
    _replace_rows(state, "volumes", volumes)

    buckets = []
    for o in _of(objs, "aws_s3_bucket"):
        a = o["attrs"]
        versioned = any((v["attrs"].get("bucket") == a["id"]) and
                        any(c.get("status") == "Enabled" for c in v["attrs"].get("versioning_configuration") or [])
                        for v in _of(objs, "aws_s3_bucket_versioning"))
        blocked = any(p["attrs"].get("bucket") == a["id"] and p["attrs"].get("block_public_policy")
                      for p in _of(objs, "aws_s3_bucket_public_access_block"))
        buckets.append({"name": a["id"], "region": REGION, "created": "", "versioning": versioned,
                        "publicAccess": "Bucket and objects not public" if blocked else "Objects can be public",
                        "encryption": "SSE-S3", "website": False, "objects": (before_bkt.get(a["id"]) or {}).get("objects") or []})
    _replace_rows(state, "s3Buckets", buckets)

    _replace_rows(state, "iamRoles", [{"id": "AROA" + _hex(a["id"], n=16).upper(), "name": a["id"], "created": "",
                                       "trustedEntity": str(a.get("assume_role_policy") or "")[:120], "policies": []}
                                      for o in _of(objs, "aws_iam_role") for a in [o["attrs"]]])
    _replace_rows(state, "logGroups", [{"name": a["id"], "region": REGION, "retentionDays": a.get("retention_in_days") or 0}
                                       for o in _of(objs, "aws_cloudwatch_log_group") for a in [o["attrs"]]])
    tagged = {"tags": {}, "region": REGION, "created": ""}
    _generic(state, "rds", "databases", [{**tagged, "id": a["id"], "name": a["id"], "engine": f"{a.get('engine')} {a.get('engine_version')}",
                                          "class": a.get("instance_class"), "storage": a.get("allocated_storage"),
                                          "multiAz": bool(a.get("multi_az")), "status": "available", "endpoint": a.get("endpoint")}
                                         for o in _of(objs, "aws_db_instance") for a in [o["attrs"]]])
    _generic(state, "sqs", "queues", [{**tagged, "id": a["id"], "name": a["id"], "type": "FIFO" if str(a["id"]).endswith(".fifo") else "Standard",
                                       "visibilityTimeout": a.get("visibility_timeout_seconds"), "messages": 0, "status": "Active"}
                                      for o in _of(objs, "aws_sqs_queue") for a in [o["attrs"]]])
    aliases = {o["attrs"].get("target_key_id"): o["attrs"].get("name") for o in _of(objs, "aws_kms_alias")}
    _generic(state, "kms", "keys", [{**tagged, "id": a["id"], "name": aliases.get(a["id"]) or a.get("description") or a["id"],
                                     "usage": "Encrypt and decrypt", "rotation": "Enabled" if a.get("enable_key_rotation") else "Disabled",
                                     "status": "Enabled"} for o in _of(objs, "aws_kms_key") for a in [o["attrs"]]])
    return instances


# ── Azure / Google ───────────────────────────────────────────────────────────

_AZURE_EMPTY = ("vnets", "nsgs", "vms", "disks", "storage_accounts", "key_vaults", "public_ips", "load_balancers", "snapshots")
_GCP_EMPTY = ("firewall_rules", "disks", "instances", "buckets", "snapshots", "forwarding_rules", "routes")


def _plain_account(engine, session_id: str, slug: str, provider: str) -> dict | None:
    """Like `_aws_account` for Azure and Google: keep the one container the engine needs, drop the demo resources."""
    entry = engine._load(session_id)
    if entry and entry["state"].get("terraform_managed"):
        return entry
    if entry and entry["state"].get("graded"):
        return None
    entry = engine._ensure(session_id, slug)
    state = entry["state"]
    if state.get("graded"):
        return None
    for key in _AZURE_EMPTY if provider == "azure" else _GCP_EMPTY:
        if key in state:
            state[key] = []
    if provider == "azure":
        state["resource_groups"] = [{"name": "NetworkWatcherRG", "location": "eastus", "resources": 0}]
    else:
        state["networks"] = [{"name": "default", "mode": "auto", "subnets": []}]
    state["broken"], state["terraform_managed"] = {}, True
    return entry


def _azure_rows(state: dict, objs: list[dict]) -> list[dict]:
    by_id = {o["attrs"]["id"]: o["attrs"] for o in objs}
    before = _previous(state, "vms", "name")
    _replace_rows(state, "resource_groups", [{"name": a["name"], "location": a.get("location"), "resources": 0}
                                             for o in _of(objs, "azurerm_resource_group") for a in [o["attrs"]]])
    _replace_rows(state, "vnets", [{
        "name": a["name"], "resource_group": a.get("resource_group_name"), "location": a.get("location"),
        "address_space": ", ".join(a.get("address_space") or []),
        "subnets": [{"name": s["attrs"]["name"], "address_prefix": (s["attrs"].get("address_prefixes") or [""])[0], "nsg": ""}
                    for s in _of(objs, "azurerm_subnet") if s["attrs"].get("virtual_network_name") == a["name"]]}
        for o in _of(objs, "azurerm_virtual_network") for a in [o["attrs"]]])
    _replace_rows(state, "nsgs", [{
        "id": a["id"], "name": a["name"], "resource_group": a.get("resource_group_name"), "location": a.get("location"), "attached_to": [],
        "rules": [{"name": r.get("name"), "priority": r.get("priority"), "direction": r.get("direction"), "access": r.get("access"),
                   "protocol": r.get("protocol"), "source": r.get("source_address_prefix") or "*",
                   "destination_port": r.get("destination_port_range") or "*"} for r in a.get("security_rule") or []]
                 + [{"name": "DenyAllInbound", "priority": 4096, "direction": "Inbound", "access": "Deny", "protocol": "*",
                     "source": "*", "destination_port": "*", "system": True}]}
        for o in _of(objs, "azurerm_network_security_group") for a in [o["attrs"]]])

    vms, disks = [], []
    for o in _of(objs, "azurerm_linux_virtual_machine", "azurerm_windows_virtual_machine"):
        a = o["attrs"]
        nic = by_id.get((a.get("network_interface_ids") or [None])[0]) or {}
        subnet = by_id.get(((nic.get("ip_configuration") or [{}])[0]).get("subnet_id")) or {}
        image = (a.get("source_image_reference") or [{}])[0]
        disk = (a.get("os_disk") or [{}])[0]
        os_name = " ".join(str(image.get(k) or "") for k in ("offer", "sku")).strip() or "linux"
        old = before.get(a["name"]) or {}
        os_disk = f"{a['name']}_OsDisk"
        vms.append({"id": a["id"], "name": a["name"], "resource_group": a.get("resource_group_name"), "location": a.get("location"),
                    "size": a.get("size"), "os": os_name, "image": os_name, "power_state": old.get("power_state") or "running",
                    "provisioning_state": "Succeeded", "private_ip": a.get("private_ip_address"),
                    "public_ip": a.get("public_ip_address") or None, "vnet": subnet.get("virtual_network_name") or "",
                    "subnet": subnet.get("name") or "", "nsg": "", "os_disk": os_disk,
                    "os_disk_sku": disk.get("storage_account_type"), "os_disk_gb": disk.get("disk_size_gb") or 30, "data_disks": [],
                    "_transition": old.get("_transition"), "lab_managed": True, "admin_username": a.get("admin_username"),
                    "authentication_type": "sshPublicKey" if a.get("admin_ssh_key") else "password"})
        disks.append({"id": f"{a['id']}-osdisk", "name": os_disk, "resource_group": a.get("resource_group_name"),
                      "size_gb": disk.get("disk_size_gb") or 30, "sku": disk.get("storage_account_type"), "state": "Attached",
                      "attached_to": a["name"], "os_disk": True})
    disks += [{"id": a["id"], "name": a["name"], "resource_group": a.get("resource_group_name"), "size_gb": a.get("disk_size_gb") or 4,
               "sku": a.get("storage_account_type"), "state": "Unattached", "attached_to": None, "os_disk": False}
              for o in _of(objs, "azurerm_managed_disk") for a in [o["attrs"]]]
    owners = {(by_id.get((v["attrs"].get("network_interface_ids") or [None])[0]) or {}).get("id"): v["attrs"]["name"]
              for v in _of(objs, "azurerm_linux_virtual_machine", "azurerm_windows_virtual_machine")}
    attached = {cfg.get("public_ip_address_id"): owners.get(n["attrs"]["id"])
                for n in _of(objs, "azurerm_network_interface") for cfg in n["attrs"].get("ip_configuration") or []}
    _replace_rows(state, "public_ips", [{
        "id": a["id"], "name": a["name"], "resource_group": a.get("resource_group_name"), "ip": a.get("ip_address"),
        "sku": a.get("sku") or "Standard", "allocation": a.get("allocation_method"), "attached_to": attached.get(a["id"])}
        for o in _of(objs, "azurerm_public_ip") for a in [o["attrs"]]])
    _replace_rows(state, "vms", vms)
    _replace_rows(state, "disks", disks)
    _replace_rows(state, "storage_accounts", [{
        "id": a["id"], "name": a["name"], "resource_group": a.get("resource_group_name"), "location": a.get("location"),
        "sku": f"{a.get('account_tier')}_{a.get('account_replication_type')}", "kind": "StorageV2", "access_tier": "Hot",
        "https_only": True, "blob_containers": []} for o in _of(objs, "azurerm_storage_account") for a in [o["attrs"]]])
    return vms


def _gcp_rows(state: dict, objs: list[dict]) -> list[dict]:
    before = _previous(state, "instances", "name")
    _replace_rows(state, "networks", [{
        "name": a["name"], "mode": "auto" if a.get("auto_create_subnetworks") else "custom",
        "subnets": [{"name": s["attrs"]["name"], "region": s["attrs"].get("region") or "us-central1", "range": s["attrs"].get("ip_cidr_range")}
                    for s in _of(objs, "google_compute_subnetwork") if _seg(s["attrs"].get("network")) == a["name"]]}
        for o in _of(objs, "google_compute_network") for a in [o["attrs"]]])
    rules = []
    for o in _of(objs, "google_compute_firewall"):
        a = o["attrs"]
        action = "ALLOW" if a.get("allow") else "DENY"
        specs = a.get("allow") or a.get("deny") or []
        rules.append({"id": a["id"], "name": a["name"], "network": _seg(a.get("network")), "direction": a.get("direction") or "INGRESS",
                      "priority": a.get("priority", 1000), "action": action, "source_ranges": a.get("source_ranges") or [],
                      "protocols": ",".join(f"{s.get('protocol')}:{p}" for s in specs for p in (s.get("ports") or ["all"])),
                      "target_tags": a.get("target_tags") or []})
    _replace_rows(state, "firewall_rules", rules)

    instances, disks = [], []
    for o in _of(objs, "google_compute_instance"):
        a = o["attrs"]
        nic = (a.get("network_interface") or [{}])[0]
        boot = (a.get("boot_disk") or [{}])[0]
        init = (boot.get("initialize_params") or [{}])[0]
        old = before.get(a["name"]) or {}
        instances.append({"id": a["id"], "name": a["name"], "zone": a.get("zone"), "machine_type": a.get("machine_type"),
                          "os": init.get("image") or "debian-cloud/debian-12", "status": old.get("status") or "RUNNING",
                          "internal_ip": nic.get("network_ip"), "external_ip": ((nic.get("access_config") or [{}])[0]).get("nat_ip"),
                          "network": _seg(nic.get("network")) or "default", "subnet": _seg(nic.get("subnetwork")),
                          "tags": a.get("tags") or [], "labels": a.get("labels") or {}, "boot_disk": a["name"], "extra_disks": [],
                          "_transition": old.get("_transition")})
        disks.append({"id": f"{a['id']}-boot", "name": a["name"], "zone": a.get("zone"), "size_gb": init.get("size") or 10,
                      "type": init.get("type") or "pd-balanced", "state": "READY", "attached_to": a["name"], "boot": True})
    disks += [{"id": a["id"], "name": a["name"], "zone": a.get("zone") or "us-central1-a", "size_gb": a.get("size") or 500,
               "type": a.get("type"), "state": "READY", "attached_to": None, "boot": False}
              for o in _of(objs, "google_compute_disk") for a in [o["attrs"]]]
    _replace_rows(state, "instances", instances)
    _replace_rows(state, "disks", disks)
    _replace_rows(state, "buckets", [{"name": a["name"], "location": a.get("location"), "storage_class": a.get("storage_class"), "objects": []}
                                     for o in _of(objs, "google_storage_bucket") for a in [o["attrs"]]])
    return instances


# ── SSH peers ────────────────────────────────────────────────────────────────

def _add_address(session_id: str, server: dict | None, hostname: str, private_ip: str, public_ip: str, provider: str) -> None:
    """Make the public address work too (the private one stays primary)."""
    from apps.labs.provisioner.simulation import server_identity as si
    if not server or not public_ip:
        return
    si.upsert_server(session_id, {"id": server["id"], "ips": [ip for ip in (private_ip, public_ip) if ip]}, source=provider)
    if server.get("power") == "on":
        for ip in (public_ip, private_ip):
            if ip:
                si.register_terminal_ssh_host(session_id, hostname=hostname, ip=ip, ssh_user=_SSH_USER[provider], source=provider)


def _retire_hosts(session_id: str, gone: list[str]) -> None:
    """Power off the identities of machines Terraform destroyed (`gone` holds server ids or cloud instance ids)."""
    from apps.labs.provisioner.simulation import server_identity as si
    for server in si.list_servers(session_id):
        if server.get("id") in gone or (server.get("tags") or {}).get("instance_id") in gone:
            si.set_power(session_id, server["id"], "off", source="terraform")


def _sync_hosts(session_id: str, provider: str, rows: list[dict], before: dict) -> None:
    from apps.labs.provisioner.simulation import server_identity as si
    if provider == "aws":
        from .aws_engine import INSTANCE_TYPES
        _retire_hosts(session_id, [i for i in before if i not in {r["id"] for r in rows}])
        for row in rows:
            server = si.sync_aws_instance(session_id, row, instance_types=INSTANCE_TYPES)
            _add_address(session_id, server, server["hostname"] if server else "", row["privateIp"], row["publicIp"], provider)
        return
    names = {r["name"] for r in rows}
    _retire_hosts(session_id, [f"{provider}-{n}" for n in before if n not in names])
    for row in rows:
        if provider == "azure":
            server = si.sync_azure_vm(session_id, row)
            private, public = row.get("private_ip") or "", row.get("public_ip") or ""
        else:
            server = si.sync_gcp_instance(session_id, row)
            private, public = row.get("internal_ip") or "", row.get("external_ip") or ""
        _add_address(session_id, server, row["name"], private, public, provider)


# ── vCenter ──────────────────────────────────────────────────────────────────

def _sync_vmware(session_id: str, slug: str, objs: list[dict]) -> None:
    """vCenter is a shared company inventory: add, and later remove, only the VMs Terraform created."""
    from apps.labs.provisioner.simulation import server_identity as si

    from . import engine as ve
    wanted = {o["attrs"]["name"]: o for o in _of(objs, "vsphere_virtual_machine")}
    if not wanted and cache.get(ve._session_key(session_id)) is None:
        return
    vms = (ve.get_state(session_id, slug).get("inventory") or {}).get("vms") or []
    ours = {v["name"]: v for v in vms if str(v.get("annotation") or "").startswith(VM_NOTE)}
    for name in [n for n in ours if n not in wanted]:
        ve.apply_action(session_id, "power_off", {"vm_name": name})
        ve.apply_action(session_id, "delete_vm", {"vm_name": name})
        _retire_hosts(session_id, [f"tf-vsphere-{name}"])
    existing = {v["name"] for v in vms}
    for name, o in wanted.items():
        a = o["attrs"]
        if name in existing and name not in ours:
            continue  # a VM of that name already belongs to the company inventory: never touch it
        if name not in existing:
            made = ve.apply_action(session_id, "create_vm", {
                "name": name, "cpu": a.get("num_cpus"), "memory_mb": a.get("memory"),
                "disk_gb": sum(int(d.get("size") or 0) for d in a.get("disk") or []) or 40,
                "guest_os": "Red Hat Enterprise Linux 8 (64-bit)", "annotation": f"{VM_NOTE} ({o['address']})"})
            if not made.get("ok"):
                continue
            ve.apply_action(session_id, "power_on", {"vm_name": name})
        ip = a.get("default_ip_address") or ""
        si.upsert_server(session_id, {"id": f"tf-vsphere-{name}", "hostname": name, "primary_ip": ip, "power": "on", "os": "rhel-8",
                                      "owner": "terraform", "tags": {"role": "cloud-vm", "appears_in": ["vmware", "terminal"]}},
                         source="vmware")
        si.register_terminal_ssh_host(session_id, hostname=name, ip=ip, ssh_user="root", source="vmware")


# ── entry points ─────────────────────────────────────────────────────────────

def _engines() -> dict:
    from . import aws_engine, azure_engine, gcp_engine
    return {"aws": aws_engine, "azure": azure_engine, "gcp": gcp_engine}


_ROWS = {"aws": (_aws_rows, "id"), "azure": (_azure_rows, "name"), "gcp": (_gcp_rows, "name")}


def sync(session_id: str, tf_state: dict, slug: str = "", *, wanted: str = "") -> None:
    """Bring the consoles up to date with the lab's cloud. `wanted` forces that console's account to exist (it is being opened)."""
    if not tf_state.get("graded") or not tf_state.get("tfw"):
        return
    session_id = str(session_id)
    slug = slug or tf_state.get("lab_slug") or ""
    objs = _objects(tf_state)
    present = {_provider(o["type"]) for o in objs}
    for provider, engine in _engines().items():
        entry = engine._load(session_id)
        if not (provider == wanted or provider in present or (entry and entry["state"].get("terraform_managed"))):
            continue
        entry = _aws_account(session_id, slug) if provider == "aws" else _plain_account(engine, session_id, slug, provider)
        if entry is None:
            continue
        mine = [o for o in objs if _provider(o["type"]) == provider]
        digest = _digest(mine)
        state = entry["state"]
        if state.get("tf_digest") != digest:
            build, field = _ROWS[provider]
            key = "vms" if provider == "azure" else "instances"
            before = _previous(state, key, field)
            rows = build(state, mine)
            state["tf_digest"] = digest
            engine._save(session_id, entry)
            _sync_hosts(session_id, provider, rows, before)
    _sync_vmware(session_id, slug, objs)


def safe_sync(session_id: str, tf_state: dict, slug: str = "", *, wanted: str = "") -> None:
    """The console copy must never break the Terraform command or grading that triggered it."""
    try:
        sync(session_id, tf_state, slug, wanted=wanted)
    except Exception:  # noqa: BLE001
        logger.exception("terraform console projection failed for session %s", session_id)


def open_console(session_id: str, slug: str, provider: str) -> None:
    """Called by a cloud console's API for a Terraform lab session, before it reads its own world."""
    if not applies_to(slug):
        return
    from . import terraform_engine as te
    safe_sync(session_id, te._ensure(str(session_id), slug)["state"], slug, wanted=provider)


def clear(session_id: str) -> None:
    for engine in _engines().values():
        entry = engine._load(str(session_id))
        if entry and entry["state"].get("terraform_managed"):
            engine.drop_session(str(session_id))


# ── links ────────────────────────────────────────────────────────────────────

_AWS_PATHS = {"aws_instance": "ec2/instances/{id}", "aws_s3_bucket": "s3/buckets/{id}", "aws_security_group": "ec2/security-groups/{id}",
              "aws_vpc": "vpc/vpcs", "aws_subnet": "vpc/subnets", "aws_route_table": "vpc/route-tables/{id}",
              "aws_internet_gateway": "vpc/internet-gateways", "aws_nat_gateway": "vpc/nat-gateways", "aws_eip": "ec2/elastic-ips",
              "aws_iam_role": "iam/roles/{id}", "aws_db_instance": "rds/databases/{id}", "aws_sqs_queue": "sqs/queues/{id}",
              "aws_kms_key": "kms/keys/{id}"}
CONSOLE_NAMES = {"aws": "AWS console", "azure": "Azure portal", "gcp": "Google Cloud console", "vmware": "vCenter"}


def console_links(tf_state: dict) -> list[dict]:
    """One link per managed resource that a console can show."""
    links = []
    for o in _objects(tf_state):
        provider, rid = _provider(o["type"]), str(o["attrs"].get("id"))
        if not provider or not o["address"]:
            continue
        link = {"provider": provider, "address": o["address"], "type": o["type"], "id": rid}
        if provider == "aws":
            if o["type"] not in _AWS_PATHS:
                continue
            link["path"] = "/aws-sim/" + _AWS_PATHS[o["type"]].format(id=rid)
        a = o["attrs"]
        ip = a.get("public_ip") or a.get("public_ip_address") or a.get("default_ip_address") or a.get("private_ip_address")
        if o["type"] == "google_compute_instance":
            nic = (a.get("network_interface") or [{}])[0]
            ip = ((nic.get("access_config") or [{}])[0]).get("nat_ip") or nic.get("network_ip")
        if o["type"] in ("aws_instance", "azurerm_linux_virtual_machine", "google_compute_instance", "vsphere_virtual_machine") and ip:
            link["ssh"] = f"ssh {_SSH_USER[provider]}@{ip}"
        links.append(link)
    return links


def apply_footer(tf_state: dict) -> str:
    links = console_links(tf_state)
    if not links:
        return ""
    lines = ["", "Created in the simulated cloud (use the Open buttons in the Terraform workspace):"]
    for link in links[:20]:
        lines.append(f"  {link['address']}  ->  {CONSOLE_NAMES[link['provider']]}  [{link['id']}]")
        if link.get("ssh"):
            lines.append(f"      {link['ssh']}")
    if len(links) > 20:
        lines.append(f"  ... and {len(links) - 20} more")
    return "\n".join(lines) + "\n"
