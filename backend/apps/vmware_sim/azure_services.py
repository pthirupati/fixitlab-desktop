"""`az` for Application Gateway, ExpressRoute, Front Door (`az afd`), Virtual WAN, Site Recovery, Arc-enabled servers,
Cache for Redis and PostgreSQL flexible server.

Command and flag names follow the Azure CLI reference (learn.microsoft.com/cli/azure). These are records of resources and
their state: no traffic flows and no data is stored. Backend health says whether each backend address is a running VM of
this subscription.
"""
from __future__ import annotations

import ipaddress
import re

from . import cloud_cmd as cc
from .cloud_cmd import Call, Refused, Table

AZ = cc.Registry("az")
AZ.groups = {("network", "application-gateway"), ("network", "express-route"), ("network", "vwan"), ("network", "vhub"),
             ("network", "front-door"), ("afd",), ("site-recovery",), ("connectedmachine",), ("redis",), ("postgres",)}

_TYPES = {
    "gateways": "Microsoft.Network/applicationGateways", "circuits": "Microsoft.Network/expressRouteCircuits",
    "afd_profiles": "Microsoft.Cdn/profiles", "vwans": "Microsoft.Network/virtualWans", "vhubs": "Microsoft.Network/virtualHubs",
    "machines": "Microsoft.HybridCompute/machines", "redis": "Microsoft.Cache/Redis",
    "postgres": "Microsoft.DBforPostgreSQL/flexibleServers",
}


def ensure(state: dict) -> None:
    """Attach the services' starting resources to a session (also one that predates them)."""
    rg = (state.get("resource_groups") or [{}])[0].get("name") or "rg-fixitlab-prod"
    svc = state.setdefault("svc", {})
    seed = {
        "gateways": [], "circuits": [{"name": "er-onprem", "resourceGroup": rg, "location": "eastus", "bandwidthInMbps": 200,
                                      "serviceProviderName": "Equinix", "peeringLocation": "Washington DC", "tier": "Standard",
                                      "family": "MeteredData", "circuitProvisioningState": "Enabled",
                                      "serviceProviderProvisioningState": "Provisioned", "peerings": []}],
        "afd_profiles": [], "vwans": [], "vhubs": [],
        "recovery": [{"vault": "rsv-dr-westus", "resourceGroup": rg, "fabric": "asr-a2a-eastus", "container": "asr-a2a-eastus-container",
                      "name": "vm-web01", "protectionState": "Protected", "replicationHealth": "Normal",
                      "activeLocation": "Primary", "allowedOperations": ["PlannedFailover", "UnplannedFailover", "DisableProtection"]}],
        "machines": [
            {"name": "onprem-db01", "resourceGroup": rg, "location": "eastus", "status": "Connected", "osName": "linux",
             "agentVersion": "1.49", "extensions": []},
            {"name": "onprem-app02", "resourceGroup": rg, "location": "eastus", "status": "Disconnected", "osName": "windows",
             "agentVersion": "1.41", "extensions": []}],
        "redis": [], "postgres": [],
    }
    for key, value in seed.items():
        svc.setdefault(key, value)


# ── shared helpers ───────────────────────────────────────────────────────────────────────────────────────────────
def _rows(c: Call, collection: str) -> list[dict]:
    return c.state["svc"][collection]


def _group(c: Call) -> dict:
    name = c.get("resource-group")
    row = next((g for g in c.state.get("resource_groups") or [] if g.get("name") == name), None)
    if row is None:
        raise Refused(f"(ResourceGroupNotFound) Resource group '{name}' could not be found.", 3)
    return row


def _missing(kind: str, name: str, rg: str) -> Refused:
    return Refused(f"(ResourceNotFound) The Resource '{kind}/{name}' under resource group '{rg}' was not found.", 3)


def _find(c: Call, collection: str, name: str) -> dict:
    rg = _group(c)["name"]
    row = next((r for r in _rows(c, collection) if r["name"] == name and r["resourceGroup"] == rg), None)
    if row is None:
        raise _missing(_TYPES[collection], name, rg)
    return row


def _child(parent: dict, key: str, name: str, what: str) -> dict:
    row = next((r for r in parent[key] if r["name"] == name), None)
    if row is None:
        raise Refused(f"(NotFound) {what} '{name}' was not found in '{parent['name']}'.", 3)
    return row


def _new(c: Call, collection: str, name: str, pattern: str = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,78}[A-Za-z0-9_]") -> dict:
    """The head of a new (or updated in place) top-level resource."""
    group = _group(c)
    if not re.fullmatch(pattern, name):
        raise Refused(f"(InvalidResourceName) Resource name '{name}' is invalid.")
    if any(r["name"] == name and r["resourceGroup"] == group["name"] for r in _rows(c, collection)):
        raise Refused(f"(Conflict) The resource '{_TYPES[collection]}/{name}' already exists. "
                      "This lab changes a resource with its update command, not by creating it again.")
    return {"name": name, "resourceGroup": group["name"], "location": c.get("location") or group.get("location") or "eastus",
            "provisioningState": "Succeeded"}


def _listing(c: Call, collection: str, columns: list) -> Table:
    rg = _group(c)["name"] if c.get("resource-group") else ""
    return Table(columns, [r for r in _rows(c, collection) if not rg or r["resourceGroup"] == rg])


def _drop(c: Call, collection: str, row: dict) -> None:
    c.state["svc"][collection] = [r for r in _rows(c, collection) if r is not row]


def _choice(flag: str, value: str, choices: tuple) -> str:
    match = next((x for x in choices if x.lower() == str(value).lower()), None)
    if match is None:
        raise Refused(f"argument --{flag}: invalid choice: '{value}' (choose from {', '.join(repr(x) for x in choices)})", 2)
    return match


def _int(flag: str, value, low: int = 0, high: int = 10 ** 9) -> int:
    if not str(value).isdigit() or not low <= int(value) <= high:
        raise Refused(f"argument --{flag}: must be a whole number from {low} to {high}, not '{value}'", 2)
    return int(value)


def _ip(flag: str, value: str) -> str:
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        raise Refused(f"(InvalidParameter) --{flag}: '{value}' is not an IPv4 address.") from None


def _cidr(flag: str, value: str) -> str:
    try:
        return str(ipaddress.IPv4Network(value))
    except ValueError:
        raise Refused(f"(InvalidCIDRNotation) --{flag}: '{value}' is not a valid CIDR block.") from None


def _cmd(words, flags="", write=False, confirm=False):
    return AZ.command(words, flags, "", write, confirm)


RG, NAME, BASE = "resource-group!", "name!", "resource-group! name!"
NAMED = [("Name", "name"), ("ResourceGroup", "resourceGroup"), ("Location", "location")]


# ── Application Gateway ──────────────────────────────────────────────────────────────────────────────────────────
_AGW = "network application-gateway"


@_cmd(_AGW + " list", "resource-group")
def _agw_list(c: Call):
    return _listing(c, "gateways", NAMED + [("Sku", "sku"), ("OperationalState", "operationalState")])


@_cmd(_AGW + " show", BASE)
def _agw_show(c: Call):
    return _find(c, "gateways", c.get("name"))


@_cmd(_AGW + " create", BASE + " location sku capacity vnet-name! subnet! public-ip-address! priority! servers:m "
                              "http-settings-port http-settings-protocol frontend-port", write=True)
def _agw_create(c: Call):
    row = _new(c, "gateways", c.get("name"))
    sku = _choice("sku", c.get("sku") or "Standard_v2", ("Standard_v2", "WAF_v2", "Basic"))
    vnet = next((v for v in c.state.get("vnets") or [] if v["name"] == c.get("vnet-name") and v["resource_group"] == row["resourceGroup"]), None)
    if vnet is None:
        raise _missing("Microsoft.Network/virtualNetworks", c.get("vnet-name"), row["resourceGroup"])
    subnet = next((s for s in vnet.get("subnets") or [] if s["name"] == c.get("subnet")), None)
    if subnet is None:
        raise Refused(f"(NotFound) Subnet '{c.get('subnet')}' was not found in virtual network '{vnet['name']}'.", 3)
    if any(v.get("vnet") == vnet["name"] and v.get("subnet") == subnet["name"] for v in c.state.get("vms") or []):
        raise Refused(f"(ApplicationGatewaySubnetCannotBeUsed) Subnet {subnet['name']} holds network interfaces. An application "
                      "gateway needs a subnet of its own.")
    public = c.get("public-ip-address")
    if not any(p["name"] == public for p in c.state.get("public_ips") or []):
        raise _missing("Microsoft.Network/publicIPAddresses", public, row["resourceGroup"])
    if any(p["name"] == public and p.get("attached_to") for p in c.state.get("public_ips") or []):
        raise Refused(f"(PublicIPAddressInUse) Public IP address {public} is already in use.")
    row.update({"sku": sku, "capacity": _int("capacity", c.get("capacity") or "2", 0, 125), "vnet": vnet["name"],
                "subnet": subnet["name"], "publicIpAddress": public, "operationalState": "Running",
                "frontendPort": _int("frontend-port", c.get("frontend-port") or "80", 1, 65535),
                "requestRoutingRules": [{"name": "rule1", "priority": _int("priority", c.get("priority"), 1, 20000)}],
                "backendAddressPools": [{"name": "appGatewayBackendPool", "servers": c.get("servers") or []}],
                "backendHttpSettings": [{"name": "appGatewayBackendHttpSettings", "port": _int(
                    "http-settings-port", c.get("http-settings-port") or "80", 1, 65535),
                    "protocol": _choice("http-settings-protocol", c.get("http-settings-protocol") or "Http", ("Http", "Https")),
                    "probe": ""}],
                "probes": []})
    _rows(c, "gateways").append(row)
    return row


@_cmd(_AGW + " delete", BASE, write=True)
def _agw_delete(c: Call):
    _drop(c, "gateways", _find(c, "gateways", c.get("name")))


def _agw_power(c: Call, to: str):
    _find(c, "gateways", c.get("name"))["operationalState"] = to


@_cmd(_AGW + " start", BASE, write=True)
def _agw_start(c: Call):
    _agw_power(c, "Running")


@_cmd(_AGW + " stop", BASE, write=True)
def _agw_stop(c: Call):
    _agw_power(c, "Stopped")


@_cmd(_AGW + " address-pool list", "resource-group! gateway-name!")
def _agw_pools(c: Call):
    return Table([("Name", "name"), ("Servers", "servers")], _find(c, "gateways", c.get("gateway-name"))["backendAddressPools"])


@_cmd(_AGW + " address-pool create", BASE + " gateway-name! servers:m", write=True)
def _agw_pool_create(c: Call):
    pools = _find(c, "gateways", c.get("gateway-name"))["backendAddressPools"]
    if any(p["name"] == c.get("name") for p in pools):
        raise Refused(f"(Conflict) Backend pool '{c.get('name')}' already exists.")
    pools.append({"name": c.get("name"), "servers": c.get("servers") or []})
    return pools[-1]


@_cmd(_AGW + " address-pool update", BASE + " gateway-name! servers:m!", write=True)
def _agw_pool_update(c: Call):
    pool = _child(_find(c, "gateways", c.get("gateway-name")), "backendAddressPools", c.get("name"), "Backend pool")
    pool["servers"] = c.get("servers")
    return pool


@_cmd(_AGW + " probe create", BASE + " gateway-name! protocol! path! host! interval timeout threshold", write=True)
def _agw_probe_create(c: Call):
    gateway = _find(c, "gateways", c.get("gateway-name"))
    if not c.get("path").startswith("/"):
        raise Refused("(ApplicationGatewayProbePathMustStartWithSlash) Probe path must start with '/'.")
    probe = {"name": c.get("name"), "protocol": _choice("protocol", c.get("protocol"), ("Http", "Https")), "path": c.get("path"),
             "host": c.get("host"), "interval": _int("interval", c.get("interval") or "30", 1, 86400),
             "timeout": _int("timeout", c.get("timeout") or "30", 1, 86400),
             "unhealthyThreshold": _int("threshold", c.get("threshold") or "3", 1, 20)}
    gateway["probes"] = [p for p in gateway["probes"] if p["name"] != probe["name"]] + [probe]
    return probe


@_cmd(_AGW + " probe list", "resource-group! gateway-name!")
def _agw_probes(c: Call):
    return Table([("Name", "name"), ("Protocol", "protocol"), ("Path", "path"), ("Host", "host")],
                 _find(c, "gateways", c.get("gateway-name"))["probes"])


@_cmd(_AGW + " http-settings update", BASE + " gateway-name! port protocol probe", write=True)
def _agw_settings(c: Call):
    gateway = _find(c, "gateways", c.get("gateway-name"))
    settings = _child(gateway, "backendHttpSettings", c.get("name"), "Backend HTTP settings")
    change = {}
    if c.get("port"):
        change["port"] = _int("port", c.get("port"), 1, 65535)
    if c.get("protocol"):
        change["protocol"] = _choice("protocol", c.get("protocol"), ("Http", "Https"))
    if c.get("probe"):
        probe = _child(gateway, "probes", c.get("probe"), "Probe")
        if probe["protocol"] != change.get("protocol", settings["protocol"]):
            raise Refused("(ApplicationGatewayProbeProtocolMustMatchBackendHttpSettingProtocol) The probe and the settings "
                          "must use the same protocol.")
        change["probe"] = probe["name"]
    settings.update(change)
    return settings


@_cmd(_AGW + " show-backend-health", BASE)
def _agw_health(c: Call):
    gateway = _find(c, "gateways", c.get("name"))
    if gateway["operationalState"] != "Running":
        raise Refused(f"(ApplicationGatewayNotRunning) Application gateway {gateway['name']} is stopped.")
    vms = {}
    for vm in c.state.get("vms") or []:
        for address in (vm.get("private_ip"), vm.get("public_ip")):
            vms[address] = vm
    pools = []
    for pool in gateway["backendAddressPools"]:
        servers = [{"address": a, "health": "Healthy" if (vms.get(a) or {}).get("power_state") == "running" else "Unhealthy"}
                   for a in pool["servers"]]
        pools.append({"backendAddressPool": {"name": pool["name"]}, "backendHttpSettingsCollection": [{"servers": servers}]})
    return {"backendAddressPools": pools}


# ── ExpressRoute ─────────────────────────────────────────────────────────────────────────────────────────────────
_ER = "network express-route"


@_cmd(_ER + " list", "resource-group")
def _er_list(c: Call):
    return _listing(c, "circuits", NAMED + [("Provider", "serviceProviderName"), ("BandwidthInMbps", "bandwidthInMbps"),
                                            ("ProviderState", "serviceProviderProvisioningState")])


@_cmd(_ER + " show", BASE)
def _er_show(c: Call):
    return _find(c, "circuits", c.get("name"))


def _mbps(values: list) -> int:
    text = " ".join(values).strip()
    match = re.fullmatch(r"(\d+)\s*(Mbps|Gbps)?", text, re.I)
    if not match:
        raise Refused(f"usage error: --bandwidth INT {{Mbps,Gbps}}, not '{text}'", 2)
    return int(match[1]) * (1000 if (match[2] or "").lower() == "gbps" else 1)


@_cmd(_ER + " create", BASE + " location bandwidth:m! provider! peering-location! sku-family sku-tier", write=True)
def _er_create(c: Call):
    row = _new(c, "circuits", c.get("name"))
    row.update({"bandwidthInMbps": _mbps(c.get("bandwidth")), "serviceProviderName": c.get("provider"),
                "peeringLocation": c.get("peering-location"),
                "family": _choice("sku-family", c.get("sku-family") or "MeteredData", ("MeteredData", "UnlimitedData")),
                "tier": _choice("sku-tier", c.get("sku-tier") or "Standard", ("Basic", "Local", "Standard", "Premium")),
                "circuitProvisioningState": "Enabled", "serviceProviderProvisioningState": "NotProvisioned", "peerings": []})
    _rows(c, "circuits").append(row)
    return row


@_cmd(_ER + " update", BASE + " bandwidth:m sku-family sku-tier", write=True)
def _er_update(c: Call):
    row = _find(c, "circuits", c.get("name"))
    change = {}
    if c.get("bandwidth"):
        change["bandwidthInMbps"] = _mbps(c.get("bandwidth"))
        if change["bandwidthInMbps"] < row["bandwidthInMbps"]:
            raise Refused("(InvalidParameter) The bandwidth of a circuit cannot be reduced; create a new circuit.")
    if c.get("sku-family"):
        change["family"] = _choice("sku-family", c.get("sku-family"), ("MeteredData", "UnlimitedData"))
        if row["family"] == "UnlimitedData" and change["family"] == "MeteredData":
            raise Refused("(InvalidParameter) An unlimited data circuit cannot be changed back to metered.")
    if c.get("sku-tier"):
        change["tier"] = _choice("sku-tier", c.get("sku-tier"), ("Basic", "Local", "Standard", "Premium"))
    row.update(change)
    return row


@_cmd(_ER + " delete", BASE, write=True)
def _er_delete(c: Call):
    row = _find(c, "circuits", c.get("name"))
    if row["serviceProviderProvisioningState"] == "Provisioned":
        raise Refused("(ExpressRouteCircuitCannotBeDeletedWhileProvisioned) Ask the service provider to deprovision the circuit first.")
    _drop(c, "circuits", row)


@_cmd(_ER + " peering list", "resource-group! circuit-name!")
def _er_peerings(c: Call):
    return Table([("Name", "name"), ("PeerASN", "peerASN"), ("VlanId", "vlanId"), ("State", "state")],
                 _find(c, "circuits", c.get("circuit-name"))["peerings"])


@_cmd(_ER + " peering create", "resource-group! circuit-name! peering-type! peer-asn! vlan-id! primary-peer-subnet! "
                              "secondary-peer-subnet!", write=True)
def _er_peering(c: Call):
    circuit = _find(c, "circuits", c.get("circuit-name"))
    kind = _choice("peering-type", c.get("peering-type"), ("AzurePrivatePeering", "MicrosoftPeering"))
    if kind != "AzurePrivatePeering":
        raise Refused("this lab models AzurePrivatePeering only (Microsoft peering needs registered public prefixes)")
    if circuit["serviceProviderProvisioningState"] != "Provisioned":
        raise Refused("(CircuitNotProvisioned) The service provider has not provisioned this circuit yet "
                      f"(serviceProviderProvisioningState: {circuit['serviceProviderProvisioningState']}).")
    subnets = [_cidr(f, c.get(f)) for f in ("primary-peer-subnet", "secondary-peer-subnet")]
    if any(not s.endswith("/30") for s in subnets) or subnets[0] == subnets[1]:
        raise Refused("(InvalidPeeringSubnet) The primary and secondary subnets must be two different /30 blocks.")
    peering = {"name": kind, "peerASN": _int("peer-asn", c.get("peer-asn"), 1, 4294967295),
               "vlanId": _int("vlan-id", c.get("vlan-id"), 1, 4094), "primaryPeerAddressPrefix": subnets[0],
               "secondaryPeerAddressPrefix": subnets[1], "state": "Enabled"}
    circuit["peerings"] = [peering]
    return peering


# ── Front Door Standard/Premium ──────────────────────────────────────────────────────────────────────────────────
@_cmd("network front-door list", "resource-group")
def _classic(c: Call):
    raise Refused("Azure Front Door (classic) is not modelled: use `az afd` (Front Door Standard and Premium)")


@_cmd("afd profile list", "resource-group")
def _afd_list(c: Call):
    return _listing(c, "afd_profiles", NAMED + [("Sku", "sku")])


def _profile(c: Call) -> dict:
    return _find(c, "afd_profiles", c.get("profile-name"))


@_cmd("afd profile show", "resource-group! profile-name!")
def _afd_show(c: Call):
    return _profile(c)


@_cmd("afd profile create", "resource-group! profile-name! sku!", write=True)
def _afd_create(c: Call):
    row = _new(c, "afd_profiles", c.get("profile-name"))
    row.update({"location": "Global", "sku": _choice("sku", c.get("sku"), ("Standard_AzureFrontDoor", "Premium_AzureFrontDoor")),
                "endpoints": [], "originGroups": []})
    _rows(c, "afd_profiles").append(row)
    return row


@_cmd("afd profile delete", "resource-group! profile-name!", write=True)
def _afd_delete(c: Call):
    _drop(c, "afd_profiles", _profile(c))


@_cmd("afd endpoint create", "resource-group! profile-name! endpoint-name! enabled-state", write=True)
def _afd_endpoint(c: Call):
    profile = _profile(c)
    name = c.get("endpoint-name")
    if any(e["name"] == name for e in profile["endpoints"]):
        raise Refused(f"(Conflict) Endpoint '{name}' already exists.")
    row = {"name": name, "hostName": f"{name}-abc123.z01.azurefd.net",
           "enabledState": _choice("enabled-state", c.get("enabled-state") or "Enabled", ("Enabled", "Disabled")), "routes": []}
    profile["endpoints"].append(row)
    return row


@_cmd("afd endpoint list", "resource-group! profile-name!")
def _afd_endpoints(c: Call):
    return Table([("Name", "name"), ("HostName", "hostName"), ("EnabledState", "enabledState")], _profile(c)["endpoints"])


@_cmd("afd origin-group create", "resource-group! profile-name! origin-group-name! probe-path probe-protocol probe-request-type "
                                 "probe-interval-in-seconds sample-size! successful-samples-required! "
                                 "additional-latency-in-milliseconds!", write=True)
def _afd_group(c: Call):
    profile = _profile(c)
    name = c.get("origin-group-name")
    if any(g["name"] == name for g in profile["originGroups"]):
        raise Refused(f"(Conflict) Origin group '{name}' already exists.")
    samples = _int("sample-size", c.get("sample-size"), 0, 255)
    row = {"name": name, "origins": [],
           "loadBalancingSettings": {"sampleSize": samples,
                                     "successfulSamplesRequired": _int("successful-samples-required",
                                                                       c.get("successful-samples-required"), 0, samples),
                                     "additionalLatencyInMilliseconds": _int("additional-latency-in-milliseconds",
                                                                             c.get("additional-latency-in-milliseconds"), 0, 1000)},
           "healthProbeSettings": {"probePath": c.get("probe-path") or "/",
                                   "probeProtocol": _choice("probe-protocol", c.get("probe-protocol") or "Http", ("Http", "Https")),
                                   "probeRequestType": _choice("probe-request-type", c.get("probe-request-type") or "HEAD", ("GET", "HEAD")),
                                   "probeIntervalInSeconds": _int("probe-interval-in-seconds",
                                                                  c.get("probe-interval-in-seconds") or "240", 1, 255)}}
    profile["originGroups"].append(row)
    return row


@_cmd("afd origin-group list", "resource-group! profile-name!")
def _afd_groups(c: Call):
    return Table([("Name", "name")], _profile(c)["originGroups"])


def _origin_group(c: Call, profile: dict, name: str) -> dict:
    return _child(profile, "originGroups", name, "Origin group")


@_cmd("afd origin create", "resource-group! profile-name! origin-group-name! origin-name! host-name! priority weight http-port "
                           "https-port enabled-state origin-host-header", write=True)
def _afd_origin(c: Call):
    group = _origin_group(c, _profile(c), c.get("origin-group-name"))
    if any(o["name"] == c.get("origin-name") for o in group["origins"]):
        raise Refused(f"(Conflict) Origin '{c.get('origin-name')}' already exists.")
    row = {"name": c.get("origin-name"), "hostName": c.get("host-name"), "originHostHeader": c.get("origin-host-header") or c.get("host-name"),
           "priority": _int("priority", c.get("priority") or "1", 1, 5), "weight": _int("weight", c.get("weight") or "1000", 1, 1000),
           "httpPort": _int("http-port", c.get("http-port") or "80", 1, 65535),
           "httpsPort": _int("https-port", c.get("https-port") or "443", 1, 65535),
           "enabledState": _choice("enabled-state", c.get("enabled-state") or "Enabled", ("Enabled", "Disabled"))}
    group["origins"].append(row)
    return row


@_cmd("afd origin list", "resource-group! profile-name! origin-group-name!")
def _afd_origins(c: Call):
    return Table([("Name", "name"), ("HostName", "hostName"), ("Priority", "priority"), ("Weight", "weight"), ("EnabledState", "enabledState")],
                 _origin_group(c, _profile(c), c.get("origin-group-name"))["origins"])


@_cmd("afd route create", "resource-group! profile-name! endpoint-name! name route-name origin-group supported-protocols:m "
                          "forwarding-protocol https-redirect link-to-default-domain", write=True)
def _afd_route(c: Call):
    profile = _profile(c)
    endpoint = _child(profile, "endpoints", c.get("endpoint-name"), "Endpoint")
    name = c.get("route-name") or c.get("name")
    if not name:
        raise Refused("the following arguments are required: --name/--route-name/-n", 2)
    if not c.get("origin-group"):
        raise Refused("(BadRequest) The originGroup field is required.")
    group = _origin_group(c, profile, c.get("origin-group"))
    if not any(o["enabledState"] == "Enabled" for o in group["origins"]):
        raise Refused(f"(BadRequest) Please make sure that the originGroup is created successfully and at least one enabled origin "
                      f"is created under the origin group '{group['name']}'.")
    row = {"name": name, "originGroup": group["name"],
           "supportedProtocols": [_choice("supported-protocols", p, ("Http", "Https")) for p in c.get("supported-protocols") or ["Http", "Https"]],
           "forwardingProtocol": _choice("forwarding-protocol", c.get("forwarding-protocol") or "MatchRequest",
                                         ("HttpOnly", "HttpsOnly", "MatchRequest")),
           "httpsRedirect": _choice("https-redirect", c.get("https-redirect") or "Disabled", ("Enabled", "Disabled")),
           "linkToDefaultDomain": _choice("link-to-default-domain", c.get("link-to-default-domain") or "Disabled", ("Enabled", "Disabled"))}
    if row["httpsRedirect"] == "Enabled" and set(row["supportedProtocols"]) != {"Http", "Https"}:
        raise Refused("(BadRequest) HTTPS redirect needs both Http and Https in the supported protocols.")
    endpoint["routes"] = [r for r in endpoint["routes"] if r["name"] != name] + [row]
    return row


@_cmd("afd route list", "resource-group! profile-name! endpoint-name!")
def _afd_routes(c: Call):
    return Table([("Name", "name"), ("OriginGroup", "originGroup"), ("HttpsRedirect", "httpsRedirect")],
                 _child(_profile(c), "endpoints", c.get("endpoint-name"), "Endpoint")["routes"])


# ── Virtual WAN ──────────────────────────────────────────────────────────────────────────────────────────────────
@_cmd("network vwan list", "resource-group")
def _vwan_list(c: Call):
    return _listing(c, "vwans", NAMED + [("Type", "type")])


@_cmd("network vwan show", BASE)
def _vwan_show(c: Call):
    return _find(c, "vwans", c.get("name"))


@_cmd("network vwan create", BASE + " location type", write=True)
def _vwan_create(c: Call):
    row = _new(c, "vwans", c.get("name"))
    row["type"] = _choice("type", c.get("type") or "Standard", ("Basic", "Standard"))
    _rows(c, "vwans").append(row)
    return row


@_cmd("network vwan delete", BASE, write=True)
def _vwan_delete(c: Call):
    row = _find(c, "vwans", c.get("name"))
    if any(h["virtualWan"] == row["name"] for h in _rows(c, "vhubs")):
        raise Refused(f"(VirtualWanHasHubs) Delete the virtual hubs of {row['name']} first.")
    _drop(c, "vwans", row)


@_cmd("network vhub list", "resource-group")
def _vhub_list(c: Call):
    return _listing(c, "vhubs", NAMED + [("AddressPrefix", "addressPrefix"), ("VirtualWan", "virtualWan")])


@_cmd("network vhub show", BASE)
def _vhub_show(c: Call):
    return _find(c, "vhubs", c.get("name"))


@_cmd("network vhub create", BASE + " location vwan address-prefix sku", write=True)
def _vhub_create(c: Call):
    row = _new(c, "vhubs", c.get("name"))
    if not c.get("vwan"):
        raise Refused("this lab models hubs of a virtual WAN: --vwan is required", 2)
    wan = _find(c, "vwans", c.get("vwan"))
    if not c.get("address-prefix"):
        raise Refused("(InvalidParameter) A hub of a virtual WAN needs --address-prefix.")
    prefix = ipaddress.IPv4Network(_cidr("address-prefix", c.get("address-prefix")))
    if prefix.prefixlen > 24:
        raise Refused("(InvalidAddressPrefix) The hub address prefix must be /24 or larger.")
    used = [v["address_space"] for v in c.state.get("vnets") or []] + [h["addressPrefix"] for h in _rows(c, "vhubs")]
    if any(prefix.overlaps(ipaddress.IPv4Network(u)) for u in used):
        raise Refused(f"(AddressPrefixOverlap) {prefix} overlaps an address space that is already in use.")
    row.update({"virtualWan": wan["name"], "addressPrefix": str(prefix), "connections": [],
                "sku": _choice("sku", c.get("sku") or wan["type"], ("Basic", "Standard"))})
    _rows(c, "vhubs").append(row)
    return row


@_cmd("network vhub delete", BASE, write=True, confirm=True)
def _vhub_delete(c: Call):
    row = _find(c, "vhubs", c.get("name"))
    if row["connections"]:
        raise Refused(f"(VirtualHubHasConnections) Delete the VNet connections of {row['name']} first.")
    _drop(c, "vhubs", row)


@_cmd("network vhub connection create", BASE + " vhub-name! remote-vnet!", write=True)
def _vhub_connect(c: Call):
    hub = _find(c, "vhubs", c.get("vhub-name"))
    remote = c.get("remote-vnet").rsplit("/", 1)[-1]
    if not any(v["name"] == remote for v in c.state.get("vnets") or []):
        raise _missing("Microsoft.Network/virtualNetworks", remote, hub["resourceGroup"])
    if any(remote == x["remoteVirtualNetwork"] for h in _rows(c, "vhubs") for x in h["connections"]):
        raise Refused(f"(VnetAlreadyConnected) Virtual network {remote} is already connected to a hub.")
    if any(x["name"] == c.get("name") for x in hub["connections"]):
        raise Refused(f"(Conflict) Connection '{c.get('name')}' already exists.")
    hub["connections"].append({"name": c.get("name"), "remoteVirtualNetwork": remote, "provisioningState": "Succeeded"})
    return hub["connections"][-1]


@_cmd("network vhub connection list", "resource-group! vhub-name!")
def _vhub_connections(c: Call):
    return Table([("Name", "name"), ("RemoteVirtualNetwork", "remoteVirtualNetwork")], _find(c, "vhubs", c.get("vhub-name"))["connections"])


@_cmd("network vhub connection delete", BASE + " vhub-name!", write=True, confirm=True)
def _vhub_disconnect(c: Call):
    hub = _find(c, "vhubs", c.get("vhub-name"))
    row = _child(hub, "connections", c.get("name"), "Connection")
    hub["connections"].remove(row)


# ── Site Recovery ────────────────────────────────────────────────────────────────────────────────────────────────
_PI = "site-recovery protected-item"
_WHERE = "resource-group! vault-name! fabric-name! protection-container!"
_ITEM = _WHERE + " name replicated-protected-item-name"


def _items(c: Call) -> list:
    _group(c)
    scope = (c.get("vault-name"), c.get("resource-group"), c.get("fabric-name"), c.get("protection-container"))
    found = [r for r in _rows(c, "recovery") if (r["vault"], r["resourceGroup"], r["fabric"], r["container"]) == scope]
    if not found:
        raise Refused("(ResourceNotFound) No protected items in that vault, fabric and protection container.", 3)
    return found


def _item(c: Call) -> dict:
    name = c.get("name") or c.get("replicated-protected-item-name")
    if not name:
        raise Refused("the following arguments are required: --name/--replicated-protected-item-name/-n", 2)
    row = next((r for r in _items(c) if r["name"] == name), None)
    if row is None:
        raise Refused(f"(ResourceNotFound) Replication protected item '{name}' was not found.", 3)
    return row


@_cmd(_PI + " list", _WHERE)
def _asr_list(c: Call):
    return Table([("Name", "name"), ("ProtectionState", "protectionState"), ("ReplicationHealth", "replicationHealth"),
                  ("ActiveLocation", "activeLocation")], _items(c))


@_cmd(_PI + " show", _ITEM)
def _asr_show(c: Call):
    return _item(c)


@_cmd(_PI + " create", _ITEM + " policy-id provider-details")
def _asr_create(c: Call):
    raise Refused("enabling replication (protected-item create) is not modelled in this lab; vm-web01 is already replicated")


def _operation(c: Call, operation: str) -> dict:
    row = _item(c)
    if operation not in row["allowedOperations"]:
        raise Refused(f"(150089) {operation} is not allowed while the item is in state '{row['protectionState']}'. "
                      f"Allowed: {', '.join(row['allowedOperations']) or 'none'}.")
    return row


def _failover(c: Call, operation: str):
    row = _operation(c, operation)
    direction = c.get("failover-direction")
    if direction:
        _choice("failover-direction", direction, ("PrimaryToRecovery", "RecoveryToPrimary"))
        if (direction == "PrimaryToRecovery") != (row["activeLocation"] == "Primary"):
            raise Refused(f"(150089) The item is running in {row['activeLocation']}; --failover-direction {direction} does not apply.")
    row.update({"activeLocation": "Recovery" if row["activeLocation"] == "Primary" else "Primary",
                "protectionState": f"{operation}CommitPending", "allowedOperations": ["Commit"]})
    return row


@_cmd(_PI + " planned-failover", _ITEM + " failover-direction", write=True)
def _asr_planned(c: Call):
    return _failover(c, "PlannedFailover")


@_cmd(_PI + " unplanned-failover", _ITEM + " failover-direction source-site-operations", write=True)
def _asr_unplanned(c: Call):
    return _failover(c, "UnplannedFailover")


@_cmd(_PI + " failover-commit", _ITEM, write=True)
def _asr_commit(c: Call):
    row = _operation(c, "Commit")
    row.update({"protectionState": "FailoverCommitted", "replicationHealth": "Critical", "allowedOperations": ["Reprotect"]})
    return row


@_cmd(_PI + " reprotect", _ITEM + " failover-direction", write=True)
def _asr_reprotect(c: Call):
    row = _operation(c, "Reprotect")
    row.update({"protectionState": "Protected", "replicationHealth": "Normal",
                "allowedOperations": ["PlannedFailover", "UnplannedFailover", "DisableProtection"]})
    return row


@_cmd(_PI + " remove", _ITEM, write=True)
def _asr_remove(c: Call):
    row = _operation(c, "DisableProtection")
    c.state["svc"]["recovery"] = [r for r in _rows(c, "recovery") if r is not row]


@_cmd("site-recovery fabric list", "resource-group! vault-name!")
def _asr_fabrics(c: Call):
    _group(c)
    names = sorted({r["fabric"] for r in _rows(c, "recovery") if r["vault"] == c.get("vault-name")})
    return Table([("Name", "name")], [{"name": n} for n in names])


@_cmd("site-recovery protection-container list", "resource-group! vault-name! fabric-name!")
def _asr_containers(c: Call):
    _group(c)
    names = sorted({r["container"] for r in _rows(c, "recovery")
                    if r["vault"] == c.get("vault-name") and r["fabric"] == c.get("fabric-name")})
    return Table([("Name", "name")], [{"name": n} for n in names])


# ── Arc-enabled servers ──────────────────────────────────────────────────────────────────────────────────────────
@_cmd("connectedmachine list", "resource-group")
def _arc_list(c: Call):
    return _listing(c, "machines", NAMED + [("Status", "status"), ("OsName", "osName")])


@_cmd("connectedmachine show", BASE)
def _arc_show(c: Call):
    return _find(c, "machines", c.get("name"))


@_cmd("connectedmachine delete", BASE, write=True, confirm=True)
def _arc_delete(c: Call):
    _drop(c, "machines", _find(c, "machines", c.get("name")))


@_cmd("connectedmachine extension list", "resource-group! machine-name!")
def _arc_extensions(c: Call):
    return Table([("Name", "name"), ("Publisher", "publisher"), ("Type", "type"), ("State", "provisioningState")],
                 _find(c, "machines", c.get("machine-name"))["extensions"])


@_cmd("connectedmachine extension create", BASE + " machine-name! publisher! type! location!", write=True)
def _arc_extension(c: Call):
    machine = _find(c, "machines", c.get("machine-name"))
    if machine["status"] != "Connected":
        raise Refused(f"(HCRP409) The machine '{machine['name']}' is {machine['status']}; extensions need a connected agent.")
    row = {"name": c.get("name"), "publisher": c.get("publisher"), "type": c.get("type"), "provisioningState": "Succeeded"}
    machine["extensions"] = [x for x in machine["extensions"] if x["name"] != row["name"]] + [row]
    return row


@_cmd("connectedmachine extension delete", BASE + " machine-name!", write=True, confirm=True)
def _arc_extension_delete(c: Call):
    machine = _find(c, "machines", c.get("machine-name"))
    machine["extensions"].remove(_child(machine, "extensions", c.get("name"), "Extension"))


# ── Cache for Redis ──────────────────────────────────────────────────────────────────────────────────────────────
_REDIS_SKUS = ("Basic", "Standard", "Premium")
_SIZES = ("c0", "c1", "c2", "c3", "c4", "c5", "c6", "p1", "p2", "p3", "p4", "p5")


def _redis_size(sku: str, size: str) -> str:
    size = _choice("vm-size", size, _SIZES)
    if (size[0] == "p") != (sku == "Premium"):
        raise Refused(f"(InvalidRequestBody) VM size {size} does not belong to the {sku} SKU: Basic and Standard use C sizes, "
                      "Premium uses P sizes.")
    return size


def _redis_public(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in ("firewallRules", "keys")}


@_cmd("redis list", "resource-group")
def _redis_list(c: Call):
    found = _listing(c, "redis", NAMED + [("Sku", "sku"), ("VmSize", "vmSize")])
    return Table(found.columns, [_redis_public(r) for r in found.rows])


@_cmd("redis show", BASE)
def _redis_show(c: Call):
    return _redis_public(_find(c, "redis", c.get("name")))


@_cmd("redis create", BASE + " location! sku! vm-size! enable-non-ssl-port:b minimum-tls-version redis-version", write=True)
def _redis_create(c: Call):
    row = _new(c, "redis", c.get("name"), r"[A-Za-z0-9](?!.*--)[A-Za-z0-9-]{0,61}[A-Za-z0-9]")
    sku = _choice("sku", c.get("sku"), _REDIS_SKUS)
    row.update({"sku": sku, "vmSize": _redis_size(sku, c.get("vm-size")), "hostName": f"{c.get('name')}.redis.cache.windows.net",
                "sslPort": 6380, "enableNonSslPort": bool(c.get("enable-non-ssl-port")),
                "minimumTlsVersion": _choice("minimum-tls-version", c.get("minimum-tls-version") or "1.2", ("1.0", "1.1", "1.2")),
                "redisVersion": _choice("redis-version", c.get("redis-version") or "6.0", ("4.0", "6.0", "latest")),
                "firewallRules": [], "keys": {"Primary": 1, "Secondary": 1}})
    _rows(c, "redis").append(row)
    return _redis_public(row)


@_cmd("redis update", BASE + " sku vm-size", write=True)
def _redis_update(c: Call):
    row = _find(c, "redis", c.get("name"))
    if not (c.get("sku") or c.get("vm-size")):
        raise Refused("this lab models --sku and --vm-size on az redis update", 2)
    sku = _choice("sku", c.get("sku") or row["sku"], _REDIS_SKUS)
    if _REDIS_SKUS.index(sku) < _REDIS_SKUS.index(row["sku"]):
        raise Refused(f"(BadRequest) A cache cannot be scaled down from the {row['sku']} tier to {sku}.")
    size = _redis_size(sku, c.get("vm-size") or row["vmSize"])
    row.update({"sku": sku, "vmSize": size})
    return _redis_public(row)


@_cmd("redis delete", BASE, write=True, confirm=True)
def _redis_delete(c: Call):
    _drop(c, "redis", _find(c, "redis", c.get("name")))


def _keys(row: dict) -> dict:
    return {f"{k.lower()}Key": f"(simulated {k.lower()} key, generation {n})" for k, n in row["keys"].items()}


@_cmd("redis list-keys", BASE)
def _redis_keys(c: Call):
    return _keys(_find(c, "redis", c.get("name")))


@_cmd("redis regenerate-keys", BASE + " key-type!", write=True)
def _redis_regen(c: Call):
    row = _find(c, "redis", c.get("name"))
    row["keys"][_choice("key-type", c.get("key-type"), ("Primary", "Secondary"))] += 1
    return _keys(row)


@_cmd("redis force-reboot", BASE + " reboot-type!", write=True)
def _redis_reboot(c: Call):
    row = _find(c, "redis", c.get("name"))
    kind = _choice("reboot-type", c.get("reboot-type"), ("AllNodes", "PrimaryNode", "SecondaryNode"))
    if kind == "SecondaryNode" and row["sku"] == "Basic":
        raise Refused("(BadRequest) A Basic cache has one node; there is no secondary to reboot.")
    return {"message": f"Rebooting {kind} of {row['name']}"}


@_cmd("redis firewall-rules create", BASE + " rule-name! start-ip! end-ip!", write=True)
def _redis_rule(c: Call):
    row = _find(c, "redis", c.get("name"))
    start, end = _ip("start-ip", c.get("start-ip")), _ip("end-ip", c.get("end-ip"))
    if ipaddress.IPv4Address(start) > ipaddress.IPv4Address(end):
        raise Refused("(InvalidParameter) The start IP address is after the end IP address.")
    rule = {"name": c.get("rule-name"), "startIp": start, "endIp": end}
    row["firewallRules"] = [r for r in row["firewallRules"] if r["name"] != rule["name"]] + [rule]
    return rule


@_cmd("redis firewall-rules list", BASE)
def _redis_rules(c: Call):
    return Table([("Name", "name"), ("StartIp", "startIp"), ("EndIp", "endIp")], _find(c, "redis", c.get("name"))["firewallRules"])


# ── PostgreSQL flexible server ───────────────────────────────────────────────────────────────────────────────────
_PG = "postgres flexible-server"
_PG_SIZE = "sku-name tier storage-size high-availability backup-retention"
_PARAMETERS = {"max_connections": "100", "shared_buffers": "16384", "work_mem": "4096", "log_min_duration_statement": "-1",
               "azure.extensions": ""}


def _pg_public(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in ("firewallRules", "parameters", "databases")}


def _pg_server(c: Call, flag: str = "name") -> dict:
    return _find(c, "postgres", c.get(flag))


def _pg_sizing(c: Call, row: dict) -> dict:
    change = {}
    tier = _choice("tier", c.get("tier") or row.get("tier") or "GeneralPurpose", ("Burstable", "GeneralPurpose", "MemoryOptimized"))
    default = {"Burstable": "Standard_B1ms", "GeneralPurpose": "Standard_D2s_v3", "MemoryOptimized": "Standard_E2s_v3"}[tier]
    sku = c.get("sku-name") or (row.get("skuName") if row.get("tier") == tier else default)
    family = {"Burstable": "B", "GeneralPurpose": "D", "MemoryOptimized": "E"}[tier]
    if not re.fullmatch(rf"Standard_{family}\d+\w*", sku):
        raise Refused(f"(InvalidParameterValue) SKU {sku} is not in the {tier} tier.")
    storage = _int("storage-size", c.get("storage-size") or row.get("storageSizeGb") or 128, 32, 32768)
    if storage < row.get("storageSizeGb", 0):
        raise Refused("(InvalidParameterValue) Server storage cannot be decreased.")
    ha = _choice("high-availability", c.get("high-availability") or row.get("highAvailability") or "Disabled",
                 ("Disabled", "SameZone", "ZoneRedundant", "Enabled"))
    if ha != "Disabled" and tier == "Burstable":
        raise Refused("(HANotSupportedForBurstable) High availability is not supported on the Burstable tier.")
    retention = _int("backup-retention", c.get("backup-retention") or row.get("backupRetentionDays") or 7, 7, 35)
    change.update({"tier": tier, "skuName": sku, "storageSizeGb": storage, "highAvailability": ha, "backupRetentionDays": retention})
    return change


@_cmd(_PG + " list", "resource-group")
def _pg_list(c: Call):
    found = _listing(c, "postgres", NAMED + [("Version", "version"), ("SkuName", "skuName"), ("State", "state")])
    return Table(found.columns, [_pg_public(r) for r in found.rows])


@_cmd(_PG + " show", BASE)
def _pg_show(c: Call):
    return _pg_public(_pg_server(c))


@_cmd(_PG + " create", BASE + " location version admin-user admin-password public-access " + _PG_SIZE, write=True)
def _pg_create(c: Call):
    row = _new(c, "postgres", c.get("name"), r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]")
    row.update(_pg_sizing(c, {}))
    access = c.get("public-access") or "Enabled"
    rules = []
    if access not in ("Enabled", "Disabled", "None", "All"):
        start, _, end = access.partition("-")
        rules = [{"name": "FirewallIPAddress_1", "startIpAddress": _ip("public-access", start),
                  "endIpAddress": _ip("public-access", end or start)}]
    elif access == "All":
        rules = [{"name": "AllowAll", "startIpAddress": "0.0.0.0", "endIpAddress": "255.255.255.255"}]
    row.update({"version": _choice("version", c.get("version") or "16", ("13", "14", "15", "16", "17")),
                "administratorLogin": c.get("admin-user") or "fixitadmin", "state": "Ready",
                "publicNetworkAccess": "Disabled" if access == "Disabled" else "Enabled",
                "fullyQualifiedDomainName": f"{c.get('name')}.postgres.database.azure.com",
                "firewallRules": rules, "parameters": dict(_PARAMETERS), "databases": ["postgres"]})
    _rows(c, "postgres").append(row)
    return _pg_public(row)


@_cmd(_PG + " update", BASE + " " + _PG_SIZE, write=True)
def _pg_update(c: Call):
    row = _pg_server(c)
    if row["state"] != "Ready":
        raise Refused(f"(ServerIsNotReady) The server is {row['state']}.")
    row.update(_pg_sizing(c, row))
    return _pg_public(row)


@_cmd(_PG + " delete", BASE, write=True, confirm=True)
def _pg_delete(c: Call):
    _drop(c, "postgres", _pg_server(c))


def _pg_power(c: Call, before: str, after: str):
    row = _pg_server(c)
    if row["state"] != before:
        raise Refused(f"(InvalidServerState) The operation needs a server in state {before}; it is {row['state']}.")
    row["state"] = after


@_cmd(_PG + " stop", BASE, write=True)
def _pg_stop(c: Call):
    _pg_power(c, "Ready", "Stopped")


@_cmd(_PG + " start", BASE, write=True)
def _pg_start(c: Call):
    _pg_power(c, "Stopped", "Ready")


@_cmd(_PG + " restart", BASE, write=True)
def _pg_restart(c: Call):
    _pg_power(c, "Ready", "Ready")


@_cmd(_PG + " firewall-rule create", "resource-group! server-name! name start-ip-address end-ip-address", write=True)
def _pg_rule(c: Call):
    row = _pg_server(c, "server-name")
    if row["publicNetworkAccess"] == "Disabled":
        raise Refused("(InvalidParameterValue) Public network access is disabled on this server.")
    start = c.get("start-ip-address") or c.get("end-ip-address")
    if not start:
        raise Refused("usage error: --start-ip-address or --end-ip-address is required (this lab has no client address to detect)", 2)
    start, end = _ip("start-ip-address", start), _ip("end-ip-address", c.get("end-ip-address") or start)
    if ipaddress.IPv4Address(start) > ipaddress.IPv4Address(end):
        raise Refused("(InvalidParameterValue) The start IP address is after the end IP address.")
    rule = {"name": c.get("name") or f"FirewallIPAddress_{len(row['firewallRules']) + 1}", "startIpAddress": start, "endIpAddress": end}
    row["firewallRules"] = [r for r in row["firewallRules"] if r["name"] != rule["name"]] + [rule]
    return rule


@_cmd(_PG + " firewall-rule list", "resource-group! server-name!")
def _pg_rules(c: Call):
    return Table([("Name", "name"), ("StartIpAddress", "startIpAddress"), ("EndIpAddress", "endIpAddress")],
                 _pg_server(c, "server-name")["firewallRules"])


@_cmd(_PG + " firewall-rule delete", "resource-group! server-name! name!", write=True, confirm=True)
def _pg_rule_delete(c: Call):
    row = _pg_server(c, "server-name")
    rule = _child(row, "firewallRules", c.get("name"), "Firewall rule")
    row["firewallRules"].remove(rule)


def _parameter(row: dict, name: str) -> dict:
    if name not in row["parameters"]:
        raise Refused(f"(ConfigurationNotExists) This lab models the parameters {', '.join(row['parameters'])}, not '{name}'.")
    return {"name": name, "value": row["parameters"][name], "defaultValue": _PARAMETERS[name],
            "source": "system-default" if row["parameters"][name] == _PARAMETERS[name] else "user-override"}


@_cmd(_PG + " parameter show", "resource-group! server-name! name!")
def _pg_parameter(c: Call):
    return _parameter(_pg_server(c, "server-name"), c.get("name"))


@_cmd(_PG + " parameter set", "resource-group! server-name! name! value source", write=True)
def _pg_parameter_set(c: Call):
    row = _pg_server(c, "server-name")
    name = c.get("name")
    _parameter(row, name)
    value = str(c.get("value") or _PARAMETERS[name])
    if name != "azure.extensions" and not re.fullmatch(r"-?\d+", value):
        raise Refused(f"(InvalidParameterValue) The value '{value}' of {name} must be a number.")
    if name == "max_connections" and not 25 <= int(value) <= 5000:
        raise Refused("(InvalidParameterValue) max_connections must be from 25 to 5000.")
    row["parameters"][name] = value
    return _parameter(row, name)


@_cmd(_PG + " db create", "resource-group! server-name! database-name!", write=True)
def _pg_db(c: Call):
    row = _pg_server(c, "server-name")
    name = c.get("database-name")
    if name in row["databases"]:
        raise Refused(f"(Conflict) Database '{name}' already exists.")
    row["databases"].append(name)
    return {"name": name, "charset": "UTF8", "collation": "en_US.utf8"}


@_cmd(_PG + " db list", "resource-group! server-name!")
def _pg_dbs(c: Call):
    return Table([("Name", "name")], [{"name": n} for n in _pg_server(c, "server-name")["databases"]])


# ── entry points ─────────────────────────────────────────────────────────────────────────────────────────────────
_SHORTS = {
    # -s and -d and -v mean different things per command group.
    ("postgres",): {"-s": "server-name", "-d": "database-name", "-v": "value"},
}


def owns(tokens: list[str]) -> bool:
    return AZ.owns(tokens)


def run(state: dict, tokens: list[str]) -> tuple[dict, bool]:
    """(shell-shaped result, whether the state changed). `tokens` is the command line without the leading `az`."""
    ensure(state)
    short = {**cc.AZ_SHORT, **_SHORTS.get(tuple(tokens[:1]), {})}
    subscription = (state.get("subscription") or {})

    def same_subscription(command, flags):
        given = flags.get("subscription")
        if given and given not in (subscription.get("id"), subscription.get("name")):
            raise Refused(f"The subscription of '{given}' doesn't exist in cloud 'AzureCloud'.")

    return cc.run(AZ, state, tokens, short=short, check=same_subscription)
