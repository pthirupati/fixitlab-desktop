"""A PowerShell scripting subset for the graded Windows console: expressions, variables, `if`, `foreach`, `for`, `while`,
`try/catch`, `ForEach-Object`, calculated properties and string interpolation.

Scope, stated plainly: this is NOT the PowerShell language. It evaluates the expression forms an administrator types at a
prompt (arithmetic, comparison and logical operators, `-join -split -replace -f -like -match -contains -in`, ranges,
arrays, hashtables, `[type]` casts, a few string/array/math methods, `$(...)` sub-expressions, double-quoted
interpolation) and the control statements listed above. Functions, classes, pipelines inside `[scriptblock]` objects,
`Add-Type`, .NET constructors and most static methods are refused out loud with a parser-style error so a learner is
never told something worked when it did not.
"""

from __future__ import annotations

import fnmatch
import math
import re
from typing import Any, Callable

from . import windows_model as m


def _err(msg: str, cat: str = "ParserError", fqid: str = "ParseException"):
    from .windows_ps import PSError
    return PSError(msg, "", cat, fqid)


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    def __init__(self, value=None):
        self.value = value


MAX_STEPS = 20000


# ── values ──────────────────────────────────────────────────────────────────────

def unwrap(v: Any) -> Any:
    """Console text objects become plain strings so expressions can work on command output."""
    if isinstance(v, dict) and v.get("_t") == "Text":
        return v["text"]
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


def to_str(v: Any) -> str:
    v = unwrap(v)
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, list):
        return " ".join(to_str(x) for x in v)
    if isinstance(v, dict):
        if v.get("_t") == "ServiceController":
            return "System.ServiceProcess.ServiceController"
        if v.get("_t") in ("Selected", "Custom"):
            return "@{" + "; ".join(f"{k}={to_str(x)}" for k, x in v.items() if not k.startswith("_")) + "}"
        if v.get("_t"):
            return "System.Object"
        return "@{" + "; ".join(f"{k}={to_str(x)}" for k, x in v.items()) + "}"
    if isinstance(v, float) and not isinstance(v, bool) and type(v) is float:
        return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(round(v, 10))
    return str(v)


def truthy(v: Any) -> bool:
    v = unwrap(v)
    if v is None:
        return False
    if isinstance(v, list):
        return len(v) > 1 or (len(v) == 1 and truthy(v[0]))
    if isinstance(v, str):
        return v != ""
    if isinstance(v, (int, float)):
        return v != 0
    return bool(v)


def as_list(v: Any) -> list:
    v = unwrap(v)
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


def _num(v: Any) -> float | int:
    v = unwrap(v)
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    if v is None or v == "":
        return 0
    s = str(v).strip()
    try:
        return int(s)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            raise _err(f"Cannot convert value \"{v}\" to type \"System.Int32\". Error: \"Input string was not in a correct format.\"", "InvalidArgument",
                       "RuntimeException")


def _prop_of(v: Any, name: str) -> Any:
    from .windows_ps import PSDate, _prop
    v = unwrap(v)
    low = name.lower()
    if isinstance(v, PSDate):
        import time
        g = time.gmtime(float(v))
        return {"year": g.tm_year, "month": g.tm_mon, "day": g.tm_mday, "hour": g.tm_hour, "minute": g.tm_min, "second": g.tm_sec,
                "dayofweek": time.strftime("%A", g), "dayofyear": g.tm_yday, "date": v}.get(low)
    if isinstance(v, dict):
        got = _prop(v, name)
        if got is not None or any(k.lower() == low for k in v):
            return got
        if low == "count":
            return 1
        return None
    if isinstance(v, list):
        if low in ("count", "length"):
            return len(v)
        out = [_prop_of(x, name) for x in v]
        return [x for x in out if x is not None]
    if isinstance(v, str):
        if low == "length":
            return len(v)
        return None
    if low in ("count", "length") and v is not None:
        return 1
    return None


# ── tokenizer ───────────────────────────────────────────────────────────────────

_WORD_OPS = ("and", "or", "xor", "not", "eq", "ne", "gt", "ge", "lt", "le", "like", "notlike", "match", "notmatch", "contains", "notcontains",
             "in", "notin", "is", "isnot", "join", "split", "replace", "f", "as", "ceq", "cne", "imatch", "band", "bor", "bxor", "shl", "shr", "ieq", "ine", "cgt",
             "clt", "clike", "cmatch", "creplace")


def _scan(text: str) -> list[tuple]:
    from .windows_ps import _balanced
    toks: list[tuple] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit() and (not toks or toks[-1][0] in ("op", "punct"))):
            mm = re.match(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:KB|MB|GB|TB)?|\.\d+", text[i:], re.I)
            s = mm.group(0)
            if s[-2:].upper() in ("KB", "MB", "GB", "TB"):
                val: Any = int(float(s[:-2]) * {"KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}[s[-2:].upper()])
            elif re.fullmatch(r"\d+", s):
                val = int(s)
            else:
                val = float(s)
            toks.append(("num", val))
            i += len(s)
            continue
        if c == '"':
            j = i + 1
            while j < n:
                if text[j] == "`":
                    j += 2
                    continue
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    break
                if text[j] == "$" and j + 1 < n and text[j + 1] == "(":
                    j = _balanced(text, j + 1, "(", ")")
                j += 1
            if j >= n:
                raise _err("The string is missing the terminator: \".")
            toks.append(("dstr", text[i + 1:j].replace('""', '"')))
            i = j + 1
            continue
        if c == "'":
            j = i + 1
            buf = []
            while j < n:
                if text[j] == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        buf.append("'")
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            if j >= n:
                raise _err("The string is missing the terminator: '.")
            toks.append(("str", "".join(buf)))
            i = j + 1
            continue
        if c == "$":
            if text[i + 1:i + 2] == "(":
                j = _balanced(text, i + 1, "(", ")")
                toks.append(("sub", text[i + 2:j]))
                i = j + 1
                continue
            if text[i + 1:i + 2] == "{":
                j = text.index("}", i)
                toks.append(("var", text[i + 2:j]))
                i = j + 1
                continue
            mm = re.match(r"\$((?:env:|script:|global:|local:)?(?:\w+|\?|_|\^|\$))", text[i:], re.I)
            if not mm:
                raise _err("Variable reference is not valid. '$' was not followed by a valid variable name character.")
            toks.append(("var", mm.group(1)))
            i += mm.end()
            continue
        if c == "@" and text[i + 1:i + 2] == "(":
            j = _balanced(text, i + 1, "(", ")")
            toks.append(("arr", text[i + 2:j]))
            i = j + 1
            continue
        if c == "@" and text[i + 1:i + 2] == "{":
            j = _balanced(text, i + 1, "{", "}")
            toks.append(("hash", text[i + 2:j]))
            i = j + 1
            continue
        if c == "{":
            j = _balanced(text, i, "{", "}")
            toks.append(("block", text[i + 1:j]))
            i = j + 1
            continue
        if c == "(":
            j = _balanced(text, i, "(", ")")
            toks.append(("paren", text[i + 1:j]))
            i = j + 1
            continue
        if c == "[":
            mm = re.match(r"\[([A-Za-z_][\w\.]*(?:\[\])?)\]", text[i:])
            prev = toks[-1] if toks else None
            if mm and not (prev and prev[0] in ("var", "paren", "sub", "idx", "name", "str", "dstr")):
                toks.append(("type", mm.group(1).lower()))
                i += mm.end()
                continue
            j = _balanced(text, i, "[", "]")
            toks.append(("idx", text[i + 1:j]))
            i = j + 1
            continue
        if c == "-":
            mm = re.match(r"-(" + "|".join(_WORD_OPS) + r")(?![\w])", text[i:], re.I)
            if mm:
                toks.append(("op", "-" + mm.group(1).lower()))
                i += mm.end()
                continue
            if text[i:i + 2] == "--":
                toks.append(("op", "--"))
                i += 2
                continue
        if text[i:i + 2] == "..":
            toks.append(("op", ".."))
            i += 2
            continue
        if text[i:i + 2] == "::":
            toks.append(("punct", "::"))
            i += 2
            continue
        if text[i:i + 2] in ("++", "+=", "-=", "*=", "/="):
            toks.append(("op", text[i:i + 2]))
            i += 2
            continue
        if c in "+-*/%":
            toks.append(("op", c))
            i += 1
            continue
        if c == "!":
            toks.append(("op", "!"))
            i += 1
            continue
        if c in ".,=;:|&<>":
            toks.append(("punct", c))
            i += 1
            continue
        mm = re.match(r"[A-Za-z_][\w\-]*", text[i:])
        if mm:
            w = mm.group(0)
            # a trailing '-' belongs to the next operator, not the word ("a -eq b" never has "a-")
            while w.endswith("-"):
                w = w[:-1]
            toks.append(("name", w))
            i += len(w)
            continue
        raise _err(f"Unexpected token '{c}' in expression or statement.")
    return toks


# ── interpolation ───────────────────────────────────────────────────────────────

_ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}


def interpolate(ctx, s: str) -> str:
    from .windows_ps import _balanced
    out: list[str] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "`" and i + 1 < n:
            out.append(_ESC.get(s[i + 1], s[i + 1]))
            i += 2
            continue
        if c == "$" and i + 1 < n:
            if s[i + 1] == "(":
                j = _balanced(s, i + 1, "(", ")")
                res = run_statements(ctx, s[i + 2:j])
                out.append(to_str(res if len(res) != 1 else res[0]))
                i = j + 1
                continue
            if s[i + 1] == "{":
                j = s.index("}", i)
                out.append(to_str(get_var(ctx, s[i + 2:j])))
                i = j + 1
                continue
            mm = re.match(r"\$((?:env:)?(?:\w+|\?|_))((?:\.[A-Za-z_]\w*)*)", s[i:])
            if mm:
                v = get_var(ctx, mm.group(1))
                for seg in [x for x in mm.group(2).split(".") if x]:
                    v = _prop_of(v, seg)
                out.append(to_str(v))
                i += mm.end()
                continue
        out.append(c)
        i += 1
    return "".join(out)


# ── variables ───────────────────────────────────────────────────────────────────

def get_var(ctx, name: str) -> Any:
    low = name.lower()
    for pre in ("script:", "global:", "local:"):
        if low.startswith(pre):
            low = low[len(pre):]
    if low in ("true", "false", "null"):
        return {"true": True, "false": False, "null": None}[low]
    if low.startswith("env:"):
        key = low[4:]
        host = ctx.host
        env = {"computername": host, "username": "Administrator", "userdomain": m.NETBIOS, "userdnsdomain": m.DOMAIN.upper(),
               "systemroot": "C:\\Windows", "windir": "C:\\Windows", "temp": "C:\\Users\\Administrator\\AppData\\Local\\Temp",
               "os": "Windows_NT", "programfiles": "C:\\Program Files", "systemdrive": "C:", "logonserver": "\\\\DC01",
               "processor_architecture": "AMD64", "userprofile": "C:\\Users\\Administrator", "path": "C:\\Windows\\system32;C:\\Windows"}
        return env.get(key)
    if low == "pwd":
        return ctx.win["cwd"]
    if low == "pshome":
        return "C:\\Windows\\System32\\WindowsPowerShell\\v1.0"
    if low == "psversiontable":
        return {"PSVersion": "5.1.20348.2227", "PSEdition": "Desktop", "BuildVersion": "10.0.20348.2227", "CLRVersion": "4.0.30319.42000",
                "WSManStackVersion": "3.0", "PSRemotingProtocolVersion": "2.3", "SerializationVersion": "1.1.0.1"}
    if low == "host":
        return {"Name": "ConsoleHost", "Version": "5.1.20348.2227"}
    if low == "?":
        return ctx.vars.get("?", True)
    if low == "error":
        return ctx.vars.get("error", [])
    if low == "lastexitcode":
        return ctx.vars.get("lastexitcode", 0)
    return ctx.vars.get(low)


def set_var(ctx, name: str, value: Any) -> None:
    low = name.lower()
    for pre in ("script:", "global:", "local:"):
        if low.startswith(pre):
            low = low[len(pre):]
    ctx.vars[low] = value


# ── expression parser (closures) ────────────────────────────────────────────────

class _P:
    def __init__(self, ctx, text: str):
        self.ctx = ctx
        self.toks = _scan(text)
        self.i = 0
        self.text = text

    def peek(self, k=0):
        return self.toks[self.i + k] if self.i + k < len(self.toks) else None

    def take(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def at_op(self, *ops):
        t = self.peek()
        return t is not None and t[0] == "op" and t[1] in ops

    def at_punct(self, *ps):
        t = self.peek()
        return t is not None and t[0] == "punct" and t[1] in ps

    # precedence: comma list < -or/-and/-xor < comparison < additive < multiplicative < range < unary
    def parse(self):
        v = self.p_comma()
        if self.i < len(self.toks):
            t = self.peek()
            raise _err(f"Unexpected token '{t[1]}' in expression or statement.")
        return v

    def p_comma(self):
        first = self.p_logic()
        if self.at_punct(","):
            items = [first]
            while self.at_punct(","):
                self.take()
                items.append(self.p_logic())
            return lambda: [x() for x in items]
        return first

    def p_logic(self):
        left = self.p_cmp()
        while self.at_op("-and", "-or", "-xor"):
            op = self.take()[1]
            right = self.p_cmp()
            left = self._logic(op, left, right)
        return left

    @staticmethod
    def _logic(op, a, b):
        if op == "-and":
            return lambda: truthy(a()) and truthy(b())
        if op == "-or":
            return lambda: truthy(a()) or truthy(b())
        return lambda: truthy(a()) != truthy(b())

    def p_cmp(self):
        left = self.p_add()
        while True:
            t = self.peek()
            if t and t[0] == "op" and t[1] in ("-eq", "-ne", "-gt", "-ge", "-lt", "-le", "-like", "-notlike", "-match", "-notmatch", "-contains",
                                                  "-notcontains", "-in", "-notin", "-is", "-isnot", "-join", "-split", "-replace", "-f", "-as",
                                                  "-ceq", "-cne", "-ieq", "-ine", "-imatch", "-band", "-bor", "-bxor", "-shl", "-shr", "-cgt", "-clt",
                                                  "-clike", "-cmatch", "-creplace"):
                self.take()
                right = self.p_add()
                left = self._cmp(t[1], left, right)
                continue
            return left

    def _cmp(self, op, a, b):
        ctx = self.ctx

        def run():
            return compare(ctx, op, a(), b())
        return run

    def p_add(self):
        left = self.p_mul()
        while self.at_op("+", "-"):
            op = self.take()[1]
            right = self.p_mul()
            left = self._arith(op, left, right)
        return left

    def p_mul(self):
        left = self.p_range()
        while self.at_op("*", "/", "%"):
            op = self.take()[1]
            right = self.p_range()
            left = self._arith(op, left, right)
        return left

    @staticmethod
    def _arith(op, a, b):
        def run():
            x, y = unwrap(a()), unwrap(b())
            if op == "+":
                if isinstance(x, list):
                    return x + (y if isinstance(y, list) else [y])
                if isinstance(x, str) or (isinstance(x, dict) and False):
                    return x + to_str(y)
                if x is None:
                    return y
                return _num(x) + _num(y)
            if op == "-":
                from .windows_ps import PSDate
                if isinstance(x, PSDate) and isinstance(y, PSDate):
                    return _timespan(float(x) - float(y))
                if isinstance(x, PSDate):
                    return type(x)(float(x) - _num(y))
                return _num(x) - _num(y)
            if op == "*":
                if isinstance(x, str):
                    return x * int(_num(y))
                if isinstance(x, list):
                    return x * int(_num(y))
                return _num(x) * _num(y)
            if op == "/":
                d = _num(y)
                if d == 0:
                    raise _err("Attempted to divide by zero.", "NotSpecified", "RuntimeException")
                r = _num(x) / d
                return int(r) if r == int(r) else r
            d = _num(y)
            if d == 0:
                raise _err("Attempted to divide by zero.", "NotSpecified", "RuntimeException")
            return _num(x) % d
        return run

    def p_range(self):
        left = self.p_unary()
        if self.at_op(".."):
            self.take()
            right = self.p_unary()

            def run():
                a, b = int(_num(left())), int(_num(right()))
                return list(range(a, b + 1)) if a <= b else list(range(a, b - 1, -1))
            return run
        return left

    def p_unary(self):
        if self.at_op("-not", "!"):
            self.take()
            v = self.p_unary()
            return lambda: not truthy(v())
        if self.at_op("-"):
            self.take()
            v = self.p_unary()
            return lambda: -_num(v())
        if self.at_op("+"):
            self.take()
            return self.p_unary()
        if self.at_op("++", "--"):
            op = self.take()[1]
            t = self.take()
            name = t[1]
            ctx = self.ctx

            def run():
                v = _num(get_var(ctx, name)) + (1 if op == "++" else -1)
                set_var(ctx, name, v)
                return v
            return run
        t = self.peek()
        if t and t[0] == "type":
            self.take()
            typ = t[1]
            if self.at_punct("::"):
                return self.p_static(typ)
            inner = self.p_unary()
            return lambda: cast(self.ctx, typ, inner())
        return self.p_postfix()

    def p_static(self, typ):
        self.take()  # ::
        name = self.take()[1]
        args: list[Callable] = []
        if self.peek() and self.peek()[0] == "paren":
            raw = self.take()[1]
            args = _split_args(self.ctx, raw)
        ctx = self.ctx

        def run():
            vals = [a() for a in args]
            return static_call(ctx, typ, name, vals)
        return run

    def p_postfix(self):
        base = self.p_primary()
        while True:
            t = self.peek()
            if t is None:
                return base
            if t[0] == "punct" and t[1] == "." and self.peek(1) and self.peek(1)[0] in ("name", "str", "var", "dstr", "num"):
                self.take()
                nt = self.take()
                name = nt[1] if nt[0] != "var" else to_str(get_var(self.ctx, nt[1]))
                name = str(name)
                if self.peek() and self.peek()[0] == "paren" and nt[0] == "name":
                    raw = self.take()[1]
                    args = _split_args(self.ctx, raw)
                    base = self._method(base, name, args)
                else:
                    base = self._member(base, name)
                continue
            if t[0] == "idx":
                self.take()
                ix = _P(self.ctx, t[1]).parse()
                base = self._index(base, ix)
                continue
            if t[0] == "op" and t[1] in ("++", "--"):
                return base
            return base

    def _member(self, base, name):
        return lambda: _prop_of(base(), name)

    def _index(self, base, ix):
        def run():
            v, k = unwrap(base()), unwrap(ix())
            if isinstance(v, dict):
                return _prop_of(v, str(k))
            if isinstance(v, str):
                return v[int(_num(k))] if -len(v) <= int(_num(k)) < len(v) else None
            lst = as_list(v)
            if isinstance(k, list):
                return [lst[int(x)] for x in k if -len(lst) <= int(x) < len(lst)]
            idx = int(_num(k))
            return lst[idx] if -len(lst) <= idx < len(lst) else None
        return run

    def _method(self, base, name, args):
        ctx = self.ctx

        def run():
            return call_method(ctx, base(), name, [a() for a in args])
        return run

    def p_primary(self):
        if self.i >= len(self.toks):
            raise _err("An expression was expected after the operator.")
        t = self.take()
        k = t[0]
        ctx = self.ctx
        if k == "num" or k == "str":
            return lambda v=t[1]: v
        if k == "dstr":
            return lambda s=t[1]: interpolate(ctx, s)
        if k == "var":
            name = t[1]
            nxt = self.peek()
            if nxt and nxt[0] == "op" and nxt[1] in ("++", "--"):
                self.take()

                def post():
                    cur = get_var(ctx, name)
                    set_var(ctx, name, _num(cur) + (1 if nxt[1] == "++" else -1))
                    return cur
                return post
            return lambda: get_var(ctx, name)
        if k == "paren":
            return lambda raw=t[1]: _run_inner(ctx, raw)
        if k == "sub":
            return lambda raw=t[1]: _run_inner(ctx, raw, force_list=False)
        if k == "arr":
            return lambda raw=t[1]: as_list(_run_inner(ctx, raw, force_list=True))
        if k == "hash":
            return lambda raw=t[1]: eval_hash(ctx, raw)
        if k == "block":
            return lambda raw=t[1]: "{" + raw + "}"
        if k == "name":
            w = t[1].lower()
            if w in ("true", "false", "null"):
                return lambda: {"true": True, "false": False, "null": None}[w]
            return lambda v=t[1]: v
        if k == "type":
            return lambda v=t[1]: v
        if k == "op" and t[1] == "-":
            v = self.p_unary()
            return lambda: -_num(v())
        raise _err(f"Unexpected token '{t[1]}' in expression or statement.")


def _split_args(ctx, raw: str) -> list[Callable]:
    from .windows_ps import split_top
    if not raw.strip():
        return []
    return [_P(ctx, a).parse() for a in split_top(raw, ",")]


def _run_inner(ctx, raw: str, force_list: bool | None = None):
    res = run_statements(ctx, raw)
    res = unwrap(res)
    if force_list:
        return res
    if len(res) == 1:
        return res[0]
    return res if res else None


def eval_hash(ctx, body: str) -> dict:
    from .windows_ps import split_top
    d: dict[str, Any] = {}
    for part in split_top(body, ";\n"):
        k, _, v = part.partition("=")
        key = k.strip().strip("'\"")
        v = v.strip()
        if v.startswith("{") and v.endswith("}"):
            d[key] = v
        else:
            d[key] = eval_expr(ctx, v)
    return d


def eval_expr(ctx, text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    return unwrap(_P(ctx, text).parse()())


def format_datetime(ts: float, fmt: str) -> str:
    """.NET custom date format (yyyy MM dd HH mm ss tt ddd MMM) to text."""
    import time
    g = time.gmtime(ts)
    tokens = [("yyyy", "%Y"), ("yy", "%y"), ("MMMM", "%B"), ("MMM", "%b"), ("MM", "%m"), ("dddd", "%A"), ("ddd", "%a"), ("dd", "%d"), ("HH", "%H"),
              ("hh", "%I"), ("mm", "%M"), ("ss", "%S"), ("tt", "%p")]
    out, i = "", 0
    while i < len(fmt):
        for tok, spec in tokens:
            if fmt.startswith(tok, i):
                out += time.strftime(spec, g)
                i += len(tok)
                break
        else:
            out += fmt[i]
            i += 1
    return out


def _timespan(seconds: float) -> dict:
    sign = -1 if seconds < 0 else 1
    s = abs(seconds)
    d, rem = divmod(int(s), 86400)
    h, rem = divmod(rem, 3600)
    mi, sec = divmod(rem, 60)
    return {"_t": "TimeSpan", "Days": sign * d, "Hours": sign * h, "Minutes": sign * mi, "Seconds": sign * sec, "TotalDays": seconds / 86400,
            "TotalHours": seconds / 3600, "TotalMinutes": seconds / 60, "TotalSeconds": seconds, "_cols": ["Days", "Hours", "Minutes", "Seconds"]}


# ── operators, casts, methods ───────────────────────────────────────────────────

def _eq(a: Any, b: Any, cs: bool = False) -> bool:
    a, b = unwrap(a), unwrap(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return truthy(a) == truthy(b)
    if isinstance(a, str) and isinstance(b, str):
        return a == b if cs else a.lower() == b.lower()
    if isinstance(a, (int, float)) and isinstance(b, str):
        try:
            return a == _num(b)
        except Exception:
            return False
    if isinstance(a, str) and isinstance(b, (int, float)):
        try:
            return _num(a) == b
        except Exception:
            return False
    if a is None or b is None:
        return a is None and b is None
    return a == b


def _ord(a: Any, b: Any):
    a, b = unwrap(a), unwrap(b)
    if isinstance(a, str) and isinstance(b, str):
        return a.lower(), b.lower()
    try:
        return _num(a), _num(b)
    except Exception:
        return str(a).lower(), str(b).lower()


def compare(ctx, op: str, a: Any, b: Any) -> Any:
    a, b = unwrap(a), unwrap(b)
    cs = op.startswith("-c") and op not in ("-contains",)
    base = op.replace("-c", "-", 1) if cs and op in ("-ceq", "-cne", "-cgt", "-clt", "-clike", "-cmatch", "-creplace") else op
    base = {"-ieq": "-eq", "-ine": "-ne", "-imatch": "-match"}.get(base, base)
    if base == "-join":
        sep = to_str(b) if b is not None else ""
        return sep.join(to_str(x) for x in as_list(a))
    if base == "-split":
        s = to_str(a)
        return [p for p in re.split(to_str(b), s)] if not isinstance(a, list) else [p for x in a for p in re.split(to_str(b), to_str(x))]
    if base == "-replace":
        pair = as_list(b)
        pat = to_str(pair[0])
        rep = to_str(pair[1]) if len(pair) > 1 else ""
        rep = re.sub(r"\$(\d)", r"\\\1", rep)
        try:
            fl = 0 if cs else re.I
            if isinstance(a, list):
                return [re.sub(pat, rep, to_str(x), flags=fl) for x in a]
            return re.sub(pat, rep, to_str(a), flags=fl)
        except re.error as e:
            raise _err(f"Cannot parse the regular expression: {e}", "InvalidOperation", "RuntimeException")
    if base == "-f":
        return format_op(to_str(a), as_list(b))
    if base == "-as":
        return cast(ctx, to_str(b).strip("[]").lower(), a)
    if base in ("-is", "-isnot"):
        t = to_str(b).strip("[]").lower()
        r = (t in ("string",) and isinstance(a, str)) or (t in ("int", "int32", "long", "int64") and isinstance(a, int) and not isinstance(a, bool)) or \
            (t in ("bool", "boolean") and isinstance(a, bool)) or (t in ("array", "object[]") and isinstance(a, list)) or (t in ("double",) and isinstance(a, float))
        return r if base == "-is" else not r
    if base in ("-contains", "-notcontains"):
        r = any(_eq(x, b, cs) for x in as_list(a))
        return r if base == "-contains" else not r
    if base in ("-in", "-notin"):
        r = any(_eq(x, a, cs) for x in as_list(b))
        return r if base == "-in" else not r
    if base in ("-band", "-bor", "-bxor", "-shl", "-shr"):
        x, y = int(_num(a)), int(_num(b))
        return {"-band": x & y, "-bor": x | y, "-bxor": x ^ y, "-shl": x << y, "-shr": x >> y}[base]
    if isinstance(a, list) and base in ("-eq", "-ne", "-gt", "-ge", "-lt", "-le", "-like", "-notlike", "-match", "-notmatch"):
        return [x for x in a if truthy(compare(ctx, op, x, b))]
    if base in ("-like", "-notlike"):
        r = fnmatch.fnmatchcase(to_str(a), to_str(b)) if cs else fnmatch.fnmatch(to_str(a).lower(), to_str(b).lower())
        return r if base == "-like" else not r
    if base in ("-match", "-notmatch"):
        try:
            mt = re.search(to_str(b), to_str(a), 0 if cs else re.I)
        except re.error as e:
            raise _err(f"Cannot parse the regular expression: {e}", "InvalidOperation", "RuntimeException")
        if mt:
            ctx.vars["matches"] = {str(i): g for i, g in enumerate([mt.group(0)] + list(mt.groups()))}
        return (mt is not None) if base == "-match" else mt is None
    if base == "-eq":
        return _eq(a, b, cs)
    if base == "-ne":
        return not _eq(a, b, cs)
    x, y = _ord(a, b)
    try:
        return {"-gt": x > y, "-ge": x >= y, "-lt": x < y, "-le": x <= y}[base]
    except TypeError:
        return False


def format_op(fmt: str, args: list) -> str:
    def rep(mm):
        idx = int(mm.group(1))
        al = mm.group(2)
        spec = mm.group(3) or ""
        v = unwrap(args[idx]) if idx < len(args) else ""
        s = to_str(v)
        if spec:
            sm = re.fullmatch(r"([NnFfDdPp])(\d*)", spec)
            if sm and isinstance(v, (int, float)):
                prec = int(sm.group(2) or (2 if sm.group(1) in "NnFf" else 0))
                c = sm.group(1).lower()
                s = f"{v:,.{prec}f}" if c == "n" else f"{v:.{prec}f}" if c == "f" else f"{int(v):0{prec}d}" if c == "d" else f"{v * 100:.{prec}f}%"
        if al:
            w = int(al)
            s = s.rjust(w) if w > 0 else s.ljust(-w)
        return s
    return re.sub(r"\{(\d+)(?:,(-?\d+))?(?::([^}]*))?\}", rep, fmt.replace("{{", "\0").replace("}}", "\1")).replace("\0", "{").replace("\1", "}")


def cast(ctx, typ: str, v: Any) -> Any:
    v = unwrap(v)
    t = typ.lower()
    if t in ("int", "int32", "long", "int64", "uint32", "byte"):
        if isinstance(v, list):
            return [cast(ctx, typ, x) for x in v]
        return int(round(_num(v))) if not isinstance(v, str) or v.strip().lstrip("-").replace(".", "", 1).isdigit() else int(_num(v))
    if t in ("double", "float", "single", "decimal"):
        return float(_num(v))
    if t == "string":
        return to_str(v)
    if t in ("bool", "boolean"):
        return truthy(v)
    if t in ("array", "object[]", "string[]", "int[]"):
        return as_list(v)
    if t in ("pscustomobject", "ordered"):
        if isinstance(v, dict):
            keys = [k for k in v if not k.startswith("_")]
            return dict({"_t": "Selected", "_cols": keys}, **{k: v[k] for k in keys})
        return v
    if t in ("regex", "xml", "datetime", "version", "ipaddress", "scriptblock", "securestring", "guid", "timespan"):
        if t == "ipaddress":
            return to_str(v)
        raise _err(f"The type [{typ}] is not available in this lab console.", "InvalidOperation", "TypeNotFound")
    raise _err(f"Unable to find type [{typ}].", "InvalidOperation", "TypeNotFound")


def static_call(ctx, typ: str, name: str, a: list) -> Any:
    low = name.lower()
    a = [unwrap(x) for x in a]
    if typ == "math":
        fn = {"round": lambda x, d=0: round(_num(x), int(d)), "floor": lambda x: math.floor(_num(x)), "ceiling": lambda x: math.ceil(_num(x)),
              "abs": lambda x: abs(_num(x)), "sqrt": lambda x: math.sqrt(_num(x)), "max": lambda x, y: max(_num(x), _num(y)),
              "min": lambda x, y: min(_num(x), _num(y)), "pow": lambda x, y: _num(x) ** _num(y), "truncate": lambda x: int(_num(x))}.get(low)
        if fn:
            return fn(*a)
    if typ == "string":
        if low == "join":
            return to_str(a[0]).join(to_str(x) for x in as_list(a[1]))
        if low == "isnullorempty":
            return a[0] in (None, "")
        if low == "isnullorwhitespace":
            return a[0] is None or str(a[0]).strip() == ""
        if low == "format":
            return format_op(to_str(a[0]), a[1:])
    if typ in ("int", "int32") and low == "parse":
        return int(_num(a[0]))
    if typ == "environment" and low == "getenvironmentvariable":
        return get_var(ctx, "env:" + to_str(a[0]))
    if typ == "datetime" and low in ("now", "utcnow"):
        return m.human(ctx.win["clock"])
    raise _err(f"Static method [{typ}]::{name} is not available in this lab console.", "InvalidOperation", "MethodNotFound")


METHOD_HOOKS: dict = {}


def call_method(ctx, obj: Any, name: str, a: list) -> Any:
    from .windows_ps import PSDate, PSDateTime
    obj = unwrap(obj)
    a = [unwrap(x) for x in a]
    low = name.lower()
    if isinstance(obj, dict) and obj.get("_t") in METHOD_HOOKS:
        handled, res = METHOD_HOOKS[obj["_t"]](ctx, obj, name, a)
        if handled:
            return res
    if isinstance(obj, PSDate):
        unit = {"adddays": 86400, "addhours": 3600, "addminutes": 60, "addseconds": 1, "addmonths": 30 * 86400, "addyears": 365 * 86400}.get(low)
        if unit:
            return PSDateTime(float(obj) + _num(a[0]) * unit)
        if low == "tostring":
            return format_datetime(float(obj), to_str(a[0])) if a else str(obj)
        if low in ("todatetime", "date"):
            return obj
        raise _err(f"Method invocation failed because [System.DateTime] does not contain a method named '{name}'.", "InvalidOperation", "MethodNotFound")
    if isinstance(obj, str):
        s = obj
        table: dict[str, Callable] = {
            "tostring": lambda: s, "toupper": lambda: s.upper(), "tolower": lambda: s.lower(), "trim": lambda: s.strip(),
            "trimend": lambda: s.rstrip(*(to_str(a[0]) if a else None) or [None]) if a else s.rstrip(),
            "trimstart": lambda: s.lstrip(to_str(a[0])) if a else s.lstrip(), "contains": lambda: to_str(a[0]) in s,
            "startswith": lambda: s.lower().startswith(to_str(a[0]).lower()), "endswith": lambda: s.lower().endswith(to_str(a[0]).lower()),
            "replace": lambda: s.replace(to_str(a[0]), to_str(a[1])), "split": lambda: s.split(to_str(a[0])) if a else s.split(),
            "substring": lambda: s[int(_num(a[0])):int(_num(a[0])) + int(_num(a[1]))] if len(a) > 1 else s[int(_num(a[0])):],
            "indexof": lambda: s.lower().find(to_str(a[0]).lower()), "padleft": lambda: s.rjust(int(_num(a[0])), to_str(a[1]) if len(a) > 1 else " "),
            "padright": lambda: s.ljust(int(_num(a[0])), to_str(a[1]) if len(a) > 1 else " "), "equals": lambda: s == to_str(a[0]),
            "tochararray": lambda: list(s), "insert": lambda: s[:int(_num(a[0]))] + to_str(a[1]) + s[int(_num(a[0])):],
            "remove": lambda: s[:int(_num(a[0]))] + (s[int(_num(a[0])) + int(_num(a[1])):] if len(a) > 1 else ""),
        }
        if low in table:
            return table[low]()
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if low == "tostring":
            fmt = to_str(a[0]) if a else ""
            return format_op("{0:" + fmt + "}", [obj]) if fmt else to_str(obj)
        if low in ("equals",):
            return obj == _num(a[0])
    if isinstance(obj, list):
        if low == "contains":
            return any(_eq(x, a[0]) for x in obj)
        if low == "indexof":
            return next((i for i, x in enumerate(obj) if _eq(x, a[0])), -1)
        if low == "add":
            obj.append(a[0])
            return None
        if low in ("tostring",):
            return to_str(obj)
        if low in ("where", "foreach", "select"):
            raise _err(f"The .{name}() array method is not available in this lab console; use the pipeline cmdlet instead.", "InvalidOperation", "MethodNotFound")
    if isinstance(obj, dict):
        if low == "tostring":
            return to_str(obj)
        if low in ("containskey", "contains"):
            return any(k.lower() == to_str(a[0]).lower() for k in obj)
        if low == "keys":
            return list(obj)
        if low == "add" and len(a) == 2:
            obj[to_str(a[0])] = a[1]
            return None
    if obj is None:
        raise _err(f"You cannot call a method on a null-valued expression.", "InvalidOperation", "InvokeMethodOnNull")
    raise _err(f"Method invocation failed because [{type(obj).__name__}] does not contain a method named '{name}'.", "InvalidOperation", "MethodNotFound")


# ── statements ──────────────────────────────────────────────────────────────────

_CONTROL = ("if", "foreach", "for", "while", "do", "try", "switch", "function", "return", "break", "continue", "throw")


def _starts_kw(stmt: str, kw: str) -> bool:
    return re.match(r"^" + kw + r"\b\s*[\({]?", stmt, re.I) is not None and not re.match(r"^" + kw + r"-", stmt, re.I)


def _glue(statements: list[str]) -> list[str]:
    out: list[str] = []
    for s in statements:
        if out and re.match(r"^(else|elseif|catch|finally)\b", s, re.I):
            out[-1] = out[-1] + " " + s
        else:
            out.append(s)
    return out


def run_statements(ctx, text: str, steps: list | None = None) -> list:
    from .windows_ps import split_top
    steps = steps if steps is not None else [0]
    out: list = []
    for stmt in _glue(split_top(text, ";\n")):
        out += run_statement(ctx, stmt, steps)
    return out


def _body(ctx, raw: str, steps) -> list:
    return run_statements(ctx, raw, steps)


def _cond(ctx, raw: str) -> bool:
    return truthy(eval_pipeline_or_expr(ctx, raw))


def _parse_block_after(text: str, pos: int) -> tuple[str, int]:
    from .windows_ps import _balanced
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos >= len(text) or text[pos] != "{":
        raise _err("Missing statement block after the condition.")
    j = _balanced(text, pos, "{", "}")
    return text[pos + 1:j], j + 1


def _parse_paren_after(text: str, pos: int) -> tuple[str, int]:
    from .windows_ps import _balanced
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos >= len(text) or text[pos] != "(":
        raise _err("Missing opening '(' after keyword.")
    j = _balanced(text, pos, "(", ")")
    return text[pos + 1:j], j + 1


def run_statement(ctx, stmt: str, steps) -> list:
    from .windows_ps import PSError
    stmt = stmt.strip()
    if not stmt or stmt.startswith("#"):
        return []
    steps[0] += 1
    if steps[0] > MAX_STEPS:
        raise _err("The script exceeded the lab console's step limit (possible endless loop).", "OperationStopped", "ScriptTooLong")
    low = stmt.lower()
    if _starts_kw(stmt, "if"):
        pos = 2
        cond, pos = _parse_paren_after(stmt, pos)
        blk, pos = _parse_block_after(stmt, pos)
        if _cond(ctx, cond):
            return _body(ctx, blk, steps)
        rest = stmt[pos:].strip()
        while rest:
            mm = re.match(r"^elseif\b", rest, re.I)
            if mm:
                c2, p2 = _parse_paren_after(rest, 6)
                b2, p2 = _parse_block_after(rest, p2)
                if _cond(ctx, c2):
                    return _body(ctx, b2, steps)
                rest = rest[p2:].strip()
                continue
            mm = re.match(r"^else\b", rest, re.I)
            if mm:
                b2, p2 = _parse_block_after(rest, 4)
                return _body(ctx, b2, steps)
            break
        return []
    if _starts_kw(stmt, "foreach") and re.match(r"^foreach\s*\(", stmt, re.I):
        head, pos = _parse_paren_after(stmt, 7)
        blk, _ = _parse_block_after(stmt, pos)
        mm = re.match(r"^\s*\$(\w+)\s+in\s+(.+)$", head, re.S | re.I)
        if not mm:
            raise _err("Unexpected token in foreach statement: expected ($item in <collection>).")
        items = as_list(eval_pipeline_or_expr(ctx, mm.group(2)))
        out: list = []
        for it in items:
            set_var(ctx, mm.group(1), it)
            try:
                out += _body(ctx, blk, steps)
            except _Continue:
                continue
            except _Break:
                break
        return out
    if _starts_kw(stmt, "for") and re.match(r"^for\s*\(", stmt, re.I):
        from .windows_ps import split_top
        head, pos = _parse_paren_after(stmt, 3)
        blk, _ = _parse_block_after(stmt, pos)
        parts = split_top(head, ";")
        if len(parts) != 3:
            raise _err("A for statement needs (init; condition; iterator).")
        run_statement(ctx, parts[0], steps)
        out = []
        while _cond(ctx, parts[1]):
            try:
                out += _body(ctx, blk, steps)
            except _Continue:
                pass
            except _Break:
                break
            steps[0] += 1
            if steps[0] > MAX_STEPS:
                raise _err("The script exceeded the lab console's step limit (possible endless loop).", "OperationStopped", "ScriptTooLong")
            run_statement(ctx, parts[2], steps)
        return out
    if _starts_kw(stmt, "while") and re.match(r"^while\s*\(", stmt, re.I):
        cond, pos = _parse_paren_after(stmt, 5)
        blk, _ = _parse_block_after(stmt, pos)
        out = []
        while _cond(ctx, cond):
            steps[0] += 1
            if steps[0] > MAX_STEPS:
                raise _err("The script exceeded the lab console's step limit (possible endless loop).", "OperationStopped", "ScriptTooLong")
            try:
                out += _body(ctx, blk, steps)
            except _Continue:
                continue
            except _Break:
                break
        return out
    if _starts_kw(stmt, "try") and re.match(r"^try\s*\{", stmt, re.I):
        blk, pos = _parse_block_after(stmt, 3)
        rest = stmt[pos:].strip()
        catch_blk = fin_blk = None
        mm = re.match(r"^catch\b[^{]*", rest, re.I)
        if mm:
            catch_blk, p2 = _parse_block_after(rest, mm.end())
            rest = rest[p2:].strip()
        if re.match(r"^finally\b", rest, re.I):
            fin_blk, _ = _parse_block_after(rest, 7)
        out = []
        try:
            out = _body(ctx, blk, steps)
        except PSError as e:
            if catch_blk is None:
                raise
            ctx.vars["_"] = {"_t": "ErrorRecord", "Exception": {"Message": e.message}, "Message": e.message,
                             "CategoryInfo": e.category, "FullyQualifiedErrorId": e.fqid}
            out = _body(ctx, catch_blk, steps)
        finally:
            if fin_blk is not None:
                _body(ctx, fin_blk, steps)
        return out
    if low.startswith("function ") or low.startswith("class ") or low.startswith("param(") or low.startswith("param ") or _starts_kw(stmt, "switch") \
            or _starts_kw(stmt, "do"):
        kw = low.split()[0].split("(")[0]
        raise _err(f"'{kw}' is not supported in this lab console. Use the cmdlets directly, a foreach/if/while loop, or ForEach-Object.",
                   "NotImplemented", "NotSupportedException")
    if low == "break" or low.startswith("break "):
        raise _Break()
    if low == "continue" or low.startswith("continue "):
        raise _Continue()
    if low == "return" or low.startswith("return ") or low.startswith("return("):
        val = eval_pipeline_or_expr(ctx, stmt[6:]) if stmt[6:].strip() else None
        raise _Return(val)
    if _starts_kw(stmt, "throw"):
        v = eval_pipeline_or_expr(ctx, stmt[5:]) if stmt[5:].strip() else "ScriptHalted"
        from .windows_ps import PSError as _E
        raise _E(to_str(v), "", "OperationStopped", "RuntimeException")
    am = re.match(r"^\$(\w+(?::\w+)?)((?:\.[A-Za-z_]\w*)?)\s*(\+=|-=|\*=|/=|=)(?!=)\s*(.*)$", stmt, re.S)
    if am:
        name, member, op, rhs = am.groups()
        val = eval_pipeline_or_expr(ctx, rhs)
        if member:
            tgt = get_var(ctx, name)
            if isinstance(tgt, dict):
                tgt[member[1:]] = val
            return []
        if op != "=":
            cur = get_var(ctx, name)
            val = _P._arith(op[0], lambda: cur, lambda: val)()
        set_var(ctx, name, val)
        return []
    am = re.match(r"^\$(\w+)\s*(\+\+|--)$", stmt)
    if am:
        set_var(ctx, am.group(1), _num(get_var(ctx, am.group(1))) + (1 if am.group(2) == "++" else -1))
        return []
    return _pipeline_out(ctx, stmt)


def _pipeline_out(ctx, stmt: str) -> list:
    from .windows_ps import _run_pipeline, split_top
    return _run_pipeline(ctx, split_top(stmt, "|"))


_CMD_WORD = re.compile(r"^[A-Za-z][\w\.\-]*")


def looks_like_command(ctx, text: str) -> bool:
    from .windows_ps import ALIASES, CMDLETS, EXTERNALS
    t = text.strip()
    mm = _CMD_WORD.match(t)
    if not mm:
        return t.startswith("&") or t.startswith(".\\")
    w = mm.group(0).lower()
    if w in ("true", "false", "null"):
        return False
    w = ALIASES.get(w, w)
    return w in CMDLETS or w in EXTERNALS or (w.endswith(".exe") and w[:-4] in EXTERNALS) or "-" in w or w in _KNOWN_EXTERNAL_WORDS


_KNOWN_EXTERNAL_WORDS = {"ipconfig", "ping", "hostname", "whoami", "nslookup", "net", "icacls", "systeminfo", "gpupdate", "sfc", "dism", "wevtutil",
                         "netsh", "tasklist", "taskkill", "netstat", "arp", "route", "tracert", "w32tm", "schtasks", "repadmin", "nltest", "klist",
                         "certutil", "reg", "wmic", "robocopy", "shutdown", "diskpart", "chkdsk", "cmd", "powershell", "pwsh", "cls", "type", "dir",
                         "echo", "ls", "cd", "pwd", "cat", "set", "start", "findstr", "more", "sort", "where", "gpresult", "manage-bde", "dcdiag",
                         "dnscmd", "winrm", "dsquery", "ver", "vol", "tree", "attrib", "copy", "move", "del", "ren", "md", "mkdir", "rd", "rmdir",
                         "xcopy", "sc", "sc.exe", "clear", "exit"}


def eval_pipeline_or_expr(ctx, text: str) -> Any:
    """Right-hand side of an assignment, a condition or a loop collection: a command pipeline or an expression."""
    from .windows_ps import split_top
    t = text.strip()
    if not t:
        return None
    pipeline = len(split_top(t, "|")) > 1 or looks_like_command(ctx, t)
    if pipeline:
        res = unwrap(_pipeline_out(ctx, t))
        return res[0] if len(res) == 1 else (res if res else None)
    return eval_expr(ctx, t)
