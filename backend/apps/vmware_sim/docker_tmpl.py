"""A small Go text/template evaluator for `docker ... --format` / `-f`.

Supports what learners really type: field paths (`.State.Status`), `index`, `len`, `json`, `join`, `println`,
`printf`, `eq/ne/lt/gt/le/ge`, `and/or/not`, `if/else/end`, `range [$k, $v :=] X ... end` (with `.` rebinding),
`with`, variables, pipelines (`X | json`), `title/lower/upper`, string literals, and the `table ` prefix handled by
the caller. A missing key on a map prints `<no value>`; a field of a nil pointer is an error, as in the real CLI.
"""

from __future__ import annotations

import json
import re
from typing import Any


class TemplateError(Exception):
    pass


_TOK = re.compile(r"""\s*(?:(?P<str>"(?:[^"\\]|\\.)*"|`[^`]*`)|(?P<num>-?\d+(?:\.\d+)?)|(?P<var>\$\w*(?:\.[\w.]*)?)|(?P<dot>\.[\w.]*)|(?P<word>[A-Za-z_]\w*)|(?P<pipe>\|)|(?P<lp>\()|(?P<rp>\))|(?P<assign>:=|=)|(?P<comma>,))""")


def _lex_action(src: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    src = src.strip()
    while pos < len(src):
        m = _TOK.match(src, pos)
        if not m or m.end() == pos:
            raise TemplateError(f"unexpected character in action: {src[pos:pos + 10]!r}")
        pos = m.end()
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
    return out


def _parse_text(fmt: str) -> list:
    """-> nested nodes: ("text", s) | ("action", tokens) | ("if"/"range"/"with", tokens, body, else_body)."""
    root: list = []
    stack: list[tuple[str, list, list | None, list]] = []
    cur = root
    pos = 0
    pat = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}", re.S)
    for m in pat.finditer(fmt):
        text = fmt[pos:m.start()]
        if m.group(0).startswith("{{-"):
            text = text.rstrip()
        if text:
            cur.append(("text", text.replace("\\n", "\n").replace("\\t", "\t")))
        pos = m.end()
        body = m.group(1)
        if body.startswith("/*"):
            continue
        head = body.split(None, 1)[0] if body else ""
        rest = body[len(head):].strip() if body else ""
        if head in ("if", "range", "with"):
            node = [head, _lex_action(rest), [], None]
            cur.append(node)
            stack.append((head, cur, None, node))
            cur = node[2]
        elif head == "else":
            if not stack:
                raise TemplateError("unexpected {{else}}")
            node = stack[-1][3]
            if rest.startswith("if "):
                inner = ["if", _lex_action(rest[3:]), [], None]
                node[3] = [inner]
                stack[-1] = (stack[-1][0], stack[-1][1], None, inner)
                # an `else if` chain closes with a single `end`
                stack[-1] = ("elif", stack[-1][1], None, inner)
                cur = inner[2]
            else:
                node[3] = []
                cur = node[3]
        elif head == "end":
            if not stack:
                raise TemplateError("unexpected {{end}}")
            while stack and stack[-1][0] == "elif":
                _, parent, _, _ = stack.pop()
                cur = parent
            if not stack:
                raise TemplateError("unexpected {{end}}")
            _, parent, _, _ = stack.pop()
            cur = parent
        else:
            cur.append(("action", _lex_action(body)))
    tail = fmt[pos:]
    if tail:
        cur.append(("text", tail.replace("\\n", "\n").replace("\\t", "\t")))
    if stack:
        raise TemplateError("unexpected EOF: missing {{end}}")
    return root


class GoStruct(dict):
    """A dict that prints like a Go struct (`{json-file map[]}`), in declaration order, instead of like a map."""


class _Missing:
    pass


MISSING = _Missing()


def _field(cur: Any, name: str) -> Any:
    if cur is None:
        raise TemplateError(f"nil pointer evaluating field {name}")
    if isinstance(cur, dict):
        return cur.get(name, MISSING)
    if isinstance(cur, list):
        raise TemplateError(f"can't evaluate field {name} in type []interface {{}}")
    raise TemplateError(f"can't evaluate field {name} in type {type(cur).__name__}")


def _path(cur: Any, path: str) -> Any:
    for seg in [s for s in path.split(".") if s]:
        if cur is MISSING:
            return MISSING
        cur = _field(cur, seg)
    return cur


def _truthy(v: Any) -> bool:
    if v is MISSING or v is None:
        return False
    if isinstance(v, (list, dict, str)):
        return len(v) > 0
    return bool(v)


def _str(v: Any) -> str:
    if v is MISSING:
        return "<no value>"
    if v is None:
        return "<nil>"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, GoStruct):
        return "{" + " ".join(_str(x) for x in v.values()) + "}"
    if isinstance(v, (dict, list)):
        if isinstance(v, list):
            return "[" + " ".join(_str(x) for x in v) + "]"
        return "map[" + " ".join(f"{k}:{_str(x)}" for k, x in sorted(v.items())) + "]"
    return str(v)


def _printf(fmt: str, *args: Any) -> str:
    it = iter(args)

    def sub(m: re.Match) -> str:
        spec = m.group(1)
        if spec == "%":
            return "%"
        try:
            v = next(it)
        except StopIteration:
            return "%!" + spec + "(MISSING)"
        if spec == "v" or spec == "s":
            return _str(v)
        if spec == "d":
            return str(int(v))
        if spec == "q":
            return json.dumps(_str(v))
        if spec.endswith("f"):
            return ("%" + spec) % float(v)
        return _str(v)
    return re.sub(r"%([-+# 0-9.]*[a-zA-Z%])", sub, fmt)


def _cmp(a: Any, b: Any) -> int:
    try:
        return (a > b) - (a < b)
    except TypeError:
        return (str(a) > str(b)) - (str(a) < str(b))


_FUNCS = {
    "len": lambda x: len(x) if x not in (None, MISSING) else 0,
    "json": lambda x: json.dumps(None if x is MISSING else x, separators=(",", ":")),
    "join": lambda xs, sep: sep.join(_str(x) for x in (xs or [])),
    "split": lambda s, sep: str(s).split(sep),
    "lower": lambda s: _str(s).lower(), "upper": lambda s: _str(s).upper(), "title": lambda s: _str(s).title(),
    "println": lambda *a: " ".join(_str(x) for x in a) + "\n", "print": lambda *a: "".join(_str(x) for x in a),
    "printf": _printf,
    "not": lambda x: not _truthy(x),
    "eq": lambda a, *b: any(a == x for x in b),
    "ne": lambda a, b: a != b,
    "lt": lambda a, b: _cmp(a, b) < 0, "le": lambda a, b: _cmp(a, b) <= 0,
    "gt": lambda a, b: _cmp(a, b) > 0, "ge": lambda a, b: _cmp(a, b) >= 0,
    "truncate": lambda s, n: _str(s)[: int(n)],
    "slice": lambda s, a=0, b=None: s[int(a):(None if b is None else int(b))],
    "html": lambda s: _str(s), "urlquery": lambda s: _str(s),
}


class _Eval:
    def __init__(self, data: Any) -> None:
        self.data = data
        self.vars: dict[str, Any] = {"$": data}

    # expression grammar: pipeline := command ('|' command)* ; command := term+ ; term := literal | path | (pipeline)
    def pipeline(self, toks: list[tuple[str, str]], dot: Any) -> Any:
        cmds: list[list[tuple[str, str]]] = [[]]
        depth = 0
        for t in toks:
            if t[0] == "lp":
                depth += 1
            elif t[0] == "rp":
                depth -= 1
            if t[0] == "pipe" and depth == 0:
                cmds.append([])
            else:
                cmds[-1].append(t)
        val: Any = None
        for i, cmd in enumerate(cmds):
            val = self.command(cmd, dot, val if i else MISSING_ARG)
        return val

    def command(self, toks: list[tuple[str, str]], dot: Any, piped: Any) -> Any:
        if not toks:
            raise TemplateError("missing value for command")
        terms = self.split_terms(toks)
        head = terms[0]
        if len(head) == 1 and head[0][0] == "word" and head[0][1] in _FUNCS | {"index": 1}:
            name = head[0][1]
            args = [self.term(t, dot) for t in terms[1:]]
            if piped is not MISSING_ARG:
                args.append(piped)
            if name == "index":
                cur = args[0]
                for k in args[1:]:
                    if cur is None or cur is MISSING:
                        raise TemplateError("index of untyped nil")
                    if isinstance(cur, list):
                        cur = cur[int(k)] if 0 <= int(k) < len(cur) else (_ for _ in ()).throw(TemplateError(f"error calling index: index out of range: {k}"))
                    else:
                        cur = cur.get(k, MISSING) if isinstance(cur, dict) else MISSING
                return cur
            if name in ("and", "or"):
                pass
            return _FUNCS[name](*args)
        if len(head) == 1 and head[0][0] == "word" and head[0][1] in ("and", "or"):
            args = [self.term(t, dot) for t in terms[1:]]
            if piped is not MISSING_ARG:
                args.append(piped)
            res = args[0]
            for a in args:
                res = a
                if head[0][1] == "and" and not _truthy(a):
                    return a
                if head[0][1] == "or" and _truthy(a):
                    return a
            return res
        if len(terms) == 1 and piped is MISSING_ARG:
            return self.term(head, dot)
        if len(head) == 1 and head[0][0] == "word":
            raise TemplateError(f"function \"{head[0][1]}\" not defined")
        raise TemplateError("can't give argument to non-function")

    def split_terms(self, toks: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
        terms: list[list[tuple[str, str]]] = []
        i = 0
        while i < len(toks):
            if toks[i][0] == "lp":
                depth, j = 1, i + 1
                while j < len(toks) and depth:
                    depth += (toks[j][0] == "lp") - (toks[j][0] == "rp")
                    j += 1
                terms.append(toks[i:j])
                i = j
            else:
                terms.append([toks[i]])
                i += 1
        return terms

    def term(self, term: list[tuple[str, str]], dot: Any) -> Any:
        kind, text = term[0]
        if kind == "lp":
            return self.pipeline(term[1:-1], dot)
        if kind == "str":
            return json.loads(text) if text.startswith('"') else text[1:-1]
        if kind == "num":
            return float(text) if "." in text else int(text)
        if kind == "dot":
            return _path(dot, text) if text != "." else dot
        if kind == "var":
            name, _, rest = text.partition(".")
            if name not in self.vars:
                raise TemplateError(f"undefined variable: {name}")
            return _path(self.vars[name], rest) if rest else self.vars[name]
        if kind == "word":
            if text in ("true", "false"):
                return text == "true"
            if text == "nil":
                return None
            if text in _FUNCS:
                return _FUNCS[text]()
            raise TemplateError(f"function \"{text}\" not defined")
        raise TemplateError(f"unexpected token {text}")

    def run(self, nodes: list, dot: Any, out: list[str]) -> None:
        for node in nodes:
            if node[0] == "text":
                out.append(node[1])
            elif node[0] == "action":
                toks = node[1]
                if len(toks) >= 3 and toks[0][0] == "var" and toks[1][0] == "assign":
                    self.vars[toks[0][1]] = self.pipeline(toks[2:], dot)
                    continue
                out.append(_str(self.pipeline(toks, dot)))
            elif node[0] == "if":
                if _truthy(self.pipeline(node[1], dot)):
                    self.run(node[2], dot, out)
                elif node[3] is not None:
                    self.run(node[3], dot, out)
            elif node[0] == "with":
                v = self.pipeline(node[1], dot)
                if _truthy(v):
                    self.run(node[2], v, out)
                elif node[3] is not None:
                    self.run(node[3], dot, out)
            elif node[0] == "range":
                toks = node[1]
                kvar = vvar = None
                if any(t[0] == "assign" for t in toks):
                    k = next(i for i, t in enumerate(toks) if t[0] == "assign")
                    names = [t[1] for t in toks[:k] if t[0] == "var"]
                    toks = toks[k + 1:]
                    if len(names) == 2:
                        kvar, vvar = names
                    elif names:
                        vvar = names[0]
                coll = self.pipeline(toks, dot)
                items: list[tuple[Any, Any]]
                if isinstance(coll, dict):
                    items = sorted(coll.items())
                elif isinstance(coll, list):
                    items = list(enumerate(coll))
                else:
                    items = []
                if not items:
                    if node[3] is not None:
                        self.run(node[3], dot, out)
                    continue
                for k, v in items:
                    if kvar:
                        self.vars[kvar] = k
                    if vvar:
                        self.vars[vvar] = v
                    self.run(node[2], v, out)


MISSING_ARG = object()


def render(fmt: str, data: Any) -> str:
    """Render one object. Raises TemplateError on a template the real CLI would reject."""
    nodes = _parse_text(fmt)
    out: list[str] = []
    _Eval(data).run(nodes, data, out)
    return "".join(out)
