"""A small Kubernetes model shared by the graded CI/CD and GitOps labs.

It is not a cluster. It is the part of Kubernetes behaviour the labs reason about: which manifests the API server would
reject, what a kustomization renders to, whether a pod template can start (image tag present in the registry, referenced
Secrets and ConfigMaps exist, the readiness probe path is served by the image), and what a Deployment rollout looks like
when its new template cannot become ready. All of it is derived from the live objects and the modelled registry, so a lab
cannot be passed by clearing a flag.

State used (all inside the engine state, JSON-serialisable):
  state["cluster"]  = {"namespaces": {name: {}}, "objects": {"ns/Kind/name": obj}}
  state["registry"] = {"images": {"host/repo": {"tags": {tag: profile}}}}   profile: digest, serves, port, max_schema, crash, needs_env
  state["db"]       = {"schema": int}                                      a schema version the app images are compatible with
"""

from __future__ import annotations

import copy
import difflib
import re

from . import cicd_repo as repo

# Which apiVersion a kind is served under. A removed beta group fails the same way the API server rejects it.
KIND_API = {
    "Deployment": {"apps/v1"}, "StatefulSet": {"apps/v1"}, "DaemonSet": {"apps/v1"}, "ReplicaSet": {"apps/v1"},
    "Job": {"batch/v1"}, "CronJob": {"batch/v1"}, "Service": {"v1"}, "ConfigMap": {"v1"}, "Secret": {"v1"},
    "Namespace": {"v1"}, "ServiceAccount": {"v1"}, "PersistentVolumeClaim": {"v1"},
    "Ingress": {"networking.k8s.io/v1"}, "NetworkPolicy": {"networking.k8s.io/v1"},
    "HorizontalPodAutoscaler": {"autoscaling/v2", "autoscaling/v1"}, "PodDisruptionBudget": {"policy/v1"},
    "Role": {"rbac.authorization.k8s.io/v1"}, "RoleBinding": {"rbac.authorization.k8s.io/v1"},
    "ClusterRole": {"rbac.authorization.k8s.io/v1"}, "ClusterRoleBinding": {"rbac.authorization.k8s.io/v1"},
    "Application": {"argoproj.io/v1alpha1"}, "AppProject": {"argoproj.io/v1alpha1"}, "ApplicationSet": {"argoproj.io/v1alpha1"},
    "ExternalSecret": {"external-secrets.io/v1beta1", "external-secrets.io/v1"}, "SecretStore": {"external-secrets.io/v1beta1", "external-secrets.io/v1"},
    "ClusterSecretStore": {"external-secrets.io/v1beta1", "external-secrets.io/v1"},
    "HelmRelease": {"helm.toolkit.fluxcd.io/v2", "helm.toolkit.fluxcd.io/v2beta2", "helm.toolkit.fluxcd.io/v2beta1"},
    "HelmChart": {"source.toolkit.fluxcd.io/v1"},
    "GitRepository": {"source.toolkit.fluxcd.io/v1"}, "HelmRepository": {"source.toolkit.fluxcd.io/v1"},
    "Kustomization": {"kustomize.toolkit.fluxcd.io/v1"},
    "ImageRepository": {"image.toolkit.fluxcd.io/v1beta2", "image.toolkit.fluxcd.io/v1"},
    "ImagePolicy": {"image.toolkit.fluxcd.io/v1beta2", "image.toolkit.fluxcd.io/v1"},
    "ImageUpdateAutomation": {"image.toolkit.fluxcd.io/v1beta2", "image.toolkit.fluxcd.io/v1"},
}
CLUSTER_SCOPED = {"Namespace", "ClusterRole", "ClusterRoleBinding"}
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "Job"}
KIND_ORDER = ["Namespace", "ServiceAccount", "Secret", "ConfigMap", "Role", "RoleBinding", "Service", "Job", "Deployment", "StatefulSet",
              "DaemonSet", "CronJob", "HorizontalPodAutoscaler", "Ingress"]

DEPLOY_SPEC_KEYS = {"replicas", "selector", "template", "strategy", "minReadySeconds", "revisionHistoryLimit", "progressDeadlineSeconds", "paused"}
CONTAINER_KEYS = {"name", "image", "imagePullPolicy", "command", "args", "workingDir", "ports", "env", "envFrom", "resources", "volumeMounts",
                  "livenessProbe", "readinessProbe", "startupProbe", "lifecycle", "securityContext", "terminationMessagePath", "stdin", "tty"}


def obj_key(obj: dict) -> str:
    md = obj.get("metadata") or {}
    kind = obj.get("kind", "")
    ns = "-" if kind in CLUSTER_SCOPED else (md.get("namespace") or "default")
    return f"{ns}/{kind}/{md.get('name', '')}"


def new_cluster(namespaces=("default", "kube-system")) -> dict:
    return {"namespaces": {n: {} for n in namespaces}, "objects": {}}


def find(state: dict, ns: str, kind: str, name: str) -> dict | None:
    return state["cluster"]["objects"].get(f"{'-' if kind in CLUSTER_SCOPED else ns}/{kind}/{name}")


def objects_of(state: dict, kind: str, ns: str | None = None) -> list[dict]:
    out = []
    for key, o in sorted(state["cluster"]["objects"].items()):
        if o.get("kind") == kind and (ns is None or key.split("/")[0] == ns):
            out.append(o)
    return out


# ── manifest validation (what `kubectl apply` / Argo CD would reject) ────────────────

def validate_manifest(obj) -> str:
    """Return "" when the manifest is acceptable, else the reason the API server would give."""
    if not isinstance(obj, dict):
        return "error converting YAML to JSON: the document is not a mapping"
    kind, api = obj.get("kind"), obj.get("apiVersion")
    md = obj.get("metadata")
    if not kind or not api:
        return "Object 'Kind' is missing: apiVersion and kind are required"
    name = md.get("name") if isinstance(md, dict) else None
    if not name:
        return f'{kind} is invalid: metadata.name: Required value: name or generateName is required'
    if kind in KIND_API and api not in KIND_API[kind]:
        return f'no matches for kind "{kind}" in version "{api}" (the API server only serves {sorted(KIND_API[kind])[0]} for {kind})'
    if kind not in KIND_API:
        return f'no matches for kind "{kind}" in version "{api}": ensure CRDs are installed first'
    if kind in ("Secret", "ConfigMap"):
        extra = sorted(set(obj) - {"apiVersion", "kind", "metadata", "data", "stringData", "binaryData", "type", "immutable"})
        if extra:
            return f'error validating data: ValidationError({kind}): unknown field "{extra[0]}" in io.k8s.api.core.v1.{kind}'
    if kind in ("Deployment", "StatefulSet", "DaemonSet"):
        return _validate_workload(obj, kind, name)
    if kind == "Job":
        spec = obj.get("spec") or {}
        for c in ((spec.get("template") or {}).get("spec") or {}).get("containers") or []:
            if not c.get("image"):
                return f'Job.batch "{name}" is invalid: spec.template.spec.containers[0].image: Required value'
        if not ((spec.get("template") or {}).get("spec") or {}).get("containers"):
            return f'Job.batch "{name}" is invalid: spec.template.spec.containers: Required value'
    return ""


def _validate_workload(obj: dict, kind: str, name: str) -> str:
    spec = obj.get("spec") or {}
    unknown = sorted(set(spec) - DEPLOY_SPEC_KEYS)
    if kind == "Deployment" and unknown:
        return f'error validating data: ValidationError({kind}.spec): unknown field "{unknown[0]}" in io.k8s.api.apps.v1.DeploymentSpec'
    if "replicas" in spec and (isinstance(spec["replicas"], bool) or not isinstance(spec["replicas"], int)):
        return (f'error validating data: ValidationError({kind}.spec.replicas): invalid type for io.k8s.api.apps.v1.DeploymentSpec.replicas: '
                f'got "{type(spec["replicas"]).__name__}", expected "integer"')
    sel = (spec.get("selector") or {}).get("matchLabels")
    if not sel:
        return f'error validating data: ValidationError({kind}.spec): missing required field "selector" in io.k8s.api.apps.v1.{kind}Spec'
    tmpl = spec.get("template") or {}
    labels = (tmpl.get("metadata") or {}).get("labels") or {}
    if any(labels.get(k) != v for k, v in sel.items()):
        return (f'{kind}.apps "{name}" is invalid: spec.template.metadata.labels: Invalid value: {labels}: '
                f'`selector` does not match template `labels`')
    containers = (tmpl.get("spec") or {}).get("containers") or []
    if not containers:
        return f'{kind}.apps "{name}" is invalid: spec.template.spec.containers: Required value'
    for i, c in enumerate(containers):
        if not isinstance(c, dict) or not c.get("name"):
            return f'{kind}.apps "{name}" is invalid: spec.template.spec.containers[{i}].name: Required value'
        if not c.get("image"):
            return f'{kind}.apps "{name}" is invalid: spec.template.spec.containers[{i}].image: Required value'
        bad = sorted(set(c) - CONTAINER_KEYS)
        if bad:
            return f'error validating data: ValidationError({kind}.spec.template.spec.containers[{i}]): unknown field "{bad[0]}" in io.k8s.api.core.v1.Container'
        for p in c.get("ports") or []:
            if not isinstance(p.get("containerPort"), int):
                return f'{kind}.apps "{name}" is invalid: spec.template.spec.containers[{i}].ports: containerPort must be an integer'
    return ""


# ── kustomize ─────────────────────────────────────────────────────────────────────

_KUSTOMIZATION_NAMES = ("kustomization.yaml", "kustomization.yml", "Kustomization")


def _kustomization_file(files: dict[str, str], path: str) -> str:
    for n in _KUSTOMIZATION_NAMES:
        p = repo.norm_path(path, n)
        if p in files:
            return p
    return ""


def build(files: dict[str, str], path: str, *, recursive: bool = False, _depth: int = 0) -> tuple[list[dict], str]:
    """`kustomize build <path>` (or a plain directory of manifests). Returns (objects, error)."""
    path = repo.norm_path("", path)
    if _depth > 8:
        return [], "accumulating resources: cycle detected in kustomization bases"
    if not repo.exists_dir(files, path):
        return [], f"app path does not exist: {path or '.'}"
    kfile = _kustomization_file(files, path)
    if not kfile:
        objs: list[dict] = []
        for p in sorted(files):
            parent = p.rsplit("/", 1)[0] if "/" in p else ""
            inside = (p.startswith(path + "/") if path else True) if recursive else parent == path
            if inside and p.endswith((".yaml", ".yml")):
                docs, err = repo.parse_all(files[p])
                if err:
                    return [], f"failed to unmarshal manifest {p}: error converting YAML to JSON: yaml: {err}"
                objs += [d for d in docs if isinstance(d, dict)]
        return objs, ""
    k, err = repo.parse(files[kfile])
    if err or not isinstance(k, dict):
        return [], f"kustomization.yaml is not valid YAML ({err or 'not a mapping'})"
    objs = []
    for res in k.get("resources") or []:
        target = repo.norm_path(path, str(res))
        if target in files:
            docs, perr = repo.parse_all(files[target])
            if perr:
                return [], f"failed to unmarshal manifest {target}: error converting YAML to JSON: yaml: {perr}"
            objs += [copy.deepcopy(d) for d in docs if isinstance(d, dict)]
        elif repo.exists_dir(files, target):
            sub, serr = build(files, target, _depth=_depth + 1)
            if serr:
                return [], serr
            objs += sub
        else:
            return [], (f"accumulating resources: accumulation err='accumulating resources from '{res}': evalsymlink failure on "
                        f"'/repo/{target}' : lstat /repo/{target}: no such file or directory'")
    ns = k.get("namespace")
    for o in objs:
        if ns and o.get("kind") not in CLUSTER_SCOPED:
            o.setdefault("metadata", {})["namespace"] = ns
        for k_, v in (k.get("commonLabels") or {}).items():
            o.setdefault("metadata", {}).setdefault("labels", {})[k_] = v
    for img in k.get("images") or []:
        for o in objs:
            for c in _containers(o):
                name, _, tag = c.get("image", "").partition(":")
                if name == img.get("name"):
                    new_name = img.get("newName") or name
                    new_tag = img.get("newTag") or tag
                    c["image"] = f"{new_name}:{new_tag}" if new_tag else new_name
    objs, perr = _kustomize_patches(files, path, k, objs)
    if perr:
        return [], perr
    prefix, suffix = str(k.get("namePrefix") or ""), str(k.get("nameSuffix") or "")
    if prefix or suffix:
        for o in objs:
            if o.get("kind") not in ("Namespace", "ClusterRole", "ClusterRoleBinding"):
                md = o.setdefault("metadata", {})
                md["name"] = f"{prefix}{md.get('name', '')}{suffix}"
    for k_, v in (k.get("commonAnnotations") or {}).items():
        for o in objs:
            o.setdefault("metadata", {}).setdefault("annotations", {})[k_] = v
    for rep in k.get("replicas") or []:
        for o in objs:
            if o.get("kind") in ("Deployment", "StatefulSet") and (o.get("metadata") or {}).get("name") == rep.get("name"):
                o.setdefault("spec", {})["replicas"] = rep.get("count")
    return objs, ""


_MERGE_KEYS = {"containers": "name", "initContainers": "name", "env": "name", "ports": "containerPort", "volumes": "name", "volumeMounts": "mountPath",
               "imagePullSecrets": "name"}


def strategic_merge(base, patch):
    """Kubernetes strategic merge patch for the common cases: maps merge, lists of named items merge by their key, `null` deletes."""
    if not isinstance(patch, dict) or not isinstance(base, dict):
        return copy.deepcopy(patch)
    out = dict(base)
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        elif k in _MERGE_KEYS and isinstance(v, list) and isinstance(base.get(k), list):
            key = _MERGE_KEYS[k]
            merged = {item.get(key): item for item in base[k] if isinstance(item, dict)}
            for item in v:
                if isinstance(item, dict) and item.get("$patch") == "delete":
                    merged.pop(item.get(key), None)
                elif isinstance(item, dict):
                    merged[item.get(key)] = strategic_merge(merged.get(item.get(key), {}), item)
            out[k] = list(merged.values())
        elif isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = strategic_merge(base[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def json6902(obj: dict, ops: list) -> tuple[dict | None, str]:
    """RFC 6902 add / replace / remove / test on one object. Returns (patched, error)."""
    doc = copy.deepcopy(obj)
    for op in ops:
        if not isinstance(op, dict) or "op" not in op or "path" not in op:
            return None, "json patch operation needs `op` and `path`"
        parts = [p.replace("~1", "/").replace("~0", "~") for p in str(op["path"]).strip("/").split("/") if p != ""]
        cur = doc
        for p_ in parts[:-1]:
            try:
                cur = cur[int(p_)] if isinstance(cur, list) else cur[p_]
            except (KeyError, IndexError, ValueError, TypeError):
                return None, f"{op['op']} operation does not apply: doc is missing path: {op['path']}: missing value"
        last = parts[-1] if parts else ""
        kind = op["op"]
        if kind in ("add", "replace"):
            if isinstance(cur, list):
                try:
                    if last == "-":
                        cur.append(op.get("value"))
                    elif kind == "add":
                        cur.insert(int(last), op.get("value"))
                    else:
                        cur[int(last)] = op.get("value")
                except (ValueError, IndexError):
                    return None, f"{kind} operation does not apply: doc is missing path: {op['path']}: missing value"
            elif isinstance(cur, dict):
                if kind == "replace" and last not in cur:
                    return None, f"replace operation does not apply: doc is missing path: {op['path']}: missing value"
                cur[last] = copy.deepcopy(op.get("value"))
            else:
                return None, f"{kind} operation does not apply: doc is missing path: {op['path']}: missing value"
        elif kind == "remove":
            try:
                if isinstance(cur, list):
                    cur.pop(int(last))
                else:
                    del cur[last]
            except (KeyError, IndexError, ValueError, TypeError):
                return None, f"remove operation does not apply: doc is missing path: {op['path']}: missing value"
        else:
            return None, f"unsupported json patch op {kind}"
    return doc, ""


def _kid(o: dict) -> str:
    api = str(o.get("apiVersion", ""))
    group, _, ver = api.rpartition("/")
    ver = ver or "v1"
    return f"{o.get('kind')}.{ver}{('.' + group) if group else ''}/{(o.get('metadata') or {}).get('name')}.[noNs]"


def _kustomize_patches(files: dict[str, str], path: str, k: dict, objs: list[dict]) -> tuple[list[dict], str]:
    specs: list[tuple[str, object, dict]] = []     # (type, patch body, target)
    for p_ in k.get("patches") or []:
        if not isinstance(p_, dict):
            return [], "kustomization.yaml: patches entries must be mappings"
        body = p_.get("patch")
        if body is None and p_.get("path"):
            tgt = repo.norm_path(path, str(p_["path"]))
            if tgt not in files:
                return [], f"accumulating resources: failed to read patch file '{p_['path']}': no such file or directory"
            body = files[tgt]
        specs.append(("auto", body, p_.get("target") or {}))
    for sm in k.get("patchesStrategicMerge") or []:
        text = files.get(repo.norm_path(path, str(sm)))
        if text is None and "\n" in str(sm) or (text is None and ":" in str(sm)):
            text = str(sm)
        if text is None:
            return [], f"accumulating resources: failed to read patch '{sm}': no such file or directory"
        specs.append(("smp", text, {}))
    for j in k.get("patchesJson6902") or []:
        body = j.get("patch")
        if body is None and j.get("path"):
            body = files.get(repo.norm_path(path, str(j["path"])))
            if body is None:
                return [], f"accumulating resources: failed to read patch file '{j['path']}': no such file or directory"
        specs.append(("json", body, j.get("target") or {}))
    for typ, body, target in specs:
        parsed, err = repo.parse(str(body or ""))
        if err:
            return [], f"trouble configuring builtin PatchTransformer: unable to parse the patch: {err}"
        is_json = typ == "json" or isinstance(parsed, list)
        want_name, want_kind = (target.get("name"), target.get("kind"))
        if not is_json:
            want_name = want_name or (parsed.get("metadata") or {}).get("name")
            want_kind = want_kind or parsed.get("kind")
        hits = [o for o in objs if (not want_kind or o.get("kind") == want_kind) and (not want_name or (o.get("metadata") or {}).get("name") == want_name)
                and (not target.get("namespace") or (o.get("metadata") or {}).get("namespace") == target["namespace"])]
        if not hits:
            ident = f"{want_kind or 'Deployment'}.v1.apps/{want_name}.[noNs]" if want_kind in (None, "Deployment", "StatefulSet", "DaemonSet") else f"{want_kind}.v1/{want_name}.[noNs]"
            return [], f"trouble configuring builtin PatchTransformer with config: no matches for Id {ident}; failed to find unique target for patch {ident}"
        for o in hits:
            if is_json:
                new, perr = json6902(o, parsed if isinstance(parsed, list) else [])
                if new is None:
                    return [], f"trouble configuring builtin PatchTransformer: {perr}"
            else:
                new = strategic_merge(o, parsed)
            o.clear()
            o.update(new)
    return objs, ""


def _containers(obj: dict) -> list[dict]:
    pod = ((obj.get("spec") or {}).get("template") or {}).get("spec") or {}
    return list(pod.get("containers") or []) + list(pod.get("initContainers") or [])


# ── registry + pod evaluation ───────────────────────────────────────────────────

def split_image(ref: str) -> tuple[str, str]:
    ref = ref.strip()
    if "@" in ref:
        name, digest = ref.split("@", 1)
        return name, "@" + digest
    last = ref.rsplit("/", 1)[-1]
    if ":" in last:
        name, tag = ref.rsplit(":", 1)
        return name, tag
    return ref, "latest"


def image_profile(state: dict, ref: str) -> tuple[dict | None, str]:
    """(profile, "") or (None, pull error). The error text is what a kubelet reports for the failed pull."""
    name, tag = split_image(ref)
    repo_entry = (state.get("registry") or {}).get("images", {}).get(name)
    if repo_entry is None:
        return None, f'Failed to pull image "{ref}": pull access denied, repository does not exist or may require authorization'
    prof = repo_entry["tags"].get(tag)
    if prof is None:
        return None, f'Failed to pull image "{ref}": manifest unknown: manifest unknown (tag {tag} not found in {name})'
    return prof, ""


def _env_problem(state: dict, ns: str, container: dict) -> str:
    def has(kind: str, name: str, key: str | None) -> str:
        o = find(state, ns, kind, name)
        if o is None:
            return f'{kind.lower()} "{name}" not found'
        if key is not None and key not in {**(o.get("data") or {}), **(o.get("stringData") or {})}:
            return f"couldn't find key {key} in {kind} {ns}/{name}"
        return ""

    for e in container.get("env") or []:
        ref = (e.get("valueFrom") or {})
        for field, kind in (("secretKeyRef", "Secret"), ("configMapKeyRef", "ConfigMap")):
            r = ref.get(field)
            if r and not r.get("optional"):
                why = has(kind, r.get("name", ""), r.get("key"))
                if why:
                    return why
    for ef in container.get("envFrom") or []:
        for field, kind in (("secretRef", "Secret"), ("configMapRef", "ConfigMap")):
            r = ef.get(field)
            if r and not r.get("optional"):
                why = has(kind, r.get("name", ""), None)
                if why:
                    return why
    return ""


def pod_problem(state: dict, ns: str, template_spec: dict) -> tuple[str, str] | None:
    """Why a pod built from this template would not become ready, as (reason, message), or None when it would."""
    for vol in template_spec.get("volumes") or []:
        for field, kind in (("secret", "Secret"), ("configMap", "ConfigMap")):
            src = vol.get(field)
            if src and not src.get("optional"):
                nm = src.get("secretName") if field == "secret" else src.get("name")
                if nm and find(state, ns, kind, nm) is None:
                    return "FailedMount", f'MountVolume.SetUp failed for volume "{vol.get("name")}": {kind.lower()} "{nm}" not found'
    for c in list(template_spec.get("initContainers") or []) + list(template_spec.get("containers") or []):
        prof, err = image_profile(state, c.get("image", ""))
        if prof is None:
            return "ImagePullBackOff", err
        cfg = _env_problem(state, ns, c)
        if cfg:
            return "CreateContainerConfigError", f"Error: {cfg}"
        env_names = {e.get("name") for e in c.get("env") or []}
        for need in prof.get("needs_env") or []:
            if need not in env_names and not c.get("envFrom"):
                return "CrashLoopBackOff", f"container exited with code 1: required environment variable {need} is not set"
        schema = (state.get("db") or {}).get("schema")
        if prof.get("min_schema") and schema is not None and prof["min_schema"] > schema:
            return "CrashLoopBackOff", (f"container exited with code 1: the database is at schema {schema} but this version needs {prof['min_schema']}: "
                                        f"the migration has not run")
        if prof.get("crash"):
            return "CrashLoopBackOff", f"container exited with code 1: {prof['crash']}"
    for c in template_spec.get("containers") or []:
        probe = (c.get("readinessProbe") or {}).get("httpGet")
        if probe:
            prof, _ = image_profile(state, c.get("image", ""))
            if prof is not None:
                port = probe.get("port")
                if prof.get("port") and str(port) != str(prof["port"]) and not _named_port(c, port, prof["port"]):
                    return "Unhealthy", f"Readiness probe failed: Get \"http://10.0.0.1:{port}{probe.get('path', '/')}\": connection refused"
                path = probe.get("path", "/")
                if prof.get("serves") is not None and path not in prof["serves"]:
                    return "Unhealthy", f"Readiness probe failed: HTTP probe failed with statuscode: 404 (GET {path})"
    return None


def _named_port(container: dict, port, real) -> bool:
    for p in container.get("ports") or []:
        if p.get("name") == port and str(p.get("containerPort")) == str(real):
            return True
    return False


def config_hashes(state: dict, ns: str, template_spec: dict) -> dict[str, str]:
    """Hash of each ConfigMap a pod template reads through env/envFrom, as the pods saw them when they started."""
    import hashlib
    import json as _json
    names: set[str] = set()
    for c in template_spec.get("containers") or []:
        for e in c.get("env") or []:
            r = (e.get("valueFrom") or {}).get("configMapKeyRef")
            if r:
                names.add(r.get("name", ""))
        for ef in c.get("envFrom") or []:
            if ef.get("configMapRef"):
                names.add(ef["configMapRef"].get("name", ""))
    out = {}
    for n in sorted(names):
        cm = find(state, ns, "ConfigMap", n)
        out[n] = hashlib.md5(_json.dumps((cm or {}).get("data") or {}, sort_keys=True).encode()).hexdigest()[:8] if cm else ""
    return out


def workload_status(state: dict, obj: dict) -> dict:
    st = _workload_status(state, obj)
    if obj.get("kind") in ("Deployment", "StatefulSet", "DaemonSet") and obj.get("_cfg") is not None:
        ns = (obj.get("metadata") or {}).get("namespace") or "default"
        now = config_hashes(state, ns, (obj.get("spec") or {}).get("template", {}).get("spec") or {})
        st["stale_config"] = sorted(n for n, h in now.items() if obj["_cfg"].get(n) != h)
    else:
        st["stale_config"] = []
    return st


def _workload_status(state: dict, obj: dict) -> dict:
    """Derived status of a workload: health, reason, replicas ready on the new template and what is actually serving."""
    kind, ns = obj.get("kind"), (obj.get("metadata") or {}).get("namespace") or "default"
    spec = obj.get("spec") or {}
    tmpl = (spec.get("template") or {}).get("spec") or {}
    if ns not in state["cluster"]["namespaces"]:
        return {"health": "Missing", "reason": f"namespace {ns} does not exist", "ready": 0, "desired": 0}
    problem = pod_problem(state, ns, tmpl)
    desired = 1 if kind == "Job" else int(spec.get("replicas", 1) if not isinstance(spec.get("replicas"), bool) else 1)
    if kind == "Job":
        return {"health": "Degraded" if problem else "Healthy", "reason": problem[1] if problem else "Complete",
                "reason_code": problem[0] if problem else "", "ready": 0 if problem else 1, "desired": 1,
                "job_failed": bool(problem), "serving_template": None if problem else tmpl}
    if problem:
        prev = (obj.get("_history") or [None])[-1]
        serving = prev if prev is not None and pod_problem(state, ns, prev) is None else None
        return {"health": "Degraded", "reason": problem[1], "reason_code": problem[0], "ready": 0, "desired": desired,
                "updated": 0, "serving_template": serving, "rollout": "stuck"}
    return {"health": "Healthy", "reason": "", "reason_code": "", "ready": desired, "desired": desired, "updated": desired,
            "serving_template": tmpl, "rollout": "complete"}


def service_errors(state: dict, ns: str, name: str) -> list[str]:
    """Runtime errors users would see from a Deployment's serving pods, independent of its rollout status."""
    obj = find(state, ns, "Deployment", name)
    if not obj:
        return [f"deployment {name} not found"]
    st = workload_status(state, obj)
    serving = st.get("serving_template")
    if serving is None:
        return [f"no ready pods are serving {name}"]
    errors = []
    schema = (state.get("db") or {}).get("schema")
    for c in serving.get("containers") or []:
        prof, _ = image_profile(state, c.get("image", ""))
        if prof and schema is not None and prof.get("max_schema") is not None and prof["max_schema"] < schema:
            errors.append(f'{c.get("image")} serves traffic but the database is at schema {schema} and this version supports up to '
                          f'{prof["max_schema"]}: requests fail with 500 (column "{prof.get("breaks_on", "discount_cents")}" does not exist)')
    return errors


# ── apply / diff ─────────────────────────────────────────────────────────────────

def apply_object(state: dict, obj: dict, default_ns: str = "default") -> tuple[bool, str]:
    """`kubectl apply` of one object into the modelled cluster. Keeps rollout history for workloads."""
    why = validate_manifest(obj)
    if why:
        return False, why
    obj = copy.deepcopy(obj)
    md = obj.setdefault("metadata", {})
    kind = obj["kind"]
    if kind == "Namespace":
        state["cluster"]["namespaces"].setdefault(md["name"], {})
    elif kind not in CLUSTER_SCOPED:
        md["namespace"] = md.get("namespace") or default_ns
        if md["namespace"] not in state["cluster"]["namespaces"]:
            return False, f'namespaces "{md["namespace"]}" not found'
    key = obj_key(obj)
    old = state["cluster"]["objects"].get(key)
    if old is not None:
        for k in ("_history", "_revision", "_tracking", "status"):
            if k in old:
                obj[k] = copy.deepcopy(old[k])
        if kind in WORKLOADS and kind != "Job" and _template(old) != _template(obj):
            hist = obj.setdefault("_history", [])
            if _template(old) is not None:
                hist.append(copy.deepcopy(_template(old)))
            del hist[:-5]
            obj["_revision"] = int(old.get("_revision", 1)) + 1
    elif kind in WORKLOADS:
        obj["_revision"] = 1
    if kind in WORKLOADS and kind != "Job" and (old is None or _template(old) != _template(obj)):
        obj["_cfg"] = config_hashes(state, md.get("namespace") or "default", _template(obj) or {})
    elif old is not None and "_cfg" in old:
        obj["_cfg"] = old["_cfg"]
    state["cluster"]["objects"][key] = obj
    return True, ("configured" if old is not None else "created")


def _template(obj: dict):
    return ((obj.get("spec") or {}).get("template") or {}).get("spec")


def rollout_restart(state: dict, ns: str, name: str) -> tuple[bool, str]:
    obj = find(state, ns, "Deployment", name)
    if not obj:
        return False, f'Error from server (NotFound): deployments.apps "{name}" not found'
    obj["_cfg"] = config_hashes(state, ns, _template(obj) or {})
    obj["_revision"] = int(obj.get("_revision", 1)) + 1
    return True, f"deployment.apps/{name} restarted"


def rollout_undo(state: dict, ns: str, name: str) -> tuple[bool, str]:
    obj = find(state, ns, "Deployment", name)
    if not obj:
        return False, f'Error from server (NotFound): deployments.apps "{name}" not found'
    hist = obj.get("_history") or []
    if not hist:
        return False, f"error: no rollout history found for deployment/{name}"
    current = obj["spec"]["template"]["spec"]
    obj["spec"]["template"]["spec"] = hist.pop()
    hist.append(current)
    obj["_revision"] = int(obj.get("_revision", 1)) + 1
    return True, f"deployment.apps/{name} rolled back"


def pods_of(state: dict, o: dict) -> list[dict]:
    """The pods a Deployment currently has, derived from its rollout status (there are no Pod objects in the model)."""
    import hashlib
    st = workload_status(state, o)
    name = o["metadata"]["name"]
    tmpl = o["spec"]["template"]["spec"]

    def imgs(t: dict) -> str:
        return ", ".join(c.get("image", "") for c in t.get("containers", []))

    def pod(t: dict, i: int, status: str, ready: bool, message: str) -> dict:
        return {"name": f"{name}-{hashlib.md5(imgs(t).encode()).hexdigest()[:5]}-{i}", "status": status, "ready": ready,
                "image": imgs(t), "message": message}

    if st["health"] == "Healthy":
        return [pod(tmpl, i, "Running", True, "") for i in range(st["desired"])]
    pods = []
    if st.get("serving_template") is not None:
        pods = [pod(st["serving_template"], i, "Running", True, "previous revision, still serving") for i in range(st["desired"])]
    pods.append(pod(tmpl, 0, st.get("reason_code") or "NotReady", False, st.get("reason", "")))
    return pods


def selector_matches(selector: dict, labels: dict) -> bool:
    return bool(selector) and all((labels or {}).get(k) == v for k, v in selector.items())


def endpoints(state: dict, ns: str, svc_name: str) -> list[dict]:
    """Backends of a Service: the Deployments in its namespace whose pod labels contain its selector, with how many ready pods each has."""
    svc = find(state, ns, "Service", svc_name)
    if svc is None:
        return []
    sel = (svc.get("spec") or {}).get("selector") or {}
    out = []
    for dep in objects_of(state, "Deployment", ns):
        labels = (((dep.get("spec") or {}).get("template") or {}).get("metadata") or {}).get("labels") or {}
        if not selector_matches(sel, labels):
            continue
        st = workload_status(state, dep)
        ready = st["desired"] if st["health"] == "Healthy" or st.get("serving_template") is not None else 0
        out.append({"deployment": dep, "name": dep["metadata"]["name"], "ready": ready, "template": st.get("serving_template"), "status": st})
    return out


def comparable(obj: dict) -> dict:
    """The part of an object a diff should consider: no bookkeeping, no tracking labels, no runtime status."""
    o = {k: copy.deepcopy(v) for k, v in obj.items() if not k.startswith("_") and k != "status"}
    md = o.get("metadata") or {}
    o["metadata"] = {"name": md.get("name"), **({"namespace": md["namespace"]} if md.get("namespace") else {}),
                     **({"finalizers": list(md["finalizers"])} if md.get("finalizers") else {}),
                     **({"labels": {k: v for k, v in md["labels"].items() if not k.startswith(("app.kubernetes.io/instance", "kustomize.toolkit"))}}
                        if md.get("labels") else {}),
                     **({"annotations": {k: v for k, v in md["annotations"].items() if "argocd.argoproj.io" not in k and "fluxcd.io" not in k}}
                        if md.get("annotations") else {})}
    for k in ("labels", "annotations"):
        if k in o["metadata"] and not o["metadata"][k]:
            del o["metadata"][k]
    return o


def unified_diff(live: dict | None, desired: dict | None, name: str) -> str:
    a = repo.dump(comparable(live)).splitlines() if live else []
    b = repo.dump(comparable(desired)).splitlines() if desired else []
    return "\n".join(difflib.unified_diff(a, b, f"live/{name}", f"git/{name}", lineterm="", n=2))


def apply_json_pointer_ignore(obj: dict, pointers: list[str]) -> dict:
    """Remove the fields named by jsonPointers (as Argo CD ignoreDifferences does) from a comparable object."""
    out = copy.deepcopy(obj)
    for ptr in pointers:
        parts = [p.replace("~1", "/").replace("~0", "~") for p in ptr.strip("/").split("/") if p != ""]
        cur = out
        for p in parts[:-1]:
            cur = cur.get(p) if isinstance(cur, dict) else None
            if cur is None:
                break
        if isinstance(cur, dict) and parts:
            cur.pop(parts[-1], None)
    return out


_DNS = re.compile(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")


def valid_name(name: str) -> bool:
    return bool(name) and len(name) <= 253 and bool(_DNS.match(name))
