"""The GPU server of a GPU lab is a node of the company cluster.

Its own model (``gpu_engine``) stays the one record of the node: what its shell prints and what its lab grades. Here that
record is laid on the company cluster as one more node with its pods, so the Kubernetes console lists the machine the
terminal and the data center floor show, and commands about that node or its pods are run by the node itself, whichever
side they are typed on. The company's AI workloads run on it (``gpu_stack.company_pods``) on the cards the node's own work leaves free, so both
sides list the same pods; the rest of the company's workloads are not placed on it (``k8s_ctl``).
Nothing here does anything in an environment without a GPU lab, or on a graded Kubernetes lab's cluster.
"""
from __future__ import annotations

import re
import shlex

from . import k8s_company

_POD_VERBS = ("describe", "logs", "delete", "get", "label", "annotate")
_NODE_VERBS = ("describe", "get", "label", "taint", "annotate")
_NODE_KINDS = ("node", "nodes", "no")
_POD_KINDS = ("pod", "pods", "po")


def _node(session_id) -> dict | None:
    """The GPU server's model when it is a Kubernetes node, else None."""
    from . import gpu_engine

    entry = gpu_engine._load(str(session_id))  # noqa: SLF001
    S = entry["state"] if entry else None
    if not S or S["host"]["name"] not in (S.get("k8s") or {}).get("nodes", {}):
        return None
    return S


def host_of(session_id) -> str:
    S = _node(session_id)
    return S["host"]["name"] if S else ""


# ── the company cluster shows the node ───────────────────────────────────

def mirror(session_id, state: dict) -> bool:
    """Put the GPU server and its pods, as they are now, into the company cluster. True when the cluster holds it."""
    if not state.get("company") or "objs" not in state:
        return False
    S = _node(session_id)
    if S is None:
        return False
    from . import gpu_stack as stack
    from . import k8s_api as A
    from . import k8s_ctl, k8s_world
    from . import k8s_model as M

    host, row = S["host"]["name"], S["k8s"]["nodes"][S["host"]["name"]]
    node = M.get(state, "Node", "", host)
    if node is None:
        node = k8s_world.add_node(state, host, "128", "2064Gi", idx=7)
        node["_base_labels"] = dict(node["metadata"]["labels"])
        node["status"]["addresses"][0]["address"] = S["host"]["ip"]
    node["metadata"]["labels"] = {**node.get("_base_labels", {}), **row["labels"]}
    if row["unschedulable"]:
        node["spec"]["unschedulable"] = True
    else:
        node["spec"].pop("unschedulable", None)
    node["spec"]["taints"] = [_taint(t) for t in row.get("taints") or []]
    kubelet = (S["services"].get("kubelet") or {}).get("active", "active") == "active"
    off = bool(S.get("powered_off"))
    node["_host"] = {"gpu_lab": True, "powered_off": off,
                     "units": {"kubelet": {"active": kubelet and not off}, "containerd": {"active": not off}}}
    status = node["status"]
    for field, everything in (("capacity", True), ("allocatable", False)):
        kept = {k: v for k, v in status[field].items() if not k.startswith("nvidia.com/")}
        status[field] = {**kept, **{k: str(v) for k, v in stack.alloc_resources(S, capacity=everything).items()}}
    health = stack.gpu_health(S)
    conditions = status.setdefault("conditions", [])
    have = next((c for c in conditions if c.get("type") == "GpuHealthy"), None)
    if health or have:
        if have is None:
            have = {"type": "GpuHealthy"}
            conditions.append(have)
        have.update(status="False" if health else "True", reason="HardwareFault" if health else "HardwareHealthy",
                    message=health)
    _mirror_pods(state, S, host, off)
    k8s_ctl.reconcile(state)
    k8s_world.project(state)
    A.tick(state, 0)
    return True


def _taint(text) -> dict:
    if isinstance(text, dict):
        return dict(text)
    pair, _, effect = str(text).rpartition(":")
    key, _, value = (pair or effect).partition("=")
    return {"key": key, "value": value, "effect": effect if pair else "NoSchedule"}


def _mirror_pods(state: dict, S: dict, host: str, off: bool) -> None:
    from . import gpu_stack as stack
    from . import k8s_api as A
    from . import k8s_model as M
    from . import k8s_world

    pods = M.objs(state, "Pod")
    old = {key: pods.pop(key) for key in [k for k, p in pods.items() if p.get("_mirror")]}
    for p in [*S["k8s"]["pods"], *stack.company_pods(S)]:
        ns, name = p["ns"], p["name"]
        k8s_world.ensure_namespace(state, ns)
        key = M.key("Pod", ns, name)
        containers = []
        for c in p["containers"]:
            want = {**({"nvidia.com/gpu": str(c["gpu"])} if c.get("gpu") else {}),
                    **{k: str(v) for k, v in (c.get("mig") or {}).items()}}
            containers.append({"name": c["name"], "image": c.get("image") or "unknown",
                               **({"resources": {"limits": want, "requests": dict(want)}} if want else {})})
        pod = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": ns, "labels": {}},
               "spec": {"containers": containers}, "_mirror": True, "_evicted": True}
        if key in old:
            pod["metadata"] = old[key]["metadata"]
            pod["metadata"].pop("deletionTimestamp", None)
            pod["metadata"].pop("_stuck", None)
        else:
            A._new_meta(state, pod)  # noqa: SLF001
        A.pod_spec_defaults(pod["spec"])
        if p.get("node"):
            pod["spec"]["nodeName"] = host
        crashing = bool(p.get("gpu_lost")) or p["phase"] == "CrashLoopBackOff"
        phase = "Running" if crashing else p["phase"]
        ready = bool(p.get("ready")) and not crashing and not off
        if crashing:
            current = {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off restarting failed container"}}
        elif phase == "Running":
            current = {"running": {}}
        elif phase in ("Succeeded", "Failed"):
            current = {"terminated": {"reason": "Completed" if phase == "Succeeded" else "Error",
                                      "exitCode": 0 if phase == "Succeeded" else 1}}
        else:
            current = {"waiting": {"reason": p.get("reason") or "ContainerCreating"}}
        pod["status"] = {"phase": phase, "conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
                         "containerStatuses": [] if not p.get("node") else [
                             {"name": c["name"], "image": c["image"], "ready": ready, "started": ready,
                              "restartCount": stack.restarts(S, p), "state": current, "lastState": {}}
                             for c in containers]}
        pods[key] = pod


# ── commands about the node, from the cluster's side ─────────────────────

def _words(line: str) -> list[str]:
    try:
        words = shlex.split(line.split("\n", 1)[0])
    except ValueError:
        return []
    for i, word in enumerate(words):
        if word in ("|", "&&", "||", ";", ">", ">>"):
            return words[:i]
    return words


def _parse(words: list[str]) -> tuple[str, list[str]]:
    """(verb, positional arguments with ``kind/name`` split) of a kubectl line."""
    args, skip = [], False
    for word in words[1:]:
        if skip:
            skip = False
        elif word in ("-n", "--namespace", "-o", "--output", "--tail", "-c", "--container", "--context", "--timeout"):
            skip = True
        elif not word.startswith("-"):
            args += word.split("/", 1) if "/" in word else [word]
    return (args[0] if args else ""), args[1:]


def for_node(session_id, state: dict, line: str) -> tuple[str, int] | None:
    """(output, exit code) from the GPU server for a cluster command about it or one of its pods, else None."""
    if not state.get("company"):
        return None
    S = _node(session_id)
    if S is None:
        return None
    host = S["host"]["name"]
    words = _words(line)
    if not words:
        return None
    if words[0] == "ssh" and len(words) > 2 and words[1].split("@")[-1] == host:
        inner = line.split(words[1], 1)[1].strip()
        if len(inner) > 1 and inner[0] == inner[-1] and inner[0] in "'\"":
            inner = inner[1:-1]
        return _run(session_id, inner)
    if words[0] not in ("kubectl", "oc", "k"):
        return None
    verb, rest = _parse(words)
    from . import gpu_stack

    names = {p["name"] for p in [*S["k8s"]["pods"], *gpu_stack.company_pods(S)]}
    others = {n for n in k8s_company.NODES if n in rest}
    about_node = not others and (
        (verb in ("cordon", "uncordon", "drain") and host in rest)
        or (verb in _NODE_VERBS and rest[:1] and rest[0] in _NODE_KINDS and host in rest[1:]))
    about_pod = (verb == "logs" and bool(names & set(rest))) or (
        verb in _POD_VERBS and rest[:1] and rest[0] in _POD_KINDS and bool(names & set(rest[1:])))
    if not (about_node or about_pod):
        return None
    return _run(session_id, re.sub(r"^\s*(oc|k)\b", "kubectl", line))


def _run(session_id, line: str) -> tuple[str, int]:
    from . import gpu_engine

    res = gpu_engine.apply_action(str(session_id), "cli", {"line": line, "from_cluster": True})
    if not res.get("ok"):
        return str(res.get("error", "")), 1
    return str(res.get("output", "")), int(res.get("exit", 0) or 0)


# ── commands about the cluster, from the node's shell ────────────────────

def for_cluster(session_id, slug: str, S: dict, line: str, local) -> dict | None:
    """{"out", "exit"} for a command typed on the GPU server that is about the rest of the company cluster, else None.
    ``local`` runs a line on the server itself."""
    host = S["host"]["name"]
    if host not in (S.get("k8s") or {}).get("nodes", {}):
        return None
    words = _words(line)
    if words[:1] != ["kubectl"] or words != _words_all(line):
        return None
    verb, rest = _parse(words)
    named = [n for n in k8s_company.NODES if n in rest]
    listing = verb == "get" and rest in (["nodes"], ["node"], ["no"]) and all(
        w in ("-o", "wide") or not w.startswith("-") for w in words[1:])
    if not listing and not (named and (verb in ("cordon", "uncordon", "drain") or (
            verb in _NODE_VERBS and rest[:1] and rest[0] in _NODE_KINDS))):
        return None
    from . import k8s_engine

    if listing:
        own = local(line)
        if own["exit"]:
            return own
        res = k8s_engine.run_command(str(session_id), line, slug)
        return {"out": _merge(res["output"], own["out"], host), "exit": res["exit_code"]}
    res = k8s_engine.run_command(str(session_id), line, slug)
    return {"out": res["output"].rstrip("\n"), "exit": res["exit_code"]}


def _words_all(line: str) -> list[str]:
    try:
        return shlex.split(line)
    except ValueError:
        return []


def _merge(company: str, own: str, host: str) -> str:
    """One node table: the company's rows, with the row of this server as the server itself prints it."""
    theirs = [re.split(r"\s{2,}", row.strip()) for row in company.strip().splitlines()]
    mine = [re.split(r"\s{2,}", row.strip()) for row in own.strip().splitlines()]
    head = theirs[0]
    row = dict(zip(mine[0], mine[1]))
    rows = [head]
    for cells in theirs[1:]:
        rows.append([row.get(h, c) for h, c in zip(head, cells)] if cells[0] == host else cells)
    width = [max(len(r[i]) for r in rows if i < len(r)) for i in range(len(head))]
    return "\n".join("   ".join(c.ljust(width[i]) for i, c in enumerate(r)).rstrip() for r in rows)
