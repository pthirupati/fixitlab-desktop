"""`kubectl` and `helm` for the workflow runner of the graded CI/CD labs.

Both run against the modelled cluster (`state["cluster"]`) and need a kube context in the job (an `azure/k8s-set-context` step
or a kubeconfig), exactly as a runner does. Output follows the real tools closely enough to read, not byte for byte.
Commands that cannot be modelled (`exec`, `port-forward`, `top`) fail with a message that says so.
"""

from __future__ import annotations

import copy
import json
import re

from . import cicd_cmds as C
from . import cicd_helm as helm
from . import cicd_kube as kube
from . import cicd_repo as repo

KIND_ALIASES = {"deploy": "Deployment", "deployment": "Deployment", "deployments": "Deployment", "po": "Pod", "pod": "Pod", "pods": "Pod",
                "svc": "Service", "service": "Service", "services": "Service", "ns": "Namespace", "namespace": "Namespace", "namespaces": "Namespace",
                "cm": "ConfigMap", "configmap": "ConfigMap", "configmaps": "ConfigMap", "secret": "Secret", "secrets": "Secret",
                "ing": "Ingress", "ingress": "Ingress", "job": "Job", "jobs": "Job", "sts": "StatefulSet", "statefulset": "StatefulSet",
                "ds": "DaemonSet", "daemonset": "DaemonSet", "sa": "ServiceAccount", "serviceaccount": "ServiceAccount", "hpa": "HorizontalPodAutoscaler",
                "cronjob": "CronJob", "cronjobs": "CronJob", "rs": "ReplicaSet", "pvc": "PersistentVolumeClaim", "networkpolicy": "NetworkPolicy",
                "netpol": "NetworkPolicy", "role": "Role", "rolebinding": "RoleBinding", "node": "Node", "nodes": "Node"}
PLURAL = {"Deployment": "deployment.apps", "Service": "service", "ConfigMap": "configmap", "Secret": "secret", "Namespace": "namespace", "Ingress": "ingress.networking.k8s.io",
          "Job": "job.batch", "StatefulSet": "statefulset.apps", "DaemonSet": "daemonset.apps", "Pod": "pod", "ServiceAccount": "serviceaccount",
          "HorizontalPodAutoscaler": "horizontalpodautoscaler.autoscaling"}


def _opts(a: list[str]) -> tuple[dict, list[str]]:
    """Parse kubectl-style flags: (options, positionals). Repeatable flags (-f) collect lists."""
    o: dict = {"f": [], "ns": None, "o": "", "l": "", "A": False, "dry": "", "replicas": None, "type": "strategic", "p": None, "for": "", "timeout": "",
               "k": None, "from-literal": [], "overwrite": False}
    pos: list[str] = []
    i = 0
    takes = {"-n": "ns", "--namespace": "ns", "-o": "o", "--output": "o", "-l": "l", "--selector": "l", "-f": "f", "--filename": "f", "--replicas": "replicas",
             "--type": "type", "-p": "p", "--patch": "p", "--for": "for", "--timeout": "timeout", "-k": "k", "--kustomize": "k", "-c": "container",
             "--container": "container", "--context": "ctx", "--from-literal": "from-literal", "--revision": "revision", "--to-revision": "to-revision",
             "--field-selector": "fs", "--sort-by": "sort", "--tail": "tail", "--image": "image"}
    while i < len(a):
        x = a[i]
        if x in ("-A", "--all-namespaces"):
            o["A"] = True
        elif x == "--overwrite":
            o["overwrite"] = True
        elif x.startswith("--dry-run"):
            o["dry"] = x.split("=", 1)[1] if "=" in x else "client"
        elif x in ("--watch", "-w", "--show-labels", "--no-headers", "--ignore-not-found", "--wait", "--force", "--grace-period=0", "--server-side"):
            o[x.lstrip("-")] = True
        elif x.startswith("--") and "=" in x and x.split("=", 1)[0] in takes:
            k, v = x.split("=", 1)
            _put(o, takes[k], v)
        elif x in takes and i + 1 < len(a):
            _put(o, takes[x], a[i + 1])
            i += 1
        elif re.fullmatch(r"-[nolfpk]\S+", x) and x[:2] in takes:
            _put(o, takes[x[:2]], x[2:])
        elif x.startswith("-") and len(x) > 1 and not re.fullmatch(r"-\d+", x):
            pass
        else:
            pos.append(x)
        i += 1
    return o, pos


def _put(o: dict, key: str, val: str) -> None:
    if isinstance(o.get(key), list):
        o[key].append(val)
    else:
        o[key] = val


def _resolve(ctx, kind_word: str) -> str | None:
    return KIND_ALIASES.get(kind_word.lower().split(".")[0]) or ({k.lower(): k for k in kube.KIND_API}.get(kind_word.lower()))


def _split(arg: str) -> tuple[str, str]:
    kind, _, name = arg.partition("/")
    return kind, name


def _objs_from_files(ctx, o: dict, a_pos: list[str]) -> tuple[list[dict], str]:
    objs: list[dict] = []
    if o["k"]:
        files = {p: C.fs_read(ctx, p) or "" for p in C.fs_all_paths(ctx)}
        res, err = kube.build(files, repo.norm_path(ctx.cwd, o["k"]))
        return (res, "") if not err else ([], f"error: {err}")
    for target in o["f"] or []:
        if target == "-":
            return [], "error: reading from stdin is not supported in this lab; use -f <file>"
        path = repo.norm_path(ctx.cwd, target)
        paths = [path] if path in C.fs_all_paths(ctx) else sorted(p for p in C.fs_all_paths(ctx) if p.startswith(path + "/") and p.endswith((".yaml", ".yml", ".json")))
        if not paths:
            return [], f'error: the path "{target}" does not exist'
        for p in paths:
            docs, err = repo.parse_all(C.fs_read(ctx, "/home/runner/work/app/app/" + p) or "")
            if err:
                return [], f"error: error parsing {p}: error converting YAML to JSON: yaml: {err}"
            objs += [d for d in docs if isinstance(d, dict)]
    return objs, ""


def _age() -> str:
    return "3d"


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("   ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows) + "\n"


def _jsonpath(obj, expr: str) -> str:
    expr = expr.strip().strip("'\"")
    out = ""
    for m in re.finditer(r"\{([^}]*)\}|([^{}]+)", expr):
        if m.group(2) is not None:
            out += m.group(2).replace("\\n", "\n").replace("\\t", "\t")
            continue
        path = m.group(1).strip().lstrip(".")
        cur = [obj]
        for tok in re.findall(r"([A-Za-z_][\w\-/.]*)|\[(\*|\d+)\]|\[\?\(@\.([\w.]+)==['\"]([^'\"]*)['\"]\)\]", path.replace("\\.", "\u0001")):
            name, idx, fkey, fval = tok
            nxt = []
            for c in cur:
                if name:
                    name = name.replace("\u0001", ".")
                    if isinstance(c, dict) and name in c:
                        nxt.append(c[name])
                elif idx == "*" and isinstance(c, list):
                    nxt += c
                elif idx and isinstance(c, list) and int(idx) < len(c):
                    nxt.append(c[int(idx)])
                elif fkey and isinstance(c, list):
                    nxt += [x for x in c if str(_deep(x, fkey)) == fval]
            cur = nxt
        out += " ".join(json.dumps(x) if isinstance(x, (dict, list)) else ("true" if x is True else "false" if x is False else str(x)) for x in cur)
    return out


def _deep(obj, dotted: str):
    for k in dotted.split("."):
        obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def _public(o: dict) -> dict:
    return kube.comparable(o)


def _status_block(state: dict, o: dict) -> dict:
    if o.get("kind") == "Deployment":
        st = kube.workload_status(state, o)
        return {"replicas": st["desired"], "readyReplicas": st.get("ready", 0), "updatedReplicas": st.get("updated", 0), "availableReplicas": st.get("ready", 0)}
    return {}


def _full(state: dict, o: dict) -> dict:
    out = _public(o)
    out["status"] = _status_block(state, o) or o.get("status") or {}
    return out


def _guard(ctx) -> bool:
    if not ctx.kube_ctx:
        ctx.emit("The connection to the server localhost:8080 was refused - did you specify the right host or port?")
        return False
    return True


def _ns_exists(ctx, ns: str) -> bool:
    return ns in ctx.state["cluster"]["namespaces"]


def _record_deployed(ctx, objs_or_images) -> None:
    for img in objs_or_images:
        ctx.run.setdefault("meta", {}).setdefault("deployed", []).append(img)


def kubectl(ctx, a: list[str], stdin: str) -> tuple[int, str]:
    if not _guard(ctx):
        return 1, ""
    st = ctx.state
    o, pos = _opts(a)
    ns = o["ns"] or ctx.namespace
    sub = pos[0] if pos else ""
    rest = pos[1:]
    if sub in ("config", "version", "cluster-info", "api-resources", "api-versions"):
        return 0, "Client Version: v1.30.4\nServer Version: v1.30.2\n" if sub == "version" else ""
    if sub in ("apply", "create", "replace") and (o["f"] or o["k"] or sub == "create"):
        if sub == "create" and rest[:1] == ["namespace"] or (sub == "create" and rest[:1] == ["ns"]):
            name = rest[1] if len(rest) > 1 else ""
            if not name:
                ctx.emit("error: exactly one NAME is required, got 0")
                return 1, ""
            if name in st["cluster"]["namespaces"]:
                ctx.emit(f'Error from server (AlreadyExists): namespaces "{name}" already exists')
                return 1, ""
            st["cluster"]["namespaces"][name] = {}
            ctx.emit(f"namespace/{name} created")
            return 0, ""
        if not (o["f"] or o["k"]):
            ctx.emit(f"error: unsupported `kubectl create {rest[0] if rest else ''}` in this lab")
            return 1, ""
        objs, err = _objs_from_files(ctx, o, rest)
        if err:
            ctx.emit(err)
            return 1, ""
        rc = 0
        for d in objs:
            if o["dry"]:
                why = kube.validate_manifest(d)
                if why:
                    ctx.emit(f"Error from server: {why}")
                    rc = 1
                else:
                    ctx.emit(f"{_pname(d)} {'created' if kube.find(st, (d.get('metadata') or {}).get('namespace') or ns, d['kind'], d['metadata']['name']) is None else 'configured'} (dry run)")
                continue
            ok, msg = kube.apply_object(st, d, ns)
            if not ok:
                ctx.emit(f"Error from server: {msg}")
                rc = 1
                continue
            unchanged = False
            ctx.emit(f"{_pname(d)} {msg}")
            _record_deployed(ctx, [c.get("image", "") for c in kube._containers(d)])
        return rc, ""
    if sub == "diff" and (o["f"] or o["k"]):
        objs, err = _objs_from_files(ctx, o, rest)
        if err:
            ctx.emit(err)
            return 1, ""
        out, changed = "", False
        for d in objs:
            live = kube.find(st, (d.get("metadata") or {}).get("namespace") or ns, d.get("kind", ""), (d.get("metadata") or {}).get("name", ""))
            dd = copy.deepcopy(d)
            dd.setdefault("metadata", {}).setdefault("namespace", ns) if d.get("kind") not in kube.CLUSTER_SCOPED else None
            diff = kube.unified_diff(live, dd, f"{d.get('kind')}/{(d.get('metadata') or {}).get('name')}")
            if diff:
                changed = True
                out += diff + "\n"
        return (1 if changed else 0), out
    if sub == "set" and rest[:1] == ["image"]:
        res = next((x for x in rest[1:] if "/" in x and "=" not in x), "")
        pairs = [x for x in rest[1:] if "=" in x]
        kind_w, _, name = res.partition("/")
        obj = kube.find(st, ns, _resolve(ctx, kind_w) or "Deployment", name)
        if obj is None:
            ctx.emit(f'Error from server (NotFound): {kind_w or "deployments"}.apps "{name}" not found')
            return 1, ""
        new = copy.deepcopy(obj)
        for pair in pairs:
            cname, _, image = pair.partition("=")
            conts = new["spec"]["template"]["spec"]["containers"]
            hit = [c for c in conts if c["name"] == cname or cname == "*"]
            if not hit:
                ctx.emit(f'error: unable to find container named "{cname}"')
                return 1, ""
            for c in hit:
                c["image"] = image
            _record_deployed(ctx, [image])
        kube.apply_object(st, new, ns)
        ctx.emit(f"{kind_w or 'deployment'}.apps/{name} image updated")
        return 0, ""
    if sub == "scale":
        res = next((x for x in rest if "/" in x), rest[1] if len(rest) > 1 else "")
        kind_w, _, name = res.partition("/") if "/" in res else (rest[0] if rest else "deployment", "", rest[1] if len(rest) > 1 else "")
        obj = kube.find(st, ns, _resolve(ctx, kind_w) or "Deployment", name)
        if obj is None:
            ctx.emit(f'Error from server (NotFound): deployments.apps "{name}" not found')
            return 1, ""
        if o["replicas"] is None or not str(o["replicas"]).isdigit():
            ctx.emit("error: required flag(s) \"replicas\" not set")
            return 1, ""
        new = copy.deepcopy(obj)
        new["spec"]["replicas"] = int(o["replicas"])
        kube.apply_object(st, new, ns)
        ctx.emit(f"{kind_w}.apps/{name} scaled")
        return 0, ""
    if sub == "rollout":
        action = rest[0] if rest else ""
        res = rest[1] if len(rest) > 1 else ""
        kind_w, _, name = res.partition("/")
        obj = kube.find(st, ns, "Deployment", name)
        if obj is None:
            ctx.emit(f'Error from server (NotFound): deployments.apps "{name}" not found')
            return 1, ""
        if action == "status":
            s = kube.workload_status(st, obj)
            if s["health"] == "Healthy":
                ctx.emit(f'deployment "{name}" successfully rolled out')
                return 0, ""
            ctx.emit(f'Waiting for deployment "{name}" rollout to finish: 0 of {s["desired"]} updated replicas are available...\n'
                     f'error: deployment "{name}" exceeded its progress deadline')
            return 1, ""
        if action == "undo":
            ok, msg = kube.rollout_undo(st, ns, name)
            ctx.emit(msg)
            return (0 if ok else 1), ""
        if action == "restart":
            ok, msg = kube.rollout_restart(st, ns, name)
            ctx.emit(msg)
            return (0 if ok else 1), ""
        if action == "history":
            hist = obj.get("_history") or []
            rows = [["REVISION", "CHANGE-CAUSE"]] + [[str(i + 1), "<none>"] for i in range(len(hist) + 1)]
            return 0, f'deployment.apps/{name}\n' + _table(rows)
        ctx.emit(f"error: unknown rollout subcommand {action}")
        return 1, ""
    if sub in ("patch",):
        res = rest[0] if rest else ""
        kind_w, _, name = res.partition("/")
        if not name and len(rest) > 1:
            kind_w, name = rest[0], rest[1]
        kind = _resolve(ctx, kind_w)
        obj = kube.find(st, ns, kind or "", name)
        if obj is None:
            ctx.emit(f'Error from server (NotFound): {kind_w}s "{name}" not found')
            return 1, ""
        try:
            patch = json.loads(o["p"] or "")
        except ValueError:
            ctx.emit(f"error: unable to parse \"{o['p']}\": yaml: did not find expected node content")
            return 1, ""
        new = _apply_patch(copy.deepcopy(obj), patch, o["type"])
        if new is None:
            ctx.emit("The request is invalid: the patch could not be applied")
            return 1, ""
        for k in [k for k in new if k.startswith("_")]:
            del new[k]
        ok, msg = kube.apply_object(st, new, ns)
        if not ok:
            ctx.emit(f"The {kind} \"{name}\" is invalid: {msg}")
            return 1, ""
        ctx.emit(f"{kind_w}/{name} patched")
        return 0, ""
    if sub in ("label", "annotate"):
        res = rest[0] if rest else ""
        kind_w, _, name = res.partition("/")
        if not name and len(rest) > 1:
            kind_w, name = rest[0], rest[1]
        pairs = [x for x in rest if "=" in x and "/" not in x.split("=")[0] or "=" in x]
        obj = kube.find(st, ns, _resolve(ctx, kind_w) or "", name)
        if obj is None:
            ctx.emit(f'Error from server (NotFound): {kind_w}s "{name}" not found')
            return 1, ""
        field = "labels" if sub == "label" else "annotations"
        for pr in pairs:
            k, _, v = pr.partition("=")
            cur = obj.setdefault("metadata", {}).setdefault(field, {})
            if k in cur and not o["overwrite"] and cur[k] != v:
                ctx.emit(f"error: '{k}' already has a value ({cur[k]}), and --overwrite is false")
                return 1, ""
            cur[k] = v
        for x in rest:
            if x.endswith("-") and "=" not in x and x != res:
                obj["metadata"].get(field, {}).pop(x[:-1], None)
        ctx.emit(f"{kind_w}/{name} {'labeled' if sub == 'label' else 'annotated'}")
        return 0, ""
    if sub == "delete":
        targets: list[tuple[str, str]] = []
        if o["f"]:
            objs, err = _objs_from_files(ctx, o, rest)
            if err:
                ctx.emit(err)
                return 1, ""
            targets = [(d["kind"], d["metadata"]["name"]) for d in objs]
        elif rest:
            if "/" in rest[0]:
                targets = [(_resolve(ctx, k) or k, n) for k, n in (x.split("/", 1) for x in rest)]
            else:
                kind = _resolve(ctx, rest[0]) or rest[0]
                targets = [(kind, n) for n in rest[1:]]
                if o["l"] and not targets:
                    targets = [(kind, x["metadata"]["name"]) for x in kube.objects_of(st, kind, ns) if _label_ok(x, o["l"])]
        rc = 0
        for kind, name in targets:
            key = f"{'-' if kind in kube.CLUSTER_SCOPED else ns}/{kind}/{name}"
            if key in st["cluster"]["objects"]:
                del st["cluster"]["objects"][key]
                ctx.emit(f'{PLURAL.get(kind, kind.lower())} "{name}" deleted')
            elif kind == "Namespace" and name in st["cluster"]["namespaces"]:
                del st["cluster"]["namespaces"][name]
                for k2 in [k for k in st["cluster"]["objects"] if k.startswith(name + "/")]:
                    del st["cluster"]["objects"][k2]
                ctx.emit(f'namespace "{name}" deleted')
            elif not o.get("ignore-not-found"):
                ctx.emit(f'Error from server (NotFound): {PLURAL.get(kind, kind.lower()).split(".")[0]}s "{name}" not found')
                rc = 1
        return rc, ""
    if sub == "get":
        return _get(ctx, o, rest, ns)
    if sub == "describe":
        return _describe(ctx, rest, ns)
    if sub == "wait":
        return _wait(ctx, o, rest, ns)
    if sub == "logs":
        res = rest[0] if rest else ""
        kind_w, _, name = res.partition("/")
        dep = kube.find(st, ns, "Deployment", name or kind_w)
        if dep is None and not _pod_lookup(ctx, ns, name or kind_w):
            ctx.emit(f'Error from server (NotFound): pods "{name or kind_w}" not found')
            return 1, ""
        if dep is None:
            dep = _pod_lookup(ctx, ns, name or kind_w)
        s = kube.workload_status(st, dep)
        if s["health"] != "Healthy" and s.get("serving_template") is None:
            c = dep["spec"]["template"]["spec"]["containers"][0]["name"]
            ctx.emit(f'Error from server (BadRequest): container "{c}" in pod "{dep["metadata"]["name"]}" is waiting to start: {s.get("reason_code") or "ContainerCreating"}')
            return 1, ""
        return 0, f"listening on :{(dep['spec']['template']['spec']['containers'][0].get('ports') or [{'containerPort': 8080}])[0]['containerPort']}\n"
    if sub in ("exec", "port-forward", "top", "cp", "attach", "proxy", "debug"):
        ctx.emit(f"error: `kubectl {sub}` needs a live pod and is not available in this lab")
        return 1, ""
    ctx.emit(f"kubectl: unsupported command '{' '.join(pos[:2])}' in this lab")
    return 1, ""


def _pod_lookup(ctx, ns: str, name: str):
    for d in kube.objects_of(ctx.state, "Deployment", ns):
        if any(p["name"] == name for p in kube.pods_of(ctx.state, d)):
            return d
    return None


def _label_ok(obj: dict, selector: str) -> bool:
    labels = (obj.get("metadata") or {}).get("labels") or {}
    for part in [p for p in selector.split(",") if p]:
        if "!=" in part:
            k, v = part.split("!=", 1)
            if labels.get(k) == v:
                return False
        elif "=" in part:
            k, v = part.split("==", 1) if "==" in part else part.split("=", 1)
            if labels.get(k) != v:
                return False
        elif part not in labels:
            return False
    return True


def _pname(d: dict) -> str:
    kind = d.get("kind", "")
    return f"{PLURAL.get(kind, kind.lower())}/{(d.get('metadata') or {}).get('name', '')}"


def _apply_patch(obj: dict, patch, ptype: str):
    if ptype == "json":
        for op in patch if isinstance(patch, list) else []:
            parts = [p.replace("~1", "/").replace("~0", "~") for p in op["path"].strip("/").split("/")]
            cur = obj
            for p in parts[:-1]:
                cur = cur[int(p)] if isinstance(cur, list) else cur.setdefault(p, {})
            last = parts[-1]
            if op["op"] in ("add", "replace"):
                if isinstance(cur, list):
                    cur.insert(int(last), op["value"]) if op["op"] == "add" and last != "-" else cur.append(op["value"]) if last == "-" else cur.__setitem__(int(last), op["value"])
                else:
                    cur[last] = op["value"]
            elif op["op"] == "remove":
                if isinstance(cur, list):
                    cur.pop(int(last))
                else:
                    cur.pop(last, None)
        return obj
    if not isinstance(patch, dict):
        return None
    return _merge(obj, patch, strategic=(ptype == "strategic"))


def _merge(base, patch, strategic: bool):
    if not isinstance(patch, dict) or not isinstance(base, dict):
        return copy.deepcopy(patch)
    out = dict(base)
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        elif k == "containers" and strategic and isinstance(v, list) and isinstance(base.get(k), list):
            merged = {c.get("name"): c for c in base[k]}
            for c in v:
                merged[c.get("name")] = _merge(merged.get(c.get("name"), {}), c, True)
            out[k] = list(merged.values())
        elif isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v, strategic)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _get(ctx, o: dict, rest: list[str], ns: str) -> tuple[int, str]:
    st = ctx.state
    if not rest:
        ctx.emit("You must specify the type of resource to get. Use \"kubectl api-resources\" for a complete list of supported resources.")
        return 1, ""
    first = rest[0]
    names: list[str] = []
    if "/" in first:
        kind_w, name = first.split("/", 1)
        names = [name]
    else:
        kind_w = first.split(",")[0]
        names = rest[1:]
    kind = _resolve(ctx, kind_w)
    if kind is None:
        ctx.emit(f'error: the server doesn\'t have a resource type "{kind_w}"')
        return 1, ""
    if o["ns"] and not _ns_exists(ctx, o["ns"]) and kind != "Namespace":
        pass
    if kind == "Namespace":
        items = [{"kind": "Namespace", "metadata": {"name": n}} for n in sorted(st["cluster"]["namespaces"])]
    elif kind == "Pod":
        items = []
        for d in kube.objects_of(st, "Deployment", None if o["A"] else ns):
            for p in kube.pods_of(st, d):
                items.append({"kind": "Pod", "metadata": {"name": p["name"], "namespace": d["metadata"]["namespace"], "labels": (d["spec"]["template"]["metadata"] or {}).get("labels", {})},
                              "_pod": p})
    elif kind == "Node":
        items = [{"kind": "Node", "metadata": {"name": "lab-node-1"}}]
    else:
        items = [x for x in kube.objects_of(st, kind, None if o["A"] else ns)]
    if o["l"]:
        items = [x for x in items if _label_ok(x, o["l"])]
    if names:
        missing = [n for n in names if not any(x["metadata"]["name"] == n for x in items)]
        items = [x for x in items if x["metadata"]["name"] in names]
        if missing and not o.get("ignore-not-found"):
            ctx.emit(f'Error from server (NotFound): {PLURAL.get(kind, kind.lower()).split(".")[0]}s "{missing[0]}" not found')
            return 1, ""
    fmt = o["o"]
    if fmt.startswith("jsonpath="):
        expr = fmt[len("jsonpath="):]
        payload = _full(st, items[0]) if (len(items) == 1 and (names or "/" in first)) else {"items": [_full(st, x) if "_pod" not in x else x for x in items]}
        return 0, _jsonpath(payload, expr)
    if fmt in ("yaml", "json"):
        docs = [_full(st, x) if "_pod" not in x else {k: v for k, v in x.items() if k != "_pod"} for x in items]
        single = len(items) == 1 and (names or "/" in first)
        if fmt == "json":
            return 0, json.dumps(docs[0] if single else {"apiVersion": "v1", "kind": "List", "items": docs}, indent=2) + "\n"
        return 0, repo.dump(docs[0] if single else {"apiVersion": "v1", "kind": "List", "items": docs})
    if fmt == "name":
        return 0, "".join(f"{_pname(x)}\n" for x in items)
    if not items:
        ctx.emit(f"No resources found{'' if o['A'] else ' in ' + ns + ' namespace'}.")
        return 0, ""
    rows: list[list[str]]
    pre = ["NAMESPACE"] if o["A"] else []

    def ns_of(x):
        return [(x.get("metadata") or {}).get("namespace") or ns] if o["A"] else []
    if kind == "Deployment":
        rows = [pre + ["NAME", "READY", "UP-TO-DATE", "AVAILABLE", "AGE"]]
        for x in items:
            s = kube.workload_status(st, x)
            rows.append(ns_of(x) + [x["metadata"]["name"], f"{s.get('ready', 0)}/{s['desired']}", str(s.get("updated", 0)), str(s.get("ready", 0)), _age()])
    elif kind == "Pod":
        rows = [pre + ["NAME", "READY", "STATUS", "RESTARTS", "AGE"]]
        for x in items:
            p = x["_pod"]
            rows.append(ns_of(x) + [p["name"], "1/1" if p["ready"] else "0/1", p["status"], "0" if p["ready"] else "4", _age()])
    elif kind == "Service":
        rows = [pre + ["NAME", "TYPE", "CLUSTER-IP", "PORT(S)", "AGE", "SELECTOR"]]
        for x in items:
            spec = x.get("spec") or {}
            ports = ",".join(f"{p.get('port')}/TCP" for p in spec.get("ports") or []) or "<none>"
            sel = ",".join(f"{k}={v}" for k, v in (spec.get("selector") or {}).items()) or "<none>"
            rows.append(ns_of(x) + [x["metadata"]["name"], spec.get("type", "ClusterIP"), "10.96.12.4", ports, _age(), sel])
    elif kind == "Namespace":
        rows = [["NAME", "STATUS", "AGE"]] + [[x["metadata"]["name"], "Active", _age()] for x in items]
    else:
        rows = [pre + ["NAME", "AGE"]] + [ns_of(x) + [x["metadata"]["name"], _age()] for x in items]
    if o.get("show-labels"):
        rows[0].append("LABELS")
        for r, x in zip(rows[1:], items):
            r.append(",".join(f"{k}={v}" for k, v in ((x.get("metadata") or {}).get("labels") or {}).items()) or "<none>")
    if o.get("no-headers"):
        rows = rows[1:]
    return 0, _table(rows) if rows else ""


def _describe(ctx, rest: list[str], ns: str) -> tuple[int, str]:
    st = ctx.state
    first = rest[0] if rest else ""
    kind_w, _, name = first.partition("/")
    if not name and len(rest) > 1:
        kind_w, name = rest[0], rest[1]
    kind = _resolve(ctx, kind_w)
    obj = kube.find(st, ns, kind or "", name)
    if obj is None:
        ctx.emit(f'Error from server (NotFound): {kind_w}s "{name}" not found')
        return 1, ""
    out = f"Name:         {name}\nNamespace:    {ns}\n"
    labels = (obj.get("metadata") or {}).get("labels") or {}
    out += "Labels:       " + (", ".join(f"{k}={v}" for k, v in labels.items()) or "<none>") + "\n"
    if kind == "Deployment":
        s = kube.workload_status(st, obj)
        out += f"Replicas:     {obj['spec'].get('replicas', 1)} desired | {s.get('updated', 0)} updated | {s.get('ready', 0)} available\n"
        for c in obj["spec"]["template"]["spec"]["containers"]:
            out += f"Containers:\n  {c['name']}:\n    Image:  {c.get('image')}\n"
        out += "Conditions:\n  Type           Status  Reason\n"
        out += "  Available      True    MinimumReplicasAvailable\n" if s["health"] == "Healthy" else f"  Progressing    False   ProgressDeadlineExceeded\n  Available      {'True' if s.get('serving_template') else 'False'}    {'MinimumReplicasAvailable' if s.get('serving_template') else 'MinimumReplicasUnavailable'}\n"
        out += "Events:\n" + ("  <none>\n" if s["health"] == "Healthy" else f"  Warning  {s.get('reason_code', 'Failed')}  {s.get('reason', '')}\n")
    elif kind == "Service":
        sel = (obj.get("spec") or {}).get("selector") or {}
        out += "Selector:     " + (",".join(f"{k}={v}" for k, v in sel.items()) or "<none>") + "\n"
        eps = kube.endpoints(st, ns, name)
        out += "Endpoints:    " + (", ".join(f"{e['name']}:{e['ready']}" for e in eps if e["ready"]) or "<none>") + "\n"
    return 0, out


def _wait(ctx, o: dict, rest: list[str], ns: str) -> tuple[int, str]:
    st = ctx.state
    target = rest[0] if rest else ""
    kind_w, _, name = target.partition("/")
    if not name and len(rest) > 1:
        name = rest[1]
    kind = _resolve(ctx, kind_w)
    obj = kube.find(st, ns, kind or "", name)
    cond = o["for"]
    if cond == "delete":
        if obj is None:
            ctx.emit(f"{PLURAL.get(kind or '', kind_w)}/{name} condition met")
            return 0, ""
        ctx.emit(f"error: timed out waiting for the condition on {kind_w}/{name}")
        return 1, ""
    if obj is None:
        ctx.emit(f'Error from server (NotFound): {kind_w}s "{name}" not found')
        return 1, ""
    if kind == "Deployment" and cond.startswith("condition="):
        s = kube.workload_status(st, obj)
        want = cond.split("=", 1)[1].lower()
        if want in ("available", "ready") and s["health"] == "Healthy" or want == "progressing" and s["health"] != "Degraded":
            ctx.emit(f"deployment.apps/{name} condition met")
            return 0, ""
        ctx.emit(f"error: timed out waiting for the condition on deployments/{name}")
        return 1, ""
    ctx.emit(f"{PLURAL.get(kind or '', kind_w)}/{name} condition met")
    return 0, ""


# ── helm ──────────────────────────────────────────────────────────────────────────────

def helm_cmd(ctx, a: list[str], stdin: str) -> tuple[int, str]:
    st = ctx.state
    flags: dict = {"f": [], "set": [], "set-string": [], "ns": None}
    pos: list[str] = []
    bool_flags = {"--atomic", "--wait", "--install", "-i", "--create-namespace", "--dry-run", "--debug", "-A", "--all-namespaces", "--reuse-values",
                  "--reset-values", "--force", "--no-hooks", "--cleanup-on-fail", "--wait-for-jobs"}
    takes = {"-n": "ns", "--namespace": "ns", "-f": "f", "--values": "f", "--set": "set", "--set-string": "set-string", "--timeout": "timeout",
             "--version": "version", "--history-max": "hmax", "-o": "o", "--output": "o", "--repo": "repo", "--kube-context": "kctx"}
    i = 0
    while i < len(a):
        x = a[i]
        if x in bool_flags:
            flags[x.lstrip("-")] = True
        elif "=" in x and x.split("=", 1)[0] in takes:
            k, v = x.split("=", 1)
            (flags[takes[k]].append(v) if isinstance(flags.get(takes[k]), list) else flags.__setitem__(takes[k], v))
        elif x in takes and i + 1 < len(a):
            (flags[takes[x]].append(a[i + 1]) if isinstance(flags.get(takes[x]), list) else flags.__setitem__(takes[x], a[i + 1]))
            i += 1
        elif x.startswith("-") and len(x) > 1:
            pass
        else:
            pos.append(x)
        i += 1
    sub = pos[0] if pos else ""
    ns = flags["ns"] or "default"
    files = {p: C.fs_read(ctx, "/home/runner/work/app/app/" + p) or "" for p in C.fs_all_paths(ctx)}
    vfiles = [repo.norm_path(ctx.cwd, f) for f in flags["f"]]
    sets = [(v, False) for v in flags["set"]] + [(v, True) for v in flags["set-string"]]

    def out(rc: int, lines: list[str]) -> tuple[int, str]:
        for ln in lines:
            ctx.emit(ln)
        return rc, ""
    if sub == "version":
        return 0, 'version.BuildInfo{Version:"v3.15.4", GoVersion:"go1.22.5"}\n'
    if sub in ("repo", "dependency", "dep", "plugin", "completion"):
        return 0, ""
    if sub == "lint":
        if len(pos) < 2:
            return out(1, ["Error: \"helm lint\" requires at least 1 argument"])
        rc, lines = helm.lint(files, repo.norm_path(ctx.cwd, pos[1]), vfiles, sets)
        return out(rc, lines)
    if sub == "template":
        if len(pos) < 3:
            return out(1, ['Error: "helm template" requires at least 2 arguments'] if len(pos) < 2 else ["Error: need release name and chart"])
        chart, err = helm.load_chart(files, repo.norm_path(ctx.cwd, pos[2]))
        if chart is None:
            return out(1, [err])
        objs, err, _v = helm.render(chart, pos[1], ns, vfiles, sets)
        if err:
            return out(1, [err])
        return 0, "".join(f"---\n# Source: {chart['meta']['name']}/templates/{o_['kind'].lower()}.yaml\n{repo.dump(o_)}" for o_ in objs)
    needs_cluster = {"upgrade", "install", "rollback", "uninstall", "history", "list", "ls", "status", "get", "delete"}
    if sub in needs_cluster and not ctx.kube_ctx:
        return out(1, ['Error: Kubernetes cluster unreachable: Get "http://localhost:8080/version": dial tcp [::1]:8080: connect: connection refused'])
    if sub in ("upgrade", "install"):
        if len(pos) < 3:
            return out(1, [f'Error: "helm {sub}" requires 2 arguments: NAME CHART'])
        if sub == "install":
            cur = helm.current(st, ns, pos[1])
            if cur is not None and cur["status"] != "uninstalled":
                return out(1, [f'Error: INSTALLATION FAILED: cannot re-use a name that is still in use'])
        rc, lines = helm.install_or_upgrade(st, files, pos[1], repo.norm_path(ctx.cwd, pos[2]), ns, value_files=vfiles, sets=sets,
                                            atomic=bool(flags.get("atomic")), wait=bool(flags.get("wait") or flags.get("atomic")),
                                            install=(sub == "install" or bool(flags.get("install") or flags.get("i"))),
                                            create_ns=bool(flags.get("create-namespace")))
        cur = helm.current(st, ns, pos[1])
        if rc == 0 and cur:
            for o_ in cur["objects"]:
                _record_deployed(ctx, [c.get("image", "") for c in kube._containers(o_)])
        return out(rc, lines)
    if sub == "rollback":
        if len(pos) < 2:
            return out(1, ['Error: "helm rollback" requires at least 1 argument'])
        rev = int(pos[2]) if len(pos) > 2 and pos[2].isdigit() else None
        return out(*helm.rollback(st, ns, pos[1], rev))
    if sub in ("uninstall", "delete"):
        return out(*helm.uninstall(st, ns, pos[1] if len(pos) > 1 else ""))
    if sub == "history":
        rc, lines = helm.history_lines(st, ns, pos[1] if len(pos) > 1 else "")
        return rc, "\n".join(lines) + "\n" if rc == 0 else (out(rc, lines)[1])
    if sub in ("list", "ls"):
        return 0, "\n".join(helm.list_lines(st, None if flags.get("A") or flags.get("all-namespaces") else ns)) + "\n"
    if sub == "status":
        cur = helm.current(st, ns, pos[1] if len(pos) > 1 else "")
        if cur is None:
            return out(1, ["Error: release: not found"])
        return 0, f"NAME: {pos[1]}\nNAMESPACE: {ns}\nSTATUS: {cur['status']}\nREVISION: {cur['revision']}\n"
    if sub == "get" and len(pos) > 2 and pos[1] == "values":
        cur = helm.current(st, ns, pos[2])
        if cur is None:
            return out(1, ["Error: release: not found"])
        return 0, "USER-SUPPLIED VALUES:\n" + repo.dump(cur["values"])
    ctx.emit(f"helm: unsupported command '{' '.join(pos[:2])}' in this lab")
    return 1, ""
