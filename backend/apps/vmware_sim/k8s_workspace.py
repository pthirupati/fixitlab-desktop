"""The learner's own simulated Kubernetes environment: clusters and project files that persist between labs.

It is keyed on an id derived from the user (never a lab session id), so no lab grader can read it and it can satisfy
no lab. Clusters run on the same object model as the graded labs; all of them share one set of project files and one
image registry. State lives in `sim_store`, so it survives restarts and app upgrades.
"""
from __future__ import annotations

import re
import uuid
from contextlib import contextmanager

from apps.labs.provisioner.simulation import sim_store

from . import k8s_api as A
from . import k8s_identity
from . import k8s_aiwork, k8s_browser, k8s_build, k8s_files, k8s_gpu, k8s_kubeadm, k8s_openshift, k8s_starters, k8s_world
from . import k8s_ctl as C
from . import k8s_engine
from . import k8s_kubectl

ENGINE = "k8s_workspace"
_NAMESPACE = uuid.UUID("8f0c4a52-6f0e-4d7a-9b4e-2a1f6c9d3e11")
# Supported releases and their latest patch, from https://kubernetes.io/releases/
VERSIONS = ("v1.38.0", "v1.37.4", "v1.36.8")
VERSIONS_CHECKED_ON = "2026-12-28"
DEFAULT_VERSION = "v1.37.4"
PROFILES = {
    "standard": {"label": "1 control plane and 3 workers", "workers": 3},
    "small": {"label": "1 control plane and 2 workers", "workers": 2},
    "single": {"label": "Single node (the control plane runs workloads)", "workers": 0},
    "openshift": {"label": "OpenShift style (simulated): oc, projects, routes and SCCs, 2 workers", "workers": 2, "platform": "openshift"},
    "nvidia-gpu": {"label": "NVIDIA GPUs (simulated): 1 CPU worker and 2 nodes with 8 x A100", "workers": 1, "accel": "nvidia", "gpu_nodes": 2},
    "amd-gpu": {"label": "AMD GPUs (simulated): 1 CPU worker and 2 nodes with 8 x MI300X", "workers": 1, "accel": "amd", "gpu_nodes": 2},
}
MAX_CLUSTERS = 3
MAX_LINE = 64 * 1024
_NAME = re.compile(r"[a-z]([a-z0-9-]{0,28}[a-z0-9])?")
LIMITATIONS = [
    "Simulated cluster (kubeadm style): there is no container runtime, so images are not really built. Static web pages "
    "are served from the files you built. A Python web server (http.server or wsgiref, standard library only) is really "
    "run, in the sandbox that runs the coding labs, once when its pod starts and once per request; so is a Node.js web "
    "server (built-in modules only, no npm packages). Nothing a program keeps in memory survives between requests. Other "
    "code is not executed.",
    "AI images under models.local (model server, trainer) are simulated: no model is loaded or trained, the model's "
    "answers come from fixed rules, and GPU memory, throughput and loss are estimates from the manifest.",
    "Version-specific API changes between releases are not modelled: only the reported versions differ. "
    "kubeadm runs over `ssh <node>`: upgrades (package repository, apt, `kubeadm upgrade`, kubelet restart), token, join and "
    "reset (spare-1 is a server outside the cluster), certificate renewal, the control plane's static pod manifests and etcd "
    "snapshot/restore. Control plane processes are not real, and a single control plane node is modelled.",
    "GPU clusters have no real GPUs: devices, nvidia-smi / amd-smi readings and GPU workloads are modelled. MIG, time-slicing, "
    "DCGM metrics are not part of these clusters yet. Faults are injected with `ssh <node> nvml-mock-ctl` (NVIDIA only; "
    "fail, status, reset).",
    "OpenShift-style clusters: `oc` project commands, Routes and SCC admission are modelled. There is no router (a route's "
    "host name is not reachable), and builds, image streams, `oc new-app` and operators from OperatorHub are not modelled.",
]


def env_id(user) -> str:
    return str(uuid.uuid5(_NAMESPACE, str(user.pk)))


def _node_count(profile: str) -> int:
    return PROFILES[profile]["workers"] + PROFILES[profile].get("gpu_nodes", 0) + 1


def _add_samples(files: dict, profile: str) -> None:
    """The vendor's manifests, added next to the learner's files without replacing any."""
    for path, text in k8s_gpu.SAMPLE_FILES.get(PROFILES[profile].get("accel", ""), {}).items():
        if f"{k8s_files.ROOT}/{path}" not in files:
            try:
                k8s_files.write(files, path, text)
            except k8s_files.FileError:
                pass  # no room left in the project: the cluster still works


def _context_name(cluster: str) -> str:
    return f"kubernetes-admin@{cluster}"


def _new_cluster(env: str, name: str, version: str, profile: str) -> dict:
    spec = {"name": name, "version": version, "workers": PROFILES[profile]["workers"]}
    state = k8s_world.new_world(seed=f"{env}:{name}", profile=spec)
    k8s_world.add_metrics_server(state)
    k8s_gpu.register_images(state)
    k8s_aiwork.register(state)
    shape = PROFILES[profile]
    if shape.get("accel"):
        k8s_gpu.add_nodes(state, shape["accel"], shape["gpu_nodes"], shape["workers"] + 1)
    if shape["workers"]:
        k8s_kubeadm.add_machine(state, "spare-1", 20)
    k8s_world._namespace_defaults(state)
    C.reconcile(state)
    if shape.get("platform") == "openshift":
        k8s_openshift.install(state)
    state["_setup"] = False
    state["workspace"] = True
    state["registry"][k8s_build.REGISTRY] = {"private": False, "repos": {}}  # reachable before the first push
    A.tick(state, 600)
    C.reconcile(state)
    state.pop("files", None)
    return {"profile": {"version": version, "profile": profile}, "state": state}


def _new_entry(env: str) -> dict:
    files = {f"{k8s_files.ROOT}/{path}": text for path, text in k8s_starters.default_files().items()}
    return {"files": files, "current": "home", "docker": k8s_build.new_docker(env),
            "clusters": {"home": _new_cluster(env, "home", DEFAULT_VERSION, "standard")}}


def _load(user) -> dict:
    env = env_id(user)
    entry = sim_store.load(env, ENGINE)
    if entry is None:
        entry = _new_entry(env)
        _save(user, entry)
    return entry


def _save(user, entry: dict) -> None:
    sim_store.save(env_id(user), ENGINE, entry, user=user)


def _bind(entry: dict, name: str) -> dict:
    """The cluster's state with the environment's shared files and image daemon attached."""
    state = entry["clusters"][name]["state"]
    k8s_aiwork.register(state)  # clusters saved before these images existed
    state["files"] = entry["files"]
    state["_docker"] = entry["docker"]
    state["kube_context"] = _context_name(name)
    state["kube_contexts"] = [
        {"name": _context_name(n), "cluster": n, "server": f"https://10.0.{i}.10:6443",
         "namespace": (c["state"].get("context") or {}).get("namespace", "default")}
        for i, (n, c) in enumerate(entry["clusters"].items())
    ]
    return state


def _unbind(state: dict) -> None:
    for key in ("files", "_docker", "kube_contexts", "_switch_context"):
        state.pop(key, None)
    state["audit"] = []  # only graders read it


@contextmanager
def _bound(entry: dict, name: str | None = None):
    name = name or entry["current"]
    state = _bind(entry, name)
    try:
        yield state
    finally:
        _unbind(state)


def _settle(state: dict) -> bool:
    """Let time pass while something is still starting or stopping."""
    pods = state.get("objs", {}).get("Pod", {}).values()
    if all(C.pod_ready(p) or (p.get("status") or {}).get("phase") == "Succeeded" for p in pods):
        return False
    A.tick(state)
    C.reconcile(state)
    return True


def _publish_everywhere(entry: dict) -> None:
    for cluster in entry["clusters"].values():
        k8s_build.publish(cluster["state"], entry["docker"])


def _execute(entry: dict, name: str, line: str) -> dict:
    """Run one command line, following `kubectl config use-context` within it."""
    bound = {"name": name, "state": _bind(entry, name)}

    def switch(state: dict) -> dict:
        wanted = state.pop("_switch_context", None)
        if not wanted:
            return state
        _unbind(state)
        entry["current"] = bound["name"] = wanted.split("@", 1)[1]
        bound["state"] = _bind(entry, bound["name"])
        return bound["state"]

    try:
        text, rc = k8s_kubectl.run_line(bound["state"], line, switch=switch)
    finally:
        _unbind(bound["state"])
    _publish_everywhere(entry)
    return {"ok": rc == 0, "output": text, "exit_code": rc}


def _on_cluster(state: dict, line: str) -> dict:
    """A console or editor action's command, against the cluster already bound."""
    text, rc = k8s_kubectl.run_line(state, line)
    return {"ok": rc == 0, "output": text, "exit_code": rc}


def _run(entry: dict, line: str) -> dict:
    if len(line) > MAX_LINE:
        return {"ok": False, "output": "bash: argument list too long", "exit_code": 126}
    first = line.split("\n", 1)[0]
    named = {m for m in re.findall(r"--context[= ]+([\w@.-]+)", first)}
    name = entry["current"]
    if named:
        if len(named) > 1:
            return {"ok": False, "output": "error: use one --context per command line in this simulator", "exit_code": 1}
        wanted = named.pop()
        match = next((n for n in entry["clusters"] if _context_name(n) == wanted), None)
        if match is None:
            return {"ok": False, "output": f'error: context "{wanted}" does not exist', "exit_code": 1}
        name = match
    return _execute(entry, name, line)


def run_line(user, line: str) -> dict:
    with sim_store.lock(env_id(user)):
        entry = _load(user)
        refusal = k8s_identity.refusal(user, entry, str(line or ""))
        if refusal:
            return {"ok": False, "output": refusal, "exit_code": 1}
        result = _run(entry, str(line or ""))
        _save(user, entry)
        return result


def get_state(user) -> dict:
    env = env_id(user)
    with sim_store.lock(env):
        entry = _load(user)
        with _bound(entry) as state:
            changed = _settle(state)
        if changed:
            _save(user, entry)  # only ever saved unbound, so files are stored once
        with _bound(entry) as state:
            k8s_world.project(state)
            view = k8s_world.public_view(state)
            k8s_kubeadm.hide_unreachable(state, view)
        clusters = [{"name": name, "context": _context_name(name), "version": c["state"].get("cluster_version") or c["profile"]["version"],
                     "profile": c["profile"]["profile"], "nodes": _node_count(c["profile"]["profile"])}
                    for name, c in entry["clusters"].items()]
        forwards = entry["clusters"][entry["current"]]["state"].get("port_forwards") or {}
        return {
            "session_id": env, "scenario_slug": "", "graded": True, "cluster": view,
            "identity": k8s_identity.who(user, entry),
            "summary": k8s_engine.object_summary(view), "limitations": LIMITATIONS,
            "workspace": {
                "current": entry["current"], "clusters": clusters, "max_clusters": MAX_CLUSTERS,
                "versions": list(VERSIONS), "default_version": DEFAULT_VERSION, "versions_checked_on": VERSIONS_CHECKED_ON,
                "profiles": [{"id": key, "label": value["label"]} for key, value in PROFILES.items()],
                "starters": sorted(k8s_starters.STARTERS),
                "files_version": str(uuid.uuid5(_NAMESPACE, repr(sorted(entry["files"].items())))),
                "forwards": [{"local": int(port), **target} for port, target in sorted(forwards.items())],
            },
        }


def _cluster_action(user, entry: dict, action: str, payload: dict) -> dict:
    env, clusters = env_id(user), entry["clusters"]
    name = str(payload.get("name") or "").strip()
    if action == "create_cluster":
        version = str(payload.get("version") or DEFAULT_VERSION)
        profile = str(payload.get("profile") or "standard")
        if not _NAME.fullmatch(name):
            return {"ok": False, "error": "cluster names use lowercase letters, digits and '-', up to 30 characters"}
        if name in clusters:
            return {"ok": False, "error": f"a cluster named {name} already exists"}
        if len(clusters) >= MAX_CLUSTERS:
            return {"ok": False, "error": f"you can keep {MAX_CLUSTERS} clusters; delete one first"}
        if version not in VERSIONS or profile not in PROFILES:
            return {"ok": False, "error": "unknown version or size"}
        clusters[name] = _new_cluster(env, name, version, profile)
        k8s_build.publish(clusters[name]["state"], entry["docker"])
        _add_samples(entry["files"], profile)
        entry["current"] = name
        return {"ok": True, "message": f"cluster {name} created; current context is {_context_name(name)}"}
    if action == "use_cluster":
        if name not in clusters:
            return {"ok": False, "error": f"no cluster named {name}"}
        entry["current"] = name
        return {"ok": True, "message": f'Switched to context "{_context_name(name)}".'}
    if action == "delete_cluster":
        if name not in clusters:
            return {"ok": False, "error": f"no cluster named {name}"}
        if len(clusters) == 1:
            return {"ok": False, "error": "this is your only cluster; reset it instead"}
        del clusters[name]
        if entry["current"] == name:
            entry["current"] = next(iter(clusters))
        return {"ok": True, "message": f"cluster {name} deleted"}
    # reset_cluster: the same size and version, empty again. Files and pushed images stay.
    current = entry["current"]
    profile = clusters[current]["profile"]
    clusters[current] = _new_cluster(env, current, profile["version"], profile["profile"])
    k8s_build.publish(clusters[current]["state"], entry["docker"])
    return {"ok": True, "message": f"cluster {current} reset; your files and pushed images were kept"}


def apply_action(user, action: str, payload: dict | None = None) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    env = env_id(user)
    with sim_store.lock(env):
        if action == "reset":
            _save(user, _new_entry(env))
            return {"ok": True, "message": "Workspace reset: new cluster and the starter files."}
        entry = _load(user)
        if action in ("sign_in", "sign_out"):
            result = k8s_identity.sign(user, entry, action, payload)
            _save(user, entry)
            return result
        refusal = k8s_identity.refusal(user, entry, str(payload.get("line") or "") if action == "kubectl" else None,
                                       action)
        if refusal:
            return {"ok": False, "error": refusal}
        if action in ("create_cluster", "use_cluster", "delete_cluster", "reset_cluster"):
            result = _cluster_action(user, entry, action, payload)
        elif action == "kubectl":
            line = str(payload.get("line") or "")
            result = k8s_files.editor_request(entry["files"], line, lambda command: _run(entry, command))
            if result is None:
                res = _run(entry, line)
                result = {"ok": True, "message": "", "output": res["output"], "exit_code": res["exit_code"]}
        elif action == "add_starter":
            project = k8s_starters.STARTERS.get(str(payload.get("name") or ""))
            if project is None:
                return {"ok": False, "error": "unknown starter project"}
            added = [p for p in project if f"{k8s_files.ROOT}/{p}" not in entry["files"]]
            try:
                for path in added:
                    k8s_files.write(entry["files"], path, project[path])
            except k8s_files.FileError as exc:
                return {"ok": False, "error": str(exc)}
            result = {"ok": True, "message": f"added {len(added)} file(s); files you already have were left alone"}
        elif action == "http_request":
            with _bound(entry) as state:
                _settle(state)
                page = k8s_browser.request(state, str(payload.get("url") or ""), str(payload.get("method") or "GET").upper(),
                                           str(payload.get("body") or ""))
            result = {"ok": True, "message": "", "page": page}
        else:
            with _bound(entry) as state:
                result = k8s_engine.object_action(state, action, payload, save=lambda: None,
                                                  run=lambda line: _on_cluster(state, line))
            _publish_everywhere(entry)
        _save(user, entry)
        return result


def drop(env: str) -> None:
    sim_store.delete(env, ENGINE)


sim_store.register(ENGINE, prefix="k8s_workspace", drop=drop)
