"""Managed Kubernetes (Amazon EKS, Azure AKS, Google GKE) on the object model, driven by `aws`, `az` and `gcloud` in the
lab terminal.

The control plane belongs to the provider: there is no control plane node, ssh into it or kubeadm. `state["cloud"]`
is the provider's record (cluster, node pools, access grants, add-ons); worker nodes are created from the pools.
Command and flag names follow the providers' CLI references (aws eks, az aks, gcloud container). Everything the clouds do
asynchronously finishes at once, only the flags used here are accepted, and outputs are shortened. Account, subscription
and project identifiers are placeholders.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import k8s_managed_net as NET
from . import k8s_model as M

PROVIDERS = {"eks": "Amazon EKS", "aks": "Azure AKS", "gke": "Google GKE"}
CLI = {"aws": "eks", "az": "aks", "gcloud": "gke"}
VERSIONS = ("1.36", "1.37", "1.38")
PATCH = {"1.36": "1.36.8", "1.37": "1.37.4", "1.38": "1.38.0"}
# instance type -> (vCPU, memory)
SIZES = {
    "eks": {"t3.medium": ("2", "4Gi"), "m5.large": ("2", "8Gi"), "m5.xlarge": ("4", "16Gi")},
    "aks": {"Standard_D2s_v5": ("2", "8Gi"), "Standard_D4s_v5": ("4", "16Gi")},
    "gke": {"e2-medium": ("2", "4Gi"), "e2-standard-4": ("4", "16Gi")},
}
DEFAULT_SIZE = {"eks": "t3.medium", "aks": "Standard_D4s_v5", "gke": "e2-medium"}
ACCOUNT = "111122223333"  # AWS's documentation placeholder account
ROLE_PREFIX = f"arn:aws:iam::{ACCOUNT}:role/"
EKS_POLICIES = {"AmazonEKSClusterAdminPolicy": "admin", "AmazonEKSAdminPolicy": "admin", "AmazonEKSEditPolicy": "edit", "AmazonEKSViewPolicy": "view"}
POLICY_PREFIX = "arn:aws:eks::aws:cluster-access-policy/"
GKE_ROLES = {"roles/container.admin": "admin", "roles/container.developer": "edit", "roles/container.viewer": "view"}
AKS_ROLES = {"Azure Kubernetes Service RBAC Cluster Admin": "admin", "Azure Kubernetes Service RBAC Writer": "edit",
             "Azure Kubernetes Service RBAC Reader": "view"}
READ_VERBS = {"get", "describe", "logs", "top", "config", "version", "cluster-info", "auth", "explain", "api-resources", "api-versions", "events"}
EBS_DRIVER = "aws-ebs-csi-driver"


class CloudError(Exception):
    pass


def new_cloud(provider: str, caller: str = "") -> dict:
    return {"provider": provider, "cluster": None, "pools": {}, "access": {}, "addons": [], "connected": False,
            "caller": caller or default_caller(provider), "updates": [], "identity": default_caller(provider)}


def default_caller(provider: str) -> str:
    return {"eks": ROLE_PREFIX + "platform-admin", "aks": "platform-admin@example.com", "gke": "platform-admin@example.com"}[provider]


# --------------------------------------------------------------------------- what kubectl may do

def permission(state: dict) -> str:
    """'admin', 'edit', 'view' or '' for the identity kubectl authenticates as."""
    cloud = state["cloud"]
    caller = cloud["caller"]
    if caller == default_caller(cloud["provider"]):
        return "admin"  # the identity that created the cluster
    return (cloud["access"].get(caller) or {}).get("level", "")


def api_error(state: dict) -> str:
    cloud = state["cloud"]
    if not cloud["cluster"] or not cloud["connected"]:
        return "The connection to the server localhost:8080 was refused - did you specify the right host or port?"
    unreachable = NET.endpoint_error(cloud["provider"], cloud["cluster"])
    if unreachable:
        return unreachable
    if not permission(state):
        return {"eks": "error: You must be logged in to the server (Unauthorized)",
                "aks": f'Error from server (Forbidden): User "{cloud["caller"]}" cannot list resources: no Azure role assignment grants it',
                "gke": f'Error from server (Forbidden): User "{cloud["caller"]}" cannot list resources: requires a container.* IAM permission'}[cloud["provider"]]
    return ""


def forbidden(state: dict, tokens: list[str]) -> str:
    """A refusal for a kubectl command the caller's role does not cover ('' when allowed)."""
    cloud = state.get("cloud")
    if not cloud or tokens[0] not in ("kubectl", "k", "helm"):
        return ""
    level = permission(state)
    grant = cloud["access"].get(cloud["caller"]) or {}
    scope = grant.get("namespaces")
    if scope:
        ns = next((tokens[i + 1] for i, t in enumerate(tokens[:-1]) if t in ("-n", "--namespace")), "")
        ns = ns or next((t.split("=", 1)[1] for t in tokens if t.startswith("--namespace=")), "") or (state.get("context") or {}).get("namespace", "default")
        if ns not in scope or "-A" in tokens or "--all-namespaces" in tokens:
            return f'Error from server (Forbidden): User "{cloud["caller"]}" has access only in namespace(s) {", ".join(scope)}'
    verb, skip = "", False
    for t in tokens[1:]:
        if skip:
            skip = False
        elif t in ("-n", "--namespace", "--context"):
            skip = True
        elif not t.startswith("-"):
            verb = t
            break
    if level == "view" and verb not in READ_VERBS:
        return f'Error from server (Forbidden): User "{cloud["caller"]}" cannot {verb}: the granted role is read-only'
    return ""


# --------------------------------------------------------------------------- nodes

def _node_names(provider: str, cluster: str, pool: str, count: int) -> list[str]:
    tag = M.det_hash(f"{provider}:{cluster}:{pool}", 8)
    if provider == "eks":
        third = sum(map(ord, pool)) % 200
        return [f"ip-10-0-{third}-{10 + i}.ec2.internal" for i in range(count)]
    if provider == "aks":
        return [f"aks-{pool}-{tag}-vmss{i:06d}" for i in range(count)]
    return [f"gke-{cluster}-{pool}-{tag}-{M.det_hash(str(i), 4)}" for i in range(count)]


def _pool_label(provider: str) -> str:
    return {"eks": "eks.amazonaws.com/nodegroup", "aks": "agentpool", "gke": "cloud.google.com/gke-nodepool"}[provider]


def _remove_node(state: dict, name: str) -> None:
    M.objs(state, "Node").pop(M.key("Node", "", name), None)
    for key, pod in list(M.objs(state, "Pod").items()):
        if pod["spec"].get("nodeName") == name:
            del M.objs(state, "Pod")[key]


def sync_nodes(state: dict) -> None:
    """Make the cluster's Node objects match the pools."""
    from . import k8s_api, k8s_ctl, k8s_world
    cloud = state["cloud"]
    provider = cloud["provider"]
    label = _pool_label(provider)
    wanted: dict[str, tuple[str, dict]] = {}
    for pname, pool in cloud["pools"].items():
        for name in _node_names(provider, cloud["cluster"]["name"], pname, pool["count"]):
            wanted[name] = (pname, pool)
    for node in M.listing(state, "Node"):
        name = M.name_of(node)
        if name not in wanted or node["status"]["nodeInfo"]["kubeletVersion"] != "v" + PATCH[wanted[name][1]["version"]]:
            _remove_node(state, name)
    used = {a["address"] for n in M.listing(state, "Node") for a in n["status"].get("addresses", []) if a["type"] == "InternalIP"}
    for index, (name, (pname, pool)) in enumerate(wanted.items(), start=1):
        if M.get(state, "Node", "", name) is not None:
            continue
        subnets = NET.node_subnets(provider, cloud["cluster"], pool)
        cpu, mem = SIZES[provider][pool["size"]]
        labels = {label: pname, "node.kubernetes.io/instance-type": pool["size"], **pool.get("labels", {})}
        node = k8s_world.add_node(state, name, cpu, mem, labels=labels, taints=[dict(t) for t in pool.get("taints", [])],
                                  zone=("zone-a", "zone-b")[index % 2], idx=20 + len(M.objs(state, "Node")))
        node["metadata"]["_t"] = int(state.get("clock", 0))
        node["metadata"]["creationTimestamp"] = k8s_api.iso(node["metadata"]["_t"])
        node["status"]["nodeInfo"]["kubeletVersion"] = "v" + PATCH[pool["version"]]
        if subnets:
            chosen = subnets[index % len(subnets)]
            address = NET.free_address(chosen["cidr"], used)
            used.add(address)
            node["status"]["addresses"][0]["address"] = address
    k8s_ctl.reconcile(state)


def autoscale(state: dict) -> None:
    """Node pool autoscaling (AKS cluster autoscaler, GKE node pool autoscaling): add nodes while a pod is
    unschedulable and a larger pool could take it. Scale-down is not modelled."""
    from . import k8s_ctl
    if state.get("_autoscaling"):
        return
    state["_autoscaling"] = True
    try:
        for _ in range(10):
            pool_name = _pool_to_grow(state)
            if not pool_name:
                break
            state["cloud"]["pools"][pool_name]["count"] += 1
            sync_nodes(state)
            k8s_ctl.reconcile(state)
    finally:
        state.pop("_autoscaling", None)


def _pool_to_grow(state: dict) -> str:
    from . import k8s_ctl
    cloud = state["cloud"]
    for pod in M.listing(state, "Pod"):
        conditions = (pod.get("status") or {}).get("conditions") or []
        if not any(c.get("type") == "PodScheduled" and c.get("reason") == "Unschedulable" for c in conditions):
            continue
        cpu, mem = k8s_ctl.pod_requests(pod)
        selector = pod["spec"].get("nodeSelector") or {}
        for name, pool in cloud["pools"].items():
            limits = pool.get("autoscale")
            if not limits or pool["count"] >= limits["max"] or pool.get("taints"):
                continue
            labels = {_pool_label(cloud["provider"]): name, **pool.get("labels", {})}
            node_cpu, node_mem = SIZES[cloud["provider"]][pool["size"]]
            if all(labels.get(k) == v for k, v in selector.items()) and cpu < M.parse_cpu(node_cpu) and mem < M.parse_mem(node_mem):
                return name
    return ""


def _limits(f: dict, low: str, high: str) -> dict:
    lowest, highest = _count(_need(f, low), 0), _count(_need(f, high), 1)
    if lowest > highest:
        raise CloudError(f"error: --{low} must not be larger than --{high}")
    return {"min": lowest, "max": highest}


def create_cluster(state: dict, name: str, version: str, region: str, **extra: Any) -> None:
    from . import k8s_kubeadm, k8s_world
    cloud = state["cloud"]
    cloud["cluster"] = {"name": name, "version": version, "region": region, "status": "ACTIVE", **extra}
    state["cluster_version"] = "v" + PATCH[version]
    state["cluster_name"] = name
    k8s_kubeadm._upgrade_control_plane(state, "v" + PATCH[version])
    classes = {
        "eks": [("gp2", "kubernetes.io/aws-ebs", False)],
        "aks": [("managed-csi", "disk.csi.azure.com", True)],
        "gke": [("standard-rwo", "pd.csi.storage.gke.io", True)],
    }[cloud["provider"]]
    for key, sc in list(M.objs(state, "StorageClass").items()):
        del M.objs(state, "StorageClass")[key]
    for cname, provisioner, default in classes:
        note = ', annotations: {storageclass.kubernetes.io/is-default-class: "true"}' if default else ""
        k8s_world.apply_yaml(state, f"apiVersion: storage.k8s.io/v1\nkind: StorageClass\nmetadata: {{name: {cname}{note}}}\n"
                                    f"provisioner: {provisioner}\nvolumeBindingMode: WaitForFirstConsumer\n")


def _blocking_budget(state: dict) -> str:
    for pdb in M.listing(state, "PodDisruptionBudget"):
        status = pdb.get("status") or {}
        if status.get("expectedPods") and not status.get("disruptionsAllowed"):
            return f"{M.ns_of(pdb)}/{M.name_of(pdb)}"
    return ""


# --------------------------------------------------------------------------- argument parsing

def parse(tokens: list[str]) -> tuple[list[str], dict[str, str]]:
    words: list[str] = []
    flags: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("-") and len(t) > 1:
            if "=" in t:
                key, value = t.split("=", 1)
            elif i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                key, value = t, tokens[i + 1]
                i += 1
            else:
                key, value = t, "true"
            flags[key.lstrip("-")] = value
        else:
            words.append(t)
        i += 1
    return words, flags


def _need(flags: dict, *names: str) -> str:
    for n in names:
        if flags.get(n):
            return flags[n]
    raise CloudError(f"error: the following argument is required: --{names[0]}")


def _cluster(cloud: dict, name: str) -> dict:
    c = cloud["cluster"]
    if not c or c["name"] != name:
        missing = {"eks": f"An error occurred (ResourceNotFoundException): No cluster found for name: {name}.",
                   "aks": f"(ResourceNotFound) The managed cluster '{name}' was not found.",
                   "gke": f"ERROR: (gcloud.container.clusters) NOT_FOUND: cluster \"{name}\" not found."}[cloud["provider"]]
        raise CloudError(missing)
    return c


def _pool(cloud: dict, name: str) -> dict:
    if name not in cloud["pools"]:
        raise CloudError(f"error: node group/pool {name} not found (have: {', '.join(cloud['pools']) or 'none'})")
    return cloud["pools"][name]


def _version(value: str) -> str:
    short = ".".join(value.lstrip("v").split(".")[:2])
    if short not in VERSIONS:
        raise CloudError(f"error: version {value} is not offered in this lab ({', '.join(VERSIONS)})")
    return short


def _count(value: str, low: int = 0, high: int = 6) -> int:
    if not value.isdigit() or not low <= int(value) <= high:
        raise CloudError(f"error: node count must be between {low} and {high} in this lab")
    return int(value)


def _size(provider: str, value: str) -> str:
    size = value or DEFAULT_SIZE[provider]
    if size not in SIZES[provider]:
        raise CloudError(f"error: {size} is not offered in this lab ({', '.join(SIZES[provider])})")
    return size


def _next_minor(current: str, target: str) -> None:
    a, b = int(current.split(".")[1]), int(target.split(".")[1])
    if b <= a:
        raise CloudError(f"error: {target} is not newer than the current version {current}")
    if b != a + 1:
        raise CloudError(f"error: upgrade one minor version at a time ({current} -> 1.{a + 1})")


def _add_pool(state: dict, name: str, count: int, size: str, version: str, **extra: Any) -> None:
    cloud = state["cloud"]
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", name):
        raise CloudError("error: pool names use lowercase letters, digits and '-'")
    if name in cloud["pools"]:
        raise CloudError(f"error: {name} already exists")
    if len(cloud["pools"]) >= 3:
        raise CloudError("error: this lab allows at most 3 node pools")
    cloud["pools"][name] = {"count": count, "size": size, "version": version, "status": "ACTIVE", **extra}
    sync_nodes(state)


def _upgrade_control(state: dict, target: str) -> None:
    from . import k8s_kubeadm
    state["cloud"]["cluster"]["version"] = target
    state["cluster_version"] = "v" + PATCH[target]
    k8s_kubeadm._upgrade_control_plane(state, "v" + PATCH[target])


def _upgrade_pool(state: dict, name: str, target: str, force: bool = False) -> None:
    cloud = state["cloud"]
    pool = _pool(cloud, name)
    if int(target.split(".")[1]) > int(cloud["cluster"]["version"].split(".")[1]):
        raise CloudError(f"error: nodes cannot be newer than the control plane ({cloud['cluster']['version']})")
    blocked = "" if force else _blocking_budget(state)
    if blocked:
        cloud["updates"].append({"pool": name, "status": "Failed", "error": "PodEvictionFailure", "budget": blocked})
        raise CloudError(f"error: upgrade of {name} failed: PodEvictionFailure: PodDisruptionBudget {blocked} allows no disruption")
    pool["version"] = target
    cloud["updates"].append({"pool": name, "status": "Successful"})
    sync_nodes(state)


# --------------------------------------------------------------------------- aws

def _kv(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in re.split(r"[,\s]+", text) if "=" in part)


def _aws(state: dict, words: list[str], f: dict) -> str:
    cloud = state["cloud"]
    if words[:2] == ["sts", "get-caller-identity"]:
        return json.dumps({"Account": ACCOUNT, "Arn": cloud["identity"]}, indent=2)
    if words[:1] != ["eks"] or len(words) < 2:
        raise CloudError("aws: this lab supports `aws eks ...` and `aws sts get-caller-identity`")
    verb = words[1]
    region = f.get("region", "us-east-1")
    if verb == "list-clusters":
        return json.dumps({"clusters": [cloud["cluster"]["name"]] if cloud["cluster"] else []}, indent=2)
    if verb == "create-cluster":
        name = _need(f, "name")
        role = _need(f, "role-arn")
        vpc = _need(f, "resources-vpc-config")
        if cloud["cluster"]:
            raise CloudError("this lab holds one cluster")
        if not role.startswith(ROLE_PREFIX):
            raise CloudError(f"An error occurred (InvalidParameterException): {role} is not a role of account {ACCOUNT}")
        create_cluster(state, name, _version(f.get("kubernetes-version", VERSIONS[1])), region, roleArn=role,
                       resourcesVpcConfig=NET.eks_config(vpc))
        return json.dumps({"cluster": {"name": name, "version": cloud["cluster"]["version"], "status": "CREATING"}}, indent=2)
    name = f.get("cluster-name") or (words[3] if verb == "wait" and len(words) > 3 else None) or f.get("name", "")
    if verb == "wait":
        _cluster(cloud, name)
        return ""
    if verb == "describe-cluster":
        c = _cluster(cloud, name)
        return json.dumps({"cluster": {**c, "accessConfig": {"authenticationMode": "API"}}}, indent=2)
    if verb == "update-kubeconfig":
        c = _cluster(cloud, name)
        cloud["caller"] = f.get("role-arn", cloud["identity"])
        cloud["connected"] = True
        arn = f"arn:aws:eks:{c['region']}:{ACCOUNT}:cluster/{name}"
        state["kube_context"] = arn
        return f"Added new context {arn} to /home/lab/.kube/config"
    _cluster(cloud, name)
    if verb == "update-cluster-config":
        c = cloud["cluster"]
        current = c.get("resourcesVpcConfig") or NET.eks_config("subnetIds=subnet-0a1,subnet-0b2")
        c["resourcesVpcConfig"] = NET.eks_config(_need(f, "resources-vpc-config"), current)
        return json.dumps({"update": {"type": "EndpointAccessUpdate", "status": "Successful"}}, indent=2)
    if verb == "create-nodegroup":
        _need(f, "node-role")
        listed = [s for s in re.split(r"[,\s]+", _need(f, "subnets")) if s] + [w for w in words[2:] if w.startswith("subnet-")]
        subnets = NET.eks_subnets(listed)
        scale = _kv(f.get("scaling-config", "minSize=1,maxSize=2,desiredSize=2"))
        _add_pool(state, _need(f, "nodegroup-name"), _count(scale.get("desiredSize", "2"), 1),
                  _size("eks", f.get("instance-types", "")), cloud["cluster"]["version"],
                  min=_count(scale.get("minSize", "1")), max=_count(scale.get("maxSize", "3")), subnets=subnets)
        return json.dumps({"nodegroup": {"nodegroupName": f["nodegroup-name"], "status": "CREATING"}}, indent=2)
    if verb == "list-nodegroups":
        return json.dumps({"nodegroups": list(cloud["pools"])}, indent=2)
    if verb == "describe-nodegroup":
        group = _need(f, "nodegroup-name")
        return json.dumps({"nodegroup": {"nodegroupName": group, **_pool(cloud, group)}}, indent=2)
    if verb == "update-nodegroup-config":
        pool = _pool(cloud, _need(f, "nodegroup-name"))
        scale = _kv(_need(f, "scaling-config"))
        low, high = _count(scale.get("minSize", str(pool.get("min", 1)))), _count(scale.get("maxSize", str(pool.get("max", 3))))
        desired = _count(scale.get("desiredSize", str(pool["count"])))
        if not low <= desired <= high:
            raise CloudError("An error occurred (InvalidParameterException): desiredSize must be between minSize and maxSize")
        pool.update(count=desired, min=low, max=high)
        sync_nodes(state)
        return json.dumps({"update": {"type": "ConfigUpdate", "status": "Successful"}}, indent=2)
    if verb == "update-cluster-version":
        target = _version(_need(f, "kubernetes-version"))
        _next_minor(cloud["cluster"]["version"], target)
        behind = [p for p, v in cloud["pools"].items() if v["version"] != cloud["cluster"]["version"]]
        if behind:
            raise CloudError(f"An error occurred (InvalidRequestException): update node group(s) {', '.join(behind)} to the control plane version first")
        _upgrade_control(state, target)
        return json.dumps({"update": {"type": "VersionUpdate", "status": "InProgress"}}, indent=2)
    if verb == "update-nodegroup-version":
        group = _need(f, "nodegroup-name")
        _upgrade_pool(state, group, _version(f.get("kubernetes-version", cloud["cluster"]["version"])), "force" in f)
        return json.dumps({"update": {"type": "VersionUpdate", "status": "Successful"}}, indent=2)
    if verb == "create-access-entry":
        principal = _need(f, "principal-arn")
        if principal in cloud["access"]:
            raise CloudError("An error occurred (ResourceInUseException): the access entry already exists")
        cloud["access"][principal] = {"level": "", "policies": []}
        return json.dumps({"accessEntry": {"principalArn": principal, "type": "STANDARD"}}, indent=2)
    if verb == "associate-access-policy":
        principal = _need(f, "principal-arn")
        entry = cloud["access"].get(principal)
        if entry is None:
            raise CloudError("An error occurred (ResourceNotFoundException): create the access entry first")
        policy = _need(f, "policy-arn")
        level = EKS_POLICIES.get(policy.removeprefix(POLICY_PREFIX)) if policy.startswith(POLICY_PREFIX) else None
        if level is None:
            raise CloudError(f"An error occurred (InvalidParameterException): policy ARNs look like {POLICY_PREFIX}AmazonEKSViewPolicy")
        scope = _kv(_need(f, "access-scope"))
        namespaces = [n for n in _need(f, "access-scope").split("namespaces=")[-1].split(",") if "=" not in n] if scope.get("type") == "namespace" else []
        if scope.get("type") not in ("cluster", "namespace") or (scope.get("type") == "namespace" and not namespaces):
            raise CloudError("An error occurred (InvalidParameterException): --access-scope is type=cluster or type=namespace,namespaces=NAME")
        entry.update(level=level, namespaces=namespaces)
        entry["policies"] = [policy.removeprefix(POLICY_PREFIX)]
        return json.dumps({"associatedAccessPolicy": {"policyArn": policy, "accessScope": scope.get("type")}}, indent=2)
    if verb == "list-access-entries":
        return json.dumps({"accessEntries": [cloud["identity"], *cloud["access"]]}, indent=2)
    if verb == "create-addon":
        addon = _need(f, "addon-name")
        if addon != EBS_DRIVER:
            raise CloudError(f"only the {EBS_DRIVER} add-on is simulated here")
        if addon not in cloud["addons"]:
            cloud["addons"].append(addon)
        return json.dumps({"addon": {"addonName": addon, "status": "ACTIVE"}}, indent=2)
    if verb == "list-addons":
        return json.dumps({"addons": cloud["addons"]}, indent=2)
    raise CloudError(f"aws eks {verb} is not simulated in this lab")


# --------------------------------------------------------------------------- az

def _az(state: dict, words: list[str], f: dict) -> str:
    cloud = state["cloud"]
    if words[:3] == ["role", "assignment", "create"]:
        role, who = _need(f, "role"), _need(f, "assignee")
        if role not in AKS_ROLES:
            raise CloudError(f"(RoleDefinitionDoesNotExist) use one of: {', '.join(AKS_ROLES)}")
        _need(f, "scope")
        cloud["access"][who] = {"level": AKS_ROLES[role], "policies": [role]}
        return json.dumps({"principalName": who, "roleDefinitionName": role}, indent=2)
    if words[:1] != ["aks"] or len(words) < 2:
        raise CloudError("az: this lab supports `az aks ...` and `az role assignment create`")
    verb = words[1]
    if verb == "list":
        return json.dumps([cloud["cluster"]] if cloud["cluster"] else [], indent=2)
    group = _need(f, "resource-group", "g")
    if verb == "create":
        name = _need(f, "name", "n")
        if cloud["cluster"]:
            raise CloudError("this lab holds one cluster")
        count, size = _count(f.get("node-count", f.get("c", "3")), 1), _size("aks", f.get("node-vm-size", ""))
        plugin = f.get("network-plugin", "azure")
        if plugin not in ("azure", "kubenet"):
            raise CloudError("error: --network-plugin is azure or kubenet")
        create_cluster(state, name, _version(f.get("kubernetes-version", VERSIONS[1])), f.get("location", "eastus"), resourceGroup=group,
                       networkPlugin=plugin, vnetSubnet=NET.aks_subnet(f.get("vnet-subnet-id", "aks-subnet")),
                       apiServerAccessProfile=NET.aks_profile(f))
        _add_pool(state, "nodepool1", count, size, cloud["cluster"]["version"], mode="System")
        return json.dumps({"name": name, "provisioningState": "Succeeded", "kubernetesVersion": cloud["cluster"]["version"]}, indent=2)
    if verb == "nodepool":
        action = words[2] if len(words) > 2 else ""
        _cluster(cloud, _need(f, "cluster-name"))
        if action == "list":
            return json.dumps([{"name": k, **v} for k, v in cloud["pools"].items()], indent=2)
        name = _need(f, "name", "n")
        if action == "add":
            labels = _kv(f.get("labels", ""))
            taints = []
            for item in filter(None, f.get("node-taints", "").split(",")):
                found = re.fullmatch(r"([\w./-]+)=([\w.-]*):(NoSchedule|PreferNoSchedule|NoExecute)", item)
                if not found:
                    raise CloudError("error: --node-taints takes key=value:Effect")
                taints.append({"key": found.group(1), "value": found.group(2), "effect": found.group(3)})
            _add_pool(state, name, _count(f.get("node-count", "3"), 1), _size("aks", f.get("node-vm-size", "")),
                      cloud["cluster"]["version"], mode=f.get("mode", "User"), labels=labels, taints=taints,
                      **({"autoscale": _limits(f, "min-count", "max-count")} if "enable-cluster-autoscaler" in f else {}))
        elif action == "scale":
            _pool(cloud, name)["count"] = _count(_need(f, "node-count", "c"))
            sync_nodes(state)
        elif action == "update":
            if "enable-cluster-autoscaler" in f or "update-cluster-autoscaler" in f:
                _pool(cloud, name)["autoscale"] = _limits(f, "min-count", "max-count")
            elif "disable-cluster-autoscaler" in f:
                _pool(cloud, name).pop("autoscale", None)
            else:
                raise CloudError("az aks nodepool update: this lab supports the cluster autoscaler flags")
            sync_nodes(state)
        elif action == "upgrade":
            _upgrade_pool(state, name, _version(f.get("kubernetes-version", cloud["cluster"]["version"])))
        else:
            raise CloudError("az aks nodepool: use add, list, scale, update or upgrade")
        return json.dumps({"name": name, **cloud["pools"][name], "provisioningState": "Succeeded"}, indent=2)
    name = _need(f, "name", "n")
    c = _cluster(cloud, name)
    if c.get("resourceGroup") != group:
        raise CloudError(f"(ResourceGroupNotFound) cluster {name} is not in resource group {group}")
    if verb == "update":
        if "api-server-authorized-ip-ranges" not in f:
            raise CloudError("az aks update: this lab supports --api-server-authorized-ip-ranges")
        c["apiServerAccessProfile"] = NET.aks_profile(f, c.get("apiServerAccessProfile"))
        return json.dumps({"name": name, "provisioningState": "Succeeded", "apiServerAccessProfile": c["apiServerAccessProfile"]}, indent=2)
    if verb == "show":
        return json.dumps({**c, "agentPoolProfiles": [{"name": k, **v} for k, v in cloud["pools"].items()]}, indent=2)
    if verb == "get-credentials":
        cloud["connected"] = True
        cloud["caller"] = cloud["identity"]
        state["kube_context"] = name
        return f'Merged "{name}" as current context in /home/lab/.kube/config'
    if verb == "get-upgrades":
        later = [PATCH[v] for v in VERSIONS if int(v.split(".")[1]) == int(c["version"].split(".")[1]) + 1]
        return "Name     ResourceGroup    MasterVersion    Upgrades\n" f"default  {group:<16} {PATCH[c['version']]:<16} {', '.join(later) or 'None available'}"
    if verb == "upgrade":
        target = _version(_need(f, "kubernetes-version", "k"))
        _next_minor(c["version"], target)
        if not {"yes", "y"} & set(f):
            raise CloudError("This lab terminal cannot answer prompts: add --yes")
        _upgrade_control(state, target)
        if "control-plane-only" not in f:
            for pool in list(cloud["pools"]):
                _upgrade_pool(state, pool, target)
        return json.dumps({"name": name, "provisioningState": "Succeeded", "kubernetesVersion": target}, indent=2)
    raise CloudError(f"az aks {verb} is not simulated in this lab")


# --------------------------------------------------------------------------- gcloud

def _gcloud(state: dict, words: list[str], f: dict) -> str:
    cloud = state["cloud"]
    if words[:2] == ["projects", "add-iam-policy-binding"]:
        member, role = _need(f, "member"), _need(f, "role")
        if role not in GKE_ROLES:
            raise CloudError(f"ERROR: use one of: {', '.join(GKE_ROLES)}")
        if ":" not in member:
            raise CloudError("ERROR: --member looks like user:name@example.com")
        cloud["access"][member.split(":", 1)[1]] = {"level": GKE_ROLES[role], "policies": [role]}
        return f"Updated IAM policy for project [{words[2] if len(words) > 2 else 'demo-project'}]."
    if words[:1] != ["container"] or len(words) < 3:
        raise CloudError("gcloud: this lab supports `gcloud container clusters|node-pools ...` and `gcloud projects add-iam-policy-binding`")
    group, verb, rest = words[1], words[2], words[3:]
    where = f.get("zone") or f.get("region") or f.get("location") or "us-central1-a"
    if group == "node-pools":
        _cluster(cloud, _need(f, "cluster"))
        if verb == "list":
            return "\n".join(["NAME          MACHINE_TYPE   NODE_VERSION"] + [f"{k:<13} {v['size']:<14} {PATCH[v['version']]}" for k, v in cloud["pools"].items()])
        if verb != "create" or not rest:
            raise CloudError("gcloud container node-pools: use create or list")
        _add_pool(state, rest[0], _count(f.get("num-nodes", "3"), 1), _size("gke", f.get("machine-type", "")), cloud["cluster"]["version"],
                  labels=_kv(f.get("node-labels", "")),
                  **({"autoscale": _limits(f, "min-nodes", "max-nodes")} if "enable-autoscaling" in f else {}))
        return f"Created node pool [{rest[0]}]."
    if group != "clusters":
        raise CloudError(f"gcloud container {group} is not simulated in this lab")
    if verb == "list":
        c = cloud["cluster"]
        return "NAME  LOCATION  MASTER_VERSION  STATUS\n" + (f"{c['name']}  {c['region']}  {PATCH[c['version']]}  RUNNING" if c else "")
    name = rest[0] if rest else ""
    if verb == "create":
        if not name:
            raise CloudError("ERROR: a cluster name is required")
        if cloud["cluster"]:
            raise CloudError("this lab holds one cluster")
        count, size = _count(f.get("num-nodes", "3"), 1), _size("gke", f.get("machine-type", ""))
        create_cluster(state, name, _version(f.get("cluster-version", VERSIONS[1])), where, **NET.gke_network(f),
                       masterAuthorizedNetworksConfig=NET.gke_authorized(f))
        _add_pool(state, "default-pool", count, size, cloud["cluster"]["version"])
        return f"Created [{name}]."
    c = _cluster(cloud, name)
    if verb == "describe":
        return json.dumps({**c, "nodePools": [{"name": k, **v} for k, v in cloud["pools"].items()]}, indent=2)
    if verb == "get-credentials":
        cloud["connected"] = True
        cloud["caller"] = f.get("account", cloud["identity"])
        state["kube_context"] = f"gke_demo-project_{c['region']}_{name}"
        return f"Fetching cluster endpoint and auth data.\nkubeconfig entry generated for {name}."
    if verb == "update":
        pool = f.get("node-pool", "default-pool")
        if {"enable-master-authorized-networks", "no-enable-master-authorized-networks", "master-authorized-networks"} & set(f):
            c["masterAuthorizedNetworksConfig"] = NET.gke_authorized(f, c.get("masterAuthorizedNetworksConfig"))
            return f"Updated [{name}]."
        if "enable-autoscaling" in f:
            _pool(cloud, pool)["autoscale"] = _limits(f, "min-nodes", "max-nodes")
        elif "no-enable-autoscaling" in f:
            _pool(cloud, pool).pop("autoscale", None)
        else:
            raise CloudError("gcloud container clusters update: this lab supports the node autoscaling flags")
        sync_nodes(state)
        return f"Updated node pool [{pool}] of cluster [{name}]."
    if verb == "resize":
        pool = f.get("node-pool", "default-pool")
        _pool(cloud, pool)["count"] = _count(_need(f, "num-nodes", "size"))
        sync_nodes(state)
        return f"Resizing [{name}]...done."
    if verb == "upgrade":
        if not {"quiet", "q"} & set(f):
            raise CloudError("This lab terminal cannot answer prompts: add --quiet")
        if "master" in f:
            target = _version(_need(f, "cluster-version"))
            _next_minor(c["version"], target)
            _upgrade_control(state, target)
            return f"Master of cluster [{name}] has been upgraded to {PATCH[target]}."
        pool = _need(f, "node-pool")
        _upgrade_pool(state, pool, _version(f.get("cluster-version", c["version"])))
        return f"Node pool [{pool}] of cluster [{name}] has been upgraded."
    raise CloudError(f"gcloud container clusters {verb} is not simulated in this lab")


RUNNERS = {"aws": _aws, "az": _az, "gcloud": _gcloud}


def run(ctx: Any, tokens: list[str]) -> None:
    state = ctx.state
    program = tokens[0]
    cloud = state.get("cloud")
    if not cloud or CLI[program] != cloud["provider"]:
        ctx.out.fail(f"bash: {program}: command not found (this cluster has no {program} account)", 127)
        return
    words, flags = parse(tokens[1:])
    try:
        ctx.out.say(RUNNERS[program](state, words, flags))
    except (CloudError, NET.NetworkError) as exc:
        ctx.out.fail(str(exc), 1)
        return
    ctx.note("cloud", words[1] if len(words) > 1 else "", "", " ".join(words))


def public(state: dict) -> dict | None:
    """The provider's view of the cluster, for the consoles."""
    cloud = state.get("cloud")
    if not cloud:
        return None
    cluster = cloud["cluster"]
    version = int(cluster["version"].split(".")[1]) if cluster else 0
    nodes = []
    for node in M.listing(state, "Node") if cluster else []:
        labels = node["metadata"].get("labels") or {}
        nodes.append({"name": M.name_of(node), "pool": labels.get(_pool_label(cloud["provider"]), ""),
                      "version": node["status"]["nodeInfo"]["kubeletVersion"],
                      "address": next((a["address"] for a in node["status"].get("addresses", []) if a["type"] == "InternalIP"), "")})
    workloads = [{"namespace": M.ns_of(d), "name": M.name_of(d), "replicas": d["spec"].get("replicas", 1),
                  "ready": (d.get("status") or {}).get("readyReplicas", 0)}
                 for d in (M.listing(state, "Deployment") if cluster else []) if M.ns_of(d) != "kube-system"]
    return {"provider": cloud["provider"], "title": PROVIDERS[cloud["provider"]], "cluster": cluster,
            "pools": [{"name": k, **v} for k, v in cloud["pools"].items()], "addons": list(cloud["addons"]),
            "access": [{"principal": cloud["identity"], "level": "admin", "policies": ["cluster creator"]}]
            + [{"principal": k, **v} for k, v in cloud["access"].items()],
            "updates": list(cloud["updates"][-10:]), "network": NET.network(cloud["provider"]),
            "endpoint_error": NET.endpoint_error(cloud["provider"], cluster) if cluster else "",
            "connected": cloud["connected"], "nodes": nodes, "workloads": workloads, "workstation_ip": NET.WORKSTATION_IP,
            "options": {"versions": list(VERSIONS), "sizes": list(SIZES[cloud["provider"]]),
                        "upgrades": [v for v in VERSIONS if int(v.split(".")[1]) == version + 1]}}
