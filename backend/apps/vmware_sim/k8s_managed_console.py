"""The AWS, Azure and GCP consoles' window onto the managed cluster of a Kubernetes lab.

There is one cluster: the Kubernetes lab's own state. A console reads it from there, and every console change is turned
into the provider CLI command that does it and run like a command typed in the lab terminal, so the console, the
terminal and the grader cannot disagree.
"""
from __future__ import annotations

import shlex

from apps.labs.provisioner.simulation import sim_store

from . import k8s_managed as G

PROGRAM = {"eks": "aws", "aks": "az", "gke": "gcloud"}
# The command groups of each provider CLI that belong to the cluster; a console's Cloud Shell hands these over.
SHELL_PREFIXES = {"eks": (("aws", "eks"),), "aks": (("az", "aks"), ("az", "role", "assignment", "create")),
                  "gke": (("gcloud", "container"), ("gcloud", "projects", "add-iam-policy-binding"))}


def _entry(session_id: str, provider: str, slug: str = "") -> dict | None:
    """The Kubernetes lab state behind this session, when it has a cluster account at this provider."""
    from . import k8s_engine
    entry = sim_store.load(str(session_id), "kubernetes")
    if entry is None and slug.startswith(f"k8s-{provider}-"):
        k8s_engine.get_state(session_id, slug)  # the console was opened before the terminal or the cluster console
        entry = sim_store.load(str(session_id), "kubernetes")
    state = (entry or {}).get("state") or {}
    if not state.get("graded") or (state.get("cloud") or {}).get("provider") != provider:
        return None
    return entry


def view(session_id: str, provider: str, slug: str = "") -> dict | None:
    entry = _entry(session_id, provider, slug)
    return G.public(entry["state"]) if entry else None


def _run(session_id: str, state: dict, line: str) -> dict:
    from . import k8s_engine
    if state.get("peers"):  # a lab with two clusters: the provider account belongs to the lab's own one
        line += f" --context {state['home_context']}"
    return k8s_engine.run_command(str(session_id), line)


def shell(session_id: str, provider: str, line: str) -> dict | None:
    """A Cloud Shell line that concerns the lab's managed cluster, run on it. None for any other line."""
    try:
        tokens = shlex.split(line or "")
    except ValueError:
        return None
    if not any(tuple(tokens[:len(p)]) == p for p in SHELL_PREFIXES[provider]) or "\n" in line:
        return None
    entry = _entry(session_id, provider)
    if entry is None:
        return None
    # Re-quoted, so pipes and redirections typed here are arguments and nothing else runs.
    res = _run(session_id, entry["state"], shlex.join(tokens))
    ok = res["exit_code"] == 0
    return {"ok": ok, "rc": res["exit_code"], "stdout": res["output"] if ok else "", "stderr": "" if ok else res["output"],
            "error": "" if ok else res["output"]}


class _Bad(Exception):
    pass


def _value(params: dict, name: str, default: str | None = None) -> str:
    raw = params.get(name)
    if raw is None or raw == "":
        if default is None:
            raise _Bad(f"{name.replace('_', ' ')} is required")
        return default
    if isinstance(raw, (list, tuple)):
        raw = ",".join(str(v) for v in raw)
    text = str(raw).strip()
    if text.startswith("-") or any(c in text for c in "\r\n"):
        raise _Bad(f"{name.replace('_', ' ')} is not a valid value")
    return text


def _eks(cloud: dict, op: str, p: dict) -> list[list[str]]:
    cluster = (cloud["cluster"] or {}).get("name", "")
    if op == "create_cluster":
        vpc = f"subnetIds={_value(p, 'subnets')},endpointPublicAccess={'false' if p.get('public_access') is False else 'true'}"
        if p.get("private_access"):
            vpc += ",endpointPrivateAccess=true"
        if p.get("public_cidrs"):
            vpc += f",publicAccessCidrs={_value(p, 'public_cidrs')}"
        return [["aws", "eks", "create-cluster", "--name", _value(p, "name"), "--kubernetes-version", _value(p, "version"),
                 "--role-arn", _value(p, "role_arn"), "--resources-vpc-config", vpc]]
    base = ["aws", "eks"]
    named = ["--cluster-name", cluster]
    if op == "create_pool":
        return [base + ["create-nodegroup", *named, "--nodegroup-name", _value(p, "name"), "--node-role", _value(p, "node_role"),
                        "--subnets", _value(p, "subnets"), "--scaling-config",
                        f"minSize={_value(p, 'min')},maxSize={_value(p, 'max')},desiredSize={_value(p, 'count')}",
                        "--instance-types", _value(p, "size")]]
    if op == "scale_pool":
        return [base + ["update-nodegroup-config", *named, "--nodegroup-name", _value(p, "name"), "--scaling-config",
                        f"minSize={_value(p, 'min')},maxSize={_value(p, 'max')},desiredSize={_value(p, 'count')}"]]
    if op == "upgrade_control":
        return [base + ["update-cluster-version", "--name", cluster, "--kubernetes-version", _value(p, "version")]]
    if op == "upgrade_pool":
        return [base + ["update-nodegroup-version", *named, "--nodegroup-name", _value(p, "name"),
                        "--kubernetes-version", _value(p, "version")]]
    if op == "grant_access":
        principal = _value(p, "principal")
        scope = "type=cluster"
        if p.get("namespaces"):
            scope = f"type=namespace,namespaces={_value(p, 'namespaces')}"
        steps = [] if principal in cloud["access"] else [base + ["create-access-entry", *named, "--principal-arn", principal]]
        return steps + [base + ["associate-access-policy", *named, "--principal-arn", principal,
                                "--policy-arn", G.POLICY_PREFIX + _value(p, "role"), "--access-scope", scope]]
    if op == "install_addon":
        return [base + ["create-addon", *named, "--addon-name", _value(p, "name")]]
    if op == "network":
        vpc = f"endpointPublicAccess={'false' if p.get('public_access') is False else 'true'}," \
              f"endpointPrivateAccess={'true' if p.get('private_access') else 'false'}"
        if p.get("public_cidrs"):
            vpc += f",publicAccessCidrs={_value(p, 'public_cidrs')}"
        return [base + ["update-cluster-config", "--name", cluster, "--resources-vpc-config", vpc]]
    raise _Bad(f"{op} is not simulated for EKS")


def _aks(cloud: dict, op: str, p: dict) -> list[list[str]]:
    current = cloud["cluster"] or {}
    cluster, group = current.get("name", ""), current.get("resourceGroup", "")
    if op == "create_cluster":
        line = ["az", "aks", "create", "--resource-group", _value(p, "resource_group"), "--name", _value(p, "name"),
                "--kubernetes-version", _value(p, "version"), "--node-count", _value(p, "count"), "--node-vm-size", _value(p, "size"),
                "--vnet-subnet-id", _value(p, "subnet", "aks-subnet"), "--network-plugin", _value(p, "plugin", "azure")]
        if p.get("private_cluster"):
            line.append("--enable-private-cluster")
        if p.get("authorized_cidrs"):
            line += ["--api-server-authorized-ip-ranges", _value(p, "authorized_cidrs")]
        return [line]
    pool = ["az", "aks", "nodepool"]
    named = ["--resource-group", group, "--cluster-name", cluster]
    if op == "create_pool":
        line = pool + ["add", *named, "--name", _value(p, "name"), "--node-count", _value(p, "count"), "--node-vm-size", _value(p, "size")]
        if p.get("labels"):
            line += ["--labels", _value(p, "labels")]
        if p.get("taints"):
            line += ["--node-taints", _value(p, "taints")]
        return [line]
    if op == "scale_pool":
        return [pool + ["scale", *named, "--name", _value(p, "name"), "--node-count", _value(p, "count")]]
    if op == "autoscale_pool":
        line = pool + ["update", *named, "--name", _value(p, "name")]
        if p.get("enabled"):
            return [line + ["--enable-cluster-autoscaler", "--min-count", _value(p, "min"), "--max-count", _value(p, "max")]]
        return [line + ["--disable-cluster-autoscaler"]]
    if op == "upgrade_pool":
        return [pool + ["upgrade", *named, "--name", _value(p, "name"), "--kubernetes-version", _value(p, "version")]]
    whole = ["--resource-group", group, "--name", cluster]
    if op == "upgrade_control":
        return [["az", "aks", "upgrade", *whole, "--kubernetes-version", _value(p, "version"), "--control-plane-only", "--yes"]]
    if op == "get_upgrades":
        return [["az", "aks", "get-upgrades", *whole]]
    if op == "grant_access":
        scope = f"/subscriptions/lab/resourceGroups/{group}/providers/Microsoft.ContainerService/managedClusters/{cluster}"
        return [["az", "role", "assignment", "create", "--assignee", _value(p, "principal"), "--role", _value(p, "role"), "--scope", scope]]
    if op == "network":
        ranges = _value(p, "authorized_cidrs", "")
        return [["az", "aks", "update", *whole, "--api-server-authorized-ip-ranges", ranges]]
    raise _Bad(f"{op} is not simulated for AKS")


def _gke(cloud: dict, op: str, p: dict) -> list[list[str]]:
    current = cloud["cluster"] or {}
    cluster, zone = current.get("name", ""), current.get("region", "")
    base = ["gcloud", "container", "clusters"]
    if op == "create_cluster":
        line = base + ["create", _value(p, "name"), "--zone", _value(p, "zone", "us-central1-a"), "--cluster-version", _value(p, "version"),
                       "--num-nodes", _value(p, "count"), "--machine-type", _value(p, "size"),
                       "--network", _value(p, "network", "default"), "--subnetwork", _value(p, "subnetwork", "default")]
        if p.get("private_nodes"):
            line.append("--enable-private-nodes")
        if p.get("private_endpoint"):
            line.append("--enable-private-endpoint")
        if p.get("authorized_cidrs"):
            line += ["--enable-master-authorized-networks", "--master-authorized-networks", _value(p, "authorized_cidrs")]
        return [line]
    if op == "create_pool":
        line = ["gcloud", "container", "node-pools", "create", _value(p, "name"), "--cluster", cluster, "--zone", zone,
                "--num-nodes", _value(p, "count"), "--machine-type", _value(p, "size")]
        if p.get("labels"):
            line += ["--node-labels", _value(p, "labels")]
        return [line]
    if op == "scale_pool":
        return [base + ["resize", cluster, "--node-pool", _value(p, "name"), "--num-nodes", _value(p, "count"), "--zone", zone]]
    if op == "autoscale_pool":
        line = base + ["update", cluster, "--node-pool", _value(p, "name"), "--zone", zone]
        if p.get("enabled"):
            return [line + ["--enable-autoscaling", "--min-nodes", _value(p, "min"), "--max-nodes", _value(p, "max")]]
        return [line + ["--no-enable-autoscaling"]]
    if op == "upgrade_control":
        return [base + ["upgrade", cluster, "--master", "--cluster-version", _value(p, "version"), "--zone", zone, "--quiet"]]
    if op == "upgrade_pool":
        return [base + ["upgrade", cluster, "--node-pool", _value(p, "name"), "--cluster-version", _value(p, "version"),
                        "--zone", zone, "--quiet"]]
    if op == "grant_access":
        member = _value(p, "principal")
        return [["gcloud", "projects", "add-iam-policy-binding", "demo-project",
                 "--member", member if ":" in member else f"user:{member}", "--role", _value(p, "role")]]
    if op == "network":
        line = base + ["update", cluster, "--zone", zone]
        if not p.get("authorized_cidrs"):
            return [line + ["--no-enable-master-authorized-networks"]]
        return [line + ["--enable-master-authorized-networks", "--master-authorized-networks", _value(p, "authorized_cidrs")]]
    raise _Bad(f"{op} is not simulated for GKE")


BUILDERS = {"eks": _eks, "aks": _aks, "gke": _gke}


def action(session_id: str, provider: str, payload: dict) -> dict:
    entry = _entry(session_id, provider)
    if entry is None:
        return {"ok": False, "error": f"This lab has no {G.PROVIDERS[provider]} account"}
    cloud = entry["state"]["cloud"]
    op = str(payload.get("op") or "")
    if op != "create_cluster" and not cloud["cluster"]:
        return {"ok": False, "error": "Create the cluster first"}
    try:
        steps = BUILDERS[provider](cloud, op, payload.get("params") or {})
    except _Bad as exc:
        return {"ok": False, "error": str(exc)}
    outputs, lines = [], []
    for tokens in steps:
        lines.append(shlex.join(tokens))
        res = _run(session_id, entry["state"], lines[-1])
        outputs.append(res["output"])
        if res["exit_code"] != 0:
            return {"ok": False, "error": res["output"], "commands": lines}
    return {"ok": True, "message": "Done", "output": "\n".join(filter(None, outputs)), "commands": lines}
