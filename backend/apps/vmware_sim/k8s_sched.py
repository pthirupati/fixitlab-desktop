"""Scheduling behaviour beyond the basic filters: PriorityClass and preemption, scheduling gates, NoExecute taint
eviction, hostPort conflicts and soft (preferred) placement.

Written from the Kubernetes documentation and the plugin list that kube-scheduler-simulator visualises; no third-party
code is used (docs/SIMULATION-REFERENCES.md). Simplifications: preemption victims go at once (no graceful period or
nominatedNodeName), it only resolves resource shortages (not affinity or spread), and soft preferences use fixed
weights rather than the real plugin score normalisation.
"""
from __future__ import annotations

from typing import Callable

from . import k8s_model as M

SYSTEM_CLASSES = {"system-cluster-critical": 2000000000, "system-node-critical": 2000001000}
HIGHEST_USER_PRIORITY = 1000000000


# --------------------------------------------------------------------------- priority classes

def builtin_classes(state: dict) -> None:
    """The two classes every cluster ships with. Fixed uids: they must not shift the lab's object sequence."""
    for name, value in SYSTEM_CLASSES.items():
        M.objs(state, "PriorityClass").setdefault(M.key("PriorityClass", "", name), {
            "apiVersion": "scheduling.k8s.io/v1", "kind": "PriorityClass",
            "metadata": {"name": name, "uid": f"builtin-{name}", "_t": 0, "resourceVersion": "1", "generation": 1,
                         "creationTimestamp": "2026-10-20T08:00:00Z"},
            "value": value, "preemptionPolicy": "PreemptLowerPriority",
            "description": "Used for system critical pods that must not be moved from their current node."
            if name == "system-node-critical" else "Used for system critical pods that must run in the cluster.",
        })


def _class(state: dict, name: str) -> dict | None:
    found = M.get(state, "PriorityClass", "", name)
    if found is None and name in SYSTEM_CLASSES:
        return {"value": SYSTEM_CLASSES[name], "preemptionPolicy": "PreemptLowerPriority"}
    return found


def _default_class(state: dict) -> dict | None:
    defaults = [c for c in M.listing(state, "PriorityClass") if c.get("globalDefault")]
    return min(defaults, key=lambda c: int(c.get("value", 0))) if defaults else None


def admit_priority(state: dict, pod: dict) -> str | None:
    """The Priority admission plugin: resolve priorityClassName into spec.priority, or return the API error."""
    spec = pod.get("spec") or {}
    name = spec.get("priorityClassName")
    if name:
        cls = _class(state, name)
        if cls is None:
            return f'pods "{M.name_of(pod)}" is forbidden: no PriorityClass with name {name} was found'
    else:
        cls = _default_class(state)
        if cls is None:
            return None
        spec["priorityClassName"] = M.name_of(cls)
    spec["priority"] = int(cls.get("value", 0))
    spec["preemptionPolicy"] = cls.get("preemptionPolicy", "PreemptLowerPriority")
    return None


def priority_of(state: dict, pod: dict) -> int:
    spec = pod.get("spec") or {}
    if "priority" in spec:
        return int(spec["priority"])
    cls = _class(state, spec.get("priorityClassName") or "")
    return int(cls.get("value", 0)) if cls else 0


# --------------------------------------------------------------------------- runtime classes

def admit_runtime(state: dict, pod: dict) -> str | None:
    """The RuntimeClass admission plugin: overhead, node selector and tolerations come from the class."""
    spec = pod.get("spec") or {}
    name = spec.get("runtimeClassName")
    head = f'pods "{M.name_of(pod)}" is forbidden: '
    cls = M.get(state, "RuntimeClass", "", name) if name else None
    if name and cls is None:
        return head + f'pod rejected: RuntimeClass "{name}" not found'
    fixed = ((cls or {}).get("overhead") or {}).get("podFixed")
    if spec.get("overhead") and spec["overhead"] != fixed:
        return head + ("pod rejected: Pod's Overhead doesn't match RuntimeClass's defined Overhead" if fixed
                       else "pod rejected: Pod Overhead set without corresponding RuntimeClass defined Overhead")
    if cls is None:
        return None
    if fixed:
        spec["overhead"] = dict(fixed)
    wanted = cls.get("scheduling") or {}
    selector = dict(spec.get("nodeSelector") or {})
    for key, value in (wanted.get("nodeSelector") or {}).items():
        if selector.setdefault(key, value) != value:
            return head + f"conflict: runtimeClass.scheduling.nodeSelector[{key}] = {value}; pod.spec.nodeSelector[{key}] = {selector[key]}"
    if selector:
        spec["nodeSelector"] = selector
    extra = [t for t in wanted.get("tolerations") or [] if t not in (spec.get("tolerations") or [])]
    if extra:
        spec["tolerations"] = list(spec.get("tolerations") or []) + extra
    return None


def sandbox_error(state: dict, pod: dict, node: dict) -> str | None:
    """Why the kubelet cannot create this pod's sandbox: its runtime handler is not configured on the node."""
    name = (pod.get("spec") or {}).get("runtimeClassName")
    cls = M.get(state, "RuntimeClass", "", name) if name else None
    if cls is None or cls.get("handler") in ("runc", *((node.get("_host") or {}).get("handlers") or [])):
        return None
    return (f"Failed to create pod sandbox: rpc error: code = Unknown desc = failed to get sandbox runtime: "
            f'no runtime for "{cls.get("handler")}" is configured')


# --------------------------------------------------------------------------- preemption

def _violates_budget(state: dict, pod: dict) -> bool:
    return any(M.sel_match(b["spec"].get("selector"), M.labels_of(pod))
               and int((b.get("status") or {}).get("disruptionsAllowed", 0)) < 1
               for b in M.listing(state, "PodDisruptionBudget", M.ns_of(pod)))


def preempt(state: dict, pod: dict, candidates: list[dict], short_of: Callable[[dict], list]) -> dict | None:
    """Evict lower-priority pods so `pod` fits on one of `candidates`. Returns that node, or None.

    As the scheduler does: remove every lower-priority pod from a node, check the pod now fits, then give back as many
    as still allow it (highest priority first). Prefer the node with the fewest budget violations, then the lowest
    victim priority, then the fewest victims.
    """
    mine = priority_of(state, pod)
    if pod["spec"].get("preemptionPolicy") == "Never":
        return None
    from . import k8s_ctl as C
    pods = M.objs(state, "Pod")
    best = None
    for node in candidates:
        lower = [(k, q) for k, q in pods.items()
                 if q["spec"].get("nodeName") == M.name_of(node) and priority_of(state, q) < mine
                 and not q["metadata"].get("_static") and not C.is_terminating(q)
                 and (q.get("status") or {}).get("phase") not in ("Succeeded", "Failed")]
        if not lower:
            continue
        for k, _ in lower:
            del pods[k]
        victims = []
        if not short_of(node):
            for k, q in sorted(lower, key=lambda x: (-priority_of(state, x[1]), x[1]["metadata"].get("_t", 0), x[0])):
                pods[k] = q
                if short_of(node):
                    del pods[k]
                    victims.append((k, q))
        for k, q in lower:
            pods[k] = q
        if not victims:
            continue
        rank = (sum(_violates_budget(state, q) for _, q in victims), max(priority_of(state, q) for _, q in victims),
                sum(priority_of(state, q) for _, q in victims), len(victims), M.name_of(node))
        if best is None or rank < best[0]:
            best = (rank, node, victims)
    if best is None:
        return None
    _, node, victims = best
    from . import k8s_api as A
    for k, q in victims:
        A.record_event(state, q, "Normal", "Preempted",
                       f"Preempted by pod {pod['metadata'].get('uid', M.name_of(pod))} on node {M.name_of(node)}",
                       source="default-scheduler")
        del pods[k]
    return node


# --------------------------------------------------------------------------- NoExecute taints

def evict_noexecute(state: dict) -> None:
    """The taint eviction controller for taints a person added. The node.kubernetes.io/* ones are handled with node
    health in k8s_ctl._nodes."""
    from . import k8s_api as A
    from . import k8s_ctl as C
    nodes = {M.name_of(n): n for n in M.listing(state, "Node")}
    now = int(state.get("clock", 0))
    for key, pod in list(M.objs(state, "Pod").items()):
        node = nodes.get((pod.get("spec") or {}).get("nodeName") or "")
        if node is None or pod["metadata"].get("_static") or pod["metadata"].get("deletionTimestamp"):
            continue
        taints = [t for t in node["spec"].get("taints") or []
                  if t.get("effect") == "NoExecute" and not str(t.get("key", "")).startswith("node.kubernetes.io/")]
        wait = None
        for taint in taints:
            matching = [t for t in pod["spec"].get("tolerations") or [] if C.tolerates([t], taint)]
            limits = [max(0, int(t["tolerationSeconds"])) for t in matching if t.get("tolerationSeconds") is not None]
            seconds = 0 if not matching else (min(limits) if limits else None)
            if seconds is not None:
                wait = seconds if wait is None else min(wait, seconds)
        if wait is None:
            pod["metadata"].pop("_noexec", None)
            continue
        if now - pod["metadata"].setdefault("_noexec", now) >= wait:
            A.record_event(state, pod, "Normal", "TaintManagerEviction",
                           f"Marking for deletion Pod {M.ns_of(pod)}/{M.name_of(pod)}", source="taint-eviction-controller")
            del M.objs(state, "Pod")[key]


def eviction_pending(state: dict) -> bool:
    return any("_noexec" in p["metadata"] for p in M.objs(state, "Pod").values())


# --------------------------------------------------------------------------- filters and scores

def _host_ports(pod: dict) -> set[tuple[int, str]]:
    spec = pod.get("spec") or {}
    out = set()
    for c in spec.get("containers") or []:
        for p in c.get("ports") or []:
            port = p.get("hostPort") or (p.get("containerPort") if spec.get("hostNetwork") else None)
            if port:
                out.add((int(port), p.get("protocol", "TCP")))
    return out


def port_conflict(state: dict, pod: dict, node: dict) -> str | None:
    want = _host_ports(pod)
    if not want:
        return None
    for q in M.objs(state, "Pod").values():
        if (q is not pod and q["spec"].get("nodeName") == M.name_of(node)
                and (q.get("status") or {}).get("phase") not in ("Succeeded", "Failed") and want & _host_ports(q)):
            return "node(s) didn't have free ports for the requested pod ports"
    return None


def _term_matches(labels: dict, term: dict) -> bool:
    for ex in term.get("matchExpressions") or []:
        key, op, values = ex.get("key"), ex.get("operator"), ex.get("values") or []
        have = labels.get(key)
        if op == "In" and have not in values:
            return False
        if op == "NotIn" and have in values:
            return False
        if op == "Exists" and key not in labels:
            return False
        if op == "DoesNotExist" and key in labels:
            return False
        if op in ("Gt", "Lt"):
            try:
                if not (int(have) > int(values[0]) if op == "Gt" else int(have) < int(values[0])):
                    return False
            except (TypeError, ValueError, IndexError):
                return False
    return bool(term.get("matchExpressions"))


def preference_penalty(state: dict, pod: dict, node: dict) -> float:
    """Added to the node's score, lower is better: preferred node affinity, PreferNoSchedule, ScheduleAnyway spread."""
    return sum(preference_parts(state, pod, node).values())


def preference_parts(state: dict, pod: dict, node: dict) -> dict[str, float]:
    from . import k8s_ctl as C
    spec = pod.get("spec") or {}
    labels = M.labels_of(node)
    affinity = taints = spread = 0.0
    for wanted in (((spec.get("affinity") or {}).get("nodeAffinity") or {})
                   .get("preferredDuringSchedulingIgnoredDuringExecution")) or []:
        if _term_matches(labels, wanted.get("preference") or {}):
            affinity -= float(wanted.get("weight", 1)) / 25.0
    for taint in node["spec"].get("taints") or []:
        if taint.get("effect") == "PreferNoSchedule" and not C.tolerates(spec.get("tolerations") or [], taint):
            taints += 3.0
    for tsc in spec.get("topologySpreadConstraints") or []:
        if tsc.get("whenUnsatisfiable") != "ScheduleAnyway":
            continue
        key = tsc.get("topologyKey", "topology.kubernetes.io/zone")
        if key not in labels:
            spread += 3.0
            continue
        domain = {M.name_of(n) for n in M.listing(state, "Node") if M.labels_of(n).get(key) == labels[key]}
        spread += sum(1.0 for q in M.listing(state, "Pod", M.ns_of(pod))
                     if q is not pod and q["spec"].get("nodeName") in domain and not C.is_terminating(q)
                     and M.sel_match(tsc.get("labelSelector") or {}, M.labels_of(q)))
    return {"NodeAffinity": affinity, "TaintToleration": taints, "PodTopologySpread": spread}


# --------------------------------------------------------------------------- scheduling gates

def gated(pod: dict) -> bool:
    """A pod with scheduling gates is not looked at by the scheduler until every gate is removed."""
    if not (pod.get("spec") or {}).get("schedulingGates"):
        return False
    pod["status"] = {"phase": "Pending", "containerStatuses": [], "conditions": [
        {"type": "PodScheduled", "status": "False", "reason": "SchedulingGated",
         "message": "Scheduling is blocked due to non-empty scheduling gates"}]}
    return True
