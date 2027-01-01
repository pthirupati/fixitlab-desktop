"""Table rendering for `kubectl get` and text rendering for `kubectl describe` over the graded Kubernetes model."""

from __future__ import annotations

import json
from typing import Any

from . import k8s_api as A
from . import k8s_crd
from . import k8s_openshift
from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N


def table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return ""
    cols = [headers] + rows
    widths = [max(len(str(r[i])) for r in cols) for i in range(len(headers))]
    lines = []
    for r in cols:
        parts = [str(r[i]).ljust(widths[i] + 3) if i < len(headers) - 1 else str(r[i]) for i in range(len(headers))]
        lines.append("".join(parts).rstrip())
    return "\n".join(lines)


# --------------------------------------------------------------------------- pod status like kubectl's STATUS column

def pod_status(pod: dict) -> str:
    if pod["metadata"].get("deletionTimestamp"):
        return "Terminating" if not pod["metadata"].get("_stuck") else "Terminating"
    st = pod.get("status") or {}
    if st.get("reason") and st.get("phase") == "Failed":
        return st["reason"]
    inits = st.get("initContainerStatuses") or []
    total = len(pod["spec"].get("initContainers") or [])
    for i, c in enumerate(inits):
        t = (c.get("state") or {}).get("terminated")
        if t and int(t.get("exitCode", 1)) == 0:
            continue
        if t:
            return "Init:" + (t.get("reason") or f"ExitCode:{t.get('exitCode')}")
        w = (c.get("state") or {}).get("waiting")
        if w and w.get("reason") and w["reason"] != "PodInitializing":
            return "Init:" + w["reason"]
        return f"Init:{i}/{total}"
    for c in st.get("containerStatuses") or []:
        w = (c.get("state") or {}).get("waiting")
        if w and w.get("reason"):
            return w["reason"]
        t = (c.get("state") or {}).get("terminated")
        if t and t.get("reason"):
            return t["reason"]
    if not pod["spec"].get("nodeName"):
        if any(c.get("reason") == "SchedulingGated" for c in st.get("conditions") or []):
            return "SchedulingGated"
        return "Pending"
    return st.get("phase", "Pending")


def job_status_word(j: dict) -> str:
    conds = {c.get("type"): c for c in (j.get("status") or {}).get("conditions") or []}
    if conds.get("Complete", {}).get("status") == "True":
        return "Complete"
    if conds.get("Failed", {}).get("status") == "True":
        return "Failed"
    if conds.get("Suspended", {}).get("status") == "True":
        return "Suspended"
    return "Running"


def job_duration(state: dict, j: dict) -> str:
    st = j.get("status") or {}
    if not st.get("startTime"):
        return ""
    start = int(j["metadata"].get("_t", 0))
    end = int(state.get("clock", 0))
    if st.get("completionTime"):
        end = min(end, start + 7 + 3 * int(st.get("succeeded", 1) or 1))
    return M.fmt_age(end - start)


def pod_ready_str(pod: dict) -> str:
    cs = (pod.get("status") or {}).get("containerStatuses") or []
    total = len(pod["spec"].get("containers") or [])
    return f"{sum(1 for c in cs if c.get('ready'))}/{total}"


def pod_restarts(pod: dict) -> int:
    return sum(int(c.get("restartCount", 0)) for c in (pod.get("status") or {}).get("containerStatuses") or [])


def _ports_str(svc: dict) -> str:
    out = []
    for p in svc["spec"].get("ports") or []:
        s = f'{p["port"]}/{p.get("protocol", "TCP")}'
        if p.get("nodePort"):
            s = f'{p["port"]}:{p["nodePort"]}/{p.get("protocol", "TCP")}'
        out.append(s)
    return ",".join(out) or "<none>"


def _sel_str(sel: Any) -> str:
    if not sel:
        return "<none>"
    if "matchLabels" in sel or "matchExpressions" in sel:
        parts = [f"{k}={v}" for k, v in (sel.get("matchLabels") or {}).items()]
        for ex in sel.get("matchExpressions") or []:
            parts.append(f"{ex['key']} {ex['operator'].lower()} ({','.join(ex.get('values') or [])})")
        return ",".join(parts) or "<none>"
    return ",".join(f"{k}={v}" for k, v in sel.items()) or "<none>"


def node_status_str(node: dict) -> str:
    ready = A.node_ready(node)
    s = "Ready" if ready else "NotReady"
    if node["spec"].get("unschedulable"):
        s += ",SchedulingDisabled"
    return s


def node_roles(node: dict) -> str:
    roles = [k.split("/", 1)[1] for k in M.labels_of(node) if k.startswith("node-role.kubernetes.io/")]
    return ",".join(sorted(roles)) or "<none>"


def _images(tpl_spec: dict) -> str:
    return ",".join(c["image"] for c in tpl_spec.get("containers") or [])


def _cnames(tpl_spec: dict) -> str:
    return ",".join(c["name"] for c in tpl_spec.get("containers") or [])


@M.scoped
def render_rows(state: dict, kind: str, items: list[dict], wide: bool, all_ns: bool) -> tuple[list[str], list[list[str]]]:
    if kind in M.custom_definitions() or kind in ("CustomResourceDefinition", "RuntimeClass", "Route", "SecurityContextConstraints"):
        if kind in ("Route", "SecurityContextConstraints"):
            H, R = k8s_openshift.columns(kind, items)
        elif kind == "CustomResourceDefinition":
            H, R = ["NAME", "CREATED AT"], [[M.name_of(o), o["metadata"].get("creationTimestamp", "")] for o in items]
        elif kind == "RuntimeClass":
            H, R = ["NAME", "HANDLER", "AGE"], [[M.name_of(o), o.get("handler", ""), M.age(state, o)] for o in items]
        else:
            H, R = k8s_crd.columns(state, kind, items, wide)
        if all_ns and M.namespaced(kind):
            H, R = ["NAMESPACE"] + H, [[M.ns_of(o)] + r for r, o in zip(R, items)]
        return H, R
    ag = lambda o: M.age(state, o)  # noqa: E731
    H: list[str]
    R: list[list[str]] = []
    if kind == "Pod":
        H = ["NAME", "READY", "STATUS", "RESTARTS", "AGE"]
        if wide:
            H += ["IP", "NODE", "NOMINATED NODE", "READINESS GATES"]
        for p in items:
            row = [M.name_of(p), pod_ready_str(p), pod_status(p), str(pod_restarts(p)), ag(p)]
            if wide:
                row += [p["metadata"].get("_ip") or "<none>", p["spec"].get("nodeName") or "<none>", "<none>", "<none>"]
            R.append(row)
    elif kind == "Deployment":
        H = ["NAME", "READY", "UP-TO-DATE", "AVAILABLE", "AGE"]
        if wide:
            H += ["CONTAINERS", "IMAGES", "SELECTOR"]
        for d in items:
            st = d.get("status") or {}
            row = [M.name_of(d), f'{st.get("readyReplicas", 0)}/{d["spec"].get("replicas", 1)}', str(st.get("updatedReplicas", 0)),
                   str(st.get("availableReplicas", 0)), ag(d)]
            if wide:
                tspec = d["spec"]["template"]["spec"]
                row += [_cnames(tspec), _images(tspec), _sel_str(d["spec"].get("selector"))]
            R.append(row)
    elif kind == "StatefulSet":
        H = ["NAME", "READY", "AGE"]
        if wide:
            H += ["CONTAINERS", "IMAGES"]
        for d in items:
            st = d.get("status") or {}
            row = [M.name_of(d), f'{st.get("readyReplicas", 0)}/{d["spec"].get("replicas", 1)}', ag(d)]
            if wide:
                tspec = d["spec"]["template"]["spec"]
                row += [_cnames(tspec), _images(tspec)]
            R.append(row)
    elif kind == "Job":
        H = ["NAME", "STATUS", "COMPLETIONS", "DURATION", "AGE"]
        if wide:
            H += ["CONTAINERS", "IMAGES", "SELECTOR"]
        for j in items:
            R.append([M.name_of(j), job_status_word(j), f'{(j.get("status") or {}).get("succeeded", 0)}/{j["spec"].get("completions") if j["spec"].get("completions") is not None else 1}',
                      job_duration(state, j), ag(j)] + ([_cnames(j["spec"]["template"]["spec"]), _images(j["spec"]["template"]["spec"]), "batch.kubernetes.io/controller-uid=" + j["metadata"].get("uid", "")] if wide else []))
    elif kind == "CronJob":
        H = ["NAME", "SCHEDULE", "TIMEZONE", "SUSPEND", "ACTIVE", "LAST SCHEDULE", "AGE"]
        if wide:
            H += ["CONTAINERS", "IMAGES", "SELECTOR"]
        for j in items:
            st = j.get("status") or {}
            last = M.fmt_age(int(state.get("clock", 0)) - (int(st["_lastSchedClock"]) if st.get("_lastSchedClock") is not None else 0)) if st.get("lastScheduleTime") else "<none>"
            tspec = j["spec"]["jobTemplate"]["spec"]["template"]["spec"]
            R.append([M.name_of(j), j["spec"].get("schedule", ""), j["spec"].get("timeZone") or "<none>", str(bool(j["spec"].get("suspend"))).lower(), str(len(st.get("active") or [])), last, ag(j)]
                     + ([_cnames(tspec), _images(tspec), "<none>"] if wide else []))
    elif kind == "HorizontalPodAutoscaler":
        H = ["NAME", "REFERENCE", "TARGETS", "MINPODS", "MAXPODS", "REPLICAS", "AGE"]
        for o in items:
            ref = o["spec"].get("scaleTargetRef") or {}
            cur = ((o.get("status") or {}).get("currentMetrics") or [{}])[0]
            util = ((cur.get("resource") or {}).get("current") or {}).get("averageUtilization")
            tgt = (((o["spec"].get("metrics") or [{}])[0].get("resource") or {}).get("target") or {}).get("averageUtilization", 80)
            R.append([M.name_of(o), f'{ref.get("kind")}/{ref.get("name")}', f'{str(util) + "%" if util is not None else "<unknown>"}/{tgt}%',
                      str(o["spec"].get("minReplicas", 1)), str(o["spec"].get("maxReplicas", 1)), str((o.get("status") or {}).get("currentReplicas", 0)), ag(o)])
    elif kind == "VerticalPodAutoscaler":
        H = ["NAME", "MODE", "CPU", "MEM", "PROVIDED", "AGE"]
        for o in items:
            found = (((o.get("status") or {}).get("recommendation") or {}).get("containerRecommendations") or [{}])[0].get("target") or {}
            R.append([M.name_of(o), (o["spec"].get("updatePolicy") or {}).get("updateMode", "Auto"), found.get("cpu", ""),
                      found.get("memory", ""), "True" if found else "False", ag(o)])
    elif kind == "LimitRange":
        H = ["NAME", "CREATED AT"]
        R = [[M.name_of(o), o["metadata"].get("creationTimestamp", "")] for o in items]
    elif kind == "ReplicaSet":
        H = ["NAME", "DESIRED", "CURRENT", "READY", "AGE"]
        if wide:
            H += ["CONTAINERS", "IMAGES", "SELECTOR"]
        for r in items:
            st = r.get("status") or {}
            row = [M.name_of(r), str(r["spec"].get("replicas", 0)), str(st.get("replicas", 0)), str(st.get("readyReplicas", 0)), ag(r)]
            if wide:
                tspec = r["spec"]["template"]["spec"]
                row += [_cnames(tspec), _images(tspec), _sel_str(r["spec"].get("selector"))]
            R.append(row)
    elif kind == "DaemonSet":
        H = ["NAME", "DESIRED", "CURRENT", "READY", "UP-TO-DATE", "AVAILABLE", "NODE SELECTOR", "AGE"]
        for d in items:
            st = d.get("status") or {}
            n = str(st.get("desiredNumberScheduled", 0))
            R.append([M.name_of(d), n, str(st.get("currentNumberScheduled", 0)), str(st.get("numberReady", 0)), n, str(st.get("numberAvailable", 0)),
                      _sel_str((d["spec"]["template"]["spec"].get("nodeSelector"))).replace("<none>", "<none>"), ag(d)])
    elif kind == "Service":
        H = ["NAME", "TYPE", "CLUSTER-IP", "EXTERNAL-IP", "PORT(S)", "AGE"]
        if wide:
            H += ["SELECTOR"]
        for s in items:
            ext = "<none>"
            if s["spec"].get("type") == "LoadBalancer":
                ing = ((s.get("status") or {}).get("loadBalancer") or {}).get("ingress") or []
                ext = ing[0].get("ip") if ing else "<pending>"
            row = [M.name_of(s), s["spec"].get("type", "ClusterIP"), s["spec"].get("clusterIP", "<none>"), ext, _ports_str(s), ag(s)]
            if wide:
                row.append(_sel_str(s["spec"].get("selector")))
            R.append(row)
    elif kind == "Endpoints":
        H = ["NAME", "ENDPOINTS", "AGE"]
        for e in items:
            addrs = []
            for sub in e.get("subsets") or []:
                for a in sub.get("addresses") or []:
                    for p in sub.get("ports") or []:
                        addrs.append(f'{a["ip"]}:{p["port"]}')
            txt = ",".join(addrs[:3]) + (f" + {len(addrs) - 3} more..." if len(addrs) > 3 else "")
            R.append([M.name_of(e), txt or "<none>", ag(e)])
    elif kind == "ConfigMap":
        H = ["NAME", "DATA", "AGE"]
        R = [[M.name_of(o), str(len(o.get("data") or {}) + len(o.get("binaryData") or {})), ag(o)] for o in items]
    elif kind == "Secret":
        H = ["NAME", "TYPE", "DATA", "AGE"]
        R = [[M.name_of(o), o.get("type", "Opaque"), str(len(o.get("data") or {})), ag(o)] for o in items]
    elif kind == "PersistentVolumeClaim":
        H = ["NAME", "STATUS", "VOLUME", "CAPACITY", "ACCESS MODES", "STORAGECLASS", "VOLUMEATTRIBUTESCLASS", "AGE"]
        for o in items:
            st = o.get("status") or {}
            modes = "".join({"ReadWriteOnce": "RWO", "ReadOnlyMany": "ROX", "ReadWriteMany": "RWX", "ReadWriteOncePod": "RWOP"}.get(m, m) + "," for m in (st.get("accessModes") or [])).rstrip(",")
            sc = o["spec"].get("storageClassName")
            if o["metadata"].get("deletionTimestamp"):
                phase = "Terminating"
            else:
                phase = st.get("phase", "Pending")
            R.append([M.name_of(o), phase, o["spec"].get("volumeName", ""), (st.get("capacity") or {}).get("storage", ""), modes,
                      sc if sc is not None else "<unset>", "<unset>", ag(o)])
    elif kind == "VolumeSnapshot":
        H = ["NAME", "READYTOUSE", "SOURCEPVC", "SOURCESNAPSHOTCONTENT", "RESTORESIZE", "SNAPSHOTCLASS", "SNAPSHOTCONTENT", "CREATIONTIME", "AGE"]
        for o in items:
            st, source = o.get("status") or {}, o["spec"].get("source") or {}
            R.append([M.name_of(o), str(st["readyToUse"]).lower() if "readyToUse" in st else "", source.get("persistentVolumeClaimName", ""),
                      source.get("volumeSnapshotContentName", ""), st.get("restoreSize", ""), o["spec"].get("volumeSnapshotClassName", ""),
                      st.get("boundVolumeSnapshotContentName", ""), ag(o) if st.get("creationTime") else "", ag(o)])
    elif kind == "VolumeSnapshotClass":
        H = ["NAME", "DRIVER", "DELETIONPOLICY", "AGE"]
        R = [[M.name_of(o), o.get("driver", ""), o.get("deletionPolicy", ""), ag(o)] for o in items]
    elif kind == "VolumeSnapshotContent":
        H = ["NAME", "READYTOUSE", "RESTORESIZE", "DELETIONPOLICY", "DRIVER", "VOLUMESNAPSHOTCLASS", "VOLUMESNAPSHOT", "VOLUMESNAPSHOTNAMESPACE", "AGE"]
        for o in items:
            st, spec = o.get("status") or {}, o.get("spec") or {}
            ref = spec.get("volumeSnapshotRef") or {}
            R.append([M.name_of(o), str(bool(st.get("readyToUse"))).lower(), str(st.get("restoreSize", "")), spec.get("deletionPolicy", ""),
                      spec.get("driver", ""), spec.get("volumeSnapshotClassName", ""), ref.get("name", ""), ref.get("namespace", ""), ag(o)])
    elif kind == "PersistentVolume":
        H = ["NAME", "CAPACITY", "ACCESS MODES", "RECLAIM POLICY", "STATUS", "CLAIM", "STORAGECLASS", "VOLUMEATTRIBUTESCLASS", "REASON", "AGE"]
        for o in items:
            cr = o["spec"].get("claimRef")
            modes = ",".join({"ReadWriteOnce": "RWO", "ReadOnlyMany": "ROX", "ReadWriteMany": "RWX"}.get(m, m) for m in o["spec"].get("accessModes") or [])
            R.append([M.name_of(o), (o["spec"].get("capacity") or {}).get("storage", ""), modes, o["spec"].get("persistentVolumeReclaimPolicy", "Retain"),
                      (o.get("status") or {}).get("phase", "Available"), f'{cr["namespace"]}/{cr["name"]}' if cr else "", o["spec"].get("storageClassName", ""), "<unset>", "", ag(o)])
    elif kind == "ServiceAccount":
        H = ["NAME", "SECRETS", "AGE"]
        R = [[M.name_of(o), str(len(o.get("secrets") or [])), ag(o)] for o in items]
    elif kind in ("Role", "ClusterRole"):
        H = ["NAME", "CREATED AT"]
        R = [[M.name_of(o), o["metadata"].get("creationTimestamp", "")] for o in items]
    elif kind in ("RoleBinding", "ClusterRoleBinding"):
        H = ["NAME", "ROLE", "AGE"]
        if wide:
            H += ["USERS", "GROUPS", "SERVICEACCOUNTS"]
        for o in items:
            ref = o.get("roleRef") or {}
            row = [M.name_of(o), f'{ref.get("kind")}/{ref.get("name")}', ag(o)]
            if wide:
                subs = o.get("subjects") or []
                row += [",".join(s["name"] for s in subs if s.get("kind") == "User"), ",".join(s["name"] for s in subs if s.get("kind") == "Group"),
                        ",".join(f'{s.get("namespace", "")}/{s["name"]}' for s in subs if s.get("kind") == "ServiceAccount")]
            R.append(row)
    elif kind == "Ingress":
        H = ["NAME", "CLASS", "HOSTS", "ADDRESS", "PORTS", "AGE"]
        for o in items:
            hosts = ",".join(r.get("host", "*") or "*" for r in o["spec"].get("rules") or []) or "*"
            addr = ((o.get("status") or {}).get("loadBalancer") or {}).get("ingress") or []
            R.append([M.name_of(o), o["spec"].get("ingressClassName") or "<none>", hosts, addr[0]["ip"] if addr else "", "80, 443" if o["spec"].get("tls") else "80", ag(o)])
    elif kind == "NetworkPolicy":
        H = ["NAME", "POD-SELECTOR", "AGE"]
        R = [[M.name_of(o), _sel_str(o["spec"].get("podSelector")) if o["spec"].get("podSelector") else "<none>", ag(o)] for o in items]
    elif kind == "ResourceQuota":
        H = ["NAME", "AGE", "REQUEST", "LIMIT"]
        for o in items:
            hard = o["spec"].get("hard") or {}
            used = (o.get("status") or {}).get("used") or {}
            req = ", ".join(f"{k}: {used.get(k, 0)}/{v}" for k, v in hard.items() if not k.startswith("limits."))
            lim = ", ".join(f"{k}: {used.get(k, 0)}/{v}" for k, v in hard.items() if k.startswith("limits."))
            R.append([M.name_of(o), ag(o), req, lim])
    elif kind == "PodDisruptionBudget":
        H = ["NAME", "MIN AVAILABLE", "MAX UNAVAILABLE", "ALLOWED DISRUPTIONS", "AGE"]
        for o in items:
            sp = o["spec"]
            R.append([M.name_of(o), str(sp.get("minAvailable", "N/A")), str(sp.get("maxUnavailable", "N/A")),
                      str((o.get("status") or {}).get("disruptionsAllowed", 0)), ag(o)])
    elif kind == "Node":
        H = ["NAME", "STATUS", "ROLES", "AGE", "VERSION"]
        if wide:
            H += ["INTERNAL-IP", "EXTERNAL-IP", "OS-IMAGE", "KERNEL-VERSION", "CONTAINER-RUNTIME"]
        for n in items:
            ni = (n.get("status") or {}).get("nodeInfo") or {}
            row = [M.name_of(n), node_status_str(n), node_roles(n), ag(n), ni.get("kubeletVersion", "")]
            if wide:
                addr = ((n.get("status") or {}).get("addresses") or [{}])[0].get("address", "")
                row += [addr, "<none>", ni.get("osImage", ""), ni.get("kernelVersion", ""), ni.get("containerRuntimeVersion", "")]
            R.append(row)
    elif kind == "PriorityClass":
        H = ["NAME", "VALUE", "GLOBAL-DEFAULT", "AGE"]
        R = [[M.name_of(o), str(o.get("value", 0)), str(bool(o.get("globalDefault"))).lower(), ag(o)] for o in items]
    elif kind == "Namespace":
        H = ["NAME", "STATUS", "AGE"]
        R = [[M.name_of(o), "Terminating" if o["metadata"].get("deletionTimestamp") else "Active", ag(o)] for o in items]
    elif kind == "StorageClass":
        H = ["NAME", "PROVISIONER", "RECLAIMPOLICY", "VOLUMEBINDINGMODE", "ALLOWVOLUMEEXPANSION", "AGE"]
        for o in items:
            default = (o["metadata"].get("annotations") or {}).get("storageclass.kubernetes.io/is-default-class") == "true"
            R.append([M.name_of(o) + (" (default)" if default else ""), o.get("provisioner", ""), o.get("reclaimPolicy", "Delete"),
                      o.get("volumeBindingMode", "Immediate"), str(bool(o.get("allowVolumeExpansion"))).lower(), ag(o)])
    elif kind == "GatewayClass":
        H = ["NAME", "CONTROLLER", "ACCEPTED", "AGE"]
        R = [[M.name_of(o), (o.get("spec") or {}).get("controllerName", ""), _condition(o, "Accepted"), ag(o)] for o in items]
    elif kind == "Gateway":
        H = ["NAME", "CLASS", "ADDRESS", "PROGRAMMED", "AGE"]
        R = [[M.name_of(o), o["spec"].get("gatewayClassName", ""), ",".join(a["value"] for a in (o.get("status") or {}).get("addresses") or []),
              _condition(o, "Programmed"), ag(o)] for o in items]
    elif kind == "HTTPRoute":
        H = ["NAME", "HOSTNAMES", "AGE"]
        R = [[M.name_of(o), json.dumps(o["spec"].get("hostnames") or []), ag(o)] for o in items]
    elif kind == "IngressClass":
        H = ["NAME", "CONTROLLER", "PARAMETERS", "AGE"]
        R = [[M.name_of(o), (o.get("spec") or {}).get("controller", ""), "<none>", ag(o)] for o in items]
    else:
        H = ["NAME", "AGE"]
        R = [[M.name_of(o), ag(o)] for o in items]
    if all_ns and M.namespaced(kind):
        H = ["NAMESPACE"] + H
        R = [[M.ns_of(o)] + r for o, r in zip(items, R)]
    return H, R


def event_rows(state: dict, events: list[dict], all_ns: bool) -> str:
    now = int(state.get("clock", 0))
    H = ["LAST SEEN", "TYPE", "REASON", "OBJECT", "MESSAGE"]
    R = []
    for e in sorted(events, key=lambda x: x["last"]):
        obj = f'{e["kind"].lower()}/{e["name"]}'
        msg = e["message"]
        R.append([M.fmt_age(now - e["last"]) + (f" (x{e['count']} over {M.fmt_age(now - e['t'])})" if e["count"] > 1 else ""), e["type"], e["reason"], obj, msg])
    if all_ns:
        H = ["NAMESPACE"] + H
        R = [[e["ns"]] + r for e, r in zip(sorted(events, key=lambda x: x["last"]), R)]
    return table(H, R)


# --------------------------------------------------------------------------- describe

def _kv(label: str, value: Any, width: int = 24) -> str:
    return f"{(label + ':').ljust(width)}{value}"


def _labels(o: dict, key: str = "labels") -> str:
    lab = o["metadata"].get(key) or {}
    lab = {k: v for k, v in lab.items() if not k.startswith("_")}
    if not lab:
        return "<none>"
    items = [f"{k}={v}" for k, v in lab.items()]
    return items[0] + "".join(f"\n{' ' * 24}{i}" for i in items[1:])


def _annotations(o: dict) -> str:
    ann = {k: v for k, v in (o["metadata"].get("annotations") or {}).items() if k != A.LAST_APPLIED and not k.startswith("_")}
    if not ann:
        return "<none>"
    items = [f"{k}: {v}" for k, v in ann.items()]
    return items[0] + "".join(f"\n{' ' * 24}{i}" for i in items[1:])


def _events_block(state: dict, o: dict) -> str:
    evs = [e for e in state.get("k_events", []) if e["uid"] == o["metadata"].get("uid") and e["kind"] == o["kind"] and e["name"] == M.name_of(o)]
    if not evs:
        return "Events:                   <none>"
    now = int(state.get("clock", 0))
    rows = []
    for e in sorted(evs, key=lambda x: x["t"]):
        age_txt = M.fmt_age(now - e["last"]) + (f" (x{e['count']} over {M.fmt_age(now - e['t'])})" if e["count"] > 1 else "")
        rows.append([e["type"], e["reason"], age_txt, e["source"], e["message"]])
    return "Events:\n" + "\n".join("  " + l for l in table(["Type", "Reason", "Age", "From", "Message"], rows).split("\n"))


def _probe_str(p: dict | None, kind: str) -> str:
    if not p:
        return ""
    if "httpGet" in p:
        h = p["httpGet"]
        what = f'http-get {h.get("scheme", "HTTP").lower()}://:{h["port"]}{h.get("path", "/")}'
    elif "tcpSocket" in p:
        what = f'tcp-socket :{p["tcpSocket"]["port"]}'
    elif "exec" in p:
        what = f'exec [{" ".join(p["exec"].get("command") or [])}]'
    else:
        what = "unknown"
    return (f"    {kind}:".ljust(18) + f'{what} delay={p.get("initialDelaySeconds", 0)}s timeout={p.get("timeoutSeconds", 1)}s '
            f'period={p.get("periodSeconds", 10)}s #success={p.get("successThreshold", 1)} #failure={p.get("failureThreshold", 3)}')


def _container_block(c: dict, cs: dict | None, spec: dict) -> list[str]:
    L = [f"  {c['name']}:"]
    L.append(f"    Container ID:   containerd://{M.det_hash(c['name'], 16)}" if cs and cs.get("imageID") else "    Container ID:   ")
    L.append(f"    Image:          {c['image']}")
    L.append(f"    Image ID:       {(cs or {}).get('imageID', '')}")
    ports = ", ".join(f"{p['containerPort']}/{p.get('protocol', 'TCP')}" for p in c.get("ports") or []) or "<none>"
    L.append(f"    Port:           {ports}")
    if c.get("command"):
        L.append("    Command:")
        L += [f"      {x}" for x in c["command"]]
    if c.get("args"):
        L.append("    Args:")
        L += [f"      {x}" for x in c["args"]]
    st = (cs or {}).get("state") or {}
    if "running" in st:
        L.append("    State:          Running")
        L.append(f"      Started:      {st['running'].get('startedAt', '')}")
    elif "waiting" in st:
        L.append(f"    State:          Waiting")
        L.append(f"      Reason:       {st['waiting'].get('reason', '')}")
        if st["waiting"].get("message") and st["waiting"]["reason"] not in ("CrashLoopBackOff",):
            L.append(f"      Message:      {st['waiting']['message']}")
    elif "terminated" in st:
        t = st["terminated"]
        L.append("    State:          Terminated")
        L.append(f"      Reason:       {t.get('reason', 'Completed')}")
        L.append(f"      Exit Code:    {t.get('exitCode', 0)}")
        L.append(f"      Started:      {t.get('startedAt', '')}")
        L.append(f"      Finished:     {t.get('finishedAt', '')}")
    elif cs is None:
        L.append("    State:          Waiting")
        L.append("      Reason:       PodInitializing")
    last = (cs or {}).get("lastState") or {}
    if "terminated" in last:
        t = last["terminated"]
        L.append("    Last State:     Terminated")
        L.append(f"      Reason:       {t.get('reason', 'Error')}")
        if t.get("message"):
            L.append(f"      Message:      {t['message']}")
        L.append(f"      Exit Code:    {t.get('exitCode', 1)}")
        L.append(f"      Started:      {t.get('startedAt', '')}")
        L.append(f"      Finished:     {t.get('finishedAt', '')}")
    L.append(f"    Ready:          {'True' if (cs or {}).get('ready') else 'False'}")
    L.append(f"    Restart Count:  {(cs or {}).get('restartCount', 0)}")
    res = c.get("resources") or {}
    if res.get("limits"):
        L.append("    Limits:")
        L += [f"      {k}:  {v}" for k, v in res["limits"].items()]
    if res.get("requests"):
        L.append("    Requests:")
        L += [f"      {k}:  {v}" for k, v in res["requests"].items()]
    for kind, key in (("Liveness", "livenessProbe"), ("Readiness", "readinessProbe"), ("Startup", "startupProbe")):
        if c.get(key):
            L.append(_probe_str(c[key], kind))
    L.append("    Environment:" + ("" if (c.get("env") or c.get("envFrom")) else "    <none>"))
    for ef in c.get("envFrom") or []:
        if "configMapRef" in ef:
            L.append(f"      {ef['configMapRef']['name']}  ConfigMap  Optional: {str(bool(ef['configMapRef'].get('optional'))).lower()}")
        if "secretRef" in ef:
            L.append(f"      {ef['secretRef']['name']}  Secret  Optional: {str(bool(ef['secretRef'].get('optional'))).lower()}")
    for e in c.get("env") or []:
        vf = e.get("valueFrom") or {}
        if "configMapKeyRef" in vf:
            r = vf["configMapKeyRef"]
            L.append(f"      {e['name']}:  <set to the key '{r['key']}' of config map '{r['name']}'>  Optional: {str(bool(r.get('optional'))).lower()}")
        elif "secretKeyRef" in vf:
            r = vf["secretKeyRef"]
            L.append(f"      {e['name']}:  <set to the key '{r['key']}' in secret '{r['name']}'>  Optional: {str(bool(r.get('optional'))).lower()}")
        elif "fieldRef" in vf:
            L.append(f"      {e['name']}:  ({vf['fieldRef'].get('fieldPath')})")
        else:
            L.append(f"      {e['name']}:  {e.get('value', '')}")
    L.append("    Mounts:")
    mounts = c.get("volumeMounts") or []
    if mounts:
        L += [f"      {m['mountPath']} from {m['name']} ({'ro' if m.get('readOnly') else 'rw'})" for m in mounts]
    else:
        L.append("      <none>")
    return L


def _volumes_block(spec: dict) -> list[str]:
    vols = spec.get("volumes") or []
    if not vols:
        return ["Volumes:               <none>"]
    L = ["Volumes:"]
    for v in vols:
        L.append(f"  {v['name']}:")
        if "configMap" in v:
            L += ["    Type:      ConfigMap (a volume populated by a ConfigMap)", f"    Name:      {v['configMap'].get('name')}",
                  f"    Optional:  {str(bool(v['configMap'].get('optional'))).lower()}"]
        elif "secret" in v:
            L += ["    Type:        Secret (a volume populated by a Secret)", f"    SecretName:  {v['secret'].get('secretName')}",
                  f"    Optional:    {str(bool(v['secret'].get('optional'))).lower()}"]
        elif "emptyDir" in v:
            L += ["    Type:       EmptyDir (a temporary directory that shares a pod's lifetime)", "    Medium:     ", "    SizeLimit:  <unset>"]
        elif "persistentVolumeClaim" in v:
            L += ["    Type:       PersistentVolumeClaim (a reference to a PersistentVolumeClaim in the same namespace)",
                  f"    ClaimName:  {v['persistentVolumeClaim'].get('claimName')}", "    ReadOnly:   false"]
        else:
            L.append("    Type:       Unknown")
    return L


def _tolerations(spec: dict) -> list[str]:
    tol = list(spec.get("tolerations") or [])
    out = []
    for t in tol:
        s = t.get("key", "") + (f"={t['value']}" if t.get("value") else "")
        s = (s or "") + (":" + t["effect"] if t.get("effect") else "")
        if t.get("operator") == "Exists":
            s = (t.get("key", "") + " op=Exists") + (":" + t["effect"] if t.get("effect") else "")
        out.append(s)
    out += ["node.kubernetes.io/not-ready:NoExecute op=Exists for 300s", "node.kubernetes.io/unreachable:NoExecute op=Exists for 300s"]
    return out


def describe_pod(state: dict, p: dict) -> str:
    spec, st = p["spec"], p.get("status") or {}
    L = [_kv("Name", M.name_of(p)), _kv("Namespace", M.ns_of(p)), _kv("Priority", spec.get("priority", 0)),
         *([_kv("Priority Class Name", spec["priorityClassName"])] if spec.get("priorityClassName") else []),
         *([_kv("Runtime Class Name", spec["runtimeClassName"])] if spec.get("runtimeClassName") else []),
         _kv("Service Account", spec.get("serviceAccountName", "default")),
         _kv("Node", f'{spec["nodeName"]}/{(st.get("hostIP") or "")}' if spec.get("nodeName") else "<none>"),
         _kv("Start Time", p["metadata"].get("creationTimestamp", "")) if spec.get("nodeName") else _kv("Start Time", "<unset>"),
         _kv("Labels", _labels(p)), _kv("Annotations", _annotations(p)),
         _kv("Status", "Terminating (lasts <invalid>)" if p["metadata"].get("deletionTimestamp") else st.get("phase", "Pending")),
         _kv("IP", p["metadata"].get("_ip", "") if spec.get("nodeName") else ""), "IPs:", f"  IP:           {p['metadata'].get('_ip', '')}" if spec.get("nodeName") else "  <none>"]
    ref = C.owner_ref(p)
    if ref:
        L.insert(next(i for i, line in enumerate(L) if line.startswith("IP:")), _kv("Controlled By", f'{ref["kind"]}/{ref["name"]}'))
    if spec.get("initContainers"):
        L.append("Init Containers:")
        istat = {c["name"]: c for c in st.get("initContainerStatuses") or []}
        for c in spec.get("initContainers") or []:
            L += _container_block(c, istat.get(c["name"]), spec)
    L.append("Containers:")
    statuses = {c["name"]: c for c in st.get("containerStatuses") or []}
    for c in spec.get("containers") or []:
        L += _container_block(c, statuses.get(c["name"]), spec)
    if spec.get("ephemeralContainers"):
        L.append("Ephemeral Containers:")
        for c in spec["ephemeralContainers"]:
            L += [f"  {c['name']}:", f"    Image:            {c['image']}",
                  f"    Target Container: {c.get('targetContainerName') or '<none>'}"]
    L.append("Conditions:")
    L.append("  Type                        Status")
    for c in st.get("conditions") or [{"type": "PodScheduled", "status": "False"}]:
        L.append(f"  {c['type'].ljust(27)} {c['status']}")
    L += _volumes_block(spec)
    L.append(_kv("QoS Class", "Burstable" if any((c.get("resources") or {}).get("requests") for c in spec.get("containers") or []) else "BestEffort"))
    ns_sel = spec.get("nodeSelector") or {}
    if spec.get("overhead"):
        L.append(_kv("Overhead", ", ".join(f"{k}={v}" for k, v in spec["overhead"].items())))
    L.append(_kv("Node-Selectors", ",".join(f"{k}={v}" for k, v in ns_sel.items()) or "<none>"))
    L.append("Tolerations:                " + _tolerations(spec)[0] if _tolerations(spec) else "Tolerations:")
    L += ["                            " + t for t in _tolerations(spec)[1:]]
    L.append(_events_block(state, p))
    return "\n".join(L)


def _template_lines(tpl: dict) -> list[str]:
    L = ["Pod Template:", f"  Labels:  {', '.join(f'{k}={v}' for k, v in ((tpl.get('metadata') or {}).get('labels') or {}).items()) or '<none>'}"]
    spec = tpl["spec"]
    if spec.get("serviceAccountName") and spec["serviceAccountName"] != "default":
        L.append(f"  Service Account:  {spec['serviceAccountName']}")
    if spec.get("initContainers"):
        L.append("  Init Containers:")
        for ic in spec["initContainers"]:
            L.append(f"   {ic['name']}:")
            L.append(f"    Image:      {ic['image']}")
            if ic.get("command"):
                L.append(f"    Command:    {' '.join(ic['command'])}")
    L.append("  Containers:")
    for c in spec.get("containers") or []:
        L.append(f"   {c['name']}:")
        L.append(f"    Image:      {c['image']}")
        L.append(f"    Port:       {', '.join(str(p['containerPort']) + '/' + p.get('protocol', 'TCP') for p in c.get('ports') or []) or '<none>'}")
        if c.get("command"):
            L.append(f"    Command:    {' '.join(c['command'])}")
        res = c.get("resources") or {}
        if res.get("limits"):
            L.append("    Limits:     " + ", ".join(f"{k}={v}" for k, v in res["limits"].items()))
        if res.get("requests"):
            L.append("    Requests:   " + ", ".join(f"{k}={v}" for k, v in res["requests"].items()))
        for kind, key in (("Liveness", "livenessProbe"), ("Readiness", "readinessProbe")):
            if c.get(key):
                L.append(_probe_str(c[key], kind).replace("    " + kind + ":", "    " + kind + ":", 1))
        L.append("    Environment:  " + ("<none>" if not (c.get("env") or c.get("envFrom")) else ""))
        for e in c.get("env") or []:
            vf = e.get("valueFrom") or {}
            if "configMapKeyRef" in vf:
                r = vf["configMapKeyRef"]
                L.append(f"      {e['name']}:  <set to the key '{r['key']}' of config map '{r['name']}'>  Optional: false")
            elif "secretKeyRef" in vf:
                r = vf["secretKeyRef"]
                L.append(f"      {e['name']}:  <set to the key '{r['key']}' in secret '{r['name']}'>  Optional: false")
            else:
                L.append(f"      {e['name']}:  {e.get('value', '')}")
        L.append("    Mounts:     " + (", ".join(f"{m['mountPath']} from {m['name']}" for m in c.get("volumeMounts") or []) or "<none>"))
    vols = spec.get("volumes") or []
    L.append("  Volumes:   " + ("<none>" if not vols else ""))
    for v in vols:
        kind = next((k for k in v if k != "name"), "?")
        L.append(f"   {v['name']}:  {kind}")
    if spec.get("nodeSelector"):
        L.append("  Node-Selectors:  " + ",".join(f"{k}={v}" for k, v in spec["nodeSelector"].items()))
    if spec.get("tolerations"):
        tol = []
        for t in spec["tolerations"]:
            s_ = (t.get("key", "") + (f"={t['value']}" if t.get("value") else "")) + (f":{t['effect']}" if t.get("effect") else "")
            tol.append((t.get("key", "") + " op=Exists" + (f":{t['effect']}" if t.get("effect") else "")) if t.get("operator") == "Exists" else s_)
        L.append("  Tolerations:     " + tol[0])
        L += ["                   " + x for x in tol[1:]]
    return L


def describe_deployment(state: dict, d: dict) -> str:
    spec, st = d["spec"], d.get("status") or {}
    rss = [r for r in M.listing(state, "ReplicaSet", M.ns_of(d)) if C._is_owned(r, d)]
    key = C._canon_template(spec["template"])
    new = next((r for r in rss if C._canon_template(r["spec"]["template"]) == key), None)
    old = [r for r in rss if r is not new and int(r["spec"].get("replicas", 0)) > 0]
    ru = (spec.get("strategy") or {}).get("rollingUpdate") or {}
    L = [_kv("Name", M.name_of(d)), _kv("Namespace", M.ns_of(d)), _kv("CreationTimestamp", d["metadata"].get("creationTimestamp", "")),
         _kv("Labels", _labels(d)), _kv("Annotations", _annotations(d)), _kv("Selector", _sel_str(spec.get("selector"))),
         _kv("Replicas", f'{spec.get("replicas", 1)} desired | {st.get("updatedReplicas", 0)} updated | {st.get("replicas", 0)} total | '
                         f'{st.get("availableReplicas", 0)} available | {st.get("unavailableReplicas", 0)} unavailable'),
         _kv("StrategyType", (spec.get("strategy") or {}).get("type", "RollingUpdate")), _kv("MinReadySeconds", spec.get("minReadySeconds", 0)),
         _kv("RollingUpdateStrategy", f'{ru.get("maxUnavailable", "25%")} max unavailable, {ru.get("maxSurge", "25%")} max surge')]
    L += _template_lines(spec["template"])
    L.append("Conditions:")
    L.append("  Type           Status  Reason")
    L.append("  ----           ------  ------")
    for c in st.get("conditions") or []:
        L.append(f"  {c['type'].ljust(14)} {c['status'].ljust(7)} {c['reason']}")
    L.append("OldReplicaSets:  " + (", ".join(f"{M.name_of(r)} ({r['status'].get('replicas', 0)}/{r['spec']['replicas']} replicas created)" for r in old) or "<none>"))
    L.append("NewReplicaSet:   " + (f"{M.name_of(new)} ({new['status'].get('replicas', 0)}/{new['spec']['replicas']} replicas created)" if new else "<none>"))
    evs = [e for e in state.get("k_events", []) if e["uid"] == d["metadata"].get("uid") and e["kind"] == "Deployment"]
    L.append(_events_block(state, d))
    return "\n".join(L)


def describe_replicaset(state: dict, r: dict) -> str:
    st = r.get("status") or {}
    L = [_kv("Name", M.name_of(r)), _kv("Namespace", M.ns_of(r)), _kv("Selector", _sel_str(r["spec"].get("selector"))), _kv("Labels", _labels(r)),
         _kv("Annotations", _annotations(r))]
    ref = C.owner_ref(r)
    if ref:
        L.append(_kv("Controlled By", f'{ref["kind"]}/{ref["name"]}'))
    L.append(_kv("Replicas", f'{st.get("replicas", 0)} current / {r["spec"].get("replicas", 0)} desired'))
    L.append(_kv("Pods Status", f'{st.get("replicas", 0)} Running / 0 Waiting / 0 Succeeded / 0 Failed'))
    L += _template_lines(r["spec"]["template"])
    L.append(_events_block(state, r))
    return "\n".join(L)


def describe_service(state: dict, s: dict) -> str:
    spec = s["spec"]
    eps = M.get(state, "Endpoints", M.ns_of(s), M.name_of(s))
    addrs = []
    notready = []
    if eps:
        for sub in eps.get("subsets") or []:
            for a in sub.get("addresses") or []:
                for p in sub.get("ports") or []:
                    addrs.append(f'{a["ip"]}:{p["port"]}')
            for a in sub.get("notReadyAddresses") or []:
                for p in sub.get("ports") or []:
                    notready.append(f'{a["ip"]}:{p["port"]}')
    L = [_kv("Name", M.name_of(s)), _kv("Namespace", M.ns_of(s)), _kv("Labels", _labels(s)), _kv("Annotations", _annotations(s)),
         _kv("Selector", _sel_str(spec.get("selector"))), _kv("Type", spec.get("type", "ClusterIP")), _kv("IP Family Policy", "SingleStack"),
         _kv("IP Families", "IPv4"), _kv("IP", spec.get("clusterIP", "")), _kv("IPs", spec.get("clusterIP", ""))]
    for p in spec.get("ports") or []:
        nm = p.get("name") or "<unset>"
        L.append(_kv("Port", f'{nm}  {p["port"]}/{p.get("protocol", "TCP")}'))
        L.append(_kv("TargetPort", f'{p.get("targetPort", p["port"])}/{p.get("protocol", "TCP")}'))
        if p.get("nodePort"):
            L.append(_kv("NodePort", f'{nm}  {p["nodePort"]}/{p.get("protocol", "TCP")}'))
    L.append(_kv("Endpoints", ",".join(addrs) or "<none>"))
    if notready:
        L.append(_kv("Not Ready Endpoints", ",".join(notready)))
    L.append(_kv("Session Affinity", spec.get("sessionAffinity", "None")))
    L.append(_events_block(state, s))
    return "\n".join(L)


def describe_node(state: dict, n: dict) -> str:
    st = n.get("status") or {}
    cpu_alloc, mem_alloc, pods_alloc = C._node_alloc(n)
    ucpu, umem, upods = C.node_usage(state, M.name_of(n))
    taints = n["spec"].get("taints") or []
    L = [_kv("Name", M.name_of(n)), _kv("Roles", node_roles(n)), _kv("Labels", _labels(n)), _kv("Annotations", _annotations(n)),
         _kv("CreationTimestamp", n["metadata"].get("creationTimestamp", "")),
         _kv("Taints", (f'{taints[0]["key"]}={taints[0].get("value", "")}:{taints[0]["effect"]}' if taints[0].get("value") else f'{taints[0]["key"]}:{taints[0]["effect"]}') if taints else "<none>")]
    for t in taints[1:]:
        L.append(" " * 24 + (f'{t["key"]}={t["value"]}:{t["effect"]}' if t.get("value") else f'{t["key"]}:{t["effect"]}'))
    L.append(_kv("Unschedulable", str(bool(n["spec"].get("unschedulable"))).lower()))
    L.append("Conditions:")
    L.append("  Type             Status    Reason                       Message")
    for c in st.get("conditions") or []:
        L.append(f"  {c['type'].ljust(16)} {c['status'].ljust(9)} {c.get('reason', '').ljust(28)} {c.get('message', '')}")
    L.append("Addresses:")
    for a in st.get("addresses") or []:
        L.append(f"  {a['type']}:  {a['address']}")
    cap, alloc = st.get("capacity") or {}, st.get("allocatable") or {}
    L.append("Capacity:")
    L += [f"  {k}:  {v}" for k, v in cap.items()]
    L.append("Allocatable:")
    L += [f"  {k}:  {v}" for k, v in alloc.items()]
    ni = st.get("nodeInfo") or {}
    L.append("System Info:")
    for k, label in (("kernelVersion", "Kernel Version"), ("osImage", "OS Image"), ("containerRuntimeVersion", "Container Runtime Version"),
                     ("kubeletVersion", "Kubelet Version")):
        L.append(f"  {label}:".ljust(30) + str(ni.get(k, "")))
    node_pods = [p for p in M.objs(state, "Pod").values() if p["spec"].get("nodeName") == M.name_of(n)]
    L.append(f"Non-terminated Pods:          ({len(node_pods)} in total)")
    rows = []
    for p in sorted(node_pods, key=lambda x: (M.ns_of(x), M.name_of(x))):
        c, m = C.pod_requests(p)
        lc, lm = C.pod_limits(p)
        rows.append([M.ns_of(p), M.name_of(p), f"{c}m ({c * 100 // max(1, cpu_alloc)}%)", f"{lc}m ({lc * 100 // max(1, cpu_alloc)}%)",
                     f"{M.fmt_mem(m) or '0'} ({m * 100 // max(1, mem_alloc)}%)", f"{M.fmt_mem(lm) or '0'} ({lm * 100 // max(1, mem_alloc)}%)", M.age(state, p)])
    L.append("  " + table(["Namespace", "Name", "CPU Requests", "CPU Limits", "Memory Requests", "Memory Limits", "Age"], rows).replace("\n", "\n  ") if rows else "  <none>")
    L.append("Allocated resources:")
    L.append("  (Total limits may be over 100 percent, i.e., overcommitted.)")
    L.append("  Resource           Requests      Limits")
    lim_c = sum(C.pod_limits(p)[0] for p in node_pods)
    lim_m = sum(C.pod_limits(p)[1] for p in node_pods)
    L.append(f"  cpu                {ucpu}m ({ucpu * 100 // max(1, cpu_alloc)}%)  {lim_c}m ({lim_c * 100 // max(1, cpu_alloc)}%)")
    L.append(f"  memory             {M.fmt_mem(umem) or '0'} ({umem * 100 // max(1, mem_alloc)}%)  {M.fmt_mem(lim_m) or '0'} ({lim_m * 100 // max(1, mem_alloc)}%)")
    from . import k8s_gpu
    for res in sorted(k for k in alloc if "/" in k):
        count = str(k8s_gpu.used(state, M.name_of(n), res))
        L.append(f"  {res.ljust(19)}{count.ljust(14)}{count}")
    L.append(_events_block(state, n))
    return "\n".join(L)


def describe_pvc(state: dict, o: dict) -> str:
    st = o.get("status") or {}
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("StorageClass", o["spec"].get("storageClassName") if o["spec"].get("storageClassName") is not None else "<unset>"),
         _kv("Status", "Terminating" if o["metadata"].get("deletionTimestamp") else st.get("phase", "Pending")), _kv("Volume", o["spec"].get("volumeName", "")),
         _kv("Labels", _labels(o)), _kv("Annotations", _annotations(o)), _kv("Finalizers", "[kubernetes.io/pvc-protection]"),
         _kv("Capacity", (st.get("capacity") or {}).get("storage", "")), _kv("Access Modes", ",".join(st.get("accessModes") or []))]
    source = o["spec"].get("dataSource") or o["spec"].get("dataSourceRef")
    if source:
        L += ["DataSource:", f"  APIGroup:  {source.get('apiGroup', '')}", f"  Kind:      {source.get('kind', '')}", f"  Name:      {source.get('name', '')}"]
    users = []
    for p in M.objs(state, "Pod").values():
        if M.ns_of(p) == M.ns_of(o):
            for v in p["spec"].get("volumes") or []:
                if (v.get("persistentVolumeClaim") or {}).get("claimName") == M.name_of(o):
                    users.append(M.name_of(p))
    L.append(_kv("Used By", ", ".join(sorted(users)) or "<none>"))
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_ingress(state: dict, o: dict) -> str:
    spec = o["spec"]
    addr = ((o.get("status") or {}).get("loadBalancer") or {}).get("ingress") or []
    L = [_kv("Name", M.name_of(o)), _kv("Labels", _labels(o)), _kv("Namespace", M.ns_of(o)), _kv("Address", addr[0]["ip"] if addr else ""),
         _kv("Ingress Class", spec.get("ingressClassName") or "<none>"), _kv("Default backend", "<default>"), "Rules:",
         "  Host        Path  Backends", "  ----        ----  --------"]
    for r in spec.get("rules") or []:
        paths = (r.get("http") or {}).get("paths") or []
        first = True
        for p in paths:
            be = (p.get("backend") or {}).get("service") or {}
            svc = M.get(state, "Service", M.ns_of(o), be.get("name", ""))
            port = (be.get("port") or {}).get("number") or (be.get("port") or {}).get("name")
            eps = M.get(state, "Endpoints", M.ns_of(o), be.get("name", ""))
            addrs = []
            for sub in (eps or {}).get("subsets") or []:
                for a in sub.get("addresses") or []:
                    for pp in sub.get("ports") or []:
                        addrs.append(f'{a["ip"]}:{pp["port"]}')
            bstr = f'{be.get("name")}:{port} ({",".join(addrs) or ("<error: endpoints " + chr(34) + be.get("name", "") + chr(34) + " not found>" if svc is None else "<none>")})'
            L.append(f'  {(r.get("host") or "*") if first else ""}'.ljust(14) + f'{p.get("path", "/")}  {bstr}')
            first = False
    L.append(_kv("Annotations", _annotations(o)))
    L.append(_events_block(state, o))
    return "\n".join(L)


def _peer_text(peer: dict) -> str:
    out = []
    if "podSelector" in peer:
        out.append(f"PodSelector: {_sel_str(peer['podSelector']) if peer['podSelector'] else '<none>'}")
    if "namespaceSelector" in peer:
        out.append(f"NamespaceSelector: {_sel_str(peer['namespaceSelector']) if peer['namespaceSelector'] else '<none>'}")
    if "ipBlock" in peer:
        out.append(f"IPBlock: {peer['ipBlock'].get('cidr')}")
    return ", ".join(out)


def describe_netpol(state: dict, o: dict) -> str:
    spec = o["spec"]
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("Created on", o["metadata"].get("creationTimestamp", "")), _kv("Labels", _labels(o)),
         _kv("Annotations", _annotations(o)), "Spec:", f"  PodSelector:     {_sel_str(spec.get('podSelector')) if spec.get('podSelector') else '<none> (Allowing the specific traffic to all pods in this namespace)'}"]
    for key, label, pk in (("ingress", "Allowing ingress traffic", "from"), ("egress", "Allowing egress traffic", "to")):
        if key in (spec.get("policyTypes") or []) or spec.get(key):
            rules = spec.get(key) or []
            if not rules:
                L.append(f"  Not affecting {key} traffic" if key not in (spec.get("policyTypes") or []) else f"  {label}:\n    <none> (Selected pods are isolated for {key})")
            else:
                L.append(f"  {label}:")
                for r in rules:
                    ports = ", ".join(f"{p.get('port', '<any>')}/{p.get('protocol', 'TCP')}" for p in r.get("ports") or []) or "<any> (traffic not restricted by port)"
                    L.append(f"    To Port: {ports}" if key == "egress" else f"    To Port: {ports}")
                    peers = r.get(pk) or []
                    L.append(("    " + pk.capitalize() + ":") if peers else f"    {pk.capitalize()}: <any> (traffic not restricted by source)")
                    for pr in peers:
                        L.append("      " + _peer_text(pr))
                    L.append("    ----------")
        else:
            L.append(f"  Not affecting {key} traffic")
    L.append("  Policy Types: " + ", ".join(spec.get("policyTypes") or []))
    return "\n".join(L)


def describe_pdb(state: dict, o: dict) -> str:
    st, sp = o.get("status") or {}, o["spec"]
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("Min available" if "minAvailable" in sp else "Max unavailable", sp.get("minAvailable", sp.get("maxUnavailable"))),
         _kv("Selector", _sel_str(sp.get("selector"))), _kv("Status", ""), f"    Allowed disruptions:  {st.get('disruptionsAllowed', 0)}",
         f"    Current:              {st.get('currentHealthy', 0)}", f"    Desired:              {st.get('desiredHealthy', 0)}", f"    Total:                {st.get('expectedPods', 0)}",
         _events_block(state, o)]
    return "\n".join(L)


def _pods_status_line(state: dict, owner: dict) -> str:
    pods = [p for p in M.listing(state, "Pod", M.ns_of(owner)) if C._is_owned(p, owner)]
    ph = lambda x: sum(1 for p in pods if (p.get("status") or {}).get("phase") == x and not C.is_terminating(p))  # noqa: E731
    return f"{ph('Running')} Running / {ph('Pending')} Waiting / {ph('Succeeded')} Succeeded / {ph('Failed')} Failed"


def describe_statefulset(state: dict, o: dict) -> str:
    spec, st = o["spec"], o.get("status") or {}
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("CreationTimestamp", o["metadata"].get("creationTimestamp", "")),
         _kv("Selector", _sel_str(spec.get("selector"))), _kv("Labels", _labels(o)), _kv("Annotations", _annotations(o)),
         _kv("Replicas", f'{spec.get("replicas", 1)} desired | {st.get("replicas", 0)} total'),
         _kv("Update Strategy", (spec.get("updateStrategy") or {}).get("type", "RollingUpdate")),
         _kv("Pods Status", _pods_status_line(state, o))]
    L += _template_lines(spec["template"])
    if spec.get("volumeClaimTemplates"):
        L.append("Volume Claims:")
        for vct in spec["volumeClaimTemplates"]:
            vs = vct.get("spec") or {}
            L += [f"  Name:          {(vct.get('metadata') or {}).get('name')}", f"  StorageClass:  {vs.get('storageClassName') if vs.get('storageClassName') is not None else '<unset>'}",
                  "  Labels:        <none>", "  Annotations:   <none>", f"  Capacity:      {((vs.get('resources') or {}).get('requests') or {}).get('storage', '')}",
                  f"  Access Modes:  [{','.join(vs.get('accessModes') or [])}]"]
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_daemonset(state: dict, o: dict) -> str:
    spec, st = o["spec"], o.get("status") or {}
    L = [_kv("Name", M.name_of(o), 38), _kv("Selector", _sel_str(spec.get("selector")), 38),
         _kv("Node-Selector", ",".join(f"{k}={v}" for k, v in (spec["template"]["spec"].get("nodeSelector") or {}).items()) or "<none>", 38),
         _kv("Labels", _labels(o), 38), _kv("Annotations", _annotations(o), 38),
         _kv("Desired Number of Nodes Scheduled", st.get("desiredNumberScheduled", 0), 38), _kv("Current Number of Nodes Scheduled", st.get("currentNumberScheduled", 0), 38),
         _kv("Number of Nodes Scheduled with Up-to-date Pods", st.get("updatedNumberScheduled", 0), 38),
         _kv("Number of Nodes Scheduled with Available Pods", st.get("numberAvailable", 0), 38), _kv("Number of Nodes Misscheduled", st.get("numberMisscheduled", 0), 38),
         _kv("Pods Status", _pods_status_line(state, o).replace(" Waiting", " Waiting"), 38)]
    L += _template_lines(spec["template"])
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_job(state: dict, o: dict) -> str:
    spec, st = o["spec"], o.get("status") or {}
    pods = [p for p in M.listing(state, "Pod", M.ns_of(o)) if C._is_owned(p, o)]
    act = [p for p in pods if (p.get("status") or {}).get("phase") in ("Running", "Pending") and not C.is_terminating(p)]
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("Selector", "batch.kubernetes.io/controller-uid=" + o["metadata"].get("uid", "")),
         _kv("Labels", _labels(o)), _kv("Annotations", _annotations(o))]
    ref = C.owner_ref(o)
    if ref:
        L.append(_kv("Controlled By", f'{ref["kind"]}/{ref["name"]}'))
    L += [_kv("Parallelism", spec.get("parallelism", 1)), _kv("Completions", spec.get("completions") if spec.get("completions") is not None else "<unset>"),
          _kv("Completion Mode", spec.get("completionMode", "NonIndexed")), _kv("Suspend", str(bool(spec.get("suspend"))).lower()), _kv("Backoff Limit", spec.get("backoffLimit", 6))]
    if spec.get("activeDeadlineSeconds") is not None:
        L.append(_kv("Active Deadline Seconds", f"{spec['activeDeadlineSeconds']}s"))
    L += [_kv("Start Time", st.get("startTime", "")), ]
    if st.get("completionTime"):
        L.append(_kv("Completed At", st["completionTime"]))
        L.append(_kv("Duration", job_duration(state, o)))
    L.append(_kv("Pods Statuses", f'{len(act)} Active ({sum(1 for p in act if C.pod_ready(p))} Ready) / {st.get("succeeded", 0)} Succeeded / {st.get("failed", 0)} Failed'))
    L += _template_lines(spec["template"])
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_cronjob(state: dict, o: dict) -> str:
    spec, st = o["spec"], o.get("status") or {}
    jt = spec["jobTemplate"]["spec"]
    L = [_kv("Name", M.name_of(o), 31), _kv("Namespace", M.ns_of(o), 31), _kv("Labels", _labels(o), 31), _kv("Annotations", _annotations(o), 31),
         _kv("Schedule", spec.get("schedule"), 31), _kv("Concurrency Policy", spec.get("concurrencyPolicy", "Allow"), 31),
         _kv("Suspend", str(bool(spec.get("suspend"))), 31), _kv("Successful Job History Limit", spec.get("successfulJobsHistoryLimit", 3), 31),
         _kv("Failed Job History Limit", spec.get("failedJobsHistoryLimit", 1), 31),
         _kv("Starting Deadline Seconds", spec.get("startingDeadlineSeconds") if spec.get("startingDeadlineSeconds") is not None else "<unset>", 31),
         _kv("Selector", "<unset>", 31), _kv("Parallelism", jt.get("parallelism", "<unset>"), 31), _kv("Completions", jt.get("completions", "<unset>"), 31)]
    L += _template_lines(jt["template"])
    L.append(_kv("Last Schedule Time", st.get("lastScheduleTime") or "<unknown>", 21))
    L.append(_kv("Active Jobs", ", ".join(a["name"] for a in st.get("active") or []) or "<none>", 21))
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_hpa(state: dict, o: dict) -> str:
    spec, st = o["spec"], o.get("status") or {}
    ref = spec.get("scaleTargetRef") or {}
    cur = ((st.get("currentMetrics") or [{}])[0].get("resource") or {}).get("current") or {}
    util = cur.get("averageUtilization")
    tgt = (((spec.get("metrics") or [{}])[0].get("resource") or {}).get("target") or {}).get("averageUtilization", 80)
    rname = (((spec.get("metrics") or [{}])[0].get("resource") or {}).get("name")) or "cpu"
    w = 54
    L = [_kv("Name", M.name_of(o), w), _kv("Namespace", M.ns_of(o), w), _kv("Labels", _labels(o), w), _kv("Annotations", _annotations(o), w),
         _kv("CreationTimestamp", o["metadata"].get("creationTimestamp", ""), w), _kv("Reference", f'{ref.get("kind")}/{ref.get("name")}', w),
         _kv("Metrics", "( current / target )", w),
         _kv(f"  resource {rname} on pods  (as a percentage of request)", f'{str(util) + "% (" + str(cur.get("averageValue")) + ")" if util is not None else "<unknown>"} / {tgt}%', w),
         _kv("Min replicas", spec.get("minReplicas", 1), w), _kv("Max replicas", spec.get("maxReplicas"), w),
         _kv(f'{ref.get("kind")} pods', f'{st.get("currentReplicas", 0)} current / {st.get("desiredReplicas", st.get("currentReplicas", 0))} desired', w), "Conditions:",
         "  Type           Status  Reason                   Message", "  ----           ------  ------                   -------"]
    for c in st.get("conditions") or []:
        L.append(f"  {c['type'].ljust(14)} {c['status'].ljust(7)} {c.get('reason', '').ljust(24)} {c.get('message', '')}")
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_limitrange(state: dict, o: dict) -> str:
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), "Type        Resource  Min   Max   Default Request  Default Limit  Max Limit/Request Ratio",
         "----        --------  ---   ---   ---------------  -------------  -----------------------"]
    for it in (o.get("spec") or {}).get("limits") or []:
        res = sorted(set((it.get("min") or {})) | set((it.get("max") or {})) | set((it.get("default") or {})) | set((it.get("defaultRequest") or {})) | set((it.get("maxLimitRequestRatio") or {})))
        for r in res:
            g = lambda k: (it.get(k) or {}).get(r, "-")  # noqa: E731
            L.append(f"{it.get('type', '').ljust(11)} {r.ljust(9)} {str(g('min')).ljust(5)} {str(g('max')).ljust(5)} {str(g('defaultRequest')).ljust(16)} {str(g('default')).ljust(14)} {g('maxLimitRequestRatio')}")
    L.append(_events_block(state, o))
    return "\n".join(L)


def _condition(o: dict, kind: str) -> str:
    return next((c["status"] for c in (o.get("status") or {}).get("conditions") or [] if c["type"] == kind), "Unknown")


def describe_gateway_api(state: dict, o: dict) -> str:
    L = [_kv("Name", M.name_of(o))]
    if M.namespaced(o["kind"]):
        L.append(_kv("Namespace", M.ns_of(o)))
    L += [_kv("Labels", _labels(o)), _kv("Annotations", _annotations(o)), "Spec:", json.dumps(o.get("spec") or {}, indent=2),
          "Status:", json.dumps(o.get("status") or {}, indent=2)]
    return "\n".join(L)


def describe_generic(state: dict, o: dict) -> str:
    L = [_kv("Name", M.name_of(o))]
    if M.namespaced(o["kind"]):
        L.append(_kv("Namespace", M.ns_of(o)))
    L += [_kv("Labels", _labels(o)), _kv("Annotations", _annotations(o))]
    kind = o["kind"]
    if kind == "ConfigMap":
        L.append("\nData\n====")
        for k, v in (o.get("data") or {}).items():
            L.append(f"{k}:\n----\n{v}\n")
    elif kind == "Secret":
        L.append(_kv("Type", o.get("type", "Opaque")))
        L.append("\nData\n====")
        for k, v in (o.get("data") or {}).items():
            L.append(f"{k}:  {len(M.unb64(v))} bytes")
    elif kind == "ServiceAccount":
        L.append(_kv("Image pull secrets", ", ".join(s["name"] for s in o.get("imagePullSecrets") or []) or "<none>"))
        L.append(_kv("Mountable secrets", "<none>"))
        L.append(_kv("Tokens", "<none>"))
    elif kind in ("Role", "ClusterRole"):
        L.append("PolicyRule:")
        L.append("  Resources  Non-Resource URLs  Resource Names  Verbs")
        L.append("  ---------  -----------------  --------------  -----")
        for r in o.get("rules") or []:
            res = ",".join(r.get("resources") or [])
            grp = [g for g in r.get("apiGroups") or [] if g]
            res_txt = res + (f".{grp[0]}" if grp else "")
            L.append(f"  {res_txt}  []  []  [{' '.join(r.get('verbs') or [])}]")
    elif kind in ("RoleBinding", "ClusterRoleBinding"):
        ref = o.get("roleRef") or {}
        L.append("Role:")
        L.append(f"  Kind:  {ref.get('kind')}")
        L.append(f"  Name:  {ref.get('name')}")
        L.append("Subjects:")
        L.append("  Kind            Name  Namespace")
        L.append("  ----            ----  ---------")
        for s in o.get("subjects") or []:
            L.append(f"  {s.get('kind').ljust(15)} {s.get('name')}  {s.get('namespace', '')}")
    elif kind == "ResourceQuota":
        hard = o["spec"].get("hard") or {}
        used = (o.get("status") or {}).get("used") or {}
        L.append("Resource  Used  Hard")
        L.append("--------  ----  ----")
        for k, v in hard.items():
            L.append(f"{k}  {used.get(k, 0)}  {v}")
    elif kind == "StorageClass":
        L.append(_kv("Provisioner", o.get("provisioner", "")))
        L.append(_kv("ReclaimPolicy", o.get("reclaimPolicy", "Delete")))
        L.append(_kv("VolumeBindingMode", o.get("volumeBindingMode", "Immediate")))
    elif kind == "Namespace":
        L.append(_kv("Status", "Terminating" if o["metadata"].get("deletionTimestamp") else "Active"))
    elif kind == "PriorityClass":
        L.append(_kv("Value", o.get("value", 0)))
        L.append(_kv("GlobalDefault", str(bool(o.get("globalDefault"))).lower()))
        L.append(_kv("PreemptionPolicy", o.get("preemptionPolicy", "PreemptLowerPriority")))
        L.append(_kv("Description", o.get("description", "")))
    elif kind == "CustomResourceDefinition":
        names = o["spec"]["names"]
        L += [_kv("API Version", o["apiVersion"]), _kv("Kind", kind), "Spec:", f"  Group:  {o['spec']['group']}",
              "  Names:", f"    Kind:      {names['kind']}", f"    Plural:    {names['plural']}", f"    Singular:  {names.get('singular', '')}",
              f"  Scope:  {o['spec']['scope']}", "  Versions:"]
        for v in o["spec"]["versions"]:
            L += [f"    Name:     {v['name']}", f"    Served:   {str(bool(v.get('served'))).lower()}",
                  f"    Storage:  {str(bool(v.get('storage'))).lower()}"]
        L.append("Conditions:")
        L += [f"  {c['type'].ljust(20)}{c['status']}  {c['reason']}" for c in (o.get("status") or {}).get("conditions") or []]
    elif kind == "VolumeSnapshot":
        st, source = o.get("status") or {}, o["spec"].get("source") or {}
        L += ["Spec:", "  Source:", f"    Persistent Volume Claim Name:  {source.get('persistentVolumeClaimName', '')}",
              f"  Volume Snapshot Class Name:      {o['spec'].get('volumeSnapshotClassName', '')}", "Status:",
              f"  Bound Volume Snapshot Content Name:  {st.get('boundVolumeSnapshotContentName', '')}",
              f"  Creation Time:                       {st.get('creationTime', '')}",
              f"  Ready To Use:                        {str(bool(st.get('readyToUse'))).lower()}",
              f"  Restore Size:                        {st.get('restoreSize', '')}"]
        if st.get("error"):
            L.append(f"  Error:\n    Message:  {st['error']['message']}")
    elif kind in ("VolumeSnapshotClass", "VolumeSnapshotContent"):
        L.append(M.dump_yaml({k: v for k, v in o.items() if k not in ("metadata", "apiVersion", "kind")}).rstrip("\n"))
    elif kind == "RuntimeClass":
        L.append(_kv("Handler", o.get("handler", "")))
        for key, value in (((o.get("overhead") or {}).get("podFixed")) or {}).items():
            L.append(_kv(f"Overhead {key}", value))
    elif kind == "PersistentVolume":
        L.append(_kv("Status", (o.get("status") or {}).get("phase", "Available")))
        L.append(_kv("Capacity", (o["spec"].get("capacity") or {}).get("storage", "")))
        L.append(_kv("Access Modes", ",".join(o["spec"].get("accessModes") or [])))
        L.append(_kv("Reclaim Policy", o["spec"].get("persistentVolumeReclaimPolicy", "Retain")))
    L.append(_events_block(state, o))
    return "\n".join(L)


def describe_vpa(state: dict, o: dict) -> str:
    spec = o["spec"]
    ref = spec.get("targetRef") or {}
    L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("Labels", _labels(o)), "Spec:",
         f"  Target Ref:  {ref.get('kind')}/{ref.get('name')}",
         f"  Update Mode: {(spec.get('updatePolicy') or {}).get('updateMode', 'Auto')}", "Status:",
         "  Recommendation:"]
    found = ((o.get("status") or {}).get("recommendation") or {}).get("containerRecommendations") or []
    if not found:
        L.append("    <none> (the recommender needs a target workload and metrics-server)")
    for r in found:
        L.append(f"    Container Name:  {r['containerName']}")
        for title, key in (("Lower Bound", "lowerBound"), ("Target", "target"), ("Uncapped Target", "uncappedTarget"),
                           ("Upper Bound", "upperBound")):
            L.append(f"    {title}:")
            L += [f"      {res}:  {value}" for res, value in r[key].items()]
    L.append(_events_block(state, o))
    return "\n".join(L)


DESCRIBERS = {"VerticalPodAutoscaler": describe_vpa, "DaemonSet": describe_daemonset, "StatefulSet": describe_statefulset, "Job": describe_job, "CronJob": describe_cronjob, "HorizontalPodAutoscaler": describe_hpa,
              "LimitRange": describe_limitrange, "Pod": describe_pod, "Deployment": describe_deployment, "ReplicaSet": describe_replicaset, "Service": describe_service,
              "Node": describe_node, "PersistentVolumeClaim": describe_pvc, "Ingress": describe_ingress, "NetworkPolicy": describe_netpol,
              "PodDisruptionBudget": describe_pdb}


@M.scoped
def describe(state: dict, o: dict) -> str:
    if o["kind"] in M.custom_definitions():
        L = [_kv("Name", M.name_of(o)), _kv("Namespace", M.ns_of(o)), _kv("Labels", _labels(o)), _kv("Annotations", _annotations(o))]
        return "\n".join(L + k8s_crd.describe_lines(o) + [_events_block(state, o)])
    return DESCRIBERS.get(o["kind"], describe_gateway_api if o["kind"] in ("GatewayClass", "Gateway", "HTTPRoute") else describe_generic)(state, o)
