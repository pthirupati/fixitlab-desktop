"""The part of the jq language the labs use, shared by `jq` and `yq`: paths, pipes, iteration, select, map, constructors and
assignment. Anything else is reported as unsupported instead of being answered wrongly."""
from __future__ import annotations

import json
import re

_TOKEN = re.compile(r'\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>-?\d+(?:\.\d+)?)|(?P<op>==|!=|<=|>=|\|=|//|[.|,\[\]{}():?=<>+-])|'
                    r'(?P<name>[A-Za-z_]\w*))')
_FUNCS = {"length", "keys", "keys_unsorted", "sort", "unique", "add", "first", "last", "not", "type", "to_entries", "reverse",
          "tostring", "tonumber", "min", "max", "empty"}
_ARG_FUNCS = {"select", "map", "has", "join", "sort_by", "del", "split", "contains", "startswith", "test"}


class JqError(Exception):
    pass


def _tokens(src: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    src = src.strip()
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m or m.end() == pos:
            raise JqError(f"syntax not supported by this lab terminal near: {src[pos:pos + 20]}")
        out.append((m.lastgroup, m.group(m.lastgroup)))
        pos = m.end()
    return out


class _Parser:
    def __init__(self, src: str):
        self.t, self.i = _tokens(src), 0

    def peek(self) -> str:
        return self.t[self.i][1] if self.i < len(self.t) else ""

    def eat(self, value: str | None = None) -> str:
        tok = self.peek()
        if not tok or (value is not None and tok != value):
            raise JqError(f"syntax error: expected {value or 'more input'}")
        self.i += 1
        return tok

    def pipe(self):
        node = self.comma()
        while self.peek() == "|":
            self.eat()
            node = ("pipe", node, self.comma())
        return node

    def comma(self):
        node = self.assign()
        while self.peek() == ",":
            self.eat()
            node = ("comma", node, self.assign())
        return node

    def assign(self):
        node = self.alt()
        if self.peek() in ("=", "|="):
            op = self.eat()
            return ("assign", node, self.alt(), op)
        return node

    def alt(self):
        node = self.compare()
        while self.peek() == "//":
            self.eat()
            node = ("alt", node, self.compare())
        return node

    def compare(self):
        node = self.term()
        while self.peek() in ("==", "!=", "<", ">", "<=", ">=", "+", "-"):
            op = self.eat()
            node = ("op", op, node, self.term())
        return node

    def term(self):
        kind = self.t[self.i][0] if self.i < len(self.t) else ""
        tok = self.peek()
        if tok == ".":
            self.eat()
            node = ("id",)
            if self.i < len(self.t) and self.t[self.i][0] in ("name", "str"):
                k, v = self.t[self.i]
                self.i += 1
                node = ("field", node, v if k == "name" else json.loads(v))
        elif kind == "str":
            node = ("lit", json.loads(self.eat()))
        elif kind == "num":
            node = ("lit", json.loads(self.eat()))
        elif tok in ("true", "false", "null"):
            node = ("lit", json.loads(self.eat()))
        elif tok == "(":
            self.eat()
            node = self.pipe()
            self.eat(")")
        elif tok == "[":
            self.eat()
            node = ("array", None if self.peek() == "]" else self.pipe())
            self.eat("]")
        elif tok == "{":
            node = self.obj()
        elif tok in _FUNCS:
            node = ("func", self.eat(), None)
        elif tok in _ARG_FUNCS:
            name = self.eat()
            self.eat("(")
            node = ("func", name, self.pipe())
            self.eat(")")
        else:
            raise JqError(f"function or syntax not supported by this lab terminal: {tok or '(end)'}")
        return self.suffix(node)

    def suffix(self, node):
        while True:
            tok = self.peek()
            if tok == ".":
                self.eat()
                if self.peek() == "[":
                    continue
                k, v = self.t[self.i]
                self.i += 1
                node = ("field", node, v if k == "name" else json.loads(v))
            elif tok == "[":
                self.eat()
                if self.peek() == "]":
                    self.eat()
                    node = ("iter", node)
                else:
                    key = self.pipe()
                    self.eat("]")
                    node = ("index", node, key)
            elif tok == "?":
                self.eat()
            else:
                return node

    def obj(self):
        self.eat("{")
        pairs = []
        while self.peek() != "}":
            kind, v = self.t[self.i]
            self.i += 1
            key = json.loads(v) if kind == "str" else v
            if self.peek() == ":":
                self.eat()
                pairs.append((key, self.alt()))
            else:
                pairs.append((key, ("field", ("id",), key)))
            if self.peek() == ",":
                self.eat()
        self.eat("}")
        return ("object", pairs)


def parse(src: str):
    p = _Parser(src or ".")
    node = p.pipe()
    if p.i != len(p.t):
        raise JqError(f"syntax error near: {p.peek()}")
    return node


def _truthy(v) -> bool:
    return v is not None and v is not False


def _paths(node, data) -> list[list]:
    """The paths an assignment's left side names, creating nothing."""
    kind = node[0]
    if kind == "id":
        return [[]]
    if kind == "field":
        return [p + [node[2]] for p in _paths(node[1], data)]
    if kind == "index":
        return [p + [k] for p in _paths(node[1], data) for k in run(node[2], data)]
    if kind == "iter":
        out = []
        for p in _paths(node[1], data):
            cur = _get(data, p)
            out += [p + [k] for k in (range(len(cur)) if isinstance(cur, list) else (cur or {}))]
        return out
    raise JqError("invalid path expression on the left of an assignment")


def _get(data, path):
    for k in path:
        if isinstance(data, dict):
            data = data.get(k)
        elif isinstance(data, list) and isinstance(k, int) and -len(data) <= k < len(data):
            data = data[k]
        else:
            return None
    return data


def _set(data, path, value):
    if not path:
        return value
    key, rest = path[0], path[1:]
    if isinstance(key, int):
        data = list(data or [])
        if key > 10000:
            raise JqError("array index too large")
        data += [None] * (key + 1 - len(data))
        data[key] = _set(data[key], rest, value)
    else:
        if data is not None and not isinstance(data, dict):
            raise JqError(f"Cannot index {type(data).__name__} with \"{key}\"")
        data = dict(data or {})
        data[key] = _set(data.get(key), rest, value)
    return data


def _index(value, key):
    if value is None:
        return None
    if isinstance(value, dict) and isinstance(key, str):
        return value.get(key)
    if isinstance(value, list) and isinstance(key, int):
        return value[key] if -len(value) <= key < len(value) else None
    raise JqError(f"Cannot index {_type(value)} with {json.dumps(key)}")


def _type(v) -> str:
    return {dict: "object", list: "array", str: "string", bool: "boolean", type(None): "null"}.get(type(v), "number")


def run(node, value) -> list:
    kind = node[0]
    if kind == "id":
        return [value]
    if kind == "lit":
        return [node[1]]
    if kind == "field":
        return [_index(v, node[2]) for v in run(node[1], value)]
    if kind == "index":
        return [_index(v, k) for v in run(node[1], value) for k in run(node[2], value)]
    if kind == "iter":
        out = []
        for v in run(node[1], value):
            if not isinstance(v, (list, dict)):
                raise JqError(f"Cannot iterate over {_type(v)}")
            out += v if isinstance(v, list) else list(v.values())
        return out
    if kind == "pipe":
        return [o for v in run(node[1], value) for o in run(node[2], v)]
    if kind == "comma":
        return run(node[1], value) + run(node[2], value)
    if kind == "alt":
        got = [v for v in run(node[1], value) if _truthy(v)]
        return got or run(node[2], value)
    if kind == "array":
        return [[] if node[1] is None else run(node[1], value)]
    if kind == "object":
        out = [{}]
        for key, expr in node[1]:
            out = [{**o, key: v} for o in out for v in run(expr, value)]
        return out
    if kind == "assign":
        result = value
        for path in _paths(node[1], value):
            source = _get(value, path) if node[3] == "|=" else value
            new = run(node[2], source)
            result = _set(result, path, new[0] if new else None)
        return [result]
    if kind == "op":
        op, out = node[1], []
        for a in run(node[2], value):
            for b in run(node[3], value):
                try:
                    out.append({"==": lambda: a == b, "!=": lambda: a != b, "<": lambda: a < b, ">": lambda: a > b,
                                "<=": lambda: a <= b, ">=": lambda: a >= b, "+": lambda: b if a is None else a if b is None else
                                {**a, **b} if isinstance(a, dict) else a + b, "-": lambda: a - b}[op]())
                except TypeError:
                    raise JqError(f"{_type(a)} and {_type(b)} cannot be combined with {op}") from None
        return out
    name, arg = node[1], node[2]
    try:
        if name == "select":
            return [value for c in run(arg, value) if _truthy(c)]
        if name == "map":
            return [[o for v in (value.values() if isinstance(value, dict) else value) for o in run(arg, v)]]
        if name == "del":
            result = value
            for path in reversed(_paths(arg, value)):
                if path:
                    parent = _get(result, path[:-1])
                    if isinstance(parent, dict):
                        result = _set(result, path[:-1], {k: v for k, v in parent.items() if k != path[-1]})
                    elif isinstance(parent, list):
                        result = _set(result, path[:-1], [v for i, v in enumerate(parent) if i != path[-1]])
            return [result]
        if arg is not None:
            a = run(arg, value)[0]
            if name == "has":
                return [a in value if isinstance(value, dict) else 0 <= a < len(value)]
            if name == "join":
                return [a.join("" if v is None else v if isinstance(v, str) else json.dumps(v) for v in value)]
            if name == "sort_by":
                return [sorted(value, key=lambda v: json.dumps(run(arg, v)))]
            if name == "split":
                return [value.split(a)]
            if name == "contains":
                return [a in value]
            if name == "startswith":
                return [value.startswith(a)]
            if name == "test":
                return [bool(re.search(a[:200], value[:5000]))]
        if name == "empty":
            return []
        if name == "length":
            return [0 if value is None else abs(value) if isinstance(value, (int, float)) else len(value)]
        if name in ("keys", "keys_unsorted"):
            keys = list(range(len(value))) if isinstance(value, list) else list(value)
            return [sorted(keys) if name == "keys" else keys]
        if name == "add":
            total = None
            for v in (value.values() if isinstance(value, dict) else value):
                total = v if total is None else {**total, **v} if isinstance(v, dict) else total + v
            return [total]
        if name == "to_entries":
            return [[{"key": k, "value": v} for k, v in value.items()]]
        return [{"sort": lambda: sorted(value, key=json.dumps), "unique": lambda: [json.loads(x) for x in sorted({json.dumps(v) for v in value})],
                 "first": lambda: value[0], "last": lambda: value[-1], "not": lambda: not _truthy(value), "type": lambda: _type(value),
                 "reverse": lambda: list(reversed(value)), "min": lambda: min(value), "max": lambda: max(value),
                 "tostring": lambda: value if isinstance(value, str) else json.dumps(value), "tonumber": lambda: float(value)}[name]()]
    except (TypeError, AttributeError, KeyError, IndexError, ValueError, re.error):
        raise JqError(f"{name} cannot be applied to {_type(value)}") from None
