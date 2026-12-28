"""A starter model of the azurerm, google and vsphere providers for the Terraform lab engine.

Same contract as `terraform_provider` (which owns the AWS model and merges these tables into its own): only the resource
types listed here exist, anything else is rejected like an unsupported type, and the "cloud" is the in-session object store.
"""

from __future__ import annotations

from typing import Any

AZURE_SUBSCRIPTION = "00000000-1111-2222-3333-444444444444"
GOOGLE_PROJECT = "fixitlab-lab"

VERSIONS = {"azurerm": ["3.117.0", "4.14.0"], "google": ["5.45.0", "6.14.0"], "vsphere": ["2.10.0"]}

LIMITATIONS = [
    "azurerm, google and vsphere model a small starter set of resource types; anything else is rejected like an unsupported type.",
    "Blocks nested inside another block are only read where the model declares them (google access_config and initialize_params).",
]


def A(t: str = "string", flags: str = "o", default: Any = None) -> dict:
    return {"t": t, "f": flags, "d": default}


def _blk(attrs: dict, *, lo: int = 0, hi: int | None = None, blocks: dict | None = None) -> dict:
    return {"attrs": attrs, "min": lo, "max": hi, **({"blocks": blocks} if blocks else {})}


def _res(attrs: dict, blocks: dict | None = None) -> dict:
    return {"attrs": {**attrs, "id": A("string", "c")}, "blocks": blocks or {}}


def _az(extra: dict, blocks: dict | None = None, *, located: bool = True) -> dict:
    base = {"name": A("string", "rf"), "resource_group_name": A("string", "rf"), "tags": A("map(string)")}
    if located:
        base["location"] = A("string", "rf")
    else:
        base.pop("tags")
    return _res({**base, **extra}, blocks)


_VM_BLOCKS = {
    "os_disk": _blk({"caching": A("string", "r"), "storage_account_type": A("string", "r"), "disk_size_gb": A("number")}, lo=1, hi=1),
    "source_image_reference": _blk({"publisher": A("string", "r"), "offer": A("string", "r"), "sku": A("string", "r"),
                                    "version": A("string", "r")}, hi=1),
    "admin_ssh_key": _blk({"username": A("string", "r"), "public_key": A("string", "r")}),
}


def _az_vm(extra: dict) -> dict:
    return _az({"size": A("string", "r"), "admin_username": A("string", "rf"), "network_interface_ids": A("list(string)", "r"),
                "private_ip_address": A("string", "c"), "public_ip_address": A("string", "c"),
                "virtual_machine_id": A("string", "c"), **extra}, _VM_BLOCKS)


_SELF = {"self_link": A("string", "c")}
_RULES = _blk({"protocol": A("string", "r"), "ports": A("list(string)")})

SCHEMAS: dict[str, dict] = {
    "azurerm_resource_group": _res({"name": A("string", "rf"), "location": A("string", "rf"), "tags": A("map(string)")}),
    "azurerm_virtual_network": _az({"address_space": A("list(string)", "r")}),
    "azurerm_subnet": _az({"virtual_network_name": A("string", "rf"), "address_prefixes": A("list(string)", "r")}, located=False),
    "azurerm_network_security_group": _az({}, {"security_rule": _blk({
        "name": A("string", "r"), "priority": A("number", "r"), "direction": A("string", "r"), "access": A("string", "r"),
        "protocol": A("string", "r"), "source_port_range": A(), "destination_port_range": A(),
        "source_address_prefix": A(), "destination_address_prefix": A()})}),
    "azurerm_public_ip": _az({"allocation_method": A("string", "r"), "sku": A(), "ip_address": A("string", "c")}),
    "azurerm_network_interface": _az({"private_ip_address": A("string", "c")}, {"ip_configuration": _blk({
        "name": A("string", "r"), "subnet_id": A(), "private_ip_address_allocation": A("string", "r"),
        "public_ip_address_id": A()}, lo=1)}),
    "azurerm_linux_virtual_machine": _az_vm({"admin_password": A("string", "ofs"),
                                             "disable_password_authentication": A("bool", "o", True)}),
    "azurerm_windows_virtual_machine": _az_vm({"admin_password": A("string", "rfs")}),
    "azurerm_storage_account": _az({"account_tier": A("string", "r"), "account_replication_type": A("string", "r"),
                                    "primary_blob_endpoint": A("string", "c")}),
    "azurerm_managed_disk": _az({"storage_account_type": A("string", "r"), "create_option": A("string", "rf"),
                                 "disk_size_gb": A("number")}),

    "google_compute_network": _res({"name": A("string", "rf"), "auto_create_subnetworks": A("bool", "of", True), **_SELF}),
    "google_compute_subnetwork": _res({"name": A("string", "rf"), "ip_cidr_range": A("string", "r"), "region": A("string", "ocf"),
                                       "network": A("string", "rf"), **_SELF}),
    "google_compute_firewall": _res({"name": A("string", "rf"), "network": A("string", "rf"), "source_ranges": A("list(string)"),
                                     "target_tags": A("list(string)"), "direction": A("string", "of", "INGRESS"),
                                     "priority": A("number", "o", 1000), **_SELF}, {"allow": _RULES, "deny": _RULES}),
    "google_compute_instance": _res(
        {"name": A("string", "rf"), "machine_type": A("string", "r"), "zone": A("string", "ocf"), "tags": A("list(string)"),
         "labels": A("map(string)"), "metadata_startup_script": A("string", "of"), "project": A("string", "ocf"),
         "instance_id": A("string", "c"), **_SELF},
        {"boot_disk": _blk({"auto_delete": A("bool"), "device_name": A()}, lo=1, hi=1,
                           blocks={"initialize_params": _blk({"image": A(), "size": A("number"), "type": A()})}),
         "network_interface": _blk({"network": A(), "subnetwork": A(), "network_ip": A("string", "oc")}, lo=1,
                                   blocks={"access_config": _blk({"nat_ip": A()})})}),
    "google_compute_disk": _res({"name": A("string", "rf"), "zone": A("string", "ocf"), "size": A("number"),
                                 "type": A("string", "of", "pd-standard"), **_SELF}),
    "google_storage_bucket": _res({"name": A("string", "rf"), "location": A("string", "rf"), "force_destroy": A("bool", "o", False),
                                   "storage_class": A("string", "o", "STANDARD"), "labels": A("map(string)"), "url": A("string", "c"),
                                   **_SELF}),

    "vsphere_virtual_machine": _res(
        {"name": A("string", "r"), "resource_pool_id": A("string", "r"), "datastore_id": A("string", "r"),
         "num_cpus": A("number", "o", 1), "memory": A("number", "o", 1024), "guest_id": A("string", "oc"),
         "folder": A(), "annotation": A(), "default_ip_address": A("string", "c"), "moid": A("string", "c"),
         "uuid": A("string", "c")},
        {"network_interface": _blk({"network_id": A("string", "r")}, lo=1),
         "disk": _blk({"label": A("string", "r"), "size": A("number", "r"), "thin_provisioned": A("bool", "o", True)}, lo=1),
         "clone": _blk({"template_uuid": A("string", "r")}, hi=1)}),
}

# The vSphere inventory the data sources look up: the same names the vCenter console shows.
VSPHERE_INVENTORY = {
    "vsphere_datacenter": {"DC-Prod": "datacenter-21", "DC-DR": "datacenter-22"},
    "vsphere_compute_cluster": {"Cluster-01": "domain-c31", "Cluster-DR": "domain-c32"},
    "vsphere_resource_pool": {"Production": "resgroup-41", "Cluster-01/Resources": "resgroup-40"},
    "vsphere_datastore": {"datastore-ssd-01": "datastore-51"},
    "vsphere_network": {"VM Network": "network-61", "Prod-VLAN-120": "dvportgroup-62"},
    "vsphere_virtual_machine": {"rhel8-template": "42220000-0000-4000-8000-000000000001"},
}

_VS_DATA = {"name": A("string", "r"), "datacenter_id": A(), "id": A("string", "c")}
DATA_SCHEMAS: dict[str, dict] = {t: {"attrs": dict(_VS_DATA), "blocks": {}} for t in VSPHERE_INVENTORY}
DATA_SCHEMAS["vsphere_virtual_machine"]["attrs"]["guest_id"] = A("string", "c")

_AZ_PATH = {
    "azurerm_virtual_network": "Microsoft.Network/virtualNetworks",
    "azurerm_network_security_group": "Microsoft.Network/networkSecurityGroups",
    "azurerm_public_ip": "Microsoft.Network/publicIPAddresses",
    "azurerm_network_interface": "Microsoft.Network/networkInterfaces",
    "azurerm_linux_virtual_machine": "Microsoft.Compute/virtualMachines",
    "azurerm_windows_virtual_machine": "Microsoft.Compute/virtualMachines",
    "azurerm_storage_account": "Microsoft.Storage/storageAccounts",
    "azurerm_managed_disk": "Microsoft.Compute/disks",
}


def resolve_data(rtype: str, attrs: dict) -> dict | None:
    """Computed attributes of a vSphere data source; None when no object has that name."""
    name = str(attrs.get("name"))
    found = (VSPHERE_INVENTORY.get(rtype) or {}).get(name)
    if found is None:
        return None
    return {"id": found, **({"guest_id": "rhel8_64Guest"} if rtype == "vsphere_virtual_machine" else {})}


def new_id(rtype: str, attrs: dict, h: str) -> str:
    name = str(attrs.get("name"))
    if rtype.startswith("azurerm_"):
        base = f"/subscriptions/{AZURE_SUBSCRIPTION}/resourceGroups/"
        if rtype == "azurerm_resource_group":
            return base + name
        if rtype == "azurerm_subnet":
            return (f"{base}{attrs.get('resource_group_name')}/providers/Microsoft.Network/virtualNetworks/"
                    f"{attrs.get('virtual_network_name')}/subnets/{name}")
        return f"{base}{attrs.get('resource_group_name')}/providers/{_AZ_PATH[rtype]}/{name}"
    if rtype.startswith("google_"):
        project = attrs.get("project") or GOOGLE_PROJECT
        if rtype == "google_storage_bucket":
            return name
        if rtype in ("google_compute_instance", "google_compute_disk"):
            return f"projects/{project}/zones/{attrs.get('zone') or 'us-central1-a'}/{rtype.rsplit('_', 1)[1]}s/{name}"
        if rtype == "google_compute_subnetwork":
            return f"projects/{project}/regions/{attrs.get('region') or 'us-central1'}/subnetworks/{name}"
        return f"projects/{project}/global/{rtype.rsplit('_', 1)[1]}s/{name}"
    return f"4222{h[:4]}-{h[4:8]}-4{h[8:11]}-8{h[11:14]}-{h[:12]}"


def unique_error(rtype: str, attrs: dict, h: str, exists) -> str | None:
    """Azure and Google refuse to create an object that already exists; vSphere refuses a duplicate VM name."""
    if rtype.startswith(("azurerm_", "google_")):
        rid = new_id(rtype, attrs, h)
        if exists(rtype, rid):
            return f"A resource with the ID \"{rid}\" already exists - to be managed via Terraform this resource needs to be imported into the State."
    return None


def _octet(h: str, at: int) -> int:
    return int(h[at:at + 2], 16) % 240 + 10


def computed(rtype: str, a: dict, h: str, store: dict) -> None:
    """Fill the attributes the platform computes, reading related objects from the cloud store."""
    def by_id(rid: Any) -> dict:
        return next((r["attrs"] for r in store.values() if r["attrs"].get("id") == rid), {})

    if rtype == "azurerm_public_ip":
        a["ip_address"] = f"20.{_octet(h, 0)}.{_octet(h, 2)}.{_octet(h, 4)}"
    elif rtype == "azurerm_network_interface":
        cfg = (a.get("ip_configuration") or [{}])[0]
        prefix = (by_id(cfg.get("subnet_id")).get("address_prefixes") or ["10.0.0.0/24"])[0]
        a["private_ip_address"] = f"{prefix.rsplit('.', 1)[0]}.{_octet(h, 0)}"
    elif rtype in ("azurerm_linux_virtual_machine", "azurerm_windows_virtual_machine"):
        nic = by_id((a.get("network_interface_ids") or [None])[0])
        pip = by_id(((nic.get("ip_configuration") or [{}])[0]).get("public_ip_address_id"))
        a["private_ip_address"] = nic.get("private_ip_address") or f"10.0.0.{_octet(h, 0)}"
        a["public_ip_address"] = pip.get("ip_address") or ""
        a["virtual_machine_id"] = f"{h[:8]}-{h[8:12]}-4000-8000-{h[:12]}"
    elif rtype == "azurerm_storage_account":
        a["primary_blob_endpoint"] = f"https://{a.get('name')}.blob.core.windows.net/"
    elif rtype.startswith("google_"):
        if rtype == "google_storage_bucket":
            a["url"] = f"gs://{a.get('name')}"
        a["self_link"] = f"https://www.googleapis.com/compute/v1/{a['id']}"
        if rtype == "google_compute_instance":
            a["zone"] = a.get("zone") or "us-central1-a"
            a["instance_id"] = str(int(h[:12], 16))
            for i, nic in enumerate(a.get("network_interface") or []):
                nic["network_ip"] = nic.get("network_ip") or f"10.128.{i}.{_octet(h, 0)}"
                for access in nic.get("access_config") or []:
                    access["nat_ip"] = access.get("nat_ip") or f"34.{_octet(h, 2)}.{_octet(h, 4)}.{_octet(h, 6)}"
    elif rtype == "vsphere_virtual_machine":
        a["uuid"] = a["id"]
        a["moid"] = f"vm-{int(h[:4], 16)}"
        a["default_ip_address"] = f"10.20.30.{_octet(h, 4)}"
