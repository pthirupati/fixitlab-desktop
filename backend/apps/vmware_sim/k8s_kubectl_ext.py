"""kubectl output engines and the less common subcommands for the lab terminal: JSONPath, go-template, custom-columns,
`top`, `explain`, `diff`, `autoscale`, `auth can-i --list`, the node shell used by disk-pressure labs and the container shell.

Everything here reads and writes the same object model as `k8s_kubectl`; nothing returns canned output for a command it
cannot actually evaluate (an unsupported template function or flag fails with the real tool's wording instead).
"""

from __future__ import annotations

import copy
import difflib
import json
import re
import shlex
from typing import Any

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_ctl_ext as X
from . import k8s_describe as D
from . import k8s_model as M
from . import k8s_net as N
from .k8s_model import K8sError


# --------------------------------------------------------------------------- path access

def _split_path(path: str) -> list[str]:
    out, cur, esc = [], "", False
    for ch in path:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ".":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [p for p in out if p != ""]


def get_path(obj: Any, path: str) -> Any:
    """Dotted lookup (`status.phase`, `metadata.labels.app`) used by field selectors and --sort-by. Missing gives None."""
    cur = obj
    for part in _split_path(path.lstrip(".")):
        m = re.fullmatch(r"([^\[]*)((?:\[[^\]]*\])*)", part)
        name, idxs = m.group(1), re.findall(r"\[([^\]]*)\]", m.group(2) or "")
        if name:
            if not isinstance(cur, dict) or name not in cur:
                return None
            cur = cur[name]
        for ix in idxs:
            ix = ix.strip("'\"")
            if isinstance(cur, list) and re.fullmatch(r"-?\d+", ix) and -len(cur) <= int(ix) < len(cur):
                cur = cur[int(ix)]
            elif isinstance(cur, dict) and ix in cur:
                cur = cur[ix]
            else:
                return None
    return cur


# --------------------------------------------------------------------------- JSONPath (kubectl semantics)

def _parse_steps(path: str) -> list[tuple]:
    steps: list[tuple] = []
    i, n = 0, len(path)
    while i < n:
        ch = path[i]
        if ch == ".":
            if path.startswith("..", i):
                i += 2
                j = i
                while j < n and path[j] not in ".[":
                    j += 1
                steps.append(("rec", path[i:j]))
                i = j
                continue
            i += 1
            j = i
            name = ""
            while j < n and path[j] not in ".[":
                if path[j] == "\\" and j + 1 < n:
                    name += path[j + 1]
                    j += 2
                    continue
                name += path[j]
                j += 1
            i = j
            if name == "*":
                steps.append(("wild",))
            elif name:
                steps.append(("key", name))
        elif ch == "[":
            depth, j = 0, i
            while j < n:
                if path[j] == "[":
                    depth += 1
                elif path[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            body = path[i + 1:j].strip()
            i = j + 1
            if body == "*":
                steps.append(("wild",))
            elif body.startswith("?(") and body.endswith(")"):
                steps.append(("filter", body[2:-1].strip()))
            elif re.fullmatch(r"-?\d+", body):
                steps.append(("idx", int(body)))
            elif re.fullmatch(r"-?\d*:-?\d*", body):
                a, b = body.split(":")
                steps.append(("slice", int(a) if a else None, int(b) if b else None))
            else:
                steps.append(("key", body.strip("'\"")))
        else:
            i += 1
    return steps


def _filter_ok(expr: str, item: Any) -> bool:
    for clause in re.split(r"\s*&&\s*", expr):
        m = re.fullmatch(r"@((?:\.[^\s=!<>~]+)*)\s*(==|!=|<=|>=|=~|<|>)?\s*(.*)", clause.strip())
        if not m:
            return False
        path, op, rhs = m.groups()
        have = _walk_one(item, path)
        if not op:
            if have is None or have is False:
                return False
            continue
        rhs = rhs.strip()
        if (rhs.startswith("'") and rhs.endswith("'")) or (rhs.startswith('"') and rhs.endswith('"')):
            want: Any = rhs[1:-1]
        elif rhs in ("true", "false"):
            want = rhs == "true"
        else:
            try:
                want = float(rhs) if "." in rhs else int(rhs)
            except ValueError:
                want = rhs
        if op == "=~":
            if not re.search(str(want), str(have if have is not None else "")):
                return False
            continue
        a, b = have, want
        if isinstance(b, (int, float)) and not isinstance(b, bool):
            try:
                a = float(a)
            except (TypeError, ValueError):
                return False
        elif a is not None and not isinstance(a, bool):
            a = str(a)
        ok = {"==": a == b, "!=": a != b, "<": a is not None and a < b, ">": a is not None and a > b,
              "<=": a is not None and a <= b, ">=": a is not None and a >= b}[op]
        if not ok:
            return False
    return True


def _walk_one(obj: Any, path: str) -> Any:
    vals = _walk(_parse_steps(path), [obj])
    return vals[0] if vals else None


def _recurse(node: Any, name: str) -> list[Any]:
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == name:
                out.append(v)
            out += _recurse(v, name)
    elif isinstance(node, list):
        for v in node:
            out += _recurse(v, name)
    return out


def _walk(steps: list[tuple], results: list[Any]) -> list[Any]:
    for st in steps:
        nxt: list[Any] = []
        for r in results:
            if st[0] == "key":
                if isinstance(r, dict) and st[1] in r:
                    nxt.append(r[st[1]])
                elif isinstance(r, list):
                    nxt += [it[st[1]] for it in r if isinstance(it, dict) and st[1] in it]
            elif st[0] == "rec":
                nxt += _recurse(r, st[1])
            elif st[0] == "wild":
                if isinstance(r, list):
                    nxt += r
                elif isinstance(r, dict):
                    nxt += list(r.values())
            elif st[0] == "idx":
                if isinstance(r, list) and -len(r) <= st[1] < len(r):
                    nxt.append(r[st[1]])
            elif st[0] == "slice":
                if isinstance(r, list):
                    nxt += r[st[1]:st[2]]
            elif st[0] == "filter":
                if isinstance(r, list):
                    nxt += [it for it in r if _filter_ok(st[1], it)]
                elif isinstance(r, dict) and _filter_ok(st[1], r):
                    nxt.append(r)
        results = nxt
    return results


def _fmt_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":"), sort_keys=True)
    return str(v)


def _unescape(s: str) -> str:
    return s.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\\\", "\\")


def jsonpath(expr: str, data: Any) -> str:
    expr = expr.strip()
    if len(expr) >= 2 and expr[0] == expr[-1] and expr[0] in "'\"" and "{" in expr:
        expr = expr[1:-1]
    toks = re.findall(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|[^{]+", expr)

    def run(ts: list[str], cur: Any) -> str:
        out, i = "", 0
        while i < len(ts):
            t = ts[i]
            if t.startswith("{range "):
                depth, j = 1, i + 1
                while j < len(ts):
                    if ts[j].startswith("{range "):
                        depth += 1
                    elif ts[j] == "{end}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                if j >= len(ts):
                    raise K8sError("error: error parsing jsonpath " + expr + ", unclosed action")
                for item in evaluate(t[7:-1].strip(), cur):
                    out += run(ts[i + 1:j], item)
                i = j + 1
                continue
            if t == "{end}":
                raise K8sError(f'error: error parsing jsonpath {expr}, unexpected {{end}}')
            if t.startswith("{"):
                body = t[1:-1].strip()
                if len(body) >= 2 and body[0] == body[-1] and body[0] in "\"'":
                    out += _unescape(body[1:-1])
                else:
                    out += " ".join(_fmt_value(v) for v in evaluate(body, cur))
            else:
                out += _unescape(t) if "\\" in t else t
            i += 1
        return out

    def evaluate(path: str, cur: Any) -> list[Any]:
        if path in ("", "@", "."):
            return [cur]
        if path.startswith("$"):
            path = path[1:]
        elif path.startswith("@"):
            path = path[1:]
        return _walk(_parse_steps(path), [cur])

    return run(toks, data)


# --------------------------------------------------------------------------- go-template (a practical subset)

def gotemplate(tpl: str, data: Any, defines: dict | None = None) -> str:
    """`defines` carries named templates between the files of a Helm chart."""
    defines = {} if defines is None else defines
    tpl = tpl.strip()
    if len(tpl) >= 2 and tpl[0] == tpl[-1] and tpl[0] in "'\"" and "{{" in tpl:
        tpl = tpl[1:-1]
    parts = re.split(r"(\{\{-?.*?-?\}\})", tpl, flags=re.S)
    for i, ptxt in enumerate(parts):
        if ptxt.startswith("{{-") and i > 0:
            parts[i - 1] = parts[i - 1].rstrip()
        if ptxt.endswith("-}}") and i + 1 < len(parts):
            parts[i + 1] = parts[i + 1].lstrip()

    def keyword(chunk: str) -> str:
        return chunk[2:-2].strip().strip("-").strip() if chunk.startswith("{{") else ""

    kept, i = [], 0
    while i < len(parts):
        body = keyword(parts[i])
        if not body.startswith("define "):
            kept.append(parts[i])
            i += 1
            continue
        depth, j = 1, i + 1
        while j < len(parts):
            cb = keyword(parts[j])
            if cb.startswith(("range ", "if ", "with ", "define ")):
                depth += 1
            elif cb == "end":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(parts):
            raise K8sError("error: error parsing template: unexpected EOF")
        defines[body[7:].strip().strip('"')] = parts[i + 1:j]
        i = j + 1
    parts = kept

    def include(name: Any, dot: Any) -> str:
        if name not in defines:
            raise K8sError(f'error: error executing template: no template "{name}" associated with template')
        return render(defines[name], dot, {"$": dot})

    def val(expr: str, dot: Any, vars_: dict) -> Any:
        expr = expr.strip()
        if "|" in expr and not (expr.startswith('"') and expr.endswith('"')):
            head, *pipes = [x.strip() for x in re.split(r"\s\|\s", expr)]
            cur = val(head, dot, vars_)
            for fn in pipes:
                name, _, rest = fn.partition(" ")
                arg = val(rest, dot, vars_) if rest else None
                if name == "quote":
                    cur = json.dumps("" if cur is None else str(cur))
                elif name == "default":
                    cur = cur if cur not in (None, "", 0, False, [], {}) else arg
                elif name == "upper":
                    cur = str(cur).upper()
                elif name == "lower":
                    cur = str(cur).lower()
                elif name == "int":
                    cur = int(cur)
                elif name == "toString":
                    cur = str(cur)
                elif name in ("toJson", "toYaml"):
                    cur = json.dumps(cur) if name == "toJson" else yaml_dump(cur)
                elif name in ("nindent", "indent"):
                    pad = " " * int(arg)
                    cur = ("\n" if name == "nindent" else "") + "\n".join(pad + line for line in str(cur).split("\n"))
                elif name == "trimSuffix":
                    cur = str(cur).removesuffix(str(arg))
                elif name == "trunc":
                    cur = str(cur)[:int(arg)]
                else:
                    raise K8sError(f'error: error parsing template: function "{name}" not defined')
            return cur
        if expr in (".", ""):
            return dot
        if expr.startswith("$"):
            name, _, rest = expr.partition(".")
            base = vars_.get(name)
            return get_path(base, rest) if rest else base
        if expr.startswith("."):
            return get_path(dot, expr[1:])
        if len(expr) >= 2 and expr[0] == '"' and expr[-1] == '"':
            return _unescape(expr[1:-1])
        if re.fullmatch(r"-?\d+", expr):
            return int(expr)
        if expr in ("true", "false"):
            return expr == "true"
        if expr == "nil":
            return None
        toks = shlex.split(expr, posix=False)
        fn, args = toks[0], toks[1:]
        vals = [val(a, dot, vars_) for a in args]
        if fn == "include":
            return include(vals[0], vals[1] if len(vals) > 1 else dot).strip("\n")
        if fn == "toYaml":
            return yaml_dump(vals[0])
        if fn == "required":
            if vals[1] in (None, ""):
                raise K8sError(f"error: execution error: {vals[0]}")
            return vals[1]
        if fn == "len":
            return len(vals[0]) if vals[0] is not None else 0
        if fn == "index":
            try:
                return vals[0][vals[1]]
            except (KeyError, IndexError, TypeError):
                return None
        if fn == "printf":
            try:
                return str(vals[0]) % tuple(vals[1:]) if vals[1:] else str(vals[0])
            except (TypeError, ValueError):
                return str(vals[0])
        if fn == "eq":
            return all(vals[0] == v for v in vals[1:])
        if fn == "ne":
            return vals[0] != vals[1]
        if fn == "not":
            return not vals[0]
        if fn == "and":
            return all(vals)
        if fn == "or":
            return any(vals)
        if fn == "lt":
            return vals[0] < vals[1]
        if fn == "gt":
            return vals[0] > vals[1]
        if fn == "print":
            return "".join(str(v) for v in vals)
        if fn == "base64decode":
            return M.unb64(str(vals[0]))
        raise K8sError(f'error: error parsing template {tpl}, template: output:1: function "{fn}" not defined')

    def render(chunks: list[str], dot: Any, vars_: dict) -> str:
        out, i = "", 0
        while i < len(chunks):
            c = chunks[i]
            if not c.startswith("{{"):
                out += c
                i += 1
                continue
            body = c[2:-2].strip().strip("-").strip()
            if body.startswith("/*"):
                i += 1
                continue
            if body.startswith("template "):
                words = body.split()
                out += include(words[1].strip('"'), val(words[2], dot, vars_) if len(words) > 2 else dot)
                i += 1
                continue
            if body.startswith(("range ", "if ", "with ")):
                depth, j, else_at = 1, i + 1, None
                while j < len(chunks):
                    cb = chunks[j][2:-2].strip().strip("-").strip() if chunks[j].startswith("{{") else ""
                    if cb.startswith(("range ", "if ", "with ")):
                        depth += 1
                    elif cb == "end":
                        depth -= 1
                        if depth == 0:
                            break
                    elif cb == "else" and depth == 1:
                        else_at = j
                    j += 1
                if j >= len(chunks):
                    raise K8sError("error: error parsing template: unexpected EOF")
                inner = chunks[i + 1:else_at if else_at else j]
                other = chunks[else_at + 1:j] if else_at else []
                head = body.split(None, 1)
                if head[0] == "range":
                    spec = head[1]
                    m = re.fullmatch(r"(\$\w+)\s*,\s*(\$\w+)\s*:=\s*(.+)", spec)
                    items = val(m.group(3) if m else spec, dot, vars_)
                    seq = items if isinstance(items, list) else (list(items.items()) if isinstance(items, dict) else [])
                    if not seq:
                        out += render(other, dot, vars_)
                    for k, it in enumerate(seq):
                        v2 = dict(vars_)
                        if m:
                            if isinstance(items, dict):
                                v2[m.group(1)], v2[m.group(2)] = it
                            else:
                                v2[m.group(1)], v2[m.group(2)] = k, it
                            out += render(inner, dot, v2)
                        else:
                            out += render(inner, it, v2)
                elif head[0] == "if":
                    out += render(inner if val(head[1], dot, vars_) else other, dot, vars_)
                else:
                    v = val(head[1], dot, vars_)
                    out += render(inner if v else other, v, vars_)
                i = j + 1
                continue
            m = re.fullmatch(r"(\$\w+)\s*:=\s*(.+)", body)
            if m:
                vars_[m.group(1)] = val(m.group(2), dot, vars_)
                i += 1
                continue
            v = val(body, dot, vars_)
            out += _fmt_value(v) if not isinstance(v, (dict, list)) else str(v)
            i += 1
        return out

    return render(parts, data, {"$": data})


# --------------------------------------------------------------------------- custom-columns

def yaml_dump(o: Any) -> str:
    import yaml
    return yaml.safe_dump(o, default_flow_style=False).rstrip("\n")


def custom_columns(spec: str, items: list[dict], no_headers: bool = False) -> str:
    cols = []
    for part in [p for p in re.split(r",(?![^\[]*\])", spec) if p]:
        head, sep, path = part.partition(":")
        if not sep or not path:
            raise K8sError(f'error: unexpected custom-columns spec: {part}, expected <header>:<json-path-expr>')
        cols.append((head, path))
    rows = []
    for o in items:
        row = []
        for _h, path in cols:
            vals = _walk(_parse_steps(path if path.startswith(".") else "." + path), [M.public(o)])
            row.append(",".join(_fmt_value(v) for v in vals) if vals else "<none>")
        rows.append(row)
    H = [h for h, _ in cols]
    txt = D.table(H, rows) if rows else "\t".join(H)
    if no_headers:
        return "\n".join(txt.split("\n")[1:])
    return txt


# --------------------------------------------------------------------------- top

def _kmem(b: int) -> str:
    return f"{max(1, b // (1024 * 1024))}Mi"


def cmd_top(ctx: Any, a: Any) -> None:
    st = ctx.state
    if not a.pos:
        raise K8sError('error: You must specify the type of resource to get. Valid resource types include: pods, nodes')
    if not X.metrics_ready(st):
        raise K8sError("error: Metrics API not available")
    what = a.pos[0].lower()
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    sort = a.get("--sort-by")
    if what in ("pod", "pods", "po"):
        pods = [p for p in (M.listing(st, "Pod") if a.has("-A", "--all-namespaces") else M.listing(st, "Pod", ns)) if C.pod_ready(p) or (p.get("status") or {}).get("phase") == "Running"]
        if len(a.pos) > 1:
            pods = [p for p in pods if M.name_of(p) in a.pos[1:]]
            if not pods:
                raise K8sError(f'Error from server (NotFound): podmetrics.metrics.k8s.io "{a.pos[1]}" not found')
        sel = a.get("-l", "--selector")
        if sel:
            parsed = M.parse_label_selector(sel)
            pods = [p for p in pods if M.label_selector_match(parsed, M.labels_of(p))]
        if not pods:
            ctx.out.say(f"No resources found in {ns} namespace.")
            return
        rows = []
        for p in pods:
            cpu, mem = X.pod_usage(st, p)
            n_c = max(1, len(p["spec"].get("containers") or [1]))
            if a.has("--containers"):
                for c in p["spec"].get("containers") or []:
                    rows.append(([M.ns_of(p)] if a.has("-A", "--all-namespaces") else []) + [M.name_of(p), c["name"], f"{cpu // n_c}m", _kmem(mem // n_c)])
            else:
                rows.append(([M.ns_of(p)] if a.has("-A", "--all-namespaces") else []) + [M.name_of(p), f"{cpu}m", _kmem(mem)])
        head = (["NAMESPACE"] if a.has("-A", "--all-namespaces") else []) + (["POD", "NAME", "CPU(cores)", "MEMORY(bytes)"] if a.has("--containers") else ["NAME", "CPU(cores)", "MEMORY(bytes)"])
        if sort in ("cpu", "memory"):
            idx = len(head) - (2 if sort == "cpu" else 1)
            rows.sort(key=lambda r: -int(re.sub(r"\D", "", r[idx]) or 0))
        ctx.out.say(D.table(head, rows))
        return
    if what in ("node", "nodes", "no"):
        nodes = M.listing(st, "Node")
        if len(a.pos) > 1:
            nodes = [n for n in nodes if M.name_of(n) in a.pos[1:]]
        rows = []
        for n in nodes:
            cpu, mem = X.node_usage_metrics(st, n)
            acpu, amem, _ = C._node_alloc(n)
            rows.append([M.name_of(n), f"{cpu}m", f"{cpu * 100 // max(1, acpu)}%", _kmem(mem), f"{mem * 100 // max(1, amem)}%"])
        ctx.out.say(D.table(["NAME", "CPU(cores)", "CPU%", "MEMORY(bytes)", "MEMORY%"], rows))
        return
    raise K8sError(f'error: unknown command "{what}" for "kubectl top"')


# --------------------------------------------------------------------------- diff

def cmd_diff(ctx: Any, a: Any, read_manifest) -> None:
    files = a.all("-f", "--filename")
    if not files and not a.get("-k", "--kustomize"):
        raise K8sError("error: must specify one of -f and -k")
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    docs = read_manifest(ctx, a, files)
    scratch = copy.deepcopy(ctx.state)
    scratch["audit"] = []
    chunks = []
    for fname, doc in docs:
        kind = doc.get("kind")
        if kind not in M.KINDS:
            raise K8sError(f'error: no matches for kind "{kind}" in version "{doc.get("apiVersion")}"')
        md = doc.get("metadata") or {}
        dns = md.get("namespace") or ns
        live = M.get(ctx.state, kind, dns if M.namespaced(kind) else "", md.get("name", ""))
        before = M.dump_yaml(_clean(live)) if live is not None else ""
        try:
            _verb, obj = A.apply(scratch, doc, ns, fname)
        except K8sError as exc:
            raise K8sError(str(exc)) from None
        after = M.dump_yaml(_clean(obj))
        if before == after:
            continue
        group = M.GROUP.get(kind, "") or "core"
        api = M.KINDS[kind][1].split("/")[-1]
        name = f"{group}.{api}.{kind}.{dns}.{md.get('name')}" if M.namespaced(kind) else f"{group}.{api}.{kind}.{md.get('name')}"
        diff = list(difflib.unified_diff(before.splitlines(), after.splitlines(), f"/tmp/LIVE-4012/{name}", f"/tmp/MERGED-7733/{name}", lineterm="", n=3))
        if diff:
            diff[0] += "\t2026-10-20 09:00:00.000000000 +0000"
            diff[1] += "\t2026-10-20 09:00:01.000000000 +0000"
            chunks.append(f"diff -u -N /tmp/LIVE-4012/{name} /tmp/MERGED-7733/{name}\n" + "\n".join(diff))
    if chunks:
        ctx.out.fail("\n".join(chunks), 1)


def _clean(o: dict | None) -> dict:
    if o is None:
        return {}
    pub = M.public(o)
    pub.pop("status", None)
    md = pub.get("metadata") or {}
    for k in ("uid", "resourceVersion", "creationTimestamp", "generation", "managedFields"):
        md.pop(k, None)
    (md.get("annotations") or {}).pop(A.LAST_APPLIED, None)
    if "annotations" in md and not md["annotations"]:
        md.pop("annotations")
    return pub


# --------------------------------------------------------------------------- autoscale / create job, cronjob, ingress, pdb

def cmd_autoscale(ctx: Any, a: Any, create_one, join_target) -> None:
    ns = a.get("-n", "--namespace", default=ctx.ns) or "default"
    rest = join_target(a.pos)
    if not rest:
        raise K8sError("error: required resource not specified")
    kind_word, _, name = rest[0].partition("/")
    kind = M.resolve_kind(kind_word) if "/" in rest[0] else "Deployment"
    name = name if "/" in rest[0] else rest[0]
    if kind not in ("Deployment", "StatefulSet", "ReplicaSet"):
        raise K8sError(f"error: cannot autoscale a {kind}: no kind \"{kind}\" is registered for scale")
    if M.get(ctx.state, kind, ns, name) is None:
        raise K8sError(f'Error from server (NotFound): {kind.lower()}s.apps "{name}" not found')
    mx = a.get("--max")
    if mx is None:
        raise K8sError('error: required flag(s) "max" not set')
    mn = int(a.get("--min", default="1"))
    metrics = []
    if a.get("--cpu-percent"):
        metrics = [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": int(a.get("--cpu-percent"))}}}]
    doc = {"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": {"name": a.get("--name", default=name), "namespace": ns},
           "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": kind, "name": name}, "minReplicas": mn, "maxReplicas": int(mx), **({"metrics": metrics} if metrics else {})}}
    create_one(ctx, doc, ns, a.get("--dry-run") in ("client", "server", "true"), a)
    if not ctx.out.lines[-1].endswith("(dry run)") and "\n" not in ctx.out.lines[-1] and ctx.out.lines[-1].endswith(" created"):
        ctx.out.lines[-1] = ctx.out.lines[-1].replace(" created", " autoscaled")


def build_create(ctx: Any, a: Any, what: str, ns: str) -> dict | None:
    """Documents for `kubectl create job|cronjob|ingress|pdb|priorityclass`. None when `what` is not one of those."""
    after = list(a.after)
    name = a.pos[1] if len(a.pos) > 1 else ""
    if what == "job":
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        src = a.get("--from")
        if src:
            kw, _, cj_name = src.partition("/")
            if M.resolve_kind(kw) != "CronJob":
                raise K8sError(f'error: unknown object type {kw}')
            cj = M.get(ctx.state, "CronJob", ns, cj_name)
            if cj is None:
                raise K8sError(f'Error from server (NotFound): cronjobs.batch "{cj_name}" not found')
            jt = copy.deepcopy(cj["spec"]["jobTemplate"])
            doc = {"apiVersion": "batch/v1", "kind": "Job",
                   "metadata": {"name": name, "namespace": ns, "annotations": {**((jt.get("metadata") or {}).get("annotations") or {}), "cronjob.kubernetes.io/instantiate": "manual"},
                                "labels": dict((jt.get("metadata") or {}).get("labels") or {}),
                                "ownerReferences": [{"apiVersion": "batch/v1", "kind": "CronJob", "name": cj_name, "uid": cj["metadata"]["uid"], "controller": True, "blockOwnerDeletion": True}]},
                   "spec": jt.get("spec") or {}}
            return doc
        image = a.get("--image")
        if not image:
            raise K8sError('error: required flag(s) "image" not set')
        c: dict = {"name": name, "image": image}
        if after:
            c["command"] = after
        return {"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": name, "namespace": ns},
                "spec": {"template": {"spec": {"containers": [c], "restartPolicy": "Never"}}}}
    if what == "cronjob":
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        image, sched = a.get("--image"), a.get("--schedule")
        if not image:
            raise K8sError('error: required flag(s) "image" not set')
        if not sched:
            raise K8sError('error: required flag(s) "schedule" not set')
        c = {"name": name, "image": image}
        if after:
            c["command"] = after
        return {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": {"name": name, "namespace": ns},
                "spec": {"schedule": sched, "jobTemplate": {"spec": {"template": {"spec": {"containers": [c], "restartPolicy": a.get("--restart", default="OnFailure")}}}}}}
    if what in ("ingress", "ing"):
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        rules: dict[str, list] = {}
        tls = []
        for r in a.all("--rule"):
            m = re.fullmatch(r"([^/=]*)(/[^=]*)?=([\w.-]+):([\w.-]+)(?:,tls(?:=([\w.-]+))?)?", r)
            if not m:
                raise K8sError(f'error: rule "{r}" must be of the form host/path=service:port[,tls=secret]')
            host, path, svc, port, tsec = m.groups()
            ptype = "Prefix"
            path = path or "/"
            if path.endswith("*"):
                path = path[:-1]
            else:
                ptype = "Exact"
            rules.setdefault(host, []).append({"path": path, "pathType": ptype, "backend": {"service": {"name": svc, "port": ({"number": int(port)} if port.isdigit() else {"name": port})}}})
            if ",tls" in r:
                tls.append({"hosts": [host], **({"secretName": tsec} if tsec else {})})
        spec: dict = {"rules": [{"host": h, "http": {"paths": ps}} for h, ps in rules.items()]}
        if a.get("--class"):
            spec["ingressClassName"] = a.get("--class")
        if tls:
            spec["tls"] = tls
        return {"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": {"name": name, "namespace": ns}, "spec": spec}
    if what in ("priorityclass", "pc"):
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        value = a.get("--value") or "0"
        if not value.lstrip("-").isdigit():
            raise K8sError(f'error: invalid argument "{value}" for "--value" flag')
        doc = {"apiVersion": "scheduling.k8s.io/v1", "kind": "PriorityClass", "metadata": {"name": name},
               "value": int(value), "preemptionPolicy": a.get("--preemption-policy") or "PreemptLowerPriority"}
        if a.has("--global-default") or a.get("--global-default") == "true":
            doc["globalDefault"] = True
        if a.get("--description"):
            doc["description"] = a.get("--description")
        return doc
    if what == "pdb":
        if not name:
            raise K8sError("error: exactly one NAME is required, got 0")
        sel = a.get("--selector")
        if not sel:
            raise K8sError('error: required flag(s) "selector" not set')
        ml = {}
        for part in sel.split(","):
            k, _, v = part.partition("=")
            ml[k] = v
        spec = {"selector": {"matchLabels": ml}}
        if a.get("--min-available") is not None:
            v = a.get("--min-available")
            spec["minAvailable"] = int(v) if v.isdigit() else v
        elif a.get("--max-unavailable") is not None:
            v = a.get("--max-unavailable")
            spec["maxUnavailable"] = int(v) if v.isdigit() else v
        else:
            raise K8sError("error: one of min-available or max-unavailable must be specified")
        return {"apiVersion": "policy/v1", "kind": "PodDisruptionBudget", "metadata": {"name": name, "namespace": ns}, "spec": spec}
    return None


def client_dry_yaml(doc: dict) -> dict:
    """What `--dry-run=client -o yaml` prints: the object as built, with kubectl's `creationTimestamp: null` / `status: {}` quirks."""
    d = copy.deepcopy(doc)
    d.setdefault("metadata", {})["creationTimestamp"] = None
    kind = d.get("kind")

    def fix_pod_spec(spec: dict) -> None:
        for c in spec.get("containers") or []:
            c.setdefault("resources", {})

    if kind == "Deployment":
        d["spec"].setdefault("strategy", {})
        d["spec"]["template"].setdefault("metadata", {})["creationTimestamp"] = None
        fix_pod_spec(d["spec"]["template"]["spec"])
    elif kind == "Pod":
        fix_pod_spec(d["spec"])
        d["spec"].setdefault("dnsPolicy", "ClusterFirst")
        d["spec"].setdefault("restartPolicy", "Always")
    elif kind == "Job":
        d["spec"]["template"].setdefault("metadata", {})["creationTimestamp"] = None
        fix_pod_spec(d["spec"]["template"]["spec"])
    elif kind == "CronJob":
        d["spec"]["jobTemplate"].setdefault("metadata", {})["creationTimestamp"] = None
        d["spec"]["jobTemplate"]["spec"]["template"].setdefault("metadata", {})["creationTimestamp"] = None
        fix_pod_spec(d["spec"]["jobTemplate"]["spec"]["template"]["spec"])
    if kind in ("Deployment", "Pod", "Job", "CronJob", "Service", "Ingress", "HorizontalPodAutoscaler", "StatefulSet", "DaemonSet", "PodDisruptionBudget", "Namespace",
                "PersistentVolumeClaim", "ResourceQuota"):
        d["status"] = {} if kind != "Service" else {"loadBalancer": {}}
    return d


def dump_sorted(d: Any) -> str:
    import yaml
    return yaml.dump(M.public(d), Dumper=M._LiteralDumper, sort_keys=True, default_flow_style=False, width=1000).rstrip("\n")


# --------------------------------------------------------------------------- auth can-i --list / whoami

def auth_list(ctx: Any, a: Any, ns: str) -> None:
    user = a.get("--as", default="kubernetes-admin")
    st = ctx.state
    rules: list[dict] = []
    if user in N.CLUSTER_ADMINS or user == "system:masters":
        rules = [{"resources": ["*.*"], "verbs": ["*"]}, {"nonResourceURLs": ["*"], "verbs": ["*"]}]
    else:
        for crb in M.listing(st, "ClusterRoleBinding"):
            if any(N._subject_matches(s, user, None) for s in crb.get("subjects") or []):
                role = M.get(st, "ClusterRole", "", (crb.get("roleRef") or {}).get("name", ""))
                rules += list((role or {}).get("rules") or [])
        for rb in M.listing(st, "RoleBinding", ns):
            if any(N._subject_matches(s, user, ns) for s in rb.get("subjects") or []):
                ref = rb.get("roleRef") or {}
                role = M.get(st, "Role", ns, ref.get("name", "")) if ref.get("kind") == "Role" else M.get(st, "ClusterRole", "", ref.get("name", ""))
                rules += list((role or {}).get("rules") or [])
    rows = [["selfsubjectreviews.authentication.k8s.io", "[]", "[]", "[create]"], ["selfsubjectaccessreviews.authorization.k8s.io", "[]", "[]", "[create]"]]
    for r in rules:
        res = r.get("resources") or []
        grp = [g for g in r.get("apiGroups") or [] if g]
        for x in res:
            rows.append([x + (f".{grp[0]}" if grp and "." not in x and grp[0] != "*" else ""), "[]", "[" + " ".join(r.get("resourceNames") or []) + "]", "[" + " ".join(r.get("verbs") or []) + "]"])
        for u in r.get("nonResourceURLs") or []:
            rows.append(["", f"[{u}]", "[]", "[" + " ".join(r.get("verbs") or []) + "]"])
    ctx.out.say(D.table(["Resources", "Non-Resource URLs", "Resource Names", "Verbs"], rows))


def auth_whoami(ctx: Any, a: Any) -> None:
    user = a.get("--as")
    if user and user.startswith("system:serviceaccount:"):
        _, _, ns, name = user.split(":", 3)
        ctx.out.say(D.table(["ATTRIBUTE", "VALUE"], [["Username", user], ["Groups", f"[system:serviceaccounts system:serviceaccounts:{ns} system:authenticated]"]]))
    else:
        ctx.out.say(D.table(["ATTRIBUTE", "VALUE"], [["Username", user or "kubernetes-admin"], ["Groups", "[system:masters system:authenticated]" if not user else "[system:authenticated]"]]))


# --------------------------------------------------------------------------- explain (field reference for the kinds the labs use)

_T = {
    "pod": ("Pod", "v1", "Pod is a collection of containers that can run on a host. This resource is created by clients and scheduled onto hosts.", {
        "spec": ("PodSpec", "Specification of the desired behavior of the pod.", {
            "containers": ("[]Container", "List of containers belonging to the pod. Containers cannot currently be added or removed. There must be at least one container in a Pod. Cannot be updated.", {
                "name": ("string", "Name of the container specified as a DNS_LABEL. Each container in a pod must have a unique name (DNS_LABEL). Cannot be updated.", {}),
                "image": ("string", "Container image name. More info: https://kubernetes.io/docs/concepts/containers/images", {}),
                "command": ("[]string", "Entrypoint array. Not executed within a shell. The container image's ENTRYPOINT is used if this is not provided.", {}),
                "args": ("[]string", "Arguments to the entrypoint. The container image's CMD is used if this is not provided.", {}),
                "env": ("[]EnvVar", "List of environment variables to set in the container. Cannot be updated.", {}),
                "envFrom": ("[]EnvFromSource", "List of sources to populate environment variables in the container.", {}),
                "ports": ("[]ContainerPort", "List of ports to expose from the container. Not specifying a port here DOES NOT prevent that port from being exposed.", {}),
                "resources": ("ResourceRequirements", "Compute Resources required by this container. Cannot be updated.", {
                    "limits": ("map[string]Quantity", "Limits describes the maximum amount of compute resources allowed.", {}),
                    "requests": ("map[string]Quantity", "Requests describes the minimum amount of compute resources required. If Requests is omitted for a container, it defaults to Limits if that is explicitly specified, otherwise to an implementation-defined value.", {})}),
                "livenessProbe": ("Probe", "Periodic probe of container liveness. Container will be restarted if the probe fails. Cannot be updated.", {
                    "httpGet": ("HTTPGetAction", "HTTPGet specifies the http request to perform.", {}),
                    "initialDelaySeconds": ("integer", "Number of seconds after the container has started before liveness probes are initiated.", {}),
                    "periodSeconds": ("integer", "How often (in seconds) to perform the probe. Default to 10 seconds. Minimum value is 1.", {}),
                    "failureThreshold": ("integer", "Minimum consecutive failures for the probe to be considered failed after having succeeded. Defaults to 3. Minimum value is 1.", {})}),
                "readinessProbe": ("Probe", "Periodic probe of container service readiness. Container will be removed from service endpoints if the probe fails. Cannot be updated.", {}),
                "startupProbe": ("Probe", "StartupProbe indicates that the Pod has successfully initialized. If specified, no other probes are executed until this completes successfully.", {}),
                "volumeMounts": ("[]VolumeMount", "Pod volumes to mount into the container's filesystem. Cannot be updated.", {}),
                "imagePullPolicy": ("string", "Image pull policy. One of Always, Never, IfNotPresent. Defaults to Always if :latest tag is specified, or IfNotPresent otherwise.", {}),
                "securityContext": ("SecurityContext", "SecurityContext defines the security options the container should be run with.", {})}),
            "initContainers": ("[]Container", "List of initialization containers belonging to the pod. Init containers are executed in order prior to containers being started.", {}),
            "restartPolicy": ("string", "Restart policy for all containers within the pod. One of Always, OnFailure, Never. Default to Always.", {}),
            "nodeSelector": ("map[string]string", "NodeSelector is a selector which must be true for the pod to fit on a node.", {}),
            "tolerations": ("[]Toleration", "If specified, the pod's tolerations.", {}),
            "affinity": ("Affinity", "If specified, the pod's scheduling constraints.", {}),
            "serviceAccountName": ("string", "ServiceAccountName is the name of the ServiceAccount to use to run this pod.", {}),
            "volumes": ("[]Volume", "List of volumes that can be mounted by containers belonging to the pod.", {}),
            "imagePullSecrets": ("[]LocalObjectReference", "ImagePullSecrets is an optional list of references to secrets in the same namespace to use for pulling any of the images used by this PodSpec.", {})})}),
    "deployment": ("Deployment", "apps/v1", "Deployment enables declarative updates for Pods and ReplicaSets.", {
        "spec": ("DeploymentSpec", "Specification of the desired behavior of the Deployment.", {
            "replicas": ("integer", "Number of desired pods. This is a pointer to distinguish between explicit zero and not specified. Defaults to 1.", {}),
            "selector": ("LabelSelector", "Label selector for pods. Existing ReplicaSets whose pods are selected by this will be the ones affected by this deployment. It must match the pod template's labels.", {}),
            "template": ("PodTemplateSpec", "Template describes the pods that will be created.", {}),
            "strategy": ("DeploymentStrategy", "The deployment strategy to use to replace existing pods with new ones.", {
                "type": ("string", "Type of deployment. Can be \"Recreate\" or \"RollingUpdate\". Default is RollingUpdate.", {}),
                "rollingUpdate": ("RollingUpdateDeployment", "Rolling update config params. Present only if DeploymentStrategyType = RollingUpdate.", {
                    "maxSurge": ("IntOrString", "The maximum number of pods that can be scheduled above the desired number of pods. Defaults to 25%.", {}),
                    "maxUnavailable": ("IntOrString", "The maximum number of pods that can be unavailable during the update. Defaults to 25%.", {})})}),
            "revisionHistoryLimit": ("integer", "The number of old ReplicaSets to retain to allow rollback. Defaults to 10.", {}),
            "progressDeadlineSeconds": ("integer", "The maximum time in seconds for a deployment to make progress before it is considered to be failed. Defaults to 600s.", {}),
            "minReadySeconds": ("integer", "Minimum number of seconds for which a newly created pod should be ready without any of its container crashing, for it to be considered available.", {}),
            "paused": ("boolean", "Indicates that the deployment is paused.", {})})}),
    "service": ("Service", "v1", "Service is a named abstraction of software service (for example, mysql) consisting of local port that the proxy listens on, and the selector that determines which pods will answer requests sent through the proxy.", {
        "spec": ("ServiceSpec", "Spec defines the behavior of a service.", {
            "selector": ("map[string]string", "Route service traffic to pods with label keys and values matching this selector. If empty or not present, the service is assumed to have an external process managing its endpoints.", {}),
            "ports": ("[]ServicePort", "The list of ports that are exposed by this service.", {
                "port": ("integer", "The port that will be exposed by this service.", {}),
                "targetPort": ("IntOrString", "Number or name of the port to access on the pods targeted by the service.", {}),
                "protocol": ("string", "The IP protocol for this port. Supports \"TCP\", \"UDP\", and \"SCTP\". Default is TCP.", {}),
                "name": ("string", "The name of this port within the service. This must be a DNS_LABEL.", {})}),
            "type": ("string", "type determines how the Service is exposed. Defaults to ClusterIP. Valid options are ExternalName, ClusterIP, NodePort, and LoadBalancer.", {}),
            "clusterIP": ("string", "clusterIP is the IP address of the service. Set to \"None\" to make a headless service.", {})})}),
    "statefulset": ("StatefulSet", "apps/v1", "StatefulSet represents a set of pods with consistent identities.", {
        "spec": ("StatefulSetSpec", "Spec defines the desired identities of pods in this set.", {
            "serviceName": ("string", "serviceName is the name of the service that governs this StatefulSet. This service must exist before the StatefulSet, and is responsible for the network identity of the set.", {}),
            "replicas": ("integer", "replicas is the desired number of replicas of the given Template. Defaults to 1.", {}),
            "podManagementPolicy": ("string", "podManagementPolicy controls how pods are created during initial scale up, when replacing pods on nodes, or when scaling down. The default policy is OrderedReady.", {}),
            "volumeClaimTemplates": ("[]PersistentVolumeClaim", "volumeClaimTemplates is a list of claims that pods are allowed to reference. The StatefulSet controller is responsible for mapping network identities to claims in a way that maintains the identity of a pod.", {}),
            "updateStrategy": ("StatefulSetUpdateStrategy", "updateStrategy indicates the StatefulSetUpdateStrategy that will be employed to update Pods in the StatefulSet when a revision is made to Template.", {})})}),
    "job": ("Job", "batch/v1", "Job represents the configuration of a single job.", {
        "spec": ("JobSpec", "Specification of the desired behavior of a job.", {
            "backoffLimit": ("integer", "Specifies the number of retries before marking this job failed. Defaults to 6.", {}),
            "completions": ("integer", "Specifies the desired number of successfully finished pods the job should be run with.", {}),
            "parallelism": ("integer", "Specifies the maximum desired number of pods the job should run at any given time.", {}),
            "activeDeadlineSeconds": ("integer", "Specifies the duration in seconds relative to the startTime that the job may be continuously active before the system tries to terminate it.", {}),
            "ttlSecondsAfterFinished": ("integer", "ttlSecondsAfterFinished limits the lifetime of a Job that has finished execution.", {}),
            "template": ("PodTemplateSpec", "Describes the pod that will be created when executing a job. The only allowed template.spec.restartPolicy values are \"Never\" or \"OnFailure\".", {})})}),
    "cronjob": ("CronJob", "batch/v1", "CronJob represents the configuration of a single cron job.", {
        "spec": ("CronJobSpec", "Specification of the desired behavior of a cron job, including the schedule.", {
            "schedule": ("string", "The schedule in Cron format, see https://en.wikipedia.org/wiki/Cron.", {}),
            "suspend": ("boolean", "This flag tells the controller to suspend subsequent executions, it does not apply to already started executions. Defaults to false.", {}),
            "concurrencyPolicy": ("string", "Specifies how to treat concurrent executions of a Job. Valid values are: \"Allow\" (default), \"Forbid\", \"Replace\".", {}),
            "startingDeadlineSeconds": ("integer", "Optional deadline in seconds for starting the job if it misses scheduled time for any reason.", {}),
            "successfulJobsHistoryLimit": ("integer", "The number of successful finished jobs to retain. Value must be non-negative integer. Defaults to 3.", {}),
            "failedJobsHistoryLimit": ("integer", "The number of failed finished jobs to retain. Value must be non-negative integer. Defaults to 1.", {}),
            "jobTemplate": ("JobTemplateSpec", "Specifies the job that will be created when executing a CronJob.", {})})}),
    "horizontalpodautoscaler": ("HorizontalPodAutoscaler", "autoscaling/v2", "HorizontalPodAutoscaler is the configuration for a horizontal pod autoscaler, which automatically manages the replica count of any resource implementing the scale subresource based on the metrics specified.", {
        "spec": ("HorizontalPodAutoscalerSpec", "spec is the specification for the behaviour of the autoscaler.", {
            "scaleTargetRef": ("CrossVersionObjectReference", "scaleTargetRef points to the target resource to scale, and is used to the pods for which metrics should be collected, as well as to actually change the replica count.", {}),
            "minReplicas": ("integer", "minReplicas is the lower limit for the number of replicas to which the autoscaler can scale down. It defaults to 1 pod.", {}),
            "maxReplicas": ("integer", "maxReplicas is the upper limit for the number of replicas to which the autoscaler can scale up. It cannot be less that minReplicas.", {}),
            "metrics": ("[]MetricSpec", "metrics contains the specifications for which to use to calculate the desired replica count (the maximum replica count across all metrics will be used).", {})})}),
    "ingress": ("Ingress", "networking.k8s.io/v1", "Ingress is a collection of rules that allow inbound connections to reach the endpoints defined by a backend.", {
        "spec": ("IngressSpec", "spec is the desired state of the Ingress.", {
            "ingressClassName": ("string", "ingressClassName is the name of an IngressClass cluster resource. Ingress controller implementations use this field to know whether they should be serving this Ingress resource.", {}),
            "rules": ("[]IngressRule", "rules is a list of host rules used to configure the Ingress. If unspecified, or no rule matches, all traffic is sent to the default backend.", {}),
            "tls": ("[]IngressTLS", "tls represents the TLS configuration. Currently the Ingress only supports a single TLS port, 443.", {})})}),
    "networkpolicy": ("NetworkPolicy", "networking.k8s.io/v1", "NetworkPolicy describes what network traffic is allowed for a set of Pods.", {
        "spec": ("NetworkPolicySpec", "spec represents the specification of the desired behavior for this NetworkPolicy.", {
            "podSelector": ("LabelSelector", "podSelector selects the pods to which this NetworkPolicy object applies. An empty podSelector matches all pods in this namespace.", {}),
            "policyTypes": ("[]string", "policyTypes is a list of rule types that the NetworkPolicy relates to. Valid options are [\"Ingress\"], [\"Egress\"], or [\"Ingress\", \"Egress\"].", {}),
            "ingress": ("[]NetworkPolicyIngressRule", "ingress is a list of ingress rules to be applied to the selected pods.", {}),
            "egress": ("[]NetworkPolicyEgressRule", "egress is a list of egress rules to be applied to the selected pods.", {})})}),
    "persistentvolumeclaim": ("PersistentVolumeClaim", "v1", "PersistentVolumeClaim is a user's request for and claim to a persistent volume", {
        "spec": ("PersistentVolumeClaimSpec", "spec defines the desired characteristics of a volume requested by a pod author.", {
            "storageClassName": ("string", "storageClassName is the name of the StorageClass required by the claim.", {}),
            "accessModes": ("[]string", "accessModes contains the desired access modes the volume should have.", {}),
            "resources": ("VolumeResourceRequirements", "resources represents the minimum resources the volume should have.", {})})}),
    "poddisruptionbudget": ("PodDisruptionBudget", "policy/v1", "PodDisruptionBudget is an object to define the max disruption that can be caused to a collection of pods", {
        "spec": ("PodDisruptionBudgetSpec", "Specification of the desired behavior of the PodDisruptionBudget.", {
            "minAvailable": ("IntOrString", "An eviction is allowed if at least \"minAvailable\" pods selected by \"selector\" will still be available after the eviction.", {}),
            "maxUnavailable": ("IntOrString", "An eviction is allowed if at most \"maxUnavailable\" pods selected by \"selector\" are unavailable after the eviction.", {}),
            "selector": ("LabelSelector", "Label query over pods whose evictions are managed by the disruption budget.", {})})}),
    "limitrange": ("LimitRange", "v1", "LimitRange sets resource usage limits for each kind of resource in a Namespace.", {
        "spec": ("LimitRangeSpec", "Spec defines the limits enforced.", {
            "limits": ("[]LimitRangeItem", "Limits is the list of LimitRangeItem objects that are enforced.", {})})}),
    "resourcequota": ("ResourceQuota", "v1", "ResourceQuota sets aggregate quota restrictions enforced per namespace", {
        "spec": ("ResourceQuotaSpec", "Spec defines the desired quota.", {
            "hard": ("map[string]Quantity", "hard is the set of desired hard limits for each named resource.", {})})}),
}
_ALIAS = {"po": "pod", "pods": "pod", "deploy": "deployment", "deployments": "deployment", "svc": "service", "services": "service", "sts": "statefulset",
          "statefulsets": "statefulset", "jobs": "job", "cj": "cronjob", "cronjobs": "cronjob", "hpa": "horizontalpodautoscaler",
          "horizontalpodautoscalers": "horizontalpodautoscaler", "ing": "ingress", "ingresses": "ingress", "netpol": "networkpolicy", "networkpolicies": "networkpolicy",
          "pvc": "persistentvolumeclaim", "persistentvolumeclaims": "persistentvolumeclaim", "pdb": "poddisruptionbudget", "poddisruptionbudgets": "poddisruptionbudget",
          "limits": "limitrange", "limitranges": "limitrange", "quota": "resourcequota", "resourcequotas": "resourcequota"}


def _wrap(text: str, indent: int, width: int = 78) -> str:
    pad = " " * indent
    import textwrap
    return "\n".join(textwrap.wrap(text, width=width - indent, initial_indent=pad, subsequent_indent=pad)) or pad


def cmd_explain(ctx: Any, a: Any) -> None:
    if not a.pos:
        raise K8sError("error: You must specify the type of resource to explain. Use \"kubectl api-resources\" for a complete list of supported resources.")
    parts = a.pos[0].split(".")
    root = _ALIAS.get(parts[0].lower(), parts[0].lower())
    if root not in _T:
        if M.resolve_kind(parts[0]):
            raise K8sError(f'error: this lab terminal has no field reference for "{parts[0]}"; it covers: {", ".join(sorted(_T))}')
        raise K8sError(f'error: the server doesn\'t have a resource type "{parts[0]}"')
    kind, ver, desc, fields = _T[root]
    path = parts[1:]
    cur_t, cur_desc, cur_fields = kind, desc, fields
    for p in path:
        if p not in cur_fields:
            raise K8sError(f'error: field "{p}" does not exist')
        cur_t, cur_desc, cur_fields = cur_fields[p]
    lines = [f"KIND:       {kind}", f"VERSION:    {ver}", ""]
    if path:
        lines.append(f"FIELD: {path[-1]} <{cur_t}>")
        lines.append("")
    lines += ["DESCRIPTION:", _wrap(cur_desc, 4)]
    if cur_fields:
        lines += ["", "FIELDS:"]
        for k, (t, d, _) in cur_fields.items():
            lines += [f"  {k}\t<{t}>", _wrap(d, 4)]
    elif not path:
        lines += ["", "FIELDS:", "  apiVersion\t<string>", "  kind\t<string>", "  metadata\t<ObjectMeta>"]
    ctx.out.say("\n".join(lines))


# --------------------------------------------------------------------------- raw API paths (`kubectl get --raw`)

def get_raw(ctx: Any, path: str) -> str:
    st = ctx.state
    base = path.split("?")[0]
    if base in ("/healthz", "/livez", "/readyz"):
        if "verbose" in path:
            return f"[+]ping ok\n[+]log ok\n[+]etcd ok\n[+]poststarthook/start-kube-apiserver-admission-initializer ok\n{base[1:]} check passed"
        return "ok"
    if base == "/version":
        version = st.get("cluster_version") or M.SERVER_VERSION
        return json.dumps({"major": "1", "minor": version.split(".")[1], "gitVersion": version, "platform": "linux/amd64"}, indent=2)
    if base == "/api":
        return json.dumps({"kind": "APIVersions", "versions": ["v1"]})
    m = re.fullmatch(r"/api/v1/(namespaces/([\w-]+)/)?(\w+)(?:/([\w.-]+))?", base)
    if m:
        ns, plural, name = m.group(2), m.group(3), m.group(4)
        kind = M.PLURAL.get(plural)
        if kind and M.KINDS[kind][1] == "v1":
            items = [M.public(o) for o in M.listing(st, kind, ns)]
            if name:
                hit = [o for o in items if o["metadata"]["name"] == name]
                if not hit:
                    raise K8sError(f'Error from server (NotFound): {plural} "{name}" not found')
                return json.dumps(hit[0], indent=2)
            return json.dumps({"kind": kind + "List", "apiVersion": "v1", "items": items}, indent=2)
    raise K8sError(f'Error from server (NotFound): the server could not find the requested resource')


# --------------------------------------------------------------------------- the node shell used by ssh <node> <cmd>

def node_shell(ctx: Any, node: dict, target: str, cmd: list[str]) -> bool:
    """Disk-related host commands. Returns True when handled."""
    disk = X.host_disk(node)
    if disk is None:
        return False
    prog, args = cmd[0], cmd[1:]
    items = disk["items"]
    size = float(disk["size_gb"])

    def used() -> float:
        return X.disk_used_gb(disk)

    def refresh() -> None:
        C.reconcile(ctx.state)

    if prog == "df":
        u = used()
        ctx.out.say(f"Filesystem      Size  Used Avail Use% Mounted on\n/dev/sda1       {int(size)}G  {int(u)}G  {int(size - u)}G  {int(round(100 * u / size))}% /")
        return True
    if prog == "du":
        paths = [x for x in args if x.startswith("/")] or ["/var"]
        out_rows = []
        for tp in paths:
            glob = tp.endswith("*")
            base = tp.rstrip("*").rstrip("/") or "/"
            hits = {p: gb for p, gb in items.items() if p == base or p.startswith(base + "/")}
            if not hits:
                out_rows.append(f"du: cannot access '{tp}': No such file or directory")
                continue
            if glob:
                kids: dict[str, float] = {}
                for p, gb in hits.items():
                    rel = p[len(base) + 1:].split("/")[0] if p != base else ""
                    kids[f"{base}/{rel}" if rel else base] = kids.get(f"{base}/{rel}" if rel else base, 0) + gb
                out_rows += [f"{gb:g}G\t{k}" for k, gb in sorted(kids.items())]
            else:
                out_rows.append(f"{sum(hits.values()):g}G\t{base}")
        ctx.out.say("\n".join(out_rows))
        return True
    if prog == "ls":
        d = next((x for x in args if x.startswith("/")), "/")
        names = sorted({p[len(d.rstrip("/")) + 1:].split("/")[0] for p in items if p.startswith(d.rstrip("/") + "/")})
        if d in ("/", ""):
            names = sorted({p.split("/")[1] for p in items})
        ctx.out.say("\n".join(names) if names else f"ls: cannot access '{d}': No such file or directory")
        return True
    if prog == "journalctl" and any(x.startswith("--disk-usage") for x in args):
        j = items.get("/var/log/journal", 0)
        ctx.out.say(f"Archived and active journals take up {j:g}G in the file system.")
        return True
    if prog == "journalctl" and any(x.startswith("--vacuum") for x in args):
        spec = next(x for x in args if x.startswith("--vacuum"))
        m = re.fullmatch(r"--vacuum-size=(\d+)([MG])", spec)
        if "/var/log/journal" in items and m:
            keep = int(m.group(1)) / (1024.0 if m.group(2) == "M" else 1.0)
            freed = max(0.0, items["/var/log/journal"] - keep)
            items["/var/log/journal"] = min(items["/var/log/journal"], keep)
            ctx.out.say(f"Vacuuming done, freed {freed:g}G of archived journals from /var/log/journal.")
            refresh()
        else:
            ctx.out.say("Vacuuming done, freed 0B of archived journals from /var/log/journal.")
        return True
    if prog == "crictl":
        sub = args[0] if args else ""
        if sub == "images":
            gb = items.get("/var/lib/containerd/unused-images", 0)
            ctx.out.say("IMAGE                                TAG       IMAGE ID       SIZE\n" + (f"registry.fixitlab.local/batch/old-releases  <none>    5d1a9c0b77e1   {gb:g}GB" if gb else "registry.k8s.io/pause  3.9  e6f181688397  319kB"))
            return True
        if sub == "rmi" and ("--prune" in args or "-q" in args or "--all" in args or "-a" in args):
            gb = items.get("/var/lib/containerd/unused-images", 0)
            items["/var/lib/containerd/unused-images"] = 0
            ctx.out.say(f"Deleted: registry.fixitlab.local/batch/old-releases@sha256:5d1a9c0b77e1 ({gb:g}GB reclaimed)" if gb else "")
            refresh()
            return True
        ctx.out.fail("crictl: supported here: images, rmi --prune", 1)
        return True
    if prog == "rm":
        recursive = any(x in ("-rf", "-fr", "-r", "-R") for x in args)
        targets = [x for x in args if x.startswith("/")]
        if not targets:
            ctx.out.fail("rm: missing operand", 1)
            return True
        for t in targets:
            t2 = t.rstrip("/").rstrip("*").rstrip("/")
            hit = [p for p in items if p == t2 or p.startswith(t2 + "/")]
            if not hit:
                ctx.out.fail(f"rm: cannot remove '{t}': No such file or directory", 1)
                continue
            protected = [p for p in hit if p in disk.get("protected", [])]
            if protected:
                ctx.out.fail(f"rm: cannot remove '{protected[0]}': Operation not permitted (it holds live container data, do not delete it)", 1)
                continue
            if not recursive and t2 in items and False:
                continue
            for p in hit:
                items[p] = 0
        refresh()
        return True
    return False


# --------------------------------------------------------------------------- container shell helpers

def exec_extra(ctx: Any, pod: dict, c: dict, prog: str, args: list[str]) -> tuple[str, int] | None:
    """A few more coreutils-style commands inside a container (hostname, id, resolv.conf, ping, dig, nc)."""
    st = ctx.state
    ns = M.ns_of(pod)
    if prog == "hostname":
        return pod["spec"].get("hostname") or M.name_of(pod), 0
    if prog == "whoami":
        return "root", 0
    if prog == "id":
        return "uid=0(root) gid=0(root) groups=0(root)", 0
    if prog == "date":
        return A.iso(int(st.get("clock", 0))).replace("T", " ").replace("Z", " UTC"), 0
    if prog == "uname":
        return "Linux", 0
    if prog == "cat" and args and args[0] in ("/etc/resolv.conf", "/etc/hosts"):
        if args[0] == "/etc/hosts":
            return f"127.0.0.1\tlocalhost\n{pod['metadata'].get('_ip', '')}\t{pod['spec'].get('hostname') or M.name_of(pod)}", 0
        zone = "cluster.local"
        return f"search {ns}.svc.{zone} svc.{zone} {zone}\nnameserver 10.96.0.10\noptions ndots:5", 0
    if prog == "ls" and (not args or args == ["/"]):
        return "bin\ndev\netc\nhome\nproc\nroot\nsys\ntmp\nusr\nvar", 0
    if prog in ("dig", "host", "getent"):
        names = [x for x in args if not x.startswith(("-", "+", "@")) and x not in ("hosts", "ahosts")]
        if not names:
            return "", 0
        name = names[0]
        ok, _why = N.dns_ok(st, pod)
        if not ok:
            return ";; communications error to 10.96.0.10#53: timed out\n;; no servers could be reached\ncommand terminated with exit code 9", 9
        hit = N.dns_lookup(st, name, ns)
        short = "+short" in args
        if hit is None:
            return (";; Got answer:\n;; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 4711\n;; QUESTION SECTION:\n;" + name + ".\t\tIN\tA" if not short else ""), 0
        fq, ips = hit
        if short:
            return "\n".join(ips), 0
        body = "\n".join(f"{fq}.\t30\tIN\tA\t{ip}" for ip in ips)
        return f";; Got answer:\n;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 4711\n;; QUESTION SECTION:\n;{name}.\t\tIN\tA\n\n;; ANSWER SECTION:\n{body}\n\n;; SERVER: 10.96.0.10#53(10.96.0.10)", 0
    if prog == "ping":
        names = [x for x in args if not x.startswith("-") and not x.isdigit()]
        if not names:
            return "ping: usage error: Destination address required", 1
        name = names[0]
        ip = name if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", name) else None
        if ip is None:
            hit = N.dns_lookup(st, name, ns)
            if hit is None:
                return f"ping: bad address '{name}'\ncommand terminated with exit code 1", 1
            ip = hit[1][0]
        target_pod = N._find_pod_by_ip(st, ip)
        cluster_ips = {s["spec"].get("clusterIP") for s in M.objs(st, "Service").values()}
        count = 3
        for i, x in enumerate(args):
            if x == "-c" and i + 1 < len(args) and args[i + 1].isdigit():
                count = int(args[i + 1])
        if target_pod is not None and ip not in cluster_ips:
            lines = [f"PING {name} ({ip}): 56 data bytes"] + [f"64 bytes from {ip}: seq={i} ttl=62 time=0.{3 + i} ms" for i in range(count)]
            lines += ["", f"--- {name} ping statistics ---", f"{count} packets transmitted, {count} packets received, 0% packet loss", "round-trip min/avg/max = 0.3/0.4/0.5 ms"]
            return "\n".join(lines), 0
        return (f"PING {name} ({ip}): 56 data bytes\n\n--- {name} ping statistics ---\n{count} packets transmitted, 0 packets received, 100% packet loss\n"
                "command terminated with exit code 1"), 1
    if prog in ("nc", "netcat"):
        pos = [x for x in args if not x.startswith("-")]
        if len(pos) < 2 or not pos[1].isdigit():
            return "nc: usage: nc -zv host port", 1
        ok, out = X._tcp(st, pod, pos[0], int(pos[1]))
        if ok:
            return f"{pos[0]} ({pos[1]}) open" if "v" in "".join(x for x in args if x.startswith("-")) or True else "", 0
        return out + "\ncommand terminated with exit code 1", 1
    return None
