"""A small, honest PowerShell/cmd interpreter over the graded Windows model (`windows_model`).

What it is: a tokenizer, a parameter binder with real cmdlet parameter names, a pipeline of OBJECTS (not text) and a
formatter that prints Format-Table / Format-List views. What it is not: PowerShell. It supports `|`, `;`, quoted strings,
`@{}` hashtables, `{}` script blocks (for Where-Object / Invoke-Command), `( )` sub-expressions and `$var = ...`. Anything
else is refused out loud (an unknown cmdlet, an unknown parameter, ForEach-Object, loops, `.NET` calls) so a learner
is never told a command worked when it did not. Cmdlet implementations live in `windows_ps_cmds.py`.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from . import windows_model as m


class PSError(Exception):
    def __init__(self, message: str, cmdlet: str = "", category: str = "NotSpecified", fqid: str = ""):
        super().__init__(message)
        self.message, self.cmdlet, self.category, self.fqid = message, cmdlet, category, fqid


class PSDate(float):
    def __str__(self) -> str:
        return m.human(float(self))


class PSDateTime(PSDate):
    """A DateTime value: prints like Get-Date, supports AddDays/AddHours/..., and subtracts to a TimeSpan."""

    def __str__(self) -> str:
        import time
        g = time.gmtime(float(self))
        return time.strftime("%A, %B %d, %Y ", g) + m.human(float(self)).split(" ", 1)[1]


@dataclass
class Ctx:
    world: dict
    host: str
    vars: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    mutated: bool = False

    @property
    def win(self) -> dict:
        return self.world["win"]


# ── tokenizer ───────────────────────────────────────────────────────────────────

def _balanced(text: str, i: int, open_c: str, close_c: str) -> int:
    depth, q = 0, None
    while i < len(text):
        c = text[i]
        if q:
            if c == q:
                q = None
        elif c in "'\"":
            q = c
        elif c == open_c:
            depth += 1
        elif c == close_c:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise PSError("The string is missing the terminator or a closing bracket.", category="ParserError")


def split_top(text: str, seps: str) -> list[str]:
    out, cur, i, q = [], [], 0, None
    while i < len(text):
        c = text[i]
        if q:
            cur.append(c)
            if c == q:
                q = None
        elif c in "'\"":
            q = c
            cur.append(c)
        elif c in "{(":
            j = _balanced(text, i, c, "}" if c == "{" else ")")
            cur.append(text[i:j + 1])
            i = j
        elif c in seps:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [s.strip() for s in out if s.strip()]


def tokenize(stmt: str) -> list[tuple]:
    toks: list[tuple] = []
    i, n = 0, len(stmt)

    def read_atom(i):
        c = stmt[i]
        if c in "'\"":
            j = i + 1
            while j < n and stmt[j] != c:
                j += 1
            if j >= n:
                raise PSError("The string is missing the terminator: " + c + ".", category="ParserError")
            return ("str", stmt[i + 1:j], c), j + 1
        if c == "{":
            j = _balanced(stmt, i, "{", "}")
            return ("block", stmt[i + 1:j]), j + 1
        if c == "(":
            j = _balanced(stmt, i, "(", ")")
            member = ""
            k = j + 1
            if k < n and stmt[k] == ".":
                mm = re.match(r"\.([A-Za-z_]\w*)", stmt[k:])
                if mm:
                    member = mm.group(1)
                    k += mm.end()
            return ("paren", stmt[i + 1:j], member), k
        if c == "@" and i + 1 < n and stmt[i + 1] == "{":
            j = _balanced(stmt, i + 1, "{", "}")
            body = stmt[i + 2:j]
            d = {}
            for part in split_top(body, ";\n"):
                k, _, v = part.partition("=")
                v = v.strip()
                if len(v) >= 2 and v[0] in "'\"" and v[-1] == v[0]:
                    d[k.strip()] = v[1:-1]
                elif re.fullmatch(r"-?\d+", v):
                    d[k.strip()] = int(v)
                elif v.lower() in ("$true", "$false"):
                    d[k.strip()] = v.lower() == "$true"
                else:
                    d[k.strip()] = v
            return ("hash", d, body), j + 1
        j = i
        while j < n and not stmt[j].isspace() and stmt[j] not in "{(" and stmt[j] != ",":
            if stmt[j] in "'\"":
                break
            j += 1
        word = stmt[i:j]
        return (("var", word) if word.startswith("$") else ("word", word)), j

    while i < n:
        if stmt[i].isspace():
            i += 1
            continue
        if stmt[i] == "-" and i + 1 < n and (stmt[i + 1].isalpha()):
            j = i + 1
            while j < n and (stmt[j].isalnum() or stmt[j] in "_"):
                j += 1
            name = stmt[i + 1:j]
            if j < n and stmt[j] == ":":
                tok, k = read_atom(j + 1)
                toks.append(("param", name, tok))
                i = k
                continue
            toks.append(("param", name, None))
            i = j
            continue
        tok, i = read_atom(i)
        items = [tok]
        while i < n and stmt[i] == ",":
            i += 1
            while i < n and stmt[i].isspace():
                i += 1
            t2, i = read_atom(i)
            items.append(t2)
        toks.append(items[0] if len(items) == 1 else ("list", items))
    return toks


# ── binder ──────────────────────────────────────────────────────────────────────

COMMON = {"erroraction": "str", "ea": "str", "warningaction": "str", "verbose": "sw", "debug": "sw", "whatif": "sw",
          "confirm": "sw", "informationaction": "str", "outvariable": "str"}


@dataclass
class Spec:
    name: str
    fn: Callable
    params: dict
    pos: list
    mandatory: list = field(default_factory=list)
    pipeline: str = ""     # param that receives piped objects by value
    mutating: bool = False
    module: str = ""


CMDLETS: dict[str, Spec] = {}
EXTERNALS: dict[str, Callable] = {}
ALIASES = {"gci": "get-childitem", "ls": "get-childitem", "dir": "get-childitem", "cd": "set-location", "sl": "set-location",
           "pwd": "get-location", "gl": "get-location", "cat": "get-content", "type": "get-content", "gc": "get-content",
           "rm": "remove-item", "del": "remove-item", "ri": "remove-item", "erase": "remove-item", "ft": "format-table",
           "fl": "format-list", "select": "select-object", "sort": "sort-object", "where": "where-object",
           "?": "where-object", "icm": "invoke-command", "gsv": "get-service", "sasv": "start-service",
           "spsv": "stop-service", "echo": "write-output", "write": "write-output", "gcm": "get-command",
           "get-eventlog": "get-eventlog", "ipconfig": "ipconfig", "gwmi": "get-wmiobject", "ren": "rename-item",
           "rni": "rename-item", "measure": "measure-object", "cls": "clear-host", "clear": "clear-host",
           "gp": "get-itemproperty", "gi": "get-item", "sp": "set-itemproperty", "gal": "get-alias", "oh": "out-host", "sc": "set-content"}


def cmdlet(name: str, params: dict | None = None, pos: list | None = None, mandatory: list | None = None,
           pipeline: str = "", mutating: bool = False, module: str = ""):
    def deco(fn):
        CMDLETS[name.lower()] = Spec(name, fn, {k.lower(): v for k, v in (params or {}).items()},
                                     [p.lower() for p in (pos or [])], [p.lower() for p in (mandatory or [])],
                                     pipeline.lower(), mutating, module)
        return fn
    return deco


def external(*names: str):
    def deco(fn):
        for n in names:
            EXTERNALS[n.lower()] = fn
        return fn
    return deco


def _coerce(kind: str, val: Any, pname: str, cmd: str) -> Any:
    if kind == "bool":
        if isinstance(val, bool):
            return val
        s = str(val).strip().lower()
        if s in ("$true", "true", "1", "yes"):
            return True
        if s in ("$false", "false", "0", "no"):
            return False
        raise PSError(f"Cannot process argument transformation on parameter '{pname}'. Cannot convert value \"{val}\" to type "
                      "\"System.Boolean\". Boolean parameters accept only Boolean values and numbers, such as $True, $False, 1 or 0.",
                      cmd, "InvalidData")
    if kind == "int":
        try:
            return int(val)
        except Exception:
            raise PSError(f"Cannot process argument transformation on parameter '{pname}'. Cannot convert value \"{val}\" to type "
                          "\"System.Int32\". Error: \"Input string was not in a correct format.\"", cmd, "InvalidData")
    if kind == "list":
        if isinstance(val, list):
            return [x if isinstance(x, dict) else str(x) for x in val]
        return [val if isinstance(val, dict) else str(val)]
    return val


def _resolve_param(spec: Spec, name: str) -> str:
    low = name.lower()
    allp = {**spec.params, **COMMON}
    if low in allp:
        return low
    hits = [p for p in allp if p.startswith(low)]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise PSError(f"Parameter cannot be processed because the parameter name '{name}' is ambiguous. Possible matches include: "
                      + " ".join("-" + p for p in sorted(hits)) + ".", spec.name, "InvalidArgument", "AmbiguousParameter")
    raise PSError(f"A parameter cannot be found that matches parameter name '{name}'.", spec.name, "InvalidArgument",
                  "NamedParameterNotFound")


def eval_token(ctx: Ctx, tok: tuple) -> Any:
    k = tok[0]
    if k == "str" and len(tok) > 2 and tok[2] == '"':
        from .windows_ps_script import interpolate
        return interpolate(ctx, tok[1])
    if k in ("str", "word"):
        return tok[1]
    if k == "list":
        return [eval_token(ctx, t) for t in tok[1]]
    if k == "hash":
        if len(tok) > 2:
            from .windows_ps_script import eval_hash
            try:
                return eval_hash(ctx, tok[2])
            except PSError:
                pass
        return tok[1]
    if k == "block":
        return ("block", tok[1])
    if k == "var":
        return resolve_var(ctx, tok[1])
    if k == "paren":
        res = run_pipeline_text(ctx, tok[1])
        val = res[0] if len(res) == 1 else res
        if tok[2] and isinstance(val, dict):
            return _prop(val, tok[2])
        return val
    return tok[1]


def resolve_var(ctx: Ctx, word: str) -> Any:
    from .windows_ps_script import _prop_of, get_var
    name = word[1:]
    mm = re.match(r"^((?:env:)?\w+|\?|_)((?:\.[A-Za-z_]\w*)*)$", name)
    if not mm:
        return get_var(ctx, name.split(".")[0])
    v = get_var(ctx, mm.group(1))
    for seg in [x for x in mm.group(2).split(".") if x]:
        v = _prop_of(v, seg)
    return v


def bind(ctx: Ctx, spec: Spec, toks: list[tuple], inp: list | None) -> dict:
    args: dict[str, Any] = {}
    positionals: list = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t[0] == "param":
            p = _resolve_param(spec, t[1])
            kind = {**spec.params, **COMMON}[p]
            if t[2] is not None:
                args[p] = _coerce(kind, eval_token(ctx, t[2]), t[1], spec.name)
            elif kind == "sw":
                args[p] = True
            else:
                if i + 1 >= len(toks) or toks[i + 1][0] == "param":
                    raise PSError(f"Missing an argument for parameter '{t[1]}'. Specify a parameter of type "
                                  f"'{ {'str': 'System.String', 'int': 'System.Int32', 'bool': 'System.Boolean', 'list': 'System.String[]'}.get(kind, 'System.Object') }' and try again.",
                                  spec.name, "InvalidArgument", "MissingArgument")
                i += 1
                args[p] = _coerce(kind, eval_token(ctx, toks[i]), t[1], spec.name)
        else:
            positionals.append(eval_token(ctx, t))
        i += 1
    free = [p for p in spec.pos if p not in args]
    for val, p in zip(positionals, free):
        args[p] = _coerce({**spec.params}.get(p, "str"), val, p, spec.name)
    if len(positionals) > len(free):
        extra = positionals[len(free)]
        raise PSError(f"A positional parameter cannot be found that accepts argument '{extra}'.", spec.name,
                      "InvalidArgument", "PositionalParameterNotFound")
    if spec.pipeline and inp is not None and spec.pipeline not in args:
        args["_pipe"] = inp
    for need in spec.mandatory:
        if need not in args and not (inp is not None and spec.pipeline == need):
            raise PSError(f"Cannot process command because of one or more missing mandatory parameters: {need}.", spec.name,
                          "InvalidArgument", "MissingMandatoryParameter")
    return args


# ── expression helpers (Where-Object, member access) ────────────────────────────

def _prop(obj: Any, name: str) -> Any:
    if not isinstance(obj, dict):
        return None
    low = name.lower()
    for k, v in obj.items():
        if k.lower() == low:
            return v
    return None


def _date_expr(ctx: Ctx, text: str) -> Any:
    mm = re.fullmatch(r"\(?\s*\(?\s*Get-Date\s*\)?\s*\)?\.(AddDays|AddHours|AddMinutes)\(\s*(-?\d+(?:\.\d+)?)\s*\)\s*\)?", text.strip(), re.I)
    if mm:
        unit = {"adddays": 86400, "addhours": 3600, "addminutes": 60}[mm.group(1).lower()]
        return PSDate(ctx.win["clock"] + float(mm.group(2)) * unit)
    if re.fullmatch(r"\(?\s*Get-Date\s*\)?", text.strip(), re.I):
        return PSDate(ctx.win["clock"])
    return None


def _literal(ctx: Ctx, text: str) -> Any:
    t = text.strip()
    d = _date_expr(ctx, t)
    if d is not None:
        return d
    if len(t) >= 2 and t[0] in "'\"" and t[-1] == t[0]:
        return t[1:-1]
    if re.fullmatch(r"-?\d+(\.\d+)?", t):
        return float(t) if "." in t else int(t)
    mm = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(KB|MB|GB|TB)", t, re.I)
    if mm:
        return int(float(mm.group(1)) * {"kb": 1 << 10, "mb": 1 << 20, "gb": 1 << 30, "tb": 1 << 40}[mm.group(2).lower()])
    if t.lower() == "$true":
        return True
    if t.lower() == "$false":
        return False
    if t.lower() == "$null":
        return None
    if t.startswith("$"):
        return resolve_var(ctx, t)
    return t


_OPS = ["-notlike", "-notmatch", "-notcontains", "-like", "-match", "-contains", "-eq", "-ne", "-gt", "-ge", "-lt", "-le", "-ceq"]


def _compare(a: Any, op: str, b: Any) -> bool:
    if op in ("-like", "-notlike"):
        r = fnmatch.fnmatch(str(a).lower(), str(b).lower())
        return r if op == "-like" else not r
    if op in ("-match", "-notmatch"):
        r = re.search(str(b), str(a), re.I) is not None
        return r if op == "-match" else not r
    if op in ("-contains", "-notcontains"):
        r = any(str(x).lower() == str(b).lower() for x in (a if isinstance(a, list) else [a]))
        return r if op == "-contains" else not r
    if isinstance(a, bool) or isinstance(b, bool):
        a, b = bool(a), bool(b)
    elif isinstance(a, (int, float)) and not isinstance(b, (int, float)) and str(b).replace(".", "").isdigit():
        b = float(b)
    elif isinstance(a, str) and isinstance(b, str):
        a, b = a.lower(), b.lower()
    try:
        return {"-eq": a == b, "-ceq": a == b, "-ne": a != b, "-gt": a > b, "-ge": a >= b, "-lt": a < b, "-le": a <= b}[op]
    except TypeError:
        return False


def eval_condition(ctx: Ctx, expr: str, obj: dict) -> bool:
    expr = expr.strip()
    parts = re.split(r"\s+-(and|or)\s+", expr, flags=re.I)
    result = _eval_simple(ctx, parts[0], obj)
    for i in range(1, len(parts), 2):
        nxt = _eval_simple(ctx, parts[i + 1], obj)
        result = (result and nxt) if parts[i].lower() == "and" else (result or nxt)
    return result


def _strip_parens(expr: str) -> str:
    while expr.startswith("(") and expr.endswith(")"):
        try:
            if _balanced(expr, 0, "(", ")") != len(expr) - 1:
                break
        except PSError:
            break
        expr = expr[1:-1].strip()
    return expr


def _eval_simple(ctx: Ctx, expr: str, obj: dict) -> bool:
    expr = _strip_parens(expr.strip())
    neg = False
    if expr.startswith("-not "):
        neg, expr = True, expr[5:].strip()
    elif expr.startswith("!"):
        neg, expr = True, expr[1:].strip()
    mm = re.match(r"^\(?\s*\$_\.([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\s*(" + "|".join(_OPS) + r")\s+(.+)$", expr, re.I)
    if mm:
        val = obj
        for seg in mm.group(1).split("."):
            val = _prop(val, seg) if isinstance(val, dict) else None
        res = _compare(val, mm.group(2).lower(), _literal(ctx, mm.group(3)))
        return (not res) if neg else res
    mm = re.match(r"^\$_\.([A-Za-z_]\w*)$", expr)
    if mm:
        res = bool(_prop(obj, mm.group(1)))
        return (not res) if neg else res
    raise PSError("This lab console only evaluates simple Where-Object filters of the form { $_.Property -op value } joined with "
                  "-and / -or. The expression '" + expr + "' is not supported here.", "Where-Object", "ParserError")


# ── formatting ──────────────────────────────────────────────────────────────────

VIEWS: dict[str, tuple[str, list]] = {}
FORMATTER_FN: dict[str, Callable] = {}


def _val(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, list):
        return ", ".join(str(x.get("DisplayName") or x.get("Name") or _val(x)) if isinstance(x, dict) else _val(x) for x in v)
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}={_val(x)}" for k, x in v.items() if not k.startswith("_")) + "}"
    return str(v)


def _first_line(s: str) -> str:
    return s.split("\n")[0] + ("..." if "\n" in s else "")


def fmt_table(objs: list[dict], cols: list[str]) -> str:
    rows = [[_first_line(_val(_prop(o, c))) for c in cols] for o in objs]
    numeric = [all(isinstance(_prop(o, c), (int, float)) and not isinstance(_prop(o, c), bool) for o in objs) for c in cols]
    widths = [max([len(c)] + [len(r[i]) for r in rows]) for i, c in enumerate(cols)]

    def line(cells, hdr=False):
        out = []
        for i, c in enumerate(cells):
            out.append(c.rjust(widths[i]) if numeric[i] else c.ljust(widths[i]))
        return " ".join(out).rstrip()
    lines = ["", line(cols), " ".join("-" * len(c) if True else "" for c in cols)]
    lines[2] = " ".join(("-" * len(c)).rjust(widths[i]) if numeric[i] else ("-" * len(c)).ljust(widths[i])
                        for i, c in enumerate(cols)).rstrip()
    lines += [line(r) for r in rows]
    return "\n".join(lines) + "\n"


def fmt_list(objs: list[dict], cols: list[str] | None) -> str:
    chunks = []
    for o in objs:
        keys = [k for k in o if not k.startswith("_")] if cols is None else cols
        width = max((len(k) for k in keys), default=0)
        chunks.append("\n".join(f"{(_prop_name(o, k)).ljust(width)} : {_val(_prop(o, k))}" for k in keys))
    return "\n" + "\n\n".join(chunks) + "\n"


def _prop_name(o: dict, k: str) -> str:
    for kk in o:
        if kk.lower() == k.lower():
            return kk
    return k


def format_default(objs: list) -> str:
    if not objs:
        return ""
    objs = [o if isinstance(o, dict) else text(_val(o)) for o in objs]
    if all(isinstance(o, dict) and o.get("_t") == "Text" for o in objs):
        return "\n".join(o["text"] for o in objs)
    if all(not isinstance(o, dict) for o in objs):
        return "\n".join(_val(o) for o in objs)
    out = []
    # group consecutive objects of the same type so mixed output still prints sensibly
    groups: list[list] = []
    for o in objs:
        if isinstance(o, dict) and o.get("_t") == "Text":
            groups.append([o])
        elif groups and isinstance(groups[-1][0], dict) and groups[-1][0].get("_t") == o.get("_t") != "Text":
            groups[-1].append(o)
        else:
            groups.append([o])
    for g in groups:
        t = g[0].get("_t")
        if t == "Text":
            out.append("\n".join(x["text"] for x in g))
            continue
        if t in FORMATTER_FN:
            out.append(FORMATTER_FN[t](g))
            continue
        view = VIEWS.get(t)
        cols = g[0].get("_cols")
        if cols:
            view = (view[0] if view else "list", cols)
        if view and view[0] == "table":
            out.append(fmt_table(g, view[1]))
        elif view:
            out.append(fmt_list(g, view[1]))
        else:
            out.append(fmt_list(g, None))
    return "\n".join(out).rstrip("\n")


def text(s: str) -> dict:
    return {"_t": "Text", "text": s}


# ── execution ───────────────────────────────────────────────────────────────────

FORMATTERS = {"format-table", "format-list", "out-string", "out-host", "out-null", "write-output"}


def run_stage(ctx: Ctx, stage: str, inp: list | None) -> list:
    toks = tokenize(stage)
    if not toks:
        return inp or []
    head = toks[0]
    from .windows_ps_script import as_list, eval_expr, unwrap
    sstripped = stage.lstrip()
    if head[0] in ("var", "paren", "hash", "list", "block", "str") or \
            sstripped[:1] in ("[", "@", "!", "+", "(", "$") or re.match(r"^-?\d", sstripped):
        # an expression stage: `$x.Name`, `(1+2)`, `"text $v"`, `1..5`, `[int]'5'`, `$a -eq $b`
        if head[0] == "var" and len(toks) == 1 and inp is None:
            v = resolve_var(ctx, head[1])
            return v if isinstance(v, list) else ([] if v is None else [v])
        if inp is not None and head[0] == "var":
            pass
        else:
            val = eval_expr(ctx, stage)
            if isinstance(val, dict) and val.get("_t") is None and not val.get("_cols"):
                val = dict({"_t": "Selected", "_cols": list(val)}, **val)
            return as_list(val) if isinstance(val, list) else ([] if val is None else [val])
    if head[0] == "str" and len(toks) == 1:
        return [text(head[1])]
    if head[0] not in ("word", "str"):
        raise PSError("Unexpected token '" + str(head[1]) + "' in expression or statement.", category="ParserError")
    name = head[1]
    low = name.lower()
    low = ALIASES.get(low, low)
    rest = toks[1:]
    spec = CMDLETS.get(low)
    if spec is not None:
        args = bind(ctx, spec, rest, inp)
        if inp is not None and "_pipe" not in args:
            args["_pipe"] = inp if spec.pipeline else args.get("_pipe")
        res = spec.fn(ctx, args)
        if spec.mutating and not args.get("whatif"):
            ctx.mutated = True
        return res if isinstance(res, list) else ([] if res is None else [res])
    def _call(ext_fn, toks):
        raw = []
        for t in toks:
            if t[0] == "param":
                raw.append("-" + t[1])
            else:
                v = eval_token(ctx, t)
                raw.append(v if isinstance(v, str) else str(v))
        lines = ext_fn(ctx, raw)
        return [text(lines)] if isinstance(lines, str) else lines
    ext = EXTERNALS.get(low) or EXTERNALS.get(low.rsplit(".exe", 1)[0] if low.endswith(".exe") else low)
    if ext is not None:
        return _call(ext, rest)
    if low == "&":
        target = str(eval_token(ctx, rest[0])) if rest else ""
        base = target.replace("/", "\\").rsplit("\\", 1)[-1].lower()
        if base.endswith(".ps1"):
            from .windows_ps_ops import run_script_file
            return run_script_file(ctx, target)
        ext = EXTERNALS.get(base) or EXTERNALS.get(base[:-4] if base.endswith(".exe") else base)
        if ext is not None:
            return _call(ext, rest[1:])
        raise PSError(f"The term '{target}' is not recognized as the name of a cmdlet, function, script file, or operable program.", target, "ObjectNotFound", "CommandNotFoundException")
    if low.endswith(".ps1"):
        from .windows_ps_ops import run_script_file
        return run_script_file(ctx, name)
    if low in UNMODELLED:
        raise PSError(f"'{name}' is a real Windows tool, but it is not available in this lab console.", name, "NotImplemented")
    if low in ("switch", "function", "param", "class", "do"):
        raise PSError(f"'{name}' is not supported in this lab console. Use the cmdlets directly, if/foreach/while, or ForEach-Object.",
                      name, "NotImplemented")
    raise PSError(f"The term '{name}' is not recognized as the name of a cmdlet, function, script file, or operable program. Check the "
                  "spelling of the name, or if a path was included, verify that the path is correct and try again.",
                  name, "ObjectNotFound", "CommandNotFoundException")


UNMODELLED = {"netsh", "robocopy", "dcdiag", "regedit", "cmd", "powershell",
              "pwsh", "wmic", "sqlcmd", "diskpart", "chkdsk", "bcdedit", "msiexec",
              "xcopy", "takeown", "cacls", "gpedit", "mmc", "eventvwr", "dnscmd", "dsquery", "dsget", "psexec", "telnet",
              "tracert", "pathping", "route", "start-process",
              "invoke-expression", "iex", "get-job"}


def _run_pipeline(ctx: Ctx, stages: list[str]) -> list:
    data: list | None = None
    for st in stages:
        data = run_stage(ctx, st, data)
    return data or []


def run_pipeline_text(ctx: Ctx, text_: str) -> list:
    from .windows_ps_script import run_statements
    return run_statements(ctx, text_)


def run_script(ctx: Ctx, script: str) -> list:
    return run_pipeline_text(ctx, script)


def execute(world: dict, line: str, host: str | None = None) -> dict:
    """Run one console line; returns {ok, rc, stdout, stderr, mutated}."""
    win = world["win"]
    ctx = Ctx(world, host or win["console"], vars=win.setdefault("vars", {}))
    stdout_parts, stderr_parts = [], []
    ok = True
    try:
        statements = split_top(line, ";\n")
    except PSError as e:
        return {"ok": False, "rc": 1, "stdout": "", "stderr": e.message, "mutated": False}
    from .windows_ps_script import _Break, _Continue, _Return, _glue, run_statement, unwrap
    steps = [0]
    for stmt in _glue(statements):
        try:
            try:
                res = run_statement(ctx, stmt, steps)
            except (_Break, _Continue):
                res = []
            except _Return as r:
                res = [] if r.value is None else (r.value if isinstance(r.value, list) else [r.value])
            ctx.vars["?"] = True
            s = format_default(res)
            if s:
                stdout_parts.append(s)
        except PSError as e:
            ok = False
            ctx.vars["?"] = False
            name = e.cmdlet or (stmt.split()[0] if stmt.split() else "")
            lines = [f"{name} : {e.message}",
                     f"    + CategoryInfo          : {e.category}: ({name}:String) [{name}], {e.fqid or 'ParameterBindingException'}"]
            stderr_parts.append("\n".join(lines))
        except Exception as exc:  # a bug in a cmdlet must read as a console error, never as a server error or a silent pass
            ok = False
            name = stmt.split()[0] if stmt.split() else ""
            stderr_parts.append(f"{name} : This lab console could not run the command ({exc.__class__.__name__}). "
                                "Check the syntax against the cmdlet's documentation.\n"
                                f"    + CategoryInfo          : NotSpecified: ({name}:String) [{name}], InternalConsoleError")
    return {"ok": ok, "rc": 0 if ok else 1, "stdout": "\n".join(stdout_parts), "stderr": "\n".join(stderr_parts),
            "mutated": ctx.mutated}


def _json_val(v: Any) -> Any:
    from .windows_ps_script import unwrap
    v = unwrap(v)
    if isinstance(v, dict):
        return {k: _json_val(x) for k, x in v.items() if not k.startswith("_") or k == "_t"}
    if isinstance(v, (list, tuple)):
        return [_json_val(x) for x in v]
    if isinstance(v, float) and type(v) is not float:     # PSDate / PSSize style subclasses print themselves
        return str(v)
    if isinstance(v, int) and type(v) is not int and not isinstance(v, bool):
        return str(v)
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def execute_objects(world: dict, line: str, host: str | None = None) -> dict:
    """Run a console line and return its OBJECTS (for the GUI consoles), not the formatted text: {ok, objects, stderr}."""
    from .windows_ps_script import _Break, _Continue, _Return, _glue, run_statement
    win = world["win"]
    ctx = Ctx(world, host or win["console"], vars=win.setdefault("vars", {}))
    objs: list = []
    err: list[str] = []
    ok = True
    try:
        statements = split_top(line, ";\n")
    except PSError as e:
        return {"ok": False, "objects": [], "stderr": e.message}
    steps = [0]
    for stmt in _glue(statements):
        try:
            try:
                res = run_statement(ctx, stmt, steps)
            except (_Break, _Continue):
                res = []
            except _Return as r:
                res = [] if r.value is None else (r.value if isinstance(r.value, list) else [r.value])
            objs += res
        except PSError as e:
            ok = False
            err.append(e.message)
        except Exception as exc:  # noqa: BLE001
            ok = False
            err.append(f"The console could not run the command ({exc.__class__.__name__}).")
    return {"ok": ok, "objects": [_json_val(o) for o in objs], "stderr": "\n".join(err), "mutated": ctx.mutated}
