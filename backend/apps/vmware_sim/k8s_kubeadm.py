"""The kubeadm lifecycle over `ssh <node>`: upgrades (pkgs.k8s.io, apt, kubeadm, kubelet), `kubeadm init/join/reset/token`,
certificate renewal, the control plane's static pod manifests and etcd snapshot/restore.

Commands and order follow kubernetes.io: kubeadm upgrade, "change the package repository", create-cluster-kubeadm,
kubeadm join/reset/token/certs, "Operating etcd clusters" (etcdctl snapshot save, etcdutl snapshot restore). One minor
version at a time, control plane first, drain before a kubelet moves to a new minor. Outputs are this lab's own shorter
text apart from a few well known success and error lines. Nothing is a real process: the control plane is healthy when
its manifest files say so.
"""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import re
import shlex
import zlib
from typing import Any

import yaml

from . import k8s_model as M

# The patch release each minor repository offers: the releases the workspace can create.
RELEASES = {"1.36": "1.36.8", "1.37": "1.37.4", "1.38": "1.38.0"}
PACKAGES = ("kubeadm", "kubelet", "kubectl")
SOURCE_FILE = "/etc/apt/sources.list.d/kubernetes.list"
PROGRAMS = ("kubeadm", "apt", "apt-get", "apt-cache", "apt-mark", "sed", "cat", "systemctl", "kubelet", "ls", "mv", "cp",
            "etcdctl", "etcdutl", "crictl")
MANIFEST_DIR = "/etc/kubernetes/manifests"
PKI = "/etc/kubernetes/pki/etcd"
COMPONENTS = ("etcd", "kube-apiserver", "kube-controller-manager", "kube-scheduler")
ENDPOINT = "10.0.1.10:6443"
ETCD_DIR = "/var/lib/etcd"
TOKEN_TTL = 24 * 3600  # kubeadm's default bootstrap token lifetime
CNI_DAEMONSET = ("kube-flannel", "kube-flannel-ds")
MAX_SNAPSHOTS = 3


def enabled(state: dict) -> bool:
    return bool(state.get("workspace") or state.get("kubeadm"))


# --------------------------------------------------------------------------- control plane files

def manifest_text(component: str, version: str, data_dir: str = ETCD_DIR) -> str:
    flags = {
        "etcd": ["--data-dir=/var/lib/etcd", "--listen-client-urls=https://127.0.0.1:2379", f"--cert-file={PKI}/server.crt",
                 f"--key-file={PKI}/server.key", f"--trusted-ca-file={PKI}/ca.crt"],
        "kube-apiserver": ["--etcd-servers=https://127.0.0.1:2379", "--secure-port=6443", "--service-cluster-ip-range=10.96.0.0/12",
                           "--authorization-mode=Node,RBAC"],
        "kube-controller-manager": ["--kubeconfig=/etc/kubernetes/controller-manager.conf", "--leader-elect=true"],
        "kube-scheduler": ["--kubeconfig=/etc/kubernetes/scheduler.conf", "--leader-elect=true"],
    }[component]
    tag = "3.5.15-0" if component == "etcd" else version
    text = (f"apiVersion: v1\nkind: Pod\nmetadata:\n  name: {component}\n  namespace: kube-system\nspec:\n  hostNetwork: true\n"
            f"  containers:\n  - name: {component}\n    image: registry.k8s.io/{component}:{tag}\n    command:\n    - {component}\n"
            + "".join(f"    - {f}\n" for f in flags))
    if component == "etcd":
        text += (f"    volumeMounts:\n    - mountPath: /var/lib/etcd\n      name: etcd-data\n  volumes:\n"
                 f"  - name: etcd-data\n    hostPath:\n      path: {data_dir}\n      type: DirectoryOrCreate\n")
    return text


def control_plane(state: dict) -> dict | None:
    return next((n for n in M.listing(state, "Node") if is_control_plane(n)), None)


def files_of(state: dict, node: dict) -> dict:
    """The node's /etc/kubernetes (and the few other paths the lab has). Created for a control plane on first use."""
    host = node.setdefault("_host", {})
    if "fs" not in host:
        fs: dict[str, str] = {}
        if is_control_plane(node):
            version = state.get("cluster_version") or M.SERVER_VERSION
            for c in COMPONENTS:
                fs[f"{MANIFEST_DIR}/{c}.yaml"] = manifest_text(c, version)
            fs["/etc/kubernetes/admin.conf"] = "# cluster-admin kubeconfig (credentials are not modelled)\n"
            for f in ("ca.crt", "server.crt", "server.key"):
                fs[f"{PKI}/{f}"] = "(certificate data is not modelled)\n"
        host["fs"] = fs
    return host["fs"]


def component_problem(state: dict, component: str) -> str:
    """Why a control plane component is not running ('' when it is)."""
    broken = (state.get("etcd") or {}).get("broken")
    if component == "etcd" and broken:
        return f"no etcd data in {broken}: restore a snapshot there first, or point the manifest back"
    node = control_plane(state)
    if node is None or "fs" not in (node.get("_host") or {}):
        return ""  # never touched: the manifests are the ones kubeadm wrote
    text = node["_host"]["fs"].get(f"{MANIFEST_DIR}/{component}.yaml")
    if text is None:
        return f"there is no {component}.yaml in {MANIFEST_DIR}"
    try:
        pod = yaml.safe_load(text)
        ctr = pod["spec"]["containers"][0]
        command = [str(x) for x in ctr["command"]]
        image = str(ctr["image"])
    except Exception:
        return f"{component}.yaml is not a valid pod manifest"
    version = state.get("cluster_version") or M.SERVER_VERSION
    want = yaml.safe_load(manifest_text(component, version))["spec"]["containers"][0]
    if image.rsplit(":", 1)[0] != want["image"].rsplit(":", 1)[0] or (component == "kube-scheduler" and image != want["image"]):
        return f'Failed to pull image "{image}": not found'
    mounts = [str(m.get("mountPath")) for m in ctr.get("volumeMounts") or []]
    for flag in command[1:]:
        if component == "etcd" and flag.startswith("--data-dir=") and flag.split("=", 1)[1] in mounts:
            continue
        if flag not in want["command"][1:]:
            name = flag.split("=", 1)[0]
            known = [f.split("=", 1)[0] for f in want["command"][1:]]
            return f"unknown flag: {name}" if name not in known else f"invalid value for {name}: open {flag.split('=', 1)[-1]}: no such file or directory"
    if command[:1] != [component]:
        return f"exec: {command[:1]}: executable file not found in $PATH"
    return ""


def api_error(state: dict) -> str:
    """The text kubectl prints when the API server cannot answer ('' when it can)."""
    if state.get("cloud"):
        from . import k8s_managed
        return k8s_managed.api_error(state)
    refused = f"The connection to the server {ENDPOINT} was refused - did you specify the right host or port?"
    if state.get("uninitialized"):
        return refused
    if state.get("certs") in ("expired", "renewed"):
        return "Unable to connect to the server: tls: failed to verify certificate: x509: certificate has expired or is not yet valid"
    if component_problem(state, "kube-apiserver") or component_problem(state, "etcd"):
        return refused
    return ""


def hide_unreachable(state: dict, view: dict) -> None:
    """While the API server cannot answer, a console has nothing to list."""
    error = api_error(state)
    if error:
        for key, value in view.items():
            if isinstance(value, list) and key != "manifest_files":
                view[key] = []
        view["api_error"] = error


def network_problem(state: dict) -> str:
    """A cluster made by `kubeadm init` has no pod network until a network add-on is installed."""
    if state.get("cni_required") and M.get(state, "DaemonSet", *CNI_DAEMONSET) is None:
        return "container runtime network not ready: NetworkReady=false reason:NetworkPluginNotReady message:cni plugin not initialized"
    return ""


def _sync_etcd(state: dict) -> None:
    """When the etcd manifest points at another data directory, the cluster serves what that directory holds. What is on
    the machines themselves (`_host`) is not etcd data and stays."""
    node = control_plane(state)
    if node is None:
        return
    text = files_of(state, node).get(f"{MANIFEST_DIR}/etcd.yaml")
    if text is None:
        return
    try:
        path = next(v["hostPath"]["path"] for v in yaml.safe_load(text)["spec"]["volumes"] if v["name"] == "etcd-data")
    except Exception:
        return
    etcd = state.setdefault("etcd", {"dir": ETCD_DIR, "dirs": {}})
    path = str(path).rstrip("/")
    etcd.pop("broken", None)
    if path == etcd["dir"]:
        return
    if path not in etcd["dirs"]:
        etcd["broken"] = path
        return
    live = M.objs(state, "Node")
    etcd["dirs"][etcd["dir"]] = state["objs"]
    state["objs"] = etcd["dirs"].pop(path)
    etcd["dir"] = path
    nodes = M.objs(state, "Node")
    for key, current in live.items():
        if key not in nodes:
            nodes[key] = copy.deepcopy(current)  # its kubelet registers it again
        elif "_host" in current:
            nodes[key]["_host"] = current["_host"]


def _control_plane_changed(state: dict) -> None:
    from . import k8s_ctl
    _sync_etcd(state)
    if not api_error(state):
        k8s_ctl.reconcile(state)


def save_snapshot(state: dict, path: str) -> None:
    node = control_plane(state)
    host = node.setdefault("_host", {})
    fs = files_of(state, node)
    snaps = host.setdefault("snapshots", {})
    objs = copy.deepcopy(state["objs"])
    for item in objs.get("Node", {}).values():
        item.pop("_host", None)
    snaps[path] = {"objs": objs, "keys": sum(len(v) for v in objs.values()), "rev": int(state.get("seq") or 0),
                   "clock": int(state.get("clock", 0))}
    fs[path] = "(binary etcd snapshot)\n"
    while len(snaps) > MAX_SNAPSHOTS:
        oldest = next(iter(snaps))
        snaps.pop(oldest)
        fs.pop(oldest, None)


# --------------------------------------------------------------------------- machines outside the cluster

def add_machine(state: dict, name: str, idx: int, version: str | None = None, containerd: bool = True) -> None:
    """A server with containerd and the kubeadm packages that is not (yet) a cluster node."""
    version = (version or state.get("cluster_version") or M.SERVER_VERSION).lstrip("v")
    state.setdefault("machines", {})[name] = {
        "idx": idx,
        "units": {"kubelet": {"active": False, "state": "activating (auto-restart)"},
                  "containerd": {"active": containerd, **({} if containerd else {"state": "inactive (dead)"})}},
        "apt": {"repo": _minor(version), "index": _minor(version), "held": list(PACKAGES), "installed": {n: version for n in PACKAGES}},
    }


def machine_node(state: dict, name: str) -> dict | None:
    """A Node-shaped view of a machine so the ssh commands work on it; changes land in `state["machines"]`."""
    host = (state.get("machines") or {}).get(name)
    if host is None:
        return None
    return {"metadata": {"name": name, "labels": {}}, "spec": {}, "_host": host, "_machine": True,
            "status": {"nodeInfo": {"kubeletVersion": "v" + host["apt"]["installed"]["kubelet"]}}}


def _ca_hash(state: dict) -> str:
    return hashlib.sha256(f"ca:{state.get('seed', 'k8s')}".encode()).hexdigest()


def new_token(state: dict, ttl: int = TOKEN_TTL) -> str:
    tokens = state.setdefault("join_tokens", {})
    digest = hashlib.sha256(f"token:{state.get('seed', 'k8s')}:{M.next_seq(state)}".encode()).hexdigest()
    token = f"{digest[:6]}.{digest[6:22]}"
    tokens[token] = int(state.get("clock", 0)) + ttl
    return token


def join_command(state: dict, token: str) -> str:
    return f"kubeadm join {ENDPOINT} --token {token} --discovery-token-ca-cert-hash sha256:{_ca_hash(state)}"


def _flag(args: list[str], name: str) -> str:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return ""


def _join(ctx: Any, node: dict, apt: dict, args: list[str]) -> tuple[str, int]:
    from . import k8s_api, k8s_ctl, k8s_world
    state = ctx.state
    name = M.name_of(node)
    host = node["_host"]
    fail = "[preflight] Running pre-flight checks\nerror execution phase preflight: "
    if not node.get("_machine") and not host.get("reset"):
        return (fail + "[preflight] Some fatal errors occurred:\n\t[ERROR FileAvailable--etc-kubernetes-kubelet.conf]: /etc/kubernetes/kubelet.conf already exists\n"
                "\t[ERROR Port-10250]: Port 10250 is in use"), 1
    if not host.get("units", {}).get("containerd", {}).get("active", True):
        return fail + "[preflight] Some fatal errors occurred:\n\t[ERROR CRI]: container runtime is not running", 1
    endpoint = next((a for a in args if ":" in a and not a.startswith("-") and not a.startswith("sha256:")), "")
    token, ca = _flag(args, "--token"), _flag(args, "--discovery-token-ca-cert-hash")
    if not endpoint or not token or not (ca or "--discovery-token-unsafe-skip-ca-verification" in args):
        return "discovery: an API server endpoint, --token and --discovery-token-ca-cert-hash are required (see `kubeadm token create --print-join-command`)", 1
    if endpoint != ENDPOINT or api_error(state):
        return fail + f'couldn\'t validate the identity of the API Server: Get "https://{endpoint}/api/v1/namespaces/kube-public/configmaps/cluster-info": connection refused', 1
    if state.get("join_tokens", {}).get(token, 0) <= int(state.get("clock", 0)):
        return (fail + "couldn't validate the identity of the API Server: could not find a JWS signature in the cluster-info ConfigMap "
                f'for token ID "{token.split(".")[0]}"'), 1
    if ca and ca != f"sha256:{_ca_hash(state)}":
        return fail + "couldn't validate the identity of the API Server: cluster CA found in cluster-info ConfigMap is invalid: none of the public keys are pinned", 1
    current = state.get("cluster_version") or M.SERVER_VERSION
    mine = "v" + apt["installed"]["kubelet"]
    if _key(mine)[:2] > _key(current)[:2]:
        return fail + f"[preflight] Some fatal errors occurred:\n\t[ERROR KubeletVersion]: the kubelet version is higher than the control plane version ({mine} > {current})", 1
    machine = (state.get("machines") or {}).pop(name, host)
    idx = int(machine.get("idx") or len(M.objs(state, "Node")) + 1)
    old = M.get(state, "Node", "", name)
    if old is not None:
        del M.objs(state, "Node")[M.key("Node", "", name)]
    fresh = k8s_world.add_node(state, name, idx=idx)
    fresh["metadata"]["_t"] = int(state.get("clock", 0))
    fresh["metadata"]["creationTimestamp"] = k8s_api.iso(fresh["metadata"]["_t"])
    fresh["status"]["nodeInfo"]["kubeletVersion"] = mine
    fresh["_host"] = {"units": {"kubelet": {"active": True, "state": "active (running)"}, "containerd": {"active": True}}, "apt": apt}
    k8s_ctl.reconcile(state)
    ctx.note("kubeadm-join", "Node", "", name)
    return ("[preflight] Running pre-flight checks\n[kubelet-start] Starting the kubelet\n\n"
            "This node has joined the cluster:\n* Certificate signing request was sent to apiserver and a response was received.\n"
            "* The Kubelet was informed of the new secure connection details.\n\n"
            "Run 'kubectl get nodes' on the control-plane to see this node join the cluster."), 0


def _reset(ctx: Any, node: dict, apt: dict, args: list[str]) -> tuple[str, int]:
    state = ctx.state
    if not {"-f", "--force"} & set(args):
        return "[reset] Are you sure you want to proceed? [y/N] (this lab terminal cannot answer prompts: add -f)", 1
    if node.get("_machine"):
        return "[preflight] Running pre-flight checks\n[reset] Nothing to reset: this machine is not part of a cluster.", 0
    if is_control_plane(node):
        return "kubeadm reset on the only control plane node would destroy this lab cluster; it is not simulated here.", 1
    host = node["_host"]
    host["reset"] = True
    host.setdefault("units", {})["kubelet"] = {"active": False, "state": "inactive (dead)"}
    add_machine(state, M.name_of(node), int(str(node["spec"].get("podCIDR", "10.244.9.0/24")).split(".")[2]), apt["installed"]["kubelet"])
    state["machines"][M.name_of(node)]["apt"] = copy.deepcopy(apt)
    from . import k8s_ctl
    k8s_ctl.reconcile(state)
    ctx.note("kubeadm-reset", "Node", "", M.name_of(node))
    return ("[reset] Stopping the kubelet service\n[reset] Deleting files and directories\n\n"
            "The reset process does not clean CNI configuration or iptables rules. Remove the Node object with kubectl delete node."), 0


def _init(ctx: Any, node: dict, args: list[str]) -> tuple[str, int]:
    state = ctx.state
    fail = "[preflight] Running pre-flight checks\nerror execution phase preflight: [preflight] Some fatal errors occurred:\n\t"
    if not state.get("uninitialized") or not is_control_plane(node):
        if node.get("_machine") and state.get("uninitialized"):
            return f"this lab initialises the control plane on cp-1; join {M.name_of(node)} to it as a worker instead", 1
        return fail + f"[ERROR FileAvailable--etc-kubernetes-manifests-kube-apiserver.yaml]: {MANIFEST_DIR}/kube-apiserver.yaml already exists", 1
    if not node["_host"].get("units", {}).get("containerd", {}).get("active", True):
        return fail + "[ERROR CRI]: container runtime is not running", 1
    cidr = _flag(args, "--pod-network-cidr")
    if cidr != "10.244.0.0/16":
        return ("[preflight] this lab's network add-on (flannel) expects `--pod-network-cidr=10.244.0.0/16`, the value in its manifest; "
                "kubeadm init was not run"), 1
    state.pop("uninitialized", None)
    state["cni_required"] = True
    node["_host"].setdefault("units", {})["kubelet"] = {"active": True, "state": "active (running)"}
    files_of(state, node)
    token = new_token(state)
    from . import k8s_ctl
    k8s_ctl.reconcile(state)
    ctx.note("kubeadm-init", "Node", "", M.name_of(node))
    return ("[init] Using Kubernetes version: " + (state.get("cluster_version") or M.SERVER_VERSION) + "\n"
            "[preflight] Running pre-flight checks\n[certs] Generating certificates\n[control-plane] Writing static pod manifests\n\n"
            "Your Kubernetes control-plane has initialized successfully!\n\n"
            "(The lab's admin terminal already has this cluster's admin.conf.)\n"
            "You should now deploy a pod network to the cluster.\n\n"
            "Then you can join any number of worker nodes by running the following on each as root:\n\n" + join_command(state, token)), 0


def _token(state: dict, node: dict, args: list[str]) -> tuple[str, int]:
    if not is_control_plane(node) or api_error(state):
        return "failed to load admin kubeconfig: kubeadm token runs on a working control plane node", 1
    verb = args[0] if args else ""
    if verb == "create":
        raw = _flag(args, "--ttl") or "24h"
        found = re.fullmatch(r"(\d+)([hms])(0m)?(0s)?", raw)
        if not found:
            return f"invalid argument {raw!r} for --ttl", 1
        token = new_token(state, int(found.group(1)) * {"h": 3600, "m": 60, "s": 1}[found.group(2)] or 10 * 365 * 86400)
        return (join_command(state, token) if "--print-join-command" in args else token), 0
    if verb == "list":
        rows = ["TOKEN                     TTL         USAGES"]
        for token, expiry in sorted((state.get("join_tokens") or {}).items()):
            left = expiry - int(state.get("clock", 0))
            rows.append(f"{token}   {f'{left // 3600}h' if left > 0 else '<invalid>':<11} authentication,signing")
        return "\n".join(rows), 0
    if verb == "delete" and len(args) > 1:
        full = next((t for t in state.get("join_tokens", {}) if args[1] in (t, t.split(".")[0])), None)
        if full is None:
            return f'error: bootstrap token "{args[1]}" not found', 1
        del state["join_tokens"][full]
        return f'bootstrap token "{full.split(".")[0]}" deleted', 0
    return "kubeadm token: use create, list or delete", 1


def _certs(state: dict, node: dict, args: list[str]) -> tuple[str, int]:
    if not is_control_plane(node):
        return "kubeadm certs runs on a control plane node", 1
    expired = state.get("certs") == "expired"
    if args[:1] == ["check-expiration"]:
        rows = ["CERTIFICATE                EXPIRES                  RESIDUAL TIME"]
        for c in ("admin.conf", "apiserver", "apiserver-etcd-client", "apiserver-kubelet-client", "controller-manager.conf", "etcd-server", "scheduler.conf"):
            rows.append(f"{c:<26} {'(past)':<24} <invalid>" if expired else f"{c:<26} {'(in one year)':<24} 364d")
        return "\n".join(rows), 0
    if args[:2] == ["renew", "all"]:
        if expired:
            state["certs"] = "renewed"
        return ("certificate renewed for admin.conf, apiserver, controller-manager.conf, scheduler.conf and the etcd certificates\n\n"
                "Done renewing certificates. You must restart the kube-apiserver, kube-controller-manager, kube-scheduler and etcd, "
                "so that they can use the new certificates."), 0
    return "kubeadm certs: use check-expiration or renew all", 1


# --------------------------------------------------------------------------- files, etcdctl, etcdutl, crictl

def _path(p: str) -> str:
    return "/" + "/".join(x for x in p.split("/") if x) if p.startswith("/") else p


def _files(ctx: Any, node: dict, prog: str, args: list[str]) -> tuple[str, int]:
    state = ctx.state
    fs = files_of(state, node)
    words = [_path(a) for a in args if not a.startswith("-")]
    if prog == "ls":
        out, rc = [], 0
        for target in words or ["/etc/kubernetes"]:
            names = sorted({p[len(target) + 1:].split("/")[0] for p in fs if p.startswith(target.rstrip("/") + "/")})
            if target in fs:
                out.append(target)
            elif names:
                out.append("\n".join(names))
            elif target == MANIFEST_DIR and is_control_plane(node):
                pass
            else:
                out.append(f"ls: cannot access '{target}': No such file or directory")
                rc = 2
        return "\n".join(out), rc
    if prog == "cat":
        out, rc = [], 0
        for target in words:
            if target in fs:
                out.append(fs[target].rstrip("\n"))
            else:
                out.append(f"cat: {target}: No such file or directory")
                rc = 1
        return "\n".join(out), rc
    if prog in ("mv", "cp"):
        if len(words) != 2:
            return f"{prog}: this lab supports `{prog} SOURCE DEST`", 1
        src, dst = words
        if src not in fs:
            return f"{prog}: cannot stat '{src}': No such file or directory", 1
        if dst in ("/tmp", MANIFEST_DIR, "/etc/kubernetes") or any(p.startswith(dst + "/") for p in fs):
            dst = f"{dst}/{src.rsplit('/', 1)[1]}"
        if not dst.startswith(("/tmp/", "/etc/kubernetes/", "/var/backups/")):
            return f"{prog}: in this lab copy or move files only under /etc/kubernetes, /var/backups or /tmp", 1
        fs[dst] = fs[src]
        if prog == "mv":
            del fs[src]
            if src == f"{MANIFEST_DIR}/kube-apiserver.yaml" and state.get("certs") == "renewed":
                state["certs_restarting"] = True
        if dst == f"{MANIFEST_DIR}/kube-apiserver.yaml" and state.pop("certs_restarting", None):
            state.pop("certs", None)
        _control_plane_changed(state)
        return "", 0
    # sed -i 's|old|new|' FILE (literal text, any delimiter)
    script = next((a for a in args if len(a) > 3 and a[0] == "s" and not a[1].isalnum()), "")
    target = _path(args[-1]) if args else ""
    parts = script.split(script[1]) if script else []
    if "-i" not in args or len(parts) != 4 or target not in fs:
        return "sed: in this lab use `sed -i 's|old|new|' FILE` on a file that exists (the text is matched literally)", 1
    old, new = (x.replace("\\/", "/").replace("\\.", ".") for x in parts[1:3])
    old, anchored = (old[:-1], True) if old.endswith("$") else (old, False)
    if not old:
        return "sed: empty search text", 1
    if anchored:
        fs[target] = "".join((line[:-len(old)] + new if line.endswith(old) else line) + "\n" for line in fs[target].splitlines())
    elif parts[3] == "g":
        fs[target] = fs[target].replace(old, new)
    else:
        fs[target] = "".join(line.replace(old, new, 1) + "\n" for line in fs[target].splitlines())
    _control_plane_changed(state)
    return "", 0


def _etcd(ctx: Any, node: dict, prog: str, args: list[str]) -> tuple[str, int]:
    state = ctx.state
    if not is_control_plane(node):
        return f"bash: {prog}: command not found", 127
    fs = files_of(state, node)
    snaps = node["_host"].setdefault("snapshots", {})
    words: list[str] = []
    skip = False
    for i, a in enumerate(args):
        if skip:
            skip = False
        elif a.startswith("-"):
            skip = "=" not in a and a in ("--endpoints", "--cacert", "--cert", "--key", "--data-dir", "-w", "--write-out")
        else:
            words.append(a)
    if words[:1] != ["snapshot"] or len(words) < 3:
        return f"{prog}: in this lab use `etcdctl ... snapshot save FILE`, `etcdutl snapshot status FILE` or `etcdutl snapshot restore FILE --data-dir DIR`", 1
    verb, path = words[1], _path(words[2])
    if verb == "save":
        if prog != "etcdctl":
            return "Error: unknown command \"save\" for \"etcdutl snapshot\"", 1
        for flag, want in (("--cacert", f"{PKI}/ca.crt"), ("--cert", f"{PKI}/server.crt"), ("--key", f"{PKI}/server.key")):
            if _flag(args, flag) != want:
                return f"Error: context deadline exceeded (etcd requires client TLS: pass {flag}={want})", 1
        if component_problem(state, "etcd"):
            return "Error: context deadline exceeded (etcd is not running)", 1
        if not path.startswith(("/var/backups/", "/tmp/", "/var/lib/")):
            return "Error: in this lab save snapshots under /var/backups, /var/lib or /tmp", 1
        save_snapshot(state, path)
        ctx.note("etcd-snapshot", "Node", "", M.name_of(node))
        return f"Snapshot saved at {path}", 0
    snap = snaps.get(path)
    if snap is None or path not in fs:
        return f"Error: open {path}: no such file or directory", 1
    if verb == "status":
        ctx.note("etcd-status", "Node", "", M.name_of(node))
        rev, keys = snap["rev"], snap["keys"]
        digest = f"{zlib.crc32(f'{path} {rev} {keys}'.encode()):08x}"
        size = f"{max(20, keys * 4)} kB"
        form = _flag(args, "-w") or _flag(args, "--write-out") or "simple"
        if form == "simple":
            return f"{digest}, {rev}, {keys}, {size}", 0
        if form != "table":
            return f"Error: unsupported output format {form!r} (use simple or table)", 1
        cells = (digest, str(rev), str(keys), size)
        heads = ("HASH", "REVISION", "TOTAL KEYS", "TOTAL SIZE")
        widths = [max(len(h), len(c)) + 2 for h, c in zip(heads, cells)]
        rule = "+" + "+".join("-" * w for w in widths) + "+"
        head = "|" + "|".join(h.center(w) for h, w in zip(heads, widths)) + "|"
        row = "|" + "|".join(f" {c:>{w - 2}} " for c, w in zip(cells, widths)) + "|"
        return "\n".join((rule, head, rule, row, rule)), 0
    if verb == "restore":
        if prog != "etcdutl":
            return "Error: `etcdctl snapshot restore` was removed in etcd 3.6; use `etcdutl snapshot restore`", 1
        data = _path(_flag(args, "--data-dir")).rstrip("/")
        etcd = state.setdefault("etcd", {"dir": ETCD_DIR, "dirs": {}})
        if not data.startswith("/var/lib/"):
            return "Error: in this lab restore with --data-dir under /var/lib", 1
        if data == etcd["dir"] or data in etcd["dirs"]:
            return f'Error: data-dir "{data}" not empty or could not be read', 1
        if len(etcd["dirs"]) >= 2:
            return "Error: no space left on device (this lab keeps at most two other data directories)", 1
        etcd["dirs"][data] = copy.deepcopy(snap["objs"])
        ctx.note("etcd-restore", "Node", "", M.name_of(node))
        return (f"restoring snapshot\tpath={path} data-dir={data}\nrestored snapshot\n\n"
                f"etcd still serves {etcd['dir']} until its manifest points at the new directory."), 0
    return f"Error: unknown command {verb!r}", 1


def _crictl(ctx: Any, node: dict, args: list[str]) -> tuple[str, int] | None:
    state = ctx.state
    if not is_control_plane(node) or not args or args[0] not in ("ps", "logs"):
        return None
    if args[0] == "ps":
        rows = ["CONTAINER       IMAGE                      STATE      NAME"]
        for c in COMPONENTS:
            bad = component_problem(state, c)
            if bad and "-a" not in args:
                continue
            digest = hashlib.sha256(c.encode()).hexdigest()[:13]
            rows.append(f"{digest}   registry.k8s.io/{c:<12}  {'Exited ' if bad else 'Running'}    {c}")
        return "\n".join(rows), 0
    wanted = args[-1]
    name = next((c for c in COMPONENTS if wanted in (c, hashlib.sha256(c.encode()).hexdigest()[:13])), None)
    if name is None:
        return f'FATA[0000] failed to resolve container "{wanted}"', 1
    ctx.note("crictl-logs", "Node", "", name)
    bad = component_problem(state, name)
    if bad:
        return f"Error: {bad}", 0
    return f"{name} is running and serving", 0



def _minor(version: str) -> str:
    return ".".join(version.lstrip("v").split(".")[:2])


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def packages(node: dict) -> dict:
    host = node.setdefault("_host", {})
    if "apt" not in host:
        version = node["status"]["nodeInfo"]["kubeletVersion"].lstrip("v")
        host["apt"] = {"repo": _minor(version), "index": _minor(version), "held": list(PACKAGES),
                       "installed": {name: version for name in PACKAGES}}
    return host["apt"]


def source_line(minor: str) -> str:
    return f"deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v{minor}/deb/ /"


def is_control_plane(node: dict) -> bool:
    return "node-role.kubernetes.io/control-plane" in M.labels_of(node)


# --------------------------------------------------------------------------- apt

def _apt(apt: dict, prog: str, args: list[str]) -> tuple[str, int]:
    words = [a for a in args if not a.startswith("-")]
    verb, names = (words[0], words[1:]) if words else ("", [])
    if prog == "apt-mark":
        if verb == "showhold":
            return "\n".join(sorted(apt["held"])), 0
        if verb in ("hold", "unhold") and names and all(n in PACKAGES for n in names):
            for n in names:
                if verb == "hold" and n not in apt["held"]:
                    apt["held"].append(n)
                if verb == "unhold" and n in apt["held"]:
                    apt["held"].remove(n)
            return "\n".join(f"{n} set on hold." if verb == "hold" else f"Canceled hold on {n}." for n in names), 0
        return "apt-mark: use hold, unhold or showhold with kubeadm, kubelet or kubectl", 100
    if prog == "apt-cache":
        if verb == "madison" and names and names[0] in PACKAGES:
            minor = apt["index"]
            return (f"   {names[0]} | {RELEASES[minor]}-1.1 | https://pkgs.k8s.io/core:/stable:/v{minor}/deb  Packages"), 0
        return "apt-cache: only `apt-cache madison kubeadm|kubelet|kubectl` is available here", 100
    if verb == "update":
        apt["index"] = apt["repo"]
        return (f"Get:1 https://pkgs.k8s.io/core:/stable:/v{apt['repo']}/deb  InRelease\nReading package lists... Done"), 0
    if verb != "install" or not names:
        return f"{prog}: only `update` and `install` of kubeadm, kubelet and kubectl are available here", 100
    wanted: list[tuple[str, str]] = []
    offered = RELEASES[apt["index"]]
    for item in names:
        name, _, pattern = item.partition("=")
        if name not in PACKAGES:
            return f"E: Unable to locate package {name}", 100
        if pattern and not fnmatch.fnmatchcase(f"{offered}-1.1", pattern):
            return f"E: Version '{pattern}' for '{name}' was not found", 100
        wanted.append((name, offered))
    changed = [(n, v) for n, v in wanted if apt["installed"][n] != v]
    if any(n in apt["held"] for n, _ in changed) and "--allow-change-held-packages" not in args:
        return "E: Held packages were changed and -y was used without --allow-change-held-packages.", 100
    if changed and not {"-y", "--yes"} & set(args):
        return "Do you want to continue? [Y/n] Abort. (this lab terminal cannot answer prompts: add -y)", 1
    if not changed:
        return "\n".join(f"{n} is already the newest version ({v}-1.1)." for n, v in wanted), 0
    for name, version in changed:
        apt["installed"][name] = version
    return "\n".join(f"Setting up {n} ({v}-1.1) ..." for n, v in changed), 0


# --------------------------------------------------------------------------- kubeadm

def _upgrade_control_plane(state: dict, version: str) -> None:
    from . import k8s_world
    state["cluster_version"] = version
    image = f"registry.k8s.io/kube-proxy:{version}"
    k8s_world.add_image(state, image, k8s_world.base_registry()["registry.k8s.io"]["repos"]["kube-proxy"]["def"])
    proxy = M.get(state, "DaemonSet", "kube-system", "kube-proxy")
    if proxy:
        proxy["spec"]["template"]["spec"]["containers"][0]["image"] = image
    node = control_plane(state)
    fs = (node or {}).get("_host", {}).get("fs")
    if fs:  # kubeadm rewrites the static pod manifests for the new version
        for c in COMPONENTS[1:]:
            fs[f"{MANIFEST_DIR}/{c}.yaml"] = manifest_text(c, version)


def _kubeadm(ctx: Any, node: dict, apt: dict, args: list[str]) -> tuple[str, int]:
    state = ctx.state
    own = "v" + apt["installed"]["kubeadm"]
    current = state.get("cluster_version") or M.SERVER_VERSION
    if args[:1] == ["version"]:
        short = "-o" in args and "short" in args
        return (own if short else f'kubeadm version: &version.Info{{GitVersion:"{own}"}}'), 0
    if args[:1] == ["join"]:
        return _join(ctx, node, apt, args[1:])
    if args[:1] == ["reset"]:
        return _reset(ctx, node, apt, args[1:])
    if args[:1] == ["init"]:
        return _init(ctx, node, args[1:])
    if args[:1] == ["token"]:
        return _token(state, node, args[1:])
    if args[:1] == ["certs"]:
        return _certs(state, node, args[1:])
    if args[:1] != ["upgrade"] or len(args) < 2:
        return "kubeadm: this lab supports `kubeadm init|join|reset|token|certs|version` and `kubeadm upgrade plan|apply|node`", 1
    if node.get("_machine") or (args[1] in ("apply", "plan") and api_error(state)):
        return "error: could not read the cluster configuration: this node is not part of a working cluster", 1
    action, rest = args[1], args[2:]
    if action == "node":
        return "[upgrade] The configuration for this node was successfully updated!\n[upgrade] Now you should go ahead and upgrade the kubelet package using your package manager.", 0
    if action not in ("plan", "apply"):
        return f"kubeadm upgrade: unknown command {action}", 1
    if not is_control_plane(node):
        return f"error: `kubeadm upgrade {action}` runs on a control plane node; on a worker use `kubeadm upgrade node`", 1
    if action == "plan":
        lines = [f"[upgrade/versions] Cluster version: {current}", f"[upgrade/versions] kubeadm version: {own}"]
        if _key(own) <= _key(current):
            return "\n".join(lines + ["No newer version can be applied with this kubeadm. Upgrade the kubeadm package first."]), 0
        return "\n".join(lines + ["", "You can now apply the upgrade by executing the following command:", "",
                                  f"\tkubeadm upgrade apply {own}", "",
                                  "Components that must be upgraded manually after you have upgraded the control plane: kubelet on every node."]), 0
    target = next((a for a in rest if a.startswith("v")), "")
    if not target:
        return "error: missing one or more required arguments. Required arguments: [version]", 1
    if target.lstrip("v") not in RELEASES.values():
        return f"error: {target} is not a release this lab offers ({', '.join('v' + v for v in RELEASES.values())})", 1
    if _key(target) > _key(own):
        return f'error: the --version argument is invalid: version "{target}" is higher than the kubeadm version "{own}". Upgrade kubeadm first.', 1
    if _key(target)[1] > _key(current)[1] + 1:
        return f'error: cannot upgrade from {current} to {target}: skipping MINOR versions is unsupported', 1
    if _key(target) < _key(current):
        return f"error: {target} is older than the cluster version {current}", 1
    if not {"-y", "--yes"} & set(rest):
        return "[upgrade/confirm] Are you sure you want to proceed? [y/N] (this lab terminal cannot answer prompts: add -y)", 1
    _upgrade_control_plane(state, target)
    ctx.note("kubeadm-upgrade", "Node", "", M.name_of(node))
    return (f'[upgrade/successful] SUCCESS! Your cluster was upgraded to "{target}". Enjoy!\n\n'
            "[upgrade/kubelet] Now that your control plane is upgraded, please proceed with upgrading your kubelets if you haven't already done so."), 0


# --------------------------------------------------------------------------- ssh

def _one(ctx: Any, node: dict, cmd: list[str]) -> tuple[str, int] | None:
    """One command on the node, or None when the ordinary node shell should handle it."""
    if cmd and cmd[0] == "sudo":
        cmd = cmd[1:]
    while cmd and cmd[0].startswith("ETCDCTL_API="):
        cmd = cmd[1:]
    if not cmd or cmd[0] not in PROGRAMS:
        return None
    prog, args = cmd[0], cmd[1:]
    if prog in ("ls", "mv", "cp", "sed", "cat"):
        paths = [a for a in args if a.startswith("/")]
        if prog == "sed" and SOURCE_FILE in args:
            pass
        elif prog == "cat" and args == [SOURCE_FILE]:
            pass
        elif prog == "ls" and not any(a.startswith(("/etc/kubernetes", "/var/backups", "/tmp", "/var/lib/etcd")) for a in paths):
            return None
        else:
            return _files(ctx, node, prog, args)
    if prog in ("etcdctl", "etcdutl"):
        return _etcd(ctx, node, prog, args)
    if prog == "crictl":
        return _crictl(ctx, node, args)
    apt = packages(node)
    if prog == "systemctl":
        if args[:1] == ["daemon-reload"]:
            return "", 0
        blocked = ((node.get("_host") or {}).get("blockers") or {}).get("kubelet")
        if args[:1] == ["restart"] and [a.replace(".service", "") for a in args[1:]] == ["kubelet"] and not blocked:
            node["status"]["nodeInfo"]["kubeletVersion"] = "v" + apt["installed"]["kubelet"]
            node["_host"].setdefault("units", {}).setdefault("kubelet", {}).update(active=True, state="active (running)")
        return None
    if prog == "cat":
        return (source_line(apt["repo"]), 0) if args == [SOURCE_FILE] else None
    if prog == "sed":
        swap = re.fullmatch(r"s(.)v?(1\.\d+)\1v?(1\.\d+)\1g?", next((a for a in args if a.startswith("s")), ""))
        if "-i" not in args or SOURCE_FILE not in args or not swap:
            return f"sed: in this lab use `sed -i 's/v1.36/v1.37/' {SOURCE_FILE}`", 1
        if swap.group(2) == apt["repo"]:
            if swap.group(3) not in RELEASES:
                return f"sed: this lab has no package repository for v{swap.group(3)}", 1
            apt["repo"] = swap.group(3)
        return "", 0
    if prog == "kubelet":
        return (f"Kubernetes v{apt['installed']['kubelet']}", 0) if args == ["--version"] else ("kubelet: only --version is available here", 1)
    if prog == "kubeadm":
        return _kubeadm(ctx, node, apt, args)
    return _apt(apt, prog, args)


def node_command(ctx: Any, node: dict, cmd: list[str]) -> tuple[str, int] | None:
    """`ssh NODE ...` for kubeadm lifecycle commands; also a quoted `'a && b'` chain. None when this module has nothing to do."""
    if not enabled(ctx.state):
        return None
    if len(cmd) != 1 or " " not in cmd[0]:
        return _one(ctx, node, cmd)
    lex = shlex.shlex(cmd[0], posix=True, punctuation_chars=";&|")
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return "bash: syntax error: unterminated quoted string", 2
    parts: list[list[str]] = [[]]
    for token in tokens:
        if token in ("&&", ";"):
            parts.append([])
        else:
            parts[-1].append(token)
    outputs = []
    for part in filter(None, parts):
        result = _one(ctx, node, part)
        if result is None:
            if part[-1:] == ["daemon-reload"] or part[-2:] == ["restart", "kubelet"]:
                result = ("", 0)
            else:
                result = (f"bash: {part[0]}: not available in a chained command in this lab; run it on its own", 127)
        text, rc = result
        if text:
            outputs.append(text)
        if rc:
            return "\n".join(outputs), rc
    return "\n".join(outputs), 0
