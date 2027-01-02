"""Controllers for the graded Kubernetes model: deployment / replica-set, scheduler, volume binder, kubelet, endpoints.

`reconcile(state)` runs every controller to a fixed point, so a lab is always in the steady state a real cluster would
settle into: a rollout that cannot make progress stays stuck, a pod that cannot start keeps its failure reason. Nothing
here is wall-clock driven, so the same actions always give the same cluster.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from . import k8s_api as A
from . import k8s_admission
from . import k8s_gateway
from . import k8s_model as M
from . import k8s_net as N

OWNER_API = {"ReplicaSet": "apps/v1", "Deployment": "apps/v1", "DaemonSet": "apps/v1"}


# --------------------------------------------------------------------------- helpers

def owner_ref(o: dict) -> dict | None:
    for r in o["metadata"].get("ownerReferences") or []:
        if r.get("controller"):
            return r
    return None


def _is_owned(o: dict, owner: dict) -> bool:
    r = owner_ref(o)
    return bool(r and r.get("uid") == owner["metadata"].get("uid"))


def tolerates(tolerations: list, taint: dict) -> bool:
    for t in tolerations or []:
        if t.get("effect") and t["effect"] != taint.get("effect"):
            continue
        op = t.get("operator", "Equal")
        if not t.get("key"):
            if op == "Exists":
                return True
            continue
        if t["key"] != taint.get("key"):
            continue
        if op == "Exists":
            return True
        if t.get("value", "") == taint.get("value", ""):
            return True
    return False


def pod_requests(pod: dict) -> tuple[int, int]:
    cpu = mem = 0
    for c in (pod["spec"].get("containers") or []):
        req = (c.get("resources") or {}).get("requests") or {}
        cpu += M.parse_cpu(req.get("cpu"))
        mem += M.parse_mem(req.get("memory"))
    overhead = pod["spec"].get("overhead") or {}  # set by the RuntimeClass admission plugin
    return cpu + M.parse_cpu(overhead.get("cpu")), mem + M.parse_mem(overhead.get("memory"))


def pod_limits(pod: dict) -> tuple[int, int]:
    cpu = mem = 0
    for c in (pod["spec"].get("containers") or []):
        lim = (c.get("resources") or {}).get("limits") or {}
        req = (c.get("resources") or {}).get("requests") or {}
        cpu += M.parse_cpu(lim.get("cpu")) or 0
        mem += M.parse_mem(lim.get("memory")) or 0
    return cpu, mem


def is_terminating(pod: dict) -> bool:
    return bool(pod["metadata"].get("deletionTimestamp"))


def pod_ready(pod: dict) -> bool:
    if is_terminating(pod):
        return False
    for c in (pod.get("status") or {}).get("conditions") or []:
        if c.get("type") == "Ready":
            return c.get("status") == "True"
    return False


def _canon_template(tpl: dict) -> dict:
    t = copy.deepcopy(tpl)
    (t.get("metadata") or {}).get("labels", {}).pop("pod-template-hash", None)
    return t


def _int_or_percent(v: Any, total: int, round_up: bool) -> int:
    if isinstance(v, str) and v.endswith("%"):
        f = total * float(v[:-1]) / 100.0
        return int(math.ceil(f) if round_up else math.floor(f))
    return int(v)


# --------------------------------------------------------------------------- GC and nodes

def _gc(state: dict) -> None:
    owners = {}
    for kind in ("Deployment", "ReplicaSet", "DaemonSet", "StatefulSet", "Job", "CronJob", *M.custom_definitions()):
        for o in M.objs(state, kind).values():
            owners[o["metadata"]["uid"]] = o
    for kind in ("ReplicaSet", "Job", "Pod"):
        for key, o in list(M.objs(state, kind).items()):
            r = owner_ref(o)
            if r and r.get("uid") not in owners:
                if A.held(o):
                    o["metadata"].setdefault("deletionTimestamp", A.iso(int(state.get("clock", 0))))
                else:
                    del M.objs(state, kind)[key]
    # a Service that was deleted takes its generated Endpoints with it
    svcs = {(M.ns_of(s), M.name_of(s)) for s in M.objs(state, "Service").values()}
    for key, ep in list(M.objs(state, "Endpoints").items()):
        if (M.ns_of(ep), M.name_of(ep)) not in svcs and (ep["metadata"].get("annotations") or {}).get("_generated"):
            del M.objs(state, "Endpoints")[key]
    # PVC protection: a deleting claim goes once no scheduled pod uses it
    for key, pvc in list(M.objs(state, "PersistentVolumeClaim").items()):
        if pvc["metadata"].get("deletionTimestamp") and not A.held(pvc) and not A._pvc_in_use(state, pvc):
            vol = (pvc["spec"] or {}).get("volumeName")
            del M.objs(state, "PersistentVolumeClaim")[key]
            pv = M.get(state, "PersistentVolume", "", vol) if vol else None
            if pv is not None:
                if pv["spec"].get("persistentVolumeReclaimPolicy") == "Retain":
                    pv["status"] = {"phase": "Released"}
                else:
                    del M.objs(state, "PersistentVolume")[M.key("PersistentVolume", "", vol)]


def host_unit(node: dict, unit: str) -> dict:
    return (node.get("_host") or {}).get("units", {}).get(unit) or {"active": True}


def _nodes(state: dict) -> None:
    from . import k8s_kubeadm
    no_network = k8s_kubeadm.network_problem(state)
    for node in M.objs(state, "Node").values():
        st = node.setdefault("status", {})
        kubelet = host_unit(node, "kubelet")
        runtime = host_unit(node, "containerd")
        taints = [t for t in (node["spec"].get("taints") or [])
                  if not str(t.get("key", "")).startswith("node.kubernetes.io/")]
        host = node.get("_host") or {}
        if host.get("kwok"):
            ready = ("True", "KubeletReady", "kubelet is posting ready status")
        elif (not kubelet.get("active", True) or host.get("hung") or host.get("powered_off")
              or host.get("link_down")):  # the machine itself is silent
            ready = ("Unknown", "NodeStatusUnknown", "Kubelet stopped posting node status.")
            taints += [{"key": "node.kubernetes.io/unreachable", "effect": "NoSchedule"},
                       {"key": "node.kubernetes.io/unreachable", "effect": "NoExecute"}]
        elif not runtime.get("active", True):
            ready = ("False", "KubeletNotReady", "container runtime is down")
            taints += [{"key": "node.kubernetes.io/not-ready", "effect": "NoSchedule"},
                       {"key": "node.kubernetes.io/not-ready", "effect": "NoExecute"}]
        elif no_network:
            ready = ("False", "KubeletNotReady", no_network)
            taints += [{"key": "node.kubernetes.io/not-ready", "effect": "NoSchedule"}]
        else:
            ready = ("True", "KubeletReady", "kubelet is posting ready status")
        if node["spec"].get("unschedulable"):
            taints.append({"key": "node.kubernetes.io/unschedulable", "effect": "NoSchedule"})
        was = A.node_ready(node)
        node["spec"]["taints"] = taints
        conds = [c for c in st.get("conditions") or [] if c.get("type") != "Ready"]
        pressure = [c for c in conds if c.get("type") in ("MemoryPressure", "DiskPressure", "PIDPressure")]
        from . import k8s_ctl_ext as X
        if X.host_disk(node):
            on = X.node_pressure(node)
            pressure = []
            if "DiskPressure" in on:
                taints.append({"key": "node.kubernetes.io/disk-pressure", "effect": "NoSchedule"})
                dp = ("True", "KubeletHasDiskPressure", "kubelet has disk pressure")
            else:
                dp = ("False", "KubeletHasNoDiskPressure", "kubelet has no disk pressure")
            pressure = [{"type": "MemoryPressure", "status": "False", "reason": "KubeletHasSufficientMemory", "message": "kubelet has sufficient memory available"},
                        {"type": "DiskPressure", "status": dp[0], "reason": dp[1], "message": dp[2]},
                        {"type": "PIDPressure", "status": "False", "reason": "KubeletHasSufficientPID", "message": "kubelet has sufficient PID available"}]
        if not pressure:
            pressure = [{"type": "MemoryPressure", "status": "False", "reason": "KubeletHasSufficientMemory", "message": "kubelet has sufficient memory available"},
                        {"type": "DiskPressure", "status": "False", "reason": "KubeletHasNoDiskPressure", "message": "kubelet has no disk pressure"},
                        {"type": "PIDPressure", "status": "False", "reason": "KubeletHasSufficientPID", "message": "kubelet has sufficient PID available"}]
        st["conditions"] = pressure + [{"type": "Ready", "status": ready[0], "reason": ready[1], "message": ready[2]}] + [
            c for c in conds if c.get("type") in ("GpuHealthy", "HardwareHealthy")]  # set by the hardware, not the kubelet
        now = A.node_ready(node)
        if was is not None and was != now:
            A.record_event(state, node, "Normal" if now else "Warning", "NodeReady" if now else "NodeNotReady",
                           f"Node {M.name_of(node)} status is now: {'NodeReady' if now else 'NodeNotReady'}")
    # pods on a node that stopped reporting lose their graceful window (node controller NoExecute eviction)
    nodes = {M.name_of(n): n for n in M.objs(state, "Node").values()}
    for key, pod in list(M.objs(state, "Pod").items()):
        node = nodes.get(pod["spec"].get("nodeName") or "")
        if node is None:
            continue
        if A.node_ready(node):
            if pod["metadata"].get("deletionTimestamp") and not A.held(pod):
                del M.objs(state, "Pod")[key]  # the kubelet is back and finishes the pending deletion
            continue
        r = owner_ref(pod)
        if r and r.get("kind") == "DaemonSet":
            continue
        if not pod["metadata"].get("deletionTimestamp") and not pod["metadata"].get("_static"):
            pod["metadata"]["deletionTimestamp"] = A.iso(int(state.get("clock", 0)))
            pod["metadata"]["_stuck"] = True
            A.record_event(state, pod, "Warning", "NodeNotReady", f"Node is not ready; pod {M.name_of(pod)} will be deleted by the node lifecycle controller")


# --------------------------------------------------------------------------- deployments and replica sets

def _deployments(state: dict) -> None:
    for dep in M.listing(state, "Deployment"):
        ns, name = M.ns_of(dep), M.name_of(dep)
        spec = dep["spec"]
        tpl = spec["template"]
        rss = [r for r in M.listing(state, "ReplicaSet", ns) if _is_owned(r, dep)]
        key = _canon_template(tpl)
        new_rs = next((r for r in rss if _canon_template(r["spec"]["template"]) == key), None)
        max_rev = max([int((r["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", 0)) for r in rss] or [0])
        if new_rs is None:
            h = M.det_hash(key)
            labels = dict((tpl.get("metadata") or {}).get("labels") or {})
            labels["pod-template-hash"] = h
            rs_tpl = copy.deepcopy(tpl)
            rs_tpl.setdefault("metadata", {})["labels"] = dict(labels)
            sel = {"matchLabels": {**(spec["selector"].get("matchLabels") or {}), "pod-template-hash": h}}
            new_rs = {
                "apiVersion": "apps/v1", "kind": "ReplicaSet",
                "metadata": {"name": f"{name}-{h}", "namespace": ns, "labels": labels,
                             "annotations": {"deployment.kubernetes.io/revision": str(max_rev + 1),
                                             "deployment.kubernetes.io/desired-replicas": str(spec.get("replicas", 1))},
                             "ownerReferences": [{"apiVersion": "apps/v1", "kind": "Deployment", "name": name,
                                                  "uid": dep["metadata"]["uid"], "controller": True, "blockOwnerDeletion": True}]},
                "spec": {"replicas": 0, "selector": sel, "template": rs_tpl}, "status": {},
            }
            ch = (dep["metadata"].get("annotations") or {}).get("kubernetes.io/change-cause")
            if ch:
                new_rs["metadata"]["annotations"]["kubernetes.io/change-cause"] = ch
            A._new_meta(state, new_rs)
            M.objs(state, "ReplicaSet")[M.key("ReplicaSet", ns, new_rs["metadata"]["name"])] = new_rs
            rss.append(new_rs)
            dep["metadata"]["annotations"] = {**(dep["metadata"].get("annotations") or {}),
                                              "deployment.kubernetes.io/revision": str(max_rev + 1)}
        else:
            cur_rev = int((new_rs["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", 0))
            others = [int((r["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", 0)) for r in rss if r is not new_rs]
            if others and cur_rev <= max(others):
                new_rs["metadata"]["annotations"]["deployment.kubernetes.io/revision"] = str(max(others) + 1)
                dep["metadata"]["annotations"] = {**(dep["metadata"].get("annotations") or {}),
                                                  "deployment.kubernetes.io/revision": str(max(others) + 1)}
                ch = (dep["metadata"].get("annotations") or {}).get("kubernetes.io/change-cause")
                if ch:
                    new_rs["metadata"]["annotations"]["kubernetes.io/change-cause"] = ch
        new_rs["metadata"]["annotations"]["deployment.kubernetes.io/desired-replicas"] = str(spec.get("replicas", 1))
        desired = int(spec.get("replicas", 1))
        old = [r for r in rss if r is not new_rs]
        strategy = (spec.get("strategy") or {}).get("type", "RollingUpdate")
        if spec.get("paused"):
            continue

        def scale(rs: dict, n: int) -> None:
            n = max(0, n)
            if int(rs["spec"].get("replicas", 0)) == n:
                return
            before = int(rs["spec"].get("replicas", 0))
            rs["spec"]["replicas"] = n
            A.record_event(state, dep, "Normal", "ScalingReplicaSet",
                           f"Scaled {'up' if n > before else 'down'} replica set {M.name_of(rs)} to {n} from {before}")

        if strategy == "Recreate":
            for r in old:
                scale(r, 0)
            if not any(not is_terminating(p) for r in old for p in _rs_pods(state, r)):
                scale(new_rs, desired)
        else:
            ru = (spec.get("strategy") or {}).get("rollingUpdate") or {}
            surge = _int_or_percent(ru.get("maxSurge", "25%"), desired, True)
            unavail = _int_or_percent(ru.get("maxUnavailable", "25%"), desired, False)
            if surge == 0 and unavail == 0:
                unavail = 1
            # scale the new replica set up as far as the surge allows
            cur_total = sum(int(r["spec"].get("replicas", 0)) for r in rss)
            max_total = desired + surge
            if int(new_rs["spec"].get("replicas", 0)) > desired:
                scale(new_rs, desired)
            elif cur_total < max_total and int(new_rs["spec"].get("replicas", 0)) < desired:
                room = max_total - cur_total
                scale(new_rs, min(desired, int(new_rs["spec"].get("replicas", 0)) + room))
            # then scale the old ones down as far as availability allows
            if old and any(int(r["spec"].get("replicas", 0)) for r in old):
                all_pods = sum(int(r["spec"].get("replicas", 0)) for r in rss)
                min_available = desired - unavail
                new_unavailable = int(new_rs["spec"].get("replicas", 0)) - _available(state, new_rs)
                max_scaled_down = all_pods - min_available - new_unavailable
                if max_scaled_down > 0:
                    # unhealthy old replicas go first, then healthy ones while availability allows
                    budget = max_scaled_down
                    for r in sorted(old, key=lambda x: M.name_of(x)):
                        unhealthy = int(r["spec"].get("replicas", 0)) - _available(state, r)
                        take = min(unhealthy, budget, int(r["spec"].get("replicas", 0)))
                        if take > 0:
                            scale(r, int(r["spec"]["replicas"]) - take)
                            budget -= take
                    avail_total = sum(_available(state, r) for r in rss)
                    can_down = avail_total - min_available
                    for r in sorted(old, key=lambda x: int((x["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", 0))):
                        if can_down <= 0:
                            break
                        take = min(int(r["spec"].get("replicas", 0)), can_down)
                        if take > 0:
                            scale(r, int(r["spec"]["replicas"]) - take)
                            can_down -= take
        # keep revisionHistoryLimit old replica sets
        limit = int(spec.get("revisionHistoryLimit", 10))
        dead = [r for r in old if int(r["spec"].get("replicas", 0)) == 0 and not _rs_pods(state, r)]
        dead.sort(key=lambda r: int((r["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", 0)))
        while len(dead) > limit:
            victim = dead.pop(0)
            M.objs(state, "ReplicaSet").pop(M.key("ReplicaSet", ns, M.name_of(victim)), None)


def _rs_pods(state: dict, rs: dict) -> list[dict]:
    return [p for p in M.listing(state, "Pod", M.ns_of(rs)) if _is_owned(p, rs)]


def _available(state: dict, rs: dict) -> int:
    return sum(1 for p in _rs_pods(state, rs) if pod_ready(p))


def _quota_check(state: dict, ns: str, pod: dict) -> str | None:
    cpu, mem = pod_requests(pod)
    lcpu, lmem = pod_limits(pod)
    active = [p for p in M.listing(state, "Pod", ns) if not is_terminating(p) and (p.get("status") or {}).get("phase") not in ("Succeeded", "Failed")]
    for q in M.listing(state, "ResourceQuota", ns):
        hard = (q["spec"].get("hard") or {})
        used = {
            "pods": len(active),
            "requests.cpu": sum(pod_requests(p)[0] for p in active),
            "requests.memory": sum(pod_requests(p)[1] for p in active),
            "limits.cpu": sum(pod_limits(p)[0] for p in active),
            "limits.memory": sum(pod_limits(p)[1] for p in active),
        }
        want = {"pods": 1, "requests.cpu": cpu, "requests.memory": mem, "limits.cpu": lcpu, "limits.memory": lmem}
        from . import k8s_gpu
        for res in hard:  # extended resources such as requests.nvidia.com/gpu
            name = res.removeprefix("requests.")
            if res.startswith("requests.") and "/" in name:
                want[res] = k8s_gpu.pod_requests(pod).get(name, 0)
                used[res] = sum(k8s_gpu.pod_requests(p).get(name, 0) for p in active)
        for res, limit in hard.items():
            if res not in used or ("/" in res and not want[res]):
                continue
            conv = M.parse_cpu if res.endswith("cpu") else (M.parse_mem if res.endswith("memory") else int)
            lim = conv(limit)
            if res.startswith(("requests.", "limits.")) and want[res] == 0:
                if res in ("requests.cpu", "requests.memory", "limits.cpu", "limits.memory"):
                    return (f'pods "{M.name_of(pod)}" is forbidden: failed quota: {M.name_of(q)}: must specify '
                            f'{",".join(r for r in hard if r in want and r != "pods")}')
            if used[res] + want[res] > lim:
                fmt = M.fmt_cpu if res.endswith("cpu") else (M.fmt_mem if res.endswith("memory") else str)
                return (f'pods "{M.name_of(pod)}" is forbidden: exceeded quota: {M.name_of(q)}, requested: {res}={fmt(want[res])}, '
                        f'used: {res}={fmt(used[res])}, limited: {res}={limit}')
    return None


def _replicasets(state: dict) -> None:
    for rs in M.listing(state, "ReplicaSet"):
        ns = M.ns_of(rs)
        want = int(rs["spec"].get("replicas", 0))
        pods = [p for p in _rs_pods(state, rs) if not is_terminating(p) and (p.get("status") or {}).get("phase") not in ("Succeeded", "Failed")]
        diff = want - len(pods)
        if diff < 0:
            # delete not-ready and newest first
            victims = sorted(pods, key=lambda p: (pod_ready(p), bool((p["spec"].get("nodeName"))), -int(p["metadata"].get("_t", 0)), M.name_of(p)))
            for p in victims[:-diff]:
                M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(p)), None)
        elif diff > 0:
            for _ in range(diff):
                tpl = rs["spec"]["template"]
                serial = int(rs.get("_serial", 0)) + 1
                rs["_serial"] = serial
                pod_name = f"{M.name_of(rs)}-{M.det_suffix(M.name_of(rs) + str(serial))}"
                pod = {"apiVersion": "v1", "kind": "Pod",
                       "metadata": {"name": pod_name, "namespace": ns,
                                    "labels": dict((tpl.get("metadata") or {}).get("labels") or {}),
                                    "annotations": dict((tpl.get("metadata") or {}).get("annotations") or {}),
                                    "ownerReferences": [{"apiVersion": "apps/v1", "kind": "ReplicaSet", "name": M.name_of(rs),
                                                         "uid": rs["metadata"]["uid"], "controller": True, "blockOwnerDeletion": True}]},
                       "spec": copy.deepcopy(tpl["spec"]), "status": {"phase": "Pending"}}
                A.pod_spec_defaults(pod["spec"])
                sa_name = pod["spec"].get("serviceAccountName", "default")
                sa = M.get(state, "ServiceAccount", ns, sa_name)
                if sa is None:
                    A.record_event(state, rs, "Warning", "FailedCreate",
                                   f'Error creating: pods "{pod_name}" is forbidden: error looking up service account {ns}/{sa_name}: serviceaccount "{sa_name}" not found')
                    break
                A._new_meta(state, pod)
                from . import k8s_ctl_ext as X
                err = X.admit_pod(state, ns, pod)
                if err:
                    A.record_event(state, rs, "Warning", "FailedCreate", f"Error creating: {err}")
                    rs.setdefault("status", {})["_failedCreate"] = err
                    break
                rs.get("status", {}).pop("_failedCreate", None)
                have = {s.get("name") for s in pod["spec"].get("imagePullSecrets") or []}
                for s in sa.get("imagePullSecrets") or []:
                    if s.get("name") not in have:
                        pod["spec"].setdefault("imagePullSecrets", []).append({"name": s["name"]})
                if state.get("_setup"):
                    pod["_aged"] = True
                M.objs(state, "Pod")[M.key("Pod", ns, pod_name)] = pod
                A.record_event(state, rs, "Normal", "SuccessfulCreate", f"Created pod: {pod_name}")


def _daemonsets(state: dict) -> None:
    for ds in M.listing(state, "DaemonSet"):
        ns = M.ns_of(ds)
        tpl = ds["spec"]["template"]
        spec = tpl["spec"]
        want_nodes = []
        for node in M.listing(state, "Node"):
            if (node.get("_host") or {}).get("gpu_lab") or not _affinity_ok({"spec": spec}, node):
                continue
            tol = list(spec.get("tolerations") or [])
            blocked = [t for t in node["spec"].get("taints") or []
                       if t["effect"] in ("NoSchedule", "NoExecute") and t["key"] not in (
                           "node.kubernetes.io/unschedulable", "node.kubernetes.io/not-ready", "node.kubernetes.io/unreachable")
                       and not tolerates(tol, t)]
            if not blocked:
                want_nodes.append(node)
        have = {p["spec"].get("nodeName"): p for p in M.listing(state, "Pod", ns) if _is_owned(p, ds)}
        for node in want_nodes:
            nname = M.name_of(node)
            if nname in have:
                continue
            serial = int(ds.get("_serial", 0)) + 1
            ds["_serial"] = serial
            pname = f"{M.name_of(ds)}-{M.det_suffix(M.name_of(ds) + nname + str(serial))}"
            from . import k8s_ctl_ext as X
            pod = {"apiVersion": "v1", "kind": "Pod",
                   "metadata": {"name": pname, "namespace": ns, "labels": {**dict((tpl.get("metadata") or {}).get("labels") or {}), "controller-revision-hash": X.ds_revision(ds)},
                                "ownerReferences": [{"apiVersion": "apps/v1", "kind": "DaemonSet", "name": M.name_of(ds),
                                                     "uid": ds["metadata"]["uid"], "controller": True, "blockOwnerDeletion": True}]},
                   "spec": copy.deepcopy(spec), "status": {"phase": "Pending"}}
            A.pod_spec_defaults(pod["spec"])
            pod["spec"]["nodeName"] = nname
            A._new_meta(state, pod)
            refused = k8s_admission.admit(state, ns, pod)
            if refused:
                A.record_event(state, ds, "Warning", "FailedCreate", f"Error creating: {refused}")
                continue
            idx = int(node.get("_idx", 0)) + 1
            node["_idx"] = idx
            pod["metadata"]["_ip"] = f"10.244.{int(node.get('_cidr', 1))}.{9 + idx}"
            if state.get("_setup"):
                pod["_aged"] = True
            M.objs(state, "Pod")[M.key("Pod", ns, pname)] = pod
        names = {M.name_of(n) for n in want_nodes}
        for node in M.listing(state, "Node"):  # NoSchedule keeps new pods away; only NoExecute removes a running one
            if M.name_of(node) in have and _affinity_ok({"spec": spec}, node) and not any(
                    t["effect"] == "NoExecute" and not str(t["key"]).startswith("node.kubernetes.io/")
                    and not tolerates(spec.get("tolerations") or [], t) for t in node["spec"].get("taints") or []):
                names.add(M.name_of(node))
        for nname, p in have.items():
            if nname not in names:
                M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(p)), None)
        from . import k8s_ctl_ext as X
        X.ds_rolling_update(state, ds, [p for nn, p in have.items() if nn in names])


# --------------------------------------------------------------------------- scheduler and volume binder

def _node_alloc(node: dict) -> tuple[int, int, int]:
    a = (node.get("status") or {}).get("allocatable") or {}
    return M.parse_cpu(a.get("cpu")), M.parse_mem(a.get("memory")), int(a.get("pods", 110))


def node_usage(state: dict, node_name: str, skip: dict | None = None) -> tuple[int, int, int]:
    cpu = mem = n = 0
    for p in M.objs(state, "Pod").values():
        if p is skip or p["spec"].get("nodeName") != node_name:
            continue
        if (p.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        c, m = pod_requests(p)
        cpu += c
        mem += m
        n += 1
    return cpu, mem, n


def _affinity_ok(pod: dict, node: dict) -> bool:
    labels = M.labels_of(node)
    for k, v in (pod["spec"].get("nodeSelector") or {}).items():
        if labels.get(k) != v:
            return False
    terms = ((((pod["spec"].get("affinity") or {}).get("nodeAffinity") or {})
              .get("requiredDuringSchedulingIgnoredDuringExecution") or {}).get("nodeSelectorTerms")) or []
    if terms:
        def term_ok(term: dict) -> bool:
            for ex in term.get("matchExpressions") or []:
                k, op, vals = ex.get("key"), ex.get("operator"), ex.get("values") or []
                have = labels.get(k)
                if op == "In" and have not in vals:
                    return False
                if op == "NotIn" and have in vals:
                    return False
                if op == "Exists" and k not in labels:
                    return False
                if op == "DoesNotExist" and k in labels:
                    return False
                if op in ("Gt", "Lt"):
                    try:
                        if not (int(have) > int(vals[0]) if op == "Gt" else int(have) < int(vals[0])):
                            return False
                    except (TypeError, ValueError):
                        return False
            return True
        if not any(term_ok(t) for t in terms):
            return False
    return True


def _pvc_state(state: dict, pod: dict) -> str | None:
    """A message that blocks scheduling for the whole cluster, or None."""
    ns = M.ns_of(pod)
    for v in pod["spec"].get("volumes") or []:
        claim = (v.get("persistentVolumeClaim") or {}).get("claimName")
        if not claim:
            continue
        pvc = M.get(state, "PersistentVolumeClaim", ns, claim)
        if pvc is None:
            return f'persistentvolumeclaim "{claim}" not found'
        if pvc["metadata"].get("deletionTimestamp"):
            return f'persistentvolumeclaim "{claim}" is being deleted'
        if (pvc.get("status") or {}).get("phase") != "Bound":
            sc = _class_for(state, pvc)
            if sc is not None and sc.get("volumeBindingMode") == "WaitForFirstConsumer" and _can_provision(state, pvc, sc):
                continue
            return "pod has unbound immediate PersistentVolumeClaims"
    return None


def _shortages(state: dict, pod: dict, node: dict) -> list[str]:
    """What `node` lacks for `pod` right now: the resource filters preemption can do something about."""
    from . import k8s_gpu, k8s_hami
    req_cpu, req_mem = pod_requests(pod)
    acpu, amem, apods = _node_alloc(node)
    ucpu, umem, upods = node_usage(state, M.name_of(node), skip=pod)
    short = []
    if req_cpu and ucpu + req_cpu > acpu:
        short.append("Insufficient cpu")
    if req_mem and umem + req_mem > amem:
        short.append("Insufficient memory")
    if upods + 1 > apods:
        short.append("Too many pods")
    short += k8s_gpu.shortages(state, pod, node)
    short += k8s_hami.shortages(state, pod, node)
    return short


def filter_node(state: dict, pod: dict, node: dict) -> tuple[str, list[str], bool]:
    """The scheduler's filters for one node: (plugin that refused, its reasons, is it a resource shortage).
    ("", [], False) means the node is feasible. The first plugin to refuse ends the run, as in the scheduler."""
    if (node.get("_host") or {}).get("gpu_lab"):  # the GPU lab's server takes only what is run on it
        return "NodeReserved", ["node(s) were reserved for the GPU lab"], False
    tol = pod["spec"].get("tolerations") or []
    taints = node["spec"].get("taints") or []
    unsched = next((t for t in taints if t["key"] == "node.kubernetes.io/unschedulable"), None)
    if unsched and not tolerates(tol, unsched):
        return "NodeUnschedulable", ["node(s) were unschedulable"], False
    bad = next((t for t in taints if t["effect"] in ("NoSchedule", "NoExecute") and t["key"] != "node.kubernetes.io/unschedulable"
                and not tolerates(tol, t)), None)
    if bad:
        tname = "{" + f'{bad["key"]}: {bad.get("value", "")}' + "}"
        return "TaintToleration", [f"node(s) had untolerated taint {tname}"], False
    if not _affinity_ok(pod, node):
        return "NodeAffinity", ["node(s) didn't match Pod's node affinity/selector"], False
    from . import k8s_ctl_ext as X
    why = X.placement_reason(state, pod, node)
    if why:
        plugin = "NodePorts" if "free ports" in why else "PodTopologySpread" if "topology spread" in why else "InterPodAffinity"
        return plugin, [why], False
    short = _shortages(state, pod, node)
    if short:
        return "NodeResourcesFit", short, True
    return "", [], False


def usage_fraction(state: dict, pod: dict, node: dict) -> float:
    """Requested cpu fraction plus requested memory fraction once `pod` is on `node`."""
    req_cpu, req_mem = pod_requests(pod)
    acpu, amem, _ = _node_alloc(node)
    ucpu, umem, _ = node_usage(state, M.name_of(node), skip=pod)
    return (ucpu + req_cpu) / max(1, acpu) + (umem + req_mem) / max(1, amem)


def rank(state: dict, pod: dict, node: dict) -> float:
    """What feasible nodes are ordered by; lower wins."""
    from . import k8s_ctl_ext as X
    from . import k8s_hami
    return usage_fraction(state, pod, node) + X.placement_score(state, pod, node) + k8s_hami.score(state, pod, node)


def _schedule(state: dict) -> None:
    pods = [p for p in M.objs(state, "Pod").values() if not p["spec"].get("nodeName") and not is_terminating(p)]
    from . import k8s_sched as S
    pods.sort(key=lambda p: (-S.priority_of(state, p), int(p["metadata"].get("_t", 0)), M.name_of(p)))
    nodes = M.listing(state, "Node")
    for pod in pods:
        if S.gated(pod):
            continue
        if M.key("Pod", M.ns_of(pod), M.name_of(pod)) not in M.objs(state, "Pod"):
            continue  # preempted earlier in this pass
        tol = pod["spec"].get("tolerations") or []
        blocked = _pvc_state(state, pod)
        total = len(nodes)
        reasons: dict[str, int] = {}
        feasible = []
        victims_possible = 0
        short_nodes: list[dict] = []
        if blocked:
            msg = f"0/{total} nodes are available: {blocked}. preemption: 0/{total} nodes are available: {total} Preemption is not helpful for scheduling."
            _unschedulable(state, pod, msg)
            continue
        from . import k8s_gpu, k8s_hami
        for node in nodes:
            nname = M.name_of(node)
            _, found, resources = filter_node(state, pod, node)
            if found:
                for reason in found:
                    reasons[reason] = reasons.get(reason, 0) + 1
                if resources:  # only a resource shortage is something preemption can solve
                    victims_possible += 1
                    short_nodes.append(node)
                continue
            feasible.append((rank(state, pod, node), nname, node))
        if not feasible:
            freed = S.preempt(state, pod, short_nodes, lambda n: _shortages(state, pod, n))
            if freed is not None:
                feasible = [(0.0, M.name_of(freed), freed)]
        if not feasible:
            parts = sorted(f"{n} {m}" for m, n in reasons.items())
            nopre = total - victims_possible
            pre = []
            if victims_possible:
                pre.append(f"{victims_possible} No preemption victims found for incoming pod")
            if nopre:
                pre.append(f"{nopre} Preemption is not helpful for scheduling")
            msg = f"0/{total} nodes are available: {', '.join(parts)}. preemption: 0/{total} nodes are available: {', '.join(pre)}."
            _unschedulable(state, pod, msg)
            k8s_hami.unschedulable(state, pod, reasons)
            continue
        feasible.sort(key=lambda x: (x[0], x[1]))
        chosen = feasible[0][2]
        cname = M.name_of(chosen)
        pod["spec"]["nodeName"] = cname
        k8s_gpu.allocate(state, pod, chosen)
        k8s_hami.allocate(state, pod, chosen)
        pod["status"]["conditions"] = [{"type": "PodScheduled", "status": "True"}]
        idx = int(chosen.get("_idx", 0)) + 1
        chosen["_idx"] = idx
        cidr = int(chosen.get("_cidr", 1))
        pod["metadata"]["_ip"] = f"10.244.{cidr}.{9 + idx}"
        A.record_event(state, pod, "Normal", "Scheduled", f"Successfully assigned {M.ns_of(pod)}/{M.name_of(pod)} to {cname}")


def _unschedulable(state: dict, pod: dict, msg: str) -> None:
    pod["status"] = {"phase": "Pending", "conditions": [
        {"type": "PodScheduled", "status": "False", "reason": "Unschedulable", "message": msg}],
        "containerStatuses": []}
    A.record_event(state, pod, "Warning", "FailedScheduling", msg)


def _class_for(state: dict, pvc: dict) -> dict | None:
    name = (pvc["spec"] or {}).get("storageClassName")
    if name is None:
        for sc in M.objs(state, "StorageClass").values():
            if (sc["metadata"].get("annotations") or {}).get("storageclass.kubernetes.io/is-default-class") == "true":
                return sc
        return None
    if name == "":
        return None
    return M.get(state, "StorageClass", "", name)


def _can_provision(state: dict, pvc: dict, sc: dict) -> bool:
    if sc.get("provisioner") in (None, "kubernetes.io/no-provisioner"):
        return False
    if sc.get("provisioner") == "ebs.csi.aws.com" and state.get("cloud") and "aws-ebs-csi-driver" not in state["cloud"]["addons"]:
        return False  # no driver, no volume: the pod waits unscheduled
    modes = set((pvc["spec"] or {}).get("accessModes") or [])
    supported = set((sc.get("parameters") or {}).get("_accessModes", "ReadWriteOnce,ReadWriteOncePod").split(","))
    return modes <= supported


def _pvc_binding(state: dict) -> None:
    pods_by_pvc: dict[tuple[str, str], list] = {}
    for p in M.objs(state, "Pod").values():
        for v in p["spec"].get("volumes") or []:
            claim = (v.get("persistentVolumeClaim") or {}).get("claimName")
            if claim:
                pods_by_pvc.setdefault((M.ns_of(p), claim), []).append(p)
    for pvc in M.listing(state, "PersistentVolumeClaim"):
        st = pvc.setdefault("status", {})
        if pvc["metadata"].get("deletionTimestamp"):
            continue
        spec = pvc["spec"]
        if st.get("phase") == "Bound" and M.get(state, "PersistentVolume", "", spec.get("volumeName") or "") is not None:
            continue
        sc_name = spec.get("storageClassName")
        sc = _class_for(state, pvc)
        req = M.parse_mem(((spec.get("resources") or {}).get("requests") or {}).get("storage"))
        modes = set(spec.get("accessModes") or [])
        source = spec.get("dataSource") or spec.get("dataSourceRef")
        content = None
        if source:
            content, why = _restore_source(state, pvc, source, sc, req)
            if content is None:
                st["phase"] = "Pending"
                A.record_event(state, pvc, "Warning", "ProvisioningFailed",
                               f'failed to provision volume with StorageClass "{M.name_of(sc) if sc else sc_name or ""}": {why}')
                continue
        # a PV that is free, same class, big enough and offering every access mode the claim asks for
        candidate = None
        for pv in [] if source else M.listing(state, "PersistentVolume"):  # a restore is always a new volume
            if (pv.get("status") or {}).get("phase", "Available") != "Available":  # a volume just created has no status yet
                continue
            claim_ref = pv["spec"].get("claimRef")
            if claim_ref and (claim_ref.get("name"), claim_ref.get("namespace")) != (M.name_of(pvc), M.ns_of(pvc)):
                continue
            if (pv["spec"].get("storageClassName") or "") != (sc_name if sc_name is not None else (M.name_of(sc) if sc else "")):
                continue
            if M.parse_mem((pv["spec"].get("capacity") or {}).get("storage")) < req:
                continue
            if not modes <= set(pv["spec"].get("accessModes") or []):
                continue
            candidate = pv
            break
        if candidate is not None:
            _bind(state, pvc, candidate)
            continue
        if sc_name not in (None, "") and sc is None:
            st["phase"] = "Pending"
            A.record_event(state, pvc, "Warning", "ProvisioningFailed", f'storageclass.storage.k8s.io "{sc_name}" not found')
            continue
        if sc is None:
            st["phase"] = "Pending"
            A.record_event(state, pvc, "Normal", "FailedBinding", "no persistent volumes available for this claim and no storage class is set")
            continue
        if sc.get("provisioner") == "kubernetes.io/no-provisioner":
            st["phase"] = "Pending"
            A.record_event(state, pvc, "Normal", "WaitForFirstConsumer" if sc.get("volumeBindingMode") == "WaitForFirstConsumer" else "FailedBinding",
                           "waiting for first consumer to be created before binding" if sc.get("volumeBindingMode") == "WaitForFirstConsumer"
                           else "no persistent volumes available for this claim and no storage class is set")
            continue
        if sc.get("provisioner") == "ebs.csi.aws.com" and state.get("cloud") and "aws-ebs-csi-driver" not in state["cloud"]["addons"]:
            st["phase"] = "Pending"
            A.record_event(state, pvc, "Normal", "ExternalProvisioning",
                           "Waiting for a volume to be created either by the external provisioner 'ebs.csi.aws.com' or manually by the system administrator.")
            continue
        if not _can_provision(state, pvc, sc):
            bad = sorted(modes - set((sc.get("parameters") or {}).get("_accessModes", "ReadWriteOnce,ReadWriteOncePod").split(",")))
            st["phase"] = "Pending"
            A.record_event(state, pvc, "Warning", "ProvisioningFailed",
                           f'failed to provision volume with StorageClass "{M.name_of(sc)}": rpc error: code = InvalidArgument desc = '
                           f"Volume capabilities not supported: access mode {bad[0] if bad else 'requested'} is not supported by provisioner {sc.get('provisioner')}")
            continue
        if sc.get("volumeBindingMode") == "WaitForFirstConsumer":
            users = pods_by_pvc.get((M.ns_of(pvc), M.name_of(pvc)), [])
            if not any(p["spec"].get("nodeName") for p in users):
                st["phase"] = "Pending"
                A.record_event(state, pvc, "Normal", "WaitForFirstConsumer", "waiting for first consumer to be created before binding")
                continue
        pv_name = f"pvc-{pvc['metadata']['uid']}"
        pv = {"apiVersion": "v1", "kind": "PersistentVolume",
              "metadata": {"name": pv_name, "annotations": {"pv.kubernetes.io/provisioned-by": sc.get("provisioner", "")}},
              "spec": {"capacity": {"storage": (spec.get("resources") or {}).get("requests", {}).get("storage")},
                       "accessModes": list(spec.get("accessModes") or []), "persistentVolumeReclaimPolicy": sc.get("reclaimPolicy", "Delete"),
                       "storageClassName": M.name_of(sc), "volumeMode": "Filesystem"},
              "status": {"phase": "Available"}}
        if content is not None:
            pv["_files"] = copy.deepcopy(content.get("_files") or {})
        A._new_meta(state, pv)
        M.objs(state, "PersistentVolume")[M.key("PersistentVolume", "", pv_name)] = pv
        _bind(state, pvc, pv)
        A.record_event(state, pvc, "Normal", "ProvisioningSucceeded", f'Successfully provisioned volume {pv_name} using {sc.get("provisioner")}')


def _restore_source(state: dict, pvc: dict, source: dict, sc: dict | None, requested: int) -> tuple[dict | None, str]:
    """The VolumeSnapshotContent a claim with a dataSource restores from, or why it cannot be provisioned."""
    kind, name = source.get("kind"), source.get("name", "")
    if kind != "VolumeSnapshot" or source.get("apiGroup") != "snapshot.storage.k8s.io":
        return None, (f"data source {kind or '<none>'} in API group {source.get('apiGroup') or '<none>'} is not supported (only VolumeSnapshot "
                      "in snapshot.storage.k8s.io is available in this cluster)")
    snap = M.get(state, "VolumeSnapshot", M.ns_of(pvc), name)
    if snap is None:
        return None, (f"error getting handle for DataSource Type VolumeSnapshot by Name {name}: error getting snapshot {name} from api server: "
                      f'volumesnapshots.snapshot.storage.k8s.io "{name}" not found')
    status = snap.get("status") or {}
    content = M.get(state, "VolumeSnapshotContent", "", status.get("boundVolumeSnapshotContentName") or "")
    if not status.get("readyToUse") or content is None:
        return None, f"error getting handle for DataSource Type VolumeSnapshot by Name {name}: snapshot {name} is not Ready"
    if sc is None or sc.get("provisioner") != content["spec"].get("driver"):
        return None, (f"snapshot {name} was taken by driver {content['spec'].get('driver')}, which StorageClass "
                      f"{M.name_of(sc) if sc else '<none>'} does not use")
    if requested < M.parse_mem(status.get("restoreSize")):
        return None, (f"requested volume size {requested} is less than the size {M.parse_mem(status.get('restoreSize'))} for the source "
                      f"snapshot {name}")
    return content, ""


def _snapshots(state: dict) -> None:
    """The snapshot controller and the CSI snapshotter: cut a VolumeSnapshotContent for each new VolumeSnapshot."""
    classes = M.listing(state, "VolumeSnapshotClass")
    default = next((c for c in classes if (c["metadata"].get("annotations") or {}).get("snapshot.storage.kubernetes.io/is-default-class") == "true"), None)
    for snap in M.listing(state, "VolumeSnapshot"):
        status = snap.get("status") or {}
        if snap["metadata"].get("deletionTimestamp") or status.get("boundVolumeSnapshotContentName"):
            continue

        def fail(message: str) -> None:
            if (status.get("error") or {}).get("message") != message:
                snap["status"] = {"readyToUse": False, "error": {"message": message, "time": A.iso(int(state.get("clock", 0)))}}
                A.record_event(state, snap, "Warning", "SnapshotContentCreationFailed", message)

        wanted = snap["spec"].get("volumeSnapshotClassName")
        cls = M.get(state, "VolumeSnapshotClass", "", wanted) if wanted else default
        if cls is None:
            fail(f'Failed to get snapshot class with error volumesnapshotclass.snapshot.storage.k8s.io "{wanted}" not found' if wanted
                 else "Failed to set default snapshot class with error cannot find default snapshot class")
            continue
        claim = (snap["spec"].get("source") or {}).get("persistentVolumeClaimName")
        if not claim:
            fail("Failed to bind a pre-provisioned VolumeSnapshotContent: only snapshots of a PersistentVolumeClaim are available in this cluster")
            continue
        pvc = M.get(state, "PersistentVolumeClaim", M.ns_of(snap), claim)
        if pvc is None:
            fail(f'Failed to create snapshot content: cannot get claim from snapshot: persistentvolumeclaim "{claim}" not found')
            continue
        pv = M.get(state, "PersistentVolume", "", pvc["spec"].get("volumeName") or "")
        if (pvc.get("status") or {}).get("phase") != "Bound" or pv is None:
            fail(f"Failed to create snapshot content: the PVC {claim} is not yet bound to a PV, will not attempt to take a snapshot")
            continue
        sc = M.get(state, "StorageClass", "", pv["spec"].get("storageClassName") or "")
        if sc is None or sc.get("provisioner") != cls.get("driver"):
            fail(f'Failed to check and update snapshot content: failed to take snapshot of the volume {M.name_of(pv)}: "rpc error: code = '
                 f'NotFound desc = driver {cls.get("driver")} has no volume {M.name_of(pv)}"')
            continue
        name = f"snapcontent-{snap['metadata']['uid']}"
        size = (pv["spec"].get("capacity") or {}).get("storage")
        content = {"apiVersion": "snapshot.storage.k8s.io/v1", "kind": "VolumeSnapshotContent", "metadata": {"name": name},
                   "spec": {"deletionPolicy": cls["deletionPolicy"], "driver": cls["driver"], "source": {"volumeHandle": M.name_of(pv)},
                            "volumeSnapshotClassName": M.name_of(cls),
                            "volumeSnapshotRef": {"kind": "VolumeSnapshot", "namespace": M.ns_of(snap), "name": M.name_of(snap),
                                                  "uid": snap["metadata"]["uid"]}},
                   "status": {"readyToUse": True, "restoreSize": M.parse_mem(size), "snapshotHandle": f"snap-{M.det_hash(name, 10)}"},
                   "_files": copy.deepcopy(pv.get("_files") or {})}
        A._new_meta(state, content)
        M.objs(state, "VolumeSnapshotContent")[M.key("VolumeSnapshotContent", "", name)] = content
        snap["status"] = {"readyToUse": True, "boundVolumeSnapshotContentName": name, "restoreSize": size,
                          "creationTime": A.iso(int(state.get("clock", 0)))}
        A.record_event(state, snap, "Normal", "SnapshotReady", f"Snapshot {M.ns_of(snap)}/{M.name_of(snap)} is ready to use.")
    alive = {s["metadata"]["uid"] for s in M.objs(state, "VolumeSnapshot").values()}
    for key, content in list(M.objs(state, "VolumeSnapshotContent").items()):
        spec = content.get("spec") or {}
        if spec.get("deletionPolicy") == "Delete" and (spec.get("volumeSnapshotRef") or {}).get("uid") not in alive:
            del M.objs(state, "VolumeSnapshotContent")[key]


def _bind(state: dict, pvc: dict, pv: dict) -> None:
    pv["spec"]["claimRef"] = {"kind": "PersistentVolumeClaim", "namespace": M.ns_of(pvc), "name": M.name_of(pvc), "uid": pvc["metadata"]["uid"]}
    pv["status"] = {"phase": "Bound"}
    pvc["spec"]["volumeName"] = M.name_of(pv)
    pvc["status"] = {"phase": "Bound", "accessModes": list(pvc["spec"].get("accessModes") or []),
                     "capacity": dict(pv["spec"].get("capacity") or {})}


# --------------------------------------------------------------------------- kubelet

def _env_value(state: dict, ns: str, c: dict, env_out: dict) -> tuple[str, str] | None:
    """Resolve the container environment. Returns (reason, message) on a CreateContainerConfigError."""
    for ef in c.get("envFrom") or []:
        ref = ef.get("configMapRef")
        if ref:
            cm = M.get(state, "ConfigMap", ns, ref.get("name", ""))
            if cm is None:
                if ref.get("optional"):
                    continue
                return "CreateContainerConfigError", f'configmap "{ref.get("name")}" not found'
            for k, v in (cm.get("data") or {}).items():
                env_out[(ef.get("prefix") or "") + k] = v
        ref = ef.get("secretRef")
        if ref:
            sec = M.get(state, "Secret", ns, ref.get("name", ""))
            if sec is None:
                if ref.get("optional"):
                    continue
                return "CreateContainerConfigError", f'secret "{ref.get("name")}" not found'
            for k, v in (sec.get("data") or {}).items():
                env_out[(ef.get("prefix") or "") + k] = M.unb64(v)
    for e in c.get("env") or []:
        if "value" in e:
            env_out[e["name"]] = str(e["value"])
            continue
        vf = e.get("valueFrom") or {}
        if "configMapKeyRef" in vf:
            r = vf["configMapKeyRef"]
            cm = M.get(state, "ConfigMap", ns, r.get("name", ""))
            if cm is None:
                if r.get("optional"):
                    continue
                return "CreateContainerConfigError", f'configmap "{r.get("name")}" not found'
            if r.get("key") not in (cm.get("data") or {}):
                if r.get("optional"):
                    continue
                return "CreateContainerConfigError", f"couldn't find key {r.get('key')} in ConfigMap {ns}/{r.get('name')}"
            env_out[e["name"]] = cm["data"][r["key"]]
        elif "secretKeyRef" in vf:
            r = vf["secretKeyRef"]
            sec = M.get(state, "Secret", ns, r.get("name", ""))
            if sec is None:
                if r.get("optional"):
                    continue
                return "CreateContainerConfigError", f'secret "{r.get("name")}" not found'
            if r.get("key") not in (sec.get("data") or {}):
                if r.get("optional"):
                    continue
                return "CreateContainerConfigError", f"couldn't find key {r.get('key')} in Secret {ns}/{r.get('name')}"
            env_out[e["name"]] = M.unb64(sec["data"][r["key"]])
        elif "fieldRef" in vf:
            env_out[e["name"]] = "<downward>"
    return None


def _volume_errors(state: dict, pod: dict) -> list[str]:
    ns = M.ns_of(pod)
    errs = []
    for v in pod["spec"].get("volumes") or []:
        if "configMap" in v:
            ref = v["configMap"]
            cm = M.get(state, "ConfigMap", ns, ref.get("name", ""))
            if cm is None:
                if not ref.get("optional"):
                    errs.append(f'MountVolume.SetUp failed for volume "{v["name"]}" : configmap "{ref.get("name")}" not found')
            else:
                for it in ref.get("items") or []:
                    if it.get("key") not in (cm.get("data") or {}) and not ref.get("optional"):
                        errs.append(f'MountVolume.SetUp failed for volume "{v["name"]}" : configmap references non-existent config key: {it.get("key")}')
        if "secret" in v:
            ref = v["secret"]
            sec = M.get(state, "Secret", ns, ref.get("secretName", ""))
            if sec is None:
                if not ref.get("optional"):
                    errs.append(f'MountVolume.SetUp failed for volume "{v["name"]}" : secret "{ref.get("secretName")}" not found')
            else:
                for it in ref.get("items") or []:
                    if it.get("key") not in (sec.get("data") or {}) and not ref.get("optional"):
                        errs.append(f'MountVolume.SetUp failed for volume "{v["name"]}" : references non-existent secret key: {it.get("key")}')
    return errs


def pull_check(state: dict, pod: dict, image: str) -> str | None:
    """None when the image can be pulled, else the kubelet's error text."""
    host, repo, tag = M.parse_image(image)
    reg, why, _ = M.lookup_image(state, image)
    if reg is None:
        return (f'failed to pull and unpack image "{image}": failed to resolve reference "{image}": failed to do request: '
                f'Head "https://{host}/v2/{repo}/manifests/{tag}": {why}')
    if reg.get("private"):
        ns = M.ns_of(pod)
        creds_ok = False
        wrong = False
        for ref in pod["spec"].get("imagePullSecrets") or []:
            sec = M.get(state, "Secret", ns, ref.get("name", ""))
            if sec is None or sec.get("type") != "kubernetes.io/dockerconfigjson":
                continue
            try:
                auths = (json.loads(M.unb64((sec.get("data") or {}).get(".dockerconfigjson", ""))) or {}).get("auths") or {}
            except ValueError:
                continue
            ent = auths.get(host)
            if not ent:
                continue
            if (reg.get("users") or {}).get(ent.get("username")) == ent.get("password"):
                creds_ok = True
            else:
                wrong = True
        if not creds_ok:
            if wrong:
                return (f'failed to pull and unpack image "{image}": failed to resolve reference "{image}": failed to authorize: '
                        f'failed to fetch oauth token: unexpected status from GET request to https://{host}/token: 401 Unauthorized')
            return (f'failed to pull and unpack image "{image}": failed to resolve reference "{image}": pull access denied, '
                    "repository does not exist or may require authorization: authorization failed: no basic auth credentials")
    if why == "NOTFOUND":
        return (f'failed to pull and unpack image "{image}": failed to resolve reference "{image}": pull access denied, repository does not '
                "exist or may require authorization: server message: insufficient_scope: authorization failed")
    if why == "MANIFEST":
        return f'rpc error: code = NotFound desc = failed to pull and unpack image "{image}": failed to resolve reference "{image}": {image}: not found'
    return None


def _image_id(pod: dict, image: str, defn: dict) -> str:
    """An image the learner built has a real digest, and the pod keeps the one it first pulled, so a push alone does
    not change what a running pod serves."""
    if defn.get("digest"):
        return f"{image.rsplit(':', 1)[0]}@{pod['metadata'].setdefault('_digests', {}).setdefault(image, defn['digest'])}"
    return f"{image.split(':')[0]}@sha256:{M.det_hash(image, 40)}"


def _command_binary(cmd: list[str]) -> str:
    return cmd[0] if cmd else ""


def _binary_exists(defn: dict, prog: str) -> bool:
    bins = set(defn.get("binaries") or [])
    if prog in bins:
        return True
    if "/" not in prog:
        return any(b.rsplit("/", 1)[-1] == prog and b.rsplit("/", 1)[0] in ("/bin", "/usr/bin", "/usr/local/bin", "/sbin", "/usr/sbin", "") for b in bins) \
            or prog in {b.rsplit("/", 1)[-1] for b in bins if "/" not in b}
    return False


def mounted_files(state: dict, pod: dict, c: dict) -> dict[str, str]:
    """path -> content for every ConfigMap / Secret file the container sees."""
    ns = M.ns_of(pod)
    vols = {v["name"]: v for v in pod["spec"].get("volumes") or []}
    out = {}
    for vm in c.get("volumeMounts") or []:
        v = vols.get(vm.get("name"))
        if not v:
            continue
        mp = vm["mountPath"].rstrip("/")
        if "configMap" in v:
            cm = M.get(state, "ConfigMap", ns, v["configMap"].get("name", ""))
            if cm:
                items = v["configMap"].get("items")
                data = cm.get("data") or {}
                if vm.get("subPath"):
                    if vm["subPath"] in data:
                        out[mp] = data[vm["subPath"]]
                elif items:
                    for it in items:
                        if it["key"] in data:
                            out[f'{mp}/{it.get("path") or it["key"]}'] = data[it["key"]]
                else:
                    for k, val in data.items():
                        out[f"{mp}/{k}"] = val
        elif "secret" in v:
            sec = M.get(state, "Secret", ns, v["secret"].get("secretName", ""))
            if sec:
                for k, val in (sec.get("data") or {}).items():
                    out[f"{mp}/{k}"] = M.unb64(val)
        elif "persistentVolumeClaim" in v:
            pvc = M.get(state, "PersistentVolumeClaim", ns, v["persistentVolumeClaim"].get("claimName", ""))
            pv = M.get(state, "PersistentVolume", "", (pvc or {}).get("spec", {}).get("volumeName") or "")
            data = (pv or {}).get("_files") or {}
            sub = (vm.get("subPath") or "").strip("/")
            for k, val in data.items():
                if not sub:
                    out[f"{mp}/{k}"] = val
                elif k == sub:
                    out[mp] = val
                elif k.startswith(sub + "/"):
                    out[f"{mp}/{k[len(sub) + 1:]}"] = val
        elif "emptyDir" in v:
            out[mp + "/"] = ""
    return out


def _app_outcome(state: dict, pod: dict, c: dict, defn: dict, env: dict) -> dict | None:
    """What the program does once started. None means it runs; otherwise a failed exit."""
    ns = M.ns_of(pod)
    log = []
    fail = None
    from . import k8s_openshift
    denied = k8s_openshift.root_error(state, pod, defn)
    if denied:
        log.extend(denied)
        fail = {"code": 1, "reason": "Error"}
    for var in defn.get("env_required") or []:
        if var not in env or env[var] == "":
            log.append(f"FATAL config: required environment variable {var} is not set")
            fail = fail or {"code": 1, "reason": "Error"}
    # A built image whose own command cannot keep running; a pod that overrides the command is judged on its own.
    startup = defn.get("startup_error")
    if fail is None and startup and not c.get("command") and not c.get("args"):
        log.extend(startup.get("log") or [])
        fail = {"code": startup.get("code", 1), "reason": "Completed" if startup.get("code") == 0 else "Error"}
    if fail is None:
        for var, port in (defn.get("env_service") or {}).items():
            val = env.get(var, "")
            target = N.resolve_service_name(state, val, ns) if N.cluster_dns_serving(state) else None
            if target is None:
                log.append(f"FATAL cannot connect to {var}={val}: dial tcp: lookup {val} on 10.96.0.10:53: no such host")
                fail = {"code": 1, "reason": "Error"}
                break
    if fail is None:
        files = mounted_files(state, pod, c)
        for path in defn.get("files_required") or []:
            if path not in files:
                log.append(f"FATAL config: open {path}: no such file or directory")
                fail = {"code": 1, "reason": "Error"}
                break
    if fail is None:
        files = mounted_files(state, pod, c)
        for path, kind in (defn.get("config_validators") or {}).items():
            if path in files:
                from . import k8s_ctl_ext as X
                msgs = X.validate_config(kind, files[path], path)
                if msgs:
                    log += msgs
                    fail = {"code": 1, "reason": "Error"}
                    break
    if fail is None:
        for var, port in (defn.get("env_connect") or {}).items():
            from . import k8s_ctl_ext as X
            host = env.get(var, "")
            ok, why = X._tcp(state, pod, host, int(port))
            if not ok:
                log.append(f"FATAL cannot connect to {var}={host}:{port}: dial tcp: connect: connection refused" if "refused" in why or True else why)
                fail = {"code": 1, "reason": "Error"}
                break
    if fail is None:
        for var, (sname, skey) in (defn.get("env_match_secret") or {}).items():
            sec = M.get(state, "Secret", defn.get("secret_ns", ns), sname)
            want = M.unb64(((sec or {}).get("data") or {}).get(skey, "")) if sec else None
            if want is not None and env.get(var) != want:
                log.append(f'FATAL password authentication failed for user "{defn.get("db_user", "app")}" (host {env.get("DB_HOST", "postgres")}): FATAL:  password authentication failed')
                fail = {"code": 1, "reason": "Error"}
                break
    if fail is None:
        ro = ((c.get("securityContext") or {}).get("readOnlyRootFilesystem")) or False
        if ro:
            mounts = {vm["mountPath"].rstrip("/"): vm["name"] for vm in c.get("volumeMounts") or []}
            vols = {v["name"]: v for v in pod["spec"].get("volumes") or []}
            for path in defn.get("writable_paths") or []:
                ok = any(path == mp or path.startswith(mp + "/") for mp, vn in mounts.items() if "emptyDir" in vols.get(vn, {}) or "persistentVolumeClaim" in vols.get(vn, {}))
                if not ok:
                    log.append(f"FATAL cannot start: mkdir {path}: read-only file system")
                    fail = {"code": 1, "reason": "Error"}
                    break
    if fail is None:
        sa = f"system:serviceaccount:{ns}:{pod['spec'].get('serviceAccountName', 'default')}"
        for verb, resource in defn.get("rbac") or []:
            if not N.can_i(state, sa, verb, resource, ns):
                log.append(f'ERROR {resource} is forbidden: User "{sa}" cannot {verb} resource "{resource}" in API group "" in the namespace "{ns}"')
                fail = {"code": 1, "reason": "Error"}
                break
    if fail is None:
        mem_limit = M.parse_mem(((c.get("resources") or {}).get("limits") or {}).get("memory"))
        if mem_limit and defn.get("mem_mb") and mem_limit < defn["mem_mb"] * 1024 * 1024:
            return {"code": 137, "reason": "OOMKilled", "log": [defn.get("log_start", "starting"), f"allocating working set ({defn['mem_mb']} MiB)..."],
                    "message": ""}
    if fail:
        fail["log"] = log
        fail["message"] = ""
        return fail
    return _program_outcome(state, pod, c, defn, env)


def _program_outcome(state: dict, pod: dict, c: dict, defn: dict, env: dict) -> dict | None:
    """The two kinds of container that do more than their image contract: a simulated AI workload, and a Python
    application the learner built, which is started for real in the coding sandbox. A pod that sets its own command runs
    that instead, so neither applies."""
    if c.get("command"):
        return None
    if defn.get("workload"):
        from . import k8s_aiwork
        result = k8s_aiwork.outcome(state, pod, c, defn, env)
        pod["_worklog"] = result["log"]
        return result["fail"]
    if c.get("args"):
        return None
    from . import k8s_apprun
    content = k8s_apprun.content_of(state, pod, defn)
    if content is None:
        return None
    fail, log, endpoints = k8s_apprun.start(state, pod, c, content, int(defn.get("listen", 0)))
    if fail:
        return {**fail, "log": log}
    pod["_worklog"], pod["_endpoints"] = log, endpoints
    return None


def _port_of(c: dict, port: Any) -> int | None:
    if isinstance(port, int):
        return port
    if isinstance(port, str) and port.isdigit():
        return int(port)
    for p in c.get("ports") or []:
        if p.get("name") == port:
            return int(p.get("containerPort"))
    return None


def probe_check(defn: dict, c: dict, probe: dict, ip: str) -> tuple[bool, str]:
    hg, tcp = probe.get("httpGet"), probe.get("tcpSocket")
    if hg is not None:
        port = _port_of(c, hg.get("port"))
        path = hg.get("path", "/")
        if port is None or port != defn.get("listen"):
            return False, f'Get "http://{ip}:{port if port is not None else hg.get("port")}{path}": dial tcp {ip}:{port if port is not None else hg.get("port")}: connect: connection refused'
        code = (defn.get("endpoints") or {"/": 200}).get(path, 404)
        if 200 <= code < 400:
            return True, ""
        return False, f"HTTP probe failed with statuscode: {code}"
    if tcp is not None:
        port = _port_of(c, tcp.get("port"))
        if port != defn.get("listen"):
            return False, f"dial tcp {ip}:{port if port is not None else tcp.get('port')}: connect: connection refused"
        return True, ""
    return True, ""


def _lost_gpu_status(state: dict, pod: dict) -> None:
    """A GPU the pod holds is gone. Kubernetes does not evict the pod: the program in the container dies on its next GPU
    call, and the kubelet restarts it in place (or, with restartPolicy Never, the pod has failed)."""
    spec = pod["spec"]
    since = pod.setdefault("_gpu_lost_at", int(state.get("clock", 0)))
    last = {"terminated": {"reason": "Error", "exitCode": 139}}
    final = spec.get("restartPolicy") == "Never"
    old = {c["name"]: c for c in (pod.get("status") or {}).get("containerStatuses") or []}
    statuses = []
    for c in spec.get("containers") or []:
        count = (old.get(c["name"]) or {}).get("restartCount", 0)
        if not final:
            count = max(count, pod.get("_gpu_restarts_before", count) + 1 + min(20, (int(state.get("clock", 0)) - since) // 300))
        statuses.append({"name": c["name"], "image": c["image"], "ready": False, "started": False, "restartCount": count,
                         "state": last if final else {"waiting": {"reason": "CrashLoopBackOff",
                                                                  "message": "back-off restarting failed container"}},
                         "lastState": {} if final else last})
    pod.setdefault("_gpu_restarts_before", (old.get((spec.get("containers") or [{}])[0].get("name")) or {}).get("restartCount", 0))
    pod["status"] = {**(pod.get("status") or {}), "phase": "Failed" if final else "Running", "containerStatuses": statuses,
                     "conditions": [{"type": "PodScheduled", "status": "True"}, {"type": "Initialized", "status": "True"},
                                    {"type": "ContainersReady", "status": "False"}, {"type": "Ready", "status": "False"}]}
    if final:
        pod["_evicted"] = True  # finished: not evaluated again
    else:
        A.record_event(state, pod, "Warning", "BackOff", f"Back-off restarting failed container in pod {M.name_of(pod)}", bump=False)


def _eval_pod(state: dict, pod: dict) -> None:
    if pod.get("_evicted"):
        return
    if pod.get("_gpu_lost") is not None and not pod["metadata"].get("deletionTimestamp"):
        _lost_gpu_status(state, pod)
        return
    spec = pod["spec"]
    md = pod["metadata"]
    ns, pname = M.ns_of(pod), M.name_of(pod)
    st: dict = {"phase": "Pending", "conditions": [], "containerStatuses": []}
    node_name = spec.get("nodeName")
    if not node_name:
        return
    node = M.get(state, "Node", "", node_name)
    base = [{"type": "PodScheduled", "status": "True"}, {"type": "Initialized", "status": "True"}]
    if node is None or md.get("deletionTimestamp"):
        st["phase"] = "Running"
        st["conditions"] = base + [{"type": "ContainersReady", "status": "False"}, {"type": "Ready", "status": "False"}]
        st["containerStatuses"] = [{"name": c["name"], "image": c["image"], "ready": False, "restartCount": 0, "started": False,
                                    "state": {"running": {}}} for c in spec.get("containers") or []]
        pod["status"] = st
        return
    ip = md.get("_ip", "10.244.0.9")
    st["hostIP"] = ((node.get("status") or {}).get("addresses") or [{}])[0].get("address", "10.0.0.1")
    st["podIP"] = ip
    st["podIPs"] = [{"ip": ip}]
    st["startTime"] = md.get("creationTimestamp")
    from . import k8s_kwok
    if k8s_kwok.is_fake(node):  # KWOK reports the pod running (a Job's pod succeeded) without running anything
        job = (owner_ref(pod) or {}).get("kind") == "Job"
        st["phase"] = "Succeeded" if job else "Running"
        st["conditions"] = base + [{"type": "ContainersReady", "status": str(not job)}, {"type": "Ready", "status": str(not job)}]
        state_now = ({"terminated": {"reason": "Completed", "exitCode": 0}} if job
                     else {"running": {"startedAt": md.get("creationTimestamp")}})
        st["containerStatuses"] = [{"name": c["name"], "image": c["image"], "ready": not job, "restartCount": 0, "started": not job,
                                    "state": dict(state_now), "lastState": {}} for c in spec.get("containers") or []]
        pod["status"] = st
        return
    from . import k8s_gpu
    step = k8s_gpu.waiting_for_driver(state, pod, node)
    if step:  # the Operator's validator loops in an init container until the driver (or toolkit) is there
        st["phase"] = "Pending"
        st["conditions"] = [{"type": "PodScheduled", "status": "True"}, {"type": "Initialized", "status": "False", "reason": "ContainersNotInitialized"},
                            {"type": "ContainersReady", "status": "False"}, {"type": "Ready", "status": "False"}]
        st["initContainerStatuses"] = [{"name": (spec.get("initContainers") or [{"name": step}])[0]["name"], "image": spec["containers"][0]["image"], "ready": False, "restartCount": 0,
                                        "started": True, "state": {"running": {"startedAt": md.get("creationTimestamp")}}, "lastState": {}}]
        st["containerStatuses"] = [{"name": c["name"], "image": c["image"], "ready": False, "restartCount": 0, "started": False,
                                    "state": {"waiting": {"reason": "PodInitializing"}}, "lastState": {}} for c in spec.get("containers") or []]
        pod["status"] = st
        return
    from . import k8s_sched
    broken = k8s_sched.sandbox_error(state, pod, node)
    if broken:
        st["phase"] = "Pending"
        st["conditions"] = [{"type": "PodScheduled", "status": "True"}, {"type": "Initialized", "status": "True"},
                            {"type": "ContainersReady", "status": "False"}, {"type": "Ready", "status": "False"}]
        st["containerStatuses"] = [{"name": c["name"], "image": c["image"], "ready": False, "restartCount": 0, "started": False,
                                    "state": {"waiting": {"reason": "ContainerCreating"}}, "lastState": {}} for c in spec.get("containers") or []]
        pod["status"] = st
        _event_once(state, pod, "Warning", "FailedCreatePodSandBox", broken, bump=False)
        return
    restarts_default = 7 if pod.get("_aged") else 2
    ts_now = A.iso(int(state.get("clock", 0)) - 30)
    verr = _volume_errors(state, pod)
    statuses = []
    ready_all = True
    any_started = False
    frozen = pod.setdefault("_frozen", {})
    init_sts: list[dict] = []
    init_blocked = False
    if spec.get("initContainers") and not verr:
        init_sts, init_blocked = _eval_inits(state, pod, ns, ip, int(restarts_default), ts_now)
    if spec.get("initContainers"):
        st["initContainerStatuses"] = init_sts
    rtc = spec.get("restartPolicy", "Always") in ("Never", "OnFailure")
    for c in spec.get("containers") or []:
        if init_blocked:
            statuses.append({"name": c["name"], "image": c["image"], "imageID": "", "ready": False, "restartCount": 0, "started": False,
                             "state": {"waiting": {"reason": "PodInitializing"}}, "lastState": {}})
            ready_all = False
            continue
        sig = json.dumps([c["image"], c.get("command"), c.get("args")], sort_keys=True)
        prior = frozen.get(c["name"])
        if prior and prior["sig"] == sig and not verr:
            # a container that is already running is not re-created: later changes elsewhere do not restart it
            statuses.append(prior["cs"])
            ready_all = ready_all and bool(prior["cs"].get("ready"))
            any_started = True
            continue
        cs = {"name": c["name"], "image": c["image"], "imageID": "", "ready": False, "restartCount": 0, "started": False,
              "state": {}, "lastState": {}}
        log: list[str] = []
        prev_log: list[str] = []
        if verr:
            cs["state"] = {"waiting": {"reason": "ContainerCreating"}}
            _event_once(state, pod, "Warning", "FailedMount", verr[0])
            _event_once(state, pod, "Warning", "FailedMount",
                        f'Unable to attach or mount volumes: unmounted volumes=[{", ".join(_vol_name(e) for e in verr)}], unattached volumes=[...]: timed out waiting for the condition')
            statuses.append(cs)
            ready_all = False
            continue
        # pull
        perr = pull_check(state, pod, c["image"])
        missing_ps = [r["name"] for r in spec.get("imagePullSecrets") or [] if M.get(state, "Secret", ns, r.get("name", "")) is None]
        if missing_ps:
            _event_once(state, pod, "Warning", "FailedToRetrieveImagePullSecret",
                        f"Unable to retrieve some image pull secrets ({', '.join(missing_ps)}); attempting to pull the image may not succeed.")
        if perr:
            cs["state"] = {"waiting": {"reason": "ImagePullBackOff", "message": f'Back-off pulling image "{c["image"]}"'}}
            _event_once(state, pod, "Normal", "Pulling", f'Pulling image "{c["image"]}"')
            _event_once(state, pod, "Warning", "Failed", f'Failed to pull image "{c["image"]}": {perr}')
            _event_once(state, pod, "Warning", "Failed", "Error: ErrImagePull")
            _event_once(state, pod, "Normal", "BackOff", f'Back-off pulling image "{c["image"]}"')
            _event_once(state, pod, "Warning", "Failed", "Error: ImagePullBackOff")
            statuses.append(cs)
            ready_all = False
            continue
        _, _, defn = M.lookup_image(state, c["image"])
        defn = defn or {}
        cs["imageID"] = _image_id(pod, c["image"], defn)
        healthy_path = not (c.get("startupProbe") or c.get("livenessProbe") or c.get("readinessProbe")) or True
        _event_once(state, pod, "Normal", "Pulling", f'Pulling image "{c["image"]}"', bump=False)
        _event_once(state, pod, "Normal", "Pulled", f'Successfully pulled image "{c["image"]}" in 1.2s', bump=False)
        env: dict[str, str] = {}
        cerr = _env_value(state, ns, c, env)
        if cerr:
            cs["state"] = {"waiting": {"reason": cerr[0], "message": cerr[1]}}
            _event_once(state, pod, "Warning", "Failed", f"Error: {cerr[1]}")
            statuses.append(cs)
            ready_all = False
            continue
        cmd = list(c.get("command") or defn.get("entrypoint") or [])
        prog = _command_binary(cmd)
        restarts = int(restarts_default)
        if prog and not _binary_exists(defn, prog) and not k8s_gpu.injected(state, pod, prog):
            msg = (f'failed to create containerd task: failed to create shim task: OCI runtime create failed: runc create failed: unable to start '
                   f'container process: exec: "{prog}": executable file not found in $PATH: unknown')
            cs.update(restartCount=restarts, state={"waiting": {"reason": "CrashLoopBackOff", "message": f"back-off 5m0s restarting failed container={c['name']} pod={pname}_{ns}"}},
                      lastState={"terminated": {"exitCode": 128, "reason": "StartError", "message": msg, "startedAt": ts_now,
                                                "finishedAt": ts_now}})
            _event_once(state, pod, "Normal", "Created", f"Created container {c['name']}")
            _event_once(state, pod, "Warning", "Failed", f"Error: failed to create containerd task: {msg.split('failed to create containerd task: ')[-1]}")
            _event_once(state, pod, "Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {pname}_{ns}")
            cs["_logs"] = []
            statuses.append(cs)
            ready_all = False
            any_started = True
            continue
        pod.pop("_worklog", None)
        pod.pop("_endpoints", None)
        fail = _app_outcome(state, pod, c, defn, env)
        if pod.get("_endpoints"):
            # probes hit what the program really answered when it was started
            defn = dict(defn, endpoints={**(defn.get("endpoints") or {}), **pod["_endpoints"]})
        if fail:
            cs.update(restartCount=restarts, state={"waiting": {"reason": "CrashLoopBackOff", "message": f"back-off 5m0s restarting failed container={c['name']} pod={pname}_{ns}"}},
                      lastState={"terminated": {"exitCode": fail["code"], "reason": fail["reason"], "startedAt": ts_now,
                                                "finishedAt": ts_now}})
            cs["_logs"] = list(fail.get("log") or [])
            _event_once(state, pod, "Normal", "Created", f"Created container {c['name']}")
            _event_once(state, pod, "Normal", "Started", f"Started container {c['name']}")
            _event_once(state, pod, "Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {pname}_{ns}")
            statuses.append(cs)
            ready_all = False
            any_started = True
            continue
        # it runs; probes decide whether the kubelet keeps it
        startup = int(defn.get("startup_seconds", 0))
        killed = None
        sp, lp, rp = c.get("startupProbe"), c.get("livenessProbe"), c.get("readinessProbe")
        if sp:
            window = sp.get("initialDelaySeconds", 0) + sp.get("failureThreshold", 3) * sp.get("periodSeconds", 10)
            ok, why = probe_check(defn, c, sp, ip)
            if not ok:
                killed = ("Startup", why)
            elif window < startup:
                killed = ("Startup", f'Get "http://{ip}:{defn.get("listen")}/": dial tcp {ip}:{defn.get("listen")}: connect: connection refused')
        if killed is None and lp:
            ok, why = probe_check(defn, c, lp, ip)
            if not ok:
                killed = ("Liveness", why)
            elif not sp:
                window = lp.get("initialDelaySeconds", 0) + lp.get("failureThreshold", 3) * lp.get("periodSeconds", 10)
                if window < startup:
                    killed = ("Liveness", f'Get "http://{ip}:{defn.get("listen")}{(lp.get("httpGet") or {}).get("path", "/")}": dial tcp {ip}:{defn.get("listen")}: connect: connection refused')
        if killed:
            kind, why = killed
            cs.update(restartCount=restarts, state={"waiting": {"reason": "CrashLoopBackOff", "message": f"back-off 5m0s restarting failed container={c['name']} pod={pname}_{ns}"}},
                      lastState={"terminated": {"exitCode": 137, "reason": "Error", "startedAt": ts_now, "finishedAt": ts_now}})
            cs["_logs"] = [defn.get("log_start", "starting"), "received SIGTERM, shutting down"]
            _event_once(state, pod, "Warning", "Unhealthy", f"{kind} probe failed: {why}")
            _event_once(state, pod, "Normal", "Killing", f"Container {c['name']} failed {kind.lower()} probe, will be restarted")
            _event_once(state, pod, "Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {pname}_{ns}")
            statuses.append(cs)
            ready_all = False
            any_started = True
            continue
        ready = True
        if rp:
            ok, why = probe_check(defn, c, rp, ip)
            if not ok:
                ready = False
                _event_once(state, pod, "Warning", "Unhealthy", f"Readiness probe failed: {why}")
        if rtc:
            from . import k8s_ctl_ext as X
            run = X.container_run(state, pod, c, defn)
            pod["_run"] = {"seconds": run.get("seconds", 0)}
            if run["kind"] != "running":
                okrun = run["kind"] == "completed"
                term = {"exitCode": int(run.get("code", 0)), "reason": "Completed" if okrun else "Error", "startedAt": ts_now, "finishedAt": ts_now}
                if okrun or spec.get("restartPolicy") == "Never":
                    cs.update(ready=False, started=False, restartCount=0, state={"terminated": term})
                else:
                    cs.update(ready=False, restartCount=restarts, state={"waiting": {"reason": "CrashLoopBackOff", "message": f"back-off 5m0s restarting failed container={c['name']} pod={pname}_{ns}"}},
                              lastState={"terminated": term})
                    _event_once(state, pod, "Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {pname}_{ns}")
                cs["_logs"] = list(run.get("log") or [])
                if okrun or spec.get("restartPolicy") == "Never":
                    frozen[c["name"]] = {"sig": sig, "cs": cs}
                _event_once(state, pod, "Normal", "Created", f"Created container {c['name']}", bump=False)
                _event_once(state, pod, "Normal", "Started", f"Started container {c['name']}", bump=False)
                statuses.append(cs)
                ready_all = False
                any_started = True
                continue
        cs.update(ready=ready, started=True, restartCount=0, state={"running": {"startedAt": md.get("creationTimestamp")}})
        frozen[c["name"]] = {"sig": sig, "cs": cs}
        cs["_logs"] = pod.get("_worklog") or [defn.get("log_start", "starting"), *defn.get("log_lines", [])]
        _event_once(state, pod, "Normal", "Created", f"Created container {c['name']}", bump=False)
        _event_once(state, pod, "Normal", "Started", f"Started container {c['name']}", bump=False)
        ready_all = ready_all and ready
        any_started = True
        statuses.append(cs)
    if spec.get("restartPolicy") == "Never":
        for cs_ in statuses:
            w = (cs_.get("state") or {}).get("waiting") or {}
            lt = (cs_.get("lastState") or {}).get("terminated")
            if w.get("reason") == "CrashLoopBackOff" and lt:
                cs_["state"], cs_["lastState"], cs_["restartCount"] = {"terminated": dict(lt)}, {}, 0
    st["containerStatuses"] = statuses
    st["phase"] = "Running" if any_started else "Pending"
    if statuses and all("terminated" in (c_.get("state") or {}) for c_ in statuses) and any_started:
        st["phase"] = "Succeeded" if all(int(c_["state"]["terminated"].get("exitCode", 1)) == 0 for c_ in statuses) else "Failed"
    if init_blocked and spec.get("restartPolicy") == "Never":
        bad = next((c_ for c_ in init_sts if (c_.get("lastState") or {}).get("terminated")), None)
        if bad is not None:
            bad["state"], bad["lastState"], bad["restartCount"] = {"terminated": dict(bad["lastState"]["terminated"])}, {}, 0
            st["phase"] = "Failed"
    ready_pod = ready_all and bool(statuses) and not init_blocked
    st["conditions"] = base + [
        {"type": "ContainersReady", "status": "True" if ready_pod else "False"},
        {"type": "Ready", "status": "True" if ready_pod else "False"},
    ]
    if not any_started:
        st["conditions"][1] = {"type": "Initialized", "status": "False", "reason": "ContainersNotInitialized"} if init_blocked else {"type": "Initialized", "status": "True"}
    if st["phase"] in ("Succeeded", "Failed"):
        st["conditions"] = [c_ if c_["type"] != "Ready" else {"type": "Ready", "status": "False", "reason": "PodCompleted"} for c_ in st["conditions"]]
    pod["status"] = st


def _eval_inits(state: dict, pod: dict, ns: str, ip: str, restarts: int, ts_now: str) -> tuple[list[dict], bool]:
    """Run the init containers in order. Returns (statuses, blocked): blocked while one is waiting, running or failing."""
    from . import k8s_ctl_ext as X
    from . import k8s_gpu
    spec, pname = pod["spec"], M.name_of(pod)
    frozen = pod.setdefault("_frozen_init", {})
    out: list[dict] = []
    for c in spec.get("initContainers") or []:
        sig = json.dumps([c["image"], c.get("command"), c.get("args")], sort_keys=True)
        prior = frozen.get(c["name"])
        if prior and prior["sig"] == sig:
            out.append(prior["cs"])
            continue
        cs = {"name": c["name"], "image": c["image"], "imageID": "", "ready": False, "restartCount": 0, "started": False, "state": {}, "lastState": {}}
        perr = pull_check(state, pod, c["image"])
        if perr:
            cs["state"] = {"waiting": {"reason": "ImagePullBackOff", "message": f'Back-off pulling image "{c["image"]}"'}}
            _event_once(state, pod, "Warning", "Failed", f'Failed to pull image "{c["image"]}": {perr}')
            _event_once(state, pod, "Warning", "Failed", "Error: ImagePullBackOff")
            out.append(cs)
            return out, True
        _, _, defn = M.lookup_image(state, c["image"])
        defn = defn or {}
        cs["imageID"] = _image_id(pod, c["image"], defn)
        env: dict[str, str] = {}
        cerr = _env_value(state, ns, c, env)
        if cerr:
            cs["state"] = {"waiting": {"reason": cerr[0], "message": cerr[1]}}
            _event_once(state, pod, "Warning", "Failed", f"Error: {cerr[1]}")
            out.append(cs)
            return out, True
        cmd = list(c.get("command") or defn.get("entrypoint") or [])
        prog = _command_binary(cmd)
        crash = {"waiting": {"reason": "CrashLoopBackOff", "message": f"back-off 5m0s restarting failed container={c['name']} pod={pname}_{ns}"}}
        if prog and not _binary_exists(defn, prog) and not k8s_gpu.injected(state, pod, prog):
            msg = (f'failed to create containerd task: failed to create shim task: OCI runtime create failed: runc create failed: unable to start '
                   f'container process: exec: "{prog}": executable file not found in $PATH: unknown')
            cs.update(restartCount=restarts, state=crash, lastState={"terminated": {"exitCode": 128, "reason": "StartError", "message": msg, "startedAt": ts_now, "finishedAt": ts_now}})
            _event_once(state, pod, "Warning", "Failed", f"Error: {msg.split('failed to create containerd task: ')[-1]}")
            cs["_logs"] = []
            out.append(cs)
            return out, True
        fail = _app_outcome(state, pod, c, defn, env)
        if fail:
            cs.update(restartCount=restarts, state=crash, lastState={"terminated": {"exitCode": fail["code"], "reason": fail["reason"], "startedAt": ts_now, "finishedAt": ts_now}})
            cs["_logs"] = list(fail.get("log") or [])
            _event_once(state, pod, "Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {pname}_{ns}")
            out.append(cs)
            return out, True
        run = X.container_run(state, pod, c, defn)
        cs["_logs"] = list(run.get("log") or [])
        _event_once(state, pod, "Normal", "Pulled", f'Successfully pulled image "{c["image"]}" in 1.2s', bump=False)
        _event_once(state, pod, "Normal", "Created", f"Created container {c['name']}", bump=False)
        _event_once(state, pod, "Normal", "Started", f"Started container {c['name']}", bump=False)
        if run["kind"] == "running":
            cs.update(started=True, state={"running": {"startedAt": pod["metadata"].get("creationTimestamp")}})
            out.append(cs)
            return out, True
        term = {"exitCode": int(run.get("code", 0)), "reason": "Completed" if run["kind"] == "completed" else "Error", "startedAt": ts_now, "finishedAt": ts_now}
        if run["kind"] == "failed":
            cs.update(restartCount=restarts, state=crash, lastState={"terminated": term})
            _event_once(state, pod, "Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {pname}_{ns}")
            out.append(cs)
            return out, True
        cs.update(ready=True, state={"terminated": term})
        frozen[c["name"]] = {"sig": sig, "cs": cs}
        out.append(cs)
    return out, False


def _vol_name(err: str) -> str:
    import re
    m = re.search(r'volume "([^"]+)"', err)
    return m.group(1) if m else "?"


def _event_once(state: dict, pod: dict, etype: str, reason: str, message: str, bump: bool = True) -> None:
    A.record_event(state, pod, etype, reason, message, bump=bump)


def _kubelet(state: dict) -> None:
    for pod in M.objs(state, "Pod").values():
        if pod["spec"].get("nodeName"):
            _eval_pod(state, pod)


# --------------------------------------------------------------------------- endpoints and status

def pod_port_for(pod: dict, target: Any) -> int | None:
    for c in pod["spec"].get("containers") or []:
        p = _port_of(c, target)
        if p is not None and (isinstance(target, int) or str(target).isdigit()):
            return p
        if p is not None:
            return p
    return None


def manual_endpoints(state: dict, svc: dict) -> list[dict]:
    """A Service without a selector sends traffic to the addresses in the Endpoints object of the same name."""
    ep = M.get(state, "Endpoints", M.ns_of(svc), M.name_of(svc))
    if ep is None or (ep["metadata"].get("annotations") or {}).get("_generated"):
        return []
    out = []
    for sub in ep.get("subsets") or []:
        for a in sub.get("addresses") or []:
            ports = []
            for sp in svc["spec"].get("ports") or []:
                hit = next((x for x in sub.get("ports") or [] if (x.get("name") or "") == (sp.get("name") or "")), None)
                if hit is not None:
                    ports.append({"name": sp.get("name"), "port": int(hit["port"]), "protocol": hit.get("protocol", "TCP"), "servicePort": sp.get("port")})
            out.append({"pod": None, "ip": a.get("ip"), "ready": True, "ports": ports, "external": True})
    return out


def service_endpoints(state: dict, svc: dict) -> list[dict]:
    """[{pod, ip, ready, ports:[{name, port}]}] for a Service with a selector (or user-managed Endpoints without one)."""
    sel = (svc["spec"] or {}).get("selector")
    if not sel:
        return manual_endpoints(state, svc)
    out = []
    for pod in M.listing(state, "Pod", M.ns_of(svc)):
        if is_terminating(pod) or not pod["spec"].get("nodeName") or (pod.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        if not M.sel_match(sel, M.labels_of(pod)):
            continue
        ports = []
        for sp in svc["spec"].get("ports") or []:
            tp = sp.get("targetPort", sp.get("port"))
            port = tp if isinstance(tp, int) else pod_port_for(pod, tp)
            if port is not None:
                ports.append({"name": sp.get("name"), "port": int(port), "protocol": sp.get("protocol", "TCP"), "servicePort": sp.get("port")})
        out.append({"pod": pod, "ip": pod["metadata"].get("_ip"), "ready": pod_ready(pod), "ports": ports})
    return out


def _endpoints(state: dict) -> None:
    for svc in M.listing(state, "Service"):
        sel = (svc["spec"] or {}).get("selector")
        if not sel:
            continue
        eps = service_endpoints(state, svc)
        ready = [e for e in eps if e["ready"]]
        notready = [e for e in eps if not e["ready"]]
        subset = {}
        if ready or notready:
            ports = (ready or notready)[0]["ports"] if (ready or notready) else []
            subset = {"addresses": [{"ip": e["ip"], "nodeName": e["pod"]["spec"].get("nodeName"),
                                     "targetRef": {"kind": "Pod", "namespace": M.ns_of(e["pod"]), "name": M.name_of(e["pod"])}} for e in ready],
                      "notReadyAddresses": [{"ip": e["ip"], "nodeName": e["pod"]["spec"].get("nodeName"),
                                             "targetRef": {"kind": "Pod", "namespace": M.ns_of(e["pod"]), "name": M.name_of(e["pod"])}} for e in notready],
                      "ports": [{"name": p["name"], "port": p["port"], "protocol": p["protocol"]} for p in ports]}
            subset = {k: v for k, v in subset.items() if v or k == "ports"}
        ep = {"apiVersion": "v1", "kind": "Endpoints",
              "metadata": {"name": M.name_of(svc), "namespace": M.ns_of(svc), "annotations": {"_generated": "1"},
                           "labels": dict(M.labels_of(svc)), "uid": svc["metadata"].get("uid", ""), "_t": svc["metadata"].get("_t", 0),
                           "creationTimestamp": svc["metadata"].get("creationTimestamp")},
              "subsets": [subset] if subset else []}
        M.objs(state, "Endpoints")[M.key("Endpoints", M.ns_of(svc), M.name_of(svc))] = ep


def _statuses(state: dict) -> None:
    for rs in M.listing(state, "ReplicaSet"):
        pods = [p for p in _rs_pods(state, rs) if not is_terminating(p) and (p.get("status") or {}).get("phase") not in ("Succeeded", "Failed")]
        rs["status"] = {**{k: v for k, v in (rs.get("status") or {}).items() if k.startswith("_")},
                        "replicas": len(pods), "fullyLabeledReplicas": len(pods),
                        "readyReplicas": sum(1 for p in pods if pod_ready(p)),
                        "availableReplicas": sum(1 for p in pods if pod_ready(p)), "observedGeneration": rs["metadata"].get("generation", 1)}
    for dep in M.listing(state, "Deployment"):
        ns = M.ns_of(dep)
        spec = dep["spec"]
        rss = [r for r in M.listing(state, "ReplicaSet", ns) if _is_owned(r, dep)]
        key = _canon_template(spec["template"])
        new_rs = next((r for r in rss if _canon_template(r["spec"]["template"]) == key), None)
        desired = int(spec.get("replicas", 1))
        replicas = sum(r["status"].get("replicas", 0) for r in rss)
        ready = sum(r["status"].get("readyReplicas", 0) for r in rss)
        updated = new_rs["status"].get("replicas", 0) if new_rs else 0
        unavailable = max(0, desired - ready)
        ru = (spec.get("strategy") or {}).get("rollingUpdate") or {}
        unavail_allowed = _int_or_percent(ru.get("maxUnavailable", "25%"), desired, False) if (spec.get("strategy") or {}).get("type") != "Recreate" else 0
        complete = bool(new_rs) and updated == desired and replicas == desired and ready == desired
        failure = next((r["status"].get("_failedCreate") for r in rss if r["status"].get("_failedCreate")), None)
        lw = state.setdefault("lowwater", {})
        lwkey = f"{ns}/{M.name_of(dep)}"
        lw[lwkey] = ready if (lwkey not in lw or state.get("_setup")) else min(lw[lwkey], ready)
        st = {"observedGeneration": dep["metadata"].get("generation", 1), "replicas": replicas, "updatedReplicas": updated,
              "readyReplicas": ready, "availableReplicas": ready}
        if unavailable:
            st["unavailableReplicas"] = unavailable
        conds = [{"type": "Available", "status": "True" if ready >= desired - unavail_allowed else "False",
                  "reason": "MinimumReplicasAvailable" if ready >= desired - unavail_allowed else "MinimumReplicasUnavailable",
                  "message": "Deployment has minimum availability." if ready >= desired - unavail_allowed else "Deployment does not have minimum availability."}]
        if complete:
            conds.append({"type": "Progressing", "status": "True", "reason": "NewReplicaSetAvailable",
                          "message": f'ReplicaSet "{M.name_of(new_rs)}" has successfully progressed.'})
        else:
            conds.append({"type": "Progressing", "status": "False", "reason": "ProgressDeadlineExceeded",
                          "message": f'ReplicaSet "{M.name_of(new_rs) if new_rs else name_of_dep(dep)}" has timed out progressing.'})
        if failure:
            conds.append({"type": "ReplicaFailure", "status": "True", "reason": "FailedCreate", "message": failure})
        st["conditions"] = conds
        dep["status"] = st
    for pdb in M.listing(state, "PodDisruptionBudget"):
        pods = [p for p in M.listing(state, "Pod", M.ns_of(pdb)) if M.sel_match(pdb["spec"].get("selector"), M.labels_of(p)) and not is_terminating(p)]
        expected = len(pods)
        owners = {(owner_ref(p) or {}).get("name") for p in pods}
        if len(owners) == 1 and pods:
            rs = M.get(state, "ReplicaSet", M.ns_of(pdb), next(iter(owners)))
            if rs is not None:
                r = owner_ref(rs)
                dep = M.get(state, "Deployment", M.ns_of(pdb), r["name"]) if r else None
                if dep is not None:
                    expected = int(dep["spec"].get("replicas", 1))
        healthy = sum(1 for p in pods if pod_ready(p))
        spec = pdb["spec"]
        if "minAvailable" in spec:
            desired_healthy = _int_or_percent(spec["minAvailable"], expected, True)
        else:
            desired_healthy = expected - _int_or_percent(spec.get("maxUnavailable", 1), expected, False)
        pdb["status"] = {"currentHealthy": healthy, "desiredHealthy": desired_healthy, "expectedPods": expected,
                         "disruptionsAllowed": max(0, healthy - desired_healthy)}


def _misc_status(state: dict) -> None:
    for ds in M.listing(state, "DaemonSet"):
        pods = [p for p in M.listing(state, "Pod", M.ns_of(ds)) if _is_owned(p, ds)]
        ready = sum(1 for p in pods if pod_ready(p))
        from . import k8s_ctl_ext as X
        rev = X.ds_revision(ds)
        upd = sum(1 for p in pods if M.labels_of(p).get("controller-revision-hash") == rev)
        ds["status"] = {"currentNumberScheduled": len(pods), "desiredNumberScheduled": len(pods), "numberReady": ready,
                        "numberAvailable": ready, "updatedNumberScheduled": upd, "numberMisscheduled": 0}
    for i, svc in enumerate(M.listing(state, "Service")):
        if svc["spec"].get("type") == "LoadBalancer":
            st = svc.setdefault("status", {})
            if not (st.get("loadBalancer") or {}).get("ingress"):
                offset = 50 + len([x for x in M.listing(state, 'Service') if x['spec'].get('type') == 'LoadBalancer' and M.name_of(x) < M.name_of(svc)])
                if state.get("workspace"):  # services come and go there: take the first address nobody holds
                    used = {i.get("ip") for x in M.listing(state, "Service") for i in ((x.get("status") or {}).get("loadBalancer") or {}).get("ingress") or []}
                    offset = next(n for n in range(50, 255) if f"203.0.113.{n}" not in used)
                st["loadBalancer"] = {"ingress": [{"ip": f"203.0.113.{offset}"}]}
    lb = None
    for svc in M.listing(state, "Service", "ingress-nginx"):
        ing = ((svc.get("status") or {}).get("loadBalancer") or {}).get("ingress")
        if ing:
            lb = ing[0]["ip"]
    if lb:
        state.setdefault("external_dns", {})["_lb_ip"] = lb
    for ing in M.listing(state, "Ingress"):
        ing["status"] = {"loadBalancer": {"ingress": [{"ip": lb}]}} if lb and N.ingress_class_handled(state, ing) else {"loadBalancer": {}}
    k8s_gateway.sync(state, lb)
    for q in M.listing(state, "ResourceQuota"):
        ns = M.ns_of(q)
        active = [p for p in M.listing(state, "Pod", ns) if not is_terminating(p)]
        used = {"pods": str(len(active)), "requests.cpu": M.fmt_cpu(sum(pod_requests(p)[0] for p in active)),
                "requests.memory": M.fmt_mem(sum(pod_requests(p)[1] for p in active)) or "0",
                "limits.cpu": M.fmt_cpu(sum(pod_limits(p)[0] for p in active)), "limits.memory": M.fmt_mem(sum(pod_limits(p)[1] for p in active)) or "0"}
        hard = q["spec"].get("hard") or {}
        from . import k8s_gpu
        for k in hard:
            name = k.removeprefix("requests.")
            if k.startswith("requests.") and "/" in name:
                used[k] = str(sum(k8s_gpu.pod_requests(p).get(name, 0) for p in active
                                  if (p.get("status") or {}).get("phase") not in ("Succeeded", "Failed")))
        q["status"] = {"hard": dict(hard), "used": {k: used[k] for k in hard if k in used}}


def name_of_dep(dep: dict) -> str:
    return M.name_of(dep)


# --------------------------------------------------------------------------- driver

def _sig(state: dict) -> str:
    parts = []
    for p in M.objs(state, "Pod").values():
        parts.append((M.name_of(p), p["spec"].get("nodeName"), bool(p["metadata"].get("deletionTimestamp")), pod_ready(p),
                      json.dumps([c.get("state") for c in (p.get("status") or {}).get("containerStatuses") or []], sort_keys=True)))
    for r in M.objs(state, "ReplicaSet").values():
        parts.append((M.name_of(r), r["spec"].get("replicas")))
    parts.append(len(M.objs(state, "PersistentVolume")))
    parts.append([(M.name_of(s), (s.get("status") or {}).get("readyToUse")) for s in M.objs(state, "VolumeSnapshot").values()])
    from . import k8s_ctl_ext as X
    parts.append(X.signature(state))
    parts.append(json.dumps([(M.name_of(c), (c.get("status") or {}).get("phase")) for c in M.objs(state, "PersistentVolumeClaim").values()]))
    return json.dumps(parts, sort_keys=True, default=str)


def _service_accounts(state: dict) -> None:
    """Every namespace gets its `default` ServiceAccount from the controller, however the namespace was created."""
    from . import k8s_world
    k8s_world._namespace_defaults(state)


@M.scoped
def reconcile(state: dict) -> None:
    from . import k8s_ctl_ext as X
    from . import k8s_gpu, k8s_hami, k8s_kubeadm, k8s_ray
    if state.get("uninitialized"):
        return
    from . import k8s_sched
    k8s_sched.builtin_classes(state)
    scheduler_up = not k8s_kubeadm.component_problem(state, "kube-scheduler")
    controllers_up = not k8s_kubeadm.component_problem(state, "kube-controller-manager")
    for _ in range(60):
        before = _sig(state)
        _gc(state)
        _nodes(state)
        _pvc_binding(state)
        if controllers_up:
            k8s_sched.evict_noexecute(state)
            _service_accounts(state)
            _deployments(state)
            _replicasets(state)
            X.workloads(state)
            k8s_ray.sync(state)
        k8s_gpu.sync(state)
        k8s_hami.sync(state)
        if scheduler_up:
            _schedule(state)
        _pvc_binding(state)
        _snapshots(state)
        _kubelet(state)
        _statuses(state)
        X.statuses(state)
        k8s_ray.statuses(state)
        X.autoscalers(state)
        _endpoints(state)
        if controllers_up:
            _daemonsets(state)
        if _sig(state) == before:
            break
    _misc_status(state)
    if state.get("cloud"):
        from . import k8s_managed
        k8s_managed.autoscale(state)


def pods_of_deployment(state: dict, dep: dict) -> list[dict]:
    out = []
    for rs in M.listing(state, "ReplicaSet", M.ns_of(dep)):
        if _is_owned(rs, dep):
            out.extend(_rs_pods(state, rs))
    return out
