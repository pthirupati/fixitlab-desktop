"""API-server layer for the graded Kubernetes model: defaulting, validation, create / apply / replace / patch / delete.

Everything that mutates the cluster goes through here so the validation errors, immutability rules and apply
semantics (three-way merge via the last-applied annotation) match what kubectl users see. Controllers run afterwards
(`k8s_ctl.reconcile`).
"""

from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

from . import k8s_admission
from . import k8s_crd
from . import k8s_kwok
from . import k8s_sched
from . import k8s_model as M
from .k8s_model import K8sError

BASE_EPOCH = 1792483200  # 2026-10-20T08:00:00Z: ages and timestamps in a lab are offsets from here
LAST_APPLIED = "kubectl.kubernetes.io/last-applied-configuration"


def iso(t: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH + int(t)))


def tick(state: dict, seconds: int = 20) -> int:
    state["clock"] = int(state.get("clock", 0)) + seconds
    return state["clock"]


# --------------------------------------------------------------------------- events

def record_event(state: dict, obj: dict | None, etype: str, reason: str, message: str, *, kind: str = "",
                 ns: str = "", name: str = "", source: str = "", bump: bool = True) -> None:
    if obj is not None:
        kind, ns, name = obj["kind"], M.ns_of(obj), M.name_of(obj)
        uid = obj["metadata"].get("uid", "")
    else:
        uid = ""
    events = state.setdefault("k_events", [])
    for e in reversed(events[-80:]):
        if e["uid"] == uid and e["kind"] == kind and e["name"] == name and e["reason"] == reason and e["message"] == message:
            if bump and e["last"] != int(state.get("clock", 0)):
                e["count"] += 1
                e["last"] = int(state.get("clock", 0))
            return
    now = int(state.get("clock", 0))
    events.append({"t": now, "last": now, "ns": ns, "kind": kind, "name": name, "uid": uid, "type": etype,
                   "reason": reason, "message": message, "count": 1, "source": source or _source(reason)})
    del events[:-400]


def _source(reason: str) -> str:
    if reason in ("Scheduled", "FailedScheduling"):
        return "default-scheduler"
    if reason in ("SuccessfulCreate", "FailedCreate", "SuccessfulDelete"):
        return "replicaset-controller"
    if reason in ("ScalingReplicaSet",):
        return "deployment-controller"
    if reason in ("ProvisioningFailed", "FailedBinding", "WaitForFirstConsumer", "ProvisioningSucceeded"):
        return "persistentvolume-controller"
    if reason in ("SnapshotReady", "SnapshotContentCreationFailed"):
        return "snapshot-controller"
    if reason in ("NodeNotReady", "NodeNotSchedulable", "NodeSchedulable"):
        return "node-controller"
    return "kubelet"


# --------------------------------------------------------------------------- defaults

def _container_defaults(c: dict) -> None:
    if "imagePullPolicy" not in c:
        tag = M.parse_image(c.get("image", ""))[2]
        c["imagePullPolicy"] = "Always" if tag == "latest" else "IfNotPresent"
    for probe in ("livenessProbe", "readinessProbe", "startupProbe"):
        p = c.get(probe)
        if isinstance(p, dict):
            p.setdefault("periodSeconds", 10)
            p.setdefault("timeoutSeconds", 1)
            p.setdefault("successThreshold", 1)
            p.setdefault("failureThreshold", 3)
            p.setdefault("initialDelaySeconds", 0)
            hg = p.get("httpGet")
            if isinstance(hg, dict):
                hg.setdefault("scheme", "HTTP")
                hg.setdefault("path", "/")
    for port in c.get("ports") or []:
        port.setdefault("protocol", "TCP")


def pod_spec_defaults(spec: dict) -> None:
    spec.setdefault("restartPolicy", "Always")
    spec.setdefault("dnsPolicy", "ClusterFirst")
    spec.setdefault("serviceAccountName", "default")
    spec.setdefault("terminationGracePeriodSeconds", 30)
    for c in (spec.get("containers") or []) + (spec.get("initContainers") or []):
        _container_defaults(c)


def _job_spec_defaults(spec: dict) -> None:
    if "completions" not in spec and "parallelism" not in spec:
        spec["completions"] = 1
    spec.setdefault("parallelism", 1)
    spec.setdefault("backoffLimit", 6)
    spec.setdefault("completionMode", "NonIndexed")
    spec.setdefault("suspend", False)
    spec.setdefault("template", {}).setdefault("metadata", {})
    pod_spec_defaults(spec["template"].setdefault("spec", {}))


def default_object(state: dict, o: dict, default_ns: str) -> None:
    kind = o["kind"]
    md = o.setdefault("metadata", {})
    if M.namespaced(kind):
        md.setdefault("namespace", default_ns)
    else:
        md.pop("namespace", None)
    o.setdefault("apiVersion", M.KINDS[kind][1])
    if kind in M.custom_definitions():  # schema defaults are applied with validation; no built-in shape to assume
        return
    o.setdefault("spec", {}) if kind not in ("ConfigMap", "Secret", "ServiceAccount", "Role", "ClusterRole",
                                              "RoleBinding", "ClusterRoleBinding", "StorageClass",
                                              "ValidatingWebhookConfiguration", "PriorityClass",
                                              "RuntimeClass", "VolumeSnapshotClass") else None
    spec = o.get("spec") or {}
    if kind == "Deployment":
        spec.setdefault("replicas", 1)
        spec.setdefault("revisionHistoryLimit", 10)
        spec.setdefault("progressDeadlineSeconds", 600)
        strat = spec.setdefault("strategy", {"type": "RollingUpdate"})
        strat.setdefault("type", "RollingUpdate")
        if strat["type"] == "RollingUpdate":
            ru = strat.setdefault("rollingUpdate", {})
            ru.setdefault("maxSurge", "25%")
            ru.setdefault("maxUnavailable", "25%")
        tpl = spec.setdefault("template", {})
        tpl.setdefault("metadata", {})
        pod_spec_defaults(tpl.setdefault("spec", {}))
    elif kind == "DaemonSet":
        pod_spec_defaults(spec.setdefault("template", {}).setdefault("spec", {}))
    elif kind == "StatefulSet":
        spec.setdefault("replicas", 1)
        spec.setdefault("podManagementPolicy", "OrderedReady")
        spec.setdefault("revisionHistoryLimit", 10)
        us = spec.setdefault("updateStrategy", {"type": "RollingUpdate"})
        us.setdefault("type", "RollingUpdate")
        if us["type"] == "RollingUpdate":
            us.setdefault("rollingUpdate", {}).setdefault("partition", 0)
        spec.setdefault("template", {}).setdefault("metadata", {})
        pod_spec_defaults(spec["template"].setdefault("spec", {}))
        for vct in spec.get("volumeClaimTemplates") or []:
            vct.setdefault("spec", {}).setdefault("volumeMode", "Filesystem")
    elif kind == "Job":
        _job_spec_defaults(spec)
    elif kind == "CronJob":
        spec.setdefault("concurrencyPolicy", "Allow")
        spec.setdefault("suspend", False)
        spec.setdefault("successfulJobsHistoryLimit", 3)
        spec.setdefault("failedJobsHistoryLimit", 1)
        _job_spec_defaults(spec.setdefault("jobTemplate", {}).setdefault("spec", {}))
    elif kind == "HorizontalPodAutoscaler":
        spec.setdefault("minReplicas", 1)
        if not spec.get("metrics"):
            spec["metrics"] = [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": 80}}}]
    elif kind == "Pod":
        o.setdefault("status", {"phase": "Pending"})
        pod_spec_defaults(spec)
    elif kind == "Service":
        spec.setdefault("type", "ClusterIP")
        spec.setdefault("sessionAffinity", "None")
        for p in spec.get("ports") or []:
            p.setdefault("protocol", "TCP")
            if "targetPort" not in p and "port" in p:
                p["targetPort"] = p["port"]
        if spec["type"] in ("NodePort", "LoadBalancer"):
            for p in spec.get("ports") or []:
                if "nodePort" not in p:
                    p["nodePort"] = 30000 + (M.next_seq(state) * 7) % 2767
    elif kind == "PersistentVolumeClaim":
        spec.setdefault("volumeMode", "Filesystem")
    elif kind == "Secret":
        o.setdefault("type", "Opaque")
        o.setdefault("data", {})
        for k, v in (o.pop("stringData", None) or {}).items():
            o["data"][k] = M.b64(str(v))
    elif kind == "Ingress":
        pass
    elif kind == "NetworkPolicy":
        if "policyTypes" not in spec:
            spec["policyTypes"] = ["Ingress"] + (["Egress"] if spec.get("egress") is not None else [])
    elif kind == "ServiceAccount":
        o.setdefault("automountServiceAccountToken", True)
    elif kind == "PriorityClass":
        o.pop("spec", None)
        o.setdefault("preemptionPolicy", "PreemptLowerPriority")
    elif kind == "RuntimeClass":
        o.pop("spec", None)


# --------------------------------------------------------------------------- validation

def _invalid(o: dict, field: str, msg: str, create: bool = False, filename: str = "") -> K8sError:
    kind, name = o["kind"], M.name_of(o)
    group = M.GROUP.get(kind, "")
    qual = f"{kind}.{group}" if group else kind
    if create:
        return K8sError(f'Error from server (Invalid): error when creating "{filename or "STDIN"}": {qual} "{name}" is invalid: {field}: {msg}')
    return K8sError(f'The {kind} "{name}" is invalid: {field}: {msg}')


_DNS_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_DNS_SUB = re.compile(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")


def validate(state: dict, o: dict, old: dict | None, create: bool, filename: str = "") -> None:
    kind = o["kind"]
    name = M.name_of(o) if o["metadata"].get("name") else ""
    if not name:
        raise K8sError(f'error: error validating "{filename or "STDIN"}": error validating data: '
                       f'[metadata.name: Required value: name or generateName is required]')
    inv = lambda f, m: _invalid(o, f, m, create, filename)  # noqa: E731
    if kind in ("Namespace", "Service") and not _DNS_LABEL.match(name):
        raise inv("metadata.name", f'Invalid value: "{name}": a lowercase RFC 1123 label must consist of lower case '
                                   "alphanumeric characters or '-', and must start and end with an alphanumeric character")
    if not _DNS_SUB.match(name) and kind not in ("ClusterRole", "ClusterRoleBinding", "Role", "RoleBinding"):
        raise inv("metadata.name", f'Invalid value: "{name}": a lowercase RFC 1123 subdomain must consist of lower case '
                                   "alphanumeric characters, '-' or '.', and must start and end with an alphanumeric character")
    custom = M.custom_definitions().get(kind)
    if custom is not None:
        k8s_crd.admit(custom, o, create, filename)
        return
    spec = o.get("spec") or {}
    if kind in ("Route", "SecurityContextConstraints"):
        from . import k8s_openshift
        k8s_openshift.validate(o, inv)
    if kind == "CustomResourceDefinition":
        k8s_crd.validate_definition(state, o, old, inv)
    if kind == "RuntimeClass":
        if not o.get("handler"):
            raise inv("handler", "Required value")
        if not _DNS_LABEL.match(str(o["handler"])):
            raise inv("handler", f'Invalid value: "{o["handler"]}": a lowercase RFC 1123 label must consist of lower case '
                                 "alphanumeric characters or '-', and must start and end with an alphanumeric character")
        if old is not None and old.get("handler") != o["handler"]:
            raise inv("handler", f'Invalid value: "{o["handler"]}": field is immutable')
    if kind == "PriorityClass":
        value = o.get("value")
        if not isinstance(value, int) or isinstance(value, bool):
            raise inv("value", "Required value: value must be an integer")
        if name.startswith("system-") and name not in k8s_sched.SYSTEM_CLASSES:
            raise inv("metadata.name", f'Invalid value: "{name}": priority class names with \'system-\' prefix are reserved for system use only')
        if value > k8s_sched.HIGHEST_USER_PRIORITY and name not in k8s_sched.SYSTEM_CLASSES:
            raise inv("value", f"Forbidden: maximum allowed value of a user defined priority is {k8s_sched.HIGHEST_USER_PRIORITY}")
        if o.get("preemptionPolicy") not in ("PreemptLowerPriority", "Never"):
            raise inv("preemptionPolicy", f'Unsupported value: "{o.get("preemptionPolicy")}": supported values: "Never", "PreemptLowerPriority"')
        if old is not None:
            for field in ("value", "preemptionPolicy"):
                if o.get(field) != old.get(field):
                    raise inv(field, "Forbidden: may not be changed in an update.")
    if kind == "VerticalPodAutoscaler":
        ref = spec.get("targetRef") or {}
        if not ref.get("kind") or not ref.get("name"):
            raise inv("spec.targetRef", "Required value")
        mode = (spec.get("updatePolicy") or {}).get("updateMode", "Auto")
        if mode not in ("Off", "Initial", "Recreate", "Auto"):
            raise inv("spec.updatePolicy.updateMode", f'Unsupported value: "{mode}": supported values: "Auto", "Initial", "Off", "Recreate"')
    if kind == "ValidatingAdmissionPolicy":
        if not spec.get("validations"):
            raise inv("spec.validations", "Required value: validations or auditAnnotations must be specified")
        for i, rule in enumerate(spec["validations"]):
            try:
                k8s_admission.parse_cel(rule.get("expression", ""))
            except k8s_admission.CELError as exc:
                raise inv(f"spec.validations[{i}].expression", f'Invalid value: "{rule.get("expression", "")}": {exc}') from None
    if kind == "ValidatingAdmissionPolicyBinding" and not spec.get("policyName"):
        raise inv("spec.policyName", "Required value")
    if kind in ("Deployment", "DaemonSet"):
        tpl = spec.get("template") or {}
        tspec = tpl.get("spec") or {}
        sel = spec.get("selector")
        if not sel or not (sel.get("matchLabels") or sel.get("matchExpressions")):
            raise inv("spec.selector", "Required value")
        if not M.sel_match(sel, (tpl.get("metadata") or {}).get("labels") or {}):
            raise inv("spec.template.metadata.labels",
                      f"Invalid value: {json.dumps((tpl.get('metadata') or {}).get('labels') or {})}: `selector` does not match template `labels`")
        if old is not None and (old.get("spec") or {}).get("selector") != sel:
            raise inv("spec.selector", "Invalid value: v1.LabelSelector{MatchLabels:map[string]string{...}}: field is immutable")
        if kind == "Deployment" and int(spec.get("replicas", 1)) < 0:
            raise inv("spec.replicas", f"Invalid value: {spec.get('replicas')}: must be greater than or equal to 0")
        _validate_pod_spec(o, tspec, "spec.template.spec", inv)
    elif kind == "Pod":
        if old is not None:
            _pod_update_rules(o, old)
        _validate_pod_spec(o, spec, "spec", inv)
    elif kind == "Service":
        ports = spec.get("ports")
        if not ports and spec.get("type") != "ExternalName":
            raise inv("spec.ports", "Required value")
        for i, p in enumerate(ports or []):
            port = p.get("port")
            if not isinstance(port, int) or not 1 <= port <= 65535:
                raise inv(f"spec.ports[{i}].port", f"Invalid value: {port}: must be between 1 and 65535, inclusive")
            tp = p.get("targetPort", port)
            if isinstance(tp, int):
                if not 1 <= tp <= 65535:
                    raise inv(f"spec.ports[{i}].targetPort", f"Invalid value: {tp}: must be between 1 and 65535, inclusive")
            elif not re.match(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$", str(tp)) or len(str(tp)) > 15:
                raise inv(f"spec.ports[{i}].targetPort", f'Invalid value: "{tp}": must contain at least one letter or number (a-z, 0-9)')
            if len(ports) > 1 and not p.get("name"):
                raise inv(f"spec.ports[{i}].name", "Required value")
            np_ = p.get("nodePort")
            if np_ is not None and spec.get("type") in ("NodePort", "LoadBalancer") and not 30000 <= int(np_) <= 32767:
                raise inv(f"spec.ports[{i}].nodePort", f"Invalid value: {np_}: provided port is not in the valid range. The range of valid ports is 30000-32767")
        if old is not None and spec.get("clusterIP") != (old.get("spec") or {}).get("clusterIP"):
            raise inv("spec.clusterIP", f'Invalid value: "{spec.get("clusterIP")}": field is immutable')
    elif kind == "PersistentVolumeClaim":
        if old is not None:
            osp = old.get("spec") or {}
            bound = bool(osp.get("volumeName"))
            changed = {k for k in set(spec) | set(osp) if spec.get(k) != osp.get(k)}
            if bound:
                changed.discard("resources")
                changed.discard("volumeAttributesClassName")
                new_req = ((spec.get("resources") or {}).get("requests") or {}).get("storage")
                old_req = ((osp.get("resources") or {}).get("requests") or {}).get("storage")
                if new_req and old_req and M.parse_mem(new_req) < M.parse_mem(old_req):
                    raise inv("spec.resources.requests.storage", "Forbidden: field can not be less than previous value")
            changed.discard("volumeName") if not bound else None
            if changed:
                raise _invalid(o, "spec", "Forbidden: spec is immutable after creation except resources.requests and "
                                          "volumeAttributesClassName for bound claims", create, filename)
        if not (spec.get("resources") or {}).get("requests", {}).get("storage"):
            raise inv("spec.resources[storage]", "Required value")
        if not spec.get("accessModes"):
            raise inv("spec.accessModes", "Required value: at least 1 access mode is required")
    elif kind == "VolumeSnapshot":
        source = spec.get("source") or {}
        if old is not None and source != (old.get("spec") or {}).get("source"):
            raise inv("spec.source", "Forbidden: field is immutable")
        if len([k for k in ("persistentVolumeClaimName", "volumeSnapshotContentName") if source.get(k)]) != 1:
            raise inv("spec.source", "Invalid value: exactly one of persistentVolumeClaimName or volumeSnapshotContentName is required")
    elif kind == "VolumeSnapshotClass":
        if not o.get("driver"):
            raise inv("driver", "Required value")
        if o.get("deletionPolicy") not in ("Delete", "Retain"):
            raise inv("deletionPolicy", f'Unsupported value: "{o.get("deletionPolicy", "")}": supported values: "Delete", "Retain"')
    elif kind == "Ingress":
        for ri, rule in enumerate(spec.get("rules") or []):
            for pi, path in enumerate(((rule.get("http") or {}).get("paths")) or []):
                if not path.get("pathType"):
                    raise inv(f"spec.rules[{ri}].http.paths[{pi}].pathType", "Required value: pathType must be specified")
                if path["pathType"] not in ("Exact", "Prefix", "ImplementationSpecific"):
                    raise inv(f"spec.rules[{ri}].http.paths[{pi}].pathType",
                              f'Unsupported value: "{path["pathType"]}": supported values: "Exact", "ImplementationSpecific", "Prefix"')
                if path["pathType"] in ("Exact", "Prefix") and not str(path.get("path", "")).startswith("/"):
                    raise inv(f"spec.rules[{ri}].http.paths[{pi}].path", f'Invalid value: "{path.get("path", "")}": must be an absolute path')
                svc = ((path.get("backend") or {}).get("service")) or {}
                if not svc.get("name"):
                    raise inv(f"spec.rules[{ri}].http.paths[{pi}].backend.service.name", "Required value")
                port = svc.get("port") or {}
                if not (port.get("number") or port.get("name")):
                    raise inv(f"spec.rules[{ri}].http.paths[{pi}].backend.service.port", "Required value")
    elif kind == "RoleBinding" or kind == "ClusterRoleBinding":
        ref = o.get("roleRef") or {}
        if not ref.get("name") or not ref.get("kind"):
            raise K8sError(f'The {kind} "{name}" is invalid: roleRef.name: Required value')
        if old is not None and old.get("roleRef") != ref:
            raise K8sError(f'The {kind} "{name}" is invalid: roleRef: Invalid value: rbac.RoleRef{{APIGroup:"rbac.authorization.k8s.io", '
                           f'Kind:"{ref.get("kind")}", Name:"{ref.get("name")}"}}: cannot change roleRef')
    elif kind == "Secret":
        if old is not None and o.get("type") != old.get("type"):
            raise inv("type", f'Invalid value: "{o.get("type")}": field is immutable')
        if o.get("type") == "kubernetes.io/dockerconfigjson" and ".dockerconfigjson" not in (o.get("data") or {}):
            raise inv("data[.dockerconfigjson]", "Required value")
    elif kind == "NetworkPolicy":
        if "podSelector" not in spec:
            raise inv("spec.podSelector", "Required value")
    elif kind == "PodDisruptionBudget":
        if "minAvailable" in spec and "maxUnavailable" in spec:
            raise inv("spec", "Invalid value: minAvailable and maxUnavailable cannot be both set")
    elif kind == "StatefulSet":
        tpl = spec.get("template") or {}
        sel = spec.get("selector")
        if not spec.get("serviceName"):
            raise inv("spec.serviceName", "Required value")
        if not sel or not (sel.get("matchLabels") or sel.get("matchExpressions")):
            raise inv("spec.selector", "Required value")
        if not M.sel_match(sel, (tpl.get("metadata") or {}).get("labels") or {}):
            raise inv("spec.template.metadata.labels",
                      f"Invalid value: {json.dumps((tpl.get('metadata') or {}).get('labels') or {})}: `selector` does not match template `labels`")
        if int(spec.get("replicas", 1)) < 0:
            raise inv("spec.replicas", f"Invalid value: {spec.get('replicas')}: must be greater than or equal to 0")
        if (tpl.get("spec") or {}).get("restartPolicy", "Always") != "Always":
            raise inv("spec.template.spec.restartPolicy", f'Unsupported value: "{tpl["spec"]["restartPolicy"]}": supported values: "Always"')
        for i, vct in enumerate(spec.get("volumeClaimTemplates") or []):
            if not (vct.get("metadata") or {}).get("name"):
                raise inv(f"spec.volumeClaimTemplates[{i}].metadata.name", "Required value")
        if old is not None:
            osp = old.get("spec") or {}
            mut = {"replicas", "ordinals", "template", "updateStrategy", "persistentVolumeClaimRetentionPolicy", "minReadySeconds", "revisionHistoryLimit"}
            changed = {k for k in set(spec) | set(osp) if spec.get(k) != osp.get(k)} - mut
            if changed:
                raise _invalid(o, "spec", "Forbidden: updates to statefulset spec for fields other than 'replicas', 'ordinals', 'template', "
                                          "'updateStrategy', 'persistentVolumeClaimRetentionPolicy' and 'minReadySeconds' are forbidden", create, filename)
        _validate_pod_spec(o, tpl.get("spec") or {}, "spec.template.spec", inv,
                           tuple((v.get("metadata") or {}).get("name") for v in spec.get("volumeClaimTemplates") or []))
    elif kind in ("Job", "CronJob"):
        jspec = spec if kind == "Job" else ((spec.get("jobTemplate") or {}).get("spec") or {})
        base = "spec" if kind == "Job" else "spec.jobTemplate.spec"
        if kind == "CronJob":
            from . import k8s_ctl_ext as X
            err = X.cron_error(spec.get("schedule", ""))
            if err:
                raise inv("spec.schedule", err)
            if spec.get("concurrencyPolicy") not in ("Allow", "Forbid", "Replace"):
                raise inv("spec.concurrencyPolicy", f'Unsupported value: "{spec.get("concurrencyPolicy")}": supported values: "Allow", "Forbid", "Replace"')
        tspec = (jspec.get("template") or {}).get("spec") or {}
        if tspec.get("restartPolicy", "Always") not in ("OnFailure", "Never"):
            raise inv(f"{base}.template.spec.restartPolicy", f'Unsupported value: "{tspec.get("restartPolicy", "Always")}": supported values: "OnFailure", "Never"')
        for f_ in ("backoffLimit", "completions", "parallelism", "activeDeadlineSeconds"):
            if jspec.get(f_) is not None and int(jspec[f_]) < 0:
                raise inv(f"{base}.{f_}", f"Invalid value: {jspec[f_]}: must be greater than or equal to 0")
        if kind == "Job" and old is not None:
            osp = old.get("spec") or {}
            for f_ in ("completions", "selector", "template"):
                if spec.get(f_) != osp.get(f_):
                    shown = json.dumps(spec.get(f_)) if f_ != "completions" else spec.get(f_)
                    raise inv(f"spec.{f_}" if f_ != "template" else "spec.template", f"Invalid value: {shown}: field is immutable")
        _validate_pod_spec(o, tspec, f"{base}.template.spec", inv)
    elif kind == "HorizontalPodAutoscaler":
        ref = spec.get("scaleTargetRef") or {}
        if not ref.get("kind"):
            raise inv("spec.scaleTargetRef.kind", "Required value: must specify a kind")
        if not ref.get("name"):
            raise inv("spec.scaleTargetRef.name", "Required value: must specify a name")
        mx = spec.get("maxReplicas")
        if mx is None or int(mx) < 1:
            raise inv("spec.maxReplicas", f"Invalid value: {mx if mx is not None else 0}: must be greater than 0")
        if int(spec.get("minReplicas", 1)) > int(mx):
            raise inv("spec.maxReplicas", f"Invalid value: {mx}: must be greater than or equal to `minReplicas`")
        for i, m in enumerate(spec.get("metrics") or []):
            if m.get("type") == "Resource":
                tg = (m.get("resource") or {}).get("target") or {}
                if tg.get("type") == "Utilization" and not tg.get("averageUtilization"):
                    raise inv(f"spec.metrics[{i}].resource.target.averageUtilization", "Required value: must specify a positive target averageUtilization")
    elif kind == "LimitRange":
        from . import k8s_ctl_ext as X
        for field, msg in X.validate_limitrange(o):
            raise inv(field, msg)


def _validate_pod_spec(o: dict, spec: dict, path: str, inv, extra_volumes: tuple = ()) -> None:
    ctrs = spec.get("containers") or []
    for i, tsc in enumerate(spec.get("topologySpreadConstraints") or []):
        least, field = tsc.get("minDomains"), f"{path}.topologySpreadConstraints[{i}].minDomains"
        if least is None:
            continue
        if not isinstance(least, int) or isinstance(least, bool) or least <= 0:
            raise inv(field, f"Invalid value: {least}: must be greater than zero")
        if tsc.get("whenUnsatisfiable", "DoNotSchedule") != "DoNotSchedule":
            raise inv(field, f"Invalid value: {least}: can only use minDomains if whenUnsatisfiable=DoNotSchedule")
    if not ctrs:
        raise inv(f"{path}.containers", "Required value")
    if spec.get("restartPolicy", "Always") not in ("Always", "OnFailure", "Never"):
        raise inv(f"{path}.restartPolicy", f'Unsupported value: "{spec.get("restartPolicy")}": supported values: "Always", "OnFailure", "Never"')
    names = [c.get("name") for c in ctrs]
    for i, ic in enumerate(spec.get("initContainers") or []):
        if not ic.get("name"):
            raise inv(f"{path}.initContainers[{i}].name", "Required value")
        if ic["name"] in names:
            raise inv(f"{path}.initContainers[{i}].name", f'Duplicate value: "{ic["name"]}"')
        if not ic.get("image"):
            raise inv(f"{path}.initContainers[{i}].image", "Required value")
        names.append(ic["name"])
    from . import k8s_gpu
    k8s_gpu.validate_resources(ctrs, f"{path}.containers", inv)
    k8s_gpu.validate_resources(spec.get("initContainers") or [], f"{path}.initContainers", inv)
    seen = set()
    for i, c in enumerate(ctrs):
        if not c.get("name"):
            raise inv(f"{path}.containers[{i}].name", "Required value")
        if c["name"] in seen:
            raise inv(f"{path}.containers[{i}].name", f'Duplicate value: "{c["name"]}"')
        seen.add(c["name"])
        if not c.get("image"):
            raise inv(f"{path}.containers[{i}].image", "Required value")
        res = c.get("resources") or {}
        for rname in ("cpu", "memory"):
            lim, req = (res.get("limits") or {}).get(rname), (res.get("requests") or {}).get(rname)
            try:
                lv = (M.parse_cpu if rname == "cpu" else M.parse_mem)(lim) if lim is not None else None
                rv = (M.parse_cpu if rname == "cpu" else M.parse_mem)(req) if req is not None else None
            except (ValueError, K8sError):
                raise inv(f"{path}.containers[{i}].resources.requests", f'Invalid value: "{req or lim}": quantities must match the regular expression') from None
            if lv is not None and rv is not None and rv > lv:
                raise inv(f"{path}.containers[{i}].resources.requests",
                          f"Invalid value: \"{req}\": must be less than or equal to {rname} limit of {lim}")
        for probe in ("livenessProbe", "readinessProbe", "startupProbe"):
            p = c.get(probe)
            if p is None:
                continue
            kinds = [k for k in ("httpGet", "tcpSocket", "exec", "grpc") if k in p]
            if len(kinds) != 1:
                raise inv(f"{path}.containers[{i}].{probe}.httpGet" if not kinds else f"{path}.containers[{i}].{probe}",
                          "Required value: must specify a handler type" if not kinds else
                          "Forbidden: may not specify more than 1 handler type")
            h = p.get("httpGet") or p.get("tcpSocket")
            if h is not None and h.get("port") in (None, ""):
                raise inv(f"{path}.containers[{i}].{probe}.{kinds[0]}.port", "Required value")
        for vm in c.get("volumeMounts") or []:
            if vm.get("name") not in {v.get("name") for v in spec.get("volumes") or []} | set(extra_volumes):
                raise inv(f"{path}.containers[{i}].volumeMounts[0].name", f'Not found: "{vm.get("name")}"')


def _pod_update_rules(o: dict, old: dict) -> None:
    def strip(spec):
        s = copy.deepcopy(spec)
        for c in s.get("containers", []):
            c.pop("image", None)
        s.pop("activeDeadlineSeconds", None)
        s.pop("tolerations", None)
        s.pop("schedulingGates", None)
        return s
    before = [g.get("name") for g in (old.get("spec") or {}).get("schedulingGates") or []]
    if any(g.get("name") not in before for g in (o.get("spec") or {}).get("schedulingGates") or []):
        raise K8sError(f'The Pod "{M.name_of(o)}" is invalid: spec.schedulingGates: Forbidden: only deletion is allowed, '
                       "scheduling gates cannot be added to an existing pod")
    if strip(o.get("spec") or {}) != strip(old.get("spec") or {}):
        raise K8sError(f'The Pod "{M.name_of(o)}" is invalid: spec: Forbidden: pod updates may not change fields other than '
                       "`spec.containers[*].image`, `spec.initContainers[*].image`, `spec.activeDeadlineSeconds`, "
                       "`spec.tolerations` (only additions to existing tolerations) or `spec.terminationGracePeriodSeconds`")


# --------------------------------------------------------------------------- create / apply / replace / patch / delete

def _new_meta(state: dict, o: dict) -> None:
    md = o["metadata"]
    md["uid"] = M.new_uid(state)
    md["_t"] = int(state.get("clock", 0))
    md["creationTimestamp"] = iso(md["_t"])
    md["resourceVersion"] = str(1000 + M.next_seq(state))
    md["generation"] = 1


def _sanitize_incoming(o: dict) -> dict:
    o = copy.deepcopy(o)
    o.pop("status", None)
    md = o.setdefault("metadata", {})
    for k in ("uid", "resourceVersion", "creationTimestamp", "generation", "managedFields", "selfLink", "_t", "_devices", "deletionTimestamp"):
        md.pop(k, None)
    return o


def _check_known(o: dict, filename: str) -> str:
    kind = o.get("kind")
    if not kind:
        raise K8sError(f'error: error validating "{filename or "STDIN"}": error validating data: kind not set')
    if kind not in M.KINDS:
        raise K8sError(f'error: resource mapping not found for name: "{(o.get("metadata") or {}).get("name", "")}" namespace: "" from '
                       f'"{filename or "STDIN"}": no matches for kind "{kind}" in version "{o.get("apiVersion", "v1")}"\n'
                       "ensure CRDs are installed first")
    want = M.KINDS[kind][1]
    custom = M.custom_definitions().get(kind)
    if custom is not None and k8s_crd.served_version(custom, o.get("apiVersion", "")) is not None:
        return kind
    if custom is not None or o.get("apiVersion") not in (want,):
        # a few removed beta versions produce the real error text
        raise K8sError(f'error: resource mapping not found for name: "{(o.get("metadata") or {}).get("name", "")}" namespace: "" '
                       f'from "{filename or "STDIN"}": no matches for kind "{kind}" in version "{o.get("apiVersion")}"\n'
                       "ensure CRDs are installed first")
    return kind


@M.scoped
def create(state: dict, raw: dict, default_ns: str, filename: str = "") -> tuple[str, dict]:
    kind = _check_known(raw, filename)
    o = _sanitize_incoming(raw)
    default_object(state, o, default_ns)
    if kind == "Node" and k8s_kwok.is_fake(o):
        return _create_fake_node(state, o, raw, filename)
    if kind in ("Node",):
        raise K8sError(f'Error from server (Forbidden): error when creating "{filename or "STDIN"}": nodes is forbidden: a Node object is '
                       "created by its kubelet when it registers, not through the API")
    ns, name = M.ns_of(o), (o["metadata"].get("name") or "")
    if kind == "DeviceConfig" and not state.get("amd_operator_crds"):
        raise K8sError(f'error: resource mapping not found for name: "{name}" namespace: "" from "{filename or "STDIN"}": '
                       'no matches for kind "DeviceConfig" in version "amd.com/v1alpha1"\nensure CRDs are installed first')
    if M.namespaced(kind) and M.get(state, "Namespace", "", ns) is None:
        raise K8sError(f'Error from server (NotFound): error when creating "{filename or "STDIN"}": namespaces "{ns}" not found')
    custom = M.custom_definitions().get(kind)
    if custom is not None and custom["metadata"].get("deletionTimestamp"):
        raise K8sError(f'Error from server (MethodNotAllowed): error when creating "{filename or "STDIN"}": create not allowed while '
                       "custom resource definition is terminating")
    if M.get(state, kind, ns, name) is not None:
        plural = M.KINDS[kind][0]
        group = M.GROUP.get(kind, "")
        raise K8sError(f'Error from server (AlreadyExists): error when creating "{filename or "STDIN"}": '
                       f'{plural}{"." + group if group else ""} "{name}" already exists')
    validate(state, o, None, True, filename)
    if custom is not None and raw.get("status") is not None and not _status_subresource(custom):
        o["status"] = copy.deepcopy(raw["status"])
    _new_meta(state, o)
    _admit(state, o)
    if kind != "Pod":  # pods are reviewed inside admit_pod, which controllers use as well
        _review(state, o, "CREATE", filename)
    M.objs(state, kind)[M.key(kind, ns, name)] = o
    return "created", o


def _create_fake_node(state: dict, o: dict, raw: dict, filename: str) -> tuple[str, dict]:
    name = o["metadata"].get("name") or ""
    if M.get(state, "Node", "", name) is not None:
        raise K8sError(f'Error from server (AlreadyExists): error when creating "{filename or "STDIN"}": nodes "{name}" already exists')
    validate(state, o, None, True, filename)
    if len(k8s_kwok.fake_nodes(state)) >= k8s_kwok.MAX_NODES:
        raise K8sError(f"error: this simulator holds at most {k8s_kwok.MAX_NODES} fake nodes")
    node = k8s_kwok.add(state, name, o["metadata"].get("labels"), (o.get("spec") or {}).get("taints"),
                        (raw.get("status") or {}).get("allocatable") or (raw.get("status") or {}).get("capacity"))
    node["metadata"]["annotations"].update(o["metadata"].get("annotations") or {})
    return "created", node


def _admit(state: dict, o: dict) -> None:
    """Admission: LimitRange defaulting and ResourceQuota for directly created pods and claims; object defaults."""
    from . import k8s_ctl_ext as X
    if o["kind"] == "Pod":
        err = X.admit_pod(state, M.ns_of(o), o)
        if err:
            raise K8sError(f'Error from server (Forbidden): error when creating "STDIN": {err}')
    if o["kind"] == "PersistentVolumeClaim":
        err = X.admit_pvc(state, o)
        if err:
            raise K8sError(f'Error from server (Forbidden): error when creating "STDIN": {err}')
    if o["kind"] == "CustomResourceDefinition":
        k8s_crd.establish(o)
    if o["kind"] == "ServiceAccount":
        o.setdefault("secrets", [])
    if o["kind"] == "Service" and not (o.get("spec") or {}).get("clusterIP"):
        o["spec"]["clusterIP"] = _alloc_ip(state)


def _review(state: dict, o: dict, operation: str, filename: str) -> None:
    """ValidatingAdmissionPolicies and validating webhooks."""
    refused = k8s_admission.review(state, o, operation)
    if refused:
        verb = "creating" if operation == "CREATE" else "applying patch to"
        raise K8sError(f'Error from server: error when {verb} "{filename or "STDIN"}": {refused}')


def _alloc_ip(state: dict) -> str:
    used = {s["spec"].get("clusterIP") for s in M.objs(state, "Service").values()}
    n = 10
    while f"10.96.{n // 250}.{n % 250 + 1}" in used:
        n += 1
    return f"10.96.{n // 250}.{n % 250 + 1}"


def _status_subresource(crd: dict) -> bool:
    return any("status" in (v.get("subresources") or {}) for v in crd["spec"]["versions"])


@M.scoped
def apply(state: dict, raw: dict, default_ns: str, filename: str = "") -> tuple[str, dict]:
    """`kubectl apply -f`: create, or three-way merge against the last-applied configuration."""
    kind = _check_known(raw, filename)
    incoming = _sanitize_incoming(raw)
    default_object(state, incoming, default_ns)
    ns, name = M.ns_of(incoming), incoming["metadata"].get("name") or ""
    live = M.get(state, kind, ns, name)
    last_json = json.dumps(_for_last_applied(raw, default_ns, kind), sort_keys=True)
    if live is None:
        incoming["metadata"].setdefault("annotations", {})[LAST_APPLIED] = last_json
        return create(state, incoming, default_ns, filename)
    last = {}
    try:
        last = json.loads((live["metadata"].get("annotations") or {}).get(LAST_APPLIED) or "{}")
    except ValueError:
        last = {}
    patch = _sanitize_incoming(raw)
    patch.setdefault("metadata", {}).setdefault("annotations", {})[LAST_APPLIED] = last_json
    removal = M.prune_removed(last, _for_last_applied(raw, default_ns, kind)) if last else {}
    merge = M.json_merge if kind in M.custom_definitions() else M.strategic_merge  # custom resources have no merge keys
    merged = merge(live, removal) if removal else copy.deepcopy(live)
    merged = merge(merged, {k: v for k, v in patch.items() if k != "status"})
    return _commit(state, live, merged, filename=filename, apply=True)


def _for_last_applied(raw: dict, default_ns: str, kind: str) -> dict:
    o = _sanitize_incoming(raw)
    o.pop("status", None)
    md = o.get("metadata") or {}
    md.pop("annotations", None) if not md.get("annotations") else None
    if M.namespaced(kind):
        md.setdefault("namespace", default_ns)
    anns = md.get("annotations") or {}
    anns.pop(LAST_APPLIED, None)
    if not anns:
        md.pop("annotations", None)
    return o


def _commit(state: dict, live: dict, merged: dict, filename: str = "", apply: bool = False) -> tuple[str, dict]:
    kind = live["kind"]
    default_object(state, merged, M.ns_of(live))
    for k in ("uid", "creationTimestamp", "_t", "resourceVersion", "generation"):
        if k in live["metadata"]:
            merged["metadata"][k] = live["metadata"][k]
    if kind == "Secret":
        pass
    if live["metadata"].get("deletionTimestamp"):
        added = [f for f in merged["metadata"].get("finalizers") or [] if f not in (live["metadata"].get("finalizers") or [])]
        if added:
            found = ", ".join(f'"{f}"' for f in added)
            raise _invalid(merged, "metadata.finalizers", "Forbidden: no new finalizers can be added if the object is being deleted, "
                           f"found new finalizers []string{{{found}}}")
    validate(state, merged, live, False, filename)
    if _strip_volatile(merged) == _strip_volatile(live):
        return "unchanged", live
    _review(state, merged, "UPDATE", filename)
    merged["metadata"]["resourceVersion"] = str(1000 + M.next_seq(state))
    if merged.get("spec") != live.get("spec"):
        merged["metadata"]["generation"] = int(live["metadata"].get("generation", 1)) + 1
    custom = M.custom_definitions().get(kind)
    if custom is None:
        merged["status"] = live.get("status", merged.get("status", {}))
    elif _status_subresource(custom):
        merged.pop("status", None)
        if "status" in live:
            merged["status"] = live["status"]
    if kind == "CustomResourceDefinition":
        k8s_crd.establish(merged)
    if live["metadata"].get("deletionTimestamp"):
        merged["metadata"]["deletionTimestamp"] = live["metadata"]["deletionTimestamp"]
    M.objs(state, kind)[M.key(kind, M.ns_of(live), M.name_of(live))] = merged
    if merged["metadata"].get("deletionTimestamp") and live["metadata"].get("finalizers") and not held(merged):
        _finish_delete(state, kind, M.ns_of(live), M.name_of(live))
    return "configured", merged


def held(o: dict) -> bool:
    """Whether a finalizer of its own still holds the object (pvc-protection is released by the controller)."""
    return any(f != "kubernetes.io/pvc-protection" for f in o.get("metadata", {}).get("finalizers") or [])


def _finish_delete(state: dict, kind: str, ns: str, name: str) -> None:
    """The last finalizer is gone: remove the object, and a Terminating namespace that was waiting for it."""
    if kind == "Namespace":
        _finish_namespace(state, name)
        return
    inside = M.namespaced(kind)  # read first: the last resource of a terminating definition takes the kind with it
    delete(state, kind, ns, name)
    if inside:
        space = M.get(state, "Namespace", "", ns)
        if space is not None and space["metadata"].get("deletionTimestamp"):
            _finish_namespace(state, ns)


def _finish_namespace(state: dict, name: str) -> None:
    space = M.get(state, "Namespace", "", name)
    inside = [(k, key, o) for k in M.KIND_ORDER if M.namespaced(k) for key, o in M.objs(state, k).items() if M.ns_of(o) == name]
    if space is None or held(space) or any(held(o) for _, _, o in inside):
        return
    for kind, key, _ in inside:  # what controllers put back while the namespace was closing
        del M.objs(state, kind)[key]
    del M.objs(state, "Namespace")[M.key("Namespace", "", name)]


def _strip_volatile(o: dict) -> dict:
    c = copy.deepcopy(o)
    md = c.get("metadata", {})
    for k in ("resourceVersion", "generation"):
        md.pop(k, None)
    (md.get("annotations") or {}).pop(LAST_APPLIED, None)
    c.pop("status", None)
    return c


@M.scoped
def replace(state: dict, raw: dict, default_ns: str, filename: str = "") -> tuple[str, dict]:
    kind = _check_known(raw, filename)
    incoming = _sanitize_incoming(raw)
    default_object(state, incoming, default_ns)
    ns, name = M.ns_of(incoming), incoming["metadata"].get("name") or ""
    live = M.get(state, kind, ns, name)
    if live is None:
        plural = M.KINDS[kind][0]
        raise K8sError(f'Error from server (NotFound): error when replacing "{filename or "STDIN"}": {plural} "{name}" not found')
    return _commit(state, live, incoming, filename)


@M.scoped
def patch(state: dict, kind: str, ns: str, name: str, body: Any, ptype: str = "strategic") -> tuple[str, dict]:
    live = M.get(state, kind, ns, name)
    if live is None:
        plural = M.KINDS[kind][0]
        group = M.GROUP.get(kind, "")
        raise K8sError(f'Error from server (NotFound): {plural}{"." + group if group else ""} "{name}" not found')
    public_live = copy.deepcopy(live)
    if ptype == "json":
        if not isinstance(body, list):
            raise K8sError("error: unable to parse patch: json patch must be an array of operations")
        merged = M.json_patch(public_live, body)
    elif ptype == "merge":
        merged = M.json_merge(public_live, body)
    else:
        if kind in ("Deployment", "Pod", "DaemonSet", "Service", "ConfigMap", "Secret", "ServiceAccount"):
            merged = M.strategic_merge(public_live, body)
        else:
            merged = M.strategic_merge(public_live, body)
    if kind == "Secret":
        for k, v in (merged.pop("stringData", None) or {}).items():
            merged.setdefault("data", {})[k] = M.b64(str(v))
    verb, obj = _commit(state, live, merged)
    return ("patched" if verb == "configured" else "patched (no change)"), obj


@M.scoped
def delete(state: dict, kind: str, ns: str, name: str, *, force: bool = False, graceperiod: int | None = None) -> str:
    live = M.get(state, kind, ns, name)
    if kind == "PriorityClass" and name in k8s_sched.SYSTEM_CLASSES:
        raise K8sError(f'Error from server (Forbidden): priorityclasses.scheduling.k8s.io "{name}" is forbidden: this is a system priority class and may not be deleted')
    plural = M.KINDS[kind][0]
    group = M.GROUP.get(kind, "")
    qual = f"{plural}{'.' + group if group else ''}"
    if live is None:
        raise K8sError(f'Error from server (NotFound): {qual} "{name}" not found')
    ref = _resource_ref(kind)  # the last resource of a terminating definition takes the kind with it
    if kind == "CustomResourceDefinition":
        _delete_definition(state, live)
        return f'{_resource_ref(kind)} "{name}" deleted'
    if kind == "Namespace":
        if name in ("default", "kube-system", "kube-public", "kube-node-lease"):
            raise K8sError(f'Error from server (Forbidden): namespaces "{name}" is forbidden: this namespace may not be deleted')
        waiting = held(live)
        for k2 in M.KIND_ORDER:
            if M.namespaced(k2):
                for key2, o in list(M.objs(state, k2).items()):
                    if M.ns_of(o) != name:
                        continue
                    if held(o):
                        o["metadata"].setdefault("deletionTimestamp", iso(int(state.get("clock", 0))))
                        waiting = True
                    else:
                        del M.objs(state, k2)[key2]
        if waiting:
            live["metadata"]["deletionTimestamp"] = iso(int(state.get("clock", 0)))
            left = [(k, o) for k in M.KIND_ORDER if M.namespaced(k) for o in M.objs(state, k).values() if M.ns_of(o) == name and held(o)]
            resources = sorted({f"{M.KINDS[k][0]}.{M.GROUP.get(k, '')}".rstrip(".") for k, _ in left})
            names = sorted({f for _, o in left for f in o["metadata"].get("finalizers") or []})
            conditions = [{"type": "NamespaceContentRemaining", "status": "True", "reason": "SomeResourcesRemain",
                           "message": "Some resources are remaining: " + ", ".join(
                               f"{r}. has {sum(1 for k, _ in left if f'{M.KINDS[k][0]}.{M.GROUP.get(k, chr(32))}'.strip(' .') == r)} resource instances"
                               for r in resources)},
                          {"type": "NamespaceFinalizersRemaining", "status": "True", "reason": "SomeFinalizersRemain",
                           "message": "Some content in the namespace has finalizers remaining: " + ", ".join(
                               f"{f} in {sum(1 for _, o in left if f in o['metadata'].get('finalizers', []))} resource instances"
                               for f in names)}] if left else []
            live["status"] = {**(live.get("status") or {}), "phase": "Terminating", "conditions": conditions}
        else:
            del M.objs(state, "Namespace")[M.key(kind, "", name)]
        return f'{_resource_ref(kind)}/{name} deleted'
    if held(live):
        live["metadata"].setdefault("deletionTimestamp", iso(int(state.get("clock", 0))))
        return f'{_resource_ref(kind)} "{name}" deleted'
    if kind == "Pod":
        node = M.get(state, "Node", "", (live.get("spec") or {}).get("nodeName") or "")
        if node is not None and node_ready(node) is False and not (force and graceperiod == 0):
            live["metadata"]["deletionTimestamp"] = iso(int(state.get("clock", 0)))
            live["metadata"]["_stuck"] = True
            return f"pod \"{name}\" deleted"
        if force and graceperiod == 0:
            del M.objs(state, kind)[M.key(kind, ns, name)]
            return f'pod "{name}" force deleted'
    if kind == "PersistentVolumeClaim" and _pvc_in_use(state, live):
        live["metadata"]["deletionTimestamp"] = iso(int(state.get("clock", 0)))
        live["metadata"]["finalizers"] = ["kubernetes.io/pvc-protection"]
        return f"persistentvolumeclaim \"{name}\" deleted"
    if kind == "Node":
        pass
    del M.objs(state, kind)[M.key(kind, ns, name)]
    custom = M.custom_definitions().get(kind)
    if custom is not None and custom["metadata"].get("deletionTimestamp") and not M.objs(state, kind):
        del M.objs(state, "CustomResourceDefinition")[M.key("CustomResourceDefinition", "", M.name_of(custom))]
        state["objs"].pop(kind, None)
    if kind == "PersistentVolumeClaim":
        vol = (live.get("spec") or {}).get("volumeName")
        pv = M.get(state, "PersistentVolume", "", vol) if vol else None
        if pv is not None:
            pv["status"] = {"phase": "Released"} if (pv["spec"].get("persistentVolumeReclaimPolicy") == "Retain") else pv.get("status")
            if pv["spec"].get("persistentVolumeReclaimPolicy") != "Retain":
                del M.objs(state, "PersistentVolume")[M.key("PersistentVolume", "", vol)]
    return f"{ref} \"{name}\" deleted"


def _delete_definition(state: dict, crd: dict) -> None:
    """The definition goes once its resources have; a resource with a finalizer keeps both in Terminating."""
    kind = crd["spec"]["names"]["kind"]
    forced = crd["metadata"].get("deletionTimestamp") and not held(crd)  # someone removed the cleanup finalizer
    waiting = False
    for key, o in list(M.objs(state, kind).items()):
        if held(o) and not forced:
            o["metadata"].setdefault("deletionTimestamp", iso(int(state.get("clock", 0))))
            waiting = True
        else:
            del M.objs(state, kind)[key]
    if waiting:
        crd["metadata"].setdefault("deletionTimestamp", iso(int(state.get("clock", 0))))
        crd["metadata"]["finalizers"] = [k8s_crd.CLEANUP]
        return
    del M.objs(state, "CustomResourceDefinition")[M.key("CustomResourceDefinition", "", M.name_of(crd))]
    state["objs"].pop(kind, None)


def _resource_ref(kind: str) -> str:
    plural, _, _, _ = M.KINDS[kind]
    group = M.GROUP.get(kind, "")
    return f"{plural.rstrip('s') if not plural.endswith('ses') else plural[:-2]}{'.' + group if group else ''}"


def _pvc_in_use(state: dict, pvc: dict) -> bool:
    for p in M.objs(state, "Pod").values():
        if M.ns_of(p) != M.ns_of(pvc) or not (p.get("spec") or {}).get("nodeName"):
            continue
        for v in (p["spec"].get("volumes") or []):
            if (v.get("persistentVolumeClaim") or {}).get("claimName") == M.name_of(pvc):
                return True
    return False


def node_ready(node: dict) -> bool | None:
    for c in (node.get("status") or {}).get("conditions") or []:
        if c.get("type") == "Ready":
            return c.get("status") == "True"
    return None
