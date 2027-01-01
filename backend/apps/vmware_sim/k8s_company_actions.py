"""The one-click forms of the Kubernetes console on the company cluster (`state["company"]`).

Each button becomes the command a person would type (`kubectl apply`, `helm upgrade`, ...) on the same object model as
the terminal, so what a form creates is there in kubectl and on every other page. Graded labs never reach this module.

Modelled only as far as the console shows it, and said so in the reply: the encryption configuration and external secret
stores change how a Secret is reported, not its value; an OpenShift build is recorded, nothing is built.
"""
from __future__ import annotations

import json
import re
import shlex

from . import k8s_api as A
from . import k8s_helm, k8s_kubectl, k8s_openshift
from . import k8s_model as M

_NAME = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
_CHART = re.compile(r"^[a-z0-9./-]+$")
_VERSION = re.compile(r"^v?[0-9][0-9A-Za-z.+-]*$")
PLACEHOLDER = "modelled-value"  # SIMULATED-CREDENTIAL
PROTECTED_NAMESPACES = ("default", "kube-system", "kube-public", "kube-node-lease")


class _Refused(Exception):
    pass


def _name(p: dict, *keys: str, what: str = "name", default: str = "") -> str:
    value = str(next((p[k] for k in keys or ("name",) if p.get(k)), default)).strip()
    if not value:
        raise _Refused(f"{what} is required")
    if not _NAME.match(value):
        raise _Refused(f'invalid {what} "{value}": use lower case letters, digits, "-" and "."')
    return value


def _ns(p: dict, default: str = "production") -> str:
    return _name(p, "namespace", what="namespace", default=default)


def _int(p: dict, key: str, default: int) -> int:
    try:
        return int(p.get(key) if p.get(key) is not None else default)
    except (TypeError, ValueError):
        raise _Refused(f"{key} must be a number") from None


def _done(res: dict, message: str = "") -> dict:
    ok = res["exit_code"] == 0
    return {"ok": ok, "message": (message if ok and message else res["output"]), "output": res["output"], "error": "" if ok else res["output"]}


class _Form:
    def __init__(self, state: dict):
        self.state = state

    def run(self, line: str) -> dict:
        """One command line on this very state (not a reloaded copy), which `handle` saves afterwards."""
        output, code = k8s_kubectl.run_line(self.state, line)
        return {"output": output, "exit_code": code}

    def apply(self, doc: dict, message: str = "") -> dict:
        ns = (doc.get("metadata") or {}).get("namespace")
        flag = f" -n {ns}" if ns else ""
        return _done(self.run(f"kubectl apply -f -{flag} <<__FORM__\n{json.dumps(doc)}\n__FORM__"), message)

    def line(self, line: str, message: str = "") -> dict:
        return _done(self.run(line), message)

    def get(self, kind: str, ns: str, name: str) -> dict | None:
        return M.get(self.state, kind, ns, name)

    def new(self, kind: str, ns: str, name: str) -> None:
        if self.get(kind, ns, name) is not None:
            raise _Refused(f'{M.KINDS[kind][0]} "{name}" already exists')

    def image(self, ref: str, port: int = 8080, name: str = "app") -> None:
        from . import k8s_company
        if not re.match(r"^[A-Za-z0-9._:/@-]+$", ref):
            raise _Refused(f'invalid image reference "{ref}"')
        k8s_company.image_for(self.state, ref, port, name)

    def warn(self, obj: dict, reason: str, message: str, kind: str = "Warning") -> None:
        A.record_event(self.state, obj, kind, reason, message)


def _meta(name: str, ns: str = "", **extra) -> dict:
    return {"name": name, **({"namespace": ns} if ns else {}), **extra}


# --------------------------------------------------------------------------- workloads, services, config

def create_deployment(f: _Form, p: dict) -> dict:
    name, ns = _name(p, "name", "deployment"), _ns(p)
    f.new("Deployment", ns, name)
    image = str(p.get("image") or f"registry.fixitlab.local/{ns}/{name}:latest")
    f.image(image, name=name)
    return f.apply({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": _meta(name, ns, labels={"app": name}),
                    "spec": {"replicas": max(0, _int(p, "replicas", 1)), "selector": {"matchLabels": {"app": name}},
                             "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [{"name": name, "image": image}]}}}}})


def delete_deployment(f: _Form, p: dict) -> dict:
    return f.line(f"kubectl delete deployment {_name(p, 'name', 'deployment')} -n {_ns(p)}")


def create_service(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    f.new("Service", ns, name)
    kind = str(p.get("type") or "ClusterIP")
    port = {"port": _int(p, "port", 80), "targetPort": _int(p, "target_port", 8080)}
    if kind != "ClusterIP" and p.get("node_port"):
        port["nodePort"] = _int(p, "node_port", 30080)
    selector = p.get("selector") or {"app": name}
    return f.apply({"apiVersion": "v1", "kind": "Service", "metadata": _meta(name, ns), "spec": {"type": kind, "selector": selector, "ports": [port]}})


def create_ingress(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    f.new("Ingress", ns, name)
    rules = p.get("rules") or [{"host": p.get("host") or f"{name}.fixitlab.io", "service": p.get("service") or "frontend", "port": p.get("port")}]
    out = []
    for rule in rules:
        service = _name(rule, "service", what="service")
        live = f.get("Service", ns, service)
        port = rule.get("port") or ((live or {}).get("spec", {}).get("ports") or [{}])[0].get("port") or 80
        out.append({"host": str(rule.get("host") or f"{name}.fixitlab.io"), "http": {"paths": [
            {"path": str(rule.get("path") or "/"), "pathType": "Prefix", "backend": {"service": {"name": service, "port": {"number": int(port)}}}}]}})
    spec = {"ingressClassName": str(p.get("className") or "nginx"), "rules": out}
    if p.get("tls"):
        spec["tls"] = p["tls"]
    return f.apply({"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": _meta(name, ns), "spec": spec})


def create_network_policy(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    f.new("NetworkPolicy", ns, name)
    selector = p["pod_selector"] if p.get("pod_selector") is not None else {"app": str(p.get("app") or "api")}
    ingress = p.get("ingress") or [{"from": [{"podSelector": {"matchLabels": {"app": "frontend"}}}], "ports": [{"port": 8080}]}]
    return f.apply({"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": _meta(name, ns),
                    "spec": {"podSelector": {"matchLabels": selector} if selector else {},
                             "policyTypes": p.get("policy_types") or ["Ingress"], "ingress": ingress}})


def apply_configmap(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    live = f.get("ConfigMap", ns, name) or {}
    data = {**(live.get("data") or {}), **{str(k): str(v) for k, v in (p.get("data") or {}).items()}}
    return f.apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": _meta(name, ns), "data": data}, f"configmap/{name} applied")


def apply_secret(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    live = f.get("Secret", ns, name) or {}
    kept = dict(live.get("data") or {})
    added = {str(k): PLACEHOLDER for k in p.get("keys") or [] if str(k) not in kept}
    doc = {"apiVersion": "v1", "kind": "Secret", "type": live.get("type") or str(p.get("type") or "Opaque"), "metadata": _meta(name, ns)}
    if kept:
        doc["data"] = kept
    if added:
        doc["stringData"] = added
    return f.apply(doc, f"secret/{name} applied")


def apply_encryption_config(f: _Form, p: dict) -> dict:
    providers = [str(x).lower() for x in p.get("providers") or []]
    if not providers:
        raise _Refused("encryption config requires at least one provider (aescbc, aesgcm, secretbox, or kms)")
    resources = [str(x) for x in p.get("resources") or ["secrets"]]
    f.state["encryption_config"] = {"present": True, "resources": resources, "providers": providers}
    ns = f.get("Namespace", "", "kube-system")
    if providers[0] == "identity":
        message = "encryption config applied (identity first — Secrets still stored in plaintext)"
        f.warn(ns, "Warning", "EncryptionConfiguration applied but 'identity' is listed first; writes remain unencrypted")
    else:
        message = f"encryption config applied (provider: {providers[0]}); rewrite existing Secrets to re-encrypt them"
        f.warn(ns, "Warning", "Existing Secrets are still stored with the old encoding until they are rewritten")
    return {"ok": True, "message": message}


def rewrite_secrets(f: _Form, p: dict) -> dict:
    enc = f.state.get("encryption_config") or {}
    providers = enc.get("providers") or []
    if not enc.get("present") or not providers or providers[0] == "identity":
        raise _Refused("no active encryption provider — rewriting Secrets would re-store them in plaintext")
    if "secrets" not in [str(r).lower() for r in enc.get("resources") or []]:
        raise _Refused("encryption config does not cover the 'secrets' resource")
    count = 0
    for secret in M.listing(f.state, "Secret"):
        uid = secret["metadata"]["uid"]
        if p.get("namespace") and M.ns_of(secret) != p["namespace"] or p.get("name") and M.name_of(secret) != p["name"]:
            continue
        if uid in (f.state.get("secret_sources") or {}):
            continue
        f.state.setdefault("secret_encodings", {})[uid] = providers[0]
        count += 1
    return {"ok": True, "message": f"{count} secret(s) re-encrypted with {providers[0]}"}


def apply_external_secret(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    store = str(p.get("secret_store") or p.get("store") or "")
    remote = str(p.get("remote_key") or p.get("remoteRef") or "")
    if not store:
        raise _Refused("ExternalSecret requires a secretStoreRef (e.g. vault-backend)")
    if not remote:
        raise _Refused("ExternalSecret requires a remoteRef key in the external store")
    target = _name(p, "target", "name", what="target")
    if f.get("Secret", ns, target) is None:
        made = apply_secret(f, {"name": target, "namespace": ns, "keys": [re.sub(r"[^A-Za-z0-9._-]", "_", remote)]})
        if not made["ok"]:
            return made
    f.state.setdefault("secret_sources", {})[f.get("Secret", ns, target)["metadata"]["uid"]] = store
    f.state.setdefault("external_secrets", []).append({"name": name, "namespace": ns, "secretStoreRef": store, "remoteRef": remote,
                                                       "target": target, "creationTimestamp": A.iso(int(f.state.get("clock", 0)))})
    return {"ok": True, "message": f"externalsecret/{name} applied; {target} now sourced from {store}"}


def create_namespace(f: _Form, p: dict) -> dict:
    from . import k8s_world
    name = _name(p, "name", "namespace")
    f.new("Namespace", "", name)
    out = f.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name, "labels": p.get("labels") or {}}})
    if out["ok"]:
        k8s_world.ensure_namespace(f.state, name)
    return out


def delete_namespace(f: _Form, p: dict) -> dict:
    name = _name(p, "name", "namespace")
    if name in PROTECTED_NAMESPACES:
        raise _Refused(f"Cannot delete protected namespace '{name}'")
    return f.line(f"kubectl delete namespace {name}")


def patch_resource(f: _Form, p: dict) -> dict:
    kind = str(p.get("kind") or "").lower()
    if kind not in ("deployment", "configmap", "pod", "node"):
        raise _Refused(f'patching "{kind}" from the console is not offered; use kubectl patch')
    patch = p.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise _Refused("patch is required")
    flag = "" if kind == "node" else f" -n {_ns(p)}"
    return f.line(f"kubectl patch {kind} {_name(p)}{flag} -p {shlex.quote(json.dumps(patch))}")


# --------------------------------------------------------------------------- storage, autoscaling, access

def create_pvc(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    f.new("PersistentVolumeClaim", ns, name)
    modes = p.get("accessModes") or ["ReadWriteOnce"]
    return f.apply({"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": _meta(name, ns),
                    "spec": {"accessModes": [modes] if isinstance(modes, str) else modes, "storageClassName": str(p.get("storageClass") or "standard"),
                             "resources": {"requests": {"storage": str(p.get("capacity") or "10Gi")}}}})


def bind_pvc(f: _Form, p: dict) -> dict:
    """Give a Pending claim the volume it asks for, as an administrator provisioning one by hand would."""
    name, ns = _name(p, "pvc_name", "name"), _ns(p)
    claim = f.get("PersistentVolumeClaim", ns, name)
    if claim is None:
        raise _Refused(f"PVC '{name}' not found")
    if (claim.get("status") or {}).get("phase") == "Bound":
        raise _Refused(f"PVC '{name}' is already bound")
    spec = claim["spec"]
    volume = f"pv-{ns}-{name}"
    return f.apply({"apiVersion": "v1", "kind": "PersistentVolume", "metadata": {"name": volume},
                    "spec": {"capacity": {"storage": spec["resources"]["requests"]["storage"]}, "accessModes": spec.get("accessModes"),
                             "storageClassName": spec.get("storageClassName", ""), "persistentVolumeReclaimPolicy": "Retain",
                             "claimRef": {"namespace": ns, "name": name}, "hostPath": {"path": f"/srv/volumes/{volume}"}}},
                   f"persistentvolume/{volume} created for persistentvolumeclaim/{name}")


def create_hpa(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    f.new("HorizontalPodAutoscaler", ns, name)
    kind, _, target = str(p.get("target_ref") or "Deployment/api").partition("/")
    return f.apply({"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": _meta(name, ns),
                    "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": kind, "name": target},
                             "minReplicas": _int(p, "min", 1), "maxReplicas": _int(p, "max", 5),
                             "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": _int(p, "cpu", 70)}}}]}})


def create_role_binding(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p)
    f.new("RoleBinding", ns, name)
    role = _name(p, "role", what="role", default="secret-reader")
    kind = str(p.get("subject_kind") or "ServiceAccount")
    subject = {"kind": kind, "name": str(p.get("subject") or "default")}
    subject.update({"namespace": ns} if kind == "ServiceAccount" else {"apiGroup": "rbac.authorization.k8s.io"})
    return f.apply({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": _meta(name, ns),
                    "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": role}, "subjects": [subject]})


# --------------------------------------------------------------------------- Helm

def _chart(p: dict, default: str = "fixitlab/webapp") -> str:
    chart = str(p.get("chart") or default)
    if not _CHART.match(chart) or chart not in k8s_helm.CHARTS:
        raise _Refused(f'chart "{chart}" is not in the repository; charts: {", ".join(sorted(k for k in k8s_helm.CHARTS if k.startswith("fixitlab/")))}')
    return chart


def _version(p: dict) -> str:
    version = str(p.get("version") or "")
    if version and not _VERSION.match(version):
        raise _Refused(f'invalid chart version "{version}"')
    return f" --version {version}" if version else ""


def _release(f: _Form, p: dict) -> tuple[str, str, dict]:
    name, ns = _name(p), _ns(p, "default")
    revisions = k8s_helm.revisions(f.state, name, ns)
    if not revisions:
        raise _Refused(f'release "{name}" not found in namespace "{ns}"')
    return name, ns, revisions[-1]


def helm_install(f: _Form, p: dict) -> dict:
    name, ns = _name(p), _ns(p, "default")
    return f.line(f"helm install {name} {_chart(p)} -n {ns}{_version(p)}")


def helm_upgrade(f: _Form, p: dict) -> dict:
    name, ns, current = _release(f, p)
    held = next((ref for ref, c in k8s_helm.CHARTS.items() if c["name"] == current["chart"]["name"]), "")
    return f.line(f"helm upgrade {name} {_chart(p, held)} -n {ns} --reuse-values{_version(p)}")


def helm_rollback(f: _Form, p: dict) -> dict:
    name, ns, current = _release(f, p)
    if current["version"] < 2:
        raise _Refused(f'release "{name}" has no earlier revision to roll back to')
    return f.line(f"helm rollback {name} -n {ns}")


def helm_uninstall(f: _Form, p: dict) -> dict:
    name, ns, _current = _release(f, p)
    return f.line(f"helm uninstall {name} -n {ns}")


# --------------------------------------------------------------------------- OpenShift

def _openshift(f: _Form) -> None:
    if not k8s_openshift.enabled(f.state):
        raise _Refused("this cluster is not an OpenShift cluster")


def create_openshift_project(f: _Form, p: dict) -> dict:
    _openshift(f)
    return create_namespace(f, {"name": p.get("name")})


def create_openshift_route(f: _Form, p: dict) -> dict:
    _openshift(f)
    name, ns = _name(p), _ns(p)
    f.new("Route", ns, name)
    service = _name(p, "service", what="service", default="api")
    if f.get("Service", ns, service) is None:
        raise _Refused(f'services "{service}" not found in namespace "{ns}"')
    host = str(p.get("host") or f"{name}.apps.fixitlab.local")
    return f.apply(k8s_openshift.route(f.state, name, ns, service, host, "", str(p.get("port") or 8080), str(p.get("tls") or "edge")))


def start_openshift_build(f: _Form, p: dict) -> dict:
    _openshift(f)
    name, ns = _name(p, default="api"), _ns(p)
    builds = f.state.setdefault("openshift_build_log", [])
    number = 1 + sum(1 for b in builds if b["namespace"] == ns and b["name"].rsplit("-", 1)[0] == name)
    build = {"name": f"{name}-{number}", "namespace": ns, "from": str(p.get("from") or "Dockerfile"), "status": "Complete", "duration": 60}
    builds.append(build)
    return {"ok": True, "message": f"build.build.openshift.io/{build['name']} recorded (builds are not run: no image is produced)"}


ACTIONS = {fn.__name__: fn for fn in (
    create_deployment, delete_deployment, create_service, create_ingress, create_network_policy, apply_configmap, apply_secret,
    apply_encryption_config, rewrite_secrets, apply_external_secret, create_namespace, delete_namespace, patch_resource, create_pvc,
    bind_pvc, create_hpa, create_role_binding, helm_install, helm_upgrade, helm_rollback, helm_uninstall, create_openshift_project,
    create_openshift_route, start_openshift_build)}
ACTIONS["apply_deployment"] = create_deployment


def handle(state: dict, action: str, payload: dict, *, save) -> dict | None:
    """The result of a console form, or None when `action` is not one."""
    fn = ACTIONS.get(action)
    if fn is None or not state.get("company"):
        return None
    try:
        result = fn(_Form(state), payload or {})
    except (_Refused, M.K8sError) as exc:
        return {"ok": False, "error": str(exc)}
    save()
    return result
