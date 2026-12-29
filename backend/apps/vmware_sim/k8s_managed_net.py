"""VPC networking of the managed clusters in `k8s_managed`: the account's network and subnets, where nodes get their
addresses, and who can reach the API server (public or private endpoint, allowed source ranges).

The lab terminal and console sit outside the cluster's network, at one public address (a documentation range).
"""
from __future__ import annotations

import ipaddress
import re

WORKSTATION_IP = "203.0.113.10"

NETWORKS = {
    "eks": {"name": "vpc-0lab", "cidr": "10.0.0.0/16", "subnets": [
        {"id": "subnet-0a1", "cidr": "10.0.1.0/24", "zone": "us-east-1a", "public": False},
        {"id": "subnet-0b2", "cidr": "10.0.2.0/24", "zone": "us-east-1b", "public": False},
        {"id": "subnet-0c3", "cidr": "10.0.101.0/24", "zone": "us-east-1a", "public": True},
        {"id": "subnet-0d4", "cidr": "10.0.102.0/24", "zone": "us-east-1b", "public": True}]},
    "aks": {"name": "vnet-shop", "cidr": "10.224.0.0/12", "subnets": [
        {"id": "aks-subnet", "cidr": "10.224.0.0/16", "zone": "eastus", "public": False},
        {"id": "apps-subnet", "cidr": "10.225.0.0/24", "zone": "eastus", "public": False}]},
    "gke": {"name": "default", "cidr": "10.128.0.0/9", "subnets": [
        {"id": "default", "cidr": "10.128.0.0/20", "zone": "us-central1", "public": False},
        {"id": "gke-subnet", "cidr": "10.132.0.0/24", "zone": "us-central1", "public": False}]},
}


class NetworkError(Exception):
    pass


def network(provider: str) -> dict:
    return NETWORKS[provider]


def subnet(provider: str, sid: str) -> dict | None:
    return next((s for s in NETWORKS[provider]["subnets"] if s["id"] == sid), None)


def key_values(text: str) -> dict[str, str]:
    """`a=1,2,b=3` as {'a': '1,2', 'b': '3'}: a part without '=' belongs to the key before it."""
    out: dict[str, str] = {}
    last = ""
    for part in filter(None, re.split(r"[,\s]+", text)):
        if "=" in part:
            last, value = part.split("=", 1)
            out[last] = value
        elif last:
            out[last] += "," + part
    return out


def cidrs(text: str) -> list[str]:
    out = []
    for part in filter(None, re.split(r"[,\s]+", text or "")):
        try:
            out.append(str(ipaddress.ip_network(part if "/" in part else part + "/32", strict=False)))
        except ValueError:
            raise NetworkError(f"error: {part} is not a CIDR block (for example {WORKSTATION_IP}/32)") from None
    return out


def _allows(ranges: list[str]) -> bool:
    address = ipaddress.ip_address(WORKSTATION_IP)
    return any(address in ipaddress.ip_network(r) for r in ranges)


def _flag(value: str, name: str) -> bool:
    if value.lower() not in ("true", "false"):
        raise NetworkError(f"error: {name} is true or false")
    return value.lower() == "true"


def eks_subnets(ids: list[str]) -> list[str]:
    missing = [s for s in ids if not subnet("eks", s)]
    if missing:
        raise NetworkError(f"An error occurred (InvalidParameterException): The subnet ID '{missing[0]}' does not exist in {NETWORKS['eks']['name']}")
    return ids


def eks_config(text: str, current: dict | None = None) -> dict:
    """`--resources-vpc-config` of create-cluster (current is None) or update-cluster-config."""
    values = key_values(text)
    unknown = set(values) - {"subnetIds", "securityGroupIds", "endpointPublicAccess", "endpointPrivateAccess", "publicAccessCidrs"}
    if unknown or not values:
        raise NetworkError("An error occurred (InvalidParameterException): --resources-vpc-config takes subnetIds, securityGroupIds, "
                           "endpointPublicAccess, endpointPrivateAccess and publicAccessCidrs")
    if current is None:
        ids = eks_subnets([s for s in values.get("subnetIds", "").split(",") if s])
        if len({subnet("eks", s)["zone"] for s in ids}) < 2:
            raise NetworkError("An error occurred (InvalidParameterException): Subnets specified must be in at least two different AZs")
        config = {"vpcId": NETWORKS["eks"]["name"], "subnetIds": ids, "endpointPublicAccess": True,
                  "endpointPrivateAccess": False, "publicAccessCidrs": ["0.0.0.0/0"]}
    else:
        if "subnetIds" in values or "securityGroupIds" in values:
            raise NetworkError("An error occurred (InvalidParameterException): this lab changes only the endpoint settings of an existing cluster")
        config = dict(current)
    for name in ("endpointPublicAccess", "endpointPrivateAccess"):
        if name in values:
            config[name] = _flag(values[name], name)
    if "publicAccessCidrs" in values:
        config["publicAccessCidrs"] = cidrs(values["publicAccessCidrs"])
    if "securityGroupIds" in values:
        config["securityGroupIds"] = values["securityGroupIds"].split(",")
    if not config["endpointPublicAccess"] and not config["endpointPrivateAccess"]:
        raise NetworkError("An error occurred (InvalidParameterException): public and private endpoint access cannot both be disabled")
    return config


def aks_profile(flags: dict, current: dict | None = None) -> dict:
    profile = dict(current or {"authorizedIpRanges": [], "enablePrivateCluster": False})
    if "enable-private-cluster" in flags:
        profile["enablePrivateCluster"] = True
    if "api-server-authorized-ip-ranges" in flags:
        value = flags["api-server-authorized-ip-ranges"]
        profile["authorizedIpRanges"] = [] if value in ("", "true") else cidrs(value)
    return profile


def aks_subnet(value: str) -> str:
    name = value.rstrip("/").split("/")[-1]
    if not subnet("aks", name):
        have = ", ".join(s["id"] for s in NETWORKS["aks"]["subnets"])
        raise NetworkError(f"(SubnetNotFound) subnet {name} does not exist in {NETWORKS['aks']['name']} (have: {have})")
    return name


def gke_network(flags: dict) -> dict:
    name = flags.get("network", "default")
    sub = flags.get("subnetwork", "default")
    if name != NETWORKS["gke"]["name"]:
        raise NetworkError(f"ERROR: network {name} not found (have: {NETWORKS['gke']['name']})")
    if not subnet("gke", sub):
        raise NetworkError(f"ERROR: subnetwork {sub} not found (have: {', '.join(s['id'] for s in NETWORKS['gke']['subnets'])})")
    return {"network": name, "subnetwork": sub,
            "privateClusterConfig": {"enablePrivateNodes": "enable-private-nodes" in flags or "enable-private-endpoint" in flags,
                                     "enablePrivateEndpoint": "enable-private-endpoint" in flags}}


def gke_authorized(flags: dict, current: dict | None = None) -> dict:
    config = dict(current or {"enabled": False, "cidrBlocks": []})
    if "enable-master-authorized-networks" in flags:
        config["enabled"] = True
    if "no-enable-master-authorized-networks" in flags:
        config = {"enabled": False, "cidrBlocks": []}
    if "master-authorized-networks" in flags:
        if not config["enabled"]:
            raise NetworkError("ERROR: --master-authorized-networks requires --enable-master-authorized-networks")
        config["cidrBlocks"] = cidrs(flags["master-authorized-networks"])
    return config


def endpoint_error(provider: str, cluster: dict) -> str:
    """Why the lab terminal cannot reach this cluster's API server ('' when it can)."""
    if provider == "eks":
        vpc = cluster.get("resourcesVpcConfig") or {}
        blocked = not vpc.get("endpointPublicAccess", True) or not _allows(vpc.get("publicAccessCidrs", ["0.0.0.0/0"]))
    elif provider == "aks":
        profile = cluster.get("apiServerAccessProfile") or {}
        ranges = profile.get("authorizedIpRanges") or []
        blocked = bool(profile.get("enablePrivateCluster")) or bool(ranges) and not _allows(ranges)
    else:
        config = cluster.get("masterAuthorizedNetworksConfig") or {}
        blocked = bool((cluster.get("privateClusterConfig") or {}).get("enablePrivateEndpoint")) or (
            bool(config.get("enabled")) and not _allows(config.get("cidrBlocks") or []))
    if not blocked:
        return ""
    return ("Unable to connect to the server: dial tcp: i/o timeout (the API server endpoint does not accept connections from "
            f"{WORKSTATION_IP}, this lab terminal's public address)")


def node_subnets(provider: str, cluster: dict, pool: dict) -> list[dict]:
    if provider == "eks":
        ids = pool.get("subnets") or (cluster.get("resourcesVpcConfig") or {}).get("subnetIds") or ["subnet-0a1", "subnet-0b2"]
    elif provider == "aks":
        ids = [cluster.get("vnetSubnet") or "aks-subnet"]
    else:
        ids = [cluster.get("subnetwork") or "default"]
    return [s for s in (subnet(provider, i) for i in ids) if s]


def free_address(cidr: str, used: set[str]) -> str:
    for index, host in enumerate(ipaddress.ip_network(cidr).hosts()):
        if index >= 9 and str(host) not in used:
            return str(host)
    raise NetworkError(f"error: no free address left in {cidr}")
