"""Object model for the graded Kubernetes labs.

A graded lab keeps the cluster as API-shaped objects (`apiVersion/kind/metadata/spec/status`) under `state["objs"]`:
`state["objs"][kind]["<namespace>/<name>"]` (cluster-scoped kinds use an empty namespace). Controllers in
`k8s_ctl.py` derive every status field from the spec (replica sets, scheduling, image pull, container start, probes,
volume binding, endpoints), so a fix is only visible when the spec really is correct. The flat lists the console reads
(`pods`, `deployments`, ...) are a projection regenerated after every change (`k8s_ctl.project`).

This is a training model of Kubernetes v1.30 semantics, not a real cluster: it has no container runtime. What a
container does is decided from a small per-image contract (listen port, health paths, required environment, ...) kept
in `state["registry"]`. Each lab states what it simplifies.
"""

from __future__ import annotations

import contextvars
import copy
import functools
import hashlib
import json
import math
import re
from collections.abc import Mapping
from typing import Any, Iterable

import yaml

SERVER_VERSION = "v1.30.4"

# kind -> (plural, apiVersion, namespaced, short names)
KINDS: dict[str, tuple[str, str, bool, tuple[str, ...]]] = {
    "Pod": ("pods", "v1", True, ("po",)),
    "Deployment": ("deployments", "apps/v1", True, ("deploy",)),
    "ReplicaSet": ("replicasets", "apps/v1", True, ("rs",)),
    "DaemonSet": ("daemonsets", "apps/v1", True, ("ds",)),
    "StatefulSet": ("statefulsets", "apps/v1", True, ("sts",)),
    "Job": ("jobs", "batch/v1", True, ()),
    "CronJob": ("cronjobs", "batch/v1", True, ("cj",)),
    "HorizontalPodAutoscaler": ("horizontalpodautoscalers", "autoscaling/v2", True, ("hpa",)),
    "LimitRange": ("limitranges", "v1", True, ("limits",)),
    "Service": ("services", "v1", True, ("svc",)),
    "Endpoints": ("endpoints", "v1", True, ("ep",)),
    "ConfigMap": ("configmaps", "v1", True, ("cm",)),
    "Secret": ("secrets", "v1", True, ()),
    "PersistentVolumeClaim": ("persistentvolumeclaims", "v1", True, ("pvc",)),
    "ServiceAccount": ("serviceaccounts", "v1", True, ("sa",)),
    "Role": ("roles", "rbac.authorization.k8s.io/v1", True, ()),
    "RoleBinding": ("rolebindings", "rbac.authorization.k8s.io/v1", True, ()),
    "Ingress": ("ingresses", "networking.k8s.io/v1", True, ("ing",)),
    "NetworkPolicy": ("networkpolicies", "networking.k8s.io/v1", True, ("netpol",)),
    "ResourceQuota": ("resourcequotas", "v1", True, ("quota",)),
    "PodDisruptionBudget": ("poddisruptionbudgets", "policy/v1", True, ("pdb",)),
    "Node": ("nodes", "v1", False, ("no",)),
    "Namespace": ("namespaces", "v1", False, ("ns",)),
    "PersistentVolume": ("persistentvolumes", "v1", False, ("pv",)),
    "StorageClass": ("storageclasses", "storage.k8s.io/v1", False, ("sc",)),
    "ClusterRole": ("clusterroles", "rbac.authorization.k8s.io/v1", False, ()),
    "ClusterRoleBinding": ("clusterrolebindings", "rbac.authorization.k8s.io/v1", False, ()),
    "IngressClass": ("ingressclasses", "networking.k8s.io/v1", False, ()),
    "GatewayClass": ("gatewayclasses", "gateway.networking.k8s.io/v1", False, ("gc",)),
    "Gateway": ("gateways", "gateway.networking.k8s.io/v1", True, ("gtw",)),
    "HTTPRoute": ("httproutes", "gateway.networking.k8s.io/v1", True, ()),
    "ValidatingAdmissionPolicy": ("validatingadmissionpolicies", "admissionregistration.k8s.io/v1", False, ()),
    "ValidatingAdmissionPolicyBinding": ("validatingadmissionpolicybindings", "admissionregistration.k8s.io/v1", False, ()),
    "ValidatingWebhookConfiguration": ("validatingwebhookconfigurations", "admissionregistration.k8s.io/v1", False, ()),
    "VerticalPodAutoscaler": ("verticalpodautoscalers", "autoscaling.k8s.io/v1", True, ("vpa",)),
    "DeviceConfig": ("deviceconfigs", "amd.com/v1alpha1", True, ()),
    "PriorityClass": ("priorityclasses", "scheduling.k8s.io/v1", False, ("pc",)),
    "RuntimeClass": ("runtimeclasses", "node.k8s.io/v1", False, ()),
    "CustomResourceDefinition": ("customresourcedefinitions", "apiextensions.k8s.io/v1", False, ("crd", "crds")),
    "VolumeSnapshot": ("volumesnapshots", "snapshot.storage.k8s.io/v1", True, ("vs",)),
    "VolumeSnapshotClass": ("volumesnapshotclasses", "snapshot.storage.k8s.io/v1", False, ("vsclass", "vsclasses")),
    "VolumeSnapshotContent": ("volumesnapshotcontents", "snapshot.storage.k8s.io/v1", False, ("vsc", "vscs")),
}

# --------------------------------------------------------------------------- kinds added by CustomResourceDefinitions
# The tables below are the built-in kinds plus whatever CRDs the cluster being worked on holds. Which cluster that is
# comes from `scoped`, which wraps every entry point that takes a state.

_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("k8s_active_state", default=None)


def scoped(fn):
    """Make the custom resource kinds of `fn`'s first argument (a cluster state) known while it runs."""
    @functools.wraps(fn)
    def wrapper(state, *args, **kwargs):
        token = _ACTIVE.set(state)
        try:
            return fn(state, *args, **kwargs)
        finally:
            _ACTIVE.reset(token)
    return wrapper


def custom_definitions() -> dict[str, dict]:
    """{kind: CustomResourceDefinition} for the active cluster."""
    state = _ACTIVE.get()
    crds = ((state or {}).get("objs") or {}).get("CustomResourceDefinition") or {}
    return {d["spec"]["names"]["kind"]: d for d in crds.values()}


def crd_version(crd: dict) -> str:
    """The preferred served version: what `kubectl get` shows."""
    served = [v for v in crd["spec"]["versions"] if v.get("served")] or crd["spec"]["versions"]
    return next((v["name"] for v in served if v.get("storage")), served[0]["name"])


def _custom_kinds() -> dict[str, tuple]:
    extra: dict = {}
    if (_ACTIVE.get() or {}).get("openshift"):
        from . import k8s_openshift
        extra = dict(k8s_openshift.KINDS)
    return extra | {kind: (d["spec"]["names"]["plural"], f'{d["spec"]["group"]}/{crd_version(d)}', d["spec"]["scope"] == "Namespaced",
                   tuple(d["spec"]["names"].get("shortNames") or ()))
            for kind, d in custom_definitions().items()}


class _Table(Mapping):
    def __init__(self, base: dict, extra):
        self.base, self.extra = base, extra

    def __getitem__(self, k):
        if k in self.base:
            return self.base[k]
        return self.extra()[k]

    def __iter__(self):
        yield from self.base
        yield from (k for k in self.extra() if k not in self.base)

    def __len__(self):
        return sum(1 for _ in self)


BUILTIN_KINDS = KINDS
KINDS = _Table(BUILTIN_KINDS, _custom_kinds)


class _Order:
    def __iter__(self):
        return iter(KINDS)


KIND_ORDER = _Order()
PLURAL = _Table({v[0]: k for k, v in BUILTIN_KINDS.items()}, lambda: {v[0]: k for k, v in _custom_kinds().items()})
SHORT = _Table({s: k for k, v in BUILTIN_KINDS.items() for s in v[3]},
               lambda: {s: k for k, v in _custom_kinds().items() for s in v[3]})
SINGULAR = _Table({k.lower(): k for k in BUILTIN_KINDS},
                  lambda: {(d["spec"]["names"].get("singular") or k.lower()): k for k, d in custom_definitions().items()})
GROUP = _Table({k: (v[1].split("/")[0] if "/" in v[1] else "") for k, v in BUILTIN_KINDS.items()},
               lambda: {k: v[1].split("/")[0] for k, v in _custom_kinds().items()})


class K8sError(Exception):
    """An API-server style failure. `str(e)` is the kubectl text (`Error from server (...)`)."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def resolve_kind(word: str) -> str | None:
    w = (word or "").lower().split(".")[0]
    if w in PLURAL:
        return PLURAL[w]
    if w in SHORT:
        return SHORT[w]
    if w in SINGULAR:
        return SINGULAR[w]
    return None


def namespaced(kind: str) -> bool:
    return KINDS[kind][2]


def key(kind: str, ns: str, name: str) -> str:
    return f"{ns if namespaced(kind) else ''}/{name}"


def objs(state: dict, kind: str) -> dict:
    return state.setdefault("objs", {}).setdefault(kind, {})


def get(state: dict, kind: str, ns: str, name: str) -> dict | None:
    return objs(state, kind).get(key(kind, ns, name))


def listing(state: dict, kind: str, ns: str | None = None) -> list[dict]:
    items = list(objs(state, kind).values())
    if ns and namespaced(kind):
        items = [o for o in items if o["metadata"].get("namespace") == ns]
    return sorted(items, key=lambda o: (o["metadata"].get("namespace", ""), o["metadata"]["name"]))


def meta(o: dict) -> dict:
    return o["metadata"]


def ns_of(o: dict) -> str:
    return o["metadata"].get("namespace", "")


def name_of(o: dict) -> str:
    return o["metadata"]["name"]


def labels_of(o: dict) -> dict:
    return o["metadata"].get("labels") or {}


def next_seq(state: dict) -> int:
    state["seq"] = int(state.get("seq") or 0) + 1
    return state["seq"]


def new_uid(state: dict) -> str:
    h = hashlib.blake2b(f"{state.get('seed', 'k8s')}-{next_seq(state)}".encode(), digest_size=8).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}"


def det_hash(data: Any, n: int = 10) -> str:
    """Deterministic lowercase-alphanumeric hash (pod-template-hash style). Never Python's salted hash()."""
    raw = hashlib.blake2b(json.dumps(data, sort_keys=True, default=str).encode(), digest_size=16).digest()
    alphabet = "bcdfghjklmnpqrstvwxz2456789"
    num = int.from_bytes(raw, "big")
    out = ""
    for _ in range(n):
        num, r = divmod(num, len(alphabet))
        out += alphabet[r]
    return out


def det_suffix(seed: str, n: int = 5) -> str:
    return det_hash(seed, n)


# --------------------------------------------------------------------------- quantities / ages

def parse_cpu(q: Any) -> int:
    """Millicores."""
    if q is None or q == "":
        return 0
    s = str(q).strip()
    if s.endswith("m"):
        return int(float(s[:-1]))
    return int(round(float(s) * 1000))


_MEM = {"Ki": 1024, "Mi": 1024 ** 2, "Gi": 1024 ** 3, "Ti": 1024 ** 4, "k": 1000, "K": 1000, "M": 1000 ** 2,
        "G": 1000 ** 3, "T": 1000 ** 4}


def parse_mem(q: Any) -> int:
    """Bytes."""
    if q is None or q == "":
        return 0
    s = str(q).strip()
    m = re.fullmatch(r"([0-9.]+)([A-Za-z]*)", s)
    if not m:
        raise K8sError(f'quantities must match the regular expression \'^([+-]?[0-9.]+)([eEinumkKMGTP]*[-+]?[0-9]*)$\': "{q}"')
    num, unit = m.groups()
    if unit and unit not in _MEM:
        raise K8sError(f'unable to parse quantity "{q}"')
    return int(float(num) * _MEM.get(unit, 1))


def fmt_cpu(m: int) -> str:
    return f"{m // 1000}" if m % 1000 == 0 else f"{m}m"


def fmt_mem(b: int) -> str:
    for unit, mult in (("Gi", 1024 ** 3), ("Mi", 1024 ** 2), ("Ki", 1024)):
        if b % mult == 0 and b >= mult:
            return f"{b // mult}{unit}"
    return str(b)


def fmt_age(seconds: float) -> str:
    s = int(max(0, seconds))
    if s < 120:
        return f"{s}s"
    if s < 600:
        return f"{s // 60}m{s % 60}s" if s % 60 else f"{s // 60}m"
    if s < 7200:
        return f"{s // 60}m"
    if s < 172800:
        h = s // 3600
        m = (s % 3600) // 60
        return f"{h}h{m}m" if m and h < 8 else f"{h}h"
    return f"{s // 86400}d"


def age(state: dict, o: dict) -> str:
    return fmt_age(int(state.get("clock", 0)) - int(o["metadata"].get("_t", 0)))


# --------------------------------------------------------------------------- selectors

def sel_match(selector: Any, labels: dict) -> bool:
    """Label selector in either form: a flat map (Service) or {matchLabels, matchExpressions}."""
    if not selector:
        return True
    labels = labels or {}
    if "matchLabels" in selector or "matchExpressions" in selector:
        for k, v in (selector.get("matchLabels") or {}).items():
            if labels.get(k) != v:
                return False
        for ex in selector.get("matchExpressions") or []:
            k, op, vals = ex.get("key"), ex.get("operator"), ex.get("values") or []
            if op == "In" and labels.get(k) not in vals:
                return False
            if op == "NotIn" and labels.get(k) in vals:
                return False
            if op == "Exists" and k not in labels:
                return False
            if op == "DoesNotExist" and k in labels:
                return False
        return True
    return all(labels.get(k) == v for k, v in selector.items())


def parse_label_selector(text: str) -> list[tuple[str, str, list[str]]]:
    out = []
    for part in re.split(r",(?![^()]*\))", text or ""):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"([\w./-]+)\s+(in|notin)\s+\(([^)]*)\)", part)
        if m:
            out.append((m.group(1), "in" if m.group(2) == "in" else "notin", [v.strip() for v in m.group(3).split(",")]))
        elif "!=" in part:
            k, v = part.split("!=", 1)
            out.append((k.strip(), "!=", [v.strip()]))
        elif "==" in part or "=" in part:
            k, v = re.split(r"==?", part, 1)
            out.append((k.strip(), "=", [v.strip()]))
        elif part.startswith("!"):
            out.append((part[1:], "!", []))
        else:
            out.append((part, "exists", []))
    return out


def label_selector_match(sel: list, labels: dict) -> bool:
    for k, op, vals in sel:
        have = labels.get(k)
        if op == "=" and have != vals[0]:
            return False
        if op == "!=" and have == vals[0]:
            return False
        if op == "in" and have not in vals:
            return False
        if op == "notin" and have in vals:
            return False
        if op == "exists" and k not in labels:
            return False
        if op == "!" and k in labels:
            return False
    return True


# --------------------------------------------------------------------------- merge / patch / apply

_MERGE_KEYS = {"containers": "name", "initContainers": "name", "env": "name", "volumes": "name",
               "volumeMounts": "mountPath", "imagePullSecrets": "name", "envFrom": None, "tolerations": "key",
               "conditions": "type", "subjects": None, "rules": None, "paths": "path", "ingress": None,
               "egress": None, "hosts": None, "topologySpreadConstraints": None}


def _list_key(field: str, items: list) -> str | None:
    if field == "ports" and items and isinstance(items[0], dict):
        return "containerPort" if "containerPort" in items[0] else "port"
    return _MERGE_KEYS.get(field)


def strategic_merge(live: Any, patch: Any, field: str = "") -> Any:
    """Kubernetes strategic-merge-patch for the fields the labs use: maps merge, `null` deletes, and lists of
    objects with a merge key (containers, env, volumes, ports, ...) merge by that key."""
    if isinstance(patch, dict) and isinstance(live, dict):
        out = copy.deepcopy(live)
        for k, v in patch.items():
            if k == "$patch":
                continue
            if v is None:
                out.pop(k, None)
            elif k in out:
                out[k] = strategic_merge(out[k], v, k)
            else:
                out[k] = copy.deepcopy(_strip_null(v))
        return out
    if isinstance(patch, list) and isinstance(live, list):
        mk = _list_key(field, patch + live)
        if mk and all(isinstance(x, dict) for x in patch + live):
            out = [copy.deepcopy(x) for x in live]
            for item in patch:
                idx = next((i for i, x in enumerate(out) if x.get(mk) == item.get(mk)), None)
                if item.get("$patch") == "delete":
                    if idx is not None:
                        out.pop(idx)
                elif idx is None:
                    out.append(copy.deepcopy(item))
                else:
                    out[idx] = strategic_merge(out[idx], item, field)
            return out
        return copy.deepcopy(patch)
    return copy.deepcopy(patch)


def _strip_null(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _strip_null(x) for k, x in v.items() if x is not None}
    return v


def json_merge(live: Any, patch: Any) -> Any:
    """RFC 7386 JSON merge patch (`kubectl patch --type=merge`): lists are replaced wholesale."""
    if isinstance(patch, dict):
        out = copy.deepcopy(live) if isinstance(live, dict) else {}
        for k, v in patch.items():
            if v is None:
                out.pop(k, None)
            else:
                out[k] = json_merge(out.get(k), v)
        return out
    return copy.deepcopy(patch)


def json_patch(live: dict, ops: list) -> dict:
    """RFC 6902 add/replace/remove/test on JSON pointers (`kubectl patch --type=json`)."""
    doc = copy.deepcopy(live)
    for op in ops:
        path = [p.replace("~1", "/").replace("~0", "~") for p in str(op.get("path", "")).split("/")[1:]]
        verb = op.get("op")
        if not path:
            raise K8sError("the server rejected our request due to an error in our request")
        parent = doc
        try:
            for p in path[:-1]:
                parent = parent[int(p)] if isinstance(parent, list) else parent[p]
            last = path[-1]
            if verb in ("add", "replace"):
                if isinstance(parent, list):
                    if last == "-":
                        parent.append(op["value"])
                    elif verb == "add":
                        parent.insert(int(last), op["value"])
                    else:
                        parent[int(last)] = op["value"]
                else:
                    if verb == "replace" and last not in parent:
                        raise KeyError(last)
                    parent[last] = op["value"]
            elif verb == "remove":
                if isinstance(parent, list):
                    parent.pop(int(last))
                else:
                    del parent[last]
            else:
                raise K8sError(f"unsupported json patch op {verb!r}")
        except (KeyError, IndexError, TypeError, ValueError):
            raise K8sError(f"the server rejected our request due to an error in our request: json patch path "
                           f"{op.get('path')} does not exist") from None
    return doc


def prune_removed(last: Any, new: Any, field: str = "") -> Any:
    """Patch (as a strategic-merge fragment) that deletes what the previous `kubectl apply` set and this one dropped."""
    if isinstance(last, dict) and isinstance(new, dict):
        out: dict = {}
        for k, v in last.items():
            if k not in new:
                out[k] = None
            else:
                sub = prune_removed(v, new[k], k)
                if sub:
                    out[k] = sub
        return out
    if isinstance(last, list) and isinstance(new, list):
        mk = _list_key(field, last + new)
        if mk and all(isinstance(x, dict) for x in last + new):
            out_list = []
            new_keys = {x.get(mk) for x in new}
            for item in last:
                if item.get(mk) not in new_keys:
                    out_list.append({mk: item.get(mk), "$patch": "delete"})
                else:
                    cur = next(x for x in new if x.get(mk) == item.get(mk))
                    sub = prune_removed(item, cur, field)
                    if sub:
                        out_list.append({mk: item.get(mk), **sub})
            return out_list
    return {}


# --------------------------------------------------------------------------- YAML

def load_yaml_docs(text: str) -> list[dict]:
    try:
        docs = [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        raise K8sError(f"error: error parsing STDIN: error converting YAML to JSON: yaml: line "
                       f"{mark.line + 1 if mark else '?'}: {getattr(exc, 'problem', 'invalid YAML')}{where}") from None
    out = []
    for d in docs:
        if not isinstance(d, dict):
            raise K8sError("error: error validating data: invalid object to validate (expected a map)")
        if d.get("kind") == "List" and isinstance(d.get("items"), list):
            out.extend(d["items"])
        else:
            out.append(d)
    return out


class _LiteralDumper(yaml.SafeDumper):
    """kubectl prints multi-line strings (a Corefile, a script) as `|` block scalars; so does this."""


def _repr_str(dumper: yaml.SafeDumper, data: str):
    if "\n" in data and "\r" not in data and not any(line != line.rstrip() for line in data.split("\n")):
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


_LiteralDumper.add_representer(str, _repr_str)


def dump_yaml(obj: Any) -> str:
    return yaml.dump(_public(obj), Dumper=_LiteralDumper, sort_keys=True, default_flow_style=False, width=1000)


def _public(o: Any) -> Any:
    """Drop engine-private fields (leading underscore) from anything shown to the learner."""
    if isinstance(o, dict):
        return {k: _public(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, list):
        return [_public(v) for v in o]
    return o


def public(o: Any) -> Any:
    return _public(copy.deepcopy(o))


# --------------------------------------------------------------------------- images

def parse_image(ref: str) -> tuple[str, str, str]:
    """(registry host, repository, tag). A digest is returned as the tag `@sha256:...`."""
    ref = (ref or "").strip()
    digest = ""
    if "@" in ref:
        ref, digest = ref.split("@", 1)
        digest = "@" + digest
    tag = "latest"
    last = ref.rsplit("/", 1)[-1]
    if ":" in last:
        ref, tag = ref.rsplit(":", 1)
    if digest:
        tag = digest
    parts = ref.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        host, repo = parts[0], "/".join(parts[1:])
    else:
        host, repo = "docker.io", "/".join(parts)
        if "/" not in repo:
            repo = "library/" + repo
    return host, repo, tag


def lookup_image(state: dict, ref: str) -> tuple[dict | None, str, dict | None]:
    """(registry entry, failure reason or '', image definition with tag overrides applied)."""
    host, repo, tag = parse_image(ref)
    reg = (state.get("registry") or {}).get(host)
    if reg is None:
        return None, f'dial tcp: lookup {host} on 10.96.0.10:53: no such host', None
    entry = (reg.get("repos") or {}).get(repo)
    if entry is None:
        return reg, "NOTFOUND", None
    tags = entry.get("tags") or {}
    if tag not in tags:
        return reg, "MANIFEST", None
    d = copy.deepcopy(entry.get("def") or {})
    d.update(tags[tag] or {})
    return reg, "", d


def b64(s: str) -> str:
    import base64
    return base64.b64encode(s.encode()).decode()


def unb64(s: str) -> str:
    import base64
    try:
        return base64.b64decode(s.encode()).decode()
    except Exception:
        return ""
