"""The Kubernetes console, terminal and grader of one environment, on one cluster state: the object model
(`k8s_world` / `k8s_ctl`). A Kubernetes lab gets its own planted world; any other environment gets the company's
cluster (`k8s_company`)."""

from __future__ import annotations

import logging
import re
import time


from apps.labs.provisioner.simulation import company_env, sim_adapters, sim_store
from apps.labs.provisioner.simulation import hw_faults

from . import gpu_cluster
from . import hw_follow
from . import k8s_hostboot

from . import k8s_company, k8s_files, k8s_kubeadm, k8s_labs, k8s_multi, k8s_world
from .graded_labs import GRADED_REFUSAL

logger = logging.getLogger(__name__)

SESSION_TTL = 7200  # 2-hour TTL matching VMware sessions

# Sessions live in sim_store: a database row per lab, with the Django cache in front of it.

def _load_session(session_id: str) -> dict | None:
    return sim_store.load(session_id, "kubernetes")


def _save_session(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "kubernetes", entry)


@sim_store.locked
def _ensure_session(session_id: str, scenario_slug: str = "") -> dict:
    key = str(session_id)
    hw_faults.ensure_seed(key, scenario_slug)
    entry = _load_session(key)
    lab = k8s_labs.LABS.has_lab(scenario_slug)
    # Rebuilt when there is none yet, when it was saved by a version without the object store, and when a Kubernetes lab
    # asks for its world after the company cluster was looked at.
    if entry is None or "objs" not in entry["state"] or (lab and not entry["state"].get("graded")):
        if lab:
            # A lab's cluster is planted with that lab's own fault (never a slug-substring preset).
            state = k8s_world.new_world(seed=key)
            k8s_labs.LABS.setup_lab(state, scenario_slug)
            k8s_world.finish_setup(state)
        else:
            state = k8s_company.new_world(key)
        entry = {"session_id": key, "scenario_slug": scenario_slug, "state": state,
                 "created_at": _now_iso()}
        _save_session(key, entry)
    # The company cluster may have been looked at (terminal, resource index) before an OpenShift console opened it.
    if entry["state"].get("company") and k8s_company.wants_openshift(scenario_slug) and not entry["state"].get("openshift"):
        k8s_company.add_openshift(entry["state"])
        _save_session(key, entry)
    return entry


def _sync_vm_nodes(session_id: str, state: dict) -> bool:
    """Fold what the learner did in the VMware console into the cluster of a lab whose nodes are VMs.
    `state["vm_nodes"]` names those nodes. A hung machine recovers on reset; a powered-off one stops reporting; a new one joins."""
    wanted = state.get("vm_nodes")
    if not wanted:
        return False
    from apps.labs.provisioner.simulation.vmware_bridge import k8s_node_states
    from . import k8s_api, k8s_ctl, k8s_model as M
    flags = k8s_node_states(str(session_id))
    changed = False
    for name, spec in wanted.items():
        online, reset, offline = (bool(flags[k].get(name)) for k in ("online", "reset", "offline"))
        node = M.get(state, "Node", "", name)
        if node is None:
            if online:
                node = k8s_world.add_node(state, name, idx=spec["idx"])
                node["metadata"]["_t"] = int(state.get("clock", 0))
                node["metadata"]["creationTimestamp"] = k8s_api.iso(node["metadata"]["_t"])
                changed = True
            continue
        host = node.setdefault("_host", {"units": {"kubelet": {"active": True}, "containerd": {"active": True}}})
        if online or reset:
            hung, off = host.pop("hung", None), host.pop("powered_off", None)
            changed = changed or bool(hung or off)
        elif offline and not host.get("powered_off"):
            host["powered_off"] = True
            changed = True
    if changed:
        k8s_api.tick(state)
        k8s_ctl.reconcile(state)
        k8s_world.project(state)
    return changed


def _follow_outages(session_id: str, state: dict) -> bool:
    """A node whose machine went down in another console of this environment (powered off in vCenter or a cloud, or
    its server failed on the data center floor) stops reporting, and returns with the machine. Only what this did is
    ever undone, so a fault the lab planted stays. Returns True when something changed."""
    from . import k8s_api, k8s_ctl, k8s_model as M

    changed = False
    for node in M.listing(state, "Node"):
        down = company_env.node_outage(session_id, M.name_of(node)) is not None
        host = node.setdefault("_host", {"units": {"kubelet": {"active": True}, "containerd": {"active": True}}})
        if down and not host.get("powered_off"):
            host["powered_off"] = host["env_off"] = changed = True
        elif not down and host.pop("env_off", False):
            host.pop("powered_off", None)
            changed = True
    if changed:
        k8s_api.tick(state)
        k8s_ctl.reconcile(state)
        k8s_world.project(state)
    return changed


def _refresh_hardware(session_id: str, entry: dict) -> None:
    changed = _sync_vm_nodes(session_id, entry["state"])
    changed = k8s_hostboot.follow(session_id, entry["state"]) or changed
    changed = hw_follow.cluster(session_id, entry["state"]) or changed
    changed = _follow_outages(session_id, entry["state"]) or changed
    # Last: the GPU server's own model has the say about its node.
    if gpu_cluster.mirror(session_id, entry["state"]) or changed:
        _save_session(str(session_id), entry)


@sim_store.locked
def sync_project_files(session_id: str, shell_state) -> None:
    """Keep /home/lab of the lab's OS terminal and the project files of its cluster (what the editor and the docked kubectl
    terminal use) the same. `_shell_sync` holds the last agreed text, so a change or delete on either side reaches the other;
    when both changed, the editor's copy wins."""
    entry = _load_session(str(session_id))
    if not entry or "objs" not in entry["state"]:
        return
    state = entry["state"]
    files = state.setdefault("files", {})
    base = state.get("_shell_sync") or {}
    prefix = k8s_files.ROOT + "/"
    host = {}
    for path in list(shell_state.vfs):
        if path.startswith(prefix):
            text = shell_state.read_file(path)
            if text is not None:
                host[path] = text
    for parent in _parents(prefix + "x"):  # `cd /home/lab` works before the first file exists
        if parent not in shell_state.vfs:
            shell_state._mkdir(parent)
    merged: dict[str, str] = {}
    changed = False
    for path in sorted(set(base) | set(host) | {p for p in files if p.startswith(prefix)}):
        mine, theirs = files.get(path), host.get(path)
        new = mine if mine != base.get(path) else theirs
        if new is None:
            if theirs is not None:
                shell_state.vfs.pop(path, None)
            changed = files.pop(path, None) is not None or changed
            continue
        if mine != new:
            try:
                k8s_files.write(files, path, new)
            except k8s_files.FileError:
                continue  # too big or an unsupported name: it stays on the terminal's side only
            changed = True
        if theirs != new:
            for parent in _parents(path):
                if parent not in shell_state.vfs:
                    shell_state._mkdir(parent)
            shell_state.write_file(path, new)
        merged[path] = new
    if changed or merged != base:
        state["_shell_sync"] = merged
        _save_session(str(session_id), entry)


def _parents(path: str) -> list[str]:
    parts = path.strip("/").split("/")[:-1]
    return ["/" + "/".join(parts[:i + 1]) for i in range(len(parts))]


def object_summary(view: dict) -> dict:
    """The overview counters for a `k8s_world.public_view`."""
    pods = view["pods"]
    return {
        "nodes_ready": sum(1 for n in view["nodes"] if n["status"] == "Ready"), "nodes_total": len(view["nodes"]),
        "pods_running": sum(1 for p in pods if p["status"] == "Running" and p.get("ready", "").split("/")[0] == p.get("ready", "").split("/")[-1]),
        "pods_pending": sum(1 for p in pods if p["phase"] == "Pending"), "pods_terminating": sum(1 for p in pods if p["phase"] == "Terminating"),
        "pods_crashloop": sum(1 for p in pods if p["status"] in ("CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError")),
        "nodes_draining": 0, "pods_total": len(pods),
        "deployments_healthy": sum(1 for d in view["deployments"] if d["readyReplicas"] == d["replicas"]),
        "deployments_total": len(view["deployments"]), "namespaces": len(view["namespaces"]),
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _state_view(session_id: str, entry: dict, scenario_slug: str) -> dict:
    state = entry["state"]
    slug = state.get("lab_slug") or entry.get("scenario_slug") or scenario_slug
    with k8s_multi.bound(state) as shown:
        k8s_world.project(shown)
        view = k8s_world.public_view(shown)
        k8s_kubeadm.hide_unreachable(shown, view)
    summary = object_summary(view)
    lab = k8s_labs.LABS.get(slug)  # includes the Kubernetes side of a cross-technology lab
    return {"session_id": str(session_id), "scenario_slug": slug, "cluster": view, "summary": summary, "graded": True,
            "lab_browser": "_docker" in state, "lab": k8s_labs.LABS.lab_block(state, slug), "limitations": lab["limitations"] if lab else []}


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    from .gpu_labs import LABS as gpu_labs

    if scenario_slug and gpu_labs.has_lab(scenario_slug):  # the lab's server is a node of the cluster shown here
        from . import gpu_engine

        gpu_engine.get_state(session_id, scenario_slug)
    entry = _ensure_session(session_id, scenario_slug)
    _refresh_hardware(session_id, entry)
    view = _state_view(session_id, entry, scenario_slug)
    _mirror_nodes(session_id, view["cluster"]["nodes"])
    return view


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "kubernetes")


def _resources(entry: dict) -> list[dict]:
    """The cluster, its nodes, deployments and pods for the shared resource index (see sim_store)."""
    state = entry.get("state") or {}
    if "objs" in state:
        k8s_world.project(state)  # the cluster keeps objects; these are its flat lists
    cluster = sim_store.resource("kubernetes", "k8s_cluster", state.get("cluster_name") or "cluster", "up")
    out = [cluster]
    nodes = {}
    for node in state.get("nodes", []):
        row = sim_store.resource(
            "kubernetes", "k8s_node", node["name"], "up" if node.get("status") == "Ready" else "down",
            depends_on=[cluster["id"]],
            attrs={"status": node.get("status"), "unschedulable": bool(node.get("unschedulable")),
                   **_node_usage(node)},
        )
        nodes[node["name"]] = row["id"]
        out.append(row)
    for dep in state.get("deployments", []):
        wanted, ready = dep.get("replicas", 0), dep.get("readyReplicas", 0)
        status = "up" if ready >= wanted else "degraded" if ready else "down"
        out.append(sim_store.resource(
            "kubernetes", "deployment", dep["name"], status, scope=dep.get("namespace") or "",
            depends_on=[cluster["id"]], attrs={"replicas": wanted, "ready": ready},
        ))
    for pod in state.get("pods", []):
        ready = all(c.get("state") == "running" for c in pod.get("containers", []))
        phase = pod.get("phase")
        status = "up" if phase == "Succeeded" or (phase == "Running" and ready) else "pending" if phase == "Pending" else "down"
        out.append(sim_store.resource(
            "kubernetes", "pod", pod["name"], status, scope=pod.get("namespace") or "",
            depends_on=[nodes[pod["node"]]] if pod.get("node") in nodes else [cluster["id"]], attrs={"phase": phase},
        ))
    return out


def _node_usage(node: dict) -> dict:
    """What `kubectl describe node` shows as allocated: pod requests against allocatable."""
    if node.get("status") != "Ready":
        return {}
    requested, allocatable = node.get("requested") or {}, node.get("allocatable") or {}
    cpu = sim_adapters.percent(requested.get("cpu"), allocatable.get("cpu"))
    memory = sim_adapters.percent(requested.get("memory"), allocatable.get("memory"))
    return sim_adapters.usage([cpu], [memory], "pod requests against allocatable")


def _mirror_nodes(session_id: str, nodes: list[dict]) -> None:
    """Put the cluster's nodes in the session's server registry. Only beside an existing primary server, so a
    node never becomes "the lab terminal's machine", and always powered on: NotReady is not a power state, and
    powering a node off here would also cut `ssh` to the very node the learner has to repair."""
    try:
        from apps.labs.provisioner.simulation.server_identity import list_servers, sync_k8s_nodes

        # The GPU server's identity is the floor's; the cluster does not say whether it is powered.
        host = gpu_cluster.host_of(session_id)
        nodes = [n for n in nodes if n["name"] != host]

        if not any((s.get("tags") or {}).get("role") == "primary" for s in list_servers(session_id)):
            return
        sync_k8s_nodes(session_id, [
            {**n, "cpu_capacity": (n.get("capacity") or {}).get("cpu"),
             "mem_capacity": (n.get("capacity") or {}).get("memory")}
            for n in nodes
        ], keep_powered=True)
    except Exception:
        logger.debug("cluster node mirror skipped for session %s", session_id, exc_info=True)


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _load_session(str(session_id))
    if not entry or "objs" not in entry["state"]:
        return {"ok": False, "error": "Kubernetes session not found"}
    _refresh_hardware(session_id, entry)
    state = entry["state"]
    if action in ("kubernetes_http", "k8s_http", "http_api") and not state.get("graded"):
        url = payload.get("url") or payload.get("path") or "/api/v1/pods"
        status, body = kubernetes_http_api(url, state)
        return {"ok": status < 400, "status": status, "body": body}
    with k8s_multi.bound(state) as shown:
        return object_action(shown, action, payload, run=lambda line: run_command(session_id, line),
                             save=lambda: _save_session(str(session_id), entry))


# Paths of the apiserver that `curl https://127.0.0.1:6443/...` can read: core and apps lists and single objects.
_HTTP_KINDS = {("api/v1", "pods"): "Pod", ("api/v1", "services"): "Service", ("api/v1", "configmaps"): "ConfigMap",
               ("api/v1", "nodes"): "Node", ("api/v1", "namespaces"): "Namespace",
               ("apis/apps/v1", "deployments"): "Deployment", ("apis/apps/v1", "daemonsets"): "DaemonSet",
               ("apis/apps/v1", "statefulsets"): "StatefulSet"}
_HTTP_PATH = re.compile(r"^/(api/v1|apis/apps/v1)(?:/namespaces/([^/]+))?/([a-z]+)(?:/([^/]+))?$")


def _status(code: int, message: str, reason: str = "") -> dict:
    return {"kind": "Status", "apiVersion": "v1", "status": "Success" if code < 400 else "Failure", "code": code,
            **({"message": message, "reason": reason} if code >= 400 else {})}


def kubernetes_http_api(url_or_path: str, state: dict | None = None) -> tuple[int, dict]:
    """The apiserver's HTTP surface over the cluster's objects. Returns ``(http_status, body)``."""
    from urllib.parse import parse_qs, urlparse

    from . import k8s_model as M

    state = state or {}
    raw = (url_or_path or "").strip()
    if not raw:
        return 400, _status(400, "empty URL", "BadRequest")
    parsed = urlparse(raw)
    norm = (parsed.path or "/").rstrip("/") or "/"
    selector = M.parse_label_selector((parse_qs(parsed.query).get("labelSelector") or [""])[0])
    if norm in ("/api", "/apis", "/healthz", "/readyz", "/livez"):
        return 200, _status(200, "")
    m = _HTTP_PATH.match(norm)
    prefix, ns, plural, name = m.groups() if m else ("", None, "", None)
    if plural == "namespaces" and ns is None and name is None:
        kind = "Namespace"
    else:
        kind = _HTTP_KINDS.get((prefix, plural))
    if not kind:
        return 404, _status(404, f"Kubernetes API: unknown path {parsed.path}", "NotFound")
    found = [o for o in M.listing(state, kind, ns) if name is None or M.name_of(o) == name]
    version = prefix.split("/", 1)[1] if prefix.startswith("apis/") else "v1"

    def public(o: dict) -> dict:
        return {"apiVersion": version, "kind": kind, **M.public(o)}

    if name:
        if not found:
            return 404, _status(404, f'{plural}{".apps" if prefix != "api/v1" else ""} "{name}" not found', "NotFound")
        return 200, public(found[0])
    return 200, {"kind": f"{kind}List", "apiVersion": version,
                 "items": [public(o) for o in found if M.label_selector_match(selector, M.labels_of(o))]}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

@sim_store.locked
def validate_k8s_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _ensure_session(session_id, scenario_slug)
    _refresh_hardware(session_id, entry)
    state = entry["state"]
    graded = k8s_labs.LABS.validate(state, state.get("lab_slug") or scenario_slug)
    return graded if graded is not None else (False, "This lab has no cluster checks.")


# ---------------------------------------------------------------------------
# Every change goes through the kubectl interpreter so the console, the terminal and the grader agree
# ---------------------------------------------------------------------------

# Console buttons that map onto a kubectl command (the same semantics a terminal user gets).
def _line_for(action: str, p: dict) -> str | None:
    ns = p.get("namespace") or ""
    n_flag = f" -n {ns}" if ns else ""
    name = p.get("name") or p.get("pod_name") or p.get("node_name") or p.get("deployment") or ""
    if action == "scale_deployment":
        return f"kubectl scale deployment/{name} --replicas={int(p.get('replicas', 1))}{n_flag}"
    if action == "delete_pod":
        return f"kubectl delete pod {name}{n_flag}"
    if action == "restart_deployment":
        return f"kubectl rollout restart deployment/{name}{n_flag}"
    if action == "rollout_undo":
        rev = f" --to-revision={int(p['revision'])}" if p.get("revision") else ""
        return f"kubectl rollout undo deployment/{name}{rev}{n_flag}"
    if action == "cordon_node":
        return f"kubectl cordon {name}"
    if action == "uncordon_node":
        return f"kubectl uncordon {name}"
    if action == "drain_node":
        flags = "".join(f" --{f}" for f, key in (("ignore-daemonsets", "ignore_daemonsets"), ("delete-emptydir-data", "delete_emptydir_data"),
                                                  ("force", "force")) if p.get(key))
        return f"kubectl drain {name}{flags}"
    if action == "delete_resource":
        return f"kubectl delete {p.get('kind', 'pod')} {name}{n_flag}"
    return None


@sim_store.locked
def run_command(session_id: str, line: str, scenario_slug: str = "", files: dict | None = None) -> dict:
    """The terminal entry point: run one command line against the lab cluster. Returns {ok, output, exit_code}.

    `files` lets the OS terminal hand over manifests it wrote (`cat <<EOF > api.yaml`) so `kubectl apply -f api.yaml` works there too."""
    entry = _ensure_session(session_id, scenario_slug)
    _refresh_hardware(session_id, entry)
    state = entry["state"]
    for name, text in (files or {}).items():
        state.setdefault("files", {})[name] = str(text)
    answer = gpu_cluster.for_node(session_id, state, line)
    if answer is not None:
        _refresh_hardware(session_id, entry)
        _save_session(str(session_id), entry)
        return {"ok": answer[1] == 0, "output": answer[0], "exit_code": answer[1]}
    text, rc = k8s_multi.run_line(state, line)
    k8s_world.project(state)
    _save_session(str(session_id), entry)
    return {"ok": rc == 0, "output": text, "exit_code": rc}


def object_action(state: dict, action: str, payload: dict, *, run, save) -> dict:
    from . import k8s_model as M
    return M.scoped(_object_action)(state, action, payload, run=run, save=save)


def _object_action(state: dict, action: str, payload: dict, *, run, save) -> dict:
    """A console or editor action on an object-model cluster. `run(line)` executes a command line against it and
    `save()` stores the result; a graded lab and the learner's own cluster differ only in those two."""
    from . import k8s_model as M
    if action == "login":
        state["session"] = {"logged_in": True, "user": payload.get("user") or "admin"}
        save()
        return {"ok": True, "message": "Logged in"}
    if action == "http_request" and "_docker" in state:
        # The Lab Browser, in a lab where the learner builds the application.
        from . import k8s_browser
        page = k8s_browser.request(state, str(payload.get("url") or ""), str(payload.get("method") or "GET").upper(),
                                   str(payload.get("body") or ""))
        save()
        return {"ok": True, "message": "", "page": page}
    if action in ("kubernetes_http", "k8s_http", "http_api"):
        return {"ok": False, "error": "The apiserver HTTP surface is not part of this graded lab; use kubectl."}
    if action == "kubectl":
        line = str(payload.get("line") or "")
        opened = k8s_files.editor_request(state.get("files") or {}, line, run)
        if opened:
            return opened
        res = run(line)
        return {"ok": True, "message": "", "output": res["output"], "exit_code": res["exit_code"]}
    if action == "get_manifest":
        kind = M.resolve_kind(str(payload.get("kind") or ""))
        ns = payload.get("namespace") or ""
        o = M.get(state, kind, ns, str(payload.get("name") or "")) if kind else None
        if o is None:
            return {"ok": False, "error": f"{payload.get('kind')}/{payload.get('name')} not found"}
        pub = M.public(o)
        pub.pop("status", None)
        md = pub["metadata"]
        for k in ("uid", "resourceVersion", "creationTimestamp", "generation", "managedFields", "ownerReferences"):
            md.pop(k, None)
        (md.get("annotations") or {}).pop("kubectl.kubernetes.io/last-applied-configuration", None)
        if not md.get("annotations"):
            md.pop("annotations", None)
        return {"ok": True, "text": M.dump_yaml(pub)}
    if action in ("save_manifest", "delete_file", "rename_file"):
        files = state.setdefault("files", {})
        name = str(payload.get("name") or "")
        try:
            if action == "save_manifest":
                message = f"saved {k8s_files.write(files, name, str(payload.get('text') or ''))}"
            elif action == "delete_file":
                message = "deleted " + ", ".join(k8s_files.delete(files, name))
            else:
                message = f"renamed to {k8s_files.rename(files, name, str(payload.get('new_name') or ''))}"
        except k8s_files.FileError as exc:
            return {"ok": False, "error": str(exc)}
        save()
        return {"ok": True, "message": message}
    if action == "read_manifest":
        name = str(payload.get("name") or "")
        try:
            text = (state.get("files") or {}).get(k8s_files.resolve(name))
        except k8s_files.FileError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": text is not None, "text": text or "", "error": "" if text is not None else f"{name}: no such file"}
    if action == "apply_manifest":
        text = str(payload.get("text") or "")
        nsflag = f" -n {payload['namespace']}" if payload.get("namespace") else ""
        res = run(f"kubectl apply -f -{nsflag} <<__FIXITLAB_EOF__\n{text}\n__FIXITLAB_EOF__")
        return {"ok": res["exit_code"] == 0, "message": res["output"], "output": res["output"], "error": "" if res["exit_code"] == 0 else res["output"]}
    from . import k8s_company_actions
    form = k8s_company_actions.handle(state, action, payload, save=save)
    if form is not None:
        return form
    line = _line_for(action, payload)
    if line is not None:
        res = run(line)
        return {"ok": res["exit_code"] == 0, "message": res["output"], "output": res["output"], "error": "" if res["exit_code"] == 0 else res["output"]}
    return {"ok": False, "error": GRADED_REFUSAL + f" ({action} is a one-click training tool; use kubectl or the Manifest editor.)"}


@sim_store.locked
def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _ensure_session(session_id, scenario_slug)
    _refresh_hardware(session_id, entry)
    state = entry["state"]
    return k8s_labs.LABS.task_results(state, state.get("lab_slug") or scenario_slug)


@sim_store.locked
def validate_k8s_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks."
    for r in results:
        if r["id"] == task_id:
            return bool(r["done"]), "Done." if r["done"] else (r["detail"] or "Not done yet.")
    return False, f"Unknown task {task_id}"


sim_store.register("kubernetes", prefix="k8s_session", ttl=SESSION_TTL, resources=_resources, drop=drop_session)
