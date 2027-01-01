"""Many fake nodes, as KWOK (https://github.com/kubernetes-sigs/kwok) provides them: Node objects that are Ready and
pods on them that are Running, with no machine behind either. The cluster behaves as if the KWOK controller were
installed. There is no container on such a node, so logs, exec and ssh are refused.

`kwokctl scale node [NAME] --replicas N` and `kubectl apply` of a Node annotated `kwok.x-k8s.io/node: fake` create
them. The number is capped (MAX_NODES): the whole cluster lives in one saved session.
"""
from __future__ import annotations

from . import k8s_model as M

ANNOTATION = "kwok.x-k8s.io/node"
MAX_NODES = 200
USAGE = "usage: kwokctl scale node [NAME] --replicas N"
NO_CONTAINER = "error: this pod runs on a KWOK fake node: there is no container to read logs from or execute in"


def is_fake(node: dict | None) -> bool:
    return bool(node) and (node.get("metadata", {}).get("annotations") or {}).get(ANNOTATION) == "fake"


def on_fake_node(state: dict, pod: dict) -> bool:
    return is_fake(M.get(state, "Node", "", (pod.get("spec") or {}).get("nodeName") or ""))


def fake_nodes(state: dict) -> list[dict]:
    return [n for n in M.listing(state, "Node") if is_fake(n)]


def add(state: dict, name: str, labels: dict | None = None, taints: list | None = None, capacity: dict | None = None) -> dict:
    from . import k8s_world
    taken = {int(n.get("_cidr", 0)) for n in M.listing(state, "Node")}
    idx = next(i for i in range(1, len(taken) + 2) if i not in taken)
    node = k8s_world.add_node(state, name, "32", "256Gi", labels={"type": "kwok", "kubernetes.io/role": "agent", **(labels or {})},
                              taints=taints, idx=idx)
    given = {k: str(v) for k, v in (capacity or {}).items()}
    for part in ("capacity", "allocatable"):
        node["status"][part] = {"cpu": "32", "memory": "256Gi", "pods": "110", **given}
    node["metadata"]["annotations"][ANNOTATION] = "fake"
    node["metadata"]["_t"] = int(state.get("clock", 0))
    from . import k8s_api
    node["metadata"]["creationTimestamp"] = k8s_api.iso(node["metadata"]["_t"])
    node["_host"] = {"units": {}, "kwok": True}
    return node


def command(state: dict, args: list[str]) -> tuple[str, int]:
    if args[:2] != ["scale", "node"]:
        return f"error: only `kwokctl scale node` is modelled in this simulator\n{USAGE}", 1
    names, replicas, rest = [], None, args[2:]
    while rest:
        word = rest.pop(0)
        if word == "--replicas" or word.startswith("--replicas="):
            value = word.partition("=")[2] or (rest.pop(0) if rest else "")
            if not value.isdigit():
                return f'error: invalid argument "{value}" for "--replicas" flag', 1
            replicas = int(value)
        elif word.startswith("-"):
            return f"error: unknown flag: {word}\n{USAGE}", 1
        else:
            names.append(word)
    if replicas is None or len(names) > 1:
        return USAGE, 1
    prefix = names[0] if names else "node"
    mine = [n for n in fake_nodes(state) if M.name_of(n).rsplit("-", 1)[0] == prefix]
    others = len(fake_nodes(state)) - len(mine)
    if others + replicas > MAX_NODES:
        return f"error: this simulator holds at most {MAX_NODES} fake nodes", 1
    wanted = [f"{prefix}-{i:06d}" for i in range(replicas)]
    have = {M.name_of(n) for n in mine}
    clash = next((w for w in wanted if w not in have and M.get(state, "Node", "", w) is not None), None)
    if clash:
        return f'error: nodes "{clash}" already exists and is not a fake node', 1
    created = [w for w in wanted if w not in have]
    for name in created:
        add(state, name)
    removed = sorted(have - set(wanted))
    for name in removed:
        del M.objs(state, "Node")[M.key("Node", "", name)]
    for key, pod in list(M.objs(state, "Pod").items()):
        if pod["spec"].get("nodeName") in removed:
            del M.objs(state, "Pod")[key]
    return f"{len(created)} node(s) created, {len(removed)} deleted; {replicas} {prefix} node(s) now", 0
