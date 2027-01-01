"""More controllers for the graded Kubernetes model: StatefulSet, Job, CronJob, HorizontalPodAutoscaler, LimitRange
admission, init containers, run-to-completion containers, resource metrics (`kubectl top`) and node disk pressure.

`k8s_ctl.reconcile` calls into this module; nothing here is wall-clock driven (a cron schedule is compared with the
lab clock, which only moves when the learner changes something), so the same actions always give the same cluster.

What it deliberately simplifies (labs repeat the relevant parts in their limitations):
* A container has no real process. What it does when it starts comes from the image contract (`k8s_world.imgdef`) plus,
  for `sh -c` scripts, a tiny interpreter that understands waiting loops (`until nslookup ...`, `until nc -z ...`),
  `exit N`, `sleep`, `echo` and a few probes. Any other command fails with `not found`, never silently succeeds.
* CPU/memory usage is synthetic: a lab may declare the load a workload is under (`state["load"]`), pods share it evenly.
* The HPA jumps straight to the replica count its formula gives (no 5 minute stabilisation window, no 2x scale-up cap).
"""

from __future__ import annotations

import copy
import math
import re
import shlex
from typing import Any

from . import k8s_api as A
from . import k8s_sched
from . import k8s_admission
from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N
from .k8s_model import K8sError

TERMINAL = ("Succeeded", "Failed")


# --------------------------------------------------------------------------- small helpers

def is_terminal(pod: dict) -> bool:
    return (pod.get("status") or {}).get("phase") in TERMINAL


def is_active(pod: dict) -> bool:
    return not C.is_terminating(pod) and not is_terminal(pod)


def _owned_pods(state: dict, owner: dict) -> list[dict]:
    return [p for p in M.listing(state, "Pod", M.ns_of(owner)) if C._is_owned(p, owner)]


def _owner_ref(owner: dict, api: str) -> dict:
    return {"apiVersion": api, "kind": owner["kind"], "name": M.name_of(owner), "uid": owner["metadata"]["uid"],
            "controller": True, "blockOwnerDeletion": True}


def _evt(state: dict, obj: dict, etype: str, reason: str, msg: str, source: str) -> None:
    A.record_event(state, obj, etype, reason, msg, source=source)


# --------------------------------------------------------------------------- LimitRange + admission

def _qty(res: str, v: Any) -> int:
    return M.parse_cpu(v) if res == "cpu" else M.parse_mem(v)


def _fmt(res: str, n: int) -> str:
    return M.fmt_cpu(n) if res == "cpu" else (M.fmt_mem(n) or "0")


def limitranges(state: dict, ns: str) -> list[dict]:
    return M.listing(state, "LimitRange", ns)


def apply_limitrange_defaults(state: dict, ns: str, spec: dict) -> None:
    """Defaulting half of the LimitRanger admission plugin: containers without limits/requests get the namespace defaults."""
    for lr in limitranges(state, ns):
        for item in (lr.get("spec") or {}).get("limits") or []:
            if item.get("type") != "Container":
                continue
            dflt, dreq = item.get("default") or {}, item.get("defaultRequest") or {}
            for c in (spec.get("containers") or []) + (spec.get("initContainers") or []):
                res = c.setdefault("resources", {})
                lim, req = res.setdefault("limits", {}), res.setdefault("requests", {})
                for r, v in dflt.items():
                    lim.setdefault(r, v)
                for r, v in dreq.items():
                    req.setdefault(r, v)
                for r in dflt:
                    if r not in req and r in lim and r not in dreq:
                        req[r] = lim[r]
                if not lim:
                    res.pop("limits", None)
                if not req:
                    res.pop("requests", None)
                if not res:
                    c.pop("resources", None)


def limitrange_violations(state: dict, ns: str, spec: dict) -> list[str]:
    errs: list[str] = []
    for lr in limitranges(state, ns):
        for item in (lr.get("spec") or {}).get("limits") or []:
            if item.get("type") != "Container":
                continue
            for c in (spec.get("containers") or []) + (spec.get("initContainers") or []):
                res = c.get("resources") or {}
                lim, req = res.get("limits") or {}, res.get("requests") or {}
                for r in ("cpu", "memory"):
                    mx, mn = (item.get("max") or {}).get(r), (item.get("min") or {}).get(r)
                    ratio = (item.get("maxLimitRequestRatio") or {}).get(r)
                    if mx is not None:
                        if r in lim and _qty(r, lim[r]) > _qty(r, mx):
                            errs.append(f"maximum {r} usage per Container is {mx}, but limit is {lim[r]}")
                        elif r not in lim and r in req and _qty(r, req[r]) > _qty(r, mx):
                            errs.append(f"maximum {r} usage per Container is {mx}, but request is {req[r]}")
                    if mn is not None:
                        if r in req and _qty(r, req[r]) < _qty(r, mn):
                            errs.append(f"minimum {r} usage per Container is {mn}, but request is {req[r]}")
                        elif r in lim and _qty(r, lim[r]) < _qty(r, mn):
                            errs.append(f"minimum {r} usage per Container is {mn}, but limit is {lim[r]}")
                    if ratio is not None and r in lim and r in req and _qty(r, req[r]):
                        got = _qty(r, lim[r]) / _qty(r, req[r])
                        if got > float(ratio):
                            errs.append(f"{r} max limit to request ratio per Container is {ratio}, but provided ratio is {got:.6f}")
    return errs


def _quota_missing(state: dict, ns: str, pod: dict) -> str | None:
    """`must specify ...` half of the quota admission: a quota on requests/limits needs every container to declare them."""
    for q in M.listing(state, "ResourceQuota", ns):
        hard = (q["spec"].get("hard") or {})
        need = [r for r in ("limits.cpu", "limits.memory", "requests.cpu", "requests.memory") if r in hard]
        # a bare "cpu"/"memory" key in a quota means requests.*
        for bare, full in (("cpu", "requests.cpu"), ("memory", "requests.memory")):
            if bare in hard and full not in need:
                need.append(full)
        if not need:
            continue
        parts = []
        for res in sorted(need):
            kind, _, r = res.partition(".")
            names = []
            for c in (pod["spec"].get("containers") or []):
                got = ((c.get("resources") or {}).get("limits" if kind == "limits" else "requests") or {}).get(r)
                if got in (None, ""):
                    names.append(c["name"])
            if names:
                parts.append(f"{res} for: {','.join(names)}")
        if parts:
            return f'pods "{M.name_of(pod)}" is forbidden: failed quota: {M.name_of(q)}: must specify {"; ".join(parts)}'
    return None


def admit_pod(state: dict, ns: str, pod: dict) -> str | None:
    """Pod Security, LimitRange defaulting and validation, then ResourceQuota. Returns the API error text or None."""
    from . import k8s_openshift
    refused = (k8s_openshift.admit(state, ns, pod) or k8s_admission.admit(state, ns, pod)
               or k8s_sched.admit_runtime(state, pod))
    if refused:
        return refused
    if state.get("company"):
        _inject_mesh_sidecar(state, ns, pod)
    apply_vpa(state, ns, pod)
    apply_limitrange_defaults(state, ns, pod["spec"])
    errs = limitrange_violations(state, ns, pod["spec"])
    if errs:
        return f'pods "{M.name_of(pod)}" is forbidden: [{", ".join(errs)}]'
    miss = _quota_missing(state, ns, pod)
    if miss:
        return miss
    return C._quota_check(state, ns, pod)


def _inject_mesh_sidecar(state: dict, ns: str, pod: dict) -> None:
    """What Istio's admission webhook does on the company cluster once `istioctl install` has run."""
    space = M.get(state, "Namespace", "", ns)
    if space is None or M.labels_of(space).get("istio-injection") != "enabled":
        return
    images = [c["image"] for p in M.listing(state, "Pod", "istio-system") if M.name_of(p).startswith("istiod")
              for c in p["spec"]["containers"]]
    if not images or any(c["name"] == "istio-proxy" for c in pod["spec"]["containers"]):
        return
    pod["spec"]["containers"].append({"name": "istio-proxy", "image": images[0].replace("/pilot:", "/proxyv2:")})


def admit_pvc(state: dict, pvc: dict) -> str | None:
    ns = M.ns_of(pvc)
    req = ((pvc["spec"].get("resources") or {}).get("requests") or {}).get("storage")
    if not req:
        return None
    for lr in limitranges(state, ns):
        for item in (lr.get("spec") or {}).get("limits") or []:
            if item.get("type") != "PersistentVolumeClaim":
                continue
            mx, mn = (item.get("max") or {}).get("storage"), (item.get("min") or {}).get("storage")
            if mx and M.parse_mem(req) > M.parse_mem(mx):
                return f'persistentvolumeclaims "{M.name_of(pvc)}" is forbidden: maximum storage usage per PersistentVolumeClaim is {mx}, but request is {req}'
            if mn and M.parse_mem(req) < M.parse_mem(mn):
                return f'persistentvolumeclaims "{M.name_of(pvc)}" is forbidden: minimum storage usage per PersistentVolumeClaim is {mn}, but request is {req}'
    for q in M.listing(state, "ResourceQuota", ns):
        hard = q["spec"].get("hard") or {}
        if "persistentvolumeclaims" in hard:
            n = len(M.listing(state, "PersistentVolumeClaim", ns))
            if n + 1 > int(hard["persistentvolumeclaims"]):
                return (f'persistentvolumeclaims "{M.name_of(pvc)}" is forbidden: exceeded quota: {M.name_of(q)}, requested: persistentvolumeclaims=1, '
                        f'used: persistentvolumeclaims={n}, limited: persistentvolumeclaims={hard["persistentvolumeclaims"]}')
        if "requests.storage" in hard:
            used = sum(M.parse_mem(((o["spec"].get("resources") or {}).get("requests") or {}).get("storage")) for o in M.listing(state, "PersistentVolumeClaim", ns))
            if used + M.parse_mem(req) > M.parse_mem(hard["requests.storage"]):
                return (f'persistentvolumeclaims "{M.name_of(pvc)}" is forbidden: exceeded quota: {M.name_of(q)}, requested: requests.storage={req}, '
                        f'used: requests.storage={M.fmt_mem(used)}, limited: requests.storage={hard["requests.storage"]}')
    return None


def validate_limitrange(o: dict) -> list[tuple[str, str]]:
    out = []
    for i, item in enumerate((o.get("spec") or {}).get("limits") or []):
        if item.get("type") not in ("Container", "Pod", "PersistentVolumeClaim"):
            out.append((f"spec.limits[{i}].type", f'Unsupported value: "{item.get("type")}"'))
            continue
        for r in set((item.get("max") or {})) | set((item.get("min") or {})) | set((item.get("default") or {})):
            vals = {k: (item.get(k) or {}).get(r) for k in ("min", "defaultRequest", "default", "max")}
            try:
                nums = {k: _qty(r, v) for k, v in vals.items() if v is not None}
            except (K8sError, ValueError):
                out.append((f"spec.limits[{i}]", f'Invalid value: unable to parse quantity for {r}'))
                continue
            order = [k for k in ("min", "defaultRequest", "default", "max") if k in nums]
            for a, b in zip(order, order[1:]):
                if nums[a] > nums[b]:
                    msg = {("min", "default"): "min value must be less than or equal to default value",
                           ("min", "max"): "min value must be less than or equal to max value",
                           ("default", "max"): "default value must be less than or equal to max value",
                           ("defaultRequest", "default"): "default request value must be less than or equal to default limit value",
                           ("min", "defaultRequest"): "min value must be less than or equal to default request value",
                           ("defaultRequest", "max"): "default request value must be less than or equal to max value"}.get((a, b), f"{a} must be <= {b}")
                    out.append((f"spec.limits[{i}].{b}[{r}]", f"Invalid value: {vals[a]}: {msg}"))
    return out


# --------------------------------------------------------------------------- pod spawning shared by the workload controllers

def spawn_pod(state: dict, owner: dict, api: str, name: str, tpl: dict, *, labels: dict | None = None, hostname: str = "",
              subdomain: str = "", volumes: list | None = None, source: str = "statefulset-controller") -> dict | None:
    ns = M.ns_of(owner)
    meta_labels = dict((tpl.get("metadata") or {}).get("labels") or {})
    meta_labels.update(labels or {})
    pod = {"apiVersion": "v1", "kind": "Pod",
           "metadata": {"name": name, "namespace": ns, "labels": meta_labels,
                        "annotations": dict((tpl.get("metadata") or {}).get("annotations") or {}),
                        "ownerReferences": [_owner_ref(owner, api)]},
           "spec": copy.deepcopy(tpl["spec"]), "status": {"phase": "Pending"}}
    A.pod_spec_defaults(pod["spec"])
    if hostname:
        pod["spec"]["hostname"] = hostname
    if subdomain:
        pod["spec"]["subdomain"] = subdomain
    for v in volumes or []:
        vols = pod["spec"].setdefault("volumes", [])
        vols[:] = [x for x in vols if x.get("name") != v["name"]] + [v]
    sa_name = pod["spec"].get("serviceAccountName", "default")
    sa = M.get(state, "ServiceAccount", ns, sa_name)
    if sa is None:
        _evt(state, owner, "Warning", "FailedCreate",
             f'create Pod {name} in {owner["kind"]} {M.name_of(owner)} failed error: pods "{name}" is forbidden: error looking up service account {ns}/{sa_name}: serviceaccount "{sa_name}" not found', source)
        return None
    A._new_meta(state, pod)
    err = admit_pod(state, ns, pod)
    if err:
        owner.setdefault("status", {})["_failedCreate"] = err
        _evt(state, owner, "Warning", "FailedCreate", f"create Pod {name} in {owner['kind']} {M.name_of(owner)} failed error: {err}", source)
        return None
    owner.get("status", {}).pop("_failedCreate", None)
    have = {s.get("name") for s in pod["spec"].get("imagePullSecrets") or []}
    for s in sa.get("imagePullSecrets") or []:
        if s.get("name") not in have:
            pod["spec"].setdefault("imagePullSecrets", []).append({"name": s["name"]})
    if state.get("_setup"):
        pod["_aged"] = True
    M.objs(state, "Pod")[M.key("Pod", ns, name)] = pod
    _evt(state, owner, "Normal", "SuccessfulCreate", f"create Pod {name} in {owner['kind']} {M.name_of(owner)} successful", source)
    return pod


# --------------------------------------------------------------------------- StatefulSet

def _ordinal(pod: dict, sts_name: str) -> int | None:
    m = re.fullmatch(re.escape(sts_name) + r"-(\d+)", M.name_of(pod))
    return int(m.group(1)) if m else None


def sts_revision(sts: dict) -> str:
    return f"{M.name_of(sts)}-{M.det_hash(C._canon_template(sts['spec']['template']), 9)}"


def _statefulsets(state: dict) -> None:
    for sts in M.listing(state, "StatefulSet"):
        ns, name = M.ns_of(sts), M.name_of(sts)
        spec = sts["spec"]
        n = int(spec.get("replicas", 1))
        policy = spec.get("podManagementPolicy", "OrderedReady")
        rev = sts_revision(sts)
        pods = {}
        for p in _owned_pods(state, sts):
            o = _ordinal(p, name)
            if o is not None:
                pods[o] = p
        for o in sorted(pods, reverse=True):
            if o >= n and not C.is_terminating(pods[o]):
                M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(pods[o])), None)
                pods.pop(o)
                if policy == "OrderedReady":
                    break
        vcts = spec.get("volumeClaimTemplates") or []
        blocked = False
        for i in range(n):
            p = pods.get(i)
            if p is not None:
                if policy == "OrderedReady" and not (C.pod_ready(p) and is_active(p)):
                    blocked = True
                    break
                continue
            vols = []
            sel = (spec.get("selector") or {}).get("matchLabels") or {}
            for vct in vcts:
                vname = (vct.get("metadata") or {}).get("name")
                cname = f"{vname}-{name}-{i}"
                if M.get(state, "PersistentVolumeClaim", ns, cname) is None:
                    pvc = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
                           "metadata": {"name": cname, "namespace": ns, "labels": dict(sel)},
                           "spec": copy.deepcopy(vct.get("spec") or {}), "status": {"phase": "Pending"}}
                    pvc["spec"].setdefault("volumeMode", "Filesystem")
                    A._new_meta(state, pvc)
                    err = admit_pvc(state, pvc)
                    if err:
                        _evt(state, sts, "Warning", "FailedCreate", f"create Claim {cname} Pod {name}-{i} in StatefulSet {name} failed error: {err}", "statefulset-controller")
                        blocked = True
                        break
                    M.objs(state, "PersistentVolumeClaim")[M.key("PersistentVolumeClaim", ns, cname)] = pvc
                    _evt(state, sts, "Normal", "SuccessfulCreate", f"create Claim {cname} Pod {name}-{i} in StatefulSet {name} success", "statefulset-controller")
                vols.append({"name": vname, "persistentVolumeClaim": {"claimName": cname}})
            if blocked:
                break
            pod = spawn_pod(state, sts, "apps/v1", f"{name}-{i}", spec["template"],
                            labels={"controller-revision-hash": rev, "statefulset.kubernetes.io/pod-name": f"{name}-{i}", "apps.kubernetes.io/pod-index": str(i)},
                            hostname=f"{name}-{i}", subdomain=spec.get("serviceName", ""), volumes=vols)
            if pod is None:
                blocked = True
                break
            pods[i] = pod
            if policy == "OrderedReady":
                break
        # rolling update: highest outdated ordinal first, one at a time, only while everything else is Ready
        ut = (spec.get("updateStrategy") or {}).get("type", "RollingUpdate")
        if ut == "RollingUpdate" and not blocked and len(pods) == n and n:
            part = int(((spec.get("updateStrategy") or {}).get("rollingUpdate") or {}).get("partition", 0))
            if all(C.pod_ready(p) for p in pods.values()):
                for o in sorted(pods, reverse=True):
                    if o >= part and M.labels_of(pods[o]).get("controller-revision-hash") != rev:
                        M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(pods[o])), None)
                        _evt(state, sts, "Normal", "SuccessfulDelete", f"delete Pod {M.name_of(pods[o])} in StatefulSet {name} successful", "statefulset-controller")
                        break


def _sts_status(state: dict) -> None:
    for sts in M.listing(state, "StatefulSet"):
        pods = [p for p in _owned_pods(state, sts) if not C.is_terminating(p)]
        rev = sts_revision(sts)
        ready = sum(1 for p in pods if C.pod_ready(p))
        updated = sum(1 for p in pods if M.labels_of(p).get("controller-revision-hash") == rev)
        keep = {k: v for k, v in (sts.get("status") or {}).items() if k.startswith("_")}
        prev_rev = (sts.get("status") or {}).get("currentRevision") or rev
        sts["status"] = {**keep, "observedGeneration": sts["metadata"].get("generation", 1), "replicas": len(pods), "readyReplicas": ready,
                         "currentReplicas": len(pods) - updated if updated != len(pods) else len(pods), "updatedReplicas": updated, "availableReplicas": ready,
                         "currentRevision": prev_rev if updated != len(pods) else rev, "updateRevision": rev}


# --------------------------------------------------------------------------- DaemonSet rolling update

def ds_revision(ds: dict) -> str:
    return M.det_hash(C._canon_template(ds["spec"]["template"]), 9)


def ds_rolling_update(state: dict, ds: dict, pods: list[dict]) -> None:
    """One outdated pod at a time (maxUnavailable, default 1), and only while the cluster of pods is otherwise ready."""
    if (ds["spec"].get("updateStrategy") or {}).get("type") == "OnDelete":
        return
    rev = ds_revision(ds)
    ru = (ds["spec"].get("updateStrategy") or {}).get("rollingUpdate") or {}
    max_unavail = max(1, C._int_or_percent(ru.get("maxUnavailable", 1), max(1, len(pods)), False))
    unavailable = sum(1 for p in pods if not C.pod_ready(p))
    # An outdated pod that is already unavailable goes first: replacing it costs no availability.
    for p in sorted(pods, key=lambda p: (bool(C.pod_ready(p)), M.name_of(p))):
        if M.labels_of(p).get("controller-revision-hash") != rev and (not C.pod_ready(p) or unavailable < max_unavail):
            M.objs(state, "Pod").pop(M.key("Pod", M.ns_of(p), M.name_of(p)), None)
            _evt(state, ds, "Normal", "SuccessfulDelete", f"Deleted pod: {M.name_of(p)}", "daemonset-controller")
            break


# --------------------------------------------------------------------------- cron

def parse_cron(expr: str) -> list[set[int]] | None:
    expr = expr.strip()
    macros = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
    expr = macros.get(expr, expr)
    fields = expr.split()
    if len(fields) != 5:
        return None
    ranges = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 6)]
    out: list[set[int]] = []
    for f, (lo, hi) in zip(fields, ranges):
        vals: set[int] = set()
        for part in f.split(","):
            step = 1
            if "/" in part:
                part, s = part.split("/", 1)
                if not s.isdigit() or int(s) == 0:
                    return None
                step = int(s)
            if part in ("*", "?"):
                a, b = lo, hi
            elif "-" in part:
                x, _, y = part.partition("-")
                if not (x.isdigit() and y.isdigit()):
                    return None
                a, b = int(x), int(y)
            elif part.isdigit():
                a = int(part)
                b = hi if step != 1 else a
            else:
                return None
            if a < lo or b > (hi + (1 if hi == 6 else 0)) or a > b:
                return None
            vals.update(range(a, b + 1, step))
        out.append({v % 7 if hi == 6 else v for v in vals})
    return out


def cron_error(expr: str) -> str | None:
    """The API server's complaint about a schedule, or None when it parses."""
    raw = expr
    expr = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *",
            "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}.get(expr.strip(), expr).strip()
    if not expr:
        return "Required value"
    fields = expr.split()
    if len(fields) != 5:
        return f'Invalid value: "{raw}": expected exactly 5 fields, found {len(fields)}: [{" ".join(fields)}]' if fields else "Required value"
    ranges = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 6)]
    for f, (lo, hi) in zip(fields, ranges):
        for part in f.split(","):
            body = part.split("/")[0]
            if body in ("*", "?"):
                continue
            for tok in body.split("-"):
                if not tok.isdigit():
                    return f'Invalid value: "{raw}": failed to parse int from {tok}: strconv.Atoi: parsing "{tok}": invalid syntax'
                v = int(tok)
                if v > hi + (1 if hi == 6 else 0):
                    return f'Invalid value: "{raw}": End of range ({v}) above maximum ({hi}): {v}'
                if v < lo:
                    return f'Invalid value: "{raw}": Beginning of range ({v}) below minimum ({lo}): {v}'
    return None if parse_cron(expr) else f'Invalid value: "{raw}": invalid schedule'


def cron_matches(fields: list[set[int]], epoch: int) -> bool:
    import time
    t = time.gmtime(epoch)
    dow = (t.tm_wday + 1) % 7
    return (t.tm_min in fields[0] and t.tm_hour in fields[1] and t.tm_mday in fields[2] and t.tm_mon in fields[3] and dow in fields[4])


def cron_times(expr: str, start: int, end: int) -> list[int]:
    """Scheduled minute marks in (start, end] as epoch seconds, oldest first (capped)."""
    fields = parse_cron(expr)
    if not fields:
        return []
    out = []
    t = (start // 60 + 1) * 60
    while t <= end and len(out) < 500:
        if cron_matches(fields, t):
            out.append(t)
        t += 60
    return out


def _cronjobs(state: dict) -> None:
    now_clock = int(state.get("clock", 0))
    epoch_now = A.BASE_EPOCH + now_clock
    for cj in M.listing(state, "CronJob"):
        ns, name = M.ns_of(cj), M.name_of(cj)
        spec = cj["spec"]
        jobs = [j for j in M.listing(state, "Job", ns) if C._is_owned(j, cj) and (j["metadata"].get("annotations") or {}).get("cronjob.kubernetes.io/instantiate") != "manual"]
        st = cj.setdefault("status", {})
        st.setdefault("_lastEpoch", A.BASE_EPOCH + int(cj["metadata"].get("_t", 0)))
        if not spec.get("suspend") and parse_cron(spec.get("schedule", "")):
            due = cron_times(spec["schedule"], int(st["_lastEpoch"]), epoch_now)
            dl = spec.get("startingDeadlineSeconds")
            if dl is not None:
                due = [t for t in due if epoch_now - t <= int(dl)]
            if due:
                t = due[-1]
                active = [j for j in jobs if not _job_done(j)]
                policy = spec.get("concurrencyPolicy", "Allow")
                if policy == "Forbid" and active:
                    _evt(state, cj, "Normal", "JobAlreadyActive", f"Not starting job because prior execution is running and concurrency policy is Forbid", "cronjob-controller")
                else:
                    if policy == "Replace":
                        for j in active:
                            M.objs(state, "Job").pop(M.key("Job", ns, M.name_of(j)), None)
                    jt = copy.deepcopy(spec["jobTemplate"])
                    jname = f"{name}-{t // 60}"
                    job = {"apiVersion": "batch/v1", "kind": "Job",
                           "metadata": {"name": jname, "namespace": ns, "labels": dict((jt.get("metadata") or {}).get("labels") or {}),
                                        "annotations": dict((jt.get("metadata") or {}).get("annotations") or {}),
                                        "ownerReferences": [_owner_ref(cj, "batch/v1")]},
                           "spec": jt.get("spec") or {}}
                    A.default_object(state, job, ns)
                    A._new_meta(state, job)
                    job["metadata"]["_t"] = now_clock
                    M.objs(state, "Job")[M.key("Job", ns, jname)] = job
                    _evt(state, cj, "Normal", "SuccessfulCreate", f"Created job {jname}", "cronjob-controller")
                st["lastScheduleTime"] = A.iso(t - A.BASE_EPOCH)
                st["_lastSchedClock"] = now_clock
        st["_lastEpoch"] = epoch_now
        # history limits
        done_ok = sorted([j for j in jobs if _job_complete(j)], key=lambda j: j["metadata"].get("_t", 0))
        done_bad = sorted([j for j in jobs if _job_failed(j)], key=lambda j: j["metadata"].get("_t", 0))
        for lst, lim in ((done_ok, int(spec.get("successfulJobsHistoryLimit", 3))), (done_bad, int(spec.get("failedJobsHistoryLimit", 1)))):
            while len(lst) > lim:
                v = lst.pop(0)
                M.objs(state, "Job").pop(M.key("Job", ns, M.name_of(v)), None)
        live = [j for j in M.listing(state, "Job", ns) if C._is_owned(j, cj) and not _job_done(j)]
        st["active"] = [{"kind": "Job", "name": M.name_of(j), "namespace": ns} for j in live]


# --------------------------------------------------------------------------- Job

def _job_cond(job: dict, kind: str) -> bool:
    return any(c.get("type") == kind and c.get("status") == "True" for c in (job.get("status") or {}).get("conditions") or [])


def _job_complete(job: dict) -> bool:
    return _job_cond(job, "Complete")


def _job_failed(job: dict) -> bool:
    return _job_cond(job, "Failed")


def _job_done(job: dict) -> bool:
    return _job_complete(job) or _job_failed(job)


def _jobs(state: dict) -> None:
    now_clock = int(state.get("clock", 0))
    for job in M.listing(state, "Job"):
        ns, name = M.ns_of(job), M.name_of(job)
        spec = job["spec"]
        st = job.setdefault("status", {})
        if _job_done(job):
            for p in _owned_pods(state, job):
                if is_active(p):
                    M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(p)), None)
            continue
        if spec.get("suspend"):
            for p in _owned_pods(state, job):
                if is_active(p):
                    M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(p)), None)
            st["conditions"] = [{"type": "Suspended", "status": "True", "reason": "JobSuspended", "message": "Job suspended"}]
            continue
        st["conditions"] = [c for c in st.get("conditions") or [] if c.get("type") != "Suspended"]
        completions = int(spec.get("completions", 1)) if spec.get("completions") is not None else None
        parallelism = int(spec.get("parallelism", 1))
        backoff = int(spec.get("backoffLimit", 6))
        pods = _owned_pods(state, job)
        succeeded = [p for p in pods if (p.get("status") or {}).get("phase") == "Succeeded"]
        failed = [p for p in pods if (p.get("status") or {}).get("phase") == "Failed"]
        restarts = sum(int(c.get("restartCount", 0)) for p in pods if is_active(p) and (p["spec"].get("restartPolicy") == "OnFailure")
                       for c in (p.get("status") or {}).get("containerStatuses") or [])
        active = [p for p in pods if is_active(p)]
        st.setdefault("startTime", A.iso(int(job["metadata"].get("_t", now_clock))))
        # activeDeadlineSeconds against the image's declared run time
        dl = spec.get("activeDeadlineSeconds")
        if dl is not None:
            longest = max([int((p.get("_run") or {}).get("seconds", 0)) for p in active] or [0])
            if longest > int(dl):
                _finish_job(state, job, "Failed", "DeadlineExceeded", "Job was active longer than specified deadline")
                continue
        if len(failed) + restarts > backoff:
            _finish_job(state, job, "Failed", "BackoffLimitExceeded", "Job has reached the specified backoff limit")
            continue
        want_done = completions if completions is not None else 1
        if len(succeeded) >= want_done:
            _finish_job(state, job, "Complete", "", "")
            continue
        room = min(parallelism, want_done - len(succeeded)) - len(active)
        for _ in range(max(0, room)):
            serial = int(job.get("_serial", 0)) + 1
            job["_serial"] = serial
            pname = f"{name}-{M.det_suffix(name + job['metadata']['uid'] + str(serial))}"
            tpl = spec["template"]
            pod = spawn_pod(state, job, "batch/v1", pname, tpl,
                            labels={"job-name": name, "batch.kubernetes.io/job-name": name, "controller-uid": job["metadata"]["uid"],
                                    "batch.kubernetes.io/controller-uid": job["metadata"]["uid"]}, source="job-controller")
            if pod is None:
                break
        st["_pending"] = True


def _finish_job(state: dict, job: dict, kind: str, reason: str, message: str) -> None:
    st = job.setdefault("status", {})
    conds = [c for c in st.get("conditions") or [] if c.get("type") not in ("Complete", "Failed")]
    conds.append({"type": kind, "status": "True", "reason": reason, "message": message})
    st["conditions"] = conds
    st["completionTime"] = A.iso(int(state.get("clock", 0))) if kind == "Complete" else st.get("completionTime")
    if kind == "Complete":
        _evt(state, job, "Normal", "Completed", "Job completed", "job-controller")
    else:
        _evt(state, job, "Warning", reason, message, "job-controller")


def _job_status(state: dict) -> None:
    for job in M.listing(state, "Job"):
        pods = _owned_pods(state, job)
        st = job.setdefault("status", {})
        st["active"] = sum(1 for p in pods if is_active(p))
        st["succeeded"] = sum(1 for p in pods if (p.get("status") or {}).get("phase") == "Succeeded")
        failed = sum(1 for p in pods if (p.get("status") or {}).get("phase") == "Failed")
        failed += sum(int(c.get("restartCount", 0)) for p in pods if is_active(p) and p["spec"].get("restartPolicy") == "OnFailure"
                      for c in (p.get("status") or {}).get("containerStatuses") or [])
        st["failed"] = failed
        st["ready"] = sum(1 for p in pods if is_active(p) and C.pod_ready(p))
        for k in ("active", "succeeded", "failed"):
            if not st[k]:
                st.pop(k, None) if k != "ready" else None


# --------------------------------------------------------------------------- metrics, HPA

def workload_of(state: dict, pod: dict) -> tuple[str, str] | None:
    ref = C.owner_ref(pod)
    if not ref:
        return None
    if ref["kind"] == "ReplicaSet":
        rs = M.get(state, "ReplicaSet", M.ns_of(pod), ref["name"])
        r2 = C.owner_ref(rs) if rs else None
        return (r2["kind"], r2["name"]) if r2 else ("ReplicaSet", ref["name"])
    return ref["kind"], ref["name"]


def metrics_ready(state: dict) -> bool:
    d = M.get(state, "Deployment", "kube-system", "metrics-server")
    if d is None:
        return False
    return any(C.pod_ready(p) for p in C.pods_of_deployment(state, d))


def _image_def(state: dict, pod: dict) -> dict:
    for c in pod["spec"].get("containers") or []:
        _, _, d = M.lookup_image(state, c["image"])
        if d:
            return d
    return {}


def pod_usage(state: dict, pod: dict) -> tuple[int, int]:
    """(millicores, bytes) the metrics API reports for a running pod."""
    wl = workload_of(state, pod)
    defn = _image_def(state, pod)
    mem = int(defn.get("mem_mb", 16)) * 1024 * 1024
    cpu = int(defn.get("idle_cpu_m", 3))
    if wl:
        ld = (state.get("load") or {}).get(f"{M.ns_of(pod)}/{wl[0]}/{wl[1]}")
        if ld:
            peers = [p for p in M.listing(state, "Pod", M.ns_of(pod)) if workload_of(state, p) == wl and C.pod_ready(p)]
            n = max(1, len(peers))
            cpu = int(ld.get("cpu_m", cpu) / n)
            if ld.get("memory_mi"):
                mem = int(ld["memory_mi"] * 1024 * 1024 / n)
    return cpu, mem


def node_usage_metrics(state: dict, node: dict) -> tuple[int, int]:
    name = M.name_of(node)
    cpu, mem = 250, 900 * 1024 * 1024
    for p in M.objs(state, "Pod").values():
        if p["spec"].get("nodeName") == name and C.pod_ready(p):
            c, m = pod_usage(state, p)
            cpu += c
            mem += m
    return cpu, mem


def _target_pods(state: dict, tgt: dict) -> list[dict]:
    if tgt["kind"] == "Deployment":
        return [p for p in C.pods_of_deployment(state, tgt) if is_active(p)]
    return [p for p in _owned_pods(state, tgt) if is_active(p)]


def _hpa_cond(t: str, status: str, reason: str, msg: str) -> dict:
    return {"type": t, "status": status, "reason": reason, "message": msg}


def _hpas(state: dict) -> None:
    for hpa in M.listing(state, "HorizontalPodAutoscaler"):
        ns = M.ns_of(hpa)
        spec = hpa["spec"]
        ref = spec.get("scaleTargetRef") or {}
        st = hpa.setdefault("status", {})
        tgt = M.get(state, ref.get("kind", "Deployment"), ns, ref.get("name", "")) if ref.get("kind") in ("Deployment", "StatefulSet") else None
        mn, mx = int(spec.get("minReplicas", 1)), int(spec.get("maxReplicas", 1))
        if tgt is None:
            st["conditions"] = [_hpa_cond("AbleToScale", "False", "FailedGetScale",
                                          f'the HPA controller was unable to get the target\'s current scale: {ref.get("kind", "Deployment").lower()}s.apps "{ref.get("name")}" not found')]
            _evt(state, hpa, "Warning", "FailedGetScale", st["conditions"][0]["message"].replace("the HPA controller was unable to get the target's current scale: ", ""), "horizontal-pod-autoscaler")
            continue
        cur = int(tgt["spec"].get("replicas", 1))
        pods = _target_pods(state, tgt)
        st["currentReplicas"] = cur
        conds = [_hpa_cond("AbleToScale", "True", "SucceededGetScale", "the HPA controller was able to get the target's current scale")]
        metric = (spec.get("metrics") or [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": 80}}}])[0]
        rname = (metric.get("resource") or {}).get("name", "cpu")
        target_util = ((metric.get("resource") or {}).get("target") or {}).get("averageUtilization")
        if not metrics_ready(state):
            msg = ("the HPA was unable to compute the replica count: failed to get cpu utilization: unable to get metrics for resource cpu: "
                   "unable to fetch metrics from resource metrics API: the server is currently unable to handle the request (get pods.metrics.k8s.io)")
            conds.append(_hpa_cond("ScalingActive", "False", "FailedGetResourceMetric", msg))
            _evt(state, hpa, "Warning", "FailedGetResourceMetric", "failed to get cpu utilization: unable to get metrics for resource cpu: unable to fetch metrics from resource metrics API: the server is currently unable to handle the request (get pods.metrics.k8s.io)", "horizontal-pod-autoscaler")
            st["conditions"] = conds
            st.pop("currentMetrics", None)
            continue
        req_total, missing = 0, None
        for p in pods:
            for c in p["spec"].get("containers") or []:
                r = ((c.get("resources") or {}).get("requests") or {}).get(rname)
                if r in (None, ""):
                    missing = missing or (c["name"], M.name_of(p))
                else:
                    req_total += _qty(rname, r)
        if missing or not pods:
            if missing:
                msg = f"the HPA was unable to compute the replica count: failed to get {rname} utilization: missing request for {rname} in container {missing[0]} of Pod {missing[1]}"
                conds.append(_hpa_cond("ScalingActive", "False", "FailedGetResourceMetric", msg))
                _evt(state, hpa, "Warning", "FailedGetResourceMetric", f"failed to get {rname} utilization: missing request for {rname} in container {missing[0]} of Pod {missing[1]}", "horizontal-pod-autoscaler")
            else:
                conds.append(_hpa_cond("ScalingActive", "False", "ScalingDisabled" if cur == 0 else "FailedGetResourceMetric", "scaling is disabled since the replica count of the target is zero" if cur == 0 else "no running pods to measure"))
            st["conditions"] = conds
            st.pop("currentMetrics", None)
            continue
        use_total = sum(pod_usage(state, p)[0] if rname == "cpu" else pod_usage(state, p)[1] for p in pods if C.pod_ready(p))
        util = int(math.ceil(100.0 * use_total / req_total)) if req_total else 0
        tu = int(target_util or 80)
        ratio = util / tu if tu else 1.0
        desired = cur if abs(ratio - 1.0) <= 0.1 else int(math.ceil(len(pods) * ratio))
        limited_reason = None
        if desired > mx:
            desired, limited_reason = mx, ("TooManyReplicas", "the desired replica count is more than the maximum replica count")
        elif desired < mn:
            desired, limited_reason = mn, ("TooFewReplicas", "the desired replica count is less than the minimum replica count")
        conds.append(_hpa_cond("ScalingActive", "True", "ValidMetricFound", f"the HPA was able to successfully calculate a replica count from {rname} resource utilization (percentage of request)"))
        if limited_reason:
            conds.append(_hpa_cond("ScalingLimited", "True", *limited_reason))
        else:
            conds.append(_hpa_cond("ScalingLimited", "False", "DesiredWithinRange", "the desired count is within the acceptable range"))
        if desired != cur:
            direction = "above" if desired > cur else "below"
            tgt["spec"]["replicas"] = desired
            tgt["metadata"]["generation"] = int(tgt["metadata"].get("generation", 1)) + 1
            _evt(state, hpa, "Normal", "SuccessfulRescale", f"New size: {desired}; reason: {rname} resource utilization (percentage of request) {direction} target", "horizontal-pod-autoscaler")
            st["lastScaleTime"] = A.iso(int(state.get("clock", 0)))
        st["desiredReplicas"] = desired
        st["currentReplicas"] = int(tgt["spec"].get("replicas", 1))
        st["currentMetrics"] = [{"type": "Resource", "resource": {"name": rname, "current": {"averageUtilization": util, "averageValue": f"{use_total // max(1, len(pods))}m" if rname == "cpu" else ""}}}]
        st["conditions"] = conds


# --------------------------------------------------------------------------- node disk pressure

DISK_PRESSURE_AT = 0.85
DISK_CLEAR_AT = 0.80


def host_disk(node: dict) -> dict | None:
    return (node.get("_host") or {}).get("disk")


def disk_used_gb(disk: dict) -> float:
    return float(sum((disk.get("items") or {}).values()))


def node_pressure(node: dict) -> dict:
    """Pressure conditions the kubelet would report for this node's modelled disk."""
    disk = host_disk(node)
    cur = {c["type"]: c for c in (node.get("status") or {}).get("conditions") or []}
    was = cur.get("DiskPressure", {}).get("status") == "True"
    frac = (disk_used_gb(disk) / float(disk["size_gb"])) if disk else 0.0
    on = frac >= DISK_PRESSURE_AT or (was and frac > DISK_CLEAR_AT)
    if on:
        return {"DiskPressure": ("True", "KubeletHasDiskPressure", "kubelet has disk pressure")}
    return {}


# --------------------------------------------------------------------------- scripts and run-to-completion containers

_LOOP = re.compile(r"(?:^|[;\n&]\s*)(until|while)\s+(?P<cond>.+?)\s*;\s*do\s+(?P<body>.*?)\s*;?\s*done", re.S)


def _split_stmts(text: str) -> list[tuple[str, str]]:
    out, cur, sep, quote, i = [], "", ";", "", 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur += ch
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            cur += ch
            i += 1
            continue
        for s in ("&&", "||"):
            if text.startswith(s, i):
                out.append((cur.strip(), sep))
                cur, sep = "", s
                i += 2
                break
        else:
            if ch in ";\n":
                out.append((cur.strip(), sep))
                cur, sep = "", ";"
            else:
                cur += ch
            i += 1
            continue
    out.append((cur.strip(), sep))
    return [(c, s) for c, s in out if c]


def _external_ok(state: dict, host: str, port: int | None) -> bool | None:
    ext = (state.get("external_hosts") or {}).get(host)
    if ext is None:
        return None
    ports = ext.get("ports") or []
    return port is None or port in ports


def probe_cmd(state: dict, pod: dict, cmdline: str, files: dict | None = None) -> tuple[bool, str]:
    """Evaluate one probe-like command of a script: (succeeded, stdout)."""
    try:
        t = shlex.split(cmdline)
    except ValueError:
        return False, "sh: syntax error"
    if not t:
        return True, ""
    prog, a = t[0], t[1:]
    if prog in ("true", ":"):
        return True, ""
    if prog == "false":
        return False, ""
    if prog in ("test", "["):
        a = [x for x in a if x != "]"]
        if len(a) == 2 and a[0] in ("-f", "-s", "-e", "-r"):
            return (a[1] in (files or {}) and not a[1].endswith("/")), ""
        return False, ""
    if prog == "nslookup":
        if not a:
            return False, "nslookup: missing host name"
        ok, _ = N.dns_ok(state, pod)
        if not ok:
            return False, ";; connection timed out; no servers could be reached"
        host = a[0]
        hit = N.dns_lookup(state, host, M.ns_of(pod))
        if hit is not None:
            return True, f"Name:\t{hit[0]}\nAddress: {hit[1][0]}"
        return False, f"** server can't find {host}: NXDOMAIN"
    if prog in ("nc", "netcat"):
        host, port = None, None
        pos = [x for x in a if not x.startswith("-")]
        if len(pos) >= 2 and pos[1].isdigit():
            host, port = pos[0], int(pos[1])
        if host is None:
            return False, "nc: missing host and port"
        return _tcp(state, pod, host, port)
    if prog in ("pg_isready", "mysqladmin", "redis-cli"):
        host = ""
        for i, x in enumerate(a):
            if x in ("-h", "--host") and i + 1 < len(a):
                host = a[i + 1]
        port = {"pg_isready": 5432, "mysqladmin": 3306, "redis-cli": 6379}[prog]
        for i, x in enumerate(a):
            if x in ("-p", "--port") and i + 1 < len(a) and a[i + 1].isdigit():
                port = int(a[i + 1])
        return _tcp(state, pod, host, port)
    if prog in ("wget", "curl"):
        url = next((x for x in a if "://" in x or re.match(r"^[\w.-]+(:\d+)?(/.*)?$", x) and not x.startswith("-")), "")
        if not url:
            return False, f"{prog}: missing URL"
        res = N.http_request(state, pod, url)
        fail_flag = prog == "wget" or any(x in ("-f", "--fail", "-sf", "-fs", "-fsS", "-fsSL", "-sSf") for x in a)
        if not res["ok"]:
            return False, f"{prog}: ({res['errno']}) {res['error']}"
        if fail_flag and res["status"] >= 400:
            return False, f"{prog}: server returned error: HTTP/1.1 {res['status']}"
        return True, res["body"]
    return False, f"sh: {prog}: not found"


def _tcp(state: dict, pod: dict, host: str, port: int | None) -> tuple[bool, str]:
    ext = _external_ok(state, host, port)
    if ext is not None:
        return ext, "" if ext else f"nc: connect to {host} port {port} (tcp) failed: Connection refused"
    ok, _ = N.dns_ok(state, pod)
    if not ok:
        return False, f"nc: bad address '{host}'"
    res = N.http_request(state, pod, f"http://{host}:{port}/")
    return (True, f"{host} ({port}) open") if res["ok"] else (False, f"nc: connect to {host} port {port} (tcp) failed: Connection refused")


def run_script(state: dict, pod: dict, script: str, files: dict | None = None) -> dict:
    """Interpret an `sh -c` script. Returns {kind: running|completed|failed, code, log, seconds}."""
    log: list[str] = []
    seconds = 0
    # loops first: replace them with a placeholder statement the main pass resolves in order
    items: list[tuple[str, Any]] = []
    pos = 0
    for m in _LOOP.finditer(script):
        head = script[pos:m.start()]
        if head.strip(" ;&\n"):
            items.append(("stmts", head))
        items.append(("loop", (m.group(1), m.group("cond"), m.group("body"))))
        pos = m.end()
    tail = script[pos:]
    if tail.strip(" ;&\n") or not items:
        items.append(("stmts", tail))
    for kind, body in items:
        if kind == "loop":
            word, cond, lbody = body
            ok, out = _eval_cond(state, pod, cond, files)
            wants = ok if word == "while" else not ok
            if cond.strip() in ("true", ":") and word == "while":
                wants = True
            if wants:
                echo = re.findall(r"echo\s+(?:\"([^\"]*)\"|'([^']*)'|([^;]+))", lbody)
                for e in echo[:1]:
                    log.append(next((x for x in e if x), ""))
                return {"kind": "running", "code": 0, "log": log, "seconds": 10 ** 9}
            continue
        prev_rc = 0
        for stmt, sep in _split_stmts(body):
            if (sep == "&&" and prev_rc != 0) or (sep == "||" and prev_rc == 0):
                continue
            try:
                t = shlex.split(stmt)
            except ValueError:
                return {"kind": "failed", "code": 2, "log": log + ["sh: syntax error: unterminated quoted string"], "seconds": seconds}
            if not t:
                continue
            prog, a = t[0], t[1:]
            if prog == "echo":
                log.append(" ".join(a))
                prev_rc = 0
            elif prog == "exit":
                code = int(a[0]) if a and a[0].lstrip("-").isdigit() else prev_rc
                return {"kind": "completed" if code == 0 else "failed", "code": code, "log": log, "seconds": seconds}
            elif prog == "sleep":
                if a and a[0] in ("infinity", "inf"):
                    return {"kind": "running", "code": 0, "log": log, "seconds": 10 ** 9}
                seconds += int(float(a[0])) if a and re.fullmatch(r"[\d.]+", a[0]) else 0
                prev_rc = 0
            elif prog in ("touch", "mkdir", "chmod", "date", "hostname", "cd", "export", "set", "cp", "mv", "ln"):
                prev_rc = 0
            else:
                ok, out = probe_cmd(state, pod, stmt, files)
                if out:
                    log.append(out)
                prev_rc = 0 if ok else (127 if out.startswith("sh:") else 1)
        if prev_rc != 0:
            return {"kind": "failed", "code": prev_rc, "log": log, "seconds": seconds}
    return {"kind": "completed", "code": 0, "log": log, "seconds": seconds}


def _eval_cond(state: dict, pod: dict, cond: str, files: dict | None) -> tuple[bool, str]:
    cond = cond.strip()
    neg = cond.startswith("!")
    if neg:
        cond = cond[1:].strip()
    ok, out = probe_cmd(state, pod, cond, files)
    return (not ok if neg else ok), out


def container_run(state: dict, pod: dict, c: dict, defn: dict) -> dict:
    """What a started container does: runs forever, finishes, or fails. Used by init containers and run-to-completion pods."""
    cmd = list(c.get("command") or defn.get("entrypoint") or [])
    args = list(c.get("args") or [])
    files = C.mounted_files(state, pod, c)
    if cmd and cmd[0] in ("sh", "/bin/sh", "bash", "/bin/bash", "ash") and "-c" in (cmd[1:] + args):
        full = cmd[1:] + args if "-c" not in cmd[1:] else cmd[1:] + args
        i = full.index("-c")
        script = full[i + 1] if i + 1 < len(full) else ""
        return run_script(state, pod, script, files)
    if not c.get("command") and args and defn.get("entrypoint") and defn["entrypoint"][0] in ("sh", "/bin/sh") and args[0] == "-c":
        return run_script(state, pod, args[1] if len(args) > 1 else "", files)
    prog = (cmd or [""])[0]
    rest = cmd[1:] + args
    from . import k8s_gpu
    if defn.get("workload") and not c.get("command"):
        # A workload that cannot run has already failed in the kubelet; what is left either serves or has finished.
        kind, seconds = ("running", 10 ** 9) if defn["workload"] == "serve" else ("completed", 0)
        return {"kind": kind, "code": 0, "log": list(pod.get("_worklog") or []), "seconds": seconds}
    if prog in k8s_gpu.TOOLS:
        text, rc = k8s_gpu.exec_tool(state, pod, c, [prog, *rest])
        return {"kind": "completed" if rc == 0 else "failed", "code": rc, "log": text.split("\n"), "seconds": 0}
    if defn.get("needs_gpu") and not pod["metadata"].get("_devices"):
        return {"kind": "failed", "code": 1, "log": ["CUDA error: no CUDA-capable device is detected"], "seconds": 0}
    if prog in ("sleep",):
        if rest and rest[0] in ("infinity", "inf"):
            return {"kind": "running", "code": 0, "log": [], "seconds": 10 ** 9}
        return {"kind": "completed", "code": 0, "log": [], "seconds": int(float(rest[0])) if rest and re.fullmatch(r"[\d.]+", rest[0]) else 0}
    if prog == "echo":
        return {"kind": "completed", "code": 0, "log": [" ".join(rest)], "seconds": 0}
    if prog in ("true", "env", "printenv", "ls", "cat", "date", "hostname"):
        return {"kind": "completed", "code": 0, "log": [], "seconds": 0}
    if prog == "false":
        return {"kind": "failed", "code": 1, "log": [], "seconds": 0}
    batch = defn.get("batch")
    if batch is not None:
        code = int(batch.get("exit", 0)) if isinstance(batch, dict) else 0
        lines = list((batch.get("log") if isinstance(batch, dict) else None) or [defn.get("log_start", "starting")])
        return {"kind": "completed" if code == 0 else "failed", "code": code, "log": lines, "seconds": int((batch or {}).get("seconds", 0)) if isinstance(batch, dict) else 0}
    if defn.get("listen"):
        return {"kind": "running", "code": 0, "log": [defn.get("log_start", "starting")], "seconds": 10 ** 9}
    return {"kind": "completed", "code": 0, "log": [defn.get("log_start", "")] if defn.get("log_start") else [], "seconds": 0}


# --------------------------------------------------------------------------- config validators (what a program says when its config is wrong)

COREDNS_PLUGINS = {"errors", "health", "ready", "kubernetes", "forward", "cache", "loop", "reload", "loadbalance", "prometheus", "log", "hosts", "rewrite",
                   "template", "whoami", "file", "forward", "bind", "debug", "pprof", "acl", "autopath", "ready", "trace", "any", "dnssec", "k8s_external", "transfer"}


def validate_config(kind: str, text: str, path: str) -> list[str]:
    if kind != "corefile":
        return []
    depth, i = 0, 0
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        opens, closes = line.count("{"), line.count("}")
        if depth == 0:
            if opens and not closes and line.endswith("{"):
                depth += 1
            elif closes or not opens:
                return [f"{path}:{i} - Error during parsing: Unknown directive '{line.split()[0]}'" if depth == 0 and closes == 0 else
                        f"{path}:{i} - Error during parsing: unexpected '}}'"]
            continue
        word = line.split()[0]
        if depth == 1 and word not in COREDNS_PLUGINS and word != "}":
            return [f"{path}:{i} - Error during parsing: Unknown directive '{word}'"]
        if depth == 1 and word == "forward":
            args = line.split()[1:]
            if len([a for a in args if a != "{"]) < 2:
                return [f"{path}:{i} - Error during parsing: Wrong argument count or unexpected line ending after 'forward'"]
        if depth == 1 and word == "kubernetes" and len([a for a in line.split()[1:] if a != "{"]) < 1:
            pass
        depth += opens - closes
        if depth < 0:
            return [f"{path}:{i} - Error during parsing: unexpected '}}'"]
    if depth != 0:
        return [f"{path}:{i} - Error during parsing: Unexpected EOF: unclosed block"]
    return []


# --------------------------------------------------------------------------- scheduler extras: pod (anti-)affinity and topology spread

def _term_pods(state: dict, pod: dict, term: dict) -> list[dict]:
    nss = term.get("namespaces") or [M.ns_of(pod)]
    sel = term.get("labelSelector") or {}
    out = []
    for ns in nss:
        for q in M.listing(state, "Pod", ns):
            if q is pod or not q["spec"].get("nodeName") or C.is_terminating(q) or is_terminal(q):
                continue
            if M.sel_match(sel, M.labels_of(q)):
                out.append(q)
    return out


def _domain(state: dict, node_name: str, key: str) -> str | None:
    n = M.get(state, "Node", "", node_name)
    return M.labels_of(n).get(key) if n else None


def placement_reason(state: dict, pod: dict, node: dict) -> str | None:
    """The scheduler's reason for refusing `node` because of pod affinity / anti-affinity / topology spread, or None."""
    conflict = k8s_sched.port_conflict(state, pod, node)
    if conflict:
        return conflict
    aff = pod["spec"].get("affinity") or {}
    for term in ((aff.get("podAntiAffinity") or {}).get("requiredDuringSchedulingIgnoredDuringExecution")) or []:
        key = term.get("topologyKey", "kubernetes.io/hostname")
        mine = M.labels_of(node).get(key)
        for q in _term_pods(state, pod, term):
            if mine is not None and _domain(state, q["spec"]["nodeName"], key) == mine:
                return "node(s) didn't match pod anti-affinity rules"
    for term in ((aff.get("podAffinity") or {}).get("requiredDuringSchedulingIgnoredDuringExecution")) or []:
        key = term.get("topologyKey", "kubernetes.io/hostname")
        mine = M.labels_of(node).get(key)
        peers = _term_pods(state, pod, term)
        if peers:
            if not any(_domain(state, q["spec"]["nodeName"], key) == mine for q in peers):
                return "node(s) didn't match pod affinity rules"
        elif not M.sel_match(term.get("labelSelector") or {}, M.labels_of(pod)):
            return "node(s) didn't match pod affinity rules"
    for tsc in pod["spec"].get("topologySpreadConstraints") or []:
        if tsc.get("whenUnsatisfiable", "DoNotSchedule") != "DoNotSchedule":
            continue
        key = tsc.get("topologyKey", "topology.kubernetes.io/zone")
        mine = M.labels_of(node).get(key)
        if mine is None:
            return "node(s) didn't match pod topology spread constraints (missing required label)"
        sel = tsc.get("labelSelector") or {}
        counts: dict[str, int] = {}
        honor_taints = tsc.get("nodeTaintsPolicy") == "Honor"
        for n in M.listing(state, "Node"):
            d = M.labels_of(n).get(key)
            if honor_taints and any(t["effect"] in ("NoSchedule", "NoExecute") and not C.tolerates(pod["spec"].get("tolerations") or [], t) for t in n["spec"].get("taints") or []):
                continue
            if d is not None and C._affinity_ok(pod, n):
                counts.setdefault(d, 0)
        for q in M.listing(state, "Pod", M.ns_of(pod)):
            if q is pod or not q["spec"].get("nodeName") or C.is_terminating(q) or is_terminal(q):
                continue
            if M.sel_match(sel, M.labels_of(q)):
                d = _domain(state, q["spec"]["nodeName"], key)
                if d in counts:
                    counts[d] += 1
        # with fewer eligible domains than minDomains, the global minimum counts as 0
        lowest = 0 if len(counts) < int(tsc.get("minDomains") or 1) else min(counts.values(), default=0)
        if counts.get(mine, 0) + 1 - lowest > int(tsc.get("maxSkew", 1)):
            return "node(s) didn't match pod topology spread constraints"
    return None


def placement_score(state: dict, pod: dict, node: dict) -> float:
    """Soft preferences: preferred pod anti-affinity pushes replicas apart, preferred pod affinity pulls them together."""
    aff = pod["spec"].get("affinity") or {}
    score = 0.0
    for kind, sign in (("podAntiAffinity", 1.0), ("podAffinity", -1.0)):
        for w in ((aff.get(kind) or {}).get("preferredDuringSchedulingIgnoredDuringExecution")) or []:
            term = w.get("podAffinityTerm") or {}
            key = term.get("topologyKey", "kubernetes.io/hostname")
            mine = M.labels_of(node).get(key)
            n = sum(1 for q in _term_pods(state, pod, term) if _domain(state, q["spec"]["nodeName"], key) == mine)
            score += sign * n * float(w.get("weight", 1)) / 10.0
    return score + k8s_sched.preference_penalty(state, pod, node)


# --------------------------------------------------------------------------- driver hooks called by k8s_ctl.reconcile

def workloads(state: dict) -> None:
    _statefulsets(state)
    _cronjobs(state)
    _jobs(state)


def statuses(state: dict) -> None:
    _sts_status(state)
    _job_status(state)


def autoscalers(state: dict) -> None:
    _hpas(state)
    _vpas(state)


# --------------------------------------------------------------------------- VerticalPodAutoscaler

def _vpa_recommendation(state: dict, vpa: dict) -> list[dict]:
    """What the recommender would ask for: observed usage (the workload's declared load, or the image's working set) plus 15%."""
    ns, ref = M.ns_of(vpa), (vpa.get("spec") or {}).get("targetRef") or {}
    kind, name = ref.get("kind", ""), ref.get("name", "")
    tgt = M.get(state, kind, ns, name) if kind in ("Deployment", "StatefulSet") else None
    if tgt is None or not metrics_ready(state):
        return []
    containers = tgt["spec"]["template"]["spec"].get("containers") or []
    share = max(1, int(tgt["spec"].get("replicas", 1))) * max(1, len(containers))
    load = (state.get("load") or {}).get(f"{ns}/{kind}/{name}") or {}
    policies = ((vpa["spec"].get("resourcePolicy") or {}).get("containerPolicies")) or []
    out = []
    for c in containers:
        policy = next((p for p in policies if p.get("containerName") in (c["name"], "*")), {})
        if policy.get("mode") == "Off":
            continue
        defn = M.lookup_image(state, c["image"])[2] or {}
        cpu = load.get("cpu_m", 0) / share or defn.get("idle_cpu_m", 3)
        mem = max(int(defn.get("mem_mb", 16)), load.get("memory_mi", 0) / share)
        raw = {"cpu": max(25, int(cpu * 1.15 + 0.999)), "memory": int(mem * 1.15 + 0.999) * 1024 * 1024}
        capped = dict(raw)
        for res in raw:
            low, high = (policy.get("minAllowed") or {}).get(res), (policy.get("maxAllowed") or {}).get(res)
            if low is not None:
                capped[res] = max(capped[res], _qty(res, low))
            if high is not None:
                capped[res] = min(capped[res], _qty(res, high))
        text = lambda values, factor=1.0: {r: _fmt(r, int(v * factor)) for r, v in values.items()}  # noqa: E731,B023
        out.append({"containerName": c["name"], "lowerBound": text(capped, 0.75), "target": text(capped),
                    "uncappedTarget": text(raw), "upperBound": text(capped, 2)})
    return out


def _vpa_mode(vpa: dict) -> str:
    return ((vpa.get("spec") or {}).get("updatePolicy") or {}).get("updateMode") or "Auto"


def _vpa_for(state: dict, ns: str, workload: tuple[str, str] | None) -> dict | None:
    for vpa in M.listing(state, "VerticalPodAutoscaler", ns):
        ref = (vpa.get("spec") or {}).get("targetRef") or {}
        if (ref.get("kind"), ref.get("name")) == workload:
            return vpa
    return None


def apply_vpa(state: dict, ns: str, pod: dict) -> None:
    """The VPA admission webhook: a new pod gets the recommended requests, and limits keep their ratio to requests."""
    if not M.listing(state, "VerticalPodAutoscaler", ns):
        return
    vpa = _vpa_for(state, ns, workload_of(state, pod))
    if vpa is None or _vpa_mode(vpa) == "Off":
        return
    recommended = {r["containerName"]: r["target"] for r in _vpa_recommendation(state, vpa)}
    for c in pod["spec"].get("containers") or []:
        target = recommended.get(c["name"])
        if not target:
            continue
        resources = c.setdefault("resources", {})
        requests, limits = resources.setdefault("requests", {}), resources.get("limits") or {}
        for res, value in target.items():
            if res in limits:
                before = _qty(res, requests.get(res) or limits[res])
                if before:
                    limits[res] = _fmt(res, int(_qty(res, limits[res]) * _qty(res, value) / before))
            requests[res] = value


def _vpas(state: dict) -> None:
    for vpa in M.listing(state, "VerticalPodAutoscaler"):
        ns = M.ns_of(vpa)
        found = _vpa_recommendation(state, vpa)
        st = vpa.setdefault("status", {})
        st["conditions"] = [{"type": "RecommendationProvided", "status": "True" if found else "False"}]
        if not found:
            st.pop("recommendation", None)
            continue
        st["recommendation"] = {"containerRecommendations": found}
        if _vpa_mode(vpa) not in ("Auto", "Recreate"):
            continue
        ref = vpa["spec"]["targetRef"]
        tgt = M.get(state, ref["kind"], ns, ref["name"])
        need = int((vpa["spec"].get("updatePolicy") or {}).get("minReplicas", 2))
        if int(tgt["spec"].get("replicas", 1)) < need:
            continue  # the updater does not evict the only replicas of a small workload
        targets = {r["containerName"]: r["target"] for r in found}
        for pod in _target_pods(state, tgt):
            for c in pod["spec"].get("containers") or []:
                got = (c.get("resources") or {}).get("requests") or {}
                want = targets.get(c["name"]) or {}
                if any(abs(_qty(r, got.get(r)) - _qty(r, v)) > 0.1 * _qty(r, v) for r, v in want.items()):
                    _evt(state, pod, "Normal", "EvictedByVPA", "Pod was evicted by VPA Updater to apply resource recommendation.",
                         "vpa-updater")
                    M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(pod)), None)
                    break


def signature(state: dict) -> list:
    out = [[M.name_of(j), (j.get("status") or {}).get("conditions")] for j in M.objs(state, "Job").values()]
    out += [[M.name_of(s), s["spec"].get("replicas")] for s in M.objs(state, "StatefulSet").values()]
    out += [[M.name_of(d), d["spec"].get("replicas")] for d in M.objs(state, "Deployment").values()]
    out += [[M.name_of(v), v.get("status")] for v in M.objs(state, "VerticalPodAutoscaler").values()]
    return out
