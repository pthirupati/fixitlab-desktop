"""The per-node filter and score view of one scheduling decision, as kube-scheduler-simulator shows it.

This is not a kubectl command: a real cluster only reports the summary in the FailedScheduling event. The filters and
their messages are the ones `k8s_ctl._schedule` applies (it calls the same function), named after the kube-scheduler
plugin that owns them. The points are this model's own weights, not the real plugins' normalised scores; their total
orders the nodes exactly as the model chooses them (highest wins, then by node name).
"""
from __future__ import annotations

from . import k8s_ctl as C
from . import k8s_ctl_ext as X
from . import k8s_describe as D
from . import k8s_hami
from . import k8s_model as M
from . import k8s_sched as S

# The order the model runs them in; a node's run stops at the first that refuses it.
FILTERS = ("NodeUnschedulable", "TaintToleration", "NodeAffinity", "NodePorts", "InterPodAffinity", "PodTopologySpread",
           "NodeResourcesFit")
PARTS = ("NodeResourcesFit", "NodeAffinity", "TaintToleration", "PodTopologySpread", "InterPodAffinity")
_ORDER = {"NodeUnschedulable": 0, "TaintToleration": 1, "NodeAffinity": 2, "NodePorts": 3, "InterPodAffinity": 4,
          "PodTopologySpread": 4, "NodeResourcesFit": 5}


def _points(state: dict, pod: dict, node: dict) -> dict[str, float]:
    soft = S.preference_parts(state, pod, node)
    between = X.placement_score(state, pod, node) - sum(soft.values())
    penalty = {"NodeAffinity": soft["NodeAffinity"], "TaintToleration": soft["TaintToleration"],
               "PodTopologySpread": soft["PodTopologySpread"], "InterPodAffinity": between}
    points = {"NodeResourcesFit": 100 - 50 * C.usage_fraction(state, pod, node)}  # LeastAllocated
    points.update({name: -50 * value for name, value in penalty.items()})
    shared = k8s_hami.score(state, pod, node)
    if shared:
        points["HAMi"] = -50 * shared
    return {name: round(value, 2) + 0.0 for name, value in points.items()}


@M.scoped
def explain(state: dict, pod: dict) -> dict:
    """{pod, status, nodes: [{name, filters: {plugin: "passed" | message}, scores, total}], selected}."""
    out = {"pod": f"{M.ns_of(pod)}/{M.name_of(pod)}", "boundTo": pod["spec"].get("nodeName") or "",
           "plugins": list(FILTERS), "nodes": [], "selected": "", "preFilter": ""}
    if pod["spec"].get("schedulingGates"):
        out["preFilter"] = "SchedulingGates: Scheduling is blocked due to non-empty scheduling gates"
        return out
    blocked = C._pvc_state(state, pod)
    if blocked:
        out["preFilter"] = f"VolumeBinding: {blocked}"
        return out
    ranked = []
    for node in M.listing(state, "Node"):
        plugin, reasons, _ = C.filter_node(state, pod, node)
        row = {"name": M.name_of(node), "filters": {}, "scores": {}, "total": None}
        for name in FILTERS:
            if not plugin or _ORDER[name] < _ORDER[plugin]:
                row["filters"][name] = "passed"
            elif name == plugin:
                row["filters"][name] = ", ".join(reasons)
        if not plugin:
            row["scores"] = _points(state, pod, node)
            row["total"] = round(sum(row["scores"].values()), 2)
            ranked.append((C.rank(state, pod, node), M.name_of(node)))
        out["nodes"].append(row)
    if ranked:
        out["selected"] = min(ranked)[1]
    return out


def render(view: dict) -> str:
    lines = [f"Pod: {view['pod']}" + (f" (currently on {view['boundTo']})" if view["boundTo"] else ""),
             "[simulator view of the scheduler's decision if it ran now; not a kubectl command]", ""]
    if view["preFilter"]:
        return "\n".join(lines + [f"Refused before any node was looked at: {view['preFilter']}"])
    rows = []
    for node in view["nodes"]:
        refused = next(((p, m) for p, m in node["filters"].items() if m != "passed"), None)
        rows.append([node["name"], refused[0] if refused else "-", refused[1] if refused else "passed all filters"])
    lines += ["FILTER", D.table(["NODE", "PLUGIN", "RESULT"], rows), ""]
    feasible = [n for n in view["nodes"] if n["total"] is not None]
    if feasible:
        parts = list(PARTS) + (["HAMi"] if any("HAMi" in n["scores"] for n in feasible) else [])
        lines += ["SCORE (model weights, highest total wins)",
                  D.table(["NODE", *parts, "TOTAL"], [[n["name"], *[n["scores"].get(p, 0.0) for p in parts], n["total"]] for n in feasible]),
                  "", f"Selected node: {view['selected']}"]
    else:
        lines.append("No node is feasible.")
    return "\n".join(lines)


def command(state: dict, args: list[str]) -> tuple[str, int]:
    """`scheduler-explain <pod> [-n NAMESPACE]`."""
    usage = "usage: scheduler-explain <pod> [-n <namespace>]"
    ns, names, rest = (state.get("context") or {}).get("namespace", "default"), [], list(args)
    while rest:
        word = rest.pop(0)
        if word in ("-n", "--namespace") and rest:
            ns = rest.pop(0)
        elif word.startswith("-"):
            return f"error: unknown flag: {word}\n{usage}", 1
        else:
            names.append(word.split("/", 1)[-1])
    if len(names) != 1:
        return usage, 1
    pod = M.get(state, "Pod", ns, names[0])
    if pod is None:
        return f'error: pod "{names[0]}" not found in namespace "{ns}"', 1
    return render(explain(state, pod)), 0
