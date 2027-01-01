"""A small `helm` (v3) for the lab terminal, working on the same object model as kubectl.

Releases are stored the way Helm 3 stores them: one Secret per revision (`sh.helm.release.v1.<name>.v<N>`, type `helm.sh/release.v1`)
in the release namespace, so `kubectl get secrets` shows them and a release can be inspected, rolled back and uninstalled from
what is actually in the cluster. Charts come from a tiny built-in repository (`fixitlab`): templates are rendered with a Go-template
subset (values, if/range/with, quote/default pipes), the result is applied through the same API layer as `kubectl apply`, and every
object carries Helm's ownership labels and annotations, so installing over an object Helm does not own fails exactly as it does for real.

Your own charts are read from the lab's files (`helm create`, `helm lint`, `helm install NAME ./chart`), with named templates,
dependencies (`helm dependency update`, from a chart directory or the built-in repository) and pre/post install and upgrade hooks.

Simplified: repository charts are built in (nothing is downloaded), there are no chart tests or library charts, a dependency
is unpacked into charts/ as a directory, `--wait` checks workload readiness, and release records are plain JSON rather than
gzip+base64.
"""

from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

import yaml

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_describe as D
from . import k8s_gpu
from . import k8s_hami
from . import k8s_ray
from . import k8s_kubectl_ext as KX
from . import k8s_model as M
from .k8s_model import K8sError

REPO_URL = "https://charts.fixitlab.local"
HELM_VERSION = "v3.14.4"

DEPLOYMENT_TPL = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}
  labels:
    app.kubernetes.io/name: webapp
    app.kubernetes.io/instance: {{ .Release.Name }}
    app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      app.kubernetes.io/name: webapp
      app.kubernetes.io/instance: {{ .Release.Name }}
  template:
    metadata:
      labels:
        app.kubernetes.io/name: webapp
        app.kubernetes.io/instance: {{ .Release.Name }}
    spec:
      containers:
      - name: webapp
        image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
        ports:
        - name: http
          containerPort: 80
        {{- if .Values.env }}
        env:
        {{- range $k, $v := .Values.env }}
        - name: {{ $k }}
          value: {{ $v | quote }}
        {{- end }}
        {{- end }}
"""

SERVICE_TPL = """apiVersion: v1
kind: Service
metadata:
  name: {{ .Release.Name }}
  labels:
    app.kubernetes.io/name: webapp
    app.kubernetes.io/instance: {{ .Release.Name }}
spec:
  selector:
    app.kubernetes.io/name: webapp
    app.kubernetes.io/instance: {{ .Release.Name }}
  ports:
  - name: http
    port: {{ .Values.service.port }}
    targetPort: http
"""

CHARTS: dict[str, dict] = {
    "fixitlab/webapp": {
        "name": "webapp", "version": "1.4.2", "appVersion": "2.3.0", "description": "A web application: one Deployment and one Service",
        "values": {"replicaCount": 2, "image": {"repository": "registry.fixitlab.local/shop/web", "tag": "2.3.0"}, "service": {"port": 80}, "env": {}},
        "templates": {"deployment.yaml": DEPLOYMENT_TPL, "service.yaml": SERVICE_TPL},
    },
    "fixitlab/cache": {
        "name": "cache", "version": "0.3.1", "appVersion": "7.2.4", "description": "A Redis cache",
        "values": {"replicaCount": 1, "image": {"repository": "docker.io/library/redis", "tag": "7.2.4"}, "service": {"port": 6379}, "env": {}},
        "templates": {"deployment.yaml": DEPLOYMENT_TPL.replace("webapp", "cache").replace("containerPort: 80", "containerPort: 6379"),
                      "service.yaml": SERVICE_TPL.replace("webapp", "cache")},
    },
}
CHARTS["nvidia/gpu-operator"] = k8s_gpu.OPERATOR_CHART
CHARTS["rocm/gpu-operator-charts"] = k8s_gpu.AMD_OPERATOR_CHART
CHARTS.update(k8s_hami.CHARTS)
CHARTS[k8s_ray.CHART_REF] = k8s_ray.CHART

FLAG_VALUE = {"-n", "--namespace", "--set", "--set-string", "-f", "--values", "--version", "--revision", "--timeout", "-o", "--output", "--repo",
              "--description", "--kube-context", "--max", "--history-max", "-l", "--selector"}


class HArgs:
    def __init__(self, tokens: list[str]) -> None:
        self.pos: list[str] = []
        self.val: dict[str, list[str]] = {}
        self.bools: set[str] = set()
        self.error = ""
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t.startswith("--") and "=" in t:
                k, v = t.split("=", 1)
                self.val.setdefault(k, []).append(v)
            elif t in FLAG_VALUE:
                if i + 1 >= len(tokens):
                    self.error = f"Error: flag needs an argument: '{t}'"
                    return
                self.val.setdefault(t, []).append(tokens[i + 1])
                i += 1
            elif t.startswith("-") and len(t) > 1 and not t[1:].isdigit():
                self.bools.add(t)
            else:
                self.pos.append(t)
            i += 1

    def get(self, *names: str, default: str | None = None) -> str | None:
        for n in names:
            if n in self.val:
                return self.val[n][-1]
        return default

    def all(self, *names: str) -> list[str]:
        return [v for n in names for v in self.val.get(n, [])]

    def has(self, *names: str) -> bool:
        return any(n in self.bools or self.val.get(n, [""])[-1] == "true" for n in names)


# --------------------------------------------------------------------------- values

def _coerce(v: str, string: bool = False) -> Any:
    if string:
        return v
    if v in ("true", "false"):
        return v == "true"
    if v == "null":
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def _set_path(d: dict, path: str, value: Any) -> None:
    parts = [p.replace("\\.", ".") for p in re.split(r"(?<!\\)\.", path)]
    cur = d
    for p in parts[:-1]:
        cur = cur.setdefault(p, {}) if isinstance(cur.get(p, {}), dict) else cur.setdefault(p, {})
    cur[parts[-1]] = value


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        elif v is None:
            out.pop(k, None)
        else:
            out[k] = copy.deepcopy(v)
    return out


def user_values(ctx: Any, a: HArgs) -> dict:
    cfg: dict = {}
    files = ctx.state.get("files") or {}
    for f in a.all("-f", "--values"):
        full = f if f.startswith("/") else f"/home/lab/{f.lstrip('./')}"
        if full not in files:
            raise K8sError(f"Error: open {f}: no such file or directory")
        try:
            doc = yaml.safe_load(files[full]) or {}
        except yaml.YAMLError as exc:
            raise K8sError(f"Error: failed to parse {f}: {exc}") from None
        cfg = merge(cfg, doc if isinstance(doc, dict) else {})
    for flag, string in (("--set", False), ("--set-string", True)):
        for expr in a.all(flag):
            for part in re.split(r",(?![^{]*\})", expr):
                if "=" not in part:
                    raise K8sError(f"Error: failed parsing --set data: key \"{part}\" has no value")
                k, v = part.split("=", 1)
                _set_path(cfg, k, _coerce(v, string))
    return cfg


# --------------------------------------------------------------------------- rendering

def _abs(path: str) -> str:
    if path.startswith("/"):
        return path.rstrip("/")
    while path.startswith("./"):
        path = path[2:]
    path = path.strip("/")
    return "/home/lab" if path in ("", ".") else f"/home/lab/{path}"


def _chart_file(files: dict, path: str) -> dict:
    try:
        doc = yaml.safe_load(files.get(path, "")) or {}
    except yaml.YAMLError as exc:
        raise K8sError(f"Error: cannot load {path.rsplit('/', 1)[-1]}: {exc}") from None
    return doc if isinstance(doc, dict) else {}


def load_local(state: dict, folder: str, depth: int = 0) -> dict:
    """The chart in a directory of the lab's files."""
    files = state.get("files") or {}
    if f"{folder}/Chart.yaml" not in files:
        raise K8sError("Error: Chart.yaml file is missing")
    meta = _chart_file(files, f"{folder}/Chart.yaml")
    missing = [k for k in ("apiVersion", "name", "version") if not meta.get(k)]
    if missing:
        raise K8sError(f"Error: validation: chart.metadata.{missing[0]} is required")
    templates, helpers, notes = {}, {}, ""
    for path, text in sorted(files.items()):
        rel = path[len(folder) + len("/templates/"):] if path.startswith(f"{folder}/templates/") else ""
        if not rel or rel.startswith("tests/"):
            continue
        if rel == "NOTES.txt":
            notes = text
        elif rel.endswith(".tpl"):
            helpers[rel] = text
        elif rel.endswith((".yaml", ".yml")):
            templates[rel] = text
    subcharts, absent = [], []
    for dep in meta.get("dependencies") or []:
        name = str((dep or {}).get("name", ""))
        sub_folder = f"{folder}/charts/{name}"
        if f"{sub_folder}/Chart.yaml" not in files or depth > 2:
            absent.append(name)
            continue
        subcharts.append((str(dep.get("alias") or name), str(dep.get("condition") or ""), load_local(state, sub_folder, depth + 1)))
    return {"name": str(meta["name"]), "version": str(meta["version"]), "appVersion": str(meta.get("appVersion", "")),
            "description": str(meta.get("description", "")), "values": _chart_file(files, f"{folder}/values.yaml"),
            "templates": templates, "helpers": helpers, "notes": notes, "subcharts": subcharts, "missing": absent}


def chart_of(state: dict, ref: str) -> dict:
    return load_local(state, ref[len("local:"):]) if ref.startswith("local:") else CHARTS[ref]


def _render_into(chart: dict, data: dict, defines: dict, docs: list, text: list, prefix: str) -> None:
    for tpl in (chart.get("helpers") or {}).values():
        KX.gotemplate(tpl, data, defines)
    for alias, condition, sub in chart.get("subcharts") or []:
        if condition and KX.get_path(data["Values"], condition) is False:
            continue
        own = merge(sub["values"], data["Values"].get(alias) or {})
        _render_into(sub, {**data, "Values": own, "Chart": _chart_data(sub)}, defines, docs, text, f"{prefix}/charts/{alias}")
    for fname, tpl in chart["templates"].items():
        out = KX.gotemplate(tpl, data, defines)
        for part in re.split(r"(?m)^---[ \t]*$", out):
            found = M.load_yaml_docs(part)
            if not found:
                continue
            docs.extend((fname, d) for d in found)
            if not any(_hook(d) for d in found):
                text.append(f"---\n# Source: {prefix}/templates/{fname}\n{part.strip()}\n")


def _chart_data(chart: dict) -> dict:
    return {"Name": chart["name"], "Version": chart["version"], "AppVersion": chart["appVersion"]}


def _hook(doc: dict) -> str:
    return str(((doc.get("metadata") or {}).get("annotations") or {}).get("helm.sh/hook", ""))


def render(chart_ref: str, release: str, ns: str, values: dict, revision: int = 1, state: dict | None = None) -> tuple[list[tuple[str, dict]], str]:
    """(every rendered document, hooks included; the release manifest without hooks)."""
    chart = chart_of(state or {}, chart_ref)
    if chart.get("missing"):
        raise K8sError("Error: found in Chart.yaml, but missing in charts/ directory: " + ", ".join(chart["missing"]))
    data = {"Release": {"Name": release, "Namespace": ns, "Revision": revision, "Service": "Helm", "IsInstall": revision == 1,
                        "IsUpgrade": revision > 1},
            "Chart": _chart_data(chart), "Values": values}
    docs: list[tuple[str, dict]] = []
    text: list[str] = []
    _render_into(chart, data, {}, docs, text, chart["name"])
    return docs, "".join(text)


def _run_hooks(ctx: Any, docs: list[tuple[str, dict]], event: str, release: str, ns: str) -> str:
    """Run the hooks of one event in weight order. Returns why one failed, or ""."""
    st = ctx.state
    chosen = []
    for _f, doc in docs:
        if event not in [x.strip() for x in _hook(doc).split(",")]:
            continue
        anns = doc["metadata"].get("annotations") or {}
        try:
            weight = int(anns.get("helm.sh/hook-weight", 0))
        except ValueError:
            weight = 0
        chosen.append((weight, doc["kind"], doc["metadata"]["name"], doc, str(anns.get("helm.sh/hook-delete-policy", "before-hook-creation"))))
    for _w, kind, name, doc, policy in sorted(chosen, key=lambda x: (x[0], x[1], x[2])):
        if M.get(st, kind, ns, name) is not None:
            if "before-hook-creation" not in policy:
                return f'{kind.lower()}s "{name}" already exists'
            A.delete(st, kind, ns, name)
            C.reconcile(st)
        hook = copy.deepcopy(doc)
        hook["metadata"]["namespace"] = ns
        A.apply(st, hook, ns, "helm")
        C.reconcile(st)
        live = M.get(st, kind, ns, name)
        if kind in ("Job", "Pod"):
            status = (live or {}).get("status") or {}
            done = status.get("succeeded") if kind == "Job" else status.get("phase") == "Succeeded"
            if not done:
                if "hook-failed" in policy:
                    A.delete(st, kind, ns, name)
                return "job failed: BackoffLimitExceeded" if kind == "Job" else "pod failed"
        if "hook-succeeded" in policy:
            A.delete(st, kind, ns, name)
    return ""


def _own(doc: dict, release: str, ns: str) -> dict:
    d = copy.deepcopy(doc)
    md = d.setdefault("metadata", {})
    md["namespace"] = ns
    md.setdefault("labels", {})["app.kubernetes.io/managed-by"] = "Helm"
    md.setdefault("annotations", {}).update({"meta.helm.sh/release-name": release, "meta.helm.sh/release-namespace": ns})
    return d


def _owned_by(o: dict, release: str, ns: str) -> list[str]:
    md = o["metadata"]
    bad = []
    if (md.get("labels") or {}).get("app.kubernetes.io/managed-by") != "Helm":
        bad.append('label validation error: missing key "app.kubernetes.io/managed-by": must be set to "Helm"')
    anns = md.get("annotations") or {}
    if anns.get("meta.helm.sh/release-name") != release:
        bad.append(f'annotation validation error: missing key "meta.helm.sh/release-name": must be set to "{release}"' if "meta.helm.sh/release-name" not in anns
                   else f'annotation validation error: key "meta.helm.sh/release-name" must equal "{release}": current value is "{anns["meta.helm.sh/release-name"]}"')
    if anns.get("meta.helm.sh/release-namespace") != ns:
        bad.append(f'annotation validation error: missing key "meta.helm.sh/release-namespace": must be set to "{ns}"' if "meta.helm.sh/release-namespace" not in anns
                   else f'annotation validation error: key "meta.helm.sh/release-namespace" must equal "{ns}"')
    return bad


# --------------------------------------------------------------------------- release store (Secrets)

def _secret_name(name: str, rev: int) -> str:
    return f"sh.helm.release.v1.{name}.v{rev}"


def revisions(state: dict, name: str, ns: str) -> list[dict]:
    out = []
    for s in M.listing(state, "Secret", ns):
        md = s["metadata"]
        if s.get("type") == "helm.sh/release.v1" and (md.get("labels") or {}).get("name") == name:
            out.append(json.loads(M.unb64((s.get("data") or {}).get("release", "")) or "{}"))
    return sorted(out, key=lambda r: r["version"])


def all_releases(state: dict, ns: str | None) -> list[dict]:
    names: dict[tuple[str, str], dict] = {}
    for s in M.objs(state, "Secret").values():
        if s.get("type") == "helm.sh/release.v1" and (ns is None or M.ns_of(s) == ns):
            r = json.loads(M.unb64((s.get("data") or {}).get("release", "")) or "{}")
            k = (M.ns_of(s), r["name"])
            if k not in names or names[k]["version"] < r["version"]:
                names[k] = r
    return sorted(names.values(), key=lambda r: (r["namespace"], r["name"]))


def _store(state: dict, rel: dict) -> None:
    ns, name, rev = rel["namespace"], rel["name"], rel["version"]
    sec = {"apiVersion": "v1", "kind": "Secret", "type": "helm.sh/release.v1",
           "metadata": {"name": _secret_name(name, rev), "namespace": ns, "labels": {"name": name, "owner": "helm", "status": rel["status"], "version": str(rev)}},
           "data": {"release": M.b64(json.dumps(rel))}}
    A._new_meta(state, sec)
    M.objs(state, "Secret")[M.key("Secret", ns, _secret_name(name, rev))] = sec


def _set_status(state: dict, name: str, ns: str, rev: int, status: str) -> None:
    sec = M.get(state, "Secret", ns, _secret_name(name, rev))
    if sec is None:
        return
    rel = json.loads(M.unb64(sec["data"]["release"]))
    rel["status"] = status
    sec["data"]["release"] = M.b64(json.dumps(rel))
    sec["metadata"]["labels"]["status"] = status


def _now_text(state: dict) -> str:
    t = time.gmtime(A.BASE_EPOCH + int(state.get("clock", 0)))
    return time.strftime("%a %b %d %H:%M:%S %Y", t)


def _meta(state: dict, chart_ref: str) -> dict:
    chart = chart_of(state, chart_ref)
    out = {"ref": chart_ref, "name": chart["name"], "version": chart["version"], "appVersion": chart["appVersion"]}
    if chart_ref.startswith("local:"):
        out["values"] = chart["values"]  # the directory may change later; the release remembers what it was built from
    return out


def _defaults(rel: dict) -> dict:
    return rel["chart"].get("values", CHARTS.get(rel["chart"]["ref"], {}).get("values", {}))


def _record(state: dict, name: str, ns: str, chart: str | dict, cfg: dict, manifest: str, rev: int, status: str, desc: str, first: str | None = None) -> dict:
    rel = {"name": name, "namespace": ns, "version": rev, "status": status, "chart": chart if isinstance(chart, dict) else _meta(state, chart),
           "config": cfg, "manifest": manifest, "info": {"first_deployed": first or _now_text(state), "last_deployed": _now_text(state), "description": desc},
           "updated_clock": int(state.get("clock", 0))}
    _store(state, rel)
    return rel


# --------------------------------------------------------------------------- applying

def _apply_docs(ctx: Any, docs: list[tuple[str, dict]], release: str, ns: str, verb: str, previous: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
    st = ctx.state
    keys: list[tuple[str, str]] = []
    for _f, doc in docs:
        kind = doc["kind"]
        name = doc["metadata"]["name"]
        live = M.get(st, kind, ns, name)
        if live is not None and (previous is None or (kind, name) not in (previous or [])):
            bad = _owned_by(live, release, ns)
            if bad:
                raise K8sError(f'Error: {verb} FAILED: Unable to continue with {verb.lower().replace("installation", "install")}: {kind} "{name}" in namespace "{ns}" exists and cannot be imported '
                               f"into the current release: invalid ownership metadata; " + "; ".join(bad))
        owned = _own(doc, release, ns)
        A.apply(st, owned, ns, "helm")
        keys.append((kind, name))
    if previous:
        for kind, name in previous:
            if (kind, name) not in keys and M.get(st, kind, ns, name) is not None:
                A.delete(st, kind, ns, name)
    return keys


def _manifest_keys(manifest: str) -> list[tuple[str, str]]:
    out = []
    for d in M.load_yaml_docs(re.sub(r"^# Source:.*$", "", manifest, flags=re.M)):
        out.append((d["kind"], d["metadata"]["name"]))
    return out


def _ready(state: dict, ns: str, keys: list[tuple[str, str]]) -> tuple[bool, str]:
    for kind, name in keys:
        if kind == "Deployment":
            o = M.get(state, "Deployment", ns, name)
            st = (o or {}).get("status") or {}
            want = int((o or {"spec": {}})["spec"].get("replicas", 1)) if o else 0
            if o is None or int(st.get("readyReplicas", 0)) < want or int(st.get("updatedReplicas", 0)) < want:
                return False, f'deployment "{name}" has {int(st.get("readyReplicas", 0))}/{want} replicas ready'
    return True, ""


# --------------------------------------------------------------------------- commands

def _from_repo(ref: str, repos: dict) -> bool:
    """The chart is served by the repository added under this alias."""
    return (repos.get(ref.split("/")[0]) or "").rstrip("/") == CHARTS[ref].get("repo", REPO_URL)


def _chart(ref: str, state: dict, verb: str) -> str:
    folder = _abs(ref)
    if ref.startswith((".", "/")) or (ref not in CHARTS and f"{folder}/Chart.yaml" in (state.get("files") or {})):
        if f"{folder}/Chart.yaml" not in (state.get("files") or {}):
            raise K8sError(f'Error: {verb} FAILED: path "{ref}" not found')
        return f"local:{folder}"
    if ref.startswith("oci://"):
        if ref not in CHARTS:
            raise K8sError(f"Error: {verb} FAILED: {ref}: not found (this lab has no internet; only {k8s_hami.MOCK_CHART_REF} is available over OCI)")
        return ref
    repo = ref.split("/")[0] if "/" in ref else ""
    repos = (state.get("helm") or {}).get("repos") or {}
    if "/" in ref and repo not in repos:
        raise K8sError(f'Error: {verb} FAILED: repo {repo} not found')
    if ref not in CHARTS or not _from_repo(ref, repos):
        raise K8sError(f'Error: {verb} FAILED: chart "{ref.split("/")[-1]}" matching  not found in {repo or "local"} index. (try \'helm repo update\'): no chart name found')
    return ref


def _summary(state: dict, rel: dict, notes: bool = True) -> str:
    return (f"NAME: {rel['name']}\nLAST DEPLOYED: {rel['info']['last_deployed']}\nNAMESPACE: {rel['namespace']}\nSTATUS: {rel['status']}\nREVISION: {rel['version']}\n"
            "TEST SUITE: None")


def cmd_install(ctx: Any, a: HArgs, upgrade: bool = False) -> None:
    st = ctx.state
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    verb = "UPGRADE" if upgrade else "INSTALLATION"
    pos = a.pos
    if len(pos) == 1 and not upgrade and a.has("--generate-name", "-g"):
        pos = [f"{pos[0].split('/')[-1]}-{int(st.get('clock', 0))}", pos[0]]
    if len(pos) < 2:
        raise K8sError(f"Error: \"helm {'upgrade' if upgrade else 'install'}\" requires 2 arguments\n\nUsage:  helm {'upgrade' if upgrade else 'install'} [NAME] [CHART] [flags]")
    name, ref = pos[0], pos[1]
    ctx.note("helm-attempt", "Release", ns, name)
    chart = _chart(ref, st, verb)
    wanted = a.get("--version")
    if chart in k8s_hami.CHARTS:
        if wanted and wanted.lstrip("v") != CHARTS[chart]["version"]:
            raise K8sError(f'Error: {verb} FAILED: chart "{CHARTS[chart]["name"]}" version "{wanted}" not found')
        k8s_hami.register_images(st)
        st.setdefault("hami_charts", [])
        if chart not in st["hami_charts"]:
            st["hami_charts"].append(chart)
    if chart == k8s_ray.CHART_REF:
        k8s_ray.install(st)
    if chart == "rocm/gpu-operator-charts":
        k8s_gpu.register_images(st)
        st["amd_operator_crds"] = True  # Helm installs the DeviceConfig CRD with the chart, and keeps it afterwards
    if M.get(st, "Namespace", "", ns) is None:
        if a.has("--create-namespace"):
            A.create(st, {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns}}, "default")
            from . import k8s_world
            k8s_world.ensure_namespace(st, ns)  # its default ServiceAccount, without which no pod is admitted
        else:
            raise K8sError(f'Error: {verb} FAILED: create: failed to create: namespaces "{ns}" not found' if False else f'Error: {verb} FAILED: namespaces "{ns}" not found')
    revs = revisions(st, name, ns)
    live = [r for r in revs if r["status"] in ("deployed", "failed", "superseded")]
    if upgrade and not revs:
        if a.has("--install", "-i"):
            return cmd_install(ctx, a, upgrade=False)
        raise K8sError(f'Error: UPGRADE FAILED: "{name}" has no deployed releases')
    if not upgrade and any(r["status"] == "deployed" for r in revs[-1:]):
        raise K8sError("Error: INSTALLATION FAILED: cannot re-use a name that is still in use")
    if revs and revs[-1]["status"] in ("pending-install", "pending-upgrade", "pending-rollback"):
        raise K8sError(f"Error: UPGRADE FAILED: another operation (install/upgrade/rollback) is in progress")
    cfg_new = user_values(ctx, a)
    prev = revs[-1] if revs else None
    if upgrade and a.has("--reuse-values") and prev:
        cfg = merge(prev["config"], cfg_new)
    elif upgrade and a.has("--reset-then-reuse-values") and prev:
        cfg = merge(prev["config"], cfg_new)
    else:
        cfg = cfg_new
    loaded = chart_of(st, chart)
    values = merge(loaded["values"], cfg)
    rev = (prev["version"] + 1) if prev else 1
    docs, manifest = render(chart, name, ns, values, rev, st)
    if a.has("--dry-run") or a.get("--dry-run"):
        ctx.out.say(f"NAME: {name}\nLAST DEPLOYED: {_now_text(st)}\nNAMESPACE: {ns}\nSTATUS: pending-{'upgrade' if upgrade else 'install'}\nREVISION: {rev}\nTEST SUITE: None\nHOOKS:\nMANIFEST:\n{manifest}")
        return
    snapshot = copy.deepcopy(st.get("objs")) if (a.has("--atomic")) else None
    first = prev["info"]["first_deployed"] if prev else None
    event = "upgrade" if upgrade else "install"
    hooks = not a.has("--no-hooks")

    def hook_failed(when: str) -> None:
        why = _run_hooks(ctx, docs, f"{when}-{event}", name, ns) if hooks else ""
        if why:
            _record(st, name, ns, chart, cfg, manifest, rev, "failed", f"{verb.title()} failed: {when}-{event}: {why}", first)
            raise K8sError(f"Error: {verb} FAILED: failed {when}-{event}: {why}")

    hook_failed("pre")
    previous_keys = _manifest_keys(prev["manifest"]) if prev else None
    keys = _apply_docs(ctx, [(f, d) for f, d in docs if not _hook(d)], name, ns, verb, previous_keys if upgrade else None)
    ctx.note("helm-" + event, "Release", ns, name)
    if prev and prev["status"] == "deployed":
        _set_status(st, name, ns, prev["version"], "superseded")
    C.reconcile(st)
    ok, why = _ready(st, ns, keys)
    waited = a.has("--wait", "--atomic")
    if waited and not ok:
        _record(st, name, ns, chart, cfg, manifest, rev, "failed", f"{verb.title()} failed: {why}", first)
        if a.has("--atomic") and prev:
            st["objs"] = snapshot
            if prev:
                _set_status(st, name, ns, prev["version"], "deployed")
                _set_status(st, name, ns, rev, "failed")
            C.reconcile(st)
            raise K8sError(f"Error: UPGRADE FAILED: release {name} failed, and has been rolled back due to atomic being set: context deadline exceeded")
        raise K8sError(f"Error: {verb} FAILED: context deadline exceeded")
    hook_failed("post")
    rel = _record(st, name, ns, chart, cfg, manifest, rev, "deployed", "Upgrade complete" if upgrade else "Install complete", first)
    notes = ""
    if loaded.get("notes"):
        notes = "\nNOTES:\n" + KX.gotemplate(loaded["notes"], {"Release": {"Name": name, "Namespace": ns}, "Chart": _chart_data(loaded), "Values": values})
    ctx.out.say(("Release \"%s\" has been upgraded. Happy Helming!\n" % name if upgrade else "") + _summary(st, rel) + notes)


def cmd_rollback(ctx: Any, a: HArgs) -> None:
    st = ctx.state
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    if not a.pos:
        raise K8sError('Error: "helm rollback" requires at least 1 argument')
    name = a.pos[0]
    revs = revisions(st, name, ns)
    if not revs:
        raise K8sError("Error: release: not found")
    cur = revs[-1]
    target_n = int(a.pos[1]) if len(a.pos) > 1 else max(1, cur["version"] - 1)
    target = next((r for r in revs if r["version"] == target_n), None)
    if target is None:
        raise K8sError(f'Error: rollback failed: release has no revision {target_n}' if False else f'Error: no revision for release "{name}"')
    docs = [(f, d) for f, d in [("", d) for d in M.load_yaml_docs(re.sub(r"^# Source:.*$", "", target["manifest"], flags=re.M))]]
    previous_keys = _manifest_keys(cur["manifest"])
    _apply_docs(ctx, docs, name, ns, "ROLLBACK", previous_keys)
    ctx.note("helm-rollback", "Release", ns, name)
    if cur["status"] == "deployed":
        _set_status(st, name, ns, cur["version"], "superseded")
    C.reconcile(st)
    _record(st, name, ns, target["chart"], target["config"], target["manifest"], cur["version"] + 1, "deployed", f"Rollback to {target_n}", cur["info"]["first_deployed"])
    ctx.out.say("Rollback was a success! Happy Helming!")


def cmd_uninstall(ctx: Any, a: HArgs) -> None:
    st = ctx.state
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    if not a.pos:
        raise K8sError('Error: "helm uninstall" requires at least 1 argument')
    for name in a.pos:
        revs = revisions(st, name, ns)
        if not revs:
            raise K8sError(f"Error: uninstall: Release not loaded: {name}: release: not found")
        for kind, oname in _manifest_keys(revs[-1]["manifest"]):
            if M.get(st, kind, ns, oname) is not None:
                A.delete(st, kind, ns, oname)
        if not a.has("--keep-history"):
            for r in revs:
                M.objs(st, "Secret").pop(M.key("Secret", ns, _secret_name(name, r["version"])), None)
        else:
            _set_status(st, name, ns, revs[-1]["version"], "uninstalled")
        ctx.note("helm-uninstall", "Release", ns, name)
        ctx.out.say(f'release "{name}" uninstalled')
    C.reconcile(st)


def cmd_list(ctx: Any, a: HArgs) -> None:
    st = ctx.state
    ns = None if a.has("-A", "--all-namespaces") else (a.get("-n", "--namespace", default=ctx.ns) or "default")
    rels = all_releases(st, ns)
    if not a.has("--all"):
        rels = [r for r in rels if r["status"] in ("deployed", "failed", "pending-install", "pending-upgrade", "pending-rollback")]
    if a.get("-o", "--output") == "json":
        ctx.out.say(json.dumps([{"name": r["name"], "namespace": r["namespace"], "revision": str(r["version"]), "status": r["status"],
                                 "chart": f'{r["chart"]["name"]}-{r["chart"]["version"]}', "app_version": r["chart"]["appVersion"]} for r in rels]))
        return
    rows = [[r["name"], r["namespace"], str(r["version"]), r["info"]["last_deployed"], r["status"], f'{r["chart"]["name"]}-{r["chart"]["version"]}', r["chart"]["appVersion"]] for r in rels]
    ctx.out.say(D.table(["NAME", "NAMESPACE", "REVISION", "UPDATED", "STATUS", "CHART", "APP VERSION"], rows) if rows
                else "NAME\tNAMESPACE\tREVISION\tUPDATED\tSTATUS\tCHART\tAPP VERSION")


def cmd_history(ctx: Any, a: HArgs) -> None:
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    if not a.pos:
        raise K8sError('Error: "helm history" requires 1 argument')
    revs = revisions(ctx.state, a.pos[0], ns)
    if not revs:
        raise K8sError("Error: release: not found")
    ctx.note("helm-history", "Release", ns, a.pos[0])
    rows = [[str(r["version"]), r["info"]["last_deployed"], r["status"], f'{r["chart"]["name"]}-{r["chart"]["version"]}', r["chart"]["appVersion"], r["info"]["description"]] for r in revs]
    ctx.out.say(D.table(["REVISION", "UPDATED", "STATUS", "CHART", "APP VERSION", "DESCRIPTION"], rows))


def cmd_status(ctx: Any, a: HArgs) -> None:
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    if not a.pos:
        raise K8sError('Error: "helm status" requires 1 argument')
    revs = revisions(ctx.state, a.pos[0], ns)
    if not revs:
        raise K8sError("Error: release: not found")
    rel = revs[-1]
    ctx.note("helm-status", "Release", ns, a.pos[0])
    if a.get("--revision"):
        rel = next((r for r in revs if r["version"] == int(a.get("--revision"))), None)
        if rel is None:
            raise K8sError("Error: release: not found")
    ctx.out.say(_summary(ctx.state, rel) + f"\nDESCRIPTION: {rel['info']['description']}")


def cmd_get(ctx: Any, a: HArgs) -> None:
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    if len(a.pos) < 2:
        raise K8sError('Error: "helm get" requires a subcommand (values, manifest, notes, all) and a release name')
    sub, name = a.pos[0], a.pos[1]
    revs = revisions(ctx.state, name, ns)
    if not revs:
        raise K8sError("Error: release: not found")
    rel = revs[-1]
    if a.get("--revision"):
        rel = next((r for r in revs if r["version"] == int(a.get("--revision"))), None)
        if rel is None:
            raise K8sError("Error: release: not found")
    ctx.note("helm-get", "Release", ns, name)
    if sub == "values":
        cfg = merge(_defaults(rel), rel["config"]) if a.has("-a", "--all") else rel["config"]
        fmt = a.get("-o", "--output", default="yaml")
        if fmt == "json":
            ctx.out.say(json.dumps(cfg))
        else:
            ctx.out.say(("USER-SUPPLIED VALUES:\n" if not a.has("-a", "--all") else "COMPUTED VALUES:\n") + (yaml.safe_dump(cfg, default_flow_style=False).rstrip("\n") if cfg else "null"))
    elif sub == "manifest":
        ctx.out.say(rel["manifest"].rstrip("\n"))
    elif sub == "notes":
        ctx.out.say("NOTES:\n1. Get the application URL by running `kubectl get svc " + name + "`")
    elif sub == "all":
        ctx.out.say(_summary(ctx.state, rel) + "\nUSER-SUPPLIED VALUES:\n" + (yaml.safe_dump(rel["config"], default_flow_style=False).rstrip("\n") or "null") + "\nMANIFEST:\n" + rel["manifest"].rstrip("\n"))
    else:
        raise K8sError(f'Error: unknown command "{sub}" for "helm get"')


def cmd_template(ctx: Any, a: HArgs) -> None:
    st = ctx.state
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    if len(a.pos) < 2:
        raise K8sError('Error: "helm template" requires at least 2 arguments')
    chart = a.pos[1] if a.pos[1] in CHARTS else _chart(a.pos[1], st, "INSTALLATION")
    values = merge(chart_of(st, chart)["values"], user_values(ctx, a))
    _docs, manifest = render(chart, a.pos[0], ns, values, state=st)
    ctx.out.say(manifest.rstrip("\n"))


def cmd_show(ctx: Any, a: HArgs) -> None:
    if len(a.pos) < 2:
        raise K8sError("Error: chart not found")
    sub = a.pos[0]
    ch = CHARTS[a.pos[1]] if a.pos[1] in CHARTS else chart_of(ctx.state, _chart(a.pos[1], ctx.state, "SHOW"))
    if sub == "values":
        ctx.out.say(yaml.safe_dump(ch["values"], default_flow_style=False, sort_keys=False).rstrip("\n"))
    elif sub in ("chart", "all"):
        ctx.out.say(f"apiVersion: v2\nname: {ch['name']}\nversion: {ch['version']}\nappVersion: {ch['appVersion']}\ndescription: {ch['description']}")
    else:
        raise K8sError(f'Error: unknown command "{sub}" for "helm show"')


def cmd_repo(ctx: Any, a: HArgs) -> None:
    st = ctx.state
    h = st.setdefault("helm", {"repos": {}})
    sub = a.pos[0] if a.pos else ""
    if sub == "add":
        if len(a.pos) < 3:
            raise K8sError('Error: "helm repo add" requires 2 arguments')
        if a.pos[2].rstrip("/") not in (REPO_URL, k8s_gpu.NVIDIA_REPO, k8s_gpu.AMD_REPO, k8s_hami.HAMI_REPO.rstrip("/"), k8s_ray.REPO.rstrip("/")):
            raise K8sError(f'Error: looks like "{a.pos[2]}" is not a valid chart repository or cannot be reached: Get "{a.pos[2].rstrip("/")}/index.yaml": dial tcp: lookup {(a.pos[2].split("/") + ["", "", a.pos[2]])[2]} on 10.96.0.10:53: no such host (this lab terminal has no internet; the lab repository is {REPO_URL})')
        h.setdefault("repos", {})[a.pos[1]] = a.pos[2]
        ctx.out.say(f'"{a.pos[1]}" has been added to your repositories')
    elif sub == "list":
        if not h.get("repos"):
            raise K8sError("Error: no repositories to show")
        ctx.out.say(D.table(["NAME", "URL"], [[k, v] for k, v in h["repos"].items()]))
    elif sub == "update":
        names = ", ".join(f'*{k}*' for k in h.get("repos") or {}) or ""
        if not h.get("repos"):
            raise K8sError("Error: no repositories found. You must add one before updating")
        ctx.out.say(f'Hang tight while we grab the latest from your chart repositories...\n...Successfully got an update from the {names} chart repository\nUpdate Complete. ⎈Happy Helming!⎈')
    elif sub == "remove":
        h.get("repos", {}).pop(a.pos[1] if len(a.pos) > 1 else "", None)
        ctx.out.say(f'"{a.pos[1] if len(a.pos) > 1 else ""}" has been removed from your repositories')
    else:
        raise K8sError('Error: unknown command for "helm repo" (add, list, update, remove)')


def cmd_search(ctx: Any, a: HArgs) -> None:
    repos = (ctx.state.get("helm") or {}).get("repos") or {}
    if not a.pos or a.pos[0] != "repo":
        raise K8sError("Error: helm search: only `helm search repo [keyword]` is available in this lab terminal")
    kw = a.pos[1] if len(a.pos) > 1 else ""
    rows = [[ref, c["version"], c["appVersion"], c["description"]] for ref, c in CHARTS.items() if not ref.startswith("oci://") and _from_repo(ref, repos) and kw in ref]
    ctx.out.say(D.table(["NAME", "CHART VERSION", "APP VERSION", "DESCRIPTION"], rows) if rows else "No results found")


_HELPERS_TPL = """{{- define "NAME.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
"""

_CREATE_DEPLOYMENT = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}
  labels:
    {{- include "NAME.labels" . | nindent 4 }}
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      {{- include "NAME.labels" . | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "NAME.labels" . | nindent 8 }}
    spec:
      containers:
      - name: {{ .Chart.Name }}
        image: "{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}"
        ports:
        - name: http
          containerPort: {{ .Values.service.port }}
        readinessProbe:
          httpGet:
            path: /
            port: http
        {{- with .Values.resources }}
        resources:
          {{- toYaml . | nindent 10 }}
        {{- end }}
"""

_CREATE_SERVICE = """apiVersion: v1
kind: Service
metadata:
  name: {{ .Release.Name }}
  labels:
    {{- include "NAME.labels" . | nindent 4 }}
spec:
  type: {{ .Values.service.type }}
  selector:
    {{- include "NAME.labels" . | nindent 4 }}
  ports:
  - name: http
    port: {{ .Values.service.port }}
    targetPort: http
"""


def chart_scaffold(name: str) -> dict[str, str]:
    """The files `helm create` writes (a shorter version of Helm's own starter chart)."""
    fill = lambda text: text.replace("NAME", name)  # noqa: E731
    return {
        "Chart.yaml": f"apiVersion: v2\nname: {name}\ndescription: A Helm chart for Kubernetes\ntype: application\nversion: 0.1.0\nappVersion: \"1.27\"\n",
        "values.yaml": ("replicaCount: 1\nimage:\n  repository: docker.io/library/nginx\n  # empty means the chart's appVersion\n  tag: \"\"\n"
                        "service:\n  type: ClusterIP\n  port: 80\nresources: {}\n"),
        "templates/_helpers.tpl": fill(_HELPERS_TPL),
        "templates/deployment.yaml": fill(_CREATE_DEPLOYMENT),
        "templates/service.yaml": fill(_CREATE_SERVICE),
        "templates/NOTES.txt": "Check the Service with: kubectl get svc {{ .Release.Name }}\n",
    }


def cmd_create(ctx: Any, a: HArgs) -> None:
    if not a.pos or not re.fullmatch(r"(\./)?[a-z0-9]([-a-z0-9]*[a-z0-9])?", a.pos[0]):
        raise K8sError('Error: "helm create" requires 1 argument: a chart name of lower case letters, digits and dashes')
    name = a.pos[0].removeprefix("./")
    files = ctx.state.setdefault("files", {})
    for rel, text in chart_scaffold(name).items():
        files[f"/home/lab/{name}/{rel}"] = text
    ctx.note("helm-create", "Chart", "", name)
    ctx.out.say(f"Creating {name}")


def cmd_lint(ctx: Any, a: HArgs) -> None:
    folder = _abs(a.pos[0] if a.pos else ".")
    head = f"==> Linting {a.pos[0] if a.pos else '.'}"
    try:
        chart = load_local(ctx.state, folder)
        values = merge(chart["values"], user_values(ctx, a))
        docs, _ = render(f"local:{folder}", "test-release", "default", values, state=ctx.state)
        for fname, doc in docs:
            if not doc.get("apiVersion") or not doc.get("kind") or not (doc.get("metadata") or {}).get("name"):
                raise K8sError(f"Error: templates/{fname}: apiVersion, kind and metadata.name are required")
    except K8sError as exc:
        ctx.out.fail(f"{head}\n[ERROR] templates/: {str(exc).removeprefix('Error: ').removeprefix('error: ')}\n\n"
                     "Error: 1 chart(s) linted, 1 chart(s) failed")
        return
    ctx.note("helm-lint", "Chart", "", chart["name"])
    ctx.out.say(f"{head}\n[INFO] Chart.yaml: icon is recommended\n\n1 chart(s) linted, 0 chart(s) failed")


def cmd_dependency(ctx: Any, a: HArgs) -> None:
    st = ctx.state
    if not a.pos or a.pos[0] not in ("update", "up", "build", "list", "ls"):
        raise K8sError("Error: usage: helm dependency (update|build|list) CHART")
    folder = _abs(a.pos[1] if len(a.pos) > 1 else ".")
    files = st.get("files") or {}
    if f"{folder}/Chart.yaml" not in files:
        raise K8sError("Error: Chart.yaml file is missing")
    deps = _chart_file(files, f"{folder}/Chart.yaml").get("dependencies") or []
    if a.pos[0] in ("list", "ls"):
        rows = [[str(d.get("name")), str(d.get("version", "")), str(d.get("repository", "")),
                 "ok" if f"{folder}/charts/{d.get('name')}/Chart.yaml" in files else "missing"] for d in deps]
        ctx.out.say(D.table(["NAME", "VERSION", "REPOSITORY", "STATUS"], rows))
        return
    repos = (st.get("helm") or {}).get("repos") or {}
    for dep in deps:
        name, repo = str(dep.get("name", "")), str(dep.get("repository", ""))
        target = f"{folder}/charts/{name}"
        if repo.startswith("file://"):
            parts = folder.split("/")
            for piece in repo[len("file://"):].split("/"):
                if piece == "..":
                    parts.pop()
                elif piece not in ("", "."):
                    parts.append(piece)
            source = "/".join(parts)
            found = {p[len(source):]: t for p, t in files.items() if p.startswith(source + "/")}
            if "/Chart.yaml" not in found:
                raise K8sError(f"Error: directory {source} not found")
        else:
            url = repos.get(repo[1:], "") if repo.startswith("@") else repo
            ref = next((r for r, c in CHARTS.items() if c["name"] == name and c.get("repo", REPO_URL) == url.rstrip("/")), None)
            if ref is None or url.rstrip("/") not in [u.rstrip("/") for u in repos.values()]:
                raise K8sError(f"Error: no repository definition for {repo}. Please add the missing repos via 'helm repo add'")
            chart = CHARTS[ref]
            want = str(dep.get("version", ""))
            if want and not want.startswith(("^", "~", ">", "*")) and want != chart["version"]:
                raise K8sError(f"Error: can't get a valid version for repositories {name}. Try changing the version constraint in Chart.yaml")
            found = {"/Chart.yaml": f"apiVersion: v2\nname: {name}\nversion: {chart['version']}\nappVersion: \"{chart['appVersion']}\"\n",
                     "/values.yaml": yaml.safe_dump(chart["values"], sort_keys=False),
                     **{f"/templates/{f}": t for f, t in chart["templates"].items()}}
        for rel, text in found.items():
            files[target + rel] = text
    files[f"{folder}/Chart.lock"] = yaml.safe_dump({"dependencies": deps}, sort_keys=False)
    ctx.note("helm-dependency", "Chart", "", folder.rsplit("/", 1)[-1])
    ctx.out.say(f"Saving {len(deps)} charts\nDownloading dependencies into {folder}/charts")


def run_helm(ctx: Any, tokens: list[str]) -> None:
    if len(tokens) < 2:
        ctx.out.say("The Kubernetes package manager\n\nCommon actions for Helm:\n- helm search repo: search for charts\n- helm install: install a chart\n- helm upgrade: upgrade a release\n"
                    "- helm rollback: roll back a release\n- helm list: list releases\n- helm get: download extended information of a named release\n- helm template: render templates locally")
        return
    cmd = tokens[1]
    if cmd == "version":
        ctx.out.say(f'version.BuildInfo{{Version:"{HELM_VERSION}", GitCommit:"81c902a123462fd4052bc5e9aa9c513c4c8fc142", GitTreeState:"clean", GoVersion:"go1.21.7"}}')
        return
    a = HArgs(tokens[2:])
    if a.error:
        ctx.out.fail(a.error)
        return
    try:
        if cmd == "install":
            cmd_install(ctx, a)
        elif cmd == "upgrade":
            cmd_install(ctx, a, upgrade=True)
        elif cmd == "rollback":
            cmd_rollback(ctx, a)
        elif cmd in ("uninstall", "delete"):
            cmd_uninstall(ctx, a)
        elif cmd in ("list", "ls"):
            cmd_list(ctx, a)
        elif cmd == "history":
            cmd_history(ctx, a)
        elif cmd == "status":
            cmd_status(ctx, a)
        elif cmd == "get":
            cmd_get(ctx, a)
        elif cmd == "template":
            cmd_template(ctx, a)
        elif cmd == "show":
            cmd_show(ctx, a)
        elif cmd == "repo":
            cmd_repo(ctx, a)
        elif cmd == "search":
            cmd_search(ctx, a)
        elif cmd == "create":
            cmd_create(ctx, a)
        elif cmd == "lint":
            cmd_lint(ctx, a)
        elif cmd in ("dependency", "dep"):
            cmd_dependency(ctx, a)
        else:
            ctx.out.fail(f'Error: unknown command "{cmd}" for "helm"\nRun \'helm --help\' for usage.')
    except K8sError as exc:
        ctx.out.fail(str(exc))
