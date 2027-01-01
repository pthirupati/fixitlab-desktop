"""Kustomize, as built into `kubectl -k` and `kubectl kustomize`, over the lab's files (`state["files"]`).

Modelled: resources (files and directories, recursively), namespace, namePrefix, nameSuffix, commonLabels, labels,
commonAnnotations, images, replicas, configMapGenerator, secretGenerator (with the content hash suffix and the
reference rewriting that goes with it), generatorOptions and patches (strategic merge and JSON 6902, including
patchesStrategicMerge and patchesJson6902). Components, vars, replacements, Helm charts, remote bases and plugins are
not modelled: a kustomization that names one is refused rather than half built.
"""

from __future__ import annotations

import copy
import json
import posixpath

from . import k8s_model as M

FILE_NAMES = ("kustomization.yaml", "kustomization.yml", "Kustomization")
FIELDS = {"apiVersion", "kind", "metadata", "resources", "bases", "namespace", "namePrefix", "nameSuffix", "commonLabels",
          "labels", "commonAnnotations", "images", "replicas", "configMapGenerator", "secretGenerator", "generatorOptions",
          "patches", "patchesStrategicMerge", "patchesJson6902"}
UNMODELLED = {"components", "vars", "replacements", "helmCharts", "helmGlobals", "generators", "transformers", "validators",
              "configurations", "crds", "openapi", "buildMetadata", "sortOptions"}
ORDER = ["Namespace", "ResourceQuota", "StorageClass", "CustomResourceDefinition", "ServiceAccount", "Role", "ClusterRole",
         "RoleBinding", "ClusterRoleBinding", "ConfigMap", "Secret", "Service", "LimitRange", "PriorityClass",
         "PersistentVolume", "PersistentVolumeClaim", "Deployment", "StatefulSet", "DaemonSet", "CronJob", "Job",
         "PodDisruptionBudget"]
UNPREFIXED = ("Namespace", "CustomResourceDefinition")


def _error(message: str) -> M.K8sError:
    return M.K8sError(f"error: {message}")


def _load(files: dict, path: str) -> list[dict]:
    return M.load_yaml_docs(files[path])


def _join(base: str, name: str) -> str:
    return posixpath.normpath(name if name.startswith("/") else posixpath.join(base, name))


def _need_file(files: dict, base: str, name: str) -> str:
    path = _join(base, name)
    if path not in files:
        raise _error(f"evalsymlink failure on '{path}' : lstat {path}: no such file or directory")
    return path


def _is_dir(files: dict, path: str) -> bool:
    return any(p.startswith(path.rstrip("/") + "/") for p in files)


def _md(o: dict) -> dict:
    md = o.get("metadata")
    if not isinstance(md, dict):
        md = o["metadata"] = {}
    return md


def _names(o: dict) -> set:
    return {_md(o).get("name", "")} | o.get("_aliases", set())


def _rename(o: dict, name: str) -> None:
    o.setdefault("_aliases", set()).add(_md(o).get("name", ""))
    _md(o)["name"] = name


def _id(kind: str, name: str, api: str, ns: str) -> str:
    group, _, version = (api or "").rpartition("/")
    return f"{kind}.{version or '[noVer]'}.{group or '[noGrp]'}/{name}.{ns or '[noNs]'}"


def _pod_spec(o: dict) -> dict | None:
    kind, spec = o.get("kind"), o.get("spec")
    if not isinstance(spec, dict):
        return None
    if kind == "Pod":
        return spec
    if kind == "CronJob":
        spec = (spec.get("jobTemplate") or {}).get("spec") or {}
    return (spec.get("template") or {}).get("spec")


def _templates(o: dict) -> list[dict]:
    spec = o.get("spec")
    if not isinstance(spec, dict):
        return []
    if o.get("kind") == "CronJob":
        job = spec.get("jobTemplate")
        inner = ((job or {}).get("spec") or {}).get("template")
        return [t for t in (job, inner) if isinstance(t, dict)]
    return [spec["template"]] if isinstance(spec.get("template"), dict) else []


def _add(holder: dict, key: str, pairs: dict) -> None:
    current = holder.get(key)
    holder[key] = {**(current if isinstance(current, dict) else {}), **{k: str(v) for k, v in pairs.items()}}


def _label(o: dict, pairs: dict, selectors: bool, templates: bool) -> None:
    _add(_md(o), "labels", pairs)
    spec = o.get("spec")
    if templates or selectors:
        for tpl in _templates(o):
            _add(tpl.setdefault("metadata", {}), "labels", pairs)
    if not selectors or not isinstance(spec, dict):
        return
    kind = o.get("kind")
    if kind == "Service":
        _add(spec, "selector", pairs)
    elif kind in ("Deployment", "ReplicaSet", "StatefulSet", "DaemonSet"):
        _add(spec.setdefault("selector", {}), "matchLabels", pairs)
    elif kind == "PodDisruptionBudget":
        _add(spec.setdefault("selector", {}), "matchLabels", pairs)
    elif kind == "NetworkPolicy":
        _add(spec.setdefault("podSelector", {}), "matchLabels", pairs)


def _generate(files: dict, base: str, entry: dict, kind: str, options: dict) -> dict:
    name = entry.get("name")
    if not name:
        raise _error(f"{kind}Generator: a name is required")
    data: dict[str, str] = {}

    def put(key: str, value: str) -> None:
        if key in data:
            raise _error(f"cannot add key {key}, another key by that name already exists")
        data[key] = value

    for literal in entry.get("literals") or []:
        key, eq, value = str(literal).partition("=")
        if not eq:
            raise _error(f"invalid literal source {literal}, expected key=value")
        put(key, value.strip("\"'"))
    for source in entry.get("files") or []:
        key, eq, path = str(source).partition("=")
        if not eq:
            key, path = posixpath.basename(source), source
        put(key, files[_need_file(files, base, path)])
    for env in list(entry.get("envs") or []) + ([entry["env"]] if entry.get("env") else []):
        for line in files[_need_file(files, base, env)].splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                put(key.strip(), value)
    o = {"apiVersion": "v1", "kind": kind, "metadata": {"name": name}}
    if entry.get("namespace"):
        o["metadata"]["namespace"] = entry["namespace"]
    opts = {**options, **(entry.get("options") or {})}
    for field in ("labels", "annotations"):
        if opts.get(field):
            o["metadata"][field] = dict(opts[field])
    if kind == "Secret":
        o["type"] = entry.get("type") or "Opaque"
        o["data"] = {k: M.b64(v) for k, v in data.items()}
    else:
        o["data"] = data
    if opts.get("immutable"):
        o["immutable"] = True
    o["_hash"] = not opts.get("disableNameSuffixHash")
    o["_dir"] = base
    return o


def _generators(files: dict, base: str, kz: dict, objs: list[dict]) -> None:
    options = kz.get("generatorOptions") or {}
    for field, kind in (("configMapGenerator", "ConfigMap"), ("secretGenerator", "Secret")):
        for entry in kz.get(field) or []:
            made = _generate(files, base, entry, kind, options)
            behavior = entry.get("behavior") or "create"
            existing = next((o for o in objs if o.get("kind") == kind and made["metadata"]["name"] in _names(o)), None)
            if behavior == "create":
                if existing is not None:
                    raise _error(f"id {_id(kind, made['metadata']['name'], 'v1', '')} exists; behavior must be merge or replace")
                objs.append(made)
            elif behavior in ("merge", "replace"):
                if existing is None:
                    raise _error(f"id {_id(kind, made['metadata']['name'], 'v1', '')} does not exist; cannot merge or replace")
                existing["data"] = {**(existing.get("data") or {}), **made["data"]} if behavior == "merge" else made["data"]
            else:
                raise _error(f"invalid generator behavior {behavior}")


def _matches(o: dict, target: dict) -> bool:
    if target.get("kind") and o.get("kind") != target["kind"]:
        return False
    if target.get("name") and target["name"] not in _names(o):
        return False
    md = _md(o)
    if target.get("namespace") and md.get("namespace") not in (None, target["namespace"]):
        return False
    api = o.get("apiVersion", "")
    group, _, version = api.rpartition("/")
    if target.get("group") and group != target["group"]:
        return False
    if target.get("version") and version != target["version"]:
        return False
    selector = target.get("labelSelector")
    return not selector or M.label_selector_match(M.parse_label_selector(selector), md.get("labels") or {})


def _patch_text(files: dict, base: str, entry: dict) -> tuple[str, str]:
    if entry.get("path"):
        path = _need_file(files, base, entry["path"])
        return files[path], entry["path"]
    if entry.get("patch"):
        return str(entry["patch"]), "inline patch"
    raise _error("must specify one of patch and path")


def _apply_patch(objs: list[dict], text: str, target: dict | None, source: str) -> None:
    try:
        docs = [d for d in M.yaml.safe_load_all(text) if d is not None]
    except M.yaml.YAMLError as exc:
        raise _error(f"trouble configuring builtin PatchTransformer with config: {source}: yaml: {getattr(exc, 'problem', exc)}") from None
    if not docs:
        raise _error(f"patch {source} is empty")
    if isinstance(docs[0], list):  # JSON 6902 operations
        if not target:
            raise _error("must specify a target for JSON patch")
        chosen = [o for o in objs if _matches(o, target)]
        if not chosen:
            raise _error(f"no matches for Id {_id(target.get('kind', ''), target.get('name', ''), '', target.get('namespace', ''))}; "
                         f"failed to find unique target for patch {source}")
        for o in chosen:
            private = {k: v for k, v in o.items() if k.startswith("_")}
            patched = M.json_patch({k: v for k, v in o.items() if not k.startswith("_")}, docs[0])
            o.clear()
            o.update(patched, **private)
        return
    for doc in docs:
        md = doc.get("metadata") or {}
        if target:
            chosen = [o for o in objs if _matches(o, target)]
        else:
            chosen = [o for o in objs if o.get("kind") == doc.get("kind") and md.get("name") in _names(o)
                      and (not md.get("namespace") or _md(o).get("namespace") in (None, md["namespace"]))]
        if not chosen:
            ident = _id(doc.get("kind", ""), md.get("name", ""), doc.get("apiVersion", ""), md.get("namespace", ""))
            raise _error(f'no resource matches strategic merge patch "{ident}": no matches for Id {ident}; '
                         f"failed to find unique target for patch {ident}")
        for o in chosen:
            if doc.get("$patch") == "delete":
                objs.remove(o)
                continue
            body = copy.deepcopy(doc)
            body.pop("apiVersion", None)
            body.pop("kind", None)
            if isinstance(body.get("metadata"), dict):
                body["metadata"].pop("name", None)
                body["metadata"].pop("namespace", None)
            merged = M.strategic_merge(o, body)
            o.clear()
            o.update(merged)


def _patches(files: dict, base: str, kz: dict, objs: list[dict]) -> None:
    for entry in kz.get("patchesStrategicMerge") or []:
        if "\n" in entry:
            _apply_patch(objs, entry, None, "inline patch")
        else:
            _apply_patch(objs, files[_need_file(files, base, entry)], None, entry)
    for entry in list(kz.get("patches") or []) + list(kz.get("patchesJson6902") or []):
        text, source = _patch_text(files, base, entry)
        _apply_patch(objs, text, entry.get("target"), source)


def _images(objs: list[dict], images: list) -> None:
    for o in objs:
        spec = _pod_spec(o)
        if not spec:
            continue
        for c in (spec.get("containers") or []) + (spec.get("initContainers") or []):
            ref = str(c.get("image") or "")
            name, _, digest = ref.partition("@")
            tag = ""
            if ":" in name.rsplit("/", 1)[-1]:
                name, tag = name.rsplit(":", 1)
            for entry in images:
                if entry.get("name") != name:
                    continue
                new = entry.get("newName") or name
                if entry.get("digest"):
                    c["image"] = f"{new}@{entry['digest']}"
                elif entry.get("newTag") is not None:
                    c["image"] = f"{new}:{entry['newTag']}"
                else:
                    c["image"] = new + (f":{tag}" if tag else "") + (f"@{digest}" if digest else "")


def _build_dir(files: dict, base: str, seen: tuple) -> list[dict]:
    if base in seen:
        raise _error(f"cycle detected: '{base}' includes itself")
    found = [posixpath.join(base, n) for n in FILE_NAMES if posixpath.join(base, n) in files]
    if not found:
        raise _error(f"unable to find one of 'kustomization.yaml', 'kustomization.yml' or 'Kustomization' in directory '{base}'")
    if len(found) > 1:
        raise _error(f"Found multiple kustomization files under: {base}")
    docs = _load(files, found[0])
    kz = docs[0] if docs else {}
    if not kz:
        raise _error("kustomization.yaml is empty")
    for field in kz:
        if field in UNMODELLED:
            raise _error(f"the kustomization field {field!r} is not available in this lab terminal")
        if field not in FIELDS:
            raise _error(f'invalid Kustomization: json: unknown field "{field}"')

    objs: list[dict] = []
    for res in list(kz.get("resources") or []) + list(kz.get("bases") or []):
        if str(res).startswith(("http://", "https://", "github.com/", "git@")):
            raise _error(f"accumulating resources: {res}: this lab terminal has no internet access")
        path = _join(base, str(res))
        if path in files:
            for d in _load(files, path):
                if not d.get("kind") or not _md(d).get("name"):
                    raise _error(f"accumulating resources from '{res}': missing kind or metadata.name")
                d["_dir"] = base
                objs.append(d)
        elif _is_dir(files, path):
            objs.extend(_build_dir(files, path, seen + (base,)))
        else:
            raise _error(f"accumulating resources: accumulation err='accumulating resources from '{res}': evalsymlink failure on "
                         f"'{path}' : lstat {path}: no such file or directory'")

    _generators(files, base, kz, objs)
    _patches(files, base, kz, objs)

    ns = kz.get("namespace")
    if ns:
        for o in objs:
            if o.get("kind") == "Namespace":
                _rename(o, ns)
            elif o.get("kind") not in M.KINDS or M.namespaced(o["kind"]):
                _md(o)["namespace"] = ns
            if o.get("kind") in ("RoleBinding", "ClusterRoleBinding"):
                for s in o.get("subjects") or []:
                    if s.get("kind") == "ServiceAccount":
                        s["namespace"] = ns
    prefix, suffix = kz.get("namePrefix") or "", kz.get("nameSuffix") or ""
    if prefix or suffix:
        for o in objs:
            if o.get("kind") not in UNPREFIXED:
                _rename(o, f"{prefix}{_md(o).get('name', '')}{suffix}")
    for o in objs:
        if kz.get("commonLabels"):
            _label(o, kz["commonLabels"], True, True)
        for entry in kz.get("labels") or []:
            _label(o, entry.get("pairs") or {}, bool(entry.get("includeSelectors")), bool(entry.get("includeTemplates")))
        if kz.get("commonAnnotations"):
            _add(_md(o), "annotations", kz["commonAnnotations"])
            for tpl in _templates(o):
                _add(tpl.setdefault("metadata", {}), "annotations", kz["commonAnnotations"])
    _images(objs, kz.get("images") or [])
    for entry in kz.get("replicas") or []:
        chosen = [o for o in objs if o.get("kind") in ("Deployment", "StatefulSet", "ReplicaSet") and entry.get("name") in _names(o)]
        if not chosen:
            raise _error(f"resource with name {entry.get('name')} does not match a config with the following GVK "
                         "[Deployment.[noVer].[noGrp] ReplicaSet.[noVer].[noGrp] StatefulSet.[noVer].[noGrp]]")
        for o in chosen:
            o.setdefault("spec", {})["replicas"] = entry.get("count")
    return objs


def _references(o: dict):
    """(holder, key, referenced kind) for every by-name reference kustomize keeps up to date."""
    spec = _pod_spec(o)
    if spec:
        for v in spec.get("volumes") or []:
            if v.get("configMap"):
                yield v["configMap"], "name", "ConfigMap"
            if v.get("secret"):
                yield v["secret"], "secretName", "Secret"
            if v.get("persistentVolumeClaim"):
                yield v["persistentVolumeClaim"], "claimName", "PersistentVolumeClaim"
            for src in (v.get("projected") or {}).get("sources") or []:
                if src.get("configMap"):
                    yield src["configMap"], "name", "ConfigMap"
                if src.get("secret"):
                    yield src["secret"], "name", "Secret"
        for c in (spec.get("containers") or []) + (spec.get("initContainers") or []):
            for e in c.get("envFrom") or []:
                if e.get("configMapRef"):
                    yield e["configMapRef"], "name", "ConfigMap"
                if e.get("secretRef"):
                    yield e["secretRef"], "name", "Secret"
            for e in c.get("env") or []:
                src = e.get("valueFrom") or {}
                if src.get("configMapKeyRef"):
                    yield src["configMapKeyRef"], "name", "ConfigMap"
                if src.get("secretKeyRef"):
                    yield src["secretKeyRef"], "name", "Secret"
        for s in spec.get("imagePullSecrets") or []:
            yield s, "name", "Secret"
        yield spec, "serviceAccountName", "ServiceAccount"
    top = o.get("spec") if isinstance(o.get("spec"), dict) else {}
    if o.get("kind") == "Ingress":
        backends = [top.get("defaultBackend")] + [p.get("backend") for r in top.get("rules") or []
                                                  for p in (r.get("http") or {}).get("paths") or []]
        for b in backends:
            if b and b.get("service"):
                yield b["service"], "name", "Service"
        for tls in top.get("tls") or []:
            yield tls, "secretName", "Secret"
    elif o.get("kind") == "HorizontalPodAutoscaler" and top.get("scaleTargetRef"):
        yield top["scaleTargetRef"], "name", top["scaleTargetRef"].get("kind")
    elif o.get("kind") == "StatefulSet":
        yield top, "serviceName", "Service"
    elif o.get("kind") in ("RoleBinding", "ClusterRoleBinding"):
        ref = o.get("roleRef") or {}
        yield ref, "name", ref.get("kind")
        for s in o.get("subjects") or []:
            if s.get("kind") == "ServiceAccount":
                yield s, "name", "ServiceAccount"


def _fix_references(objs: list[dict]) -> None:
    for o in objs:
        here = o.get("_dir", "")
        for holder, key, kind in _references(o):
            value = holder.get(key)
            if not value:
                continue
            found = [t for t in objs if t.get("kind") == kind and value in _names(t)]
            if found:  # two bases may use one name: the object from the nearest directory is the one meant
                best = max(found, key=lambda t: len(posixpath.commonpath([here or "/", t.get("_dir") or "/"])))
                holder[key] = _md(best)["name"]


def build(files: dict, directory: str) -> list[dict]:
    """The manifests `kubectl kustomize <directory>` renders, in apply order."""
    if directory in files:
        raise _error(f"must build at directory: '{directory}': file is not directory")
    if not _is_dir(files, directory):
        raise _error(f"must build at directory: not a valid directory: evalsymlink failure on '{directory}' : lstat {directory}: "
                     "no such file or directory")
    try:
        objs = copy.deepcopy(_build_dir(files, directory, ()))
        for o in objs:
            if o.pop("_hash", False):
                digest = M.det_hash(json.dumps({"kind": o["kind"], "data": o.get("data"), "type": o.get("type")}, sort_keys=True))
                _rename(o, f"{_md(o)['name']}-{digest}")
        _fix_references(objs)
    except (AttributeError, TypeError, KeyError):
        raise _error("invalid Kustomization: a field does not have the shape kustomize expects") from None
    seen = set()
    for o in objs:
        ident = (o.get("kind"), _md(o).get("namespace", ""), _md(o).get("name"))
        if ident in seen:
            raise _error(f"may not add resource with an already registered id: {_id(ident[0], ident[2], o.get('apiVersion', ''), ident[1])}")
        seen.add(ident)
    objs.sort(key=lambda o: ORDER.index(o["kind"]) if o.get("kind") in ORDER else len(ORDER))
    return [{k: v for k, v in o.items() if not k.startswith("_")} for o in objs]
