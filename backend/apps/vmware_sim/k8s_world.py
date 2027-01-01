"""The base cluster for the graded Kubernetes labs, plus the projection the console reads.

`new_world()` builds a healthy four-node cluster (one control plane, three workers) with CoreDNS, an ingress
controller, kube-proxy, storage classes and the default RBAC. A lab then plants its faults with `apply_yaml` and
finishes with `finish_setup`, which advances the clock so the incident looks like it has been running for a while.
"""

from __future__ import annotations

import copy
from typing import Any

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_describe as D
from . import k8s_model as M
from . import k8s_net as N

PUBLIC_BINARIES = ["sh", "/bin/sh", "cat", "ls", "env", "printenv", "sleep", "/bin/sleep", "echo"]


def imgdef(listen: int = 0, **kw: Any) -> dict:
    d: dict = {"listen": listen, "entrypoint": [], "binaries": list(PUBLIC_BINARIES), "endpoints": {"/": 200} if listen else {},
               "mem_mb": 16, "startup_seconds": 0}
    d.update(kw)
    return d


def base_registry() -> dict:
    nginx = imgdef(80, entrypoint=["/docker-entrypoint.sh", "nginx"], binaries=PUBLIC_BINARIES + ["/docker-entrypoint.sh", "nginx", "curl"],
                   endpoints={"/": 200, "/index.html": 200}, banner="Welcome to nginx!", mem_mb=20, startup_seconds=1,
                   log_start="nginx: configuration complete; ready for start up")
    toolbox = imgdef(0, entrypoint=["sleep", "infinity"], binaries=PUBLIC_BINARIES + ["curl", "wget", "nslookup", "dig", "ping", "nc", "hostname", "id", "whoami", "date", "uname", "host", "getent"],
                     mem_mb=20, log_start="")
    return {
        "docker.io": {"private": False, "repos": {
            "library/nginx": {"def": nginx, "tags": {t: {} for t in ("1.25", "1.25.3", "1.26", "1.27", "alpine", "latest", "stable")}},
            "library/busybox": {"def": imgdef(0, entrypoint=["sh"], binaries=PUBLIC_BINARIES + ["wget", "nslookup", "nc", "hostname", "id", "whoami", "date", "uname", "ping", "true", "false", "touch", "mkdir", "cp", "mv", "chmod", "test", "["]), "tags": {t: {} for t in ("1.36", "1.36.1", "latest")}},
            "nicolaka/netshoot": {"def": toolbox, "tags": {"latest": {}, "v0.12": {}}},
            "library/redis": {"def": imgdef(6379, entrypoint=["docker-entrypoint.sh", "redis-server"], binaries=PUBLIC_BINARIES + ["docker-entrypoint.sh", "redis-server"],
                                            endpoints={}, mem_mb=40, log_start="Ready to accept connections tcp"), "tags": {t: {} for t in ("7", "7.2", "7.2.4", "latest")}},
        }},
        "registry.k8s.io": {"private": False, "repos": {
            "coredns/coredns": {"def": imgdef(53, entrypoint=["/coredns"], binaries=["/coredns"], endpoints={}, mem_mb=30, log_start=".:53",
                                              files_required=["/etc/coredns/Corefile"], config_validators={"/etc/coredns/Corefile": "corefile"}), "tags": {"v1.11.1": {}}},
            "ingress-nginx/controller": {"def": imgdef(80, entrypoint=["/usr/bin/dumb-init"], binaries=["/usr/bin/dumb-init", "/nginx-ingress-controller"], endpoints={"/": 404},
                                                       mem_mb=90, log_start="NGINX Ingress controller"), "tags": {"v1.10.1": {}}},
            "kube-proxy": {"def": imgdef(0, entrypoint=["/usr/local/bin/kube-proxy"], binaries=["/usr/local/bin/kube-proxy"], mem_mb=30, log_start="Using iptables Proxier"),
                           "tags": {"v1.30.4": {}}},
            "metrics-server/metrics-server": {"def": imgdef(10250, entrypoint=["/metrics-server"], binaries=["/metrics-server"], endpoints={"/livez": 200, "/readyz": 200},
                                                            mem_mb=40, log_start="Serving securely on [::]:10250"), "tags": {"v0.7.1": {}}},
        }},
    }


def add_image(state: dict, ref: str, defn: dict | None = None, tags: tuple[str, ...] | None = None, private: bool | None = None,
              users: dict | None = None) -> None:
    """Publish an image (all the given tags) in the lab's registry catalogue."""
    host, repo, tag = M.parse_image(ref)
    reg = state.setdefault("registry", {}).setdefault(host, {"private": False, "repos": {}})
    if private is not None:
        reg["private"] = private
    if users is not None:
        reg["users"] = users
    entry = reg["repos"].setdefault(repo, {"def": {}, "tags": {}})
    if defn is not None:
        entry["def"] = defn
    for t in (tags if tags is not None else (tag,)):
        entry["tags"].setdefault(t, {})


def tag_override(state: dict, ref: str, **override: Any) -> None:
    host, repo, tag = M.parse_image(ref)
    state["registry"][host]["repos"][repo]["tags"][tag] = override


BASE_YAML = """
apiVersion: v1
kind: Namespace
metadata: {name: default}
---
apiVersion: v1
kind: Namespace
metadata: {name: kube-system}
---
apiVersion: v1
kind: Namespace
metadata: {name: kube-public}
---
apiVersion: v1
kind: Namespace
metadata: {name: kube-node-lease}
---
apiVersion: v1
kind: Namespace
metadata: {name: ingress-nginx}
---
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: standard
  annotations: {storageclass.kubernetes.io/is-default-class: "true"}
provisioner: rancher.io/local-path
reclaimPolicy: Delete
volumeBindingMode: Immediate
---
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata: {name: fast-ssd}
provisioner: ebs.csi.example.com
reclaimPolicy: Delete
volumeBindingMode: Immediate
allowVolumeExpansion: true
---
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata: {name: nfs-rwx}
provisioner: nfs.csi.example.com
reclaimPolicy: Delete
volumeBindingMode: Immediate
parameters: {_accessModes: "ReadWriteOnce,ReadWriteMany,ReadOnlyMany,ReadWriteOncePod"}
---
apiVersion: networking.k8s.io/v1
kind: IngressClass
metadata: {name: nginx}
spec: {controller: k8s.io/ingress-nginx}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata: {name: cluster-admin}
rules:
- {apiGroups: ["*"], resources: ["*"], verbs: ["*"]}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata: {name: view}
rules:
- apiGroups: [""]
  resources: [configmaps, endpoints, persistentvolumeclaims, pods, pods/log, replicationcontrollers, serviceaccounts, services, namespaces]
  verbs: [get, list, watch]
- apiGroups: [apps]
  resources: [daemonsets, deployments, replicasets, statefulsets]
  verbs: [get, list, watch]
- apiGroups: [networking.k8s.io]
  resources: [ingresses, networkpolicies]
  verbs: [get, list, watch]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata: {name: edit}
rules:
- apiGroups: [""]
  resources: [configmaps, endpoints, persistentvolumeclaims, pods, pods/log, pods/exec, secrets, serviceaccounts, services]
  verbs: [get, list, watch, create, update, patch, delete]
- apiGroups: [apps]
  resources: [daemonsets, deployments, replicasets, statefulsets]
  verbs: [get, list, watch, create, update, patch, delete]
- apiGroups: [networking.k8s.io]
  resources: [ingresses, networkpolicies]
  verbs: [get, list, watch, create, update, patch, delete]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata: {name: cluster-admin}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: ClusterRole, name: cluster-admin}
subjects:
- {apiGroup: rbac.authorization.k8s.io, kind: Group, name: "system:masters"}
---
apiVersion: v1
kind: ServiceAccount
metadata: {name: coredns, namespace: kube-system}
---
apiVersion: v1
kind: ServiceAccount
metadata: {name: kube-proxy, namespace: kube-system}
---
apiVersion: v1
kind: ServiceAccount
metadata: {name: ingress-nginx, namespace: ingress-nginx}
---
apiVersion: v1
kind: ConfigMap
metadata: {name: coredns, namespace: kube-system}
data:
  Corefile: |
    .:53 {
        errors
        health
        kubernetes cluster.local in-addr.arpa ip6.arpa {
           pods insecure
           fallthrough in-addr.arpa ip6.arpa
        }
        forward . /etc/resolv.conf
        cache 30
        loop
        reload
    }
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: coredns, namespace: kube-system, labels: {k8s-app: kube-dns}}
spec:
  replicas: 2
  selector: {matchLabels: {k8s-app: kube-dns}}
  template:
    metadata: {labels: {k8s-app: kube-dns}}
    spec:
      serviceAccountName: coredns
      containers:
      - name: coredns
        image: registry.k8s.io/coredns/coredns:v1.11.1
        ports: [{name: dns, containerPort: 53, protocol: UDP}]
        resources: {requests: {cpu: 100m, memory: 70Mi}, limits: {memory: 170Mi}}
        volumeMounts: [{name: config-volume, mountPath: /etc/coredns, readOnly: true}]
      volumes:
      - name: config-volume
        configMap:
          name: coredns
          items: [{key: Corefile, path: Corefile}]
---
apiVersion: v1
kind: Service
metadata: {name: kube-dns, namespace: kube-system, labels: {k8s-app: kube-dns}}
spec:
  clusterIP: 10.96.0.10
  selector: {k8s-app: kube-dns}
  ports:
  - {name: dns, port: 53, protocol: UDP, targetPort: 53}
  - {name: dns-tcp, port: 53, protocol: TCP, targetPort: 53}
---
apiVersion: apps/v1
kind: DaemonSet
metadata: {name: kube-proxy, namespace: kube-system, labels: {k8s-app: kube-proxy}}
spec:
  selector: {matchLabels: {k8s-app: kube-proxy}}
  template:
    metadata: {labels: {k8s-app: kube-proxy}}
    spec:
      serviceAccountName: kube-proxy
      tolerations: [{operator: Exists}]
      containers:
      - {name: kube-proxy, image: "registry.k8s.io/kube-proxy:v1.30.4"}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: ingress-nginx-controller, namespace: ingress-nginx, labels: {app.kubernetes.io/name: ingress-nginx}}
spec:
  replicas: 1
  selector: {matchLabels: {app.kubernetes.io/name: ingress-nginx}}
  template:
    metadata: {labels: {app.kubernetes.io/name: ingress-nginx}}
    spec:
      serviceAccountName: ingress-nginx
      containers:
      - name: controller
        image: registry.k8s.io/ingress-nginx/controller:v1.10.1
        ports: [{name: http, containerPort: 80}, {name: https, containerPort: 443}]
        resources: {requests: {cpu: 100m, memory: 90Mi}}
---
apiVersion: v1
kind: Service
metadata: {name: ingress-nginx-controller, namespace: ingress-nginx}
spec:
  type: LoadBalancer
  selector: {app.kubernetes.io/name: ingress-nginx}
  ports:
  - {name: http, port: 80, targetPort: 80}
  - {name: https, port: 443, targetPort: 443}
"""


def version_of(state: dict) -> str:
    """The cluster's Kubernetes version. Graded labs never set another one than the model's."""
    return state.get("cluster_version") or M.SERVER_VERSION


def add_node(state: dict, name: str, cpu: str = "4", mem: str = "8Gi", *, roles: tuple[str, ...] = ("worker",), labels: dict | None = None,
             taints: list | None = None, zone: str = "zone-a", idx: int = 1) -> dict:
    lab = {"kubernetes.io/hostname": name, "kubernetes.io/os": "linux", "kubernetes.io/arch": "amd64", "topology.kubernetes.io/zone": zone,
           "beta.kubernetes.io/os": "linux", "beta.kubernetes.io/arch": "amd64"}
    for r in roles:
        if r != "worker":
            lab[f"node-role.kubernetes.io/{r}"] = ""
    lab.update(labels or {})
    cpu_m = M.parse_cpu(cpu)
    mem_b = M.parse_mem(mem)
    node = {"apiVersion": "v1", "kind": "Node",
            "metadata": {"name": name, "labels": lab, "annotations": {"node.alpha.kubernetes.io/ttl": "0"}},
            "spec": {"taints": list(taints or []), "podCIDR": f"10.244.{idx}.0/24"},
            "status": {"capacity": {"cpu": cpu, "memory": mem, "pods": "110", "ephemeral-storage": "98831908Ki"},
                       "allocatable": {"cpu": M.fmt_cpu(cpu_m - 100) if cpu_m >= 1000 else cpu, "memory": M.fmt_mem(mem_b - 512 * 1024 * 1024),
                                       "pods": "110", "ephemeral-storage": "91087216393"},
                       "addresses": [{"type": "InternalIP", "address": f"10.0.1.{10 + idx}"}, {"type": "Hostname", "address": name}],
                       "nodeInfo": {"kubeletVersion": version_of(state), "osImage": "Ubuntu 22.04.4 LTS", "kernelVersion": "5.15.0-117-generic",
                                    "containerRuntimeVersion": "containerd://1.7.18", "operatingSystem": "linux", "architecture": "amd64"},
                       "conditions": []},
            "_cidr": idx, "_idx": 0,
            "_host": {"units": {"kubelet": {"active": True}, "containerd": {"active": True}}}}
    A._new_meta(state, node)
    node["metadata"]["_t"] = int(state.get("clock", 0)) - 40 * 86400
    node["metadata"]["creationTimestamp"] = A.iso(node["metadata"]["_t"])
    M.objs(state, "Node")[M.key("Node", "", name)] = node
    return node


def apply_yaml(state: dict, text: str, ns: str = "default") -> list[str]:
    lines = []
    for doc in M.load_yaml_docs(text):
        verb, obj = A.apply(state, doc, ns)
        lines.append(f"{obj['kind']}/{M.name_of(obj)} {verb}")
    return lines


def new_world(seed: str = "k8s-lab", profile: dict | None = None) -> dict:
    """A healthy cluster. `profile` ({name, version, workers, node_names}) is for the learner's own clusters and the
    company cluster; graded labs pass none and always get the same world. With no workers the control plane takes
    workloads (no NoSchedule taint)."""
    profile = profile or {}
    version = profile.get("version") or M.SERVER_VERSION
    workers = int(profile.get("workers", 3))
    state: dict = {"seed": seed, "clock": 90000, "objs": {}, "k_events": [], "files": {}, "audit": [], "registry": base_registry(),
                   "context": {"namespace": "default"}, "external_dns": {}, "_setup": True,
                   "cluster_version": version, "cluster_name": profile.get("name") or "lab-cluster", "session": {"logged_in": False, "user": ""}}
    names = profile.get("node_names") or ("cp-1", *[f"worker-{i}" for i in range(1, workers + 1)])
    taints = [{"key": "node-role.kubernetes.io/control-plane", "effect": "NoSchedule"}] if len(names) > 1 else []
    add_node(state, names[0], "4", "8Gi", roles=("control-plane",), taints=taints, idx=0)
    for i, name in enumerate(names[1:], start=1):
        add_node(state, name, "4", "8Gi", zone=("zone-a", "zone-b")[(i - 1) % 2], idx=i)
    if version != M.SERVER_VERSION:
        add_image(state, f"registry.k8s.io/kube-proxy:{version}")
    apply_yaml(state, BASE_YAML.replace(f"kube-proxy:{M.SERVER_VERSION}", f"kube-proxy:{version}"))
    _namespace_defaults(state)
    C.reconcile(state)
    return state


def _namespace_defaults(state: dict) -> None:
    """Every namespace carries its metadata.name label and a `default` ServiceAccount."""
    for ns in M.listing(state, "Namespace"):
        ns["metadata"].setdefault("labels", {})["kubernetes.io/metadata.name"] = M.name_of(ns)
        if M.get(state, "ServiceAccount", M.name_of(ns), "default") is None:
            A.apply(state, {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "default", "namespace": M.name_of(ns)}}, M.name_of(ns))


def ensure_namespace(state: dict, name: str) -> None:
    if M.get(state, "Namespace", "", name) is None:
        A.apply(state, {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name}}, "default")
    _namespace_defaults(state)


def add_toolbox(state: dict, ns: str, labels: dict | None = None) -> None:
    """A debugging pod (curl, wget, nslookup) the learner can `kubectl exec` into."""
    lab = {"app": "toolbox", **(labels or {})}
    apply_yaml(state, f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: toolbox, namespace: {ns}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: toolbox}}}}
  template:
    metadata: {{labels: {lab}}}
    spec:
      containers:
      - name: toolbox
        image: docker.io/nicolaka/netshoot:latest
        command: ["sleep", "infinity"]
        resources: {{requests: {{cpu: 10m, memory: 32Mi}}}}
""")


def add_metrics_server(state: dict, ready: bool = True) -> None:
    """metrics-server in kube-system: `kubectl top` and the HPA need it. With ready=False its pods cannot start (bad image tag)."""
    tag = "v0.7.1" if ready else "v0.7.9"
    apply_yaml(state, f"""
apiVersion: v1
kind: ServiceAccount
metadata: {{name: metrics-server, namespace: kube-system}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: metrics-server, namespace: kube-system, labels: {{k8s-app: metrics-server}}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{k8s-app: metrics-server}}}}
  template:
    metadata: {{labels: {{k8s-app: metrics-server}}}}
    spec:
      serviceAccountName: metrics-server
      containers:
      - name: metrics-server
        image: registry.k8s.io/metrics-server/metrics-server:{tag}
        ports: [{{name: https, containerPort: 10250}}]
        resources: {{requests: {{cpu: 100m, memory: 200Mi}}}}
---
apiVersion: v1
kind: Service
metadata: {{name: metrics-server, namespace: kube-system}}
spec:
  selector: {{k8s-app: metrics-server}}
  ports: [{{name: https, port: 443, targetPort: https}}]
""")


def set_host_disk(state: dict, node: str, size_gb: int, items: dict, protected: tuple = ()) -> None:
    """Model a node's disk: `items` is path -> GB used; the kubelet raises DiskPressure from the sum (see k8s_ctl_ext.node_pressure)."""
    n = M.get(state, "Node", "", node)
    n.setdefault("_host", {})["disk"] = {"size_gb": size_gb, "items": dict(items), "protected": list(protected)}


def evict_pods(state: dict, ns: str, deployment: str, node: str, count: int) -> list[str]:
    """Leave `count` Evicted pods (phase Failed) of a Deployment's current ReplicaSet behind, as a kubelet under disk pressure does."""
    dep = M.get(state, "Deployment", ns, deployment)
    rs = next(r for r in M.listing(state, "ReplicaSet", ns) if C._is_owned(r, dep) and int(r["spec"].get("replicas", 0)) > 0)
    names = []
    for i in range(count):
        name = f"{M.name_of(rs)}-{M.det_suffix('evicted' + str(i) + node)}"
        pod = {"apiVersion": "v1", "kind": "Pod",
               "metadata": {"name": name, "namespace": ns, "labels": dict(rs["spec"]["template"]["metadata"]["labels"]),
                            "ownerReferences": [{"apiVersion": "apps/v1", "kind": "ReplicaSet", "name": M.name_of(rs), "uid": rs["metadata"]["uid"], "controller": True, "blockOwnerDeletion": True}]},
               "spec": {**copy.deepcopy(rs["spec"]["template"]["spec"]), "nodeName": node},
               "status": {"phase": "Failed", "reason": "Evicted", "message": "The node was low on resource: ephemeral-storage. Threshold quantity: 10%, available: 3%.",
                          "containerStatuses": []},
               "_evicted": True, "_aged": True}
        A._new_meta(state, pod)
        M.objs(state, "Pod")[M.key("Pod", ns, name)] = pod
        names.append(name)
    return names


def set_load(state: dict, ns: str, kind: str, name: str, cpu_m: int, memory_mi: int = 0) -> None:
    """Declare the CPU (millicores, all replicas together) a workload is under; `kubectl top` and the HPA read it."""
    state.setdefault("load", {})[f"{ns}/{kind}/{name}"] = {"cpu_m": int(cpu_m), **({"memory_mi": int(memory_mi)} if memory_mi else {})}


def finish_setup(state: dict) -> None:
    """Settle the planted incident, then let it age 40 minutes so ages, restarts and events look lived-in."""
    _namespace_defaults(state)
    C.reconcile(state)
    state["_setup"] = False
    A.tick(state, 2400)
    state["audit"] = []
    state["baseline"] = _baseline(state)
    C.reconcile(state)
    project(state)


def _baseline(state: dict) -> dict:
    """Facts constraints compare against: what the learner was NOT asked to change."""
    return {
        "uids": {k: {key: o["metadata"].get("uid") for key, o in M.objs(state, k).items()} for k in ("Deployment", "Service", "ConfigMap", "Secret", "NetworkPolicy", "Ingress", "PersistentVolumeClaim", "ResourceQuota", "PodDisruptionBudget", "Role", "RoleBinding", "ClusterRoleBinding")},
        "specs": {k: {key: copy.deepcopy(o.get("spec", o.get("data", o.get("rules")))) for key, o in M.objs(state, k).items()} for k in ("Deployment", "Service", "ConfigMap", "NetworkPolicy", "Ingress", "ResourceQuota", "PodDisruptionBudget")},
    }


# --------------------------------------------------------------------------- projection for the console

def _cont_state(cs: dict | None) -> tuple[str, str]:
    if not cs:
        return "waiting", "ContainerCreating"
    st = cs.get("state") or {}
    if "running" in st:
        return "running", ""
    if "waiting" in st:
        return "waiting", st["waiting"].get("reason", "")
    if "terminated" in st:
        return "terminated", st["terminated"].get("reason", "")
    return "waiting", ""


def project(state: dict) -> None:
    """Regenerate the flat lists the console renders from the canonical objects."""
    st = state
    st["ray_clusters"] = [{"name": M.name_of(o), "namespace": M.ns_of(o), **(o.get("status") or {})}
                          for o in (st.get("objs", {}).get("RayCluster") or {}).values()]
    nodes = []
    for n in M.listing(st, "Node"):
        cpu_a, mem_a, _ = C._node_alloc(n)
        ucpu, umem, upods = C.node_usage(st, M.name_of(n))
        ready = A.node_ready(n)
        taints = [{"key": t["key"], "value": t.get("value", ""), "effect": t["effect"]} for t in n["spec"].get("taints") or []]
        address = next((a.get("address") for a in n["status"].get("addresses") or [] if a.get("type") == "InternalIP"), "")
        nodes.append({
            "internalIP": address, "name": M.name_of(n), "status": "Ready" if ready else "NotReady", "roles": D.node_roles(n).split(",") if D.node_roles(n) != "<none>" else ["worker"],
            "version": (n["status"].get("nodeInfo") or {}).get("kubeletVersion") or version_of(st), "unschedulable": bool(n["spec"].get("unschedulable")), "taints": taints,
            "capacity": n["status"]["capacity"], "allocatable": n["status"]["allocatable"],
            "requested": {"cpu": f"{ucpu}m", "memory": M.fmt_mem(umem) or "0"}, "podCount": upods,
            "creationTimestamp": n["metadata"].get("creationTimestamp"), "labels": M.labels_of(n),
            "conditions": n["status"].get("conditions"), "drain_state": "cordoned" if n["spec"].get("unschedulable") else None,
        })
    pods = []
    for p in M.listing(st, "Pod"):
        status = D.pod_status(p)
        css = {c["name"]: c for c in (p.get("status") or {}).get("containerStatuses") or []}
        ctrs = []
        for c in p["spec"].get("containers") or []:
            cs = css.get(c["name"])
            state_, reason = _cont_state(cs)
            res = c.get("resources") or {}
            ctrs.append({"name": c["name"], "image": c["image"], "ready": bool((cs or {}).get("ready")), "restartCount": (cs or {}).get("restartCount", 0),
                         "state": state_, "reason": reason, "cpuRequest": (res.get("requests") or {}).get("cpu", ""),
                         "memRequest": (res.get("requests") or {}).get("memory", ""), "cpuLimit": (res.get("limits") or {}).get("cpu", ""),
                         "memLimit": (res.get("limits") or {}).get("memory", "")})
        phase = "Terminating" if p["metadata"].get("deletionTimestamp") else (p.get("status") or {}).get("phase", "Pending")
        pods.append({"name": M.name_of(p), "namespace": M.ns_of(p), "labels": M.labels_of(p), "phase": phase, "status": status,
                     "node": p["spec"].get("nodeName"), "podIP": p["metadata"].get("_ip") if p["spec"].get("nodeName") else None,
                     "startTime": p["metadata"].get("creationTimestamp"), "containers": ctrs, "ready": D.pod_ready_str(p),
                     "conditions": [{"type": c["type"], "status": c["status"]} for c in (p.get("status") or {}).get("conditions") or []]})
    deployments = []
    for d in M.listing(st, "Deployment"):
        dst = d.get("status") or {}
        tspec = d["spec"]["template"]["spec"]
        ru = (d["spec"].get("strategy") or {}).get("rollingUpdate") or {}
        deployments.append({"name": M.name_of(d), "namespace": M.ns_of(d), "replicas": d["spec"].get("replicas", 1),
                            "availableReplicas": dst.get("availableReplicas", 0), "readyReplicas": dst.get("readyReplicas", 0),
                            "updatedReplicas": dst.get("updatedReplicas", 0), "image": tspec["containers"][0]["image"], "labels": M.labels_of(d),
                            "selector": (d["spec"].get("selector") or {}).get("matchLabels") or {}, "strategy": (d["spec"].get("strategy") or {}).get("type", "RollingUpdate"),
                            "maxSurge": ru.get("maxSurge", "25%"), "maxUnavailable": ru.get("maxUnavailable", "25%"),
                            "creationTimestamp": d["metadata"].get("creationTimestamp"),
                            "resources": tspec["containers"][0].get("resources") or {},
                            # which other console deployed it (fabric_k8s), "" for the cluster's own
                            "source": (d["metadata"].get("annotations") or {}).get("fixitlab.io/deployed-by", "")})
    services = []
    for s in M.listing(st, "Service"):
        ing = ((s.get("status") or {}).get("loadBalancer") or {}).get("ingress") or []
        services.append({"name": M.name_of(s), "namespace": M.ns_of(s), "type": s["spec"].get("type", "ClusterIP"), "clusterIP": s["spec"].get("clusterIP", ""),
                         "externalIP": ing[0]["ip"] if ing else "<none>",
                         "ports": [{"port": p["port"], "targetPort": p.get("targetPort", p["port"]), "protocol": p.get("protocol", "TCP"), "nodePort": p.get("nodePort")}
                                   for p in s["spec"].get("ports") or []],
                         "selector": s["spec"].get("selector") or {}, "creationTimestamp": s["metadata"].get("creationTimestamp")})
    configmaps = [{"name": M.name_of(o), "namespace": M.ns_of(o), "data": o.get("data") or {}, "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "ConfigMap")]
    encodings, sources = st.get("secret_encodings") or {}, st.get("secret_sources") or {}  # k8s_company_actions
    secrets = [{"name": M.name_of(o), "namespace": M.ns_of(o), "type": o.get("type", "Opaque"), "dataKeys": sorted((o.get("data") or {}).keys()),
                "storageEncoding": encodings.get(o["metadata"].get("uid"), "base64"),
                "source": "external-secret" if o["metadata"].get("uid") in sources else "manifest",
                **({"externalStore": sources[o["metadata"]["uid"]]} if o["metadata"].get("uid") in sources else {}),
                "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "Secret")]
    pvcs = [{"name": M.name_of(o), "namespace": M.ns_of(o), "status": "Terminating" if o["metadata"].get("deletionTimestamp") else (o.get("status") or {}).get("phase", "Pending"),
             "capacity": ((o.get("status") or {}).get("capacity") or {}).get("storage") or o["spec"]["resources"]["requests"].get("storage", ""),
             "accessModes": o["spec"].get("accessModes") or [], "storageClass": o["spec"].get("storageClassName") or "", "volumeName": o["spec"].get("volumeName", ""),
             "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "PersistentVolumeClaim")]
    pvs = [{"name": M.name_of(o), "capacity": (o["spec"].get("capacity") or {}).get("storage", ""), "accessModes": o["spec"].get("accessModes") or [],
            "reclaimPolicy": o["spec"].get("persistentVolumeReclaimPolicy", "Retain"), "status": (o.get("status") or {}).get("phase", "Available"),
            "claim": (lambda cr: f'{cr["namespace"]}/{cr["name"]}' if cr else "")(o["spec"].get("claimRef")), "storageClass": o["spec"].get("storageClassName", ""),
            "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "PersistentVolume")]
    roles = [{"name": M.name_of(o), "namespace": M.ns_of(o), "rules": o.get("rules") or [], "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "Role")]
    role_bindings = [{"name": M.name_of(o), "namespace": M.ns_of(o), "roleRef": o.get("roleRef"), "subjects": o.get("subjects") or [],
                      "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "RoleBinding")]
    ingresses = []
    for o in M.listing(st, "Ingress"):
        rules = []
        for r in o["spec"].get("rules") or []:
            for p in (r.get("http") or {}).get("paths") or []:
                be = (p.get("backend") or {}).get("service") or {}
                rules.append({"host": r.get("host", "*"), "path": p.get("path", "/"), "service": be.get("name", ""),
                              "port": (be.get("port") or {}).get("number") or (be.get("port") or {}).get("name"), "pathType": p.get("pathType")})
        ingresses.append({"name": M.name_of(o), "namespace": M.ns_of(o), "className": o["spec"].get("ingressClassName") or "", "rules": rules,
                          "tls": o["spec"].get("tls") or [], "creationTimestamp": o["metadata"].get("creationTimestamp")})
    netpols = [{"name": M.name_of(o), "namespace": M.ns_of(o), "pod_selector": (o["spec"].get("podSelector") or {}).get("matchLabels") or {},
                "policy_types": o["spec"].get("policyTypes") or [], "ingress": o["spec"].get("ingress") or []} for o in M.listing(st, "NetworkPolicy")]
    def ready_of(o: dict) -> str:
        return f'{(o.get("status") or {}).get("readyReplicas", 0)}/{o["spec"].get("replicas", 1)}'

    statefulsets = [{"name": M.name_of(o), "namespace": M.ns_of(o), "ready": ready_of(o), "replicas": o["spec"].get("replicas", 1),
                     "readyReplicas": (o.get("status") or {}).get("readyReplicas", 0), "serviceName": o["spec"].get("serviceName", ""),
                     "image": o["spec"]["template"]["spec"]["containers"][0]["image"], "creationTimestamp": o["metadata"].get("creationTimestamp")}
                    for o in M.listing(st, "StatefulSet")]
    daemonsets = [{"name": M.name_of(o), "namespace": M.ns_of(o), "desired": (o.get("status") or {}).get("desiredNumberScheduled", 0),
                   "ready": (o.get("status") or {}).get("numberReady", 0),
                   "nodeSelector": o["spec"]["template"]["spec"].get("nodeSelector") or {}, "creationTimestamp": o["metadata"].get("creationTimestamp")}
                  for o in M.listing(st, "DaemonSet")]
    jobs = [{"name": M.name_of(o), "namespace": M.ns_of(o), "status": D.job_status_word(o),
             "completions": f'{(o.get("status") or {}).get("succeeded", 0)}/{o["spec"].get("completions") if o["spec"].get("completions") is not None else 1}',
             "failed": (o.get("status") or {}).get("failed", 0), "owner": (C.owner_ref(o) or {}).get("name", ""), "creationTimestamp": o["metadata"].get("creationTimestamp")}
            for o in M.listing(st, "Job")]
    cronjobs = [{"name": M.name_of(o), "namespace": M.ns_of(o), "schedule": o["spec"].get("schedule", ""), "suspend": bool(o["spec"].get("suspend")),
                 "active": len((o.get("status") or {}).get("active") or []), "lastSchedule": (o.get("status") or {}).get("lastScheduleTime") or "",
                 "creationTimestamp": o["metadata"].get("creationTimestamp")} for o in M.listing(st, "CronJob")]
    hpas = []
    for o in M.listing(st, "HorizontalPodAutoscaler"):
        ref = o["spec"].get("scaleTargetRef") or {}
        cur = (((o.get("status") or {}).get("currentMetrics") or [{}])[0].get("resource") or {}).get("current") or {}
        tgt = (((o["spec"].get("metrics") or [{}])[0].get("resource") or {}).get("target") or {}).get("averageUtilization", 80)
        active = next((c for c in (o.get("status") or {}).get("conditions") or [] if c.get("type") == "ScalingActive"), {})
        limited = next((c for c in (o.get("status") or {}).get("conditions") or [] if c.get("type") == "ScalingLimited"), {})
        hpas.append({"name": M.name_of(o), "namespace": M.ns_of(o), "reference": f'{ref.get("kind")}/{ref.get("name")}',
                     "targets": f'{cur.get("averageUtilization") if cur.get("averageUtilization") is not None else "<unknown>"}%/{tgt}%'.replace("<unknown>%", "<unknown>"),
                     "min": o["spec"].get("minReplicas", 1), "max": o["spec"].get("maxReplicas", 1), "replicas": (o.get("status") or {}).get("currentReplicas", 0),
                     "scalingActive": active.get("status", ""), "scalingLimited": limited.get("status", ""), "message": active.get("message", ""), "reason": active.get("reason", ""),
                     "creationTimestamp": o["metadata"].get("creationTimestamp")})
    quotas = [{"name": M.name_of(o), "namespace": M.ns_of(o),
               "rows": [{"resource": k, "used": ((o.get("status") or {}).get("used") or {}).get(k, "0"), "hard": v} for k, v in (o["spec"].get("hard") or {}).items()]}
              for o in M.listing(st, "ResourceQuota")]
    limitranges = [{"name": M.name_of(o), "namespace": M.ns_of(o),
                    "limits": [{"type": it.get("type"), **{k: dict(it.get(k) or {}) for k in ("min", "max", "default", "defaultRequest") if it.get(k)}}
                               for it in (o["spec"].get("limits") or [])]} for o in M.listing(st, "LimitRange")]
    events = []
    for e in sorted(st.get("k_events", []), key=lambda x: x["last"])[-120:]:
        events.append({"time": A.iso(e["last"]), "message": e["message"], "reason": e["reason"], "involvedObject": e["name"], "namespace": e["ns"], "type": e["type"],
                       "count": e["count"]})
    namespaces = [{"name": M.name_of(o), "status": "Active", "labels": M.labels_of(o)} for o in M.listing(st, "Namespace")]
    st.update({"nodes": nodes, "pods": pods, "deployments": deployments, "services": services, "configmaps": configmaps, "secrets": secrets, "pvcs": pvcs,
               "pvs": pvs, "roles": roles, "role_bindings": role_bindings, "ingresses": ingresses, "network_policies": netpols, "events": events,
               "namespaces": namespaces, "helm_releases": _releases(st), "hpas": hpas, "statefulsets": statefulsets, "daemonsets": daemonsets, "jobs": jobs,
               "cronjobs": cronjobs, "quotas": quotas, "limitranges": limitranges, **_openshift_rows(st, namespaces)})


def _releases(state: dict) -> list[dict]:
    from . import k8s_helm
    return [{"name": r["name"], "namespace": r["namespace"], "chart": r["chart"]["name"], "version": r["chart"]["version"],
             "status": r["status"], "revision": r["version"]} for r in k8s_helm.all_releases(state, None)]


def _openshift_rows(state: dict, namespaces: list[dict]) -> dict:
    if not state.get("openshift"):
        return {"openshift_projects": [], "openshift_routes": [], "openshift_builds": [], "sccs": []}
    objs = state.get("objs") or {}
    routes = [{"name": M.name_of(o), "namespace": M.ns_of(o), "host": o["spec"].get("host", ""), "service": o["spec"]["to"]["name"],
               "port": (o["spec"].get("port") or {}).get("targetPort", ""), "tls": (o["spec"].get("tls") or {}).get("termination", ""),
               "status": "Admitted"} for o in (objs.get("Route") or {}).values()]
    grants = state.get("scc_grants") or {}
    sccs = [{"name": M.name_of(o), "priority": o.get("_priority", ""),
             "users": [f"system:serviceaccount:{g.replace('/', ':')}" for g in grants.get(M.name_of(o), [])]
             + (["system:authenticated"] if M.name_of(o) == "restricted-v2" else [])}
            for o in (objs.get("SecurityContextConstraints") or {}).values()]
    return {"openshift_projects": [{"name": n["name"], "displayName": n["name"], "status": n["status"]} for n in namespaces
                                   if not n["name"].startswith(("kube-", "openshift-"))],
            "openshift_routes": routes, "openshift_builds": list(state.get("openshift_build_log") or []), "sccs": sccs}


def public_view(state: dict) -> dict:
    """What the console receives: the projection and presentation fields, never the object store or the image catalogue."""
    hidden = {"objs", "registry", "k_events", "files", "audit", "baseline", "seed", "seq", "external_dns", "context", "_setup", "clock", "lowwater", "facts", "load", "external_hosts", "public_dns", "upstreams_ok", "shell_env",
              "image_content", "cloud", "peers", "home_context", "active_context", "hami_charts", "machines", "join_tokens", "etcd", "kubeadm", "uninitialized", "cni_required", "certs", "certs_restarting", "vm_nodes", "_shell_sync", "port_forwards", "kube_context", "kube_contexts", "workspace", "_switch_context", "_docker", "published", "_request",
              "model_store", "datasets", "amd_operator_crds", "model_registry", "vector_store", "traces", "span_seq", "hub_token", "_probe", "_depth", "_trace_sink"}
    out = {k: copy.deepcopy(v) for k, v in state.items() if k not in hidden}
    if state.get("cloud"):
        from . import k8s_managed
        out["cloud"] = k8s_managed.public(state)
    out["context"] = {"namespace": (state.get("context") or {}).get("namespace", "default")}
    out["manifest_files"] = sorted(p[len("/home/lab/"):] for p in (state.get("files") or {}) if p.startswith("/home/lab/"))
    return out
