"""Argo CD and Flux controllers for the graded GitOps labs.

Both are reconcilers over the same inputs: the files of a git revision, the live objects in the modelled cluster and the
registry. A pass renders the desired state (plain manifests or kustomize), compares it with what is live, and applies it
when the controller is allowed to. Nothing here stores "synced" or "ready" as a flag: those are recomputed from the files and
the cluster on every pass, so the only way to a healthy Application or Kustomization is to make the inputs right.

Argo CD modelled: sync status from a rendered-vs-live diff (with ignoreDifferences), health from the live workloads, manual
and automated sync (prune, self-heal, once per revision), sync hooks (PreSync/Sync/PostSync Jobs with delete policies), sync
waves, CreateNamespace, the apply-time validation errors of the API server.
Flux modelled: GitRepository (URL, auth secret, ref), Kustomization (sourceRef, path, dependsOn, prune, wait, suspend),
ImageRepository, ImagePolicy (semver, numerical, alphabetical, tag filter and extract), ImageUpdateAutomation (setter markers
committed back to git).

Controller intervals are compressed: every pass runs as soon as something changes. Messages follow the real tools but are not
verbatim.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time  # noqa: F401

from . import cicd_helm as helm
from . import cicd_kube as kube
from . import cicd_repo as repo
from .cicd_actions import BASE_TIME, iso

HOOK_ANN = "argocd.argoproj.io/hook"
WAVE_ANN = "argocd.argoproj.io/sync-wave"
DELETE_ANN = "argocd.argoproj.io/hook-delete-policy"
SCHEMA_EFFECT_ANN = "lab.fixitlab.dev/sets-schema"


def _spec_key(spec: dict) -> str:
    keep = {k: spec.get(k) for k in ("source", "destination", "syncPolicy", "ignoreDifferences", "project")}
    return hashlib.md5(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()[:8]


def resolve_rev(r: dict, rev: str) -> str:
    rev = (rev or "HEAD").strip()
    if rev == "HEAD":
        rev = r["default_branch"]
    if rev in r["branches"]:
        return r["branches"][rev]
    matches = [s for s in r["commits"] if s.startswith(rev) and len(rev) >= 4]
    return matches[0] if len(matches) == 1 else ""


def _same_repo(state: dict, url: str) -> bool:
    return state["repo"]["name"] in (url or "")


# ── Argo CD ────────────────────────────────────────────────────────────────────────

def _project_of(state: dict, name: str) -> dict | None:
    if name in ("", "default"):
        return None
    return kube.find(state, "argocd", "AppProject", name)


def _glob(pattern: str, text: str) -> bool:
    import fnmatch
    return fnmatch.fnmatchcase(text, pattern)


def project_error(state: dict, app: dict, app_name: str = "") -> str:
    """The InvalidSpecError Argo CD raises when an Application steps outside its AppProject."""
    spec = app["spec"]
    pname = spec.get("project", "default") or "default"
    if pname == "default":
        return ""
    proj = _project_of(state, pname)
    if proj is None:
        return f'app is not allowed in project "{pname}", or the project does not exist'
    ps = proj.get("spec") or {}
    repos = ps.get("sourceRepos") or []
    url = (spec.get("source") or {}).get("repoURL", "")
    if not any(_glob(r, url) for r in repos):
        return f"application repo {url} is not permitted in project '{pname}'"
    dest = spec.get("destination") or {}
    server, ns = dest.get("server") or "", dest.get("namespace") or ""
    name = dest.get("name") or ""
    ok = any((_glob(d.get("server", "*") if d.get("server") else "\0", server) or (d.get("name") and name and _glob(d["name"], name)))
             and _glob(d.get("namespace", "*"), ns) for d in ps.get("destinations") or [])
    if not ok:
        return f"application destination server '{server}' and namespace '{ns}' do not match any of the allowed destinations in project '{pname}'"
    return ""


def _kind_group(o: dict) -> str:
    api = str(o.get("apiVersion", ""))
    return api.split("/")[0] if "/" in api else ""


def project_resource_denied(state: dict, app: dict, o: dict) -> str:
    pname = app["spec"].get("project", "default") or "default"
    proj = _project_of(state, pname)
    if proj is None:
        return ""
    ps = proj.get("spec") or {}
    kind, group = o.get("kind", ""), _kind_group(o)

    def listed(lst) -> bool:
        return any(_glob(str(x.get("group", "*")), group) and _glob(str(x.get("kind", "*")), kind) for x in lst or [])
    if kind in kube.CLUSTER_SCOPED:
        if not listed(ps.get("clusterResourceWhitelist")) or listed(ps.get("clusterResourceBlacklist")):
            return f"resource {group}:{kind} is not permitted in project {pname}."
    else:
        if listed(ps.get("namespaceResourceBlacklist")) or ("namespaceResourceWhitelist" in ps and not listed(ps.get("namespaceResourceWhitelist"))):
            return f"resource {group}:{kind} is not permitted in project {pname}."
    return ""


def _cron_match(expr: str, t: "time.struct_time") -> bool:
    fields = expr.split()
    if len(fields) != 5:
        return False
    vals = [t.tm_min, t.tm_hour, t.tm_mday, t.tm_mon, (t.tm_wday + 1) % 7]
    for f, v in zip(fields, vals):
        ok = False
        for part in f.split(","):
            step = 1
            if "/" in part:
                part, st = part.split("/", 1)
                step = int(st) if st.isdigit() else 1
            if part in ("*", ""):
                lo, hi = 0, 59 if f is fields[0] else 23 if f is fields[1] else 31
                ok = ok or (v % step == 0)
            elif "-" in part:
                a, b = part.split("-", 1)
                ok = ok or (a.isdigit() and b.isdigit() and int(a) <= v <= int(b) and (v - int(a)) % step == 0)
            elif part.isdigit():
                ok = ok or int(part) == v
        if not ok:
            return False
    return True


def _duration_minutes(text: str) -> int:
    total = 0
    for n, unit in re.findall(r"(\d+)([hms])", str(text or "1h")):
        total += int(n) * {"h": 60, "m": 1, "s": 0}[unit]
    return max(total, 1)


def window_active(state: dict, w: dict) -> bool:
    import time
    now = BASE_TIME + int(state.get("clock", 0))
    dur = _duration_minutes(w.get("duration", "1h"))
    for back in range(0, min(dur, 3000)):
        if _cron_match(str(w.get("schedule", "")), time.gmtime(now - back * 60)):
            return True
    return False


def sync_blocked(state: dict, app_name: str, app: dict, manual: bool) -> str:
    proj = _project_of(state, app["spec"].get("project", "default") or "default")
    if proj is None:
        return ""
    wins = [w for w in (proj.get("spec") or {}).get("syncWindows") or []
            if not w.get("applications") or any(_glob(a, app_name) for a in w["applications"])]
    for w in wins:
        if w.get("kind") == "deny" and window_active(state, w) and not (manual and w.get("manualSync")):
            return f"cannot sync: blocked by sync window ({w.get('kind')} {w.get('schedule')} for {w.get('duration')})"
    allows = [w for w in wins if w.get("kind") == "allow"]
    if allows and not any(window_active(state, w) for w in allows) and not (manual and any(w.get("manualSync") for w in allows)):
        return "cannot sync: blocked by sync window (no allow window is active)"
    return ""


def _desired(state: dict, app: dict, revision: str = "") -> tuple[list[dict], str, str]:
    """Render the application's source. Returns (objects, error, revision sha)."""
    spec = app["spec"]
    src = spec.get("source") or {}
    perr = project_error(state, app)
    if perr:
        return [], f"InvalidSpecError: {perr}", ""
    if not _same_repo(state, src.get("repoURL", "")):
        return [], f"rpc error: code = Unknown desc = repository not found: {src.get('repoURL', '')}", ""
    sha = revision or resolve_rev(state["repo"], src.get("targetRevision", "HEAD"))
    if not sha:
        return [], f"rpc error: code = Unknown desc = Unable to resolve '{src.get('targetRevision', 'HEAD')}' to a commit SHA", ""
    files = repo.files_at(state["repo"], sha)
    dest_ns = (spec.get("destination") or {}).get("namespace") or "default"
    chart_path = repo.norm_path("", src.get("path", "."))
    if repo.norm_path(chart_path, "Chart.yaml") in files and not kube._kustomization_file(files, chart_path):
        objs, err = _render_helm_source(state, app, files, chart_path, dest_ns)
    else:
        objs, err = kube.build(files, src.get("path", "."))
    if err:
        return [], f"rpc error: code = Unknown desc = Manifest generation error (cached): {err}", sha
    out = []
    for o in objs:
        o = copy.deepcopy(o)
        for api_kind in [(o.get("apiVersion"), o.get("kind"))]:
            if o.get("kind") in kube.KIND_API and o.get("apiVersion") not in kube.KIND_API[o["kind"]]:
                grp = str(o.get("apiVersion", "")).split("/")[0] if "/" in str(o.get("apiVersion", "")) else ""
                return [], (f"The Kubernetes API could not find {grp + '/' if grp else ''}{o['kind']} for requested resource "
                            f"{(o.get('metadata') or {}).get('namespace') or dest_ns}/{(o.get('metadata') or {}).get('name')}. "
                            f"Make sure the \"{o['kind']}\" CRD is installed on the destination cluster."), sha
        if o.get("kind") not in kube.CLUSTER_SCOPED:
            o.setdefault("metadata", {})["namespace"] = (o.get("metadata") or {}).get("namespace") or dest_ns
        out.append(o)
    return out, "", sha


def _render_helm_source(state: dict, app: dict, files: dict, chart_path: str, dest_ns: str) -> tuple[list[dict], str]:
    spec = app["spec"]
    hs = (spec.get("source") or {}).get("helm") or {}
    chart, err = helm.load_chart(files, chart_path)
    if chart is None:
        return [], err
    vfiles = []
    for vf in hs.get("valueFiles") or []:
        p_ = repo.norm_path(chart_path, str(vf))
        if p_ not in files:
            return [], f"`helm template` failed: failed to read values file {vf}: open {chart_path}/{vf}: no such file or directory"
        vfiles.append(p_)
    extra = {}
    if hs.get("values"):
        obj, perr = repo.parse(str(hs["values"]))
        if perr:
            return [], f"`helm template` failed: failed parsing inline values: {perr}"
        extra = obj or {}
    sets = [(f"{prm.get('name')}={prm.get('value')}", bool(prm.get("forceString"))) for prm in hs.get("parameters") or []]
    objs, rerr, _vals = helm.render(chart, str(hs.get("releaseName") or app.get("name") or "app"), dest_ns, vfiles, sets, extra)
    if rerr:
        return [], "`helm template` failed: " + rerr.removeprefix("Error: ")
    return objs, ""


def _is_hook(o: dict) -> bool:
    ann = (o.get("metadata") or {}).get("annotations") or {}
    return bool(ann.get(HOOK_ANN)) and ann.get(HOOK_ANN) != "Skip"


def _hook_phases(o: dict) -> list[str]:
    return [x.strip() for x in str(((o.get("metadata") or {}).get("annotations") or {}).get(HOOK_ANN, "")).split(",") if x.strip()]


def _ignore(spec: dict, o: dict) -> list[str]:
    ptrs: list[str] = []
    for rule in spec.get("ignoreDifferences") or []:
        if rule.get("kind") and rule["kind"] != o.get("kind"):
            continue
        if rule.get("name") and rule["name"] != (o.get("metadata") or {}).get("name"):
            continue
        ptrs += list(rule.get("jsonPointers") or [])
    return ptrs


def compute(state: dict, name: str) -> dict:
    """Recompute sync/health/resources of one Application from files + cluster. Stores and returns app['status']."""
    app = state["argo"]["apps"][name]
    spec = app["spec"]
    objs, err, sha = _desired(state, app)
    resources, sync = [], "Synced"
    desired_keys = set()
    conditions = []
    if err:
        sync = "Unknown"
        if err.startswith("InvalidSpecError: "):
            conditions.append({"type": "InvalidSpecError", "message": err.removeprefix("InvalidSpecError: ")})
        else:
            conditions.append({"type": "ComparisonError", "message": err})
    else:
        for o in objs:
            if _is_hook(o):
                continue
            key = kube.obj_key(o)
            desired_keys.add(key)
            live = state["cluster"]["objects"].get(key)
            res = {"kind": o["kind"], "name": o["metadata"]["name"], "namespace": o["metadata"].get("namespace") or "", "key": key,
                   "sync": "Synced", "health": "", "diff": "", "prune": False}
            if live is None:
                res["sync"] = "OutOfSync"
                res["message"] = "missing: not in the cluster yet"
            else:
                ptrs = _ignore(spec, o)
                a = kube.apply_json_pointer_ignore(kube.comparable(live), ptrs)
                b = kube.apply_json_pointer_ignore(kube.comparable(o), ptrs)
                if a != b:
                    res["sync"] = "OutOfSync"
                    res["diff"] = kube.unified_diff(live, o, f"{o['kind']}/{o['metadata']['name']}")
            if res["sync"] == "OutOfSync":
                sync = "OutOfSync"
            resources.append(res)
        for key, live in state["cluster"]["objects"].items():
            if live.get("_tracking") == f"argocd:{name}" and key not in desired_keys:
                ns, kind, nm = key.split("/")
                resources.append({"kind": kind, "name": nm, "namespace": ns, "key": key, "sync": "OutOfSync", "health": "",
                                  "diff": "", "prune": True, "message": "requires pruning: no longer in git"})
                sync = "OutOfSync"
    worst = "Healthy"
    order = {"Healthy": 0, "Progressing": 1, "Missing": 2, "Degraded": 3}
    for res in resources:
        live = state["cluster"]["objects"].get(res["key"])
        if live is None:
            res["health"] = "Missing"
        elif live["kind"] in ("Deployment", "StatefulSet", "DaemonSet"):
            st = kube.workload_status(state, live)
            res["health"] = st["health"]
            if st["health"] != "Healthy":
                res["message"] = st.get("reason", "")
        elif live["kind"] == "Job":
            st = kube.workload_status(state, live)
            res["health"] = "Healthy" if st["health"] == "Healthy" else "Degraded"
            if st["health"] != "Healthy":
                res["message"] = st.get("reason", "")
        elif live["kind"] == "Application":
            child = state["argo"]["apps"].get(live["metadata"]["name"])
            cst = (child or {}).get("status") or {}
            res["health"] = cst.get("health", "Progressing") if child else "Missing"
            if child and cst.get("health") not in ("Healthy", None):
                res["message"] = f"child application is {cst.get('health')}: {(cst.get('conditions') or [{}])[0].get('message', '')}"[:200]
        elif live["kind"] in ("ExternalSecret",):
            ready = (live.get("status") or {}).get("ready")
            res["health"] = "Healthy" if ready else "Degraded"
            if not ready:
                res["message"] = (live.get("status") or {}).get("message", "")
        else:
            res["health"] = "Healthy"
        if not res.get("prune") and order.get(res["health"], 0) > order[worst]:
            worst = res["health"]
    if not resources:
        worst = "Missing" if not err else "Healthy"
    status = {"sync": sync, "health": worst, "revision": sha, "resources": resources, "conditions": conditions, "error": err}
    app["status"] = status
    return status


def _delete_hook(state: dict, o: dict) -> None:
    state["cluster"]["objects"].pop(kube.obj_key(o), None)


def sync(state: dict, name: str, *, trigger: str = "manual", prune: bool | None = None, revision: str = "") -> dict:
    """One Argo CD sync operation. Records and returns the operation result."""
    app = state["argo"]["apps"][name]
    spec = app["spec"]
    opts = {str(x).split("=")[0]: str(x).split("=")[-1] for x in (spec.get("syncPolicy") or {}).get("syncOptions") or []}
    auto = (spec.get("syncPolicy") or {}).get("automated") or {}
    do_prune = bool(prune) if prune is not None else bool(auto.get("prune")) if trigger not in ("manual", "rollback") else False
    state["clock"] = int(state.get("clock", 0)) + 12
    objs, err, sha = _desired(state, app, revision)
    op = {"phase": "Running", "message": "", "revision": sha, "at": iso(state["clock"]), "trigger": trigger, "hooks": [], "results": [], "replica_reset": False}
    if err:
        op.update(phase="Failed", message=f"ComparisonError: {err}")
        return _record(app, op)
    blocked = sync_blocked(state, name, app, manual=trigger in ("manual", "rollback"))
    if blocked:
        op.update(phase="Failed", message=blocked)
        return _record(app, op)
    dest_ns = (spec.get("destination") or {}).get("namespace") or "default"
    if opts.get("CreateNamespace") == "true":
        state["cluster"]["namespaces"].setdefault(dest_ns, {})
    hooks = [o for o in objs if _is_hook(o)]
    plain = [o for o in objs if not _is_hook(o)]
    denied = next((project_resource_denied(state, app, o) for o in plain if project_resource_denied(state, app, o)), "")
    if denied:
        op.update(phase="Failed", message=f"one or more objects failed to apply, reason: {denied}")
        return _record(app, op)
    respect = opts.get("RespectIgnoreDifferences") == "true"

    def run_hooks(phase: str) -> str:
        for h in hooks:
            if phase not in _hook_phases(h):
                continue
            ns = h["metadata"].get("namespace") or dest_ns
            if ns not in state["cluster"]["namespaces"]:
                return f"{phase} hook {h['metadata']['name']} failed: namespaces \"{ns}\" not found"
            policy = str(((h.get("metadata") or {}).get("annotations") or {}).get(DELETE_ANN, "BeforeHookCreation"))
            if "BeforeHookCreation" in policy:
                _delete_hook(state, h)
            ok, msg = kube.apply_object(state, h, dest_ns)
            if not ok:
                return f"{phase} hook {h['metadata']['name']} failed to apply: {msg}"
            st = kube.workload_status(state, kube.find(state, ns, h["kind"], h["metadata"]["name"]))
            failed = st.get("job_failed", st["health"] == "Degraded")
            op["hooks"].append({"name": h["metadata"]["name"], "phase": phase, "result": "Failed" if failed else "Succeeded",
                                "message": st.get("reason", "")})
            if failed:
                if "HookFailed" in policy:
                    _delete_hook(state, h)
                return f"{phase} hook {h['metadata']['name']} failed: {st.get('reason', '')}"
            effect = ((h.get("metadata") or {}).get("annotations") or {}).get(SCHEMA_EFFECT_ANN)
            if effect and str(effect).isdigit():
                state["db"]["schema"] = max(int(state["db"].get("schema", 0)), int(effect))
            if "HookSucceeded" in policy:
                _delete_hook(state, h)
        return ""

    bad = run_hooks("PreSync")
    if bad:
        op.update(phase="Failed", message=f"one or more synchronization tasks completed unsuccessfully, reason: {bad}")
        run_hooks("SyncFail")
        return _record(app, op)
    waves: dict[int, list[dict]] = {}
    for o in plain:
        try:
            w = int(((o.get("metadata") or {}).get("annotations") or {}).get(WAVE_ANN, 0))
        except (TypeError, ValueError):
            w = 0
        waves.setdefault(w, []).append(o)
    failures = []
    for w in sorted(waves):
        group = sorted(waves[w], key=lambda o: (kube.KIND_ORDER.index(o["kind"]) if o["kind"] in kube.KIND_ORDER else 99, o["metadata"]["name"]))
        for o in group:
            ns = o["metadata"].get("namespace") or dest_ns
            apply_obj = o
            if o["kind"] == "Deployment":
                live_pre = kube.find(state, ns, "Deployment", o["metadata"]["name"])
                if live_pre is not None and int(live_pre["spec"].get("replicas", 1)) != int((apply_obj.get("spec") or {}).get("replicas", 1)) and not (
                        respect and any(str(x).endswith("/spec/replicas") for x in _ignore(spec, o))):
                    held = any(((h.get("spec") or {}).get("scaleTargetRef") or {}).get("name") == o["metadata"]["name"] and (h["metadata"].get("namespace") or "default") == ns
                               for h in kube.objects_of(state, "HorizontalPodAutoscaler"))
                    if held:
                        op["replica_reset"] = True
                        ev = state.setdefault("lab_events", [])
                        ev.append({"at": iso(state["clock"]), "type": "Warning", "reason": "ReplicasReset", "object": f"Deployment/{o['metadata']['name']}",
                                   "message": f"Argo CD applied replicas {(apply_obj.get('spec') or {}).get('replicas', 1)} over the {live_pre['spec'].get('replicas', 1)} an HPA had set: pods are churning"})
                        del ev[:-30]
            if respect:
                live = kube.find(state, ns, o["kind"], o["metadata"]["name"])
                ptrs = _ignore(spec, o)
                if live is not None and ptrs:
                    apply_obj = _keep_live_fields(o, live, ptrs)
            ok, msg = kube.apply_object(state, apply_obj, dest_ns)
            tracked = kube.find(state, ns, o["kind"], o["metadata"]["name"])
            if ok and tracked is not None:
                tracked["_tracking"] = f"argocd:{name}"
                if o["kind"] == "Job":
                    effect = ((o.get("metadata") or {}).get("annotations") or {}).get(SCHEMA_EFFECT_ANN)
                    if effect and str(effect).isdigit() and kube.workload_status(state, tracked)["health"] == "Healthy":
                        state["db"]["schema"] = max(int(state["db"].get("schema", 0)), int(effect))
            op["results"].append({"kind": o["kind"], "name": o["metadata"]["name"], "namespace": ns, "wave": w, "result": "Synced" if ok else "SyncFailed",
                                  "message": msg})
            if not ok:
                failures.append(f"{o['kind']}/{o['metadata']['name']}: {msg}")
        if failures:
            break
        sick = next((o for o in group if o["kind"] in ("Deployment", "StatefulSet") and
                     kube.workload_status(state, kube.find(state, o["metadata"].get("namespace") or dest_ns, o["kind"], o["metadata"]["name"]))["health"] != "Healthy"), None)
        if sick is not None and w != max(waves):
            failures.append(f"sync stalled in wave {w}: {sick['kind']}/{sick['metadata']['name']} is not Healthy, so later waves were not applied")
            break
    if failures:
        op.update(phase="Failed", message="one or more objects failed to apply, reason: " + "; ".join(failures))
        run_hooks("SyncFail")
        return _record(app, op)
    if do_prune:
        keys = {kube.obj_key({**o, "metadata": {**o["metadata"], "namespace": o["metadata"].get("namespace") or dest_ns}}) for o in plain}
        for key, live in list(state["cluster"]["objects"].items()):
            if live.get("_tracking") == f"argocd:{name}" and key not in keys:
                del state["cluster"]["objects"][key]
                op["results"].append({"kind": live["kind"], "name": live["metadata"]["name"], "namespace": key.split("/")[0], "wave": 0,
                                      "result": "Pruned", "message": "deleted"})
    bad = run_hooks("PostSync")
    if bad:
        op.update(phase="Failed", message=f"one or more synchronization tasks completed unsuccessfully, reason: {bad}")
        return _record(app, op)
    op.update(phase="Succeeded", message="successfully synced (all tasks run)")
    app["synced_rev"] = sha
    return _record(app, op)


def _keep_live_fields(desired: dict, live: dict, pointers: list[str]) -> dict:
    """RespectIgnoreDifferences: fields named by ignoreDifferences keep the live value when Argo CD applies the object."""
    out = copy.deepcopy(desired)
    for ptr in pointers:
        parts = [p.replace("~1", "/").replace("~0", "~") for p in ptr.strip("/").split("/") if p != ""]
        src, dst = live, out
        for p_ in parts[:-1]:
            src = src.get(p_) if isinstance(src, dict) else None
            if not isinstance(dst, dict):
                break
            dst = dst.setdefault(p_, {})
        if isinstance(src, dict) and isinstance(dst, dict) and parts and parts[-1] in src:
            dst[parts[-1]] = copy.deepcopy(src[parts[-1]])
    return out


def _record(app: dict, op: dict) -> dict:
    app["op"] = op
    hist = app.setdefault("history", [])
    hist.insert(0, {"id": (hist[0]["id"] + 1) if hist else 1, "revision": op["revision"], "at": op["at"], "trigger": op["trigger"],
                    "phase": op["phase"], "message": op["message"], "changes": op.get("changes", []), "replica_reset": bool(op.get("replica_reset"))})
    del hist[20:]
    return op


def _argo_pass(state: dict, attempted: set) -> None:
    for name, app in list(state["argo"]["apps"].items()):
        st = compute(state, name)
        auto = (app["spec"].get("syncPolicy") or {}).get("automated")
        if not auto or st["sync"] != "OutOfSync" or name in attempted:
            continue
        blocked = sync_blocked(state, name, app, manual=False)
        if blocked:
            app["blocked"] = blocked
            continue
        app.pop("blocked", None)
        rev = st["revision"]
        key = f"{rev}:{_spec_key(app['spec'])}"
        drift_only = rev == app.get("synced_rev")
        if drift_only:
            if not auto.get("selfHeal"):
                continue
            trigger = "self-heal"
        else:
            if app.get("auto_key") == key:
                continue
            trigger = "auto"
        app["auto_key"] = key
        attempted.add(name)
        before = [(r["key"], r.get("diff", "")) for r in st["resources"] if r["sync"] == "OutOfSync"]
        op = sync(state, name, trigger=trigger)
        op["changes"] = [f"{k.split('/')[1]}/{k.split('/')[2]}" for k, _ in before]
        app["history"][0]["changes"] = op["changes"]
        app["history"][0]["diff"] = "\n".join(d for _, d in before if d)
        compute(state, name)


# ── ApplicationSets, app-of-apps, External Secrets ───────────────────────────────────────

_PLACEHOLDER = re.compile(r"\{\{\s*\.?([A-Za-z0-9_.\-\[\]]+)\s*\}\}")


def _subst(value, params: dict):
    if isinstance(value, str):
        return _PLACEHOLDER.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0), value)
    if isinstance(value, list):
        return [_subst(x, params) for x in value]
    if isinstance(value, dict):
        return {k: _subst(v, params) for k, v in value.items()}
    return value


def _generate_params(state: dict, aset: dict) -> tuple[list[dict], str]:
    params: list[dict] = []
    for gen in (aset.get("spec") or {}).get("generators") or []:
        if "list" in gen:
            for el in (gen["list"] or {}).get("elements") or []:
                params.append({str(k): v for k, v in (el or {}).items()})
        elif "git" in gen:
            g = gen["git"] or {}
            files = repo.files_at(state["repo"], resolve_rev(state["repo"], g.get("revision") or "HEAD") or "main")
            for d in g.get("directories") or []:
                pat = str(d.get("path", ""))
                exclude = bool(d.get("exclude"))
                dirs = sorted({"/".join(f.split("/")[:pat.count("/") + 1]) for f in files if "/" in f})
                for dr in dirs:
                    if re.fullmatch(re.escape(pat).replace(r"\*", "[^/]*"), dr) and not exclude:
                        params.append({"path": dr, "path.basename": dr.rsplit("/", 1)[-1], "path.basenameNormalized": dr.rsplit("/", 1)[-1].replace("_", "-")})
        else:
            return [], f"unsupported generator: {', '.join(gen) or 'empty generator'} (the lab models list and git directory generators)"
    return params, ""


def _appset_pass(state: dict) -> None:
    sets = kube.objects_of(state, "ApplicationSet")
    owned = {n for n, a in state["argo"]["apps"].items() if a.get("owner", "").startswith("appset:")}
    wanted: dict[str, tuple[str, dict]] = {}
    for aset in sets:
        name = aset["metadata"]["name"]
        params, err = _generate_params(state, aset)
        status = {"ready": not err, "message": err or f"{len(params)} parameter set(s) generated"}
        tmpl = (aset.get("spec") or {}).get("template") or {}
        for prm in params:
            rendered = _subst(copy.deepcopy(tmpl), prm)
            md = rendered.get("metadata") or {}
            aname = str(md.get("name", ""))
            if not kube.valid_name(aname):
                status = {"ready": False, "message": f'Application.argoproj.io "{aname}" is invalid: metadata.name: Invalid value: "{aname}": a lowercase RFC 1123 subdomain must consist of lower case alphanumeric characters, \'-\' or \'.\''}
                continue
            spec = rendered.get("spec") or {}
            if "{{" in json.dumps(spec):
                left = sorted(set(_PLACEHOLDER.findall(json.dumps(spec))))
                status = {"ready": False, "message": f'application "{aname}" has unresolved template parameter(s): {", ".join(left)}: the generator did not provide them'}
                continue
            wanted[aname] = (name, spec)
        aset["status"] = status
        live = state["cluster"]["objects"].get(kube.obj_key(aset))
        if live is not None:
            live["status"] = status
    for aname, (aset_name, spec) in wanted.items():
        cur = state["argo"]["apps"].get(aname)
        if cur is None or cur.get("owner") == f"appset:{aset_name}":
            if cur is None:
                state["argo"]["apps"][aname] = {"name": aname, "spec": spec, "history": [], "op": None, "owner": f"appset:{aset_name}"}
            else:
                cur["spec"] = spec
    for aname in owned - set(wanted):
        state["argo"]["apps"].pop(aname, None)


def _apps_from_cluster(state: dict) -> None:
    """App of apps: Application objects in the argocd namespace become Applications of the controller."""
    seen = set()
    for key, o in list(state["cluster"]["objects"].items()):
        if o.get("kind") != "Application" or (o.get("metadata") or {}).get("namespace") != "argocd":
            continue
        name = o["metadata"]["name"]
        seen.add(name)
        spec = copy.deepcopy(o.get("spec") or {})
        cur = state["argo"]["apps"].get(name)
        if cur is None:
            state["argo"]["apps"][name] = {"name": name, "spec": spec, "history": [], "op": None, "owner": "cluster", "finalizers": list((o["metadata"].get("finalizers") or []))}
        elif cur.get("owner") == "cluster":
            cur["spec"] = spec
            cur["finalizers"] = list(o["metadata"].get("finalizers") or [])
    for name, app in list(state["argo"]["apps"].items()):
        if app.get("owner") == "cluster" and name not in seen:
            if "resources-finalizer.argocd.argoproj.io" in (app.get("finalizers") or []):
                for k, live in list(state["cluster"]["objects"].items()):
                    if live.get("_tracking") == f"argocd:{name}":
                        del state["cluster"]["objects"][k]
            del state["argo"]["apps"][name]


def _hpa_pass(state: dict) -> None:
    """A HorizontalPodAutoscaler holds its target at the replica count the lab's load asks for (state["hpa_demand"]["ns/name"])."""
    demand = state.get("hpa_demand") or {}
    for hpa in kube.objects_of(state, "HorizontalPodAutoscaler"):
        spec = hpa.get("spec") or {}
        ref = spec.get("scaleTargetRef") or {}
        ns = hpa["metadata"].get("namespace") or "default"
        dep = kube.find(state, ns, ref.get("kind") or "Deployment", ref.get("name", ""))
        want = demand.get(f"{ns}/{ref.get('name', '')}")
        if dep is None or want is None:
            continue
        want = max(int(spec.get("minReplicas", 1)), min(int(spec.get("maxReplicas", 10)), int(want)))
        cur = int(dep["spec"].get("replicas", 1))
        if cur != want:
            ev = state.setdefault("lab_events", [])
            ev.append({"at": iso(state.get("clock", 0)), "type": "Normal", "reason": "SuccessfulRescale", "object": f"HorizontalPodAutoscaler/{hpa['metadata']['name']}",
                       "message": f"New size: {want}; reason: cpu resource utilization above target (was {cur})"})
            del ev[:-30]
            new = copy.deepcopy(dep)
            new["spec"]["replicas"] = want
            kube.apply_object(state, new, ns)


def _eso_pass(state: dict) -> None:
    stores = {o["metadata"]["name"]: o for o in kube.objects_of(state, "SecretStore") + kube.objects_of(state, "ClusterSecretStore")}
    remote = state.get("external_store") or {}
    for es in kube.objects_of(state, "ExternalSecret"):
        spec = es.get("spec") or {}
        ns = es["metadata"].get("namespace") or "default"
        ref = (spec.get("secretStoreRef") or {}).get("name", "")
        live = state["cluster"]["objects"].get(kube.obj_key(es)) or es
        store = stores.get(ref)
        if store is None or (store["kind"] == "SecretStore" and store["metadata"].get("namespace") != ns):
            live["status"] = {"ready": False, "message": f'could not get provider client: secretstore "{ref}" not found'}
            continue
        data = remote.get(ref) or {}
        out: dict[str, str] = {}
        err = ""
        for item in spec.get("data") or []:
            rr = item.get("remoteRef") or {}
            entry = data.get(rr.get("key"))
            if entry is None:
                err = f'could not get secret data from provider: key "{rr.get("key")}" not found'
                break
            prop = rr.get("property")
            if prop and prop not in entry:
                err = f'could not get secret data from provider: property "{prop}" not found in key "{rr.get("key")}"'
                break
            import base64
            out[item.get("secretKey", prop or "")] = base64.b64encode(str(entry.get(prop) if prop else json.dumps(entry)).encode()).decode()
        if err:
            live["status"] = {"ready": False, "message": err}
            continue
        target = (spec.get("target") or {}).get("name") or es["metadata"]["name"]
        sec = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": target, "namespace": ns}, "data": out}
        kube.apply_object(state, sec, ns)
        made = kube.find(state, ns, "Secret", target)
        if made is not None:
            made["_tracking"] = f"eso:{es['metadata']['name']}"
        live["status"] = {"ready": True, "message": "secret synced"}


# ── Flux ───────────────────────────────────────────────────────────────────────────

FLUX_NS = "flux-system"


def _flux_objs(state: dict, kind: str) -> list[dict]:
    return [o for o in kube.objects_of(state, kind) if o["apiVersion"] in kube.KIND_API.get(kind, set())]


def _set(state: dict, o: dict, ready: bool, message: str, **extra) -> None:
    live = state["cluster"]["objects"].get(kube.obj_key(o)) or o
    prev = live.get("status") or {}
    live["status"] = {**{k: v for k, v in prev.items() if k in ("lastPush",)}, "ready": ready, "message": message, **extra}


def _semver(tag: str):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?", tag)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or "") if m else None


def _in_range(ver: tuple, rng: str) -> bool:
    ok = True
    rng = rng.strip()
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.[xX*]", rng)
    if m:
        rng = f">={m.group(1)}.{m.group(2)}.0 <{m.group(1)}.{int(m.group(2)) + 1}.0"
    m = re.fullmatch(r"v?(\d+)\.[xX*](?:\.[xX*])?", rng)
    if m:
        rng = f">={m.group(1)}.0.0 <{int(m.group(1)) + 1}.0.0"
    for part in re.split(r"[\s,]+", rng):
        if not part or part == "*":
            continue
        m = re.fullmatch(r"(>=|<=|>|<|=|\^|~)?v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", part)
        if not m:
            return False
        op, a, b, c = m.group(1) or "=", int(m.group(2)), int(m.group(3) or 0), int(m.group(4) or 0)
        base = (a, b, c)
        v = ver[:3]
        if ver[3]:
            return False  # a prerelease only satisfies a range that names a prerelease
        if op == "^":
            upper = (a + 1, 0, 0) if a > 0 else (0, b + 1, 0) if b > 0 else (0, 0, c + 1)
            ok = ok and base <= v < upper
        elif op == "~":
            ok = ok and base <= v < (a, b + 1, 0)
        elif op == ">=":
            ok = ok and v >= base
        elif op == "<=":
            ok = ok and v <= base
        elif op == ">":
            ok = ok and v > base
        elif op == "<":
            ok = ok and v < base
        else:
            ok = ok and v == base
    return ok


def latest_image(state: dict, policy: dict) -> tuple[str, str]:
    """(image:tag, "") or ("", reason) for an ImagePolicy against its ImageRepository's tags."""
    spec = policy.get("spec") or {}
    ref = (spec.get("imageRepositoryRef") or {}).get("name", "")
    irepo = next((o for o in _flux_objs(state, "ImageRepository") if o["metadata"]["name"] == ref), None)
    if irepo is None:
        return "", f"ImageRepository {ref} not found"
    image = (irepo.get("spec") or {}).get("image", "")
    entry = (state.get("registry") or {}).get("images", {}).get(image)
    if entry is None:
        return "", f"reading tags: {image}: NAME_UNKNOWN: repository name not known to registry"
    tags = sorted(entry["tags"])
    flt = spec.get("filterTags") or {}
    cand: list[tuple[str, str]] = []
    for t in tags:
        val = t
        if flt.get("pattern"):
            try:
                m = re.search(flt["pattern"], t)
            except re.error:
                return "", f"invalid filterTags.pattern: {flt['pattern']}"
            if not m:
                continue
            ext = flt.get("extract")
            if ext:
                val = re.sub(r"\$(\w+)", lambda mm: (m.groupdict().get(mm.group(1)) or (m.group(int(mm.group(1))) if mm.group(1).isdigit() else "")) or "", ext)
        cand.append((t, val))
    pol = spec.get("policy") or {}
    best = None
    if "semver" in pol:
        rng = (pol["semver"] or {}).get("range", "*")
        pool = [(t, _semver(v)) for t, v in cand if _semver(v) and _in_range(_semver(v), rng)]
        best = max(pool, key=lambda x: x[1])[0] if pool else None
    elif "numerical" in pol:
        order = (pol["numerical"] or {}).get("order", "asc")
        pool = [(t, int(v)) for t, v in cand if re.fullmatch(r"\d+", str(v))]
        best = (max(pool, key=lambda x: x[1]) if order == "asc" else min(pool, key=lambda x: x[1]))[0] if pool else None
    elif "alphabetical" in pol:
        order = (pol["alphabetical"] or {}).get("order", "asc")
        pool = [(t, v) for t, v in cand]
        best = (max(pool, key=lambda x: x[1]) if order == "asc" else min(pool, key=lambda x: x[1]))[0] if pool else None
    else:
        return "", "spec.policy must set one of semver, numerical or alphabetical"
    if best is None:
        return "", f"failed to determine latest image: no matching tags ({len(cand)} of {len(tags)} tags passed the filter, none satisfied the policy)"
    return f"{image}:{best}", ""


def _gitrepo_state(state: dict, g: dict) -> tuple[bool, str, dict, str]:
    """(ready, message, files, revision) for a GitRepository."""
    spec, ns = g.get("spec") or {}, g["metadata"].get("namespace") or FLUX_NS
    url = str(spec.get("url", ""))
    ref = (spec.get("ref") or {}).get("branch") or "main"
    if _same_repo(state, url) and url.startswith("https://"):
        r = state["repo"]
        if ref not in r["branches"]:
            return False, f"failed to checkout and determine revision: couldn't find remote ref \"refs/heads/{ref}\"", {}, ""
        sha = r["branches"][ref]
        return True, f"stored artifact for revision '{ref}@sha1:{sha}'", repo.files_at(r, ref), f"{ref}@sha1:{sha}"
    remotes = (state.get("flux") or {}).get("remotes") or {}
    remote = remotes.get(url.removesuffix(".git"))
    if remote is None:
        what = "dial tcp: lookup git.fixitlab.internal: i/o timeout" if url.startswith("ssh://") else "repository not found"
        return False, f"failed to checkout and determine revision: unable to clone '{url}': {what} (context deadline exceeded)", {}, ""
    if remote.get("private"):
        sref = (spec.get("secretRef") or {}).get("name")
        if not sref or kube.find(state, ns, "Secret", sref) is None:
            return False, f"failed to checkout and determine revision: unable to clone '{url}': authentication required", {}, ""
    if ref not in (remote.get("branches") or ["main"]):
        return False, f"failed to checkout and determine revision: couldn't find remote ref \"refs/heads/{ref}\"", {}, ""
    sha = remote.get("sha", "r0000000")
    return True, f"stored artifact for revision '{ref}@sha1:{sha}'", dict(remote["files"]), f"{ref}@sha1:{sha}"


def _flux_pass(state: dict) -> None:
    arts: dict[str, tuple[dict, str]] = {}
    for g in _flux_objs(state, "GitRepository"):
        if (g.get("spec") or {}).get("suspend"):
            continue
        ok, msg, files, rev = _gitrepo_state(state, g)
        _set(state, g, ok, msg, revision=rev)
        if ok:
            arts[g["metadata"]["name"]] = (files, rev)
    done: dict[str, bool] = {}
    ks_list = _flux_objs(state, "Kustomization")
    for _ in range(len(ks_list) + 1):
        for ks in ks_list:
            name = ks["metadata"]["name"]
            spec = ks.get("spec") or {}
            if spec.get("suspend"):
                continue
            sref = (spec.get("sourceRef") or {})
            src = next((g for g in _flux_objs(state, "GitRepository") if g["metadata"]["name"] == sref.get("name")), None)
            if src is None:
                _set(state, ks, False, f"{sref.get('kind', 'GitRepository')} '{FLUX_NS}/{sref.get('name')}' not found")
                done[name] = False
                continue
            if sref.get("name") not in arts:
                _set(state, ks, False, "Source artifact not found, retrying in 30s")
                done[name] = False
                continue
            blocked = None
            for dep in spec.get("dependsOn") or []:
                dns = dep.get("namespace") or ks["metadata"].get("namespace") or FLUX_NS
                d = next((k for k in ks_list if k["metadata"]["name"] == dep.get("name") and (k["metadata"].get("namespace") or FLUX_NS) == dns), None)
                if d is None:
                    blocked = f"dependency '{dns}/{dep.get('name')}' not found"
                    break
                if not (d.get("status") or {}).get("ready"):
                    blocked = f"dependency '{dns}/{dep.get('name')}' is not ready"
                    break
            if blocked:
                _set(state, ks, False, blocked)
                done[name] = False
                continue
            files, rev = arts[sref["name"]]
            dec_err = ""
            if (spec.get("decryption") or {}).get("provider") == "sops":
                files, dec_err = _decrypt_files(state, ks, files, str(spec.get("path", "./")))
            elif any("sops:" in t for pth, t in files.items() if pth.endswith((".yaml", ".yml"))):
                pass
            if dec_err:
                _set(state, ks, False, dec_err)
                done[name] = False
                continue
            objs, err = kube.build(files, str(spec.get("path", "./")), recursive=True)
            if err:
                _set(state, ks, False, f"kustomize build failed: {err}")
                done[name] = False
                continue
            target = spec.get("targetNamespace")
            applied, problems = [], []
            for o in objs:
                o = copy.deepcopy(o)
                if target and o.get("kind") not in kube.CLUSTER_SCOPED:
                    o.setdefault("metadata", {})["namespace"] = o["metadata"].get("namespace") or target
                bad = kube.validate_manifest(o)
                if bad:
                    problems.append(f"{o.get('kind')}/{(o.get('metadata') or {}).get('name')} dry-run failed: {bad}")
                    continue
                applied.append(o)
            if problems:
                _set(state, ks, False, "; ".join(problems))
                done[name] = False
                continue
            fail = None
            for o in sorted(applied, key=lambda o: kube.KIND_ORDER.index(o["kind"]) if o["kind"] in kube.KIND_ORDER else 99):
                ok, msg = kube.apply_object(state, o, target or "default")
                if not ok:
                    fail = f"{o['kind']}/{o['metadata']['name']} apply failed: {msg}"
                    break
                live = kube.find(state, o["metadata"].get("namespace") or "default", o["kind"], o["metadata"]["name"])
                if live is not None:
                    live["_tracking"] = f"flux:{name}"
            if fail:
                _set(state, ks, False, fail)
                done[name] = False
                continue
            if spec.get("prune"):
                keys = {kube.obj_key({**o, "metadata": {**o["metadata"], "namespace": o["metadata"].get("namespace") or (target or "default")}}) for o in applied}
                for key, live in list(state["cluster"]["objects"].items()):
                    if live.get("_tracking") == f"flux:{name}" and key not in keys:
                        del state["cluster"]["objects"][key]
            if spec.get("wait"):
                sick = next((o for o in applied if o["kind"] == "Deployment" and kube.workload_status(
                    state, kube.find(state, o["metadata"].get("namespace") or "default", "Deployment", o["metadata"]["name"]))["health"] != "Healthy"), None)
                if sick:
                    _set(state, ks, False, f"health check failed after 30s: Deployment/{sick['metadata'].get('namespace')}/{sick['metadata']['name']} status: 'InProgress'")
                    done[name] = False
                    continue
            _set(state, ks, True, f"Applied revision: {rev}", revision=rev)
            done[name] = True
    _helm_pass(state, arts)
    for ir in _flux_objs(state, "ImageRepository"):
        image = (ir.get("spec") or {}).get("image", "")
        entry = state["registry"]["images"].get(image)
        if entry is None:
            _set(state, ir, False, f"reading tags: {image}: NAME_UNKNOWN: repository name not known to registry", tags=0)
        else:
            _set(state, ir, True, f"successful scan: found {len(entry['tags'])} tags", tags=len(entry["tags"]))
    for pol in _flux_objs(state, "ImagePolicy"):
        img, why = latest_image(state, pol)
        if img:
            _set(state, pol, True, f"Latest image tag for '{img.rsplit(':', 1)[0]}' resolved to {img.rsplit(':', 1)[1]}", latestImage=img)
        else:
            _set(state, pol, False, why, latestImage="")
    for au in _flux_objs(state, "ImageUpdateAutomation"):
        _automation(state, au)


def _decrypt_files(state: dict, ks: dict, files: dict[str, str], path: str) -> tuple[dict[str, str], str]:
    """kustomize-controller's SOPS step: files with a `sops:` block are decrypted with the age key in spec.decryption.secretRef."""
    import base64
    out = dict(files)
    base = repo.norm_path("", path)
    dec = ks.get("spec", {}).get("decryption") or {}
    ns = ks["metadata"].get("namespace") or FLUX_NS
    key_secret = kube.find(state, ns, "Secret", (dec.get("secretRef") or {}).get("name", ""))
    for pth, text in sorted(files.items()):
        if not pth.endswith((".yaml", ".yml")) or (base and not pth.startswith(base + "/")) or "sops:" not in text:
            continue
        docs, err = repo.parse_all(text)
        if err:
            continue
        changed, new_docs = False, []
        for d in docs:
            if isinstance(d, dict) and "sops" in d:
                if key_secret is None:
                    return files, f"decryption failed for '{pth}': secret '{ns}/{(dec.get('secretRef') or {}).get('name', '')}' not found: the decryption key must be in a Secret named by spec.decryption.secretRef"
                raw = base64.b64decode((key_secret.get("data") or {}).get("age.agekey", "") or b"").decode(errors="ignore") if (key_secret.get("data") or {}).get("age.agekey") else ""
                kid = raw.replace("AGE-SECRET-KEY-", "").strip().lower()
                recipients = [str(x.get("recipient", "")) for x in ((d.get("sops") or {}).get("age") or [])]
                if not kid or f"age1{kid}" not in recipients:
                    return files, (f"decryption failed for '{pth}': Failed to get the data key required to decrypt the SOPS file.\n  Group 0: FAILED\n    "
                                   f"{', '.join(recipients) or 'age'}: FAILED: no age identity matches")
                def dec_val(v):
                    if isinstance(v, str) and v.startswith("ENC["):
                        m = re.search(r"data:([^,\]]+)", v)
                        return base64.b64decode(m.group(1)).decode() if m else v
                    if isinstance(v, dict):
                        return {k: dec_val(x) for k, x in v.items()}
                    return v
                nd = {k: dec_val(v) for k, v in d.items() if k != "sops"}
                new_docs.append(nd)
                changed = True
            else:
                new_docs.append(d)
        if changed:
            out[pth] = "---\n".join(repo.dump(x) for x in new_docs)
    return out, ""


def _helm_pass(state: dict, arts: dict) -> None:
    flux = state.get("flux") or {}
    repos = flux.get("helm_repos") or {}
    owned = flux.setdefault("helm_owned", {})
    live_names = set()
    for hr in _flux_objs(state, "HelmRelease"):
        spec = hr.get("spec") or {}
        name, ns = hr["metadata"]["name"], hr["metadata"].get("namespace") or FLUX_NS
        live_names.add(f"{ns}/{name}")
        if spec.get("suspend"):
            continue
        rname = spec.get("releaseName") or name
        tns = spec.get("targetNamespace") or ns
        blocked = None
        for dep in spec.get("dependsOn") or []:
            d = next((x for x in _flux_objs(state, "HelmRelease") if x["metadata"]["name"] == dep.get("name")), None)
            if d is None:
                blocked = f"dependency '{dep.get('namespace') or ns}/{dep.get('name')}' not found"
                break
            if not (d.get("status") or {}).get("ready"):
                blocked = f"dependency '{dep.get('namespace') or ns}/{dep.get('name')}' is not ready"
                break
        if blocked:
            _set(state, hr, False, blocked)
            continue
        cspec = (spec.get("chart") or {}).get("spec") or {}
        src = cspec.get("sourceRef") or {}
        chart, ver, err = None, "", ""
        if src.get("kind") == "HelmRepository":
            hrepo = next((x for x in _flux_objs(state, "HelmRepository") if x["metadata"]["name"] == src.get("name")), None)
            if hrepo is None:
                err = f"HelmChart '{ns}/{ns}-{name}' is not ready: HelmRepository '{src.get('namespace') or ns}/{src.get('name')}' not found"
            else:
                url = str((hrepo.get("spec") or {}).get("url", ""))
                index = repos.get(url.rstrip("/"))
                if index is None:
                    err = f"HelmChart '{ns}/{ns}-{name}' is not ready: failed to fetch Helm repository index: Get \"{url.rstrip('/')}/index.yaml\": dial tcp: lookup {url.split('//')[-1].split('/')[0]}: no such host"
                else:
                    versions = (index.get("charts") or {}).get(cspec.get("chart"))
                    if not versions:
                        err = f"HelmChart '{ns}/{ns}-{name}' is not ready: failed to find chart '{cspec.get('chart')}' in Helm repository index"
                    else:
                        rng = str(cspec.get("version") or "*")
                        cands = sorted((v for v in versions if _semver(v) and _in_range(_semver(v), rng)), key=_semver)
                        if not cands:
                            err = f"HelmChart '{ns}/{ns}-{name}' is not ready: no chart version found for {cspec.get('chart')}-{rng}"
                        else:
                            ver = cands[-1]
                            chart, cerr = helm.load_chart(versions[ver], ".")
                            if chart is None:
                                err = f"HelmChart '{ns}/{ns}-{name}' is not ready: {cerr}"
        elif src.get("kind") == "GitRepository":
            art = arts.get(src.get("name"))
            if art is None:
                err = f"HelmChart '{ns}/{ns}-{name}' is not ready: GitRepository '{src.get('namespace') or ns}/{src.get('name')}' is not ready"
            else:
                chart, cerr = helm.load_chart(art[0], str(cspec.get("chart") or "."))
                if chart is None:
                    err = f"HelmChart '{ns}/{ns}-{name}' is not ready: {cerr.removeprefix('Error: ')}"
                else:
                    ver = chart["meta"]["version"]
        else:
            err = f"HelmChart '{ns}/{ns}-{name}' is not ready: unsupported sourceRef kind {src.get('kind')}"
        if err:
            _set(state, hr, False, err)
            continue
        values = copy.deepcopy(spec.get("values") or {})
        for vf in spec.get("valuesFrom") or []:
            o = kube.find(state, ns, vf.get("kind", "ConfigMap"), vf.get("name", ""))
            if o is None:
                if not vf.get("optional"):
                    err = f"could not resolve {vf.get('kind', 'ConfigMap')} chart values reference '{ns}/{vf.get('name')}' with key '{vf.get('valuesKey', 'values.yaml')}': {vf.get('kind', 'ConfigMap')} '{vf.get('name')}' not found"
                    break
                continue
            txt = (o.get("data") or {}).get(vf.get("valuesKey", "values.yaml"))
            if txt is None:
                err = f"could not resolve {vf.get('kind', 'ConfigMap')} chart values reference '{ns}/{vf['name']}': key '{vf.get('valuesKey', 'values.yaml')}' not found"
                break
            obj, perr = repo.parse(txt)
            values = helm.deep_merge(values, obj or {}) if not perr else values
        if err:
            _set(state, hr, False, err)
            continue
        fingerprint = hashlib.md5(json.dumps([ver, values, sorted(chart["templates"].items()), chart["values"], tns, rname], sort_keys=True, default=str).encode()).hexdigest()
        cur = helm.current(state, tns, rname)
        if hr.get("_applied") == fingerprint and cur is not None and cur["status"] in ("deployed",):
            _set(state, hr, True, f"Helm {'install' if cur['revision'] == 1 else 'upgrade'} succeeded for release {tns}/{rname}.v{cur['revision']} with chart {chart['meta']['name']}@{ver}", revision=ver)
            continue
        if hr.get("_applied") == fingerprint and cur is not None and cur["status"] == "failed":
            continue      # retries are driven by `flux reconcile`, not by every pass
        rc, lines = helm.install_or_upgrade(state, chart["files"], rname, ".", tns, value_files=[], sets=[], atomic=False, wait=True, install=True,
                                            create_ns=bool((spec.get("install") or {}).get("createNamespace")), extra_values=values, chart_obj=chart)
        live = state["cluster"]["objects"].get(kube.obj_key(hr)) or hr
        live["_applied"] = fingerprint
        verb = "install" if cur is None else "upgrade"
        if rc == 0:
            cur2 = helm.current(state, tns, rname)
            owned[f"{tns}/{rname}"] = f"{ns}/{name}"
            _set(state, hr, True, f"Helm {verb} succeeded for release {tns}/{rname}.v{cur2['revision']} with chart {chart['meta']['name']}@{ver}", revision=ver)
        else:
            reason = next((ln for ln in lines if ln.startswith("Error")), lines[0] if lines else "failed").removeprefix("Error: ")
            extra = " ".join(ln for ln in lines if ln.startswith("("))
            _set(state, hr, False, f"Helm {verb} failed for release {tns}/{rname} with chart {chart['meta']['name']}@{ver}: {reason} {extra}".strip())
    for key, owner in list(owned.items()):
        if owner not in live_names:
            tns, rname = key.split("/", 1)
            helm.uninstall(state, tns, rname)
            del owned[key]


def _automation(state: dict, au: dict) -> None:
    spec = au.get("spec") or {}
    if spec.get("suspend"):
        return
    r = state["repo"]
    push = ((spec.get("git") or {}).get("push") or {}).get("branch") or "main"
    branch = (((spec.get("git") or {}).get("checkout") or {}).get("ref") or {}).get("branch") or push
    if branch not in r["branches"]:
        _set(state, au, False, f"git checkout failed: branch {branch} not found")
        return
    base = (spec.get("update") or {}).get("path", "./").strip("./")
    files = repo.files_at(r, branch)
    policies = {o["metadata"]["name"]: o for o in _flux_objs(state, "ImagePolicy")}
    changes: dict[str, str | None] = {}
    marker = re.compile(r'^(?P<head>\s*(?:-\s*)?image:\s*)(?P<val>\S+)(?P<tail>\s*#\s*(?P<json>\{.*\}))\s*$')
    for path, text in sorted(files.items()):
        if not (path.startswith(base) if base else True) or not path.endswith((".yaml", ".yml")):
            continue
        out, changed = [], False
        for line in text.split("\n"):
            m = marker.match(line)
            if m:
                try:
                    ref = json.loads(m.group("json")).get("$imagepolicy", "")
                except ValueError:
                    ref = ""
                bits = ref.split(":")
                pname, part = (bits[1] if len(bits) > 1 else ""), (bits[2] if len(bits) > 2 else "")
                pol = policies.get(pname)
                latest = ((pol or {}).get("status") or {}).get("latestImage")
                if latest:
                    newval = latest.rsplit(":", 1)[1] if part == "tag" else latest.rsplit(":", 1)[0] if part == "name" else latest
                    if newval != m.group("val"):
                        line = f"{m.group('head')}{newval}{m.group('tail')}"
                        changed = True
            out.append(line)
        if changed:
            changes[path] = "\n".join(out)
    if changes:
        sha = repo.commit(r, push, changes, "Update image automation: new tags from image policies", "fluxcdbot")
        _set(state, au, True, f"pushed commit '{sha}' to {push}", lastPush=sha)
    else:
        prev = (au.get("status") or {}).get("lastPush")
        _set(state, au, True, "no update made" + (f", last commit '{prev}'" if prev else "") + ": no setter markers matched a resolved image policy")


# ── ticking ────────────────────────────────────────────────────────────────────

def _fingerprint(state: dict) -> str:
    snap = {"c": {k: {kk: vv for kk, vv in v.items() if kk != "status"} for k, v in state["cluster"]["objects"].items()},
            "h": state["repo"]["branches"], "a": {n: [(a.get("op") or {}).get("at"), json.dumps(a["spec"], sort_keys=True, default=str)] for n, a in state["argo"]["apps"].items()},
            "helm": {k: len(v["history"]) for k, v in (state.get("helm", {}).get("releases") or {}).items()}}
    return hashlib.md5(json.dumps(snap, sort_keys=True, default=str).encode()).hexdigest()


def tick(state: dict) -> None:
    attempted: set = set()
    for _ in range(8):
        before = _fingerprint(state)
        _apps_from_cluster(state)
        _appset_pass(state)
        _eso_pass(state)
        _hpa_pass(state)
        if state.get("flux"):
            _flux_pass(state)
        _argo_pass(state, attempted)
        if _fingerprint(state) == before:
            break
    for name in state["argo"]["apps"]:
        compute(state, name)


# ── actions ────────────────────────────────────────────────────────────────────

def _ok(msg: str, **extra) -> dict:
    return {"ok": True, "message": msg, **extra}


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _flux_obj(state: dict, kind: str, name: str) -> dict | None:
    return next((o for o in _flux_objs(state, kind) if o["metadata"]["name"] == name), None)


def rbac_check(state: dict, action: str, app_name: str, app: dict) -> str:
    """Argo CD RBAC from the argocd-rbac-cm ConfigMap (Casbin policy lines). Empty string when allowed."""
    import fnmatch
    cfg = (state.get("argo") or {}).get("rbac")
    if not cfg or not cfg.get("enabled"):
        return ""
    user = cfg.get("user") or {"sub": "lab-user", "groups": []}
    data = ((kube.find(state, "argocd", "ConfigMap", "argocd-rbac-cm") or {}).get("data")) or {}
    policies: list[list[str]] = [["p", "role:readonly", "applications", "get", "*/*", "allow"], ["p", "role:admin", "*", "*", "*/*", "allow"]]
    grants: list[tuple[str, str]] = []
    for line in str(data.get("policy.csv", "")).splitlines():
        parts = [x.strip() for x in line.split(",")]
        if not parts or not parts[0] or parts[0].startswith("#"):
            continue
        if parts[0] == "p" and len(parts) >= 5:
            policies.append(parts + ["allow"] * (6 - len(parts)))
        elif parts[0] == "g" and len(parts) >= 3:
            grants.append((parts[1], parts[2]))
    subjects = {user["sub"], *user.get("groups", [])}
    if data.get("policy.default"):
        subjects.add(str(data["policy.default"]))
    changed = True
    while changed:
        changed = False
        for who, role in grants:
            if who in subjects and role not in subjects:
                subjects.add(role)
                changed = True
    obj = f"{app['spec'].get('project', 'default') or 'default'}/{app_name}"
    allowed = denied = False
    for pol in policies:
        _p, sub, res, act, o, eff = pol[:6]
        if sub in subjects and res in ("applications", "*") and act in (action, "*") and fnmatch.fnmatchcase(obj, o):
            if eff == "deny":
                denied = True
            else:
                allowed = True
    if allowed and not denied:
        return ""
    return f"rpc error: code = PermissionDenied desc = permission denied: applications, {action}, {obj}, sub: {user['sub']}, iat: {iso(state.get('clock', 0))}"


def handle_action(state: dict, action: str, payload: dict) -> dict | None:
    from .cicd_graded import audit
    if action in ("argo_sync", "argo_refresh", "argo_edit_app", "argo_diff", "argo_rollback"):
        name = str(payload.get("name") or "")
        app = state["argo"]["apps"].get(name)
        if app is None:
            return _err(f"application '{name}' not found")
        needed = {"argo_sync": "sync", "argo_rollback": "sync", "argo_edit_app": "update"}.get(action, "get")
        denied = rbac_check(state, needed, name, app)
        if denied:
            return _err(denied)
        if action == "argo_rollback":
            auto = (app["spec"].get("syncPolicy") or {}).get("automated")
            if auto:
                return _err("rpc error: code = FailedPrecondition desc = rollback cannot be initiated when auto-sync is enabled")
            entry = next((h for h in app.get("history", []) if h["id"] == int(payload.get("id") or 0) and h.get("phase") == "Succeeded"), None)
            if entry is None:
                return _err(f"rpc error: code = InvalidArgument desc = unable to find a successful deployment with ID {payload.get('id')}")
            op = sync(state, name, trigger="rollback", revision=entry["revision"], prune=bool(payload.get("prune")))
            tick(state)
            audit(state, "argo_rollback", name=name, id=entry["id"])
            return _ok(f"Rollback {op['phase'].lower()}: {op['message']}", phase=op["phase"])
        if action == "argo_refresh":
            compute(state, name)
            tick(state)
            return _ok(f"Refreshed {name}")
        if action == "argo_diff":
            app["diff_viewed"] = True
            state.setdefault("evidence", {}).setdefault("argo_diff", []).append(name)
            return _ok("Diff opened")
        if action == "argo_edit_app":
            obj, err = repo.parse(str(payload.get("yaml") or ""))
            if err or not isinstance(obj, dict):
                return _err(f"error: the Application manifest is not valid YAML ({err or 'not a mapping'})")
            if obj.get("kind") != "Application" or (obj.get("metadata") or {}).get("name") != name:
                return _err("error: kind must stay Application and the name cannot change")
            spec = obj.get("spec")
            if not isinstance(spec, dict) or not spec.get("source") or not spec.get("destination"):
                return _err("error: spec.source and spec.destination are required")
            app["spec"] = spec
            if app.get("owner") == "cluster":
                live = kube.find(state, "argocd", "Application", name)
                if live is not None:
                    live["spec"] = copy.deepcopy(spec)
            audit(state, "argo_edit_app", name=name)
            tick(state)
            return _ok(f"Application {name} updated")
        # argo_sync
        prune = bool(payload.get("prune"))
        op = sync(state, name, trigger="manual", prune=prune)
        tick(state)
        audit(state, "argo_sync", name=name, prune=prune)
        return _ok(f"Sync {op['phase'].lower()}: {op['message']}", phase=op["phase"])
    if action == "argo_edit_object":
        kind, name = str(payload.get("kind") or ""), str(payload.get("name") or "")
        if kind not in ("AppProject", "ApplicationSet"):
            return _err("only AppProject and ApplicationSet objects can be edited here")
        cur = kube.find(state, "argocd", kind, name)
        if cur is None:
            return _err(f"{kind} '{name}' not found")
        obj, err = repo.parse(str(payload.get("yaml") or ""))
        if err or not isinstance(obj, dict) or obj.get("kind") != kind or (obj.get("metadata") or {}).get("name") != name:
            return _err(f"error: the {kind} manifest is not valid YAML, or its kind or name changed ({err or 'mismatch'})")
        obj.setdefault("metadata", {})["namespace"] = "argocd"
        ok, msg = kube.apply_object(state, obj, "argocd")
        if not ok:
            return _err(f"error: {msg}")
        audit(state, "argo_edit_object", kind=kind, name=name)
        tick(state)
        return _ok(f"{kind} {name} updated")
    if action == "rollout_restart":
        ns, name = str(payload.get("namespace") or "default"), str(payload.get("name") or "")
        ok, msg = kube.rollout_restart(state, ns, name)
        if ok:
            from .cicd_graded import audit as _a
            _a(state, "rollout_restart", namespace=ns, name=name)
            tick(state)
        return _ok(msg) if ok else _err(msg)
    if action in ("flux_reconcile", "flux_suspend", "flux_resume"):
        kind = {"gitrepository": "GitRepository", "kustomization": "Kustomization", "imagepolicy": "ImagePolicy",
                "imagerepository": "ImageRepository", "imageupdateautomation": "ImageUpdateAutomation", "helmrelease": "HelmRelease",
                "helmrepository": "HelmRepository"}.get(str(payload.get("kind") or "").lower())
        o = _flux_obj(state, kind or "", str(payload.get("name") or ""))
        if o is None:
            return _err("Flux resource not found")
        if action == "flux_reconcile":
            if (o.get("spec") or {}).get("suspend"):
                return _err(f"{kind}/{o['metadata']['name']} is suspended: resume it before reconciling")
            live = state["cluster"]["objects"].get(kube.obj_key(o))
            if live is not None:
                live.pop("_applied", None)
            tick(state)
            return _ok(f"Reconciled {kind}/{o['metadata']['name']}")
        suspend = action == "flux_suspend"
        o.setdefault("spec", {})["suspend"] = suspend
        if not suspend:
            o["spec"].pop("suspend", None)
        audit(state, action, kind=kind, name=o["metadata"]["name"])
        tick(state)
        return _ok(f"{'Suspended' if suspend else 'Resumed'} {kind}/{o['metadata']['name']}")
    return _err(f"Unknown action: {action}")


# ── views ──────────────────────────────────────────────────────────────────────

def argo_view(state: dict) -> dict:
    apps = []
    for name, app in state["argo"]["apps"].items():
        st = app.get("status") or compute(state, name)
        apps.append({"name": name, "project": app["spec"].get("project", "default"), "spec": app["spec"],
                     "yaml": repo.dump({"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": {"name": name, "namespace": "argocd"}, "spec": app["spec"]}),
                     "sync": st["sync"], "health": st["health"], "revision": st["revision"][:7] if st["revision"] else "",
                     "conditions": st["conditions"], "resources": st["resources"], "op": app.get("op"), "history": app.get("history", []),
                     "auto": (app["spec"].get("syncPolicy") or {}).get("automated"),
                     "options": (app["spec"].get("syncPolicy") or {}).get("syncOptions") or [],
                     "owner": app.get("owner", ""), "blocked": app.get("blocked", ""), "ignore": app["spec"].get("ignoreDifferences") or []})
    projects = []
    for o in kube.objects_of(state, "AppProject"):
        projects.append({"name": o["metadata"]["name"], "yaml": repo.dump(kube.comparable(o)), "spec": o.get("spec") or {},
                         "apps": sorted(n for n, a in state["argo"]["apps"].items() if (a["spec"].get("project") or "default") == o["metadata"]["name"])})
    projects.insert(0, {"name": "default", "yaml": "", "spec": {}, "builtin": True,
                        "apps": sorted(n for n, a in state["argo"]["apps"].items() if (a["spec"].get("project") or "default") == "default")})
    sets = [{"name": o["metadata"]["name"], "yaml": repo.dump(kube.comparable(o)), "status": o.get("status") or {},
             "apps": sorted(n for n, a in state["argo"]["apps"].items() if a.get("owner") == f"appset:{o['metadata']['name']}")} for o in kube.objects_of(state, "ApplicationSet")]
    return {"apps": apps, "projects": projects, "appsets": sets, "rbac": bool((state["argo"].get("rbac") or {}).get("enabled")),
            "rbac_user": (state["argo"].get("rbac") or {}).get("user")}


def flux_view(state: dict) -> dict:
    if not state.get("flux"):
        return {}

    def row(o: dict) -> dict:
        st = o.get("status") or {}
        spec = o.get("spec") or {}
        return {"kind": o["kind"], "name": o["metadata"]["name"], "namespace": o["metadata"].get("namespace", FLUX_NS), "ready": st.get("ready"),
                "message": st.get("message", ""), "revision": st.get("revision", ""), "suspended": bool(spec.get("suspend")),
                "latest": st.get("latestImage", ""), "tags": st.get("tags"), "yaml": repo.dump(kube.comparable(o)),
                "depends": [d.get("name") for d in spec.get("dependsOn") or []], "path": spec.get("path", ""), "url": spec.get("url", "")}

    kinds = ("GitRepository", "Kustomization", "HelmRepository", "HelmRelease", "ImageRepository", "ImagePolicy", "ImageUpdateAutomation")
    return {k: [row(o) for o in _flux_objs(state, k)] for k in kinds}
