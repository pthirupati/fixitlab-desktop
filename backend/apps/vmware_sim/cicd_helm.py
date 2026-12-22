"""Helm for the graded CI/CD and GitOps labs: a chart renderer (a useful subset of Go templates) and the release lifecycle.

A chart is a directory of the repository: `Chart.yaml`, `values.yaml` (plus extra values files), `templates/*.yaml` and
`templates/_helpers.tpl`. The renderer understands what real charts use: `.Values`, `.Release`, `.Chart`, pipelines
(`default`, `quote`, `toYaml | nindent`, `required`, `include`), `if / else / end`, `range`, `with`, `define`, whitespace trimming.
It reports errors the way Helm does (`nil pointer evaluating interface {}.tag`, `required` messages, YAML parse errors).

Releases live in `state["helm"]["releases"]["<ns>/<name>"]` with a revision history (deployed / superseded / failed /
pending-upgrade / uninstalled) and the rendered manifest of each revision, so `helm upgrade --atomic`, `--wait`, `history` and
`rollback` behave from state instead of from a flag. Not modelled: hooks, subcharts, library charts, OCI registries, lookup().
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import re

from . import cicd_kube as kube
from . import cicd_repo as repo

MANAGED = "app.kubernetes.io/managed-by"
REL_NAME = "meta.helm.sh/release-name"
REL_NS = "meta.helm.sh/release-namespace"


class TemplateError(Exception):
    pass


# ── Go template subset ────────────────────────────────────────────────────────────────────

_ACTION = re.compile(r"\{\{(-?)\s*(.*?)\s*(-?)\}\}", re.S)


class _Nil:
    def __repr__(self) -> str:
        return "<nil>"


NIL = _Nil()


def _truthy(v) -> bool:
    return not (v is NIL or v is None or v in ("", 0, False) or v == [] or v == {})


def _tokenize(src: str, name: str) -> list[tuple]:
    """Tokens: ("text", s) and ("act", body, line, col)."""
    out: list[tuple] = []
    pos = 0
    trim_next = False
    for m in _ACTION.finditer(src):
        text = src[pos:m.start()]
        if trim_next:
            text = text.lstrip()
        if m.group(1) == "-":
            text = text.rstrip()
        if text:
            out.append(("text", text))
        line = src.count("\n", 0, m.start()) + 1
        col = m.start() - (src.rfind("\n", 0, m.start()) + 1) + 1
        body = m.group(2)
        if body.startswith("/*"):
            pass
        else:
            out.append(("act", body, line, col))
        trim_next = m.group(3) == "-"
        pos = m.end()
    tail = src[pos:]
    if trim_next:
        tail = tail.lstrip()
    if "{{" in tail:
        raise TemplateError(f"template: {name}:{src.count(chr(10), 0, pos + tail.index('{{')) + 1}: unclosed action")
    if tail:
        out.append(("text", tail))
    return out


def _parse(tokens: list[tuple], name: str):
    """Tree: list of nodes: ("text", s) | ("act", expr, line, col) | ("if", [(cond, body)...], else_body) | ("range", ...) |
    ("with", expr, body, else) | ("define", name, body)."""
    i = 0

    def block(stop: tuple[str, ...]):
        nonlocal i
        nodes = []
        while i < len(tokens):
            t = tokens[i]
            if t[0] == "text":
                nodes.append(t)
                i += 1
                continue
            body, line, col = t[1], t[2], t[3]
            head = body.split(None, 1)[0] if body else ""
            if head in stop:
                return nodes, head, body
            i += 1
            if head == "if":
                branches, else_body = [], None
                cond = body[2:].strip()
                while True:
                    inner, end, endbody = block(("else", "end"))
                    branches.append((cond, inner, line, col))
                    if end == "end":
                        i += 1
                        break
                    i += 1
                    rest = endbody[4:].strip()
                    if rest.startswith("if "):
                        cond = rest[3:].strip()
                        continue
                    else_body, end2, _ = block(("end",))
                    i += 1
                    break
                nodes.append(("if", branches, else_body))
            elif head in ("range", "with"):
                expr = body[len(head):].strip()
                inner, end, endbody = block(("else", "end"))
                els = None
                if end == "else":
                    i += 1
                    els, _e, _b = block(("end",))
                i += 1
                nodes.append((head, expr, inner, els, line, col))
            elif head == "define":
                m = re.match(r'define\s+"([^"]+)"', body)
                inner, end, _b = block(("end",))
                i += 1
                nodes.append(("define", m.group(1) if m else "", inner))
            elif head in ("end", "else"):
                raise TemplateError(f"template: {name}:{line}: unexpected {{{{{head}}}}}")
            else:
                nodes.append(("act", body, line, col))
        if stop:
            raise TemplateError(f"template: {name}: unexpected EOF")
        return nodes, "", ""

    nodes, _h, _b = block(())
    return nodes


def _lex_expr(s: str) -> list[tuple[str, str]]:
    toks = []
    i = 0
    while i < len(s):
        c = s[i]
        if c.isspace():
            i += 1
        elif c == '"':
            j = i + 1
            buf = ""
            while j < len(s) and s[j] != '"':
                if s[j] == "\\" and j + 1 < len(s):
                    buf += {"n": "\n", "t": "\t"}.get(s[j + 1], s[j + 1])
                    j += 2
                    continue
                buf += s[j]
                j += 1
            toks.append(("str", buf))
            i = j + 1
        elif c == "`":
            j = s.find("`", i + 1)
            toks.append(("str", s[i + 1:j]))
            i = j + 1
        elif c in "()|":
            toks.append((c, c))
            i += 1
        elif c == ":" and s[i:i + 2] == ":=":
            toks.append((":=", ":="))
            i += 2
        elif c == ",":
            toks.append((",", ","))
            i += 1
        else:
            m = re.match(r"[^\s()|,]+", s[i:])
            word = m.group(0)
            toks.append(("num" if re.fullmatch(r"-?\d+(\.\d+)?", word) else "word", word))
            i += len(word)
    return toks


class Scope:
    def __init__(self, root: dict, dot, defs: dict, name: str):
        self.root, self.dot, self.defs, self.name = root, dot, defs, name
        self.vars: dict[str, object] = {"$": root}


FUNCS_NEEDING_NONE = {"required", "include"}


def _field(base, key: str, where: str, line: int, col: int, expr: str):
    if base is NIL or base is None:
        raise TemplateError(f"template: {where}:{line}:{col}: executing \"{where}\" at <{expr}>: nil pointer evaluating interface {{}}.{key}")
    if isinstance(base, dict):
        return base.get(key, NIL)
    raise TemplateError(f"template: {where}:{line}:{col}: executing \"{where}\" at <{expr}>: can't evaluate field {key} in type {type(base).__name__}")


def _path(scope: Scope, word: str, line: int, col: int, expr: str = ""):
    if word == ".":
        return scope.dot
    if word.startswith("$"):
        name, _, rest = word.partition(".")
        if name not in scope.vars:
            raise TemplateError(f"template: {scope.name}:{line}:{col}: undefined variable \"{name}\"")
        cur = scope.vars[name]
        parts = [p for p in rest.split(".") if p]
    else:
        cur = scope.dot
        parts = [p for p in word.lstrip(".").split(".") if p]
    for k in parts:
        cur = _field(cur, k, scope.name, line, col, word)
    return cur


def _to_yaml(v) -> str:
    if v is NIL or v is None:
        return "null"
    return repo.dump(v).rstrip("\n") if isinstance(v, (dict, list)) else str(v)


def _str(v) -> str:
    if v is NIL or v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    if isinstance(v, (dict, list)):
        return json.dumps(v)
    return str(v)


def _indent(n, s) -> str:
    pad = " " * int(n)
    return "\n".join(pad + ln if ln else ln for ln in _str(s).split("\n"))


def _call(scope: Scope, fn: str, args: list, line: int, col: int, expr: str):
    A = args
    if fn == "default":
        return A[1] if len(A) > 1 and _truthy(A[1]) else A[0]
    if fn == "quote":
        return '"' + _str(A[-1]).replace('"', '\\"') + '"' if A else '""'
    if fn == "squote":
        return "'" + _str(A[-1]) + "'"
    if fn == "upper":
        return _str(A[-1]).upper()
    if fn == "lower":
        return _str(A[-1]).lower()
    if fn == "title":
        return _str(A[-1]).title()
    if fn == "trim":
        return _str(A[-1]).strip()
    if fn == "trimSuffix":
        s = _str(A[-1])
        return s[:-len(A[0])] if A[0] and s.endswith(A[0]) else s
    if fn == "trimPrefix":
        s = _str(A[-1])
        return s[len(A[0]):] if A[0] and s.startswith(A[0]) else s
    if fn == "trunc":
        return _str(A[-1])[:int(A[0])]
    if fn == "replace":
        return _str(A[-1]).replace(A[0], A[1])
    if fn == "toString":
        return _str(A[-1])
    if fn in ("int", "int64"):
        try:
            return int(float(_str(A[-1]) or 0))
        except ValueError:
            return 0
    if fn == "toYaml":
        return _to_yaml(A[-1])
    if fn in ("toJson", "toPrettyJson"):
        return json.dumps(A[-1])
    if fn == "indent":
        return _indent(A[0], A[-1])
    if fn == "nindent":
        return "\n" + _indent(A[0], A[-1])
    if fn == "eq":
        return all(_str(A[0]) == _str(x) for x in A[1:])
    if fn == "ne":
        return _str(A[0]) != _str(A[1])
    if fn in ("lt", "gt", "le", "ge"):
        try:
            a, b = float(A[0]), float(A[1])
        except (TypeError, ValueError):
            a, b = _str(A[0]), _str(A[1])
        return {"lt": a < b, "gt": a > b, "le": a <= b, "ge": a >= b}[fn]
    if fn == "and":
        r = A[0]
        for x in A:
            r = x
            if not _truthy(x):
                return x
        return r
    if fn == "or":
        for x in A:
            if _truthy(x):
                return x
        return A[-1]
    if fn == "not":
        return not _truthy(A[0])
    if fn == "empty":
        return not _truthy(A[0])
    if fn == "len":
        return len(A[0]) if A[0] is not NIL else 0
    if fn == "required":
        if not _truthy(A[1]):
            raise TemplateError(f"execution error at ({scope.name}:{line}:{col}): {A[0]}")
        return A[1]
    if fn == "printf":
        fmt = A[0]
        vals = list(A[1:])
        try:
            return re.sub(r"%[-0-9.]*[vsdq]", lambda m: ('"' + _str(vals.pop(0)) + '"') if m.group(0).endswith("q") else _str(vals.pop(0)), fmt)
        except IndexError:
            return fmt
    if fn == "hasKey":
        return isinstance(A[0], dict) and A[1] in A[0]
    if fn == "list":
        return list(A)
    if fn == "dict":
        return {A[i]: A[i + 1] for i in range(0, len(A) - 1, 2)}
    if fn == "join":
        return A[0].join(_str(x) for x in (A[-1] or []))
    if fn == "contains":
        return A[0] in _str(A[-1])
    if fn == "hasPrefix":
        return _str(A[-1]).startswith(A[0])
    if fn == "hasSuffix":
        return _str(A[-1]).endswith(A[0])
    if fn == "b64enc":
        return base64.b64encode(_str(A[-1]).encode()).decode()
    if fn == "b64dec":
        return base64.b64decode(_str(A[-1])).decode()
    if fn == "sha256sum":
        return hashlib.sha256(_str(A[-1]).encode()).hexdigest()
    if fn == "ternary":
        return A[0] if _truthy(A[2]) else A[1]
    if fn == "coalesce":
        return next((x for x in A if _truthy(x)), NIL)
    if fn in ("add", "sub", "mul", "div"):
        a, b = int(A[0]), int(A[1])
        return {"add": a + b, "sub": a - b, "mul": a * b, "div": a // b if b else 0}[fn]
    if fn in ("include", "template"):
        body = scope.defs.get(A[0])
        if body is None:
            raise TemplateError(f"template: {scope.name}:{line}:{col}: executing \"{scope.name}\" at <{expr}>: error calling include: template: no template \"{A[0]}\" associated with template \"gotpl\"")
        sub = Scope(scope.root, A[1] if len(A) > 1 else NIL, scope.defs, scope.name)
        return _render_nodes(body, sub).strip("\n") if fn == "include" else _render_nodes(body, sub)
    if fn == "tpl":
        raise TemplateError(f"template: {scope.name}:{line}:{col}: the lab's Helm does not support `tpl`")
    if fn == "kindIs":
        return {"string": isinstance(A[1], str), "map": isinstance(A[1], dict), "slice": isinstance(A[1], list), "bool": isinstance(A[1], bool)}.get(A[0], False)
    raise TemplateError(f"template: {scope.name}:{line}:{col}: function \"{fn}\" not defined")


def _eval_pipeline(scope: Scope, toks: list[tuple[str, str]], line: int, col: int, expr: str):
    """Evaluate `cmd | cmd ...` where cmd is a value or `func args`."""
    groups: list[list[tuple[str, str]]] = [[]]
    depth = 0
    for t in toks:
        if t[0] == "(":
            depth += 1
        elif t[0] == ")":
            depth -= 1
        if t[0] == "|" and depth == 0:
            groups.append([])
        else:
            groups[-1].append(t)
    val = None
    first = True
    for g in groups:
        val = _eval_command(scope, g, line, col, expr, None if first else (val,))
        first = False
    return val


def _eval_command(scope: Scope, toks: list[tuple[str, str]], line: int, col: int, expr: str, piped):
    # split into operands (parenthesised groups are single operands)
    operands: list = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t[0] == "(":
            depth, j = 1, i + 1
            while j < len(toks) and depth:
                depth += toks[j][0] == "("
                depth -= toks[j][0] == ")"
                j += 1
            operands.append(("val", _eval_pipeline(scope, toks[i + 1:j - 1], line, col, expr)))
            i = j
            continue
        operands.append(t)
        i += 1
    if not operands:
        return NIL
    head = operands[0]
    if head[0] == "word" and not head[1].startswith((".", "$")) and head[1] not in ("true", "false", "nil"):
        args = [_operand(scope, o, line, col, expr) for o in operands[1:]]
        if piped is not None:
            args.append(piped[0])
        return _call(scope, head[1], args, line, col, expr)
    if len(operands) == 1 and piped is None:
        return _operand(scope, head, line, col, expr)
    if piped is not None and head[0] == "word" and head[1].startswith(("." , "$")) and len(operands) == 1:
        return _operand(scope, head, line, col, expr)
    raise TemplateError(f"template: {scope.name}:{line}:{col}: unexpected operand in action `{expr}`")


def _operand(scope: Scope, o, line, col, expr):
    kind, val = o
    if kind == "val":
        return val
    if kind == "str":
        return val
    if kind == "num":
        return float(val) if "." in val else int(val)
    if val == "true":
        return True
    if val == "false":
        return False
    if val == "nil":
        return NIL
    return _path(scope, val, line, col, expr)


def _eval_expr(scope: Scope, expr: str, line: int, col: int):
    toks = _lex_expr(expr)
    if ":=" in [t[0] for t in toks]:
        k = [t[0] for t in toks].index(":=")
        names = [t[1] for t in toks[:k] if t[0] == "word"]
        val = _eval_pipeline(scope, toks[k + 1:], line, col, expr)
        scope.vars[names[0]] = val
        return None
    return _eval_pipeline(scope, toks, line, col, expr)


def _render_nodes(nodes: list, scope: Scope) -> str:
    out = []
    for n in nodes:
        k = n[0]
        if k == "text":
            out.append(n[1])
        elif k == "act":
            v = _eval_expr(scope, n[1], n[2], n[3])
            if v is not None:
                out.append(_str(v))
        elif k == "if":
            _, branches, els = n
            for cond, body, line, col in branches:
                if _truthy(_eval_expr(scope, cond, line, col)):
                    out.append(_render_nodes(body, scope))
                    break
            else:
                if els is not None:
                    out.append(_render_nodes(els, scope))
        elif k == "with":
            _, expr, body, els, line, col = n
            v = _eval_expr(scope, expr, line, col)
            if _truthy(v):
                sub = Scope(scope.root, v, scope.defs, scope.name)
                sub.vars = dict(scope.vars)
                out.append(_render_nodes(body, sub))
            elif els is not None:
                out.append(_render_nodes(els, scope))
        elif k == "range":
            _, expr, body, els, line, col = n
            names: list[str] = []
            if ":=" in expr:
                lhs, _, expr = expr.partition(":=")
                names = [x.strip() for x in lhs.split(",")]
            coll = _eval_expr(scope, expr.strip(), line, col)
            items = list(coll.items()) if isinstance(coll, dict) else [(i, v) for i, v in enumerate(coll or [])] if coll is not NIL else []
            if not items and els is not None:
                out.append(_render_nodes(els, scope))
            for key, val in items:
                sub = Scope(scope.root, val, scope.defs, scope.name)
                sub.vars = dict(scope.vars)
                if len(names) == 2:
                    sub.vars[names[0]], sub.vars[names[1]] = key, val
                elif len(names) == 1:
                    sub.vars[names[0]] = val
                out.append(_render_nodes(body, sub))
    return "".join(out)


def render_template(src: str, name: str, ctx: dict, defs: dict) -> str:
    nodes = _parse(_tokenize(src, name), name)
    for n in nodes:
        if n[0] == "define":
            defs[n[1]] = n[2]
    scope = Scope(ctx, ctx, defs, name)
    return _render_nodes([n for n in nodes if n[0] != "define"], scope)


# ── chart ────────────────────────────────────────────────────────────────────────────────

def deep_merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def set_values(values: dict, expr: str, *, string: bool = False) -> str:
    """Apply one `--set a.b=c,d=e` argument. Returns an error message or ''."""
    for pair in re.split(r",(?![^\[]*\])", expr):
        if "=" not in pair:
            return f"failed parsing --set data: key \"{pair}\" has no value"
        key, _, raw = pair.partition("=")
        cur = values
        parts = key.split(".")
        for p in parts[:-1]:
            if not isinstance(cur.get(p), dict):
                cur[p] = {}
            cur = cur[p]
        val: object = raw
        if not string:
            low = raw.lower()
            val = True if low == "true" else False if low == "false" else None if low == "null" else int(raw) if re.fullmatch(r"-?\d+", raw) else raw
        cur[parts[-1]] = val
    return ""


def load_chart(files: dict[str, str], path: str) -> tuple[dict | None, str]:
    path = repo.norm_path("", path)
    cfile = repo.norm_path(path, "Chart.yaml")
    if cfile not in files:
        return None, f"Error: path \"{path or '.'}\" does not appear to be a Helm chart: Chart.yaml file is missing"
    meta, err = repo.parse(files[cfile])
    if err or not isinstance(meta, dict):
        return None, f"Error: validation: chart.metadata is invalid: Chart.yaml is not valid YAML ({err})"
    for req in ("name", "version"):
        if not meta.get(req):
            return None, f"Error: validation: chart.metadata.{req} is required"
    if not re.fullmatch(r"v?\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?", str(meta["version"])):
        return None, f"Error: validation: chart.metadata.version \"{meta['version']}\" is invalid"
    vtext = files.get(repo.norm_path(path, "values.yaml"))
    values, verr = repo.parse(vtext) if vtext is not None else ({}, "")
    if verr:
        return None, f"Error: failed to parse values.yaml: error converting YAML to JSON: yaml: {verr}"
    templates = {p: t for p, t in files.items() if p.startswith(repo.norm_path(path, "templates") + "/")}
    return {"path": path, "meta": meta, "values": values or {}, "templates": templates, "files": files}, ""


def render(chart: dict, release: str, namespace: str, value_files: list[str] | None = None, sets: list[tuple[str, bool]] | None = None,
           extra_values: dict | None = None) -> tuple[list[dict], str, dict]:
    """Render a chart. Returns (objects, error, merged values)."""
    files = chart["files"]
    values = copy.deepcopy(chart["values"])
    for vf in value_files or []:
        text = files.get(vf)
        if text is None:
            return [], f"Error: open {vf}: no such file or directory", values
        obj, err = repo.parse(text)
        if err:
            return [], f"Error: failed to parse {vf}: error converting YAML to JSON: yaml: {err}", values
        values = deep_merge(values, obj or {})
    if extra_values:
        values = deep_merge(values, extra_values)
    for expr, string in sets or []:
        bad = set_values(values, expr, string=string)
        if bad:
            return [], f"Error: {bad}", values
    meta = chart["meta"]
    root = {"Values": values, "Release": {"Name": release, "Namespace": namespace, "Service": "Helm", "IsInstall": True, "IsUpgrade": False, "Revision": 1},
            "Chart": {"Name": meta["name"], "Version": meta["version"], "AppVersion": str(meta.get("appVersion", ""))},
            "Capabilities": {"KubeVersion": {"Version": "v1.30.0"}}, "Template": {"Name": ""}}
    defs: dict = {}
    tdir = repo.norm_path(chart["path"], "templates") + "/"
    # helpers first so `define` blocks exist whatever the file order
    ordered = sorted(chart["templates"], key=lambda p: (not p.rsplit("/", 1)[-1].startswith("_"), p))
    objs: list[dict] = []
    for p in ordered:
        base = p.rsplit("/", 1)[-1]
        rel = f"{meta['name']}/templates/{p[len(tdir):]}"
        try:
            text = render_template(chart["templates"][p], rel, root, defs)
        except TemplateError as exc:
            return [], f"Error: {exc}", values
        if base.startswith("_") or not base.endswith((".yaml", ".yml")):
            continue
        docs, err = repo.parse_all(text)
        if err:
            return [], f"Error: YAML parse error on {rel}: error converting YAML to JSON: yaml: {err}", values
        objs += [d for d in docs if isinstance(d, dict)]
    return objs, "", values


def stable_sort(objs: list[dict]) -> list[dict]:
    return sorted(objs, key=lambda o: (kube.KIND_ORDER.index(o["kind"]) if o.get("kind") in kube.KIND_ORDER else 99))


# ── releases ─────────────────────────────────────────────────────────────────────────────

def releases(state: dict) -> dict:
    return state.setdefault("helm", {}).setdefault("releases", {})


def rkey(ns: str, name: str) -> str:
    return f"{ns}/{name}"


def current(state: dict, ns: str, name: str) -> dict | None:
    r = releases(state).get(rkey(ns, name))
    if not r or not r["history"]:
        return None
    return r["history"][-1]


def status_text(rel_entry: dict) -> str:
    return rel_entry["status"]


def _ownership_error(state: dict, objs: list[dict], ns: str, name: str) -> str:
    for o in objs:
        key = kube.obj_key({**o, "metadata": {**(o.get("metadata") or {}), "namespace": (o.get("metadata") or {}).get("namespace") or ns}})
        live = state["cluster"]["objects"].get(key)
        if live is None:
            continue
        md = live.get("metadata") or {}
        ann, lab = md.get("annotations") or {}, md.get("labels") or {}
        if lab.get(MANAGED) != "Helm":
            return (f"Error: INSTALLATION FAILED: Unable to continue with install: {o['kind']} \"{o['metadata']['name']}\" in namespace \"{key.split('/')[0]}\" exists and "
                    f"cannot be imported into the current release: invalid ownership metadata; label validation error: missing key \"{MANAGED}\": must be set to \"Helm\"; "
                    f"annotation validation error: missing key \"{REL_NAME}\": must be set to \"{name}\"; annotation validation error: missing key \"{REL_NS}\": must be set to \"{ns}\"")
        if ann.get(REL_NAME) != name or ann.get(REL_NS) != ns:
            return (f"Error: INSTALLATION FAILED: Unable to continue with install: {o['kind']} \"{o['metadata']['name']}\" in namespace \"{key.split('/')[0]}\" exists and "
                    f"cannot be imported into the current release: invalid ownership metadata; annotation validation error: key \"{REL_NAME}\" must equal \"{name}\": current value is \"{ann.get(REL_NAME)}\"")
    return ""


def _stamp(o: dict, ns: str, name: str) -> dict:
    o = copy.deepcopy(o)
    md = o.setdefault("metadata", {})
    md.setdefault("labels", {})[MANAGED] = "Helm"
    md.setdefault("annotations", {}).update({REL_NAME: name, REL_NS: ns})
    return o


def apply_release(state: dict, objs: list[dict], ns: str, name: str) -> tuple[bool, str]:
    for o in stable_sort(objs):
        ok, msg = kube.apply_object(state, _stamp(o, ns, name), ns)
        if not ok:
            return False, f"{o.get('kind')}/{(o.get('metadata') or {}).get('name')}: {msg}"
        live = kube.find(state, (o.get("metadata") or {}).get("namespace") or ns, o["kind"], o["metadata"]["name"])
        if live is not None:
            live["_tracking"] = f"helm:{ns}/{name}"
    return True, ""


def prune_release(state: dict, ns: str, name: str, keep: list[dict]) -> None:
    keys = {kube.obj_key({**o, "metadata": {**o["metadata"], "namespace": o["metadata"].get("namespace") or ns}}) for o in keep}
    for key, live in list(state["cluster"]["objects"].items()):
        if live.get("_tracking") == f"helm:{ns}/{name}" and key not in keys:
            del state["cluster"]["objects"][key]


def _wait_failure(state: dict, objs: list[dict], ns: str) -> str:
    for o in objs:
        if o.get("kind") in ("Deployment", "StatefulSet", "DaemonSet"):
            live = kube.find(state, o["metadata"].get("namespace") or ns, o["kind"], o["metadata"]["name"])
            st = kube.workload_status(state, live) if live else {"health": "Missing", "reason": "missing"}
            if st["health"] != "Healthy":
                return f"resource {o['kind']}/{o['metadata'].get('namespace') or ns}/{o['metadata']['name']} not ready, status: InProgress, message: {st.get('reason', '')}"
    return ""


def record(state: dict, ns: str, name: str, chart: dict, objs: list[dict], values: dict, status: str, desc: str, *, supersede: bool = True) -> dict:
    rel = releases(state).setdefault(rkey(ns, name), {"name": name, "namespace": ns, "history": []})
    hist = rel["history"]
    if supersede:
        for h in hist:
            if h["status"] in ("deployed",):
                h["status"] = "superseded"
    rev = (hist[-1]["revision"] + 1) if hist else 1
    entry = {"revision": rev, "status": status, "chart": f"{chart['meta']['name']}-{chart['meta']['version']}", "app_version": str(chart["meta"].get("appVersion", "")),
             "description": desc, "values": copy.deepcopy(values), "objects": copy.deepcopy(objs), "updated": state.get("clock", 0)}
    hist.append(entry)
    del hist[:-10]
    return entry


def install_or_upgrade(state: dict, files: dict[str, str], name: str, chart_path: str, ns: str, *, value_files=None, sets=None, atomic=False, wait=False,
                       install=True, create_ns=False, extra_values=None, chart_obj: dict | None = None) -> tuple[int, list[str]]:
    """`helm upgrade [--install]` / `helm install`. Returns (exit code, output lines)."""
    chart, err = (chart_obj, "") if chart_obj else load_chart(files, chart_path)
    if chart is None:
        return 1, [err]
    prev = current(state, ns, name)
    pending = releases(state).get(rkey(ns, name))
    if prev is None and not install:
        return 1, [f"Error: UPGRADE FAILED: \"{name}\" has no deployed releases"]
    if prev is not None and prev["status"] in ("pending-install", "pending-upgrade", "pending-rollback"):
        return 1, ["Error: UPGRADE FAILED: another operation (install/upgrade/rollback) is in progress"]
    if prev is not None and not any(h["status"] == "deployed" for h in pending["history"]) and prev["status"] == "failed" and len(pending["history"]) == 1:
        return 1, [f"Error: UPGRADE FAILED: \"{name}\" has no deployed releases"]
    objs, err, values = render(chart, name, ns, value_files, sets, extra_values)
    if err:
        return 1, [err]
    for o in objs:
        why = kube.validate_manifest(o)
        if why:
            verb = "UPGRADE" if prev else "INSTALLATION"
            return 1, [f"Error: {verb} FAILED: unable to build kubernetes objects from release manifest: error validating \"\": {why}"]
    if ns not in state["cluster"]["namespaces"]:
        if create_ns:
            state["cluster"]["namespaces"][ns] = {}
        else:
            return 1, [f"Error: {'UPGRADE' if prev else 'INSTALLATION'} FAILED: create: failed to create: namespaces \"{ns}\" not found"]
    if prev is None or all(h["status"] != "deployed" for h in pending["history"]):
        own = _ownership_error(state, objs, ns, name)
        if own:
            return 1, [own]
    elif prev is not None:
        own = _ownership_error(state, objs, ns, name)
        if own:
            return 1, [own.replace("INSTALLATION", "UPGRADE")]
    verb = "upgrade" if prev else "install"
    before_objects = copy.deepcopy(state["cluster"]["objects"])
    entry = record(state, ns, name, chart, objs, values, "pending-upgrade" if prev else "pending-install", "Preparing " + verb)
    ok, msg = apply_release(state, objs, ns, name)
    if not ok:
        entry["status"], entry["description"] = "failed", f"{verb.capitalize()} \"{name}\" failed: {msg}"
        state["cluster"]["objects"] = before_objects
        return 1, [f"Error: {verb.upper() if verb == 'upgrade' else 'INSTALLATION'} FAILED: {msg}".replace("UPGRADE FAILED", "UPGRADE FAILED")]
    prune_release(state, ns, name, objs)
    bad = _wait_failure(state, objs, ns) if wait else ""
    if bad:
        if atomic:
            entry["status"], entry["description"] = "failed", f"{verb.capitalize()} \"{name}\" failed: context deadline exceeded"
            return _rollback_after_atomic(state, ns, name, entry, verb)
        entry["status"], entry["description"] = "failed", f"{verb.capitalize()} \"{name}\" failed: context deadline exceeded"
        return 1, [f"Error: {'UPGRADE' if verb == 'upgrade' else 'INSTALLATION'} FAILED: context deadline exceeded", f"({bad})"]
    entry["status"], entry["description"] = "deployed", "Install complete" if verb == "install" else "Upgrade complete"
    return 0, [f"Release \"{name}\" has been {'upgraded' if verb == 'upgrade' else 'installed'}. Happy Helming!", f"NAME: {name}", f"NAMESPACE: {ns}",
               "STATUS: deployed", f"REVISION: {entry['revision']}"]


def _rollback_after_atomic(state: dict, ns: str, name: str, failed: dict, verb: str) -> tuple[int, list[str]]:
    hist = releases(state)[rkey(ns, name)]["history"]
    good = [h for h in hist if h["status"] == "superseded"]
    if not good:
        # first install failed: atomic removes it
        for key, live in list(state["cluster"]["objects"].items()):
            if live.get("_tracking") == f"helm:{ns}/{name}":
                del state["cluster"]["objects"][key]
        failed["status"] = "uninstalled"
        return 1, ["Error: INSTALLATION FAILED: release " + name + " failed, and has been uninstalled due to atomic being set: context deadline exceeded"]
    target = good[-1]
    ok, _msg = apply_release(state, target["objects"], ns, name)
    prune_release(state, ns, name, target["objects"])
    target["status"] = "superseded"
    entry = {"revision": hist[-1]["revision"] + 1, "status": "deployed", "chart": target["chart"], "app_version": target["app_version"],
             "description": f"Rollback to {target['revision']}", "values": copy.deepcopy(target["values"]), "objects": copy.deepcopy(target["objects"]),
             "updated": state.get("clock", 0)}
    hist.append(entry)
    return 1, [f"Error: UPGRADE FAILED: release {name} failed, and has been rolled back due to atomic being set: context deadline exceeded"]


def rollback(state: dict, ns: str, name: str, revision: int | None = None) -> tuple[int, list[str]]:
    rel = releases(state).get(rkey(ns, name))
    if not rel or not rel["history"]:
        return 1, [f"Error: release: not found"]
    hist = rel["history"]
    if hist[-1]["status"] in ("pending-install", "pending-upgrade", "pending-rollback") and False:
        return 1, ["Error: another operation (install/upgrade/rollback) is in progress"]
    if revision is None:
        cands = [h for h in hist[:-1]]
        if not cands:
            return 1, [f"Error: no revision for release \"{name}\""]
        target = cands[-1]
    else:
        target = next((h for h in hist if h["revision"] == revision), None)
        if target is None:
            return 1, [f"Error: release has no {revision} version"]
    ok, msg = apply_release(state, target["objects"], ns, name)
    if not ok:
        return 1, [f"Error: failed to create resource: {msg}"]
    prune_release(state, ns, name, target["objects"])
    for h in hist:
        if h["status"] in ("deployed", "pending-upgrade", "pending-install"):
            h["status"] = "superseded" if h["status"] == "deployed" else "failed"
    entry = {"revision": hist[-1]["revision"] + 1, "status": "deployed", "chart": target["chart"], "app_version": target["app_version"],
             "description": f"Rollback to {target['revision']}", "values": copy.deepcopy(target["values"]), "objects": copy.deepcopy(target["objects"]),
             "updated": state.get("clock", 0)}
    hist.append(entry)
    del hist[:-10]
    return 0, [f"Rollback was a success! Happy Helming!"]


def uninstall(state: dict, ns: str, name: str) -> tuple[int, list[str]]:
    rel = releases(state).get(rkey(ns, name))
    if not rel:
        return 1, [f"Error: uninstall: Release not loaded: {name}: release: not found"]
    for key, live in list(state["cluster"]["objects"].items()):
        if live.get("_tracking") == f"helm:{ns}/{name}":
            del state["cluster"]["objects"][key]
    del releases(state)[rkey(ns, name)]
    return 0, [f"release \"{name}\" uninstalled"]


def history_lines(state: dict, ns: str, name: str) -> tuple[int, list[str]]:
    rel = releases(state).get(rkey(ns, name))
    if not rel:
        return 1, [f"Error: release: not found"]
    lines = ["REVISION\tUPDATED\tSTATUS\tCHART\tAPP VERSION\tDESCRIPTION"]
    for h in rel["history"]:
        lines.append(f"{h['revision']}\t{h['updated']}\t{h['status']}\t{h['chart']}\t{h['app_version']}\t{h['description']}")
    return 0, lines


def list_lines(state: dict, ns: str | None) -> list[str]:
    lines = ["NAME\tNAMESPACE\tREVISION\tSTATUS\tCHART\tAPP VERSION"]
    for key, rel in sorted(releases(state).items()):
        if ns and rel["namespace"] != ns:
            continue
        h = rel["history"][-1]
        lines.append(f"{rel['name']}\t{rel['namespace']}\t{h['revision']}\t{h['status']}\t{h['chart']}\t{h['app_version']}")
    return lines


def view(state: dict) -> list[dict]:
    out = []
    for key, rel in sorted(releases(state).items()):
        out.append({"name": rel["name"], "namespace": rel["namespace"], "status": rel["history"][-1]["status"] if rel["history"] else "unknown",
                    "history": [{k: h[k] for k in ("revision", "status", "chart", "app_version", "description")} for h in reversed(rel["history"])],
                    "values": rel["history"][-1]["values"] if rel["history"] else {}})
    return out


def lint(files: dict[str, str], chart_path: str, value_files=None, sets=None) -> tuple[int, list[str]]:
    chart, err = load_chart(files, chart_path)
    if chart is None:
        return 1, [f"==> Linting {chart_path}", err.replace("Error: ", "[ERROR] "), "", "Error: 1 chart(s) linted, 1 chart(s) failed"]
    lines = [f"==> Linting {chart_path}"]
    failed = False
    objs, rerr, _v = render(chart, "release-name", "default", value_files, sets)
    if rerr:
        lines.append(f"[ERROR] templates/: {rerr.replace('Error: ', '')}")
        failed = True
    else:
        for o in objs:
            why = kube.validate_manifest(o)
            if why:
                lines.append(f"[ERROR] templates/: {why}")
                failed = True
    if not chart["meta"].get("icon"):
        lines.append("[INFO] Chart.yaml: icon is recommended")
    lines += ["", "Error: 1 chart(s) linted, 1 chart(s) failed" if failed else "1 chart(s) linted, 0 chart(s) failed"]
    return (1 if failed else 0), lines
