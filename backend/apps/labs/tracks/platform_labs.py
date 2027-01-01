"""Platform tracks: Cilium and Hubble, cluster add-ons (KEDA, Velero, Karpenter, Crossplane), OpenShift `oc` and CI pipelines."""
from __future__ import annotations

import yaml

from .kit import command, fail, install, mk, ok, opt, put, read, world


def _write(path: str, doc: str) -> str:
    return "printf '%s\\n' " + " ".join("'" + x.replace("'", "'\\''") + "'" for x in doc.split("\n")) + f" > {path}"


def _yaml(text: str) -> dict:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return {}
    return doc if isinstance(doc, dict) else {}


# --------------------------------------------------------------------------- Cilium and Hubble
CILIUM_LIMITS = ["cilium, hubble and `kubectl apply/delete` of CiliumNetworkPolicy are modelled: ingress and egress rules by app label "
                 "and port, and DNS egress.  No packets are sent and no eBPF is loaded."]


def _labels(selector: dict) -> str:
    return (selector or {}).get("matchLabels", {}).get("app", "")


def _allowed(policies: dict, src: str, dst: str, port: int) -> bool:
    def ports(rule):
        return [int(p.get("port", 0)) for block in rule.get("toPorts", []) for p in block.get("ports", [])]

    for direction, me, other, field in (("egress", src, dst, "toEndpoints"), ("ingress", dst, src, "fromEndpoints")):
        mine = [p for p in policies.values() if direction in p and _labels(p.get("endpointSelector")) in (me, "")]
        if mine and not any(other in [_labels(e) for e in r.get(field, [])] and (not ports(r) or port in ports(r))
                            for p in mine for r in p[direction] or []):
            return False
    return True


def _cilium(state, policies: dict, flows: list, agent_ok: bool = True):
    install(state, "cilium", {"policies": policies, "flows": flows, "agent": agent_ok, "kernel_bpf": True}, bins=("cilium", "hubble", "kubectl"))


@command("hubble", "cilium")
def hubble(state, w, a):
    if a[:1] != ["observe"]:
        return fail("hubble: use observe [--verdict DROPPED]")
    want = opt(a, "--verdict").upper()
    out = []
    for src, dst, port in w["flows"]:
        verdict = "FORWARDED" if w["agent"] and _allowed(w["policies"], src, dst, port) else "DROPPED"
        if not want or verdict == want:
            out.append(f"shop/{src} -> shop/{dst}:{port} to-endpoint {verdict}{' (Policy denied)' if verdict == 'DROPPED' else ''}")
    return ok("\n".join(out) or "no flows match")


@command("cilium", "cilium")
def cilium(state, w, a):
    if a[:1] == ["status"]:
        return ok("Cilium: OK\nOperator: OK\nHubble Relay: OK") if w["agent"] else fail("Cilium: 1 errors\ncilium-agent on node-2: CrashLoopBackOff")
    if a[:1] == ["restart"]:
        w["agent"] = w["kernel_bpf"]
        return ok("daemonset.apps/cilium restarted")
    return fail("cilium: use status or restart")


@command("kubectl", "cilium")
def cilium_kubectl(state, w, a):
    if a[:2] in (["get", "cnp"], ["get", "ciliumnetworkpolicy"]):
        return ok(yaml.safe_dump(w["policies"]) if w["policies"] else "No resources found")
    if a[:2] == ["apply", "-f"] and len(a) == 3:
        doc = _yaml(read(state, a[2]))
        if doc.get("kind") != "CiliumNetworkPolicy" or not isinstance(doc.get("spec"), dict) or not doc.get("metadata", {}).get("name"):
            return fail(f"error: {a[2]} is not a CiliumNetworkPolicy")
        w["policies"][doc["metadata"]["name"]] = doc["spec"]
        return ok(f"ciliumnetworkpolicy.cilium.io/{doc['metadata']['name']} configured")
    if a[:2] in (["delete", "cnp"], ["delete", "ciliumnetworkpolicy"]) and len(a) == 3 and a[2] in w["policies"]:
        del w["policies"][a[2]]
        return ok(f"{a[2]} deleted")
    return fail("kubectl: here only get cnp, apply -f FILE and delete cnp NAME are available")


def _cnp(name: str, app: str, direction: str, peer: str, port: int) -> str:
    field = "fromEndpoints" if direction == "ingress" else "toEndpoints"
    return (f"apiVersion: cilium.io/v2\nkind: CiliumNetworkPolicy\nmetadata:\n  name: {name}\nspec:\n  endpointSelector:\n"
            f"    matchLabels:\n      app: {app}\n  {direction}:\n    - {field}:\n        - matchLabels:\n            app: {peer}\n"
            f"      toPorts:\n        - ports:\n            - port: \"{port}\"")


def _cilium_lab(slug, title, ticket, broken, good, weak, want: list, deny: list, hints):
    """`want` flows must pass and `deny` flows must stay blocked."""
    def flows(s, items):
        w = world(s, "cilium")
        return [_allowed(w["policies"], *f) for f in items]

    def setup(state):
        _cilium(state, {"guard": _yaml(broken)["spec"]}, want + deny)
        put(state, "/root/policy.yaml", broken)

    mk("cilium", slug, "medium", title, ticket=ticket + " The policy is in /root/policy.yaml.",
       symptom="Hubble reports policy drops for traffic that should work.",
       hints=[*hints, _write("/root/policy.yaml", good) + "; kubectl apply -f /root/policy.yaml"], setup=setup,
       tasks=[("The first required flow is forwarded", lambda s: (flows(s, want)[0], "still dropped")),
              ("Every required flow is forwarded", lambda s: (all(flows(s, want)), "a required flow is dropped")),
              ("A policy is still in force for the workload", lambda s: (all(flows(s, want)) and bool(world(s, "cilium")["policies"]), "no policy or flows dropped"))],
       keep=("Traffic that must be blocked stays blocked", lambda s: (not any(flows(s, deny)), "an unwanted flow is now allowed")),
       fix=[_write("/root/policy.yaml", good), "kubectl apply -f /root/policy.yaml", "hubble observe --verdict DROPPED"],
       partial=[[_write("/root/policy.yaml", weak), "kubectl apply -f /root/policy.yaml"], [_write("/root/policy.yaml", good)]],
       damage=[["kubectl delete cnp guard"]], limits=CILIUM_LIMITS, learn=["CiliumNetworkPolicy", "Reading Hubble drops"])


_cilium_lab("cil-ingress-wrong-label", "Frontend Cannot Reach the API", "Only the frontend may call the api, on 8080.",
            _cnp("guard", "api", "ingress", "front-end", 8080), _cnp("guard", "api", "ingress", "frontend", 8080), _cnp("guard", "api", "ingress", "frontend", 80),
            [("frontend", "api", 8080)], [("batch", "api", 8080)],
            ["`hubble observe --verdict DROPPED`. The dropped flows name the source and destination pods.", "Compare the selector labels with the pod names.", "The label is app=frontend. Compare it with the label that the policy selects today.", "Keep port 8080. Only the source selector needs to change."])
_cilium_lab("cil-wrong-port", "API Cannot Reach the Database", "Only api may reach db, on 5432.",
            _cnp("guard", "db", "ingress", "api", 3306), _cnp("guard", "db", "ingress", "api", 5432), _cnp("guard", "db", "ingress", "web", 5432),
            [("api", "db", 5432)], [("web", "db", 5432), ("api", "db", 22)],
            ["Check the destination port in the drops.", "PostgreSQL listens on 5432. Compare that with the port that the policy allows.", "Do not remove toPorts. Without it every port on the database would be open.", "Allow api on 5432 only. No other workload should gain access."])
_cilium_lab("cil-egress-dns", "Egress Lockdown Broke Name Lookups",
            "The worker may talk to queue:5672 only, but it also needs DNS (kube-dns:53), which the new egress policy forgot.",
            _cnp("guard", "worker", "egress", "queue", 5672),
            _cnp("guard", "worker", "egress", "queue", 5672) + "\n    - toEndpoints:\n        - matchLabels:\n            app: kube-dns\n      toPorts:\n        - ports:\n            - port: \"53\"",
            _cnp("guard", "worker", "egress", "kube-dns", 53),
            [("worker", "kube-dns", 53), ("worker", "queue", 5672)], [("worker", "internet", 443)],
            ["`hubble observe` shows which flow drops.", "Egress policies deny everything not listed.", "Add a second egress rule. Without name lookups the allowed destination cannot be reached.", "kube-dns, port 53. Allow both the selector and the port in the same rule."])

# --------------------------------------------------------------------------- Cluster add-ons
ADDON_LIMITS = ["`kubectl apply/get` for ScaledObject, NodePool, Claim and CustomResourceDefinition objects and the velero CLI are "
                "modelled; controllers react at once and no cloud resources are created."]


def _addons(state, objects: dict, extra=None, files=None):
    install(state, "addons", {"objects": objects, "crds": ["scaledobjects", "nodepools", "databaseclaims"], "backups": {}, "schedules": {},
                              "namespaces": {"shop": {"orders": 40}}, **(extra or {})}, files, bins=("kubectl", "velero"))


PLURAL = {"ScaledObject": "scaledobjects", "NodePool": "nodepools", "DatabaseClaim": "databaseclaims"}


@command("kubectl", "addons")
def addons_kubectl(state, w, a):
    if a[:2] == ["get", "crd"]:
        return ok("\n".join(w["crds"]))
    if a[:1] == ["get"] and len(a) >= 2:
        kind = a[1]
        if kind not in w["crds"]:
            return fail(f"error: the server doesn't have a resource type \"{kind}\"")
        return ok(yaml.safe_dump({k.split("/")[1]: v for k, v in w["objects"].items() if k.startswith(kind + "/")}) or "No resources found")
    if a[:2] == ["delete", "namespace"] and len(a) == 3:
        w["namespaces"].pop(a[2], None)
        return ok(f"namespace \"{a[2]}\" deleted")
    if a[:2] == ["apply", "-f"] and len(a) == 3:
        doc = _yaml(read(state, a[2]))
        kind, name = doc.get("kind"), doc.get("metadata", {}).get("name")
        if kind == "CustomResourceDefinition" and name:
            plural = name.split(".")[0]
            if plural not in w["crds"]:
                w["crds"].append(plural)
            return ok(f"customresourcedefinition/{name} created")
        plural = PLURAL.get(kind)
        if not plural or not name:
            return fail(f"error: cannot apply {a[2]}")
        if plural not in w["crds"]:
            return fail(f"error: resource mapping not found for name \"{name}\": ensure CRDs are installed first")
        w["objects"][f"{plural}/{name}"] = doc.get("spec", {})
        return ok(f"{plural}/{name} configured")
    return fail("kubectl: here only get, apply -f and delete namespace are available")


@command("velero", "addons")
def velero(state, w, a):
    if a[:2] == ["backup", "create"] and len(a) > 2:
        ns = opt(a, "--include-namespaces")
        if ns not in w["namespaces"]:
            return fail(f"An error occurred: namespace {ns!r} not found")
        w["backups"][a[2]] = {ns: dict(w["namespaces"][ns])}
        return ok(f"Backup request \"{a[2]}\" submitted successfully.")
    if a[:2] == ["backup", "get"]:
        return ok("\n".join(f"{k}\tCompleted\t{','.join(v)}" for k, v in w["backups"].items()) or "No resources found")
    if a[:2] == ["restore", "create"]:
        name = opt(a, "--from-backup")
        if name not in w["backups"]:
            return fail(f"An error occurred: backup {name!r} not found")
        w["namespaces"].update({k: dict(v) for k, v in w["backups"][name].items()})
        return ok("Restore request submitted successfully.")
    if a[:2] == ["schedule", "create"] and len(a) > 2:
        cron, ns = opt(a, "--schedule"), opt(a, "--include-namespaces")
        if len(cron.split()) != 5:
            return fail("An error occurred: invalid cron expression")
        w["schedules"][a[2]] = {"cron": cron, "ns": ns, "ttl": opt(a, "--ttl", "720h")}
        return ok(f"Schedule \"{a[2]}\" created successfully.")
    return fail("velero: use backup create|get, restore create, schedule create")


def _ad(s):
    return world(s, "addons")


def _obj(s, key):
    return _ad(s)["objects"].get(key, {})


def _scaler(lag: int, maximum: int, topic: str) -> str:
    return (f"apiVersion: keda.sh/v1alpha1\nkind: ScaledObject\nmetadata:\n  name: worker\nspec:\n  scaleTargetRef:\n    name: worker\n"
            f"  minReplicaCount: 0\n  maxReplicaCount: {maximum}\n  triggers:\n    - type: kafka\n      metadata:\n        topic: {topic}\n"
            f"        lagThreshold: \"{lag}\"")


def _trigger(s):
    return (_obj(s, "scaledobjects/worker").get("triggers") or [{}])[0].get("metadata", {})


def _keda_setup(state):
    _addons(state, {"scaledobjects/worker": _yaml(_scaler(100000, 1, "order"))["spec"]}, files={"/root/scaler.yaml": _scaler(100000, 1, "order")})


mk("cluster-addons", "addon-keda-not-scaling", "medium", "KEDA Never Scales the Worker",
   ticket="Workers stay at one pod while the 'orders' topic has a large backlog. Scale up to at most 10 at a lag of 100 per pod, and down to zero when idle.",
   symptom="Backlog grows, replicas stay at 1.",
   hints=["`kubectl get scaledobjects`. Describe the object and read its conditions.", "Check the topic name. The scaler must watch the topic that actually has the backlog.", "maxReplicaCount caps the pods and lagThreshold is per pod.",
          "Edit /root/scaler.yaml and apply it. Then watch the replica count follow the queue.", _write("/root/scaler.yaml", _scaler(100, 10, "orders")) + "; kubectl apply -f /root/scaler.yaml"],
   setup=_keda_setup,
   tasks=[("It watches the orders topic", lambda s: (_trigger(s).get("topic") == "orders", "wrong topic")),
          ("It may scale to 10 pods", lambda s: (_obj(s, "scaledobjects/worker").get("maxReplicaCount") == 10, "maxReplicaCount is not 10")),
          ("The lag threshold is 100", lambda s: (str(_trigger(s).get("lagThreshold")) == "100", "lagThreshold is not 100"))],
   keep=("It still scales to zero", lambda s: (_obj(s, "scaledobjects/worker").get("minReplicaCount") == 0, "minReplicaCount changed")),
   fix=[_write("/root/scaler.yaml", _scaler(100, 10, "orders")), "kubectl apply -f /root/scaler.yaml"],
   partial=[[_write("/root/scaler.yaml", _scaler(100, 10, "orders"))]],
   damage=[[_write("/root/scaler.yaml", _scaler(100, 10, "orders").replace("minReplicaCount: 0", "minReplicaCount: 5")), "kubectl apply -f /root/scaler.yaml"]],
   limits=ADDON_LIMITS, learn=["KEDA triggers"])


def _velero_setup(state):
    _addons(state, {}, {"backups": {"nightly-1": {"shop": {"orders": 40}}}, "namespaces": {"billing": {"invoices": 7}}})


mk("cluster-addons", "addon-velero-restore", "medium", "The shop Namespace Was Deleted",
   ticket="Someone deleted namespace shop. Restore it from backup, then schedule a daily backup at 02:00 kept for 30 days (720h).",
   symptom="namespaces \"shop\" not found.",
   hints=["`velero backup get`. Find the newest completed backup that holds the deleted namespace.", "velero restore create --from-backup NAME", "Backups that nobody scheduled stop being taken.",
          "velero schedule create NAME --schedule \"0 2 * * *\" --include-namespaces shop --ttl 720h",
          "velero restore create --from-backup nightly-1; velero schedule create shop-daily --schedule '0 2 * * *' --include-namespaces shop --ttl 720h"],
   setup=_velero_setup,
   tasks=[("shop is back with its data", lambda s: (_ad(s)["namespaces"].get("shop") == {"orders": 40}, "shop is missing")),
          ("A daily 02:00 schedule covers shop", lambda s: (any(v["ns"] == "shop" and v["cron"] == "0 2 * * *" for v in _ad(s)["schedules"].values()), "no schedule")),
          ("Backups are kept 30 days", lambda s: (any(v["ns"] == "shop" and v["ttl"] == "720h" for v in _ad(s)["schedules"].values()), "no 720h schedule"))],
   keep=("billing is untouched", lambda s: (_ad(s)["namespaces"].get("billing") == {"invoices": 7}, "billing changed")),
   fix=["velero restore create --from-backup nightly-1",
        "velero schedule create shop-daily --schedule '0 2 * * *' --include-namespaces shop --ttl 720h"],
   partial=[["velero restore create --from-backup nightly-1"]], damage=[["kubectl delete namespace billing"]], limits=ADDON_LIMITS,
   learn=["Velero restore and schedules"])


def _pool(cpu: int, types: str) -> str:
    return (f"apiVersion: karpenter.sh/v1\nkind: NodePool\nmetadata:\n  name: default\nspec:\n  limits:\n    cpu: {cpu}\n"
            f"  capacityTypes: [{types}]\n  consolidationPolicy: WhenEmptyOrUnderutilized")


def _karpenter_setup(state):
    _addons(state, {"nodepools/default": _yaml(_pool(8, "spot"))["spec"]}, files={"/root/nodepool.yaml": _pool(8, "spot")})


mk("cluster-addons", "addon-karpenter-limit", "easy", "Pods Stay Pending Although Karpenter Is Running",
   ticket="The release needs about 64 CPUs. Allow the pool up to 100, and let it fall back to on-demand when there is no spot capacity.",
   symptom="Pending pods: nodepool limit exceeded.",
   hints=["`kubectl get nodepools`. Then describe the pool and the pending pod to see what blocks it.", "The CPU limit is 8. Pods stay pending once the pool has reached it.", "Only spot capacity is allowed. Check whether spot alone can meet the request.", "Set limits.cpu and capacityTypes. Change only those two settings on the pool.",
          _write("/root/nodepool.yaml", _pool(100, "spot, on-demand")) + "; kubectl apply -f /root/nodepool.yaml"],
   setup=_karpenter_setup,
   tasks=[("The pool allows the release", lambda s: (int(_obj(s, "nodepools/default").get("limits", {}).get("cpu", 0)) >= 64, "limit too low")),
          ("On-demand fallback is allowed", lambda s: ("on-demand" in _obj(s, "nodepools/default").get("capacityTypes", []), "spot only")),
          ("The limit stays bounded at 100", lambda s: (int(_obj(s, "nodepools/default").get("limits", {}).get("cpu", 0)) == 100, "limit is not 100"))],
   keep=("Spot and consolidation stay on", lambda s: ("spot" in _obj(s, "nodepools/default").get("capacityTypes", [])
                                                     and _obj(s, "nodepools/default").get("consolidationPolicy") == "WhenEmptyOrUnderutilized",
                                                     "spot or consolidation was removed")),
   fix=[_write("/root/nodepool.yaml", _pool(100, "spot, on-demand")), "kubectl apply -f /root/nodepool.yaml"],
   partial=[[_write("/root/nodepool.yaml", _pool(100, "spot, on-demand"))]],
   damage=[[_write("/root/nodepool.yaml", _pool(100, "on-demand")), "kubectl apply -f /root/nodepool.yaml"]], limits=ADDON_LIMITS, learn=["NodePool limits"])

CRD = "apiVersion: apiextensions.k8s.io/v1\nkind: CustomResourceDefinition\nmetadata:\n  name: databaseclaims.platform.corp"
CLAIM = "apiVersion: platform.corp/v1\nkind: DatabaseClaim\nmetadata:\n  name: orders-db\nspec:\n  size: small\n  deletionPolicy: Orphan"


def _crossplane_setup(state):
    _addons(state, {}, {"crds": ["scaledobjects", "nodepools"]}, {"/root/crd.yaml": CRD, "/root/claim.yaml": CLAIM.replace("Orphan", "Delete")})


mk("cluster-addons", "addon-crd-missing-claim", "medium", "The Database Claim Cannot Be Applied",
   ticket="Crossplane's claim CRD was never installed on the new cluster. Install it (/root/crd.yaml), then apply /root/claim.yaml. The "
          "database must survive deletion of the claim (deletionPolicy Orphan).",
   symptom="resource mapping not found ... ensure CRDs are installed first.",
   hints=["`kubectl get crd`. Check whether the kind that the claim uses is registered at all.", "Apply the CRD before the claim. The API server rejects a kind it has not been taught yet.", "Read the claim before applying it. Its apiVersion and kind must match what the definition serves.", "deletionPolicy Delete removes the data with the claim.",
          "kubectl apply -f /root/crd.yaml; sed -i 's/Delete/Orphan/' /root/claim.yaml; kubectl apply -f /root/claim.yaml"],
   setup=_crossplane_setup,
   tasks=[("The claim type exists", lambda s: ("databaseclaims" in _ad(s)["crds"], "CRD missing")),
          ("The claim exists", lambda s: (bool(_obj(s, "databaseclaims/orders-db")), "no claim")),
          ("The database is orphaned, not deleted, with the claim", lambda s: (_obj(s, "databaseclaims/orders-db").get("deletionPolicy") == "Orphan", "not Orphan"))],
   keep=("The claim keeps its size", lambda s: (_obj(s, "databaseclaims/orders-db").get("size", "small") == "small", "size changed")),
   fix=["kubectl apply -f /root/crd.yaml", "sed -i 's/Delete/Orphan/' /root/claim.yaml", "kubectl apply -f /root/claim.yaml"],
   partial=[["kubectl apply -f /root/crd.yaml", "kubectl apply -f /root/claim.yaml"]],
   damage=[["sed -i 's/small/large/' /root/claim.yaml", "kubectl apply -f /root/claim.yaml"]], limits=ADDON_LIMITS, learn=["CRDs and claims"])

# --------------------------------------------------------------------------- OpenShift
OC_LIMITS = ["oc is modelled for get pods/route, logs, adm policy, set resources, set env, expose, scale and rollout undo on a small project."]


def _oc(state, extra=None):
    install(state, "oc", {"scc": {}, "memory": "256Mi", "routes": {}, "replicas": 2, "quota": 4, "env": {"DB_HOST": "db"}, "revision": 1, "image": "web:1",
                          "needs_root_uid": False, **(extra or {})}, bins=("oc",))


def _pod_state(w):
    if w["needs_root_uid"] and "anyuid" not in w["scc"].get("web", []):
        return "CrashLoopBackOff", "permission denied: container expects to run as uid 1001"
    if w["memory"] == "64Mi":
        return "OOMKilled", "Killed: out of memory"
    if w["image"] != "web:1" or w["env"].get("DB_HOST") != "db":
        return "CrashLoopBackOff", "cannot connect to database"
    return "Running", "listening on 8080"


@command("oc", "oc")
def oc(state, w, a):
    status, log = _pod_state(w)
    if a[:2] == ["get", "pods"]:
        return ok("NAME\tSTATUS\n" + "\n".join(f"web-{w['revision']}-{i}\t{status}" for i in range(min(w['replicas'], w['quota'])))
                  + (f"\nexceeded quota: pods={w['quota']}" if w["replicas"] > w["quota"] else ""))
    if a[:1] == ["logs"]:
        return ok(log)
    if a[:4] == ["adm", "policy", "add-scc-to-user", "anyuid"] and "-z" in a:
        w["scc"].setdefault(opt(a, "-z"), []).append("anyuid")
        return ok("clusterrole.rbac.authorization.k8s.io/system:openshift:scc:anyuid added")
    if a[:4] == ["adm", "policy", "add-scc-to-user", "privileged"] and "-z" in a:
        w["scc"].setdefault(opt(a, "-z"), []).append("privileged")
        return ok("privileged added")
    if a[:2] == ["set", "resources"] and opt(a, "--limits").startswith("memory="):
        w["memory"] = opt(a, "--limits").split("=")[1]
        return ok("deployment.apps/web resource requirements updated")
    if a[:2] == ["set", "env"] and "=" in a[-1]:
        k, v = a[-1].split("=", 1)
        w["env"][k] = v
        return ok("deployment.apps/web updated")
    if a[:1] == ["expose"]:
        w["routes"]["web"] = {"tls": ""}
        return ok("route.route.openshift.io/web exposed")
    if a[:3] == ["create", "route", "edge"]:
        w["routes"]["web"] = {"tls": "edge"}
        return ok("route.route.openshift.io/web created")
    if a[:2] == ["get", "route"]:
        return ok("\n".join(f"{n}\t{n}-shop.apps.corp\ttls={r['tls'] or 'none'}" for n, r in w["routes"].items()) or "No resources found")
    if a[:1] == ["scale"] and opt(a, "--replicas").isdigit():
        w["replicas"] = int(opt(a, "--replicas"))
        return ok("deployment.apps/web scaled")
    if a[:2] == ["rollout", "undo"]:
        w.update(image="web:1", revision=w["revision"] + 1)
        return ok("deployment.apps/web rolled back")
    if a[:2] == ["delete", "project"]:
        w.update(replicas=0, routes={})
        return ok("project deleted")
    return fail("oc: that command is not available in this lab")


def _o(s):
    return world(s, "oc")


def _running(s):
    return _pod_state(_o(s))[0] == "Running"


def _least(s):
    return "privileged" not in _o(s)["scc"].get("web", []) and _o(s)["replicas"] >= 2, "privileged SCC granted or replicas reduced"


def _oc_lab(slug, title, ticket, extra, hints, tasks, fix, partial, damage, symptom):
    mk("openshift", slug, "medium", title, ticket=ticket, symptom=symptom, hints=hints, setup=lambda state: _oc(state, extra), tasks=tasks,
       keep=("No privileged SCC, and at least two replicas", _least), fix=fix, partial=partial, damage=damage, limits=OC_LIMITS,
       learn=["oc troubleshooting", "Security context constraints"])


_oc_lab("ocp-scc-anyuid", "Pod Crashes Under the Restricted SCC",
        "The vendor image must run as uid 1001. Allow that for the service account 'web' only, with the smallest SCC that works, then publish "
        "the service with an edge TLS route.", {"needs_root_uid": True},
        ["`oc get pods` and `oc logs`. The log shows which path or port the process may not use.", "OpenShift gives pods a random uid. An image that expects a fixed user will fail under it.", "anyuid, not privileged, for the service account.",
         "A route with TLS is `oc create route edge`.", "oc adm policy add-scc-to-user anyuid -z web; oc create route edge --service=web"],
        [("The pods are running", lambda s: (_running(s), "crashing")), ("A route exists", lambda s: ("web" in _o(s)["routes"], "no route")),
         ("The route terminates TLS", lambda s: (_o(s)["routes"].get("web", {}).get("tls") == "edge", "no TLS"))],
        ["oc adm policy add-scc-to-user anyuid -z web", "oc create route edge --service=web"],
        [["oc adm policy add-scc-to-user anyuid -z web", "oc expose svc/web"]], [["oc adm policy add-scc-to-user privileged -z web"]],
        "CrashLoopBackOff: permission denied.")
_oc_lab("ocp-oomkilled", "Pods Are OOMKilled", "Give web a 512Mi memory limit.", {"memory": "64Mi"},
        ["`oc get pods`. Describe a restarting pod and read why the last container ended.", "OOMKilled means the memory limit was hit.", "oc set resources sets limits. Raise the memory limit on the deployment with it.", "Use 512Mi. That is enough for the working set without being unbounded.",
         "oc set resources deployment/web --limits=memory=512Mi"],
        [("The pods are running", lambda s: (_running(s), "OOMKilled")), ("The limit is 512Mi", lambda s: (_o(s)["memory"] == "512Mi", "not 512Mi")),
         ("The workload is healthy with that limit", lambda s: (_running(s) and _o(s)["memory"] == "512Mi", "unhealthy"))],
        ["oc get pods", "oc set resources deployment/web --limits=memory=512Mi"], [["oc set resources deployment/web --limits=memory=128Mi"]],
        [["oc scale deployment/web --replicas=0"]], "OOMKilled.")
_oc_lab("ocp-bad-rollout", "The Last Rollout Broke the Site", "Revision 4 deployed a bad image and a wrong DB_HOST (it must be 'db'). Recover.",
        {"image": "web:2", "revision": 4, "env": {"DB_HOST": "db-old"}},
        ["`oc logs`. Read the log of a failing pod to see what it cannot reach.", "Undo the rollout. That returns the deployment to the revision that worked.", "The environment variable did not roll back.", "oc set env deployment/web DB_HOST=db. Use this if the setting itself is the thing to correct.",
         "oc rollout undo deployment/web; oc set env deployment/web DB_HOST=db"],
        [("The good image is back", lambda s: (_o(s)["image"] == "web:1", "bad image")), ("DB_HOST is db", lambda s: (_o(s)["env"].get("DB_HOST") == "db", "wrong")),
         ("The pods are running", lambda s: (_running(s), "crashing"))],
        ["oc rollout undo deployment/web", "oc set env deployment/web DB_HOST=db"], [["oc rollout undo deployment/web"]],
        [["oc delete project shop"]], "CrashLoopBackOff after a rollout.")
_oc_lab("ocp-quota", "Scale-Out Stops at the Project Quota", "The project allows 4 pods. The team asked for 6; 4 is the approved size. Set it.",
        {"replicas": 6},
        ["`oc get pods`. Then read the events of the deployment for the refused pods.", "The message names the quota. oc describe quota shows how much of it is already used.", "Do not ask for more than the quota. Work out how many replicas fit inside what remains.", "oc scale. Use it to set a replica count that the quota allows.", "oc scale deployment/web --replicas=4. Four replicas fit inside the quota of this project."],
        [("The request fits the quota", lambda s: (_o(s)["replicas"] <= 4, "over quota")), ("Four replicas are requested", lambda s: (_o(s)["replicas"] == 4, "not 4")),
         ("Four pods are running", lambda s: (_o(s)["replicas"] == 4 and _running(s), "not 4 running"))],
        ["oc get pods", "oc scale deployment/web --replicas=4"], [["oc scale deployment/web --replicas=3"]], [["oc scale deployment/web --replicas=1"]],
        "exceeded quota.")

# --------------------------------------------------------------------------- CI pipelines (GitLab CI and Jenkins)
CI_LIMITS = ["ci-run reads .gitlab-ci.yml (stages, jobs, needs, tags, variables) or a declarative Jenkinsfile's agent and stages and "
             "reports what would run; no scripts are executed."]


def _pipeline(state):
    w = world(state, "ci")
    if w["kind"] == "jenkins":
        text = read(state, "/srv/app/Jenkinsfile")
        import re

        label = re.search(r"label\s+'([^']+)'", text)
        stages = re.findall(r"stage\('([^']+)'\)", text)
        if text.count("{") != text.count("}") or not label:
            return False, "WorkflowScript: expected a balanced pipeline with an agent label", stages
        if label.group(1) not in w["runners"]:
            return False, f"Still waiting to schedule task: there are no nodes with the label '{label.group(1)}'", stages
        if "withCredentials" not in text or "password" in text.lower().replace("passwordvariable", ""):
            return False, "SECURITY: a secret is written in the Jenkinsfile; use withCredentials", stages
        return True, "Finished: SUCCESS", stages
    doc = _yaml(read(state, "/srv/app/.gitlab-ci.yml"))
    stages = doc.get("stages") or []
    jobs = {k: v for k, v in doc.items() if isinstance(v, dict) and "script" in v}
    for name, job in jobs.items():
        if job.get("stage") not in stages:
            return False, f"jobs:{name} config: stage {job.get('stage')!r} does not exist", stages
        if any(n not in jobs or stages.index(jobs[n]["stage"]) > stages.index(job["stage"]) for n in job.get("needs", [])):
            return False, f"jobs:{name} needs a job that does not exist earlier in the pipeline", stages
        if any(t not in w["runners"] for t in job.get("tags", [])):
            return False, f"job {name} is stuck: no runner has its tags", stages
    if not jobs:
        return False, "no jobs (invalid YAML?)", stages
    return True, "Pipeline passed", stages


@command("ci-run", "ci")
def ci_run(state, w, a):
    good, message, stages = _pipeline(state)
    if good:
        w["last"] = stages
        return ok("stages: " + " -> ".join(stages) + "\n" + message)
    return fail(message)


def _ci_lab(slug, title, ticket, path, broken, good, weak, damaged, need: list, hints, kind="gitlab"):
    def setup(state):
        install(state, "ci", {"kind": kind, "runners": ["docker", "linux"], "last": []}, {path: broken}, bins=("ci-run",))

    def stages(s):
        return _pipeline(s)[2]

    mk("ci", slug, "medium", title, ticket=ticket + f" The pipeline is {path}; check it with ci-run.", symptom="The pipeline does not run.",
       hints=[*hints, _write(path, good) + "; ci-run"], setup=setup,
       tasks=[("The pipeline is accepted and passes", lambda s: (_pipeline(s)[0], _pipeline(s)[1])),
              ("A successful run happened", lambda s: (bool(world(s, "ci")["last"]) and _pipeline(s)[0], "ci-run has not passed")),
              ("Every required stage ran", lambda s: (set(need) <= set(world(s, "ci")["last"]), "a required stage did not run"))],
       keep=("No required stage was removed", lambda s: (set(need) <= set(stages(s)), "a stage was removed")),
       fix=[_write(path, good), "ci-run"], partial=[[_write(path, weak), "ci-run"], [_write(path, good)]],
       damage=[[_write(path, damaged)]], limits=CI_LIMITS, learn=["Pipeline stages, runners and secrets"])


def _gl(stages: str, tag: str, needs: str, last: str = "test") -> str:
    return (f"stages: [{stages}]\nbuild:\n  stage: build\n  tags: [{tag}]\n  script: [make build]\n"
            f"{last}:\n  stage: {last}\n  needs: [{needs}]\n  tags: [docker]\n  script: [make {last}]")


_ci_lab("ci-gitlab-stuck-runner", "Job Stuck: No Runner Has the Tag", "The build job waits forever. Runners are tagged docker and linux.",
        "/srv/app/.gitlab-ci.yml", _gl("build, package", "dockr", "build", "package"), _gl("build, package", "docker", "build", "package"), _gl("build, package", "shell", "build", "package"),
        "stages: [build]\nbuild:\n  stage: build\n  script: [make build]", ["build", "package"],
        ["`ci-run` names the stuck job. A stuck job has no runner that accepts all of its tags.", "Compare its tags with the runners. Every tag on the job must be offered by a single runner.", "It is a typo. Compare the spelling letter by letter.", "Use tags: [docker]. The registered runner offers exactly that tag."])
_ci_lab("ci-gitlab-needs-order", "Pipeline Invalid After Reordering Stages", "test needs build, and the stages are listed the wrong way round.",
        "/srv/app/.gitlab-ci.yml", _gl("test, build", "docker", "build"), _gl("build, test", "docker", "build"), _gl("test, build", "docker", "compile"),
        "stages: [test]\ntest:\n  stage: test\n  script: [make test]", ["build", "test"],
        ["`ci-run` shows the error. Read which job the pipeline refuses and why.", "needs must point to an earlier stage. A job cannot wait for one that runs after it.", "Look at the stages list. The order in that list is the order in which jobs run.", "stages: [build, test]. List the build stage ahead of the test stage."])


def _jf(label: str, secret: str, second: str = "Deploy") -> str:
    return (f"pipeline {{\n  agent {{ label '{label}' }}\n  stages {{\n    stage('Build') {{ steps {{ sh 'make' }} }}\n"
            f"    stage('{second}') {{ steps {{ {secret} }} }}\n  }}\n}}")


SAFE = "withCredentials([string(credentialsId: \"deploy\", variable: \"TOKEN\")]) { sh \"make deploy\" }"
LEAK = "sh \"make deploy PASSWORD=hunter2\""
_ci_lab("ci-jenkins-no-node", "Jenkins Waits: No Nodes With That Label", "The build asks for a label no agent has (agents: docker, linux).",
        "/srv/app/Jenkinsfile", _jf("windows", SAFE, "Package"), _jf("linux", SAFE, "Package"), _jf("linux", LEAK, "Package"), "pipeline { agent { label 'linux' } }", ["Build", "Package"],
        ["`ci-run` names the label. The build waits because no agent carries that label.", "Use a label an agent has. The node list shows which labels exist today.", "Only the agent line is wrong. Leave the stages and their steps as they are.", "label 'linux'. Set the agent block of the pipeline to that label."], kind="jenkins")
_ci_lab("ci-jenkins-secret-in-file", "A Password Is Committed in the Jenkinsfile", "Replace the literal password with the stored credential 'deploy' (withCredentials).",
        "/srv/app/Jenkinsfile", _jf("linux", LEAK), _jf("linux", SAFE), _jf("linux", "sh \"make deploy\""), "pipeline { agent { label 'linux' } }", ["Build", "Deploy"],
        ["`ci-run` refuses the literal secret. A password written in the Jenkinsfile is visible to anyone who reads it.", "Use the Credentials plugin. Refer to the stored credential by its id.", "withCredentials wraps the step. The variable it binds exists only inside that block.", "Keep both stages. Change only how the secret reaches the deploy step."], kind="jenkins")
