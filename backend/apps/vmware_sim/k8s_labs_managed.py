"""EKS, AKS and GKE labs (create, node pools, access, storage, upgrade) and a two cluster migration, on `k8s_managed`."""

from __future__ import annotations

from . import k8s_managed as G
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, register, unchanged

LIMIT = ("The managed control plane is modelled: aws, az and gcloud run in this lab terminal against a simulated account, only the "
         "flags the lab needs exist, operations finish at once and LoadBalancer addresses are lab IPs. No cloud is contacted.")
NGINX = "docker.io/library/nginx:1.25"


def web(replicas: int = 2, ns: str = "shop", extra: str = "", service: str = "LoadBalancer", cpu: str = "100m") -> str:
    return f"""apiVersion: v1
kind: Namespace
metadata: {{name: {ns}}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: web, namespace: {ns}, labels: {{app: web}}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: web}}}}
  template:
    metadata: {{labels: {{app: web}}}}
    spec:
{extra}      containers:
      - name: web
        image: {NGINX}
        ports: [{{containerPort: 80}}]
        resources: {{requests: {{cpu: {cpu}, memory: 64Mi}}}}
---
apiVersion: v1
kind: Service
metadata: {{name: web, namespace: {ns}}}
spec:
  type: {service}
  selector: {{app: web}}
  ports: [{{name: http, port: 80, targetPort: 80}}]
"""


def empty_managed(state: dict, provider: str) -> None:
    """An account without a cluster: what a new managed cluster will contain is coredns and kube-proxy only."""
    for node in M.listing(state, "Node"):
        G._remove_node(state, M.name_of(node))
    for kind in ("Deployment", "Service", "ServiceAccount"):
        for key, item in list(M.objs(state, kind).items()):
            if M.ns_of(item) == "ingress-nginx":
                del M.objs(state, kind)[key]
    M.objs(state, "Namespace").pop(M.key("Namespace", "", "ingress-nginx"), None)
    M.objs(state, "Pod").clear()
    M.objs(state, "ReplicaSet").clear()
    state["cloud"] = G.new_cloud(provider)


def running_cluster(state: dict, provider: str, name: str, version: str = "1.37", nodes: int = 2, **extra) -> None:
    """A provider cluster that already exists, with kubectl connected as the platform admin."""
    empty_managed(state, provider)
    G.create_cluster(state, name, version, {"eks": "us-east-1", "aks": "eastus", "gke": "us-central1-a"}[provider], **extra)
    pool = {"eks": "general", "aks": "nodepool1", "gke": "default-pool"}[provider]
    G._add_pool(state, pool, nodes, G.DEFAULT_SIZE[provider], version, **({"min": 1, "max": 4} if provider == "eks" else {}))
    state["cloud"]["connected"] = True
    state["kube_context"] = name


def cluster_is(state: dict, name: str) -> tuple[bool, str]:
    c = (state.get("cloud") or {}).get("cluster")
    return ok(c and c["name"] == name, f"there is no cluster named {name}")


def connected(state: dict) -> tuple[bool, str]:
    return ok(state["cloud"]["connected"], "kubectl has no context for the cluster yet")


def pool_of(state: dict, name: str) -> dict:
    return state["cloud"]["pools"].get(name) or {}


def serving(state: dict, replicas: int = 2, ns: str = "shop") -> tuple[bool, str]:
    if G.api_error(state):
        return False, G.api_error(state)
    good, why = dep_healthy(state, ns, "web", replicas)
    if not good:
        return good, why
    svc = obj(state, "Service", ns, "web")
    return ok(svc and ((svc.get("status") or {}).get("loadBalancer") or {}).get("ingress"), "the web Service has no external address")


def at_version(state: dict, target: str) -> tuple[bool, str]:
    have = state["cloud"]["cluster"]["version"]
    return ok(have == target, f"the control plane is at {have}, not {target}")


def pools_at(state: dict, target: str) -> tuple[bool, str]:
    good, why = at_version(state, target)
    if not good:
        return good, why
    behind = [p for p, v in state["cloud"]["pools"].items() if v["version"] != target]
    return ok(not behind, f"node pool(s) {', '.join(behind)} are still on the old version")


# =========================================================================== EKS

def _setup_eks_create(state):
    empty_managed(state, "eks")
    state["files"]["/home/lab/web.yaml"] = web()
    state["files"]["/home/lab/eks.md"] = (
        f"Cluster role: {G.ROLE_PREFIX}eksClusterRole\nNode role: {G.ROLE_PREFIX}eksNodeRole\n"
        "Private subnets: subnet-0a1,subnet-0b2\nRegion: us-east-1\n")


register(
    "k8s-eks-create-deploy",
    title="Create an EKS Cluster and Publish the Shop",
    ticket="The shop team needs an Amazon EKS cluster named shop (Kubernetes 1.37) in us-east-1 with a managed node group named general of "
           "two m5.large nodes, scalable to four. Connect kubectl, deploy web.yaml and check it has an external address. eks.md lists the roles and subnets.",
    setup=_setup_eks_create,
    tasks=[
        ("cluster", "The EKS cluster shop exists", "aws eks create-cluster needs --name, --role-arn and --resources-vpc-config (cat eks.md).",
         lambda s: cluster_is(s, "shop")),
        ("nodes", "The node group general has two m5.large nodes, maximum four",
         "aws eks create-nodegroup with --node-role, --subnets, --scaling-config minSize=..,maxSize=..,desiredSize=.. and --instance-types.",
         lambda s: ok((pool_of(s, "general").get("count"), pool_of(s, "general").get("max"), pool_of(s, "general").get("size")) == (2, 4, "m5.large"),
                      "node group general with desired 2, max 4, m5.large is not there")),
        ("connect", "kubectl is connected to the cluster", "aws eks update-kubeconfig --region us-east-1 --name shop", connected),
        ("serve", "web runs two replicas behind an external address", "kubectl apply -f web.yaml; kubectl get svc -n shop", serving),
    ],
    limitations=[LIMIT],
)

DEV = G.ROLE_PREFIX + "shop-developer"


def _setup_eks_access(state):
    running_cluster(state, "eks", "shop")
    W.apply_yaml(state, web())
    W.ensure_namespace(state, "payments")
    state["cloud"]["caller"] = DEV
    state["files"]["/home/lab/ticket.md"] = f"Developer role: {DEV}\nCluster: shop (us-east-1)\nNamespace: shop\n"


register(
    "k8s-eks-access-entry",
    title="EKS: You Must Be Logged In to the Server (Unauthorized)",
    ticket="A developer's kubectl uses the IAM role shop-developer and every command answers Unauthorized. Grant that role edit rights in the "
           "shop namespace only, using EKS access entries, then scale web to 3 replicas as the developer. ticket.md has the ARN.",
    setup=_setup_eks_access,
    tasks=[
        ("entry", "The role has an access entry", "aws eks create-access-entry --cluster-name shop --principal-arn <role ARN>",
         lambda s: ok(DEV in s["cloud"]["access"], "there is no access entry for the developer role")),
        ("policy", "It may edit the shop namespace only",
         "aws eks associate-access-policy with AmazonEKSEditPolicy and --access-scope type=namespace,namespaces=shop",
         lambda s: ok((s["cloud"]["access"].get(DEV) or {}).get("level") == "edit" and s["cloud"]["access"][DEV].get("namespaces") == ["shop"],
                      "the role needs AmazonEKSEditPolicy scoped to the shop namespace, nothing wider")),
        ("scale", "web runs 3 replicas", "kubectl scale deployment web -n shop --replicas=3",
         lambda s: serving(s, 3)),
    ],
    constraints=[lambda s: ok(s["cloud"]["caller"] == DEV, "the developer must work with their own role, not the admin's")],
    limitations=[LIMIT],
)

CLAIM = """apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: data, namespace: shop}
spec:
  storageClassName: gp3
  accessModes: [ReadWriteOnce]
  resources: {requests: {storage: 10Gi}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: db, namespace: shop, labels: {app: db}}
spec:
  replicas: 1
  selector: {matchLabels: {app: db}}
  template:
    metadata: {labels: {app: db}}
    spec:
      containers:
      - name: db
        image: docker.io/library/nginx:1.25
        volumeMounts: [{name: data, mountPath: /data}]
      volumes: [{name: data, persistentVolumeClaim: {claimName: data}}]
"""

GP3 = """apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata: {name: gp3}
provisioner: ebs.csi.aws.com
volumeBindingMode: WaitForFirstConsumer
parameters: {type: gp3}
"""


def _setup_eks_storage(state):
    running_cluster(state, "eks", "shop")
    W.ensure_namespace(state, "shop")
    state["files"]["/home/lab/gp3.yaml"] = GP3
    W.apply_yaml(state, CLAIM)


register(
    "k8s-eks-ebs-volume",
    title="EKS: The Database Volume Stays Pending",
    ticket="db in shop on the EKS cluster shop never starts: its claim asks for StorageClass gp3 and stays Pending. Provide gp3 EBS volumes "
           "(gp3.yaml is prepared) so the claim binds. Do not change the claim.",
    setup=_setup_eks_storage,
    tasks=[
        ("class", "The gp3 StorageClass exists", "kubectl describe pvc data -n shop; kubectl apply -f gp3.yaml",
         lambda s: ok((obj(s, "StorageClass", "", "gp3") or {}).get("provisioner") == "ebs.csi.aws.com", "there is no gp3 StorageClass for ebs.csi.aws.com")),
        ("driver", "The EBS CSI driver add-on is installed",
         "The provisioner is not part of a new EKS cluster: aws eks create-addon --cluster-name shop --addon-name aws-ebs-csi-driver",
         lambda s: ok(G.EBS_DRIVER in s["cloud"]["addons"], "the aws-ebs-csi-driver add-on is not installed")),
        ("bound", "The claim is Bound and db runs", "kubectl get pvc,pods -n shop",
         lambda s: ok((obj(s, "PersistentVolumeClaim", "shop", "data") or {}).get("status", {}).get("phase") == "Bound" and dep_healthy(s, "shop", "db", 1)[0],
                      "the claim is not Bound or db is not running")),
    ],
    limitations=[LIMIT],
)


def _setup_eks_upgrade(state):
    running_cluster(state, "eks", "shop", "1.36")
    W.apply_yaml(state, web() + "---\napiVersion: policy/v1\nkind: PodDisruptionBudget\nmetadata: {name: web, namespace: shop}\n"
                                "spec: {minAvailable: 2, selector: {matchLabels: {app: web}}}\n")


register(
    "k8s-eks-upgrade",
    title="Upgrade an EKS Cluster Without Forcing Evictions",
    ticket="Move the EKS cluster shop from 1.36 to 1.37: control plane first, then the node group general. web in shop has a "
           "PodDisruptionBudget that must keep protecting it. Do not use --force and do not delete the budget.",
    setup=_setup_eks_upgrade,
    tasks=[
        ("control", "The control plane runs 1.37", "aws eks update-cluster-version --name shop --kubernetes-version 1.37",
         lambda s: at_version(s, "1.37")),
        ("room", "The budget allows one disruption", "A failed node group update says PodEvictionFailure: give web a third replica.",
         lambda s: ok((obj(s, "Deployment", "shop", "web") or {}).get("spec", {}).get("replicas", 0) >= 3, "web still has no spare replica")),
        ("nodes", "The node group runs 1.37", "aws eks update-nodegroup-version --cluster-name shop --nodegroup-name general",
         lambda s: pools_at(s, "1.37")),
        ("serve", "web still serves", "kubectl get pods,svc -n shop",
         lambda s: serving(s, obj(s, "Deployment", "shop", "web")["spec"]["replicas"]) if pools_at(s, "1.37")[0] else (False, "finish the upgrade first")),
    ],
    constraints=[lambda s: unchanged(s, "PodDisruptionBudget", "shop", "web", "the PodDisruptionBudget")],
    limitations=[LIMIT],
)


# =========================================================================== AKS

BATCH = """apiVersion: batch/v1
kind: Job
metadata: {name: report, namespace: default}
spec:
  template:
    spec:
      restartPolicy: Never
      nodeSelector: {workload: batch}
      tolerations: [{key: workload, operator: Equal, value: batch, effect: NoSchedule}]
      containers:
      - name: report
        image: docker.io/library/busybox:1.36
        command: ["sh", "-c", "echo report done"]
"""


def _setup_aks_pool(state):
    empty_managed(state, "aks")
    state["files"]["/home/lab/report.yaml"] = BATCH


register(
    "k8s-aks-create-nodepool",
    title="Create an AKS Cluster with a Tainted Batch Node Pool",
    ticket="Create the AKS cluster orders in resource group rg-shop with two nodes, add a user node pool named batch (2 Standard_D4s_v5 nodes, "
           "label workload=batch, taint workload=batch:NoSchedule), connect kubectl and run report.yaml on that pool.",
    setup=_setup_aks_pool,
    tasks=[
        ("cluster", "The AKS cluster orders exists", "az aks create --resource-group rg-shop --name orders --node-count 2",
         lambda s: cluster_is(s, "orders")),
        ("pool", "The batch pool has 2 labelled and tainted nodes",
         "az aks nodepool add with --cluster-name, --name batch, --node-count, --node-vm-size, --labels and --node-taints.",
         lambda s: ok(pool_of(s, "batch").get("count") == 2 and pool_of(s, "batch").get("labels") == {"workload": "batch"}
                      and pool_of(s, "batch").get("taints") == [{"key": "workload", "value": "batch", "effect": "NoSchedule"}],
                      "the batch pool needs 2 nodes, label workload=batch and taint workload=batch:NoSchedule")),
        ("job", "The report job completes on the batch pool", "az aks get-credentials -g rg-shop -n orders, then kubectl apply -f report.yaml.",
         lambda s: ok(not G.api_error(s) and (obj(s, "Job", "default", "report") or {}).get("status", {}).get("succeeded", 0) >= 1,
                      "the report job has not completed")),
    ],
    limitations=[LIMIT],
)


def _setup_aks_upgrade(state):
    running_cluster(state, "aks", "orders", "1.36", 3, resourceGroup="rg-shop")
    W.apply_yaml(state, web(3))


register(
    "k8s-aks-upgrade",
    title="Upgrade an AKS Cluster and Its Node Pool",
    ticket="The AKS cluster orders (resource group rg-shop) is on 1.36. Upgrade the control plane and the node pool to 1.37 and keep web in shop serving.",
    setup=_setup_aks_upgrade,
    tasks=[
        ("check", "Check which upgrades are offered", "az aks get-upgrades --resource-group rg-shop --name orders",
         lambda s: ok(audit_has(s, ("cloud",), "", "aks get-upgrades"), "look at az aks get-upgrades first")),
        ("upgrade", "Control plane and node pools run 1.37", "az aks upgrade -g rg-shop -n orders --kubernetes-version 1.37 --yes",
         lambda s: pools_at(s, "1.37")),
        ("serve", "web serves on the upgraded nodes", "kubectl get nodes; kubectl get pods -n shop",
         lambda s: serving(s, 3) if pools_at(s, "1.37")[0] else (False, "finish the upgrade first")),
    ],
    limitations=[LIMIT],
)


# =========================================================================== GKE

def _setup_gke_create(state):
    empty_managed(state, "gke")
    state["files"]["/home/lab/web.yaml"] = web(4, cpu="800m")


register(
    "k8s-gke-create-resize",
    title="Create a GKE Cluster and Resize It for Demand",
    ticket="Create the GKE cluster catalog in zone us-central1-a with one e2-medium node, connect kubectl and deploy web.yaml (4 replicas). "
           "Each replica requests 800m of CPU, more than one such node can hold four times, so resize the pool until all four run.",
    setup=_setup_gke_create,
    tasks=[
        ("cluster", "The GKE cluster catalog exists", "gcloud container clusters create catalog --zone us-central1-a --num-nodes 1",
         lambda s: cluster_is(s, "catalog")),
        ("connect", "kubectl is connected", "gcloud container clusters get-credentials catalog --zone us-central1-a", connected),
        ("resize", "The default pool has at least two nodes", "gcloud container clusters resize catalog --node-pool default-pool --num-nodes 2 --zone us-central1-a",
         lambda s: ok(pool_of(s, "default-pool").get("count", 0) >= 2, "the default pool still has one node")),
        ("serve", "All 4 web replicas run behind an external address", "kubectl apply -f web.yaml", lambda s: serving(s, 4)),
    ],
    limitations=[LIMIT],
)

def _setup_gke_autoscale(state):
    running_cluster(state, "gke", "catalog")
    manifest = web(6, cpu="800m")
    W.apply_yaml(state, manifest)
    W._namespace_defaults(state)
    state["files"]["/home/lab/web.yaml"] = manifest


register(
    "k8s-gke-autoscale-pool",
    title="Let the Node Pool Grow by Itself",
    ticket="On the GKE cluster catalog (zone us-central1-a), web in shop runs 6 replicas of 800m CPU each and some stay Pending. Demand varies, "
           "so do not resize by hand: enable autoscaling on default-pool with a minimum of 2 and a maximum of 5 nodes. Keep the replica "
           "count and the CPU request.",
    setup=_setup_gke_autoscale,
    tasks=[
        ("diagnose", "Find why pods are Pending", "kubectl describe pod -n shop", lambda s: ok(audit_has(s, ("describe",), "Pod", "web-"),
                                                                                             "describe a Pending web pod first")),
        ("autoscale", "default-pool autoscales between 2 and 5 nodes",
         "gcloud container clusters update catalog --enable-autoscaling --node-pool default-pool --min-nodes 2 --max-nodes 5 --zone us-central1-a",
         lambda s: ok(pool_of(s, "default-pool").get("autoscale") == {"min": 2, "max": 5}, "autoscaling 2 to 5 is not enabled on default-pool")),
        ("serve", "All 6 replicas run", "kubectl get pods -n shop", lambda s: serving(s, 6)),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", "shop", "web", "the web Deployment")],
    limitations=[LIMIT, "Autoscaling only adds nodes; scale-down is not simulated."],
)

GKE_DEV = "dana@example.com"


def _setup_gke_access(state):
    running_cluster(state, "gke", "catalog")
    W.apply_yaml(state, web())
    state["cloud"]["caller"] = GKE_DEV


register(
    "k8s-gke-iam-access",
    title="GKE: Developer Gets Forbidden on Every Command",
    ticket="dana@example.com is authenticated to the GKE cluster catalog but every kubectl command is Forbidden. Give the user the IAM role that "
           "allows working with Kubernetes objects (not cluster administration) in project demo-project, then restart the web deployment in shop.",
    setup=_setup_gke_access,
    tasks=[
        ("role", "dana has the Kubernetes Engine Developer role",
         "gcloud projects add-iam-policy-binding demo-project --member user:dana@example.com --role roles/container.developer",
         lambda s: ok((s["cloud"]["access"].get(GKE_DEV) or {}).get("level") == "edit", "dana needs roles/container.developer, not admin or viewer")),
        ("restart", "web in shop was restarted", "kubectl rollout restart deployment web -n shop",
         lambda s: ok(audit_has(s, ("rollout-restart",), "Deployment", "web") and serving(s)[0], "restart web and let it become ready")),
    ],
    limitations=[LIMIT, "Project IAM only; Kubernetes RBAC objects do not add permissions for cloud identities in this lab."],
)
