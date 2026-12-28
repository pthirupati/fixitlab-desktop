"""kubeadm lifecycle labs: init, join, patch and minor upgrades, etcd backup and restore, control plane recovery and
certificate renewal. All of them work on the node files and commands of `k8s_kubeadm`."""

from __future__ import annotations

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_kubeadm as K
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, register, unchanged

KUBEADM_LIMIT = ("kubeadm, etcdctl, etcdutl and crictl run over `ssh <node>` against a model: certificates, etcd data and static pods are "
                 "not real processes, there is one control plane node, and the admin terminal's kubeconfig is managed for you.")
ETCDCTL = ("sudo ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt "
           "--cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key")
NIGHTLY = "/var/backups/etcd/nightly.db"
FLANNEL = "ghcr.io/flannel-io/flannel:v0.25.5"


def _web(ns: str = "shop", name: str = "web", replicas: int = 2, extra: str = "") -> str:
    return f"""apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}, namespace: {ns}, labels: {{app: {name}}}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: {name}}}}}
  template:
    metadata: {{labels: {{app: {name}}}}}
    spec:
{extra}      containers:
      - name: {name}
        image: docker.io/library/nginx:1.25
        ports: [{{containerPort: 80}}]
        resources: {{requests: {{cpu: 100m, memory: 64Mi}}}}
---
apiVersion: v1
kind: Service
metadata: {{name: {name}, namespace: {ns}}}
spec:
  selector: {{app: {name}}}
  ports: [{{name: http, port: 80, targetPort: 80}}]
"""


def _remove_node(state: dict, name: str) -> None:
    M.objs(state, "Node").pop(M.key("Node", "", name), None)
    for key, pod in list(M.objs(state, "Pod").items()):
        if pod["spec"].get("nodeName") == name:
            del M.objs(state, "Pod")[key]


def _ready(state: dict, name: str) -> tuple[bool, str]:
    node = obj(state, "Node", "", name)
    if node is None:
        return False, f"{name} is not a node of the cluster"
    return ok(A.node_ready(node), f"{name} is NotReady (kubectl describe node {name})")


def _all_healthy(state: dict, *checks: tuple[str, str, int]) -> tuple[bool, str]:
    error = K.api_error(state)
    if error:
        return False, error
    for ns, name, replicas in checks:
        good, why = dep_healthy(state, ns, name, replicas)
        if not good:
            return False, why
    return True, ""


def _schedulable(state: dict) -> tuple[bool, str]:
    for node in M.listing(state, "Node"):
        if node["spec"].get("unschedulable"):
            return False, f"{M.name_of(node)} is still cordoned (kubectl uncordon {M.name_of(node)})"
    return True, ""


# =========================================================================== join a replacement worker

def _setup_join(state: dict) -> None:
    state["kubeadm"] = True
    _remove_node(state, "worker-3")
    K.add_machine(state, "worker-3", 3, containerd=False)
    expired = K.new_token(state, -3600)
    state["files"]["/home/lab/runbook.md"] = (
        "Adding a worker (copied from last quarter's ticket)\n\n"
        f"    ssh worker-3 sudo {K.join_command(state, expired)}\n\n"
        "Bootstrap tokens live for 24 hours. Make a new one on cp-1 with kubeadm token.\n")
    W.ensure_namespace(state, "shop")
    spread = ("      affinity:\n        podAntiAffinity:\n          requiredDuringSchedulingIgnoredDuringExecution:\n"
              "          - {topologyKey: kubernetes.io/hostname, labelSelector: {matchLabels: {app: web}}}\n")
    W.apply_yaml(state, _web(replicas=3, extra=spread))


def _j_runtime(state):
    node = obj(state, "Node", "", "worker-3") or K.machine_node(state, "worker-3")
    return ok(node and C.host_unit(node, "containerd").get("active", True), "containerd is not running on worker-3 (ssh worker-3 sudo systemctl status containerd)")


def _j_joined(state):
    return ok(obj(state, "Node", "", "worker-3") is not None, "worker-3 has not joined the cluster (kubectl get nodes)")


def _j_serving(state):
    good, why = _ready(state, "worker-3")
    return _all_healthy(state, ("shop", "web", 3)) if good else (good, why)


register(
    "k8s-kubeadm-join-worker",
    title="Join a Replacement Worker with kubeadm",
    ticket="worker-3 was rebuilt and is not part of the cluster, so one replica of web in shop stays Pending (its pods must run on different "
           "nodes). Join worker-3 again. The command in runbook.md no longer works; find out why and get a valid one. Do not relax the "
           "anti-affinity rule or reduce replicas.",
    setup=_setup_join,
    tasks=[
        ("runtime", "containerd is running on worker-3",
         "kubeadm's preflight checks need the container runtime: ssh worker-3 sudo systemctl status containerd, then start it.", _j_runtime),
        ("join", "worker-3 is a node of the cluster",
         "ssh cp-1 sudo kubeadm token create --print-join-command prints a fresh command; run it on worker-3 with sudo.", _j_joined),
        ("serving", "worker-3 is Ready and all 3 web replicas are running",
         "kubectl get nodes and kubectl get pods -n shop -o wide.", _j_serving),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", "shop", "web", "the web Deployment"), _schedulable],
    limitations=[KUBEADM_LIMIT],
)


# =========================================================================== kubeadm init

FLANNEL_YAML = f"""apiVersion: v1
kind: Namespace
metadata: {{name: kube-flannel}}
---
apiVersion: apps/v1
kind: DaemonSet
metadata: {{name: kube-flannel-ds, namespace: kube-flannel, labels: {{app: flannel}}}}
spec:
  selector: {{matchLabels: {{app: flannel}}}}
  template:
    metadata: {{labels: {{app: flannel}}}}
    spec:
      hostNetwork: true
      tolerations: [{{operator: Exists}}]
      containers:
      - name: kube-flannel
        image: {FLANNEL}
"""


def _setup_init(state: dict) -> None:
    state["kubeadm"] = True
    state["uninitialized"] = True
    for index in (1, 2, 3):
        _remove_node(state, f"worker-{index}")
    for index in (1, 2):
        K.add_machine(state, f"worker-{index}", index)
    # kubeadm installs CoreDNS and kube-proxy only: no ingress controller, and no pods until the cluster exists.
    for kind in ("Deployment", "Service", "ServiceAccount"):
        for key, item in list(M.objs(state, kind).items()):
            if M.ns_of(item) == "ingress-nginx":
                del M.objs(state, kind)[key]
    M.objs(state, "Namespace").pop(M.key("Namespace", "", "ingress-nginx"), None)
    M.objs(state, "Pod").clear()
    M.objs(state, "ReplicaSet").clear()
    W.add_image(state, FLANNEL)
    state["files"]["/home/lab/cni/kube-flannel.yaml"] = FLANNEL_YAML
    state["files"]["/home/lab/web.yaml"] = _web(ns="default")


def _i_init(state):
    return ok(not state.get("uninitialized"), "the control plane has not been initialised (kubectl cannot reach an API server)")


def _i_network(state):
    if not _i_init(state)[0]:
        return False, "initialise the control plane first"
    return _ready(state, "cp-1")


def _i_workers(state):
    for name in ("worker-1", "worker-2"):
        good, why = _ready(state, name)
        if not good:
            return False, why
    return True, ""


def _i_app(state):
    good, why = _i_workers(state)
    return _all_healthy(state, ("default", "web", 2)) if good else (good, why)


register(
    "k8s-kubeadm-init-cluster",
    title="Bootstrap a Cluster with kubeadm init",
    ticket="cp-1, worker-1 and worker-2 have containerd and the kubeadm packages but there is no cluster. Initialise the control plane on "
           "cp-1 with pod network 10.244.0.0/16, install the flannel add-on from cni/kube-flannel.yaml, join both workers and deploy web.yaml.",
    setup=_setup_init,
    tasks=[
        ("init", "The control plane on cp-1 is initialised",
         "ssh cp-1 sudo kubeadm init --pod-network-cidr=10.244.0.0/16", _i_init),
        ("network", "cp-1 is Ready: a pod network is installed",
         "kubectl get nodes shows NotReady until a network add-on runs: kubectl apply -f cni/kube-flannel.yaml.", _i_network),
        ("workers", "worker-1 and worker-2 are joined and Ready",
         "Run the join command kubeadm init printed (or kubeadm token create --print-join-command) on each worker.", _i_workers),
        ("app", "web from web.yaml runs both replicas", "kubectl apply -f web.yaml", _i_app),
    ],
    limitations=[KUBEADM_LIMIT, "kubeadm init on this lab takes only the pod network used by the supplied flannel manifest."],
)


# =========================================================================== etcd restore / backup

def _setup_payments(state: dict) -> None:
    state["kubeadm"] = True
    W.ensure_namespace(state, "payments")
    W.apply_yaml(state, _web(ns="payments", name="api"))
    W.apply_yaml(state, "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: api-config, namespace: payments}\ndata: {currency: EUR, retries: \"3\"}\n")
    C.reconcile(state)


def _setup_restore(state: dict) -> None:
    _setup_payments(state)
    K.save_snapshot(state, NIGHTLY)
    for kind, items in state["objs"].items():
        for key, item in list(items.items()):
            if M.ns_of(item) == "payments" or (kind == "Namespace" and M.name_of(item) == "payments"):
                del items[key]
    state["files"]["/home/lab/backups.md"] = (
        f"Nightly etcd snapshot on cp-1: {NIGHTLY}\n"
        "etcd data directory: /var/lib/etcd (see /etc/kubernetes/manifests/etcd.yaml)\n")


def _restored(state: dict) -> bool:
    return (state.get("etcd") or {}).get("dir", K.ETCD_DIR) != K.ETCD_DIR and obj(state, "Namespace", "", "payments") is not None


register(
    "k8s-etcd-restore-namespace",
    title="Restore a Deleted Namespace from an etcd Snapshot",
    ticket="A cleanup script deleted the payments namespace with everything in it. Last night's etcd snapshot is on cp-1 (see backups.md). "
           "Restore the cluster from it into a new data directory. Recreating the objects by hand is not accepted, and the old data "
           "directory and the snapshot must stay on disk.",
    setup=_setup_restore,
    tasks=[
        ("verify", "Check the snapshot before using it",
         f"ssh cp-1 sudo etcdutl snapshot status {NIGHTLY}", lambda s: ok(audit_has(s, ("etcd-status",)), "run etcdutl snapshot status on the snapshot")),
        ("restore", "The control plane serves data restored from the snapshot",
         "etcdutl snapshot restore <file> --data-dir /var/lib/etcd-restored, then change the etcd-data hostPath in "
         "/etc/kubernetes/manifests/etcd.yaml to that directory (sed -i).",
         lambda s: ok(_restored(s), "etcd still serves the old data directory, or payments is not in the restored data")),
        ("healthy", "payments/api runs 2 replicas again",
         "kubectl get all -n payments",
         lambda s: _all_healthy(s, ("payments", "api", 2)) if _restored(s) else (False, "payments has not been restored from the snapshot")),
    ],
    constraints=[lambda s: ok(NIGHTLY in ((K.control_plane(s) or {}).get("_host", {}).get("snapshots") or {}), "the nightly snapshot is gone")],
    limitations=[KUBEADM_LIMIT, "A snapshot holds the cluster's API objects; restoring switches to them as soon as the etcd manifest changes."],
)


def _setup_backup(state: dict) -> None:
    _setup_payments(state)
    W.ensure_namespace(state, "legacy")
    W.apply_yaml(state, _web(ns="legacy", name="reports", replicas=1))


def _pre_change(state: dict) -> bool:
    node = K.control_plane(state)
    snaps = (node or {}).get("_host", {}).get("snapshots") or {}
    snap = snaps.get("/var/backups/etcd/pre-cleanup.db")
    return bool(snap) and M.key("Namespace", "", "legacy") in snap["objs"].get("Namespace", {})


register(
    "k8s-etcd-backup-before-change",
    title="Back Up etcd Before Removing a Namespace",
    ticket="The legacy namespace is being retired. Change policy: take an etcd snapshot to /var/backups/etcd/pre-cleanup.db on cp-1 first, "
           "check it, then delete the namespace. payments must not be touched.",
    setup=_setup_backup,
    tasks=[
        ("snapshot", "A snapshot taken before the change holds the legacy namespace",
         f"ssh cp-1 {ETCDCTL} snapshot save /var/backups/etcd/pre-cleanup.db (the certificates are under /etc/kubernetes/pki/etcd).",
         lambda s: ok(_pre_change(s), "there is no snapshot at /var/backups/etcd/pre-cleanup.db that still contains the legacy namespace")),
        ("verify", "Check the snapshot",
         "ssh cp-1 sudo etcdutl snapshot status /var/backups/etcd/pre-cleanup.db",
         lambda s: ok(_pre_change(s) and audit_has(s, ("etcd-status",)), "take the snapshot, then run etcdutl snapshot status on it")),
        ("remove", "The legacy namespace is deleted, after the backup", "kubectl delete namespace legacy",
         lambda s: ok(_pre_change(s) and obj(s, "Namespace", "", "legacy") is None, "legacy still exists, or it was removed without a backup")),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", "payments", "api", "payments/api")],
    limitations=[KUBEADM_LIMIT],
)


# =========================================================================== control plane recovery

SCHEDULER = f"{K.MANIFEST_DIR}/kube-scheduler.yaml"


def _setup_scheduler(state: dict) -> None:
    state["kubeadm"] = True
    fs = K.files_of(state, K.control_plane(state))
    fs[SCHEDULER] = fs[SCHEDULER].replace("/etc/kubernetes/scheduler.conf", "/etc/kubernetes/schedular.conf")
    W.ensure_namespace(state, "shop")
    W.apply_yaml(state, _web(replicas=3))


def _scheduler_ok(state):
    return ok(not K.component_problem(state, "kube-scheduler"), "kube-scheduler is still not running: " + K.component_problem(state, "kube-scheduler"))


register(
    "k8s-control-plane-scheduler-down",
    title="New Pods Stay Pending: Recover the Control Plane",
    ticket="A new release of web in shop was deployed and every pod stays Pending, with no FailedScheduling event at all. Nodes are Ready. "
           "Find the broken control plane component on cp-1 and repair it.",
    setup=_setup_scheduler,
    tasks=[
        ("diagnose", "Read the log of the component that is not running",
         "ssh cp-1 sudo crictl ps -a shows an exited container; ssh cp-1 sudo crictl logs <name>.",
         lambda s: ok(audit_has(s, ("crictl-logs",), name_prefix="kube-scheduler"), "find the exited control plane container and read its log")),
        ("repair", "kube-scheduler is running", f"Static pods are defined in {K.MANIFEST_DIR}; fix the wrong value with sed -i.", _scheduler_ok),
        ("running", "All 3 web pods run",
         "kubectl get pods -n shop", lambda s: _all_healthy(s, ("shop", "web", 3)) if _scheduler_ok(s)[0] else (False, "the scheduler is still down")),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", "shop", "web", "the web Deployment")],
    limitations=[KUBEADM_LIMIT],
)


def _setup_certs(state: dict) -> None:
    state["kubeadm"] = True
    state["certs"] = "expired"
    W.ensure_namespace(state, "shop")
    W.apply_yaml(state, _web())


register(
    "k8s-kubeadm-certs-expired",
    title="kubectl Fails: Control Plane Certificates Expired",
    ticket="Every kubectl command fails with an x509 certificate error. This cluster was installed a year ago and never upgraded. The "
           "applications still run. Renew the certificates on cp-1 and get the control plane to use them.",
    setup=_setup_certs,
    tasks=[
        ("renew", "The control plane certificates are renewed",
         "ssh cp-1 sudo kubeadm certs check-expiration, then ssh cp-1 sudo kubeadm certs renew all.",
         lambda s: ok(s.get("certs") != "expired", "the certificates are still expired")),
        ("restart", "The static pods restarted with the new certificates and kubectl answers",
         f"Move kube-apiserver.yaml out of {K.MANIFEST_DIR} to /tmp and back again, so the kubelet restarts it.",
         lambda s: ok(not s.get("certs") and not K.api_error(s), "the API server still uses the old certificates (or its manifest is missing)")),
    ],
    limitations=[KUBEADM_LIMIT, "Moving the kube-apiserver manifest out and back stands for restarting all the control plane pods."],
)


# =========================================================================== patch and minor upgrades

def _set_version(state: dict, version: str) -> None:
    _remove_node(state, "worker-3")
    state["cluster_version"] = version
    for node in M.listing(state, "Node"):
        node["status"]["nodeInfo"]["kubeletVersion"] = version
    K._upgrade_control_plane(state, version)


def _upgrade_setup(version: str):
    def setup(state: dict) -> None:
        state["kubeadm"] = True
        _set_version(state, version)
        W.ensure_namespace(state, "shop")
        W.apply_yaml(state, _web(replicas=3) + "---\napiVersion: policy/v1\nkind: PodDisruptionBudget\n"
                     "metadata: {name: web, namespace: shop}\nspec: {minAvailable: 2, selector: {matchLabels: {app: web}}}\n")
    return setup


def _at(state: dict, node: str, version: str) -> tuple[bool, str]:
    n = obj(state, "Node", "", node)
    have = ((n or {}).get("status") or {}).get("nodeInfo", {}).get("kubeletVersion")
    return ok(have == version, f"{node} runs kubelet {have}, not {version}")


def _upgraded(target: str):
    def control(state):
        if state.get("cluster_version") != target:
            return False, f"the control plane is still {state.get('cluster_version')}"
        return _at(state, "cp-1", target)

    def worker(name):
        def check(state):
            if not control(state)[0]:
                return False, "upgrade the control plane first"
            good, why = _at(state, name, target)
            if not good:
                return good, why
            return ok(audit_has(state, ("drain",), name_prefix=name), f"{name} was upgraded without being drained first")
        return check

    def done(state):
        for name in ("worker-1", "worker-2"):
            good, why = worker(name)(state)
            if not good:
                return good, why
        good, why = _schedulable(state)
        return _all_healthy(state, ("shop", "web", 3)) if good else (good, why)

    return control, worker, done


def _register_upgrade(slug: str, start: str, target: str, title: str, ticket: str, repo_hint: str) -> None:
    control, worker, done = _upgraded(target)
    bare = target.lstrip("v")
    node_steps = (f"apt-mark unhold, then apt-get install -y kubelet='{bare}-*' kubectl='{bare}-*', systemctl daemon-reload, "
                  "systemctl restart kubelet, apt-mark hold.")
    register(
        slug, title=title, ticket=ticket, setup=_upgrade_setup(start),
        tasks=[
            ("control-plane", f"The control plane and cp-1's kubelet are at {target}",
             f"On cp-1: {repo_hint}apt-get update, install the new kubeadm, kubeadm upgrade plan, kubeadm upgrade apply {target} -y, then "
             f"{node_steps}", control),
            ("worker-1", f"worker-1 was drained and runs kubelet {target}",
             f"Install the new kubeadm, sudo kubeadm upgrade node, kubectl drain worker-1 --ignore-daemonsets, then {node_steps}", worker("worker-1")),
            ("worker-2", f"worker-2 was drained and runs kubelet {target}",
             "Uncordon worker-1 first: the PodDisruptionBudget needs two web pods to stay up. Then repeat on worker-2.", worker("worker-2")),
            ("finish", "All nodes are schedulable and web runs 3 replicas", "kubectl uncordon worker-2; kubectl get nodes", done),
        ],
        constraints=[lambda s: unchanged(s, "PodDisruptionBudget", "shop", "web", "the PodDisruptionBudget"),
                     lambda s: unchanged(s, "Deployment", "shop", "web", "the web Deployment")],
        limitations=[KUBEADM_LIMIT, f"This lab's cluster starts at {start}."],
    )


_register_upgrade("k8s-kubeadm-patch-upgrade", "v1.36.7", "v1.36.8", "Patch a kubeadm Cluster Without Downtime",
                  "Security asks for the cluster to move from v1.36.7 to the v1.36.8 patch release. web in shop has a PodDisruptionBudget: "
                  "keep it serving. Upgrade the control plane first, then drain and upgrade one worker at a time.", "")
_register_upgrade("k8s-kubeadm-minor-upgrade", "v1.36.8", "v1.37.4", "Upgrade a kubeadm Cluster to the Next Minor Version",
                  "Upgrade the cluster from v1.36.8 to v1.37.4. The nodes still use the v1.36 package repository. Control plane first, "
                  "then one drained worker at a time, and keep web in shop serving.",
                  "change v1.36 to v1.37 in /etc/apt/sources.list.d/kubernetes.list, ")
