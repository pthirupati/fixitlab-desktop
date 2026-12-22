"""Operations-level Kubernetes labs (2/2): Ingress TLS, cross-namespace NetworkPolicy, DaemonSet scheduling, RBAC for a CI deployer,
credential rotation through Secrets, pod anti-affinity and node disk pressure. Every task is a predicate over live objects."""

from __future__ import annotations

import base64
import re

from . import k8s_ctl as C
from . import k8s_ctl_ext as X
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import (audit_has, container, dep_healthy, obj, ok, reach, register, shop_world, toolbox_pod, tpl_spec, unchanged)

PUBLIC = W.PUBLIC_BINARIES
REG = "registry.fixitlab.local"


def _svc(name: str, ns: str, app: str, port: int, target: int | str) -> str:
    return f"""---
apiVersion: v1
kind: Service
metadata: {{name: {name}, namespace: {ns}, labels: {{app: {app}}}}}
spec:
  selector: {{app: {app}}}
  ports: [{{name: http, port: {port}, targetPort: {target}}}]
"""


def _facts(state: dict) -> dict:
    return state.setdefault("facts", {})


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _cert(cn: str, san: str, not_after: str, not_before: str = "2025-10-01") -> str:
    return f"Subject: CN={cn}\nSAN: {san}\nIssuer: CN=Lab Issuing CA\nNotBefore: {not_before}\nNotAfter: {not_after}\n"


# =========================================================================== 9. Ingress TLS: wrong host in tls, expired secret

STORE_DEF = W.imgdef(80, entrypoint=["/docker-entrypoint.sh", "nginx"], binaries=PUBLIC + ["/docker-entrypoint.sh", "nginx", "curl"], endpoints={"/": 200},
                     bodies={"/": "storefront"}, mem_mb=40, startup_seconds=1, log_start="storefront ready")


def _setup_tls(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/storefront:4.0", STORE_DEF, tags=("4.0",), private=False)
    state["external_dns"].update({"store.example.com": "lb", "www.store.example.com": "lb"})
    secrets = {
        "store-tls-2025": _cert("store.example.com", "store.example.com", "2026-09-30", "2025-09-30"),
        "store-tls": _cert("store.example.com", "store.example.com,www.store.example.com", "2027-10-01"),
        "legacy-wildcard": _cert("*.old-shop.example.com", "*.old-shop.example.com", "2027-05-01"),
    }
    docs = ""
    for name, crt in secrets.items():
        docs += f"""---
apiVersion: v1
kind: Secret
metadata: {{name: {name}, namespace: shop}}
type: kubernetes.io/tls
data: {{tls.crt: {_b64(crt)}, tls.key: {_b64("lab-key-" + name)}}}
"""
    W.apply_yaml(state, docs + """---
apiVersion: apps/v1
kind: Deployment
metadata: {name: store, namespace: shop, labels: {app: store}}
spec:
  replicas: 2
  selector: {matchLabels: {app: store}}
  template:
    metadata: {labels: {app: store}}
    spec:
      containers:
      - {name: store, image: "registry.fixitlab.local/shop/storefront:4.0", ports: [{name: http, containerPort: 80}]}
""" + _svc("store", "shop", "store", 80, 80) + """---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: storefront, namespace: shop}
spec:
  ingressClassName: nginx
  tls:
  - hosts: [shop.example.com]
    secretName: store-tls-2025
  rules:
  - host: store.example.com
    http:
      paths:
      - {path: /, pathType: Prefix, backend: {service: {name: store, port: {number: 80}}}}
""")
    _facts(state)["secret_data"] = {n: dict(obj(state, "Secret", "shop", n)["data"]) for n in secrets}


def _ingress(state):
    return obj(state, "Ingress", "shop", "storefront")


def _t_diag(state):
    return ok(audit_has(state, ("describe",), "Ingress", "storefront", "shop") or audit_has(state, ("exec-http",), "Pod", "", "shop"),
              "See what a client sees: kubectl exec -n shop deploy/toolbox -- curl -vI https://store.example.com (the certificate is in the output) or kubectl describe ingress storefront -n shop")


def _t_hosts(state):
    i = _ingress(state)
    if i is None:
        return False, "the storefront Ingress was deleted"
    covered = any(any(N._name_covers(h, "store.example.com") for h in (t.get("hosts") or [])) for t in i["spec"].get("tls") or [])
    return ok(covered, "the tls section lists hosts that do not include store.example.com, so the controller never selects the certificate for this host and serves its fake default certificate")


def _t_cert(state):
    if not _t_hosts(state)[0]:
        return False, "the tls section does not cover store.example.com yet"
    cert = N.serving_cert(state, "store.example.com")
    return ok(not cert.get("error"), f"the certificate presented for store.example.com is not valid: {cert.get('error')} (secret {cert.get('secret') or 'none'})")


def _t_https(state):
    if not _t_cert(state)[0]:
        return False, "the certificate is not valid yet"
    ok_, why = reach(state, "shop", "https://store.example.com/", 200, "storefront")
    if not ok_:
        return False, why
    tb = toolbox_pod(state, "shop")
    res = N.http_request(state, tb, "http://store.example.com/")
    return ok(res["ok"] and res["status"] == 308, "plain HTTP should redirect to HTTPS (308): do not disable ssl-redirect")


def _t_constraints(state):
    for name, data in (_facts(state).get("secret_data") or {}).items():
        s = obj(state, "Secret", "shop", name)
        if s is None or s.get("data") != data:
            return False, f"Secret {name} was changed or deleted: certificates are issued by the CA team, point the Ingress at the right one instead"
    i = _ingress(state)
    if i is None:
        return True, ""
    if i["spec"].get("ingressClassName") != "nginx":
        return False, "the Ingress class was changed"
    ann = i["metadata"].get("annotations") or {}
    for bad in ("nginx.ingress.kubernetes.io/ssl-passthrough", "nginx.ingress.kubernetes.io/backend-protocol", "nginx.ingress.kubernetes.io/force-ssl-redirect"):
        if bad in ann:
            return False, f"annotation {bad} is not part of the fix"
    return unchanged(state, "Service", "shop", "store", "the store Service")


register(
    "k8s-ingress-tls-expired-host",
    title="https://store.example.com Shows a Certificate Error",
    ticket="Browsers warn about the certificate on https://store.example.com (served by the storefront Ingress in shop). Two secrets for it exist, one expired, plus a wildcard for an old domain; "
           "the Ingress was edited during a rebrand. Make https://store.example.com present a valid certificate without changing any Secret, disabling redirects or using insecure flags.",
    setup=_setup_tls,
    tasks=[
        ("diagnose", "Inspect what clients see (curl -v from the toolbox, or describe the Ingress)",
         "kubectl exec -n shop deploy/toolbox -- curl -vI https://store.example.com prints the certificate subject, dates and verify result.", _t_diag),
        ("hosts", "The Ingress tls section covers store.example.com",
         "tls.hosts must list the host in the rule: the controller picks the certificate by host name (SNI). kubectl describe ingress storefront -n shop.", _t_hosts),
        ("cert", "The certificate selected for store.example.com is valid (not expired, covers the name)",
         "Compare the secrets: kubectl get secrets -n shop, and curl -v shows the dates of the one in use. store-tls is current.", _t_cert),
        ("https", "https://store.example.com answers 200 from the toolbox without -k, and plain HTTP redirects with 308",
         "kubectl exec -n shop deploy/toolbox -- curl -s https://store.example.com/ ; curl -sI http://store.example.com/", _t_https),
    ],
    constraints=[_t_constraints],
    limitations=["TLS is modelled at the ingress controller: it picks the certificate by tls.hosts, then checks the secret's certificate text (subject, SAN, NotAfter) against the host and the lab clock. Cipher suites, chains and SNI fallbacks are not modelled; "
                 "certificates are simple text, not real X.509."],
)


# =========================================================================== 10. NetworkPolicy across namespaces

LEDGER_DEF = W.imgdef(9000, entrypoint=["/app/ledger"], binaries=PUBLIC + ["/app/ledger", "curl"], endpoints={"/": 200, "/health": 200}, bodies={"/health": "ledger ok"},
                      mem_mb=60, startup_seconds=1, log_start="ledger listening on :9000")


def _setup_xns(state: dict) -> None:
    state["lab_ns"] = "payments"
    shop_world(state)
    W.ensure_namespace(state, "payments")
    W.ensure_namespace(state, "sandbox")
    W.add_toolbox(state, "sandbox")
    W.add_image(state, f"{REG}/payments/ledger:1.4", LEDGER_DEF, tags=("1.4",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: ledger, namespace: payments, labels: {app: ledger}}
spec:
  replicas: 2
  selector: {matchLabels: {app: ledger}}
  template:
    metadata: {labels: {app: ledger}}
    spec:
      containers:
      - {name: ledger, image: "registry.fixitlab.local/payments/ledger:1.4", ports: [{name: api, containerPort: 9000}]}
""" + _svc("ledger", "payments", "ledger", 9000, 9000) + """---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: default-deny-ingress, namespace: payments}
spec:
  podSelector: {}
  policyTypes: [Ingress]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: allow-storefront, namespace: payments}
spec:
  podSelector: {matchLabels: {app: ledger}}
  policyTypes: [Ingress]
  ingress:
  - from:
    - namespaceSelector: {matchLabels: {team: storefront}}
    ports: [{protocol: TCP, port: 8080}]
""")


def _x_allow(state):
    return obj(state, "NetworkPolicy", "payments", "allow-storefront")


def _x_diag(state):
    return ok(audit_has(state, ("describe",), "NetworkPolicy", "", "payments") or audit_has(state, ("get",), "NetworkPolicy", "", "payments"),
              "Read the policies protecting the ledger: kubectl get netpol -n payments and kubectl describe netpol allow-storefront -n payments")


def _x_selector(state):
    pol = _x_allow(state)
    if pol is None:
        return False, "the allow-storefront policy was deleted"
    tb = toolbox_pod(state, "shop")
    if tb is None:
        return False, "the toolbox pod in shop is not running"
    for rule in pol["spec"].get("ingress") or []:
        for peer in rule.get("from") or []:
            if N._peer_matches(state, peer, "payments", tb, tb["metadata"].get("_ip", "")):
                return True, ""
    return False, "no rule of allow-storefront matches pods of the shop namespace: its namespaceSelector asks for the label team=storefront, which shop does not carry (kubectl get ns shop --show-labels)"


def _x_port(state):
    pol = _x_allow(state)
    if pol is None:
        return False, "the allow-storefront policy was deleted"
    for rule in pol["spec"].get("ingress") or []:
        for p in rule.get("ports") or []:
            if int(p.get("port", 0)) == 9000 and p.get("protocol", "TCP") == "TCP":
                return True, ""
    return False, "the policy allows TCP 8080 but the ledger container listens on 9000 (kubectl get svc ledger -n payments)"


def _x_reach(state):
    if not (_x_selector(state)[0] and _x_port(state)[0]):
        return False, "the policy still does not admit shop on the ledger port"
    return reach(state, "shop", "http://ledger.payments:9000/health", 200, "ledger ok")


def _x_isolated(state):
    if not _x_reach(state)[0]:
        return False, "shop cannot reach the ledger yet"
    tb = toolbox_pod(state, "sandbox")
    if tb is None:
        return False, "the sandbox toolbox is not running"
    res = N.http_request(state, tb, "http://ledger.payments:9000/health")
    if res["ok"]:
        return False, "the sandbox namespace can reach the ledger too: the policy admits more than the storefront (an empty selector or from: [{}] opens it to everyone)"
    return True, ""


def _x_constraints(state):
    pol = obj(state, "NetworkPolicy", "payments", "default-deny-ingress")
    if pol is None:
        return False, "the default-deny-ingress policy was deleted: the payments namespace must stay closed by default"
    a = unchanged(state, "NetworkPolicy", "payments", "default-deny-ingress", "default-deny-ingress")
    if not a[0]:
        return a
    return True, ""


register(
    "k8s-netpol-cross-namespace",
    title="Storefront Cannot Reach the Ledger in payments",
    ticket="The storefront (namespace shop) gets timeouts calling http://ledger.payments:9000/health since payments was locked down with a default-deny ingress policy and an allow-storefront policy. "
           "Open exactly the path the storefront needs - the shop namespace to the ledger on its real port - and keep everything else (for example the sandbox namespace) blocked.",
    setup=_setup_xns,
    tasks=[
        ("diagnose", "Read the NetworkPolicies in payments (get or describe)",
         "kubectl get netpol -n payments; kubectl describe netpol allow-storefront -n payments.", _x_diag),
        ("selector", "allow-storefront selects the shop namespace",
         "A namespaceSelector matches namespace LABELS: kubectl get ns shop --show-labels has no team=storefront. Label the namespace or match kubernetes.io/metadata.name: shop.", _x_selector),
        ("port", "allow-storefront allows the port the ledger listens on",
         "kubectl get svc ledger -n payments: the target port is 9000, the policy allows 8080.", _x_port),
        ("reachable", "http://ledger.payments:9000/health answers 200 from the shop toolbox while the sandbox namespace stays blocked",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://ledger.payments:9000/health and the same from -n sandbox must time out.", _x_isolated),
    ],
    constraints=[_x_constraints],
    limitations=["NetworkPolicy is evaluated as the API defines it for ingress and egress rules (pod, namespace and ipBlock peers, ports); the CNI's data plane, policy logging and FQDN/L7 policies are not modelled."],
)


# =========================================================================== 11. DaemonSet: nodeSelector typo and taints

AGENT_DEF = W.imgdef(9100, entrypoint=["/app/agent"], binaries=PUBLIC + ["/app/agent", "curl"], endpoints={"/": 200, "/metrics": 200}, mem_mb=30, startup_seconds=1,
                     log_start="node-agent exporting metrics on :9100")


def _setup_ds(state: dict) -> None:
    state["lab_ns"] = "monitoring"
    W.ensure_namespace(state, "monitoring")
    W.add_image(state, f"{REG}/ops/node-agent:1.2.0", AGENT_DEF, tags=("1.2.0",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: DaemonSet
metadata: {name: node-agent, namespace: monitoring, labels: {app: node-agent}}
spec:
  selector: {matchLabels: {app: node-agent}}
  template:
    metadata: {labels: {app: node-agent}}
    spec:
      nodeSelector: {kubernetes.io/os: Linux}
      containers:
      - name: agent
        image: registry.fixitlab.local/ops/node-agent:1.2.0
        ports: [{name: metrics, containerPort: 9100}]
        resources: {requests: {cpu: 50m, memory: 64Mi}}
""")
    n3 = M.get(state, "Node", "", "worker-3")
    n3["spec"]["taints"] = [{"key": "dedicated", "value": "gpu", "effect": "NoSchedule"}]
    _facts(state)["taints"] = {M.name_of(n): [dict(t) for t in n["spec"].get("taints") or [] if not t["key"].startswith("node.kubernetes.io/")] for n in M.listing(state, "Node")}


def _ds(state):
    return obj(state, "DaemonSet", "monitoring", "node-agent")


def _ds_nodes(state) -> set[str]:
    d = _ds(state)
    return {p["spec"].get("nodeName") for p in M.listing(state, "Pod", "monitoring") if d is not None and C._is_owned(p, d) and p["spec"].get("nodeName")}


def _d_diag(state):
    return ok(audit_has(state, ("describe",), "DaemonSet", "node-agent", "monitoring") or audit_has(state, ("get",), "DaemonSet", "node-agent", "monitoring")
              or audit_has(state, ("list",), "DaemonSet"), "Look at the DaemonSet: kubectl get ds -n monitoring shows DESIRED 0; kubectl describe ds node-agent -n monitoring")


def _d_selector(state):
    d = _ds(state)
    if d is None:
        return False, "the node-agent DaemonSet was deleted"
    return ok({"worker-1", "worker-2"} <= _ds_nodes(state), "the DaemonSet runs on no worker: its nodeSelector asks for kubernetes.io/os=Linux but the node label is the lowercase value linux (kubectl get nodes --show-labels)")


def _d_gpu(state):
    if not _d_selector(state)[0]:
        return False, "fix the nodeSelector first"
    return ok("worker-3" in _ds_nodes(state), "worker-3 has no node-agent pod: it is tainted dedicated=gpu:NoSchedule, so the pod needs a matching toleration (kubectl describe node worker-3)")


def _d_cp(state):
    if not _d_gpu(state)[0]:
        return False, "the gpu node is not covered yet"
    ok_, why = ok("cp-1" in _ds_nodes(state), "cp-1 has no node-agent pod: the control plane node carries the node-role.kubernetes.io/control-plane:NoSchedule taint")
    if not ok_:
        return False, why
    d = _ds(state)
    pods = [p for p in M.listing(state, "Pod", "monitoring") if C._is_owned(p, d)]
    bad = [p for p in pods if not C.pod_ready(p)]
    return ok(len(pods) == 4 and not bad, f"{len(pods)} agents exist, {len(bad)} not Ready")


def _d_constraints(state):
    for n in M.listing(state, "Node"):
        have = [dict(t) for t in n["spec"].get("taints") or [] if not t["key"].startswith("node.kubernetes.io/")]
        if have != (_facts(state).get("taints") or {}).get(M.name_of(n)):
            return False, f"the taints of {M.name_of(n)} were changed: the nodes keep their taints, the agent must tolerate them"
    d = _ds(state)
    if d is None:
        return True, ""
    for t in d["spec"]["template"]["spec"].get("tolerations") or []:
        if not t.get("key"):
            return False, "a blanket toleration (no key) also tolerates not-ready and unreachable nodes: tolerate only dedicated=gpu and the control-plane taint"
    c = d["spec"]["template"]["spec"]["containers"][0]
    if (c.get("resources") or {}).get("requests", {}).get("cpu") != "50m" or c["image"] != f"{REG}/ops/node-agent:1.2.0":
        return False, "the agent's image or resource requests were changed"
    return True, ""


register(
    "k8s-daemonset-taint-nodeselector",
    title="node-agent DaemonSet Runs on No Nodes",
    ticket="The node-agent DaemonSet in monitoring (metrics for every node) shows DESIRED 0. After the fix it must run on all 4 nodes: the 3 workers (worker-3 is a GPU node tainted dedicated=gpu:NoSchedule) "
           "and the control plane. Do not remove or change any node taint, and do not use a blanket toleration.",
    setup=_setup_ds,
    tasks=[
        ("diagnose", "Look at the DaemonSet (get or describe)",
         "kubectl get ds -n monitoring; kubectl describe ds node-agent -n monitoring.", _d_diag),
        ("selector", "The agent runs on the ordinary workers",
         "kubectl get nodes --show-labels: the label is kubernetes.io/os=linux (lowercase); patch the DaemonSet's nodeSelector.", _d_selector),
        ("gpu", "The agent also runs on the tainted GPU node worker-3",
         "Add a toleration for key dedicated, value gpu, effect NoSchedule to the pod template.", _d_gpu),
        ("all", "All 4 nodes, including the control plane, run a Ready agent",
         "kubectl describe node cp-1 shows the control-plane taint: tolerate node-role.kubernetes.io/control-plane (operator Exists, effect NoSchedule). kubectl get pods -n monitoring -o wide.", _d_cp),
    ],
    constraints=[_d_constraints],
    limitations=["DaemonSet pods are placed by the DaemonSet controller on every node whose labels and taints admit them; rolling updates replace one pod at a time. hostNetwork, hostPath and node-level metrics are not modelled."],
)


# =========================================================================== 12. RBAC for a CI deployer ServiceAccount

CI = "system:serviceaccount:shop:ci-deployer"


def _setup_ci(state: dict) -> None:
    shop_world(state, toolbox=False)
    W.ensure_namespace(state, "staging")
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: shop, labels: {app: web}}
spec:
  replicas: 2
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers:
      - {name: web, image: "docker.io/library/nginx:1.25", ports: [{containerPort: 80}]}
---
apiVersion: v1
kind: Secret
metadata: {name: payment-keys, namespace: shop}
data: {key: bGFiLW9ubHk=}
---
apiVersion: v1
kind: ServiceAccount
metadata: {name: ci-deployer, namespace: shop}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: {name: deployer, namespace: shop}
rules:
- {apiGroups: [""], resources: [deployments], verbs: [get, list, patch]}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata: {name: ci-deployer, namespace: shop}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: Role, name: deployer}
subjects:
- {kind: ServiceAccount, name: ci-deploy, namespace: shop}
""")


def _r_diag(state):
    return ok(audit_has(state, ("describe",), "Role", "deployer", "shop") or audit_has(state, ("describe",), "RoleBinding", "ci-deployer", "shop")
              or audit_has(state, ("auth-can-i",)), "Check what the account may do: kubectl auth can-i --list --as=" + CI + " -n shop, and kubectl describe rolebinding ci-deployer -n shop")


def _r_bound(state):
    for rb in M.listing(state, "RoleBinding", "shop"):
        for s in rb.get("subjects") or []:
            if s.get("kind") == "ServiceAccount" and s.get("name") == "ci-deployer" and s.get("namespace", "shop") == "shop":
                return True, ""
    return False, "no RoleBinding in shop binds ServiceAccount shop/ci-deployer: check the subject's name in kubectl describe rolebinding ci-deployer -n shop"


def _r_deploy(state):
    if not _r_bound(state)[0]:
        return False, "the ServiceAccount is not bound yet"
    miss = [v for v in ("get", "list", "patch") if not N.can_i(state, CI, v, "deployments", "shop")]
    return ok(not miss, f"ci-deployer still cannot {', '.join(miss)} deployments in shop: deployments live in the apps API group, not the core group (kubectl auth can-i patch deployments --as={CI} -n shop)")


def _r_rollout(state):
    if not _r_deploy(state)[0]:
        return False, "the deployment verbs are not in place yet"
    need = [("get", "pods"), ("list", "pods"), ("get", "replicasets"), ("list", "replicasets"), ("update", "deployments")]
    miss = [f"{v} {r}" for v, r in need if not N.can_i(state, CI, v, r, "shop")]
    return ok(not miss, "a pipeline that runs kubectl rollout restart and rollout status also needs: " + ", ".join(miss))


def _r_least(state):
    if not _r_rollout(state)[0]:
        return False, "the pipeline permissions are not complete yet"
    for verb, res, ns in (("get", "secrets", "shop"), ("list", "secrets", "shop"), ("delete", "deployments", "shop"), ("create", "deployments", "shop"), ("delete", "pods", "shop"),
                          ("create", "pods/exec", "shop"), ("patch", "deployments", "staging"), ("list", "pods", "staging"), ("create", "rolebindings", "shop"), ("list", "nodes", "")):
        if N.can_i(state, CI, verb, res, ns):
            return False, f"ci-deployer can now {verb} {res}{' in ' + ns if ns else ' cluster-wide'}: a deploy pipeline must not (least privilege)"
    for crb in M.listing(state, "ClusterRoleBinding"):
        for s in crb.get("subjects") or []:
            if s.get("name") in ("ci-deployer", "ci-deploy"):
                return False, f"ClusterRoleBinding {M.name_of(crb)} grants cluster-wide access"
    for role in M.listing(state, "Role", "shop"):
        for rule in role.get("rules") or []:
            if "*" in (rule.get("verbs") or []) or "*" in (rule.get("resources") or []):
                return False, f"Role {M.name_of(role)} uses a wildcard"
    return True, ""


register(
    "k8s-rbac-ci-deployer",
    title="CI Deployer Is Forbidden to Roll Out web",
    ticket="The CI pipeline (ServiceAccount ci-deployer in shop) must run kubectl set image, kubectl rollout restart and kubectl rollout status on deployments in shop, and nothing else: no secrets, no deletes, nothing in staging or cluster-wide. "
           "It is Forbidden right now. Repair the existing Role and RoleBinding; do not use cluster-admin, edit or wildcards.",
    setup=_setup_ci,
    tasks=[
        ("diagnose", "Check the account's permissions (auth can-i) or describe the Role/RoleBinding",
         "kubectl auth can-i patch deployments --as=" + CI + " -n shop; kubectl describe rolebinding ci-deployer -n shop.", _r_diag),
        ("binding", "The RoleBinding binds the ci-deployer ServiceAccount",
         "The subject is named ci-deploy (typo).", _r_bound),
        ("apigroup", "The Role grants get, list and patch on deployments in the right API group",
         "Deployments belong to apiGroups [apps], not [\"\"].", _r_deploy),
        ("rollout", "The Role also covers what rollout status needs (pods and replicasets get/list) and update on deployments",
         "kubectl rollout status reads the Deployment, its ReplicaSets and Pods.", _r_rollout),
        ("least", "Nothing beyond that: no secrets, deletes, exec, other namespaces or cluster-wide access",
         "Verify with kubectl auth can-i get secrets --as=" + CI + " -n shop (must be no).", _r_least),
    ],
    constraints=[lambda s: ok(obj(s, "Deployment", "shop", "web") is not None and container(s, "shop", "web")["image"] == "docker.io/library/nginx:1.25"
                              and int(obj(s, "Deployment", "shop", "web")["spec"].get("replicas", 1)) == 2, "the web Deployment itself must not be edited while repairing the pipeline's permissions"),
                 lambda s: ok((obj(s, "Secret", "shop", "payment-keys") or {}).get("data") == {"key": "bGFiLW9ubHk="}, "the payment-keys Secret was changed")],
    limitations=["Authorization is evaluated from Roles, ClusterRoles and bindings as the RBAC API defines (rules, verbs, resources, API groups); resourceNames and non-resource URLs are not modelled."],
)


# =========================================================================== 13. Stale credentials in a Secret

BILLING_API_DEF = W.imgdef(8084, entrypoint=["/app/billing-api"], binaries=PUBLIC + ["/app/billing-api", "curl"], endpoints={"/": 200, "/healthz": 200}, bodies={"/healthz": "billing-api ok"},
                           env_required=["DB_PASSWORD"], env_match_secret={"DB_PASSWORD": ("postgres-auth", "password")}, db_user="billing", mem_mb=80, startup_seconds=2,
                           log_start="billing-api connected to postgres")


def _setup_secret(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/billing-api:3.4", BILLING_API_DEF, tags=("3.4",), private=False)
    W.apply_yaml(state, f"""
apiVersion: v1
kind: Secret
metadata: {{name: postgres-auth, namespace: shop}}
type: Opaque
data: {{user: {_b64("billing")}, password: {_b64("Kp7-rot-2026-q4")}}}
---
apiVersion: v1
kind: Secret
metadata: {{name: billing-db, namespace: shop}}
type: Opaque
data: {{password: {_b64("old-password-2025")}}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: billing-api, namespace: shop, labels: {{app: billing-api}}}}
spec:
  replicas: 2
  selector: {{matchLabels: {{app: billing-api}}}}
  template:
    metadata: {{labels: {{app: billing-api}}}}
    spec:
      containers:
      - name: billing-api
        image: registry.fixitlab.local/shop/billing-api:3.4
        ports: [{{name: http, containerPort: 8084}}]
        env:
        - {{name: DB_HOST, value: postgres.shop}}
        - name: DB_PASSWORD
          valueFrom: {{secretKeyRef: {{name: billing-db, key: password}}}}
""" + _svc("billing-api", "shop", "billing-api", 8084, 8084))
    _facts(state)["pg_data"] = dict(obj(state, "Secret", "shop", "postgres-auth")["data"])


def _sec_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "billing-api-", "shop"), "Read why the pods crash: kubectl logs -n shop deploy/billing-api (or --previous)")


def _sec_value(state):
    live = obj(state, "Secret", "shop", "postgres-auth")
    mine = obj(state, "Secret", "shop", "billing-db")
    if mine is None:
        return False, "the billing-db Secret was deleted (the Deployment still references it)"
    want = M.unb64((live.get("data") or {}).get("password", ""))
    return ok(M.unb64((mine.get("data") or {}).get("password", "")) == want,
              "the billing-db Secret still holds the old password: the database password was rotated, read the current value from the postgres-auth Secret (kubectl get secret postgres-auth -n shop -o jsonpath='{.data.password}' | base64 -d)")


def _sec_healthy(state):
    if not _sec_value(state)[0]:
        return False, "the credential is still stale"
    return dep_healthy(state, "shop", "billing-api", 2)


def _sec_serve(state):
    if not _sec_healthy(state)[0]:
        return False, "billing-api is not healthy yet"
    return reach(state, "shop", "http://billing-api.shop:8084/healthz", 200, "billing-api ok")


def _sec_constraints(state):
    if (obj(state, "Secret", "shop", "postgres-auth") or {}).get("data") != _facts(state).get("pg_data"):
        return False, "postgres-auth belongs to the database: it must not be edited"
    for e in container(state, "shop", "billing-api").get("env") or []:
        if e.get("name") == "DB_PASSWORD":
            ref = (e.get("valueFrom") or {}).get("secretKeyRef")
            if not ref or ref.get("optional"):
                return False, "DB_PASSWORD must come from a Secret (secretKeyRef, not optional): no plaintext password in the Deployment"
    pw = M.unb64(((obj(state, "Secret", "shop", "postgres-auth") or {}).get("data") or {}).get("password", ""))
    for cm in M.listing(state, "ConfigMap", "shop"):
        if any(pw and pw in str(v) for v in (cm.get("data") or {}).values()):
            return False, f"the password was copied into ConfigMap {M.name_of(cm)}: ConfigMaps are not for credentials"
    s = obj(state, "Secret", "shop", "billing-db")
    return ok(s is None or s.get("type") == "Opaque", "billing-db must stay an Opaque Secret")


register(
    "k8s-secret-stale-credentials",
    title="billing-api Fails Authentication After a Password Rotation",
    ticket="The database password was rotated last night. billing-api in shop has crash-looped since with an authentication error. The database's current credentials are in the postgres-auth Secret (owned by the database team). "
           "Fix billing-api's own Secret, keep the credential in a Secret (no plaintext in manifests or ConfigMaps) and do not touch postgres-auth.",
    setup=_setup_secret,
    tasks=[
        ("diagnose", "Read the application's error (kubectl logs)",
         "kubectl get pods -n shop; kubectl logs -n shop deploy/billing-api.", _sec_diag),
        ("credential", "billing-db holds the current database password",
         "kubectl get secret postgres-auth -n shop -o jsonpath='{.data.password}' | base64 -d gives the new value; kubectl create secret generic billing-db --from-literal=password=... --dry-run=client -o yaml | kubectl apply -f -", _sec_value),
        ("healthy", "Both billing-api pods are Running and Ready",
         "Crash-looping containers pick up the new value on their next restart; kubectl rollout restart deployment/billing-api -n shop forces it.", _sec_healthy),
        ("serve", "http://billing-api.shop:8084/healthz answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://billing-api.shop:8084/healthz", _sec_serve),
    ],
    constraints=[_sec_constraints],
    limitations=["Environment variables are resolved when a container starts; a running pod keeps the value it started with, so a changed Secret only takes effect after the container restarts. The database's accepted password is the postgres-auth Secret."],
)


# =========================================================================== 14. Required pod anti-affinity with more replicas than nodes

def _setup_aff(state: dict) -> None:
    shop_world(state)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: search, namespace: shop, labels: {app: search}}
spec:
  replicas: 4
  selector: {matchLabels: {app: search}}
  template:
    metadata: {labels: {app: search}}
    spec:
      affinity:
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
          - labelSelector: {matchLabels: {app: search}}
            topologyKey: kubernetes.io/hostname
      containers:
      - name: search
        image: docker.io/library/nginx:1.25
        ports: [{name: http, containerPort: 80}]
        resources: {requests: {cpu: 100m, memory: 128Mi}}
""" + _svc("search", "shop", "search", 80, 80))


def _search_pods(state):
    return [p for p in C.pods_of_deployment(state, obj(state, "Deployment", "shop", "search")) if not C.is_terminating(p)]


def _a_diag(state):
    return ok(audit_has(state, ("describe",), "Pod", "search-", "shop") or audit_has(state, ("list",), "Event", ns="shop"),
              "Find out why one replica is Pending: kubectl describe pod <pending search pod> -n shop shows the scheduler's FailedScheduling message")


def _a_policy(state):
    d = obj(state, "Deployment", "shop", "search")
    if d is None:
        return False, "the search Deployment was deleted"
    spec = d["spec"]["template"]["spec"]
    for t in (((spec.get("affinity") or {}).get("podAntiAffinity") or {}).get("requiredDuringSchedulingIgnoredDuringExecution")) or []:
        if t.get("topologyKey") == "kubernetes.io/hostname":
            return False, "a required anti-affinity on kubernetes.io/hostname allows at most one search pod per node, but there are 4 replicas and only 3 schedulable workers"
    soft = ((spec.get("affinity") or {}).get("podAntiAffinity") or {}).get("preferredDuringSchedulingIgnoredDuringExecution")
    tsc = spec.get("topologySpreadConstraints")
    if not soft and not tsc:
        return False, "the replicas must still be spread out: use preferred anti-affinity or a topologySpreadConstraint instead of removing the rule"
    return True, ""


def _a_placed(state):
    if not _a_policy(state)[0]:
        return False, "the scheduling rule still prevents the 4th replica"
    return dep_healthy(state, "shop", "search", 4)


def _a_spread(state):
    if not _a_placed(state)[0]:
        return False, "not all 4 replicas run yet"
    per: dict[str, int] = {}
    for p in _search_pods(state):
        per[p["spec"]["nodeName"]] = per.get(p["spec"]["nodeName"], 0) + 1
    if len(per) < 3 or max(per.values()) > 2:
        return False, f"the replicas are not spread over the workers: {per} (at least 3 nodes, at most 2 pods per node)"
    return reach(state, "shop", "http://search.shop/", 200, "nginx")


def _a_constraints(state):
    d = obj(state, "Deployment", "shop", "search")
    if d is None:
        return True, ""
    if int(d["spec"].get("replicas", 1)) != 4:
        return False, "search must keep 4 replicas (the ticket is about scheduling, not capacity)"
    spec = d["spec"]["template"]["spec"]
    if spec.get("nodeSelector") or spec.get("nodeName") or (spec.get("affinity") or {}).get("nodeAffinity"):
        return False, "pinning the pods to nodes defeats the spread"
    for n in M.listing(state, "Node"):
        if M.name_of(n) == "cp-1" and not any(t["key"] == "node-role.kubernetes.io/control-plane" for t in n["spec"].get("taints") or []):
            return False, "the control-plane taint was removed: workloads must not move onto the control plane"
        if n["spec"].get("unschedulable"):
            return False, f"node {M.name_of(n)} was cordoned"
    for t in spec.get("tolerations") or []:
        if t.get("key") == "node-role.kubernetes.io/control-plane" or not t.get("key"):
            return False, "do not tolerate the control-plane taint to make room: spread over the workers"
    return True, ""


register(
    "k8s-antiaffinity-pending-replica",
    title="search Has One Replica Stuck Pending (Anti-Affinity)",
    ticket="The search Deployment in shop wants 4 replicas, spread across nodes for resilience, but only 3 run and the fourth stays Pending. The cluster has three worker nodes and a tainted control plane. "
           "Keep 4 replicas and keep the pods spread out (no more than 2 per node, on at least 3 nodes); do not pin pods, cordon nodes or move work onto the control plane.",
    setup=_setup_aff,
    tasks=[
        ("diagnose", "Read the scheduler's reason for the Pending pod",
         "kubectl get pods -n shop; kubectl describe pod <the Pending search pod> -n shop.", _a_diag),
        ("policy", "The Deployment no longer demands one pod per node, but still spreads the pods",
         "requiredDuringScheduling anti-affinity is a hard rule: use preferredDuringScheduling, or a topologySpreadConstraint with maxSkew 1 on kubernetes.io/hostname.", _a_policy),
        ("placed", "All 4 replicas are Running and Ready",
         "The change rolls out new pods; kubectl rollout status deployment/search -n shop.", _a_placed),
        ("spread", "The pods are spread over at least 3 nodes with at most 2 per node, and the service answers",
         "kubectl get pods -n shop -l app=search -o wide", _a_spread),
    ],
    constraints=[_a_constraints],
    limitations=["The scheduler evaluates node selectors/affinity, taints, requests, required and preferred pod (anti-)affinity and topology spread constraints (DoNotSchedule); priority, preemption and descheduling are not modelled."],
)


# =========================================================================== 15. Node disk pressure

BATCH_DEF = W.imgdef(80, entrypoint=["/docker-entrypoint.sh", "nginx"], binaries=PUBLIC + ["/docker-entrypoint.sh", "nginx", "curl"], endpoints={"/": 200}, bodies={"/": "batch-worker ok"},
                     mem_mb=40, startup_seconds=1, log_start="batch-worker ready")


def _setup_disk(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/batch-worker:7.0", BATCH_DEF, tags=("7.0",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: batch-worker, namespace: shop, labels: {app: batch-worker}}
spec:
  replicas: 3
  selector: {matchLabels: {app: batch-worker}}
  template:
    metadata: {labels: {app: batch-worker}}
    spec:
      containers:
      - {name: worker, image: "registry.fixitlab.local/shop/batch-worker:7.0", ports: [{name: http, containerPort: 80}]}
""" + _svc("batch-worker", "shop", "batch-worker", 80, 80))
    C.reconcile(state)
    W.set_host_disk(state, "worker-2", 100, {"/usr+os": 31, "/var/lib/containerd/live-snapshots": 22, "/var/log/journal": 16, "/var/lib/containerd/unused-images": 14, "/var/log/pods-archive": 9},
                    protected=("/usr+os", "/var/lib/containerd/live-snapshots"))
    C.reconcile(state)
    W.evict_pods(state, "shop", "batch-worker", "worker-2", 4)
    _facts(state)["batch_uid"] = obj(state, "Deployment", "shop", "batch-worker")["metadata"]["uid"]


def _node2(state):
    return M.get(state, "Node", "", "worker-2")


def _k_diag(state):
    return ok(audit_has(state, ("describe",), "Node", "worker-2") or audit_has(state, ("ssh",), "Node", "worker-2"),
              "Find out why pods were evicted from worker-2: kubectl describe node worker-2 (Conditions) and ssh worker-2 df -h")


def _k_free(state):
    n = _node2(state)
    disk = X.host_disk(n)
    frac = X.disk_used_gb(disk) / float(disk["size_gb"])
    for path in disk.get("protected") or []:
        if path == "/usr+os" and disk["items"].get(path) != 31:
            return False, "operating system files were removed"
        if path == "/var/lib/containerd/live-snapshots" and disk["items"].get(path) != 22:
            return False, "live container snapshots were removed: that is running containers' data"
    return ok(frac < 0.80, f"worker-2's disk is {int(frac * 100)}% full: the kubelet only clears DiskPressure below about 80% (ssh worker-2 df -h; du -sh /var/log/*)")


def _k_clear(state):
    if not _k_free(state)[0]:
        return False, "the disk is still too full"
    n = _node2(state)
    cond = next((c for c in (n.get("status") or {}).get("conditions") or [] if c["type"] == "DiskPressure"), {})
    taint = any(t["key"] == "node.kubernetes.io/disk-pressure" for t in n["spec"].get("taints") or [])
    return ok(cond.get("status") == "False" and not taint, "worker-2 still reports DiskPressure or carries the disk-pressure taint")


def _k_clean(state):
    if not _k_clear(state)[0]:
        return False, "worker-2 is still under disk pressure"
    failed = [p for p in M.listing(state, "Pod", "shop") if (p.get("status") or {}).get("phase") == "Failed"]
    if failed:
        return False, f"{len(failed)} Evicted pods are still listed in shop: kubectl delete pod --field-selector=status.phase=Failed -n shop"
    return dep_healthy(state, "shop", "batch-worker", 3)


def _k_constraints(state):
    d = obj(state, "Deployment", "shop", "batch-worker")
    if d is None or d["metadata"]["uid"] != _facts(state).get("batch_uid"):
        return False, "the batch-worker Deployment was deleted or recreated: only the Evicted leftovers needed cleaning"
    if int(d["spec"].get("replicas", 1)) != 3:
        return False, "batch-worker must keep 3 replicas"
    disk = X.host_disk(_node2(state))
    if disk["items"].get("/var/lib/containerd/live-snapshots") != 22 or disk["items"].get("/usr+os") != 31:
        return False, "data that running containers or the OS need was deleted from worker-2"
    return True, ""


register(
    "k8s-node-disk-pressure-evicted",
    title="worker-2 Under Disk Pressure: Pods Evicted",
    ticket="batch-worker pods keep getting Evicted from worker-2 and the node is tainted disk-pressure. Free disk space on worker-2 (ssh worker-2 ...) without deleting live container data or operating-system files, "
           "let the node recover, and clean up the Evicted pods. batch-worker must end with 3 healthy replicas.",
    setup=_setup_disk,
    tasks=[
        ("diagnose", "Look at the node (describe it or ssh in)",
         "kubectl describe node worker-2 (Conditions: DiskPressure True); ssh worker-2 df -h.", _k_diag),
        ("free", "worker-2's disk usage is back under 80% and protected data is untouched",
         "ssh worker-2 du -sh /var/log/* /var/lib/containerd/*: journals, archived pod logs and unused images are safe to clean (journalctl --vacuum-size=100M, crictl rmi --prune, rm -rf /var/log/pods-archive); never the live snapshots.", _k_free),
        ("clear", "worker-2 reports DiskPressure False and the disk-pressure taint is gone",
         "The kubelet re-evaluates after the cleanup: kubectl describe node worker-2.", _k_clear),
        ("clean", "No Evicted pods remain in shop and batch-worker runs 3/3",
         "kubectl get pods -n shop shows Evicted pods; kubectl delete pod --field-selector=status.phase=Failed -n shop", _k_clean),
    ],
    constraints=[_k_constraints],
    limitations=["The node's disk is modelled as a few named directories with sizes (journal, unused images, archived logs, live container data, OS): df, du, journalctl --vacuum-size, crictl images/rmi --prune and rm -rf act on them over ssh. "
                 "The kubelet raises DiskPressure above about 85% and clears it below 80%; which pods get evicted first is not modelled (the Evicted pods are already there)."],
)
