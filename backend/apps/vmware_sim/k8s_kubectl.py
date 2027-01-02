"""A kubectl interpreter over the graded Kubernetes model (`k8s_model` objects, `k8s_ctl` controllers).

`run_line(state, line)` takes whatever the learner typed (a `kubectl ...` command, a pipe through grep/head/tail/wc, a
heredoc manifest, `ssh <node> ...`, a few file helpers) and returns `(text, exit_code)`. Output follows kubectl v1.30.
A command or flag this model cannot execute fails with an honest message; it never pretends to succeed.
"""

from __future__ import annotations

import copy
import json
import posixpath
import re
import shlex
from typing import Any

from . import container_pkgs
from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_describe as D
from . import k8s_files
from . import k8s_hostboot
from . import k8s_kustomize
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_kubectl_ext as KX
from . import k8s_kubectl_debug as KD
from .k8s_model import K8sError

VALUE_FLAGS = {"-n", "--namespace", "-o", "--output", "-l", "--selector", "--field-selector", "--sort-by", "-c", "--container", "--tail",
               "--since", "-f", "--filename", "--dry-run", "--image", "--replicas", "--port", "--target-port", "--from-literal",
               "--from-file", "--docker-server", "--docker-username", "--docker-password", "--docker-email", "--verb", "--resource",
               "--role", "--clusterrole", "--serviceaccount", "--user", "--group", "--grace-period", "--timeout", "-p", "--patch", "--type",
               "--revision", "--to-revision", "--value", "--preemption-policy", "--description", "--for", "--as", "--labels", "--restart", "--env", "-e", "--limits", "--requests", "--name",
               "--protocol", "--pod-selector", "--current-replicas", "--context", "--request-timeout", "--cascade", "--as-group", "--kubeconfig",
               "-i_", "--limit-bytes", "--selector-overrides", "--overrides", "--command_", "--output-watch-events", "--cluster", "-v", "--v",
               "--target", "--copy-to", "--set-image", "-L", "--label-columns", "--from", "--schedule", "--rule", "--class", "--min-available", "--max-unavailable", "--min", "--max",
               "--cpu-percent", "--hard", "--from-env-file", "--cert", "--key", "--namespaced", "--api-group", "--image-pull-policy", "--raw",
               "--field-manager", "--template", "--output-watch", "-s", "--server", "--user_", "--pod-selector", "--chunk-size", "--output-version",
               "-k", "--kustomize", "--tcp", "--node-port", "--external-name", "--from-env-file_", "--max-log-requests", "--types", "--for_"}
BOOL_FLAGS = {"-A", "--all-namespaces", "--show-labels", "-w", "--watch", "--no-headers", "--ignore-not-found", "-p_", "--previous", "-f_",
              "--follow", "--all-containers", "--timestamps", "--prefix", "--force", "--all", "--overwrite", "--wait", "--now", "--list",
              "--ignore-daemonsets", "--delete-emptydir-data", "--delete-local-data", "-i", "-t", "-it", "-ti", "--rm", "--current",
              "--command", "--global-default", "--record", "--disable-eviction", "--stdin", "--tty", "--save-config", "--validate", "--server-side",
              "--show-managed-fields", "--no-headers", "--quiet", "-q", "--local", "--keep-annotations", "--subresource_", "--watch-only",
              "--show-kind", "--minify", "--containers", "--client", "--force-conflicts", "--prune", "-R", "--recursive", "--flatten",
              "--allow-missing-template-keys", "--ignore-errors", "--interactive", "--headless"}
BOOL_ALIASES = {"-previous": "--previous"}
NOT_AVAILABLE = {"edit": "kubectl edit needs an interactive editor, which this lab terminal does not have. Change the object with "
                         "`kubectl patch`, `kubectl set ...`, `kubectl apply -f <file>` or the Manifest editor panel "
                         "(`kubectl get <kind> <name> -o yaml > file.yaml`, edit it in the panel, `kubectl apply -f file.yaml` is the same flow).",
                 "port-forward": "kubectl port-forward opens a local tunnel, which this lab terminal cannot provide. Test connectivity with "
                                 "`kubectl exec <pod> -- curl ...` instead.",
                 "proxy": "kubectl proxy is not available in this lab terminal.",
                 "attach": "kubectl attach is not available in this lab terminal; use `kubectl logs` and `kubectl exec`.",
                 "certificate": "kubectl certificate is not available in this lab terminal.",
                 "completion": "kubectl completion is not available in this lab terminal."}


class Out:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.rc = 0

    def say(self, text: str = "") -> None:
        self.lines.append(text)

    def fail(self, text: str, rc: int = 1) -> None:
        self.lines.append(text)
        self.rc = rc

    def text(self) -> str:
        return "\n".join(self.lines)


# --------------------------------------------------------------------------- tokenising

def split_top(line: str, seps: tuple[str, ...]) -> list[tuple[str, str]]:
    """Split on top-level separators (outside quotes). Returns [(segment, separator_before)]."""
    out: list[tuple[str, str]] = []
    cur, sep_before, i, quote = "", "", 0, ""
    while i < len(line):
        ch = line[i]
        if quote:
            cur += ch
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            cur += ch
            i += 1
            continue
        matched = next((s for s in seps if line.startswith(s, i)), None)
        if matched:
            out.append((cur.strip(), sep_before))
            cur, sep_before = "", matched
            i += len(matched)
            continue
        cur += ch
        i += 1
    out.append((cur.strip(), sep_before))
    return [(s, b) for s, b in out if s]


class Args:
    def __init__(self, tokens: list[str]) -> None:
        self.pos: list[str] = []
        self.val: dict[str, list[str]] = {}
        self.bools: set[str] = set()
        self.after: list[str] = []
        self.error = ""
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t == "--":
                self.after = tokens[i + 1:]
                break
            if t.startswith("--") and "=" in t:
                k, v = t.split("=", 1)
                self.val.setdefault(k, []).append(v)
            elif t in VALUE_FLAGS:
                if i + 1 >= len(tokens):
                    self.error = f"error: flag needs an argument: '{t}'" if len(t) == 2 else f"error: flag needs an argument: '{t}'"
                    break
                self.val.setdefault(t, []).append(tokens[i + 1])
                i += 1
            elif t.startswith("-") and len(t) > 1 and not t[1].isdigit():
                if t in BOOL_FLAGS or t in ("-it", "-ti", "-i", "-t"):
                    self.bools.add(t)
                elif re.fullmatch(r"-[A-Za-z]=?.+", t) and t[:2] in VALUE_FLAGS:
                    self.val.setdefault(t[:2], []).append(t[2:].lstrip("="))
                elif t.startswith("--"):
                    self.error = f"error: unknown flag: {t}"
                    break
                elif re.fullmatch(r"-[A-Za-z]+", t) and all(f"-{c}" in BOOL_FLAGS or f"-{c}" in ("-i", "-t") for c in t[1:]):
                    for c in t[1:]:
                        self.bools.add(f"-{c}")
                else:
                    self.error = f"error: unknown shorthand flag: '{t[1]}' in {t}"
                    break
            else:
                self.pos.append(t)
            i += 1

    def get(self, *names: str, default: str | None = None) -> str | None:
        for n in names:
            if n in self.val:
                return self.val[n][-1]
        return default

    def all(self, *names: str) -> list[str]:
        out: list[str] = []
        for n in names:
            out += self.val.get(n, [])
        return out

    def has(self, *names: str) -> bool:
        return any(n in self.bools for n in names)


# --------------------------------------------------------------------------- context

class Ctx:
    def __init__(self, state: dict, out: Out) -> None:
        self.state, self.out = state, out
        self.ns = (state.get("context") or {}).get("namespace", "default")
        self.audit_on = not state.get("_setup")
        self.stdin = ""

    def note(self, verb: str, kind: str = "", ns: str = "", name: str = "") -> None:
        if self.audit_on:
            self.state.setdefault("audit", []).append({"verb": verb, "kind": kind, "ns": ns, "name": name})


def _ns(ctx: Ctx, a: Args) -> str:
    return a.get("-n", "--namespace", default=ctx.ns) or "default"


def _check_ns(ctx: Ctx, ns: str) -> None:
    if M.get(ctx.state, "Namespace", "", ns) is None:
        raise K8sError(f'Error from server (NotFound): namespaces "{ns}" not found') if False else K8sError(f'No resources found in {ns} namespace.')


def _forbid(ctx: Ctx, a: Args, verb: str, resource: str, ns: str) -> None:
    user = a.get("--as")
    if not user:
        return
    if not N.can_i(ctx.state, user, verb, resource, ns):
        grp = N.group_of_resource(resource)
        where = f'in the namespace "{ns}"' if ns else "at the cluster scope"
        raise K8sError(f'Error from server (Forbidden): {resource} is forbidden: User "{user}" cannot {verb} resource "{resource}" in API group "{grp}" {where}')


def _api_name(kind: str) -> str:
    plural = M.KINDS[kind][0]
    group = M.GROUP.get(kind, "")
    return f"{plural}.{group}" if group else plural


def _ref(kind: str, name: str) -> str:
    """`deployment.apps/api` style reference used in kubectl output."""
    group = M.GROUP.get(kind, "")
    return f"{kind.lower()}{'.' + group if group else ''}/{name}"


# --------------------------------------------------------------------------- resource selection

def _parse_targets(ctx: Ctx, a: Args, pos: list[str], default_kinds: bool = False) -> list[tuple[str, str | None]]:
    """[(kind, name|None)] from `pods`, `pods a b`, `pod/a`, `pods,svc`."""
    if not pos:
        raise K8sError("error: You must specify the type of resource to get. Use \"kubectl api-resources\" for a complete list of supported resources.")
    first = pos[0]
    targets: list[tuple[str, str | None]] = []
    if "/" in first:
        for t in pos:
            kind_word, _, name = t.partition("/")
            kind = M.resolve_kind(kind_word)
            if kind is None:
                raise K8sError(f'error: the server doesn\'t have a resource type "{kind_word}"')
            targets.append((kind, name))
        return targets
    words = first.split(",")
    names = pos[1:]
    if first == "all":
        words = ["pods", "services", "daemonsets", "deployments", "replicasets", "statefulsets", "horizontalpodautoscalers", "cronjobs", "jobs"]
    kinds = []
    for w in words:
        kind = M.resolve_kind(w)
        if kind is None:
            raise K8sError(f'error: the server doesn\'t have a resource type "{w}"')
        kinds.append(kind)
    if names:
        if len(kinds) > 1:
            raise K8sError("error: when passing multiple resource types, you cannot also pass resource names")
        return [(kinds[0], n) for n in names]
    return [(k, None) for k in kinds]


KNOWN_FIELD_SELECTORS = {"metadata.name", "metadata.namespace", "spec.nodeName", "status.phase", "spec.restartPolicy", "spec.schedulerName",
                         "spec.serviceAccountName", "status.podIP", "status.nominatedNodeName", "spec.unschedulable", "type", "reason", "involvedObject.name"}


def _select(ctx: Ctx, kind: str, ns: str, name: str | None, a: Args, all_ns: bool) -> list[dict]:
    st = ctx.state
    if name:
        if name.startswith("event") and kind == "Event":
            return []
        o = M.get(st, kind, ns, name)
        if o is None:
            if a.has("--ignore-not-found"):
                return []
            raise K8sError(f'Error from server (NotFound): {_api_name(kind)} "{name}" not found')
        return [o]
    items = M.listing(st, kind, None if all_ns else ns)
    sel = a.get("-l", "--selector")
    if sel:
        parsed = M.parse_label_selector(sel)
        items = [o for o in items if M.label_selector_match(parsed, M.labels_of(o))]
    fs = a.get("--field-selector")
    if fs:
        for part in fs.split(","):
            m = re.fullmatch(r"([\w.\[\]-]+)\s*(!=|==|=)\s*(.*)", part.strip())
            if not m:
                raise K8sError(f'error: invalid field selector: invalid selector: {part}')
            k, op, v = m.groups()
            if k not in KNOWN_FIELD_SELECTORS and not k.startswith(("metadata.", "spec.", "status.")):
                raise K8sError(f'Error from server (BadRequest): Unable to list "{M.KINDS[kind][0]}": field label not supported: {k}')
            items = [o for o in items if (_field_value(o, k) == v) == (op != "!=")]
    return items


def _field_value(o: dict, path: str) -> str:
    if path in ("status.reason",) and (o.get("status") or {}).get("reason"):
        return str(o["status"]["reason"])
    if path == "spec.nodeName":
        return o["spec"].get("nodeName", "") or ""
    if path == "status.phase" and o["kind"] == "Pod" and o["metadata"].get("deletionTimestamp"):
        return (o.get("status") or {}).get("phase", "")
    v = KX.get_path(o, path)
    if v is None:
        return ""
    return "true" if v is True else "false" if v is False else str(v)


# --------------------------------------------------------------------------- get

def _jsonpath(expr: str, data: Any) -> str:
    return KX.jsonpath(expr, data)


def _for_output(o: dict, state: dict) -> dict:
    o2 = M.public(o)
    if o["kind"] == "Pod" and (o.get("status") or {}).get("conditions"):
        pass
    return o2


def _read_template_file(ctx: Ctx, name: str) -> str:
    files = ctx.state.get("files") or {}
    path = name if name.startswith("/") else f"/home/lab/{name.lstrip('./')}"
    if path not in files:
        raise K8sError(f'error: error reading template file "{name}": open {name}: no such file or directory')
    return files[path]


def _render_objects(ctx: Ctx, items: list[dict], out_fmt: str | None, kind: str, wide: bool, all_ns: bool, a: Args,
                    prefix_names: bool = False, header: bool = True) -> str:
    st = ctx.state
    fmt = out_fmt or ""
    base_fmt, _, fmt_arg = fmt.partition("=")
    if base_fmt in ("yaml", "json", "jsonpath", "jsonpath-as-json", "custom-columns", "custom-columns-file", "go-template", "go-template-file", "template", "templatefile"):
        objs = [_for_output(o, st) for o in items]
        single = len(a.pos) >= 2 and "," not in a.pos[0] and len(items) == 1 and not (a.get("-l", "--selector"))
        if "/" in (a.pos[0] if a.pos else ""):
            single = len(items) == 1
        data = objs[0] if single else {"apiVersion": "v1", "items": objs, "kind": "List", "metadata": {"resourceVersion": ""}}
        if base_fmt == "yaml":
            return M.dump_yaml(data).rstrip("\n")
        if base_fmt == "json":
            return json.dumps(data, indent=4, sort_keys=True)
        if base_fmt == "jsonpath":
            return KX.jsonpath(fmt_arg, data)
        if base_fmt == "jsonpath-as-json":
            vals = KX._walk(KX._parse_steps(fmt_arg.strip("{}")), [data])
            return json.dumps(vals, indent=4)
        if base_fmt in ("go-template", "template"):
            return KX.gotemplate(fmt_arg, data)
        if base_fmt in ("go-template-file", "templatefile"):
            return KX.gotemplate(_read_template_file(ctx, fmt_arg), data)
        if base_fmt == "custom-columns":
            return KX.custom_columns(fmt_arg, items, a.has("--no-headers"))
        return KX.custom_columns(_read_template_file(ctx, fmt_arg).strip().replace("\n", ","), items, a.has("--no-headers"))
    if fmt == "name":
        return "\n".join(_ref(kind, M.name_of(o)) for o in items)
    if fmt not in ("", "wide"):
        raise K8sError(f'error: unable to match a printer suitable for the output format "{fmt}", allowed formats are: '
                       "custom-columns,custom-columns-file,go-template,go-template-file,json,jsonpath,jsonpath-as-json,jsonpath-file,name,template,templatefile,wide,yaml")
    H, R = D.render_rows(st, kind, items, wide or fmt == "wide", all_ns)
    extra = []
    if a.has("--show-labels"):
        extra.append(("LABELS", lambda o: ",".join(f"{k}={v}" for k, v in M.labels_of(o).items()) or "<none>"))
    for lc in [x for v in a.all("-L", "--label-columns") for x in v.split(",") if x]:
        extra.append((lc.upper().rsplit("/", 1)[-1], lambda o, lc=lc: M.labels_of(o).get(lc, "<none>")))
    for head, fn in extra:
        H = H + [head]
        R = [r + [fn(o)] for r, o in zip(R, items)]
    if prefix_names or a.has("--show-kind"):
        ni = 1 if all_ns and M.namespaced(kind) else 0
        for r in R:
            r[ni] = _ref(kind, r[ni])
    txt = D.table(H, R)
    if a.has("--no-headers"):
        txt = "\n".join(txt.split("\n")[1:])
    return txt


def _sort_items(items: list[dict], key: str) -> list[dict]:
    key = key.strip().strip("{}").lstrip(".")

    def k(o: dict):
        v = KX.get_path(o, key)
        if v is None:
            return (0, "")
        if isinstance(v, (int, float)):
            return (1, v)
        return (2, str(v))
    try:
        return sorted(items, key=k)
    except TypeError:
        return items


def cmd_get(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    all_ns = a.has("-A", "--all-namespaces")
    if a.get("--raw"):
        ctx.out.say(KX.get_raw(ctx, a.get("--raw")))
        return
    first = (a.pos[0].split("/")[0].lower() if a.pos else "")
    if a.pos and first.split(",")[0] in ("events", "event", "ev") and "," not in a.pos[0]:
        return cmd_events(ctx, a)
    targets = _parse_targets(ctx, a, a.pos)
    out_fmt = a.get("-o", "--output")
    multi = len(targets) > 1
    sections = []
    empties = 0
    for kind, name in targets:
        _forbid(ctx, a, "get" if name else "list", M.KINDS[kind][0], "" if all_ns else ns)
        items = _select(ctx, kind, ns, name, a, all_ns)
        for o in items:
            ctx.note("get", kind, M.ns_of(o), M.name_of(o))
        if not name:
            ctx.note("list", kind, ns)
        if not items:
            empties += 1
            if out_fmt in ("yaml", "json") or (out_fmt or "").startswith(("jsonpath", "go-template", "template", "custom-columns")):
                if not multi:
                    sections.append(_render_objects(ctx, items, out_fmt, kind, False, all_ns, a))
            continue
        if a.get("--sort-by"):
            items = _sort_items(items, a.get("--sort-by"))
        sections.append(_render_objects(ctx, items, out_fmt, kind, False, all_ns, a, prefix_names=multi or a.pos[0] == "all"))
    if sections:
        ctx.out.say("\n\n".join(sections))
    elif empties and not a.has("--ignore-not-found") and out_fmt not in ("yaml", "json", "name") and not (out_fmt or "").startswith(("jsonpath", "go-template", "template", "custom-columns")):
        kind0 = targets[0][0]
        ctx.out.say("No resources found" if (all_ns or not M.namespaced(kind0)) and not (not all_ns and M.namespaced(kind0)) else f"No resources found in {ns} namespace.")


def cmd_events(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    all_ns = a.has("-A", "--all-namespaces")
    evs = [e for e in ctx.state.get("k_events", []) if all_ns or e["ns"] == ns]
    fs = a.get("--field-selector")
    if fs:
        for part in fs.split(","):
            m = re.fullmatch(r"([\w.]+)\s*(!=|==|=)\s*(.*)", part.strip())
            if not m:
                raise K8sError(f"error: invalid field selector: invalid selector: {part}")
            k, op, v = m.groups()
            keep = (lambda e: e["name"] == v) if k == "involvedObject.name" else (lambda e: e["kind"].lower() == v.lower()) if k == "involvedObject.kind" \
                else (lambda e: e["type"] == v) if k in ("type",) else (lambda e: e["reason"] == v) if k == "reason" else None
            if keep is None:
                raise K8sError(f'Error from server (BadRequest): Unable to list "events": field label not supported: {k}')
            evs = [e for e in evs if keep(e) == (op != "!=")]
    types = a.get("--types")
    if types:
        evs = [e for e in evs if e["type"] in types.split(",")]
    if a.pos and a.pos[0].split("/")[0] not in ("events", "event", "ev") and "," not in a.pos[0]:
        evs = [e for e in evs if e["name"] == a.pos[0].split("/")[-1]]
    elif len(a.pos) > 1:
        evs = [e for e in evs if e["name"] in [x.split("/")[-1] for x in a.pos[1:]]]
    ctx.note("list", "Event", ns)
    if not evs:
        ctx.out.say(f"No resources found in {ns} namespace.")
        return
    out_fmt = a.get("-o", "--output")
    if out_fmt in ("yaml", "json") or (out_fmt or "").startswith(("jsonpath", "custom-columns")):
        objs = [{"apiVersion": "v1", "kind": "Event", "metadata": {"name": f'{e["name"]}.{M.det_hash(e["message"] + str(e["t"]), 12)}', "namespace": e["ns"]},
                 "involvedObject": {"kind": e["kind"], "name": e["name"], "namespace": e["ns"]}, "type": e["type"], "reason": e["reason"], "message": e["message"],
                 "count": e["count"], "lastTimestamp": A.iso(e["last"]), "firstTimestamp": A.iso(e["t"]), "source": {"component": e["source"]}} for e in sorted(evs, key=lambda x: x["last"])]
        data = {"apiVersion": "v1", "items": objs, "kind": "List", "metadata": {"resourceVersion": ""}}
        base, _, arg = out_fmt.partition("=")
        if base == "yaml":
            ctx.out.say(M.dump_yaml(data).rstrip("\n"))
        elif base == "json":
            ctx.out.say(json.dumps(data, indent=4, sort_keys=True))
        elif base == "jsonpath":
            ctx.out.say(KX.jsonpath(arg, data))
        else:
            ctx.out.say(KX.custom_columns(arg, objs, a.has("--no-headers")))
        return
    sort = a.get("--sort-by")
    if sort and "creationTimestamp" in sort:
        evs = sorted(evs, key=lambda e: e["t"])
    ctx.out.say(D.event_rows(ctx.state, evs, all_ns))


# --------------------------------------------------------------------------- describe / logs

def cmd_describe(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    targets = _parse_targets(ctx, a, a.pos)
    blocks = []
    for kind, name in targets:
        _forbid(ctx, a, "get", M.KINDS[kind][0], ns)
        items = _select(ctx, kind, ns, name, a, a.has("-A", "--all-namespaces"))
        if not items:
            ctx.out.say(f"No resources found in {ns} namespace.")
            continue
        for o in items:
            ctx.note("describe", kind, M.ns_of(o), M.name_of(o))
            blocks.append(D.describe(ctx.state, o))
    if blocks:
        ctx.out.say("\n\n\n".join(blocks))


def _pods_for_workload(ctx: Ctx, ns: str, spec: str) -> list[dict]:
    kind_word, _, name = spec.partition("/")
    kind = M.resolve_kind(kind_word)
    if kind is None:
        raise K8sError(f'error: the server doesn\'t have a resource type "{kind_word}"')
    o = M.get(ctx.state, kind, ns, name)
    if o is None:
        raise K8sError(f'Error from server (NotFound): {_api_name(kind)} "{name}" not found')
    if kind == "Pod":
        return [o]
    if kind == "Deployment":
        return sorted(C.pods_of_deployment(ctx.state, o), key=M.name_of)
    if kind == "ReplicaSet":
        return sorted(C._rs_pods(ctx.state, o), key=M.name_of)
    if kind in ("StatefulSet", "DaemonSet", "Job"):
        return sorted([p for p in M.listing(ctx.state, "Pod", ns) if C._is_owned(p, o)], key=M.name_of)
    if kind == "CronJob":
        raise K8sError(f"error: cannot get the logs of cronjob/{name}: logs come from its Jobs (kubectl logs job/<name>)")
    if kind == "Service":
        return [e["pod"] for e in C.service_endpoints(ctx.state, o) if e.get("pod")]
    raise K8sError(f'error: cannot get logs of {kind_word}/{name}')


def cmd_logs(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    sel = a.get("-l", "--selector")
    if sel:
        parsed = M.parse_label_selector(sel)
        pods = [p for p in M.listing(ctx.state, "Pod", ns) if M.label_selector_match(parsed, M.labels_of(p))]
        if not pods:
            ctx.out.say(f"No resources found in {ns} namespace.")
            return
    else:
        if not a.pos:
            raise K8sError("error: expected 'logs [-f] [-p] (POD | TYPE/NAME) [-c CONTAINER]'.\nPOD or TYPE/NAME is a required argument for the logs command\nSee 'kubectl logs -h' for help and examples")
        spec = a.pos[0]
        pods = _pods_for_workload(ctx, ns, spec if "/" in spec else f"pod/{spec}")
        if "/" in spec and len(pods) > 1:
            ctx.out.say(f"Found {len(pods)} pods, using pod/{M.name_of(pods[0])}")
        if not pods:
            raise K8sError(f'error: no pods found for {spec}')
        pods = pods[:1]
    previous = a.has("--previous", "-p") or "-p" in a.bools
    tail = a.get("--tail")
    all_c = a.has("--all-containers") or a.get("--all-containers") == "true"
    prefix = a.has("--prefix") or a.get("--prefix") == "true"
    stamps = a.has("--timestamps") or a.get("--timestamps") == "true"
    since = a.get("--since")
    if since and not re.fullmatch(r"\d+[smh]", since):
        raise K8sError(f'error: invalid argument "{since}" for "--since" flag: time: invalid duration "{since}"')
    from . import k8s_kwok
    if any(k8s_kwok.on_fake_node(ctx.state, p) for p in pods):
        raise K8sError(k8s_kwok.NO_CONTAINER)
    for pod in pods:
        cname = a.get("-c", "--container")
        ctrs = pod["spec"].get("containers") or []
        inits = pod["spec"].get("initContainers") or []
        if cname is None:
            if all_c or sel:
                targets = [c["name"] for c in inits + ctrs] if all_c else [ctrs[0]["name"]]
            else:
                if len(ctrs) > 1 or inits:
                    names = ", ".join(c["name"] for c in ctrs)
                    ictxt = f" (init containers: {', '.join(c['name'] for c in inits)})" if inits else ""
                    ctx.out.say(f'Defaulted container "{ctrs[0]["name"]}" out of: {names}{ictxt}')
                targets = [ctrs[0]["name"]]
        else:
            if cname not in {c["name"] for c in ctrs + inits}:
                raise K8sError(f'Error from server (BadRequest): container {cname} is not valid for pod {M.name_of(pod)}')
            targets = [cname]
        ctx.note("logs", "Pod", ns, M.name_of(pod))
        _forbid(ctx, a, "get", "pods/log", ns)
        for cn in targets:
            is_init = cn in {c["name"] for c in inits}
            pst = pod.get("status") or {}
            cs = next((c for c in (pst.get("initContainerStatuses") if is_init else pst.get("containerStatuses")) or [] if c["name"] == cn), None)
            if cs is None or not pod["spec"].get("nodeName"):
                raise K8sError(f'Error from server (BadRequest): container "{cn}" in pod "{M.name_of(pod)}" is waiting to start: {"PodInitializing" if pod["spec"].get("nodeName") else "ContainerCreating"}')
            state_ = cs.get("state") or {}
            waiting = state_.get("waiting")
            if waiting and waiting.get("reason") in ("ContainerCreating", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError", "PodInitializing"):
                raise K8sError(f'Error from server (BadRequest): container "{cn}" in pod "{M.name_of(pod)}" is waiting to start: {waiting["reason"]}')
            if previous and "terminated" not in (cs.get("lastState") or {}):
                raise K8sError(f'Error from server (BadRequest): previous terminated container "{cn}" in pod "{M.name_of(pod)}" not found')
            lines = list(cs.get("_logs") or [])
            if cn == ctrs[0]["name"] and not previous:
                lines += pod.get("_reqlog") or []  # requests the application has handled
            if tail and tail.lstrip("-").isdigit() and int(tail) >= 0:
                lines = lines[-int(tail):] if int(tail) else []
            if stamps:
                lines = [f"{A.iso(int(ctx.state.get('clock', 0)) - 60)} {l}" for l in lines]
            if prefix or (all_c and len(pods) * len(targets) > 1):
                lines = [f"[pod/{M.name_of(pod)}/{cn}] {l}" for l in lines]
            if lines:
                ctx.out.say("\n".join(lines))


# --------------------------------------------------------------------------- apply / create / replace / delete / patch

def _lab_path(name: str) -> str:
    """Where a path typed in the terminal (whose directory is /home/lab) points."""
    if name == "~" or name.startswith("~/"):
        name = "/home/lab" + name[1:]
    return posixpath.normpath(name if name.startswith("/") else f"/home/lab/{name}")


def _read_manifest(ctx: Ctx, a: Args, flag_values: list[str]) -> list[tuple[str, dict]]:
    docs: list[tuple[str, dict]] = []
    files = ctx.state.setdefault("files", {})
    overlay = a.get("-k", "--kustomize")
    if overlay:
        if flag_values:
            raise K8sError("error: only one of -f or -k can be specified")
        docs = [(overlay, d) for d in k8s_kustomize.build(files, _lab_path(overlay))]
    for f in flag_values:
        if f == "-":
            if not ctx.stdin.strip():
                raise K8sError("error: no objects passed to apply")
            for d in M.load_yaml_docs(ctx.stdin):
                docs.append(("STDIN", d))
            continue
        if f.startswith(("http://", "https://")):
            raise K8sError(f'error: Get "{f}": dial tcp: lookup {f.split("/")[2]}: no such host (this lab terminal has no internet access)')
        path = _lab_path(f)
        if path in files:
            paths = [path]
        elif f in files:
            paths = [f]
        else:
            prefix = path.rstrip("/") + "/"
            inside = sorted(p for p in files if p.startswith(prefix))
            if not inside:
                raise K8sError(f'error: the path "{f}" does not exist')
            recursive = a.has("-R", "--recursive")
            paths = [p for p in inside if p.endswith((".yaml", ".yml", ".json")) and (recursive or "/" not in p[len(prefix):])]
            if not paths:
                raise K8sError(f'error: error reading [{f}]: recognized file extensions are [.json .yaml .yml]')
        for p in paths:
            for d in M.load_yaml_docs(files[p]):
                docs.append((p if len(paths) > 1 else f, d))
    if not docs:
        raise K8sError("error: no objects passed to apply")
    return docs


def cmd_kustomize(ctx: Ctx, a: Args) -> None:
    directory = a.pos[0] if a.pos else "."
    docs = k8s_kustomize.build(ctx.state.setdefault("files", {}), _lab_path(directory))
    ctx.out.say("---\n".join(M.dump_yaml(d) for d in docs).rstrip("\n"))


def _verb_line(kind: str, name: str, verb: str) -> str:
    return f"{_ref(kind, name)} {verb}"


def cmd_apply(ctx: Ctx, a: Args, mode: str = "apply") -> None:
    files = a.all("-f", "--filename")
    if not files and not a.get("-k", "--kustomize"):
        raise K8sError("error: must specify one of -f and -k")
    docs = _read_manifest(ctx, a, files)
    ns = _ns(ctx, a)
    dry = a.get("--dry-run")
    if dry not in (None, "client", "server", "none", "true", "false"):
        raise K8sError(f'error: invalid dry-run value ({dry}). Must be "none", "server", or "client".')
    out_fmt = (a.get("-o", "--output") or "").partition("=")[0]
    errors = []
    for fname, doc in docs:
        kind = doc.get("kind")
        try:
            if dry in ("client", "server", "true"):
                scratch = copy.deepcopy(ctx.state)
                fn = {"apply": A.apply, "create": A.create, "replace": A.replace}[mode]
                verb, obj = fn(scratch, doc, ns, fname)
                if out_fmt in ("yaml", "json"):
                    ctx.out.say(M.dump_yaml(obj).rstrip("\n") if out_fmt == "yaml" else json.dumps(M.public(obj), indent=4, sort_keys=True))
                elif out_fmt == "name":
                    ctx.out.say(_ref(obj["kind"], M.name_of(obj)))
                else:
                    ctx.out.say(f"{_ref(obj['kind'], M.name_of(obj))} {verb} ({'server dry run' if dry == 'server' else 'dry run'})")
                continue
            fn = {"apply": A.apply, "create": A.create, "replace": A.replace}[mode]
            verb, obj = fn(ctx.state, doc, ns, fname)
            if mode == "replace":
                verb = "replaced" if verb != "unchanged" else "replaced"
            ctx.note(mode, obj["kind"], M.ns_of(obj), M.name_of(obj))
            if out_fmt == "name":
                ctx.out.say(_ref(obj["kind"], M.name_of(obj)))
            elif out_fmt in ("yaml", "json"):
                ctx.out.say(M.dump_yaml(obj).rstrip("\n") if out_fmt == "yaml" else json.dumps(M.public(obj), indent=4, sort_keys=True))
            else:
                ctx.out.say(_verb_line(obj["kind"], M.name_of(obj), verb))
        except K8sError as exc:
            errors.append(str(exc))
    if errors:
        ctx.out.rc = 1
        ctx.out.say("\n".join(errors))


def _create_literals(a: Args) -> dict[str, str]:
    data = {}
    for lit in a.all("--from-literal"):
        if "=" not in lit:
            raise K8sError(f'error: invalid literal source {lit}, expected key=value')
        k, v = lit.split("=", 1)
        data[k] = v
    return data


def cmd_create(ctx: Ctx, a: Args) -> None:
    if a.all("-f", "--filename"):
        return cmd_apply(ctx, a, "create")
    ns = _ns(ctx, a)
    if not a.pos:
        raise K8sError("error: must specify one of -f and -k\n\nCreate a resource from a file or from stdin.")
    what = a.pos[0].lower()
    name = a.pos[1] if len(a.pos) > 1 else ""
    dry = a.get("--dry-run") in ("client", "server", "true")
    if what == "secret":
        sub = a.pos[1] if len(a.pos) > 1 else ""
        name = a.pos[2] if len(a.pos) > 2 else ""
        if sub not in ("generic", "docker-registry", "tls"):
            raise K8sError('error: must specify one of generic, docker-registry or tls\nExample: kubectl create secret generic NAME --from-literal=key=value')
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        if sub == "generic":
            doc = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": ns}, "type": "Opaque",
                   "data": {k: M.b64(v) for k, v in _create_literals(a).items()}}
        elif sub == "docker-registry":
            server, user, pw = a.get("--docker-server", default="https://index.docker.io/v1/"), a.get("--docker-username"), a.get("--docker-password")
            if not user or not pw:
                raise K8sError("error: required flag(s) \"docker-password\", \"docker-username\" not set" if not user and not pw else
                               f"error: required flag(s) \"{'docker-username' if not user else 'docker-password'}\" not set")
            host = server.replace("https://", "").replace("http://", "").rstrip("/").split("/")[0] if "docker.io" not in server else "docker.io"
            cfg = {"auths": {host: {"username": user, "password": pw, "email": a.get("--docker-email", default=""),
                                    "auth": M.b64(f"{user}:{pw}")}}}
            doc = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": ns}, "type": "kubernetes.io/dockerconfigjson",
                   "data": {".dockerconfigjson": M.b64(json.dumps(cfg))}}
        else:
            files = ctx.state.get("files", {})
            vals = {}
            for flag, key in (("--cert", "tls.crt"), ("--key", "tls.key")):
                path = a.get(flag)
                if not path:
                    raise K8sError(f'error: required flag(s) "{flag[2:]}" not set')
                full = path if path.startswith("/") else f"/home/lab/{path.lstrip('./')}"
                if full not in files:
                    raise K8sError(f"error: error reading {path}: open {path}: no such file or directory (create it in the Manifest editor first, or use a Secret that already exists)")
                vals[key] = M.b64(files[full])
            doc = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": ns}, "type": "kubernetes.io/tls", "data": vals}
        return _create_one(ctx, doc, ns, dry, a)
    if what in ("configmap", "cm"):
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        data = _create_literals(a)
        for envf in a.all("--from-env-file"):
            full = envf if envf.startswith("/") else f"/home/lab/{envf.lstrip('./')}"
            files = ctx.state.get("files", {})
            if full not in files:
                raise K8sError(f"error: error reading {envf}: open {envf}: no such file or directory")
            for line in files[full].splitlines():
                if line.strip() and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    data[k.strip()] = v
        for src in a.all("--from-file"):
            key, _, path = src.partition("=")
            path = path or key
            files = ctx.state.get("files", {})
            full = path if path.startswith("/") else f"/home/lab/{path}"
            if full not in files:
                raise K8sError(f'error: error reading {path}: no such file or directory')
            data[key if "=" in src else path.rsplit("/", 1)[-1]] = files[full]
        return _create_one(ctx, {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": name, "namespace": ns}, "data": data}, ns, dry, a)
    if what in ("namespace", "ns"):
        return _create_one(ctx, {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name}}, ns, dry, a)
    if what in ("serviceaccount", "sa"):
        return _create_one(ctx, {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": name, "namespace": ns}}, ns, dry, a)
    if what in ("deployment", "deploy"):
        image = a.get("--image")
        if not name or not image:
            raise K8sError('error: required flag(s) "image" not set' if not image else "error: exactly one NAME is required, got 0")
        c = {"name": image.rsplit("/", 1)[-1].split(":")[0].split("@")[0], "image": image}
        if a.get("--port"):
            c["ports"] = [{"containerPort": int(a.get("--port"))}]
        if a.after:
            c["command"] = list(a.after)
        doc = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": ns, "labels": {"app": name}},
               "spec": {"replicas": int(a.get("--replicas", default="1")), "selector": {"matchLabels": {"app": name}},
                        "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [c]}}}}
        return _create_one(ctx, doc, ns, dry, a)
    if what in ("role", "clusterrole"):
        verbs = [v for x in a.all("--verb") for v in x.split(",")]
        resources = [r for x in a.all("--resource") for r in x.split(",")]
        if not verbs or not resources:
            raise K8sError("error: at least one verb and one resource are required" if what == "role" else "error: at least one verb and one resource are required")
        groups = set()
        res_names = []
        for r in resources:
            base, _, grp = r.partition(".")
            kind = M.resolve_kind(base)
            if kind is None and base != "*":
                raise K8sError(f'error: the server doesn\'t have a resource type "{base}"')
            res_names.append(M.KINDS[kind][0] if kind else "*")
            groups.add(grp or (M.GROUP.get(kind, "") if kind else "*"))
        rules = [{"verbs": verbs, "apiGroups": sorted(groups) or [""], "resources": res_names}]
        doc = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role" if what == "role" else "ClusterRole", "metadata": {"name": name}, "rules": rules}
        if what == "role":
            doc["metadata"]["namespace"] = ns
        return _create_one(ctx, doc, ns, dry, a)
    if what in ("rolebinding", "clusterrolebinding"):
        role, crole = a.get("--role"), a.get("--clusterrole")
        if not role and not crole:
            raise K8sError('error: exactly one of --clusterrole or --role must be specified')
        subjects = []
        for sa in a.all("--serviceaccount"):
            sns, _, sname = sa.partition(":")
            if not sname:
                raise K8sError(f'error: serviceaccount must be <namespace>:<name>, got {sa}')
            subjects.append({"kind": "ServiceAccount", "name": sname, "namespace": sns})
        for u in a.all("--user"):
            subjects.append({"apiGroup": "rbac.authorization.k8s.io", "kind": "User", "name": u})
        for g in a.all("--group"):
            subjects.append({"apiGroup": "rbac.authorization.k8s.io", "kind": "Group", "name": g})
        doc = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding" if what == "rolebinding" else "ClusterRoleBinding",
               "metadata": {"name": name}, "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role" if role else "ClusterRole", "name": role or crole},
               "subjects": subjects}
        if what == "rolebinding":
            doc["metadata"]["namespace"] = ns
        return _create_one(ctx, doc, ns, dry, a)
    if what in ("quota", "resourcequota"):
        hard = {}
        for pair in (a.get("--hard") or "").split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                hard[k] = v
        return _create_one(ctx, {"apiVersion": "v1", "kind": "ResourceQuota", "metadata": {"name": name, "namespace": ns}, "spec": {"hard": hard}}, ns, dry, a)
    doc = KX.build_create(ctx, a, what, ns)
    if doc is not None:
        return _create_one(ctx, doc, ns, dry, a)
    if what == "service":
        sub = a.pos[1].lower() if len(a.pos) > 1 else ""
        sname = a.pos[2] if len(a.pos) > 2 else ""
        if sub not in ("clusterip", "nodeport", "loadbalancer", "externalname") or not sname:
            raise K8sError("error: must specify one of clusterip, externalname, loadbalancer, nodeport" if sub not in ("clusterip", "nodeport", "loadbalancer", "externalname") else "error: exactly one NAME is required, got 0")
        spec: dict = {"type": {"clusterip": "ClusterIP", "nodeport": "NodePort", "loadbalancer": "LoadBalancer", "externalname": "ExternalName"}[sub]}
        if sub == "externalname":
            if not a.get("--external-name"):
                raise K8sError('error: required flag(s) "external-name" not set')
            spec["externalName"] = a.get("--external-name")
        else:
            ports = []
            for t in a.all("--tcp"):
                pp, _, tp = t.partition(":")
                ports.append({"name": pp, "port": int(pp), "protocol": "TCP", "targetPort": int(tp or pp)})
                if sub in ("nodeport",) and a.get("--node-port"):
                    ports[-1]["nodePort"] = int(a.get("--node-port"))
            if not ports:
                raise K8sError('error: at least one tcp port specifier must be provided')
            spec["ports"] = ports
            spec["selector"] = {"app": sname}
            if a.get("--clusterip") == "None" or a.has("--headless"):
                spec["clusterIP"] = "None"
        return _create_one(ctx, {"apiVersion": "v1", "kind": "Service", "metadata": {"name": sname, "namespace": ns, "labels": {"app": sname}}, "spec": spec}, ns, dry, a)
    raise K8sError(f'error: unknown command "{a.pos[0]}" for "kubectl create"')


def _create_one(ctx: Ctx, doc: dict, ns: str, dry: bool = False, a: Args | None = None) -> None:
    out_fmt = (a.get("-o", "--output") if a else None) or ""
    if dry:
        scratch = copy.deepcopy(ctx.state)
        if not (a and a.get("--dry-run") == "server") and doc.get("kind") in M.KINDS:
            # a client-side dry run never contacts the cluster, so an object that already exists is not an error
            md = doc.get("metadata") or {}
            M.objs(scratch, doc["kind"]).pop(M.key(doc["kind"], md.get("namespace") or ns, md.get("name", "")), None)
        verb, obj = A.create(scratch, doc, ns)
        base = out_fmt.partition("=")[0]
        if base in ("yaml", "json"):
            shown = KX.client_dry_yaml(doc)
            ctx.out.say(KX.dump_sorted(shown) if base == "yaml" else json.dumps(M.public(shown), indent=4, sort_keys=True))
        elif base == "name":
            ctx.out.say(_ref(obj["kind"], M.name_of(obj)))
        else:
            mode = "server dry run" if a and a.get("--dry-run") == "server" else "dry run"
            ctx.out.say(f"{_ref(obj['kind'], M.name_of(obj))} created ({mode})")
        return
    verb, obj = A.create(ctx.state, doc, ns)
    ctx.note("create", obj["kind"], M.ns_of(obj), M.name_of(obj))
    base = out_fmt.partition("=")[0]
    if base == "yaml":
        ctx.out.say(M.dump_yaml(obj).rstrip("\n"))
    elif base == "json":
        ctx.out.say(json.dumps(M.public(obj), indent=4, sort_keys=True))
    elif base == "name":
        ctx.out.say(_ref(obj["kind"], M.name_of(obj)))
    else:
        ctx.out.say(f"{_ref(obj['kind'], M.name_of(obj))} created")


def cmd_delete(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    force = a.has("--force")
    grace = a.get("--grace-period")
    gp = int(grace) if grace and grace.lstrip("-").isdigit() else None
    if a.has("--now"):
        gp = 1
    files = a.all("-f", "--filename")
    todo: list[tuple[str, str, str]] = []
    if files or a.get("-k", "--kustomize"):
        for _, doc in _read_manifest(ctx, a, files):
            kind = doc.get("kind")
            if kind not in M.KINDS:
                raise K8sError(f'error: no matches for kind "{kind}"')
            md = doc.get("metadata") or {}
            todo.append((kind, md.get("namespace") or ns, md.get("name", "")))
    else:
        targets = _parse_targets(ctx, a, a.pos)
        for kind, name in targets:
            if name is None and not a.has("--all") and not a.get("-l", "--selector") and not a.get("--field-selector"):
                raise K8sError("error: resource(s) were provided, but no name was specified")
            for o in _select(ctx, kind, ns, name, a, a.has("-A", "--all-namespaces")):
                todo.append((kind, M.ns_of(o), M.name_of(o)))
        if not todo:
            if not a.has("--ignore-not-found"):
                ctx.out.say("No resources found")
            return
    cascade = (a.get("--cascade") or "background").lower()
    if cascade not in ("background", "foreground", "orphan", "true", "false"):
        raise K8sError(f'error: Invalid cascade value ({cascade}). Must be "background", "foreground", or "orphan".')
    for kind, ons, name in todo:
        try:
            _forbid(ctx, a, "delete", M.KINDS[kind][0], ons)
            if cascade in ("orphan", "false"):
                owner = M.get(ctx.state, kind, ons, name)
                if owner is not None:
                    for k2 in ("ReplicaSet", "Job", "Pod"):
                        for dep in M.objs(ctx.state, k2).values():
                            md = dep["metadata"]
                            refs = [r for r in md.get("ownerReferences") or [] if r.get("uid") != owner["metadata"].get("uid")]
                            if len(refs) != len(md.get("ownerReferences") or []):
                                md["ownerReferences"] = refs
                                if not refs:
                                    md.pop("ownerReferences")
            msg = A.delete(ctx.state, kind, ons, name, force=force, graceperiod=gp)
            ctx.note("delete", kind, ons, name)
            if kind == "Pod" and "deleted" in msg and not force:
                ctx.out.say(f'pod "{name}" deleted')
            elif kind == "Pod":
                ctx.out.say(msg if "force" in msg else f'pod "{name}" deleted')
            else:
                full = f'{_ref(kind, name).split("/")[0]} "{name}" deleted'
                ctx.out.say(full)
        except K8sError as exc:
            ctx.out.fail(str(exc))
    if force and gp == 0:
        ctx.out.lines.insert(0, "Warning: Immediate deletion does not wait for confirmation that the running resource has been terminated. "
                                 "The resource may continue to run on the cluster indefinitely.")


def cmd_patch(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    body_txt = a.get("-p", "--patch")
    if body_txt is None:
        raise K8sError('error: must specify --patch or --patch-file containing the contents of the patch')
    try:
        body = json.loads(body_txt)
    except ValueError:
        try:
            import yaml
            body = yaml.safe_load(body_txt)
            if not isinstance(body, (dict, list)):
                raise ValueError
        except Exception:
            raise K8sError(f'error: unable to parse "{body_txt}": yaml: did not find expected node content') from None
    ptype = {"merge": "merge", "json": "json", "strategic": "strategic"}.get(a.get("--type", default="strategic"))
    if ptype is None:
        raise K8sError(f'error: --type must be one of strategic, merge or json, got "{a.get("--type")}"')
    for kind, name in _parse_targets(ctx, a, a.pos):
        if name is None:
            raise K8sError("error: resource name may not be empty")
        if kind in M.custom_definitions() and ptype == "strategic":
            raise K8sError("Error from server (UnsupportedMediaType): the body of the request was in an unknown format - accepted "
                           "media types include: application/json-patch+json, application/merge-patch+json, application/apply-patch+yaml")
        _forbid(ctx, a, "patch", M.KINDS[kind][0], ns)
        verb, obj = A.patch(ctx.state, kind, ns, name, body, ptype)
        ctx.note("patch", kind, ns, name)
        ctx.out.say(f"{_ref(kind, name)} {verb}")


def _for_each(ctx: Ctx, a: Args, pos: list[str]) -> list[tuple[str, str, str]]:
    ns = _ns(ctx, a)
    res = []
    for kind, name in _parse_targets(ctx, a, pos):
        for o in _select(ctx, kind, ns, name, a, a.has("-A", "--all-namespaces")):
            res.append((kind, M.ns_of(o), M.name_of(o)))
    return res


def cmd_label(ctx: Ctx, a: Args, field: str = "labels") -> None:
    pos = a.pos
    if len(pos) < 2:
        raise K8sError(f"error: one or more resources must be specified as <resource> <name> and one or more {field} as <key>=<value>")
    kvs = [p for p in pos if "=" in p or p.endswith("-")]
    res_pos = [p for p in pos if p not in kvs]
    if not kvs:
        raise K8sError(f"error: at least one {field[:-1]} update is required")
    for kind, ns, name in _for_each(ctx, a, res_pos):
        o = M.get(ctx.state, kind, ns, name)
        cur = dict(o["metadata"].get(field) or {})
        for kv in kvs:
            if kv.endswith("-") and "=" not in kv:
                cur.pop(kv[:-1], None)
                continue
            k, v = kv.split("=", 1)
            if k in cur and cur[k] != v and not a.has("--overwrite"):
                raise K8sError(f"error: '{k}' already has a value ({cur[k]}), and --overwrite is false")
            cur[k] = v
        o["metadata"][field] = cur
        if not cur:
            o["metadata"].pop(field, None)
        o["metadata"]["resourceVersion"] = str(1000 + M.next_seq(ctx.state))
        ctx.note("patch", kind, ns, name)
        ctx.out.say(f"{_ref(kind, name)} {'labeled' if field == 'labels' else 'annotated'}")


def cmd_taint(ctx: Ctx, a: Args) -> None:
    pos = a.pos
    if len(pos) < 3 or pos[0] not in ("nodes", "node", "no"):
        raise K8sError("error: at least one taint update is required" if len(pos) < 3 else "error: can only taint nodes")
    node = M.get(ctx.state, "Node", "", pos[1])
    if node is None:
        raise K8sError(f'Error from server (NotFound): nodes "{pos[1]}" not found')
    for spec in pos[2:]:
        remove = spec.endswith("-")
        body = spec[:-1] if remove else spec
        key_val, _, effect = body.partition(":")
        key, _, val = key_val.partition("=")
        taints = node["spec"].get("taints") or []
        if remove:
            new = [t for t in taints if not (t["key"] == key and (not effect or t["effect"] == effect))]
            if len(new) == len(taints):
                raise K8sError(f"error: taint \"{body}\" not found")
            node["spec"]["taints"] = new
            ctx.out.say(f"node/{pos[1]} untainted")
        else:
            if effect not in ("NoSchedule", "PreferNoSchedule", "NoExecute"):
                raise K8sError(f"error: invalid taint effect: {effect}, unsupported taint effect")
            existing = next((t for t in taints if t["key"] == key and t["effect"] == effect), None)
            if existing and not a.has("--overwrite"):
                raise K8sError(f"error: node {pos[1]} already has {key} taint(s) with same effect(s) and --overwrite is false")
            if existing:
                taints.remove(existing)
            t = {"key": key, "effect": effect}
            if val:
                t["value"] = val
            taints.append(t)
            node["spec"]["taints"] = taints
            ctx.out.say(f"node/{pos[1]} tainted")
        ctx.note("patch", "Node", "", pos[1])


def cmd_cordon(ctx: Ctx, a: Args, on: bool) -> None:
    if not a.pos:
        raise K8sError("error: expected 'cordon NODE'" if on else "error: expected 'uncordon NODE'")
    for name in a.pos:
        node = M.get(ctx.state, "Node", "", name)
        if node is None:
            raise K8sError(f'Error from server (NotFound): nodes "{name}" not found')
        if bool(node["spec"].get("unschedulable")) == on:
            ctx.out.say(f"node/{name} already {'cordoned' if on else 'uncordoned'}")
            continue
        node["spec"]["unschedulable"] = on or None
        if not on:
            node["spec"].pop("unschedulable", None)
        ctx.note("patch", "Node", "", name)
        A.record_event(ctx.state, node, "Normal", "NodeNotSchedulable" if on else "NodeSchedulable",
                       f"Node {name} status is now: {'NodeNotSchedulable' if on else 'NodeSchedulable'}")
        ctx.out.say(f"node/{name} {'cordoned' if on else 'uncordoned'}")


def cmd_drain(ctx: Ctx, a: Args) -> None:
    if not a.pos:
        raise K8sError("error: USAGE: drain NODE [flags]\nSee 'kubectl drain -h' for help and examples")
    name = a.pos[0]
    node = M.get(ctx.state, "Node", "", name)
    if node is None:
        raise K8sError(f'Error from server (NotFound): nodes "{name}" not found')
    st = ctx.state
    if not node["spec"].get("unschedulable"):
        node["spec"]["unschedulable"] = True
        ctx.out.say(f"node/{name} cordoned")
    else:
        ctx.out.say(f"node/{name} already cordoned")
    ctx.note("patch", "Node", "", name)
    ctx.note("drain", "Node", "", name)
    pods = [p for p in M.objs(st, "Pod").values() if p["spec"].get("nodeName") == name]
    ds_pods, local, unmanaged, evictable = [], [], [], []
    for p in sorted(pods, key=lambda x: (M.ns_of(x), M.name_of(x))):
        ref = C.owner_ref(p)
        label = f"{M.ns_of(p)}/{M.name_of(p)}"
        if ref and ref.get("kind") == "DaemonSet":
            ds_pods.append(label)
            continue
        if not ref:
            unmanaged.append(label)
            continue
        if any("emptyDir" in v for v in p["spec"].get("volumes") or []):
            local.append(label)
        evictable.append(p)
    problems = []
    if ds_pods and not a.has("--ignore-daemonsets"):
        problems.append(f"cannot delete DaemonSet-managed Pods (use --ignore-daemonsets to ignore): {', '.join(ds_pods)}")
    if local and not (a.has("--delete-emptydir-data", "--delete-local-data")):
        problems.append(f"cannot delete Pods with local storage (use --delete-emptydir-data to override): {', '.join(local)}")
    if unmanaged and not a.has("--force"):
        problems.append(f"cannot delete Pods declared without a controller (use --force to override): {', '.join(unmanaged)}")
    if problems:
        ctx.out.fail(f'error: unable to drain node "{name}" due to error: [{", ".join(problems)}], continuing command...\n'
                     f"There are pending nodes to be drained:\n {name}\n" + "\n".join(problems))
        return
    if ds_pods:
        ctx.out.say("Warning: ignoring DaemonSet-managed Pods: " + ", ".join(ds_pods))
    victims = evictable + ([p for p in pods if not C.owner_ref(p)] if a.has("--force") else [])
    blocked = []
    for p in victims:
        label = f"{M.ns_of(p)}/{M.name_of(p)}"
        # PodDisruptionBudgets are consulted before each eviction
        ok = True
        for pdb in M.listing(st, "PodDisruptionBudget", M.ns_of(p)):
            if M.sel_match(pdb["spec"].get("selector"), M.labels_of(p)) and C.pod_ready(p) and int((pdb.get("status") or {}).get("disruptionsAllowed", 0)) < 1:
                ctx.out.say(f'evicting pod {label}')
                ctx.out.say(f'error when evicting pods/"{M.name_of(p)}" -n "{M.ns_of(p)}" (will retry after 5s): Cannot evict pod as it would violate the pod\'s disruption budget.')
                blocked.append(label)
                ok = False
                break
        if not ok:
            continue
        ctx.out.say(f"evicting pod {label}")
        M.objs(st, "Pod").pop(M.key("Pod", M.ns_of(p), M.name_of(p)), None)
        ctx.out.lines.append(f"pod/{M.name_of(p)} evicted")
        C.reconcile(st)
    if blocked:
        ctx.out.fail(f'error: unable to drain node "{name}" due to error: error when evicting pods/{blocked[0].split("/")[1]}: global timeout reached: 1m0s')
        return
    ctx.out.say(f"node/{name} drained")


def cmd_scale(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    rep = a.get("--replicas")
    if rep is None or not rep.lstrip("-").isdigit():
        raise K8sError("error: required flag(s) \"replicas\" not set")
    if int(rep) < 0:
        raise K8sError(f'error: invalid replicas: {rep}')
    for kind, name in _parse_targets(ctx, a, a.pos):
        if kind not in ("Deployment", "ReplicaSet", "StatefulSet"):
            raise K8sError(f"error: cannot scale {kind.lower()}: the resource does not have a scale subresource")
        names = [name] if name else [M.name_of(o) for o in _select(ctx, kind, ns, None, a, False)]
        if not names:
            raise K8sError("error: no objects passed to scale")
        for nm in names:
            o = M.get(ctx.state, kind, ns, nm)
            if o is None:
                raise K8sError(f'Error from server (NotFound): {_api_name(kind)} "{nm}" not found')
            cur = a.get("--current-replicas")
            if cur is not None and int(cur) != int(o["spec"].get("replicas", 1)):
                raise K8sError(f'error: Expected replicas to be {cur}, was {o["spec"].get("replicas", 1)}')
            _forbid(ctx, a, "patch", M.KINDS[kind][0] + "/scale", ns)
            o["spec"]["replicas"] = int(rep)
            o["metadata"]["generation"] = int(o["metadata"].get("generation", 1)) + 1
            ctx.note("patch", kind, ns, nm)
            ctx.out.say(f"{_ref(kind, nm)} scaled")


WORKLOADS = ("Deployment", "DaemonSet", "StatefulSet", "ReplicaSet")
SET_KINDS = WORKLOADS + ("CronJob", "Job")


def _tpl(o: dict) -> dict:
    """The pod template of a workload (a CronJob keeps it under jobTemplate)."""
    return o["spec"]["jobTemplate"]["spec"]["template"] if o["kind"] == "CronJob" else o["spec"]["template"]


def _workload(ctx: Ctx, ns: str, spec: str, kinds=("Deployment",)) -> dict:
    kind_word, _, name = spec.partition("/")
    kind = M.resolve_kind(kind_word) if "/" in spec else "Deployment"
    if "/" not in spec:
        name = spec
    if kind is None:
        raise K8sError(f'error: the server doesn\'t have a resource type "{kind_word}"')
    if kind not in kinds:
        raise K8sError(f'error: unable to decode: unsupported resource {kind_word} for this command')
    o = M.get(ctx.state, kind, ns, name)
    if o is None:
        raise K8sError(f'Error from server (NotFound): {_api_name(kind)} "{name}" not found')
    return o


def _join_target(rest: list[str]) -> list[str]:
    """Accept both `deployment/api` and `deployment api` as the target of set / rollout."""
    if rest and "/" not in rest[0] and M.resolve_kind(rest[0]) and len(rest) > 1 and "=" not in rest[1] and not rest[1].startswith("-"):
        return [f"{rest[0]}/{rest[1]}"] + rest[2:]
    return rest


def _bump(ctx: Ctx, o: dict) -> None:
    o["metadata"]["generation"] = int(o["metadata"].get("generation", 1)) + 1
    o["metadata"]["resourceVersion"] = str(1000 + M.next_seq(ctx.state))


def cmd_set(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    if not a.pos:
        raise K8sError("error: Required subcommand missing; use image, env, resources or serviceaccount")
    sub, rest = a.pos[0], _join_target(a.pos[1:])
    if sub == "image":
        if len(rest) < 2:
            raise K8sError("error: at least one image update is required")
        dep = _workload(ctx, ns, rest[0], SET_KINDS)
        for pair in rest[1:]:
            cname, _, image = pair.partition("=")
            if not image:
                raise K8sError(f'error: unable to parse image update "{pair}"')
            ctrs = _tpl(dep)["spec"]["containers"]
            hit = [c for c in ctrs if cname == "*" or c["name"] == cname]
            if not hit:
                raise K8sError(f'error: unable to find container named "{cname}"')
            for c in hit:
                c["image"] = image
        _bump(ctx, dep)
        ctx.note("patch", dep["kind"], ns, M.name_of(dep))
        ctx.out.say(f"{_ref(dep['kind'], M.name_of(dep))} image updated")
    elif sub == "env":
        if not rest:
            raise K8sError("error: resource is required")
        dep = _workload(ctx, ns, rest[0], SET_KINDS)
        cname = a.get("-c", "--container")
        ctrs = _tpl(dep)["spec"]["containers"]
        target = [c for c in ctrs if not cname or c["name"] == cname]
        if a.has("--list"):
            for c in target:
                ctx.out.say(f"# {_ref(dep['kind'], M.name_of(dep))}, container {c['name']}")
                for e in c.get("env") or []:
                    ctx.out.say(f"{e['name']}={e.get('value', '')}" if "value" in e else f"{e['name']}=<from {next(iter(e.get('valueFrom') or {'?': 0}))}>")
            return
        src = a.get("--from")
        if src:
            kw, _, srcname = src.partition("/")
            kk = M.resolve_kind(kw)
            if kk not in ("ConfigMap", "Secret"):
                raise K8sError(f'error: unknown object type {kw}, expected configmap or secret')
            if M.get(ctx.state, kk, ns, srcname) is None:
                raise K8sError(f'Error from server (NotFound): {_api_name(kk)} "{srcname}" not found')
            for c in target:
                c["envFrom"] = [e for e in c.get("envFrom") or [] if (e.get("configMapRef") or e.get("secretRef") or {}).get("name") != srcname] + \
                    [{("configMapRef" if kk == "ConfigMap" else "secretRef"): {"name": srcname}, **({"prefix": a.get("--prefix")} if a.get("--prefix") else {})}]
        for item in rest[1:]:
            if item.endswith("-") and "=" not in item:
                for c in target:
                    c["env"] = [e for e in c.get("env") or [] if e["name"] != item[:-1]]
                continue
            k, _, v = item.partition("=")
            for c in target:
                env = [e for e in c.get("env") or [] if e["name"] != k]
                env.append({"name": k, "value": v})
                c["env"] = env
        for e in a.all("-e", "--env"):
            k, _, v = e.partition("=")
            for c in target:
                c["env"] = [x for x in c.get("env") or [] if x["name"] != k] + [{"name": k, "value": v}]
        _bump(ctx, dep)
        ctx.note("patch", dep["kind"], ns, M.name_of(dep))
        ctx.out.say(f"{_ref(dep['kind'], M.name_of(dep))} env updated")
    elif sub == "resources":
        dep = _workload(ctx, ns, rest[0], SET_KINDS)
        cname = a.get("-c", "--containers", "--container")
        ctrs = _tpl(dep)["spec"]["containers"]
        target = [c for c in ctrs if not cname or cname == "*" or c["name"] == cname]
        if not target:
            raise K8sError(f'error: unable to find container named "{cname}"')
        for field_, flag in (("limits", "--limits"), ("requests", "--requests")):
            val = a.get(flag)
            if val:
                for c in target:
                    res = c.setdefault("resources", {}).setdefault(field_, {})
                    for pair in val.split(","):
                        k, _, v = pair.partition("=")
                        M.parse_mem(v) if k == "memory" else M.parse_cpu(v)
                        res[k] = v
        _bump(ctx, dep)
        ctx.note("patch", dep["kind"], ns, M.name_of(dep))
        ctx.out.say(f"{_ref(dep['kind'], M.name_of(dep))} resource requirements updated")
    elif sub in ("serviceaccount", "sa"):
        if len(rest) < 2:
            raise K8sError("error: serviceaccount requires a resource and a name")
        dep = _workload(ctx, ns, rest[0], SET_KINDS)
        _tpl(dep)["spec"]["serviceAccountName"] = rest[1]
        _bump(ctx, dep)
        ctx.note("patch", dep["kind"], ns, M.name_of(dep))
        ctx.out.say(f"{_ref(dep['kind'], M.name_of(dep))} serviceaccount updated")
    else:
        raise K8sError(f'error: unknown subcommand "{sub}" for "kubectl set"')


# --------------------------------------------------------------------------- rollout

def _revision(rs: dict) -> int:
    return int((rs["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", 0))


def _dep_rs(ctx: Ctx, dep: dict) -> list[dict]:
    return sorted([r for r in M.listing(ctx.state, "ReplicaSet", M.ns_of(dep)) if C._is_owned(r, dep)], key=_revision)


def _rollout_deployment(ctx: Ctx, a: Args, ns: str, sub: str, dep: dict) -> None:
    name = M.name_of(dep)
    if sub == "status":
        st = dep.get("status") or {}
        spec = dep["spec"]
        desired = int(spec.get("replicas", 1))
        ctx.note("rollout-status", "Deployment", ns, name)
        updated, total, avail = st.get("updatedReplicas", 0), st.get("replicas", 0), st.get("availableReplicas", 0)
        prog = next((c for c in st.get("conditions") or [] if c["type"] == "Progressing"), {})
        if prog.get("reason") == "NewReplicaSetAvailable" and total == desired and avail == desired:
            ctx.out.say(f'deployment "{name}" successfully rolled out')
            return
        if updated < desired:
            ctx.out.say(f'Waiting for deployment "{name}" rollout to finish: {updated} out of {desired} new replicas have been updated...')
        elif total > updated:
            ctx.out.say(f'Waiting for deployment "{name}" rollout to finish: {total - updated} old replicas are pending termination...')
        else:
            ctx.out.say(f'Waiting for deployment "{name}" rollout to finish: {avail} of {desired} updated replicas are available...')
        if prog.get("reason") == "ProgressDeadlineExceeded":
            ctx.out.fail(f'error: deployment "{name}" exceeded its progress deadline')
        else:
            ctx.out.fail("error: timed out waiting for the condition")
    elif sub == "history":
        rss = _dep_rs(ctx, dep)
        rev = a.get("--revision")
        ctx.note("rollout-history", "Deployment", ns, name)
        if not rss:
            ctx.out.say(f"deployment.apps/{name}")
            ctx.out.say("No rollout history found.")
            return
        if rev:
            rs = next((r for r in rss if _revision(r) == int(rev)), None)
            if rs is None:
                raise K8sError(f'error: unable to find the specified revision')
            ctx.out.say(f"deployment.apps/{name} with revision #{rev}")
            ctx.out.say("\n".join(D._template_lines(rs["spec"]["template"])))
            return
        rows = [[str(_revision(r)), (r["metadata"].get("annotations") or {}).get("kubernetes.io/change-cause") or "<none>"] for r in rss]
        ctx.out.say(f"deployment.apps/{name}")
        ctx.out.say(D.table(["REVISION", "CHANGE-CAUSE"], rows))
    elif sub == "undo":
        rss = _dep_rs(ctx, dep)
        to = a.get("--to-revision")
        if to is None or int(to) == 0:
            if len(rss) < 2:
                raise K8sError(f"error: no rollout history found for deployment \"{name}\"" if not rss else "error: no revision to rollback to" if False else
                               f'error: no previous revision found for deployment "{name}"' if False else 'error: no rollout history found for deployment "%s"' % name)
            target = rss[-2]
        else:
            target = next((r for r in rss if _revision(r) == int(to)), None)
            if target is None:
                raise K8sError(f'error: unable to find specified revision {to} in history')
        tpl = copy.deepcopy(target["spec"]["template"])
        (tpl.get("metadata") or {}).get("labels", {}).pop("pod-template-hash", None)
        dep["spec"]["template"] = tpl
        _bump(ctx, dep)
        ctx.note("rollout-undo", "Deployment", ns, name)
        ctx.out.say(f"deployment.apps/{name} rolled back")
    elif sub == "restart":
        tpl_meta = dep["spec"]["template"].setdefault("metadata", {})
        tpl_meta.setdefault("annotations", {})["kubectl.kubernetes.io/restartedAt"] = A.iso(int(ctx.state.get("clock", 0)))
        _bump(ctx, dep)
        ctx.note("rollout-restart", "Deployment", ns, name)
        ctx.out.say(f"deployment.apps/{name} restarted")
    elif sub in ("pause", "resume"):
        dep["spec"]["paused"] = True if sub == "pause" else None
        if sub == "resume":
            dep["spec"].pop("paused", None)
        _bump(ctx, dep)
        ctx.out.say(f"deployment.apps/{name} {'paused' if sub == 'pause' else 'resumed'}")
    else:
        raise K8sError(f'error: unknown subcommand "{sub}" for "kubectl rollout"')


def _rollout_other(ctx: Ctx, a: Args, ns: str, sub: str, o: dict) -> None:
    kind, name = o["kind"], M.name_of(o)
    st = o.get("status") or {}
    if sub == "status":
        ctx.note("rollout-status", kind, ns, name)
        if kind == "DaemonSet":
            desired, updated, avail = int(st.get("desiredNumberScheduled", 0)), int(st.get("updatedNumberScheduled", 0)), int(st.get("numberAvailable", 0))
            if updated < desired:
                ctx.out.say(f'Waiting for daemon set "{name}" rollout to finish: {updated} out of {desired} new pods have been updated...')
                ctx.out.fail("error: timed out waiting for the condition")
            elif avail < desired:
                ctx.out.say(f'Waiting for daemon set "{name}" rollout to finish: {avail} of {desired} updated pods are available...')
                ctx.out.fail("error: timed out waiting for the condition")
            else:
                ctx.out.say(f'daemon set "{name}" successfully rolled out')
            return
        want = int(o["spec"].get("replicas", 1))
        ready, updated = int(st.get("readyReplicas", 0)), int(st.get("updatedReplicas", 0))
        if (o["spec"].get("updateStrategy") or {}).get("type") == "OnDelete":
            ctx.out.fail(f'error: rollout status is only available for RollingUpdate strategy type')
            return
        if ready < want:
            ctx.out.say(f"Waiting for {want - ready} pods to be ready...")
            ctx.out.fail("error: timed out waiting for the condition")
        elif updated < want:
            ctx.out.say(f"Waiting for partitioned roll out to finish: {updated} out of {want} new pods have been updated..." if int(((o["spec"].get("updateStrategy") or {}).get("rollingUpdate") or {}).get("partition", 0)) else
                        f"Waiting for {want - updated} pods to be updated...")
            ctx.out.fail("error: timed out waiting for the condition")
        else:
            ctx.out.say(f"statefulset rolling update complete {want} pods at revision {st.get('updateRevision', '')}...")
    elif sub == "history":
        ctx.out.say(f"{_ref(kind, name)}\n" + D.table(["REVISION", "CHANGE-CAUSE"], [["1", "<none>"]]))
    elif sub == "restart":
        tpl_meta = o["spec"]["template"].setdefault("metadata", {})
        tpl_meta.setdefault("annotations", {})["kubectl.kubernetes.io/restartedAt"] = A.iso(int(ctx.state.get("clock", 0)))
        _bump(ctx, o)
        ctx.note("rollout-restart", kind, ns, name)
        ctx.out.say(f"{_ref(kind, name)} restarted")
    elif sub == "undo":
        raise K8sError(f"error: rollout undo is not supported for {kind.lower()}s in this lab terminal (it keeps no ControllerRevision history): re-apply the previous manifest or `kubectl patch` the template")
    else:
        raise K8sError(f"error: {sub} is not supported for {kind.lower()}s")


def cmd_rollout(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    if not a.pos:
        raise K8sError("error: Required subcommand missing; use status, history, undo, restart, pause or resume")
    sub, rest = a.pos[0], _join_target(a.pos[1:])
    if not rest:
        raise K8sError("error: required resource not specified")
    if "/" not in rest[0] and M.resolve_kind(rest[0]) in WORKLOADS and len(rest) == 1:
        kind = M.resolve_kind(rest[0])
        items = _select(ctx, kind, ns, None, a, False)
        if not items:
            raise K8sError(f"error: no {M.KINDS[kind][0]} found in {ns} namespace" if False else "error: no objects passed to rollout")
        targets = items
    else:
        targets = [_workload(ctx, ns, rest[0], WORKLOADS)]
    for o in targets:
        _forbid(ctx, a, "patch" if sub in ("restart", "undo", "pause", "resume") else "get", M.KINDS[o["kind"]][0], ns)
        if o["kind"] == "Deployment":
            _rollout_deployment(ctx, a, ns, sub, o)
        elif o["kind"] in ("DaemonSet", "StatefulSet"):
            _rollout_other(ctx, a, ns, sub, o)
        else:
            raise K8sError("error: rollout is not supported for replicasets")


# --------------------------------------------------------------------------- expose / run / auth / wait / exec

def cmd_expose(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    if not a.pos:
        raise K8sError("error: you must provide one or more resources by argument or filename")
    pos0 = _join_target(a.pos)
    kind_word, _, name = pos0[0].partition("/")
    if not name:
        kind_word, name = "deployment", pos0[0]
    kind = M.resolve_kind(kind_word)
    src = M.get(ctx.state, kind, ns, name) if kind else None
    if src is None:
        raise K8sError(f'Error from server (NotFound): {_api_name(kind) if kind else kind_word} "{name}" not found')
    port = a.get("--port")
    if not port:
        raise K8sError("error: --port is required")
    sel = (src["spec"].get("selector") or {}).get("matchLabels") or src["spec"].get("selector") or M.labels_of(src)
    sname = a.get("--name", default=name)
    doc = {"apiVersion": "v1", "kind": "Service", "metadata": {"name": sname, "namespace": ns, "labels": dict(M.labels_of(src))},
           "spec": {"selector": dict(sel), "type": a.get("--type", default="ClusterIP"),
                    "ports": [{"port": int(port), "targetPort": int(a.get("--target-port", default=port)) if str(a.get("--target-port", default=port)).isdigit() else a.get("--target-port"),
                               "protocol": a.get("--protocol", default="TCP")}]}}
    _create_one(ctx, doc, ns, a.get("--dry-run") in ("client", "server", "true"), a)
    if ctx.out.lines and ctx.out.lines[-1].endswith(" created"):
        ctx.out.lines[-1] = f"service/{sname} exposed"


def cmd_run(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    if a.has("-i", "-t", "-it", "-ti", "--stdin", "--tty") or a.has("--rm"):
        raise K8sError("error: interactive pods (-it / --rm) are not available in this lab terminal. Create the pod with "
                       "`kubectl run NAME --image=IMAGE -- <command>` and use `kubectl exec` on a running pod.")
    if not a.pos:
        raise K8sError("error: NAME is required for run")
    name, image = a.pos[0], a.get("--image")
    if not image:
        raise K8sError("error: required flag(s) \"image\" not set")
    labels = {"run": name}
    for l in (a.get("--labels") or "").split(","):
        if "=" in l:
            k, v = l.split("=", 1)
            labels[k] = v
    c: dict = {"name": name, "image": image}
    if a.after:
        c["command" if a.has("--command") else "args"] = list(a.after)
    if a.get("--port"):
        c["ports"] = [{"containerPort": int(a.get("--port"))}]
    envs = [{"name": e.partition("=")[0], "value": e.partition("=")[2]} for e in a.all("--env", "-e")]
    if envs:
        c["env"] = envs
    if a.get("--image-pull-policy"):
        c["imagePullPolicy"] = a.get("--image-pull-policy")
    res: dict = {}
    for flag, key in (("--requests", "requests"), ("--limits", "limits")):
        if a.get(flag):
            res[key] = dict(p.split("=", 1) for p in a.get(flag).split(",") if "=" in p)
    if res:
        c["resources"] = res
    spec: dict = {"containers": [c]}
    restart = a.get("--restart", default="Always")
    if restart not in ("Always", "OnFailure", "Never"):
        raise K8sError(f'error: invalid restart policy: {restart}')
    if restart != "Always":
        spec["restartPolicy"] = restart
    doc = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": ns, "labels": labels}, "spec": spec}
    _create_one(ctx, doc, ns, a.get("--dry-run") in ("client", "server", "true"), a)
    if ctx.out.lines and ctx.out.lines[-1] == f"pod/{name} created":
        ctx.out.lines[-1] = f"pod/{name} created"


def cmd_auth(ctx: Ctx, a: Args) -> None:
    sub = a.pos[0] if a.pos else ""
    if sub == "whoami":
        return KX.auth_whoami(ctx, a)
    if sub != "can-i":
        raise K8sError('error: unknown command "%s" for "kubectl auth"' % sub)
    ns = _ns(ctx, a)
    if a.has("--list"):
        ctx.note("auth-can-i", "", ns, a.get("--as", default="kubernetes-admin"))
        return KX.auth_list(ctx, a, ns)
    if len(a.pos) < 3:
        raise K8sError("error: you must specify two or three arguments: verb, resource, and optional resourceName")
    verb, res = a.pos[1], a.pos[2]
    base = res.split("/")[0]
    kind = M.resolve_kind(base)
    resource = (M.KINDS[kind][0] + ("/" + res.split("/", 1)[1] if "/" in res else "")) if kind else res
    user = a.get("--as", default="kubernetes-admin")
    ok = N.can_i(ctx.state, user, verb, resource, "" if a.has("-A", "--all-namespaces") else ns)
    ctx.note("auth-can-i", "", ns, user)
    ctx.out.say("yes" if ok else "no")
    if not ok:
        ctx.out.rc = 1


def cmd_wait(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    cond = a.get("--for")
    if not cond:
        raise K8sError("error: required flag(s) \"for\" not set")
    for kind, name in _parse_targets(ctx, a, a.pos):
        items = _select(ctx, kind, ns, name, a, False)
        if cond == "delete":
            if items:
                ctx.out.fail(f"error: timed out waiting for the condition on {M.KINDS[kind][0]}/{name}")
            else:
                ctx.out.say(f"{_ref(kind, name or '')} condition met")
            continue
        if not items:
            ctx.out.fail(f'Error from server (NotFound): {_api_name(kind)} "{name}" not found')
            continue
        if cond.startswith("jsonpath="):
            m = re.fullmatch(r"jsonpath=(\{.*?\})(?:=(.*))?", cond)
            if not m:
                ctx.out.fail(f'error: jsonpath should be of the form --for=jsonpath=\'{{.status.phase}}\'=Running')
                continue
            for o in items:
                got = KX.jsonpath(m.group(1), M.public(o))
                if (m.group(2) is None and got) or (m.group(2) is not None and got == m.group(2)):
                    ctx.out.say(f"{_ref(kind, M.name_of(o))} condition met")
                else:
                    ctx.out.fail(f"error: timed out waiting for the condition on {M.KINDS[kind][0]}/{M.name_of(o)}")
            continue
        want = cond.split("=", 1)[1] if cond.startswith("condition=") else cond
        want_status = "True"
        if "=" in want:
            want, want_status = want.split("=", 1)
        for o in items:
            conds = (o.get("status") or {}).get("conditions") or []
            hit = any(c.get("type", "").lower() == want.lower() and str(c.get("status")) == want_status for c in conds)
            if hit:
                ctx.out.say(f"{_ref(kind, M.name_of(o))} condition met")
            else:
                ctx.out.fail(f"error: timed out waiting for the condition on {M.KINDS[kind][0]}/{M.name_of(o)}")


def exec_in_pod(ctx: Ctx, pod: dict, cname: str, argv: list[str]) -> tuple[str, int]:
    from . import k8s_kwok
    if k8s_kwok.on_fake_node(ctx.state, pod):
        return k8s_kwok.NO_CONTAINER, 1
    st = ctx.state
    debug = KD.ephemeral(pod, cname)
    if debug is not None and not C.is_terminating(pod):  # ephemeral containers have no entry in containerStatuses
        return KD.debug_exec(ctx, pod, debug, argv)
    cs = next((c for c in (pod.get("status") or {}).get("containerStatuses") or [] if c["name"] == cname), None)
    if cs is None or "running" not in (cs.get("state") or {}) or C.is_terminating(pod):
        if cs is not None and (cs.get("state") or {}).get("waiting", {}).get("reason") in ("ContainerCreating", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError"):
            return f'error: unable to upgrade connection: container not found ("{cname}")', 1
        return f'error: unable to upgrade connection: container not found ("{cname}")', 1
    c = next(x for x in pod["spec"]["containers"] if x["name"] == cname)
    _, _, defn = M.lookup_image(st, c["image"])
    defn = defn or {}
    prog = argv[0]
    from . import k8s_gpu
    if prog == "ray" and M.labels_of(pod).get("ray.io/cluster") and C._binary_exists(defn, prog):
        from . import k8s_ray
        return k8s_ray.exec_ray(st, pod, argv[1:])
    if prog in k8s_gpu.TOOLS:
        text, rc = k8s_gpu.exec_tool(st, pod, c, argv)
        if rc and "command terminated with exit code" not in text:
            text += f"\ncommand terminated with exit code {rc}"
        return text, rc
    # What was installed into this container lives in its writable layer: a new pod, or a restart, starts without it.
    layer = pod["metadata"].setdefault("_layers", {}).setdefault(f"{cname}:{cs.get('restartCount', 0)}", {"lists": False, "bins": []})
    if layer["bins"]:
        defn = {**defn, "binaries": [*(defn.get("binaries") or []), *layer["bins"]]}
    have = C._binary_exists(defn, prog) or (prog in ("apt", "dpkg") and C._binary_exists(defn, "apt-get"))
    if have and prog in container_pkgs.PROGRAMS:
        security = {**(pod["spec"].get("securityContext") or {}), **(c.get("securityContext") or {})}
        root = not security.get("runAsUser") and not security.get("runAsNonRoot")
        rc, text, new, gone = container_pkgs.run(layer, prog, argv[1:], root=root, readonly=bool(security.get("readOnlyRootFilesystem")))
        layer["bins"] = [b for b in [*layer["bins"], *new] if b not in gone]
        return (f"{text}\ncommand terminated with exit code {rc}" if rc else text), rc
    if not have:
        return (f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": executable file not found in $PATH: unknown\n'
                "command terminated with exit code 126"), 126
    src_ip = pod["metadata"].get("_ip", "")
    args = argv[1:]
    extra = KX.exec_extra(ctx, pod, c, prog, args)
    if extra is not None:
        return extra
    if prog in ("curl", "wget"):
        url, headers, silent, show_err, head_only, write_out, fail = "", {}, False, False, False, "", False
        insecure = verbose = False
        data, method = "", ""
        i = 0
        while i < len(args):
            t = args[i]
            if t in ("-H", "--header") and i + 1 < len(args):
                k, _, v = args[i + 1].partition(":")
                headers[k.strip()] = v.strip()
                i += 2
                continue
            if t in ("-d", "--data", "--data-raw", "--json") and prog == "curl" and i + 1 < len(args):
                data, method = args[i + 1], method or "POST"
                i += 2
                continue
            if t in ("-X", "--request") and i + 1 < len(args):
                method = args[i + 1].upper()
                i += 2
                continue
            if t in ("-o", "-O", "--max-time", "-m", "--connect-timeout", "-w", "--write-out", "-T", "-t", "--resolve"):
                if t in ("-w", "--write-out") and i + 1 < len(args):
                    write_out = args[i + 1]
                i += 2
                continue
            if t.startswith("-") and prog == "curl":
                if "s" in t[1:] and not t.startswith("--"):
                    silent = True
                if "S" in t[1:] and not t.startswith("--"):
                    show_err = True
                if "I" in t[1:] and not t.startswith("--"):
                    head_only = True
                if "f" in t[1:] and not t.startswith("--"):
                    fail = True
                if "k" in t[1:] and not t.startswith("--"):
                    insecure = True
                if "v" in t[1:] and not t.startswith("--"):
                    verbose = True
                if t == "--insecure":
                    insecure = True
                if t == "--verbose":
                    verbose = True
                if t == "--silent":
                    silent = True
                if t == "--head":
                    head_only = True
                if t == "--fail":
                    fail = True
            elif t.startswith("-") and prog == "wget":
                if "q" in t:
                    silent = True
                if t == "--spider":
                    head_only = True
            elif not t.startswith("-"):
                url = t
            i += 1
        if t == "-" and False:
            pass
        if not url:
            return (f"curl: try 'curl --help' or 'curl --manual' for more information" if prog == "curl" else "wget: missing URL"), (2 if prog == "curl" else 1)
        st["_request"] = {"query": url.partition("?")[2], "body": data, "method": method or "GET", "log": True,
                          "content_type": headers.get("Content-Type", ""), "headers": headers}
        try:
            res = N.http_request(st, pod, url, headers, insecure)
        finally:
            st.pop("_request", None)
        ctx.note("exec-http", "Pod", M.ns_of(pod), M.name_of(pod))
        tls = res.get("tls")
        vlines = ""
        if tls and verbose:
            vlines = (f"* Server certificate:\n*  subject: {tls['subject']}\n*  start date: {tls['start']}\n*  expire date: {tls['expire']}\n*  issuer: {tls['issuer']}\n"
                      + (f"* SSL certificate verify result: {tls['error'].split(': ', 1)[-1]}\n" if tls.get("error") else "* SSL certificate verify ok.\n"))
        if not res["ok"]:
            if prog == "curl":
                msg = (vlines + f"curl: ({res['errno']}) {res['error']}" + ("\nMore details here: https://curl.se/docs/sslcerts.html" if res["errno"] == 60 else ""))
                out = msg if (not silent or show_err) else ""
                return (out + ("\n" if out else "") + f"command terminated with exit code {res['errno']}"), res["errno"]
            text = {7: "wget: can't connect to remote host: Connection refused", 28: "wget: download timed out", 6: f"wget: bad address '{urlparse_host(url)}'"}.get(res["errno"], "wget: error")
            return text + "\ncommand terminated with exit code 1", 1
        code = res["status"]
        if prog == "curl":
            if fail and code >= 400:
                return f"curl: (22) The requested URL returned error: {code}\ncommand terminated with exit code 22", 22
            if write_out:
                body = "" if silent or True else res["body"]
                return vlines + write_out.replace("%{http_code}", str(code)), 0
            if head_only:
                return vlines + f"HTTP/1.1 {code} {_reason(code)}\nContent-Type: text/plain; charset=utf-8\nContent-Length: {len(res['body'])}", 0
            return (vlines + res["body"]), 0
        if code >= 400:
            return f"wget: server returned error: HTTP/1.1 {code} {_reason(code)}\ncommand terminated with exit code 1", 1
        return ("" if head_only else res["body"]), 0
    if prog == "nslookup":
        if not args:
            return "nslookup: missing host name", 1
        ok, why = N.dns_ok(st, pod)
        if not ok:
            return ";; connection timed out; no servers could be reached\ncommand terminated with exit code 1", 1
        name = args[0]
        hit = N.dns_lookup(st, name, M.ns_of(pod))
        if hit is None:
            return (f"Server:\t\t10.96.0.10\nAddress:\t10.96.0.10#53\n\n** server can't find {name}: NXDOMAIN\n\ncommand terminated with exit code 1"), 1
        fq, ips = hit
        body = "\n".join(f"Address: {ip}" for ip in ips)
        return (f"Server:\t\t10.96.0.10\nAddress:\t10.96.0.10#53\n\nName:\t{fq}\n{body}"), 0
    if prog in ("env", "printenv"):
        env: dict[str, str] = {}
        C._env_value(st, M.ns_of(pod), c, env)
        env = {"HOSTNAME": M.name_of(pod), "KUBERNETES_SERVICE_HOST": "10.96.0.1", **env}
        if args:
            return env.get(args[0], ""), (0 if args[0] in env else 1)
        return "\n".join(f"{k}={v}" for k, v in env.items()), 0
    if prog == "cat":
        files = KD.container_files(st, pod, c)
        outs = []
        for path in args:
            if path in files and not path.endswith("/"):
                outs.append(files[path].rstrip("\n"))
            else:
                return f"cat: can't open '{path}': No such file or directory\ncommand terminated with exit code 1", 1
        return "\n".join(outs), 0
    if prog == "ls":
        files = KD.container_files(st, pod, c)
        d = (args[-1] if args and not args[-1].startswith("-") else "/").rstrip("/") or "/"
        names = sorted({p[len(d) + 1:].split("/")[0] for p in files if p.startswith(d + "/") and p[len(d) + 1:]})
        if not names:
            return f"ls: {d}: No such file or directory\ncommand terminated with exit code 1", 1
        return "\n".join(names), 0
    if prog in ("sh", "bash", "ash"):
        if "-c" in args and args.index("-c") + 1 < len(args):
            return _exec_script(ctx, pod, cname, args[args.index("-c") + 1])
        return ("an interactive shell is not available in this lab terminal: run one command per `kubectl exec POD -- COMMAND`, "
                "or a script with `kubectl exec POD -- sh -c '...'` (curl, wget, nslookup, dig, ping, nc, env, cat, ls)\ncommand terminated with exit code 1"), 1
    return f"{prog}: not available in this lab terminal (supported: curl, wget, nslookup, env, printenv, cat, ls)\ncommand terminated with exit code 1", 1


def _exec_script(ctx: Ctx, pod: dict, cname: str, script: str) -> tuple[str, int]:
    """`sh -c '...'` inside a container: &&, ||, ;, pipes into grep/head/tail/wc, echo, exit and $VAR from the container environment."""
    c = next(x for x in pod["spec"]["containers"] if x["name"] == cname)
    env: dict[str, str] = {}
    C._env_value(ctx.state, M.ns_of(pod), c, env)
    env = {"HOSTNAME": M.name_of(pod), "HOME": "/root", **env}

    def expand(text: str) -> str:
        return re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), ""), text)

    outs: list[str] = []
    rc = 0
    for seg, sep in split_top(script, ("&&", "||", ";", "\n")):
        if (sep == "&&" and rc != 0) or (sep == "||" and rc == 0):
            continue
        parts = [p_ for p_, _ in split_top(seg, ("|",))]
        try:
            toks = shlex.split(expand(re.sub(r"\s*\d?>\s*/dev/null(\s+2>&1)?", "", parts[0])))
        except ValueError:
            return "sh: syntax error: unterminated quoted string\ncommand terminated with exit code 2", 2
        if not toks:
            continue
        if toks[0] == "echo":
            text, rc = " ".join(toks[1:]), 0
        elif toks[0] == "exit":
            return "\n".join(outs), int(toks[1]) if len(toks) > 1 and toks[1].isdigit() else rc
        elif toks[0] in ("export", "set", "cd", "true", ":"):
            text, rc = "", 0
        elif toks[0] == "false":
            text, rc = "", 1
        else:
            text, rc = exec_in_pod(ctx, pod, cname, toks)
            text = "\n".join(l for l in text.split("\n") if not l.startswith("command terminated with exit code"))
        for fp in parts[1:]:
            text, frc, ferr = _apply_filter(fp, text)
            if ferr:
                return ferr, frc
            rc = frc
        if text:
            outs.append(text)
    return "\n".join(outs) + (f"\ncommand terminated with exit code {rc}" if rc else ""), rc


def urlparse_host(url: str) -> str:
    from urllib.parse import urlparse
    return urlparse(url if "://" in url else "http://" + url).hostname or url


def _reason(code: int) -> str:
    return {200: "OK", 301: "Moved Permanently", 302: "Found", 308: "Permanent Redirect", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
            500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable", 504: "Gateway Timeout"}.get(code, "")


def cmd_exec(ctx: Ctx, a: Args) -> None:
    ns = _ns(ctx, a)
    if not a.pos:
        raise K8sError("error: expected 'exec (POD | TYPE/NAME) COMMAND [ARG1] [ARG2] ... [ARGN]'.\nPOD or TYPE/NAME is a required argument for the exec command")
    spec = a.pos[0]
    cmd = a.after or a.pos[1:]
    if not cmd:
        raise K8sError("error: you must specify at least one command for the container")
    pods = _pods_for_workload(ctx, ns, spec if "/" in spec else f"pod/{spec}")
    if not pods:
        raise K8sError(f"error: no pods found for {spec}")
    pod = next((p for p in pods if C.pod_ready(p)), pods[0])
    ctrs = pod["spec"]["containers"]
    cname = a.get("-c", "--container") or ctrs[0]["name"]
    if cname not in {c["name"] for c in ctrs} and KD.ephemeral(pod, cname) is None:
        raise K8sError(f'Error from server (BadRequest): container {cname} is not valid for pod {M.name_of(pod)}')
    if len(ctrs) > 1 and not a.get("-c", "--container"):
        ctx.out.say(f'Defaulted container "{cname}" out of: {", ".join(c["name"] for c in ctrs)}')
    _forbid(ctx, a, "create", "pods/exec", ns)
    text, rc = exec_in_pod(ctx, pod, cname, cmd)
    ctx.note("exec", "Pod", ns, M.name_of(pod))
    if text:
        ctx.out.say(text)
    ctx.out.rc = rc


# --------------------------------------------------------------------------- config / misc

def _current_context(state: dict) -> str:
    return state.get("kube_context") or "kubernetes-admin@lab"


def cmd_config(ctx: Ctx, a: Args) -> None:
    sub = a.pos[0] if a.pos else ""
    st = ctx.state
    cur_ns = (st.get("context") or {}).get("namespace", "default")
    current = _current_context(st)
    # A graded lab has one cluster; the learner's own environment lists every cluster it holds.
    contexts = st.get("kube_contexts") or [{"name": current, "cluster": "lab", "namespace": cur_ns, "server": "https://10.0.0.10:6443"}]
    names = [c["name"] for c in contexts]
    if sub == "current-context":
        ctx.out.say(current)
    elif sub == "get-contexts":
        if a.get("-o", "--output") == "name":
            ctx.out.say("\n".join(names))
        else:
            rows = [["*" if c["name"] == current else "", c["name"], c["cluster"], "kubernetes-admin",
                     c["namespace"] if c["namespace"] != "default" else ""] for c in contexts]
            ctx.out.say(D.table(["CURRENT", "NAME", "CLUSTER", "AUTHINFO", "NAMESPACE"], rows))
    elif sub == "get-clusters":
        ctx.out.say("\n".join(["NAME"] + [c["cluster"] for c in contexts]))
    elif sub == "set-context":
        ns = a.get("--namespace", "-n")
        target = a.pos[1] if len(a.pos) > 1 else ""
        if a.has("--current") or target in ("", "--current", current):
            if ns is None:
                raise K8sError("error: --namespace is required with --current in this lab terminal")
            st.setdefault("context", {})["namespace"] = ns
            ctx.out.say(f'Context "{current}" modified.')
        else:
            raise K8sError(f"error: only the current context {current} can be modified here (use --current)")
    elif sub == "view":
        clusters = "".join(f"- cluster:\n    certificate-authority-data: DATA+OMITTED\n    server: {c.get('server', 'https://10.0.0.10:6443')}\n  name: {c['cluster']}\n" for c in contexts)
        entries = "".join(f"- context:\n    cluster: {c['cluster']}\n    namespace: {c['namespace']}\n    user: kubernetes-admin\n  name: {c['name']}\n" for c in contexts)
        ctx.out.say(f"apiVersion: v1\nclusters:\n{clusters}contexts:\n{entries}current-context: {current}\nkind: Config\npreferences: {{}}\n"
                    "users:\n- name: kubernetes-admin\n  user:\n    client-certificate-data: DATA+OMITTED\n    client-key-data: DATA+OMITTED")
    elif sub == "use-context":
        name = a.pos[1] if len(a.pos) > 1 else ""
        if name not in names:
            raise K8sError(f'error: no context exists with the name: "{name}"')
        if name != current:
            st["_switch_context"] = name
        ctx.out.say(f'Switched to context "{name}".')
    else:
        raise K8sError(f'error: unsupported "kubectl config {sub}" in this lab terminal (current-context, get-contexts, use-context, view and set-context --current --namespace are available)')


def cmd_port_forward(ctx: Ctx, a: Args) -> None:
    """Records the forward; the Lab Browser's http://localhost:<port> goes through it. Nothing opens on the computer."""
    if len(a.pos) < 2:
        raise K8sError("error: TYPE/NAME and list of ports are required for port-forward")
    target, spec = a.pos[0], a.pos[1]
    kind_word, _, name = target.rpartition("/")
    kind = M.resolve_kind(kind_word or "pod")
    if kind not in ("Pod", "Service", "Deployment"):
        raise K8sError(f"error: cannot port-forward to {target}: use a pod, service or deployment")
    local, sep, remote = spec.partition(":")
    remote = remote if sep else local
    local = local or remote
    if not (local.isdigit() and remote.isdigit() and 0 < int(local) < 65536 and 0 < int(remote) < 65536):
        raise K8sError(f"error: invalid port specification {spec}")
    ns = _ns(ctx, a)
    if M.get(ctx.state, kind, ns, name) is None:
        raise K8sError(f'Error from server (NotFound): {M.KINDS[kind][0]} "{name}" not found')
    forwards = ctx.state.setdefault("port_forwards", {})
    forwards[local] = {"kind": kind, "namespace": ns, "name": name, "port": int(remote)}
    ctx.out.say(f"Forwarding from 127.0.0.1:{local} -> {remote}\n"
                f"(Modelled: the forward stays registered without blocking the terminal. Open http://localhost:{local} in the Lab Browser; no port is opened on your computer.)")


def cmd_api_resources(ctx: Ctx, a: Args) -> None:
    rows = []
    want_ns = a.get("--namespaced")
    grp = a.get("--api-group")
    for kind, (plural, api, nsd, short) in M.KINDS.items():
        if want_ns in ("true", "false") and str(nsd).lower() != want_ns:
            continue
        if grp is not None and (api.split("/")[0] if "/" in api else "") != grp:
            continue
        rows.append([plural, ",".join(short), api, str(nsd).lower(), kind])
    if grp is None and want_ns != "false":
        rows.insert(0, ["events", "ev", "v1", "true", "Event"])
    fmt = a.get("-o", "--output")
    if fmt == "name":
        ctx.out.say("\n".join(r[0] + ("" if r[2] == "v1" else "." + r[2].split("/")[0]) for r in rows))
        return
    txt = D.table(["NAME", "SHORTNAMES", "APIVERSION", "NAMESPACED", "KIND"], rows)
    if a.has("--no-headers"):
        txt = "\n".join(txt.split("\n")[1:])
    ctx.out.say(txt)


# --------------------------------------------------------------------------- node shell (ssh)

def run_ssh(ctx: Ctx, tokens: list[str]) -> None:
    st = ctx.state
    if len(tokens) < 2:
        ctx.out.fail("usage: ssh <node> <command>", 255)
        return
    target = tokens[1].split("@")[-1]
    node = M.get(st, "Node", "", target)
    if node is None:
        from . import k8s_kubeadm
        node = k8s_kubeadm.machine_node(st, target)
    if node is None:
        ctx.out.fail(f"ssh: Could not resolve hostname {target}: Name or service not known", 255)
        return
    cmd = tokens[2:]
    if cmd and cmd[0] == "sudo":
        cmd = cmd[1:]
    if not cmd:
        ctx.out.fail("ssh: interactive login is not available in this lab terminal; pass a command, e.g. ssh " + target + " systemctl status kubelet", 1)
        return
    host = node.setdefault("_host", {"units": {"kubelet": {"active": True}, "containerd": {"active": True}}})
    if host.get("kwok"):
        ctx.out.fail(f"ssh: Could not resolve hostname {target}: Name or service not known (a KWOK fake node has no machine)", 255)
        return
    units = host.setdefault("units", {})
    prog = cmd[0]
    ctx.note("ssh", "Node", "", target)
    if host.get("hung") or host.get("powered_off"):  # nothing answers: only the hypervisor can bring the machine back
        ctx.out.fail(f"ssh: connect to host {target} port 22: Connection timed out", 255)
        return
    from . import hw_follow, k8s_gpu
    on_gpu = hw_follow.node_command(ctx.state, target, cmd) or k8s_gpu.host_command(ctx.state, node, cmd)
    if on_gpu is not None:
        text, rc = on_gpu
        ctx.out.say(text)
        ctx.out.rc = rc
        return
    from . import k8s_kubeadm
    upgraded = k8s_kubeadm.node_command(ctx, node, cmd)
    if upgraded is not None:
        text, rc = upgraded
        if text:
            ctx.out.say(text)
        ctx.out.rc = rc
        return
    if KX.node_shell(ctx, node, target, cmd):
        return
    if prog == "systemctl":
        verb = cmd[1] if len(cmd) > 1 else ""
        unit = (cmd[2] if len(cmd) > 2 else "").replace(".service", "")
        if verb in ("status", "is-active"):
            if unit not in ("kubelet", "containerd"):
                ctx.out.fail(f"Unit {unit}.service could not be found.", 4)
                return
            u = units.get(unit, {"active": True})
            if verb == "is-active":
                ctx.out.say("active" if u.get("active", True) else "inactive")
                ctx.out.rc = 0 if u.get("active", True) else 3
                return
            if u.get("active", True):
                ctx.out.say(f"● {unit}.service - {'kubelet: The Kubernetes Node Agent' if unit == 'kubelet' else 'containerd container runtime'}\n"
                            f"     Loaded: loaded (/lib/systemd/system/{unit}.service; enabled; vendor preset: enabled)\n     Active: active (running)")
            else:
                ctx.out.say(f"× {unit}.service - {'kubelet: The Kubernetes Node Agent' if unit == 'kubelet' else 'containerd container runtime'}\n"
                            f"     Loaded: loaded (/lib/systemd/system/{unit}.service; enabled; vendor preset: enabled)\n"
                            f"     Active: {u.get('state', 'failed (Result: exit-code)')}\n    Process: {u.get('process', '')}")
                ctx.out.rc = 3
        elif verb in ("start", "restart", "stop", "enable"):
            if unit not in ("kubelet", "containerd"):
                ctx.out.fail(f"Failed to {verb} {unit}.service: Unit {unit}.service not found.", 5)
                return
            if verb == "stop":
                units.setdefault(unit, {})["active"] = False
                units[unit]["state"] = "inactive (dead)"
                return
            if verb == "enable":
                return
            block = (host.get("blockers") or {}).get(unit)
            if block:
                dep = block.get("needs")
                if dep and not units.get(dep, {}).get("active", True):
                    ctx.out.fail(f"Job for {unit}.service failed because the control process exited with error code.\n"
                                 f"See \"systemctl status {unit}.service\" and \"journalctl -xeu {unit}.service\" for details.", 1)
                    units[unit]["active"] = False
                    return
            units.setdefault(unit, {})["active"] = True
            units[unit]["state"] = "active (running)"
        else:
            ctx.out.fail(f"Unknown command verb {verb}.", 1)
        return
    if prog == "journalctl":
        unit = ""
        for i, t in enumerate(cmd):
            if t in ("-u", "--unit") and i + 1 < len(cmd):
                unit = cmd[i + 1].replace(".service", "")
        if unit not in ("kubelet", "containerd"):
            ctx.out.say("-- No entries --")
            return
        u = units.get(unit, {"active": True})
        lines = list((host.get("journal") or {}).get(unit, {}).get("active" if u.get("active", True) else "inactive", []))
        if not u.get("active", True) and not lines:
            lines = [f"{unit}.service: Main process exited, code=exited, status=1/FAILURE"]
        if not lines:
            lines = [f"{unit}.service started"]
        ctx.out.say("\n".join(lines))
        return
    if prog in ("df", "uptime", "hostname", "uname"):
        ctx.out.say({"hostname": target, "uptime": k8s_hostboot.uptime_line(node),
                     "uname": "Linux", "df": "Filesystem      Size  Used Avail Use% Mounted on\n/dev/sda1        99G   31G   68G  32% /"}[prog])
        return
    ctx.out.fail(f"bash: {prog}: command not available over this lab ssh session (systemctl, journalctl, df, uptime, hostname are available)", 127)


# --------------------------------------------------------------------------- dispatcher

GLOBAL_VALUE_FLAGS = {"-n", "--namespace", "--context", "--kubeconfig", "--as", "--as-group", "--request-timeout", "-s", "--server", "-v", "--v", "--cluster", "--user"}


def _hoist_globals(tokens: list[str]) -> list[str]:
    """`kubectl -n shop get pods` is legal: move the global flags that precede the subcommand behind it."""
    head, i = [], 1
    while i < len(tokens) and tokens[i].startswith("-") and tokens[i] not in ("--help", "-h"):
        t = tokens[i]
        head.append(t)
        if t in GLOBAL_VALUE_FLAGS and i + 1 < len(tokens):
            head.append(tokens[i + 1])
            i += 1
        i += 1
    if not head or i >= len(tokens):
        return tokens
    return [tokens[0], tokens[i]] + head + tokens[i + 1:]


def run_kubectl(ctx: Ctx, tokens: list[str]) -> None:
    if len(tokens) < 2:
        ctx.out.say("kubectl controls the Kubernetes cluster manager.\n\n Basic Commands: get, describe, logs, exec, apply, create, delete, patch, "
                    "kustomize, scale, set, rollout, label, annotate, taint, cordon, uncordon, drain, expose, autoscale, run, wait, top, diff, explain, auth can-i, config")
        return
    tokens = _hoist_globals(tokens)
    cmd, rest = tokens[1], tokens[2:]
    if cmd in NOT_AVAILABLE and not (cmd == "port-forward" and ctx.state.get("workspace")):
        ctx.out.fail("error: " + NOT_AVAILABLE[cmd])
        return
    if cmd == "version":
        version = ctx.state.get("cluster_version") or M.SERVER_VERSION
        if "--short" in rest:
            ctx.out.fail("error: unknown flag: --short\nSee 'kubectl version --help' for usage.")
            return
        if "--client" in rest or "--client=true" in rest:
            ctx.out.say(f"Client Version: {version}\nKustomize Version: v5.0.4-0.20230601165947-6ce0bf390ce3")
        else:
            ctx.out.say(f"Client Version: {version}\nKustomize Version: v5.0.4-0.20230601165947-6ce0bf390ce3\nServer Version: {version}")
        return
    if cmd == "cluster-info":
        ctx.out.say("Kubernetes control plane is running at https://10.0.0.10:6443\nCoreDNS is running at https://10.0.0.10:6443/api/v1/namespaces/kube-system/services/kube-dns:dns/proxy\n\n"
                    "To further debug and diagnose cluster problems, use 'kubectl cluster-info dump'.")
        return
    if cmd == "api-versions":
        ctx.out.say("\n".join(sorted({v[1] for v in M.KINDS.values()} | {"apiextensions.k8s.io/v1", "admissionregistration.k8s.io/v1", "metrics.k8s.io/v1beta1"})))
        return
    if cmd == "logs":
        rest = ["--previous" if t == "-p" else "--follow" if t == "-f" else t for t in rest]
    a = Args(rest)
    if a.error:
        ctx.out.fail(a.error)
        return
    ctxname = a.get("--context")
    if ctxname and ctxname != _current_context(ctx.state):
        ctx.out.fail(f'error: context "{ctxname}" does not exist')
        return
    table_ = {"get": cmd_get, "describe": cmd_describe, "logs": cmd_logs, "apply": cmd_apply, "create": cmd_create, "delete": cmd_delete,
              "patch": cmd_patch, "scale": cmd_scale, "set": cmd_set, "rollout": cmd_rollout, "expose": cmd_expose, "run": cmd_run,
              "auth": cmd_auth, "wait": cmd_wait, "exec": cmd_exec, "config": cmd_config, "taint": cmd_taint, "drain": cmd_drain,
              "api-resources": cmd_api_resources, "events": cmd_events, "top": KX.cmd_top, "explain": KX.cmd_explain,
              "autoscale": lambda c, aa: KX.cmd_autoscale(c, aa, _create_one, _join_target),
              "diff": lambda c, aa: KX.cmd_diff(c, aa, _read_manifest),
              "kustomize": cmd_kustomize}
    if ctx.state.get("workspace"):
        table_["port-forward"] = cmd_port_forward
    try:
        if cmd in table_:
            table_[cmd](ctx, a)
        elif cmd == "replace":
            cmd_apply(ctx, a, "replace")
        elif cmd == "label":
            cmd_label(ctx, a, "labels")
        elif cmd == "annotate":
            cmd_label(ctx, a, "annotations")
        elif cmd == "cordon":
            cmd_cordon(ctx, a, True)
        elif cmd == "uncordon":
            cmd_cordon(ctx, a, False)
        elif cmd == "debug":
            KD.cmd_debug(ctx, a)
        elif cmd == "cp":
            KD.cmd_cp(ctx, a)
        else:
            near = [c for c in ("get", "describe", "logs", "apply", "create", "delete", "patch", "scale", "set", "rollout", "expose", "run", "exec", "config", "top", "taint", "drain", "label", "annotate", "wait", "auth", "events", "autoscale", "diff", "explain", "cordon", "uncordon", "replace", "kustomize")
                    if c.startswith(cmd[:2]) or cmd.startswith(c[:3])]
            ctx.out.fail(f'error: unknown command "{cmd}" for "kubectl"' + (("\n\nDid you mean this?\n\t" + "\n\t".join(near[:3])) if near else ""))
    except K8sError as exc:
        ctx.out.fail(str(exc), exc.code)


FILTERS = ("grep", "head", "tail", "wc", "sort", "cat", "uniq", "base64", "awk", "cut", "tr")


def _apply_filter(seg: str, text: str) -> tuple[str, int, str]:
    try:
        toks = shlex.split(seg)
    except ValueError:
        return "", 2, "bash: syntax error: unterminated quote"
    prog, args = toks[0], toks[1:]
    lines = text.split("\n") if text else []
    if prog == "grep":
        ic = inv = cnt = False
        after = before = 0
        pats: list[str] = []
        i = 0
        while i < len(args):
            t = args[i]
            m = re.fullmatch(r"-([ABC])(\d*)", t)
            if m:
                n = int(m.group(2)) if m.group(2) else (int(args[i + 1]) if i + 1 < len(args) and args[i + 1].isdigit() else 0)
                if not m.group(2):
                    i += 1
                if m.group(1) in ("A", "C"):
                    after = n
                if m.group(1) in ("B", "C"):
                    before = n
            elif t.startswith("-") and len(t) > 1:
                ic = ic or "i" in t
                inv = inv or "v" in t
                cnt = cnt or "c" in t
            else:
                pats.append(t)
            i += 1
        if not pats:
            return "", 2, "usage: grep [-ivEc] [-A n] [-B n] PATTERN"
        try:
            rx = re.compile(pats[0], re.I if ic else 0)
        except re.error:
            rx = re.compile(re.escape(pats[0]), re.I if ic else 0)
        hits = [bool(rx.search(l)) != inv for l in lines]
        if cnt:
            return str(sum(hits)), 0, ""
        keep = set()
        for idx, h in enumerate(hits):
            if h:
                keep.update(range(max(0, idx - before), min(len(lines), idx + after + 1)))
        out = []
        prev = -2
        for idx in sorted(keep):
            if (before or after) and prev != -2 and idx != prev + 1:
                out.append("--")
            out.append(lines[idx])
            prev = idx
        return "\n".join(out), (0 if keep else 1), ""
    if prog in ("head", "tail"):
        n = 10
        for i, t in enumerate(args):
            if t == "-n" and i + 1 < len(args) and args[i + 1].lstrip("-").isdigit():
                n = int(args[i + 1])
            elif re.fullmatch(r"-\d+", t):
                n = int(t[1:])
        return "\n".join(lines[:n] if prog == "head" else lines[-n:]), 0, ""
    if prog == "wc":
        if "-l" in args:
            return str(len(lines)), 0, ""
        return f"{len(lines)} {len(text.split())} {len(text)}", 0, ""
    if prog == "sort":
        return "\n".join(sorted(lines)), 0, ""
    if prog == "uniq":
        out = []
        for l in lines:
            if not out or out[-1] != l:
                out.append(l)
        return "\n".join(out), 0, ""
    if prog == "cat":
        return text, 0, ""
    if prog == "base64":
        import base64 as b64mod
        if any(x in ("-d", "--decode", "-D") for x in args):
            try:
                return b64mod.b64decode(text.strip().encode()).decode(errors="replace"), 0, ""
            except Exception:
                return "", 1, "base64: invalid input"
        return b64mod.b64encode((text + "\n").encode()).decode(), 0, ""
    if prog == "awk":
        prog_txt = next((x for x in args if "print" in x), "")
        m = re.search(r"print\s+((?:\$\d+[, ]*)+)", prog_txt)
        if not m:
            return "", 2, "awk: only `{print $N}` programs are available in this lab terminal"
        cols = [int(c) for c in re.findall(r"\$(\d+)", m.group(1))]
        rows = lines[1:] if "NR>1" in prog_txt.replace(" ", "") else lines
        return "\n".join(" ".join((l.split()[c - 1] if c and len(l.split()) >= c else "") if c else l for c in cols) for l in rows), 0, ""
    if prog == "cut":
        delim, fields = "\t", ""
        i = 0
        while i < len(args):
            t = args[i]
            if t.startswith("-d"):
                delim = t[2:] if len(t) > 2 else (args[i + 1] if i + 1 < len(args) else delim)
                i += 0 if len(t) > 2 else 1
            elif t.startswith("-f"):
                fields = t[2:] if len(t) > 2 else (args[i + 1] if i + 1 < len(args) else "")
                i += 0 if len(t) > 2 else 1
            i += 1
        idx = [int(x) for x in fields.split(",") if x.isdigit()]
        return "\n".join(delim.join(l.split(delim)[k - 1] for k in idx if len(l.split(delim)) >= k) for l in lines), 0, ""
    if prog == "tr":
        if args and args[0] == "-d" and len(args) > 1:
            chars = args[1].replace("\\n", "\n")
            return "".join(ch for ch in text if ch not in chars), 0, ""
        return text, 0, ""
    return "", 127, f"bash: {prog}: not available in this lab terminal (grep, head, tail, wc, sort, uniq, base64, awk, cut and tr can follow a pipe)"


@M.scoped
def run_line(state: dict, line: str, switch=None) -> tuple[str, int]:
    """Execute what the learner typed against the model. Mutations reconcile the controllers before returning.
    `switch(state)` returns the cluster the rest of the line runs against (after `kubectl config use-context`)."""
    line = (line or "").replace("\r", "")
    stdin = ""
    first_nl = line.find("\n")
    if first_nl != -1:
        m = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", line[:first_nl])
        if m:
            delim = m.group(1)
            body = line[first_nl + 1:].split("\n")
            collected = []
            for b in body:
                if b.strip() == delim:
                    break
                collected.append(b)
            stdin = "\n".join(collected)
            line = line[:first_nl].replace(m.group(0), "").strip()
        else:
            line = " ".join(l.strip() for l in line.split("\n") if l.strip())
    line = _substitute(state, line)
    line = _expand_vars(state, line)
    segments = split_top(line, ("&&", "||", ";"))
    text_out: list[str] = []
    rc = 0
    for seg, sep in segments:
        if (sep == "&&" and rc != 0) or (sep == "||" and rc == 0):
            continue
        t, rc = _run_pipeline(state, seg, stdin)
        if t:
            text_out.append(t)
        if switch is not None:
            state = switch(state)
    return "\n".join(text_out), rc


def _expand_vars(state: dict, line: str) -> str:
    env = {"HOME": "/home/lab", "USER": "lab", "PWD": "/home/lab", "HOSTNAME": "k8s-admin", **(state.get("shell_env") or {})}
    out, i, quote = "", 0, ""
    while i < len(line):
        ch = line[i]
        if ch in "'\"":
            quote = "" if quote == ch else (ch if not quote else quote)
            out += ch
            i += 1
        elif ch == "$" and quote != "'" and i + 1 < len(line) and (line[i + 1].isalpha() or line[i + 1] in "{_"):
            m = re.match(r"\$(?:\{(\w+)\}|(\w+))", line[i:])
            if not m:
                out += ch
                i += 1
                continue
            out += env.get(m.group(1) or m.group(2), "")
            i += m.end()
        else:
            out += ch
            i += 1
    return out


def _substitute(state: dict, line: str) -> str:
    """Expand $(command) with the command's output (newlines become spaces), innermost first."""
    for _ in range(4):
        m = re.search(r"\$\(([^()]*)\)", line)
        if not m:
            break
        text, _rc = _run_pipeline(state, m.group(1), "")
        line = line[:m.start()] + " ".join(text.split()) + line[m.end():]
    return line


@M.scoped
def _run_pipeline(state: dict, seg: str, stdin: str) -> tuple[str, int]:
    parts = [p for p, _ in split_top(seg, ("|",))]
    if not parts:
        return "", 0
    out = Out()
    ctx = Ctx(state, out)
    ctx.stdin = stdin
    cmd_text = parts[0]
    redirect_to = None
    m = re.search(r"\s>\s*(\S+)\s*$", cmd_text)
    if m:
        redirect_to = m.group(1)
        cmd_text = cmd_text[:m.start()]
    try:
        tokens = shlex.split(cmd_text)
    except ValueError:
        return "bash: syntax error: unterminated quote", 2
    if not tokens:
        return "", 0
    prog = tokens[0]
    # Provider changes (an add-on, a node pool) move the cluster too, so they count as much as object changes.
    before_sig = json.dumps([state.get("objs", {}), state.get("cloud")], sort_keys=True, default=str)
    from . import k8s_kubeadm
    down = k8s_kubeadm.api_error(state) if prog in ("k", "kubectl", "oc", "helm", "kwokctl", "scheduler-explain") else ""
    if down and tokens[1:2] not in (["config"], ["version"]):
        return down, 1
    if state.get("cloud"):
        from . import k8s_managed
        refusal = k8s_managed.forbidden(state, tokens)
        if refusal:
            return refusal, 1
    try:
        if prog in ("k", "kubectl"):
            run_kubectl(ctx, ["kubectl"] + tokens[1:])
        elif prog == "ssh":
            run_ssh(ctx, tokens)
        elif prog in ("aws", "az", "gcloud"):
            from . import k8s_managed
            k8s_managed.run(ctx, tokens)
        elif prog == "oc" and state.get("openshift"):
            from . import k8s_openshift
            k8s_openshift.run(ctx, tokens)
        elif prog == "kwokctl":
            from . import k8s_kwok
            text_, out.rc = k8s_kwok.command(state, tokens[1:])
            out.say(text_)
        elif prog == "scheduler-explain":
            from . import k8s_sched_view
            text_, out.rc = k8s_sched_view.command(state, tokens[1:])
            out.say(text_)
        elif prog == "helm":
            from . import k8s_helm
            k8s_helm.run_helm(ctx, tokens)
        elif prog == "docker" and "_docker" in state:
            from . import k8s_build
            k8s_build.run_docker(ctx, tokens[1:])
        elif prog in ("true", "false"):
            out.rc = 0 if prog == "true" else 1
        elif prog in ("ls", "cat", "pwd", "echo", "clear", "help", "vi", "vim", "nano", "less", "whoami", "hostname", "export", "alias", "unalias", "history", "set", "source", "complete", "date"):
            _shell_builtin(ctx, prog, tokens[1:], stdin)
        else:
            out.fail(f"bash: {prog}: command not found (this lab terminal runs kubectl, helm, ssh <node> <command>, and ls/cat for the manifest files)", 127)
    except Exception as exc:  # a simulator bug must not become a 500 in the learner's terminal
        import logging
        logging.getLogger(__name__).exception("k8s lab command failed: %s", seg)
        out.fail(f"error: the lab model could not run this command ({type(exc).__name__}). Try a simpler form of the command.", 1)
    text = out.text()
    rc = out.rc
    for p in parts[1:]:
        if p.split(None, 1)[0] in ("k", "kubectl") or (p.split(None, 1)[0] == "oc" and state.get("openshift")):
            # `... --dry-run=client -o yaml | kubectl apply -f -`: the previous output becomes this command's stdin
            try:
                ptoks = shlex.split(p)
            except ValueError:
                return "bash: syntax error: unterminated quote", 2
            out2 = Out()
            ctx2 = Ctx(state, out2)
            ctx2.stdin = text
            run_kubectl(ctx2, ["kubectl"] + ptoks[1:])
            text, rc = out2.text(), out2.rc
            continue
        text, frc, ferr = _apply_filter(p, text)
        if ferr:
            return ferr, frc
        rc = frc
    if redirect_to:
        state.setdefault("files", {})[redirect_to if redirect_to.startswith("/") else f"/home/lab/{redirect_to}"] = text
        return "", 0
    after_sig = json.dumps([state.get("objs", {}), state.get("cloud")], sort_keys=True, default=str)
    from . import k8s_sched
    if after_sig != before_sig or k8s_sched.eviction_pending(state):  # a tolerationSeconds countdown runs on any command
        A.tick(state)
        C.reconcile(state)
    return text, rc


def _shell_builtin(ctx: Ctx, prog: str, args: list[str], stdin: str) -> None:
    files = ctx.state.setdefault("files", {})
    if prog == "pwd":
        ctx.out.say("/home/lab")
    elif prog == "whoami":
        ctx.out.say("lab")
    elif prog == "hostname":
        ctx.out.say("k8s-admin")
    elif prog == "date":
        ctx.out.say(A.iso(int(ctx.state.get("clock", 0))).replace("T", " ").replace("Z", " UTC"))
    elif prog == "echo":
        ctx.out.say(" ".join(args))
    elif prog == "clear":
        ctx.out.say("")
    elif prog == "export":
        for item in args:
            if "=" in item:
                k, v = item.split("=", 1)
                ctx.state.setdefault("shell_env", {})[k] = v
    elif prog in ("alias", "unalias", "history", "set", "source", "complete"):
        ctx.out.say("")
    elif prog == "help":
        ctx.out.say("This lab terminal runs: kubectl (get, describe, logs, exec, apply, create, delete, patch, scale, set, rollout, label, annotate,\n"
                    "taint, cordon, uncordon, drain, expose, autoscale, run, wait, top, diff, explain, auth can-i, config, events), helm (repo, install, upgrade,\n"
                    "rollback, list, history, status, get, template, uninstall), ssh <node> <command> (systemctl, journalctl, df, du, crictl),\n"
                    "scheduler-explain <pod> (per-node filters and scores), kwokctl scale node --replicas N (fake nodes),\n"
                    "and ls / cat for the manifest files in /home/lab. Pipe output through grep, head, tail, wc, sort or uniq.\n"
                    "Edit a manifest in the Manifest editor panel, save it, then `kubectl apply -f <file>`.")
        if "_docker" in ctx.state:
            ctx.out.say("On your own cluster: docker build/tag/push/images to registry.local:5000, and kubectl port-forward for the Lab Browser.")
    elif prog in ("vi", "vim", "nano", "less"):
        ctx.out.fail(f"{prog}: interactive editors are not available in this lab terminal. Use the Manifest editor panel to change a file, "
                     "or kubectl patch / set / apply.", 1)
    elif prog == "ls":
        for target in [x for x in args if not x.startswith("-")] or ["."]:
            path = _lab_path(target)
            if path in files:
                ctx.out.say(target)
                continue
            names = k8s_files.list_dir(files, path)
            if names is None:
                ctx.out.fail(f"ls: cannot access '{target}': No such file or directory", 2)
            else:
                ctx.out.say("\n".join(names))
    elif prog == "cat":
        if not args:
            ctx.out.say(stdin)
            return
        for f in args:
            path = _lab_path(f)
            if path in files:
                ctx.out.say(files[path].rstrip("\n"))
            else:
                ctx.out.fail(f"cat: {f}: No such file or directory")
