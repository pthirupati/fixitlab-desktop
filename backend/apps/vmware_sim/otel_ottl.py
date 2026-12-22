"""A small, strict interpreter for the subset of OTTL (OpenTelemetry Transformation Language) the lab Collector uses.

Conditions (filter processor) and statements (transform processor) are PARSED when the Collector configuration is
loaded, so a typo is a configuration error exactly as in the real Collector, and they are EVALUATED against telemetry
items (a span, a metric point, a log record) to decide what is dropped or rewritten.

Supported: literals (strings, ints, floats, true/false/nil), paths (`name`, `kind`, `status.code`, `status.message`,
`attributes["k"]`, `resource.attributes["k"]`, `body`, `severity_text`), the enums SPAN_KIND_* and STATUS_CODE_*,
comparison operators, `and` / `or` / `not`, parentheses, and the functions IsMatch, HasPrefix, HasSuffix, Len, Concat,
ToLowerCase in conditions; editors set, delete_key, delete_matching_keys, keep_keys, replace_pattern, truncate_all in
statements with an optional `where`. This is NOT the full language (no converters beyond those listed, no math).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SPAN_KINDS = {"SPAN_KIND_UNSPECIFIED": 0, "SPAN_KIND_INTERNAL": 1, "SPAN_KIND_SERVER": 2, "SPAN_KIND_CLIENT": 3,
              "SPAN_KIND_PRODUCER": 4, "SPAN_KIND_CONSUMER": 5}
STATUS_CODES = {"STATUS_CODE_UNSET": 0, "STATUS_CODE_OK": 1, "STATUS_CODE_ERROR": 2}
ENUMS = {**SPAN_KINDS, **STATUS_CODES}
CONDITION_FUNCS = {"IsMatch": 2, "HasPrefix": 2, "HasSuffix": 2, "Len": 1, "ToLowerCase": 1, "Concat": None}
EDITORS = {"set": 2, "delete_key": 2, "delete_matching_keys": 2, "keep_keys": 2, "replace_pattern": 3, "truncate_all": 2}


class OttlError(ValueError):
    pass


_TOKEN = re.compile(r'''\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>-?\d+\.\d+|-?\d+)|(?P<id>[A-Za-z_][A-Za-z0-9_.]*)'''
                    r'''|(?P<op>==|!=|>=|<=|>|<|\(|\)|\[|\]|,|=))''')


def _tokenize(src: str) -> list[tuple[str, str]]:
    toks, pos = [], 0
    src = src.strip()
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m or m.end() == pos:
            raise OttlError(f'unexpected character {src[pos:pos + 1]!r} at position {pos + 1}')
        kind = m.lastgroup
        toks.append((kind, m.group(kind)))
        pos = m.end()
    return toks


@dataclass
class Lit:
    v: Any


@dataclass
class Path:
    scope: str          # "item" | "resource"
    field: str          # name, kind, status.code, attributes, body ...
    key: str | None = None


@dataclass
class Call:
    fn: str
    args: list
    ast_kind: str = "call"


class _Parser:
    def __init__(self, src: str):
        self.t = _tokenize(src)
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, kind=None, val=None):
        k, v = self.peek()
        if k is None or (kind and k != kind) or (val is not None and v != val):
            raise OttlError(f"expected {val or kind} but found {v if v is not None else 'end of statement'}")
        self.i += 1
        return v

    def at_end(self):
        return self.i >= len(self.t)

    # condition grammar --------------------------------------------------------------
    def expr(self):
        node = self.and_()
        while self.peek() == ("id", "or"):
            self.i += 1
            node = ("or", node, self.and_())
        return node

    def and_(self):
        node = self.not_()
        while self.peek() == ("id", "and"):
            self.i += 1
            node = ("and", node, self.not_())
        return node

    def not_(self):
        if self.peek() == ("id", "not"):
            self.i += 1
            return ("not", self.not_())
        return self.cmp()

    def cmp(self):
        left = self.value()
        k, v = self.peek()
        if k == "op" and v in ("==", "!=", ">", "<", ">=", "<="):
            self.i += 1
            return ("cmp", v, left, self.value())
        return left

    def value(self):
        k, v = self.peek()
        if k == "op" and v == "(":
            self.i += 1
            node = self.expr()
            self.take("op", ")")
            return node
        if k == "op" and v == "[":
            self.i += 1
            items = []
            while self.peek() != ("op", "]"):
                items.append(self.value())
                if self.peek() == ("op", ","):
                    self.i += 1
            self.take("op", "]")
            return ("list", items)
        if k == "str":
            self.i += 1
            return Lit(bytes(v[1:-1], "utf-8").decode("unicode_escape"))
        if k == "num":
            self.i += 1
            return Lit(float(v) if "." in v else int(v))
        if k == "id":
            self.i += 1
            if v in ("true", "false"):
                return Lit(v == "true")
            if v == "nil":
                return Lit(None)
            if self.peek() == ("op", "("):
                self.i += 1
                args = []
                while self.peek() != ("op", ")"):
                    if self.peek()[0] is None:
                        raise OttlError(f"unterminated call to {v}")
                    args.append(self.value())
                    if self.peek() == ("op", ","):
                        self.i += 1
                self.take("op", ")")
                return Call(v, args)
            if v in ENUMS:
                return Lit(ENUMS[v])
            return self.path(v)
        raise OttlError(f"unexpected {v if v is not None else 'end of statement'}")

    def path(self, ident: str):
        scope = "item"
        if ident.startswith("resource."):
            scope, ident = "resource", ident[len("resource."):]
        if ident.startswith(("span.", "metric.", "datapoint.", "log.")):
            ident = ident.split(".", 1)[1]
        key = None
        if self.peek() == ("op", "["):
            self.i += 1
            key = self.take("str")[1:-1]
            self.take("op", "]")
        base = ident
        if base not in ("name", "kind", "status.code", "status.message", "attributes", "body", "severity_text", "description",
                        "unit", "time_unix_nano"):
            raise OttlError(f'undefined path "{ident}"')
        if base == "attributes" and key is None and scope == "item" and self.peek() != ("op", ","):
            pass
        return Path(scope, base, key)


def _check_call(node):
    if isinstance(node, Call):
        if node.fn not in CONDITION_FUNCS:
            raise OttlError(f'undefined function "{node.fn}"')
        want = CONDITION_FUNCS[node.fn]
        if want is not None and len(node.args) != want:
            raise OttlError(f"invalid arguments: {node.fn} takes {want} argument(s), got {len(node.args)}")
        for a in node.args:
            _check_call(a)
    elif isinstance(node, tuple):
        for a in node[1:]:
            if isinstance(a, (tuple, Call)):
                _check_call(a)
            elif isinstance(a, list):
                for x in a:
                    _check_call(x)


def parse_condition(src: str):
    p = _Parser(src)
    try:
        node = p.expr()
        if not p.at_end():
            raise OttlError(f"unexpected {p.peek()[1]!r}")
    except OttlError as exc:
        raise OttlError(f'unable to parse OTTL condition "{src}": {exc}') from None
    try:
        _check_call(node)
    except OttlError as exc:
        raise OttlError(f'unable to parse OTTL condition "{src}": {exc}') from None
    return node


def _get(path: Path, item: dict):
    if path.scope == "resource":
        res = item.get("res") or {}
        return res.get(path.key) if path.key is not None else res
    f = path.field
    if f == "attributes":
        a = item.get("attrs") or {}
        return a.get(path.key) if path.key is not None else a
    return {"name": item.get("name"), "kind": item.get("kind"), "status.code": item.get("status_code"),
            "status.message": item.get("status_msg"), "body": item.get("body"), "severity_text": item.get("severity"),
            "description": item.get("description"), "unit": item.get("unit"),
            "time_unix_nano": item.get("time")}.get(f)


def _val(node, item):
    if isinstance(node, Lit):
        return node.v
    if isinstance(node, Path):
        return _get(node, item)
    if isinstance(node, Call):
        a = [_val(x, item) for x in node.args]
        s = lambda x: "" if x is None else str(x)  # noqa: E731
        if node.fn == "IsMatch":
            try:
                return re.search(a[1], s(a[0])) is not None
            except re.error:
                return False
        if node.fn == "HasPrefix":
            return s(a[0]).startswith(s(a[1]))
        if node.fn == "HasSuffix":
            return s(a[0]).endswith(s(a[1]))
        if node.fn == "Len":
            return len(a[0]) if a[0] is not None else 0
        if node.fn == "ToLowerCase":
            return s(a[0]).lower()
        if node.fn == "Concat":
            return (a[-1] if a else "").join(s(x) for x in (a[0] if a and isinstance(a[0], list) else a[:-1]))
    if isinstance(node, tuple):
        op = node[0]
        if op == "list":
            return [_val(x, item) for x in node[1]]
        if op == "or":
            return bool(_val(node[1], item)) or bool(_val(node[2], item))
        if op == "and":
            return bool(_val(node[1], item)) and bool(_val(node[2], item))
        if op == "not":
            return not bool(_val(node[1], item))
        if op == "cmp":
            l, r = _val(node[2], item), _val(node[3], item)
            c = node[1]
            if c == "==":
                return l == r
            if c == "!=":
                return l != r
            if l is None or r is None:
                return False
            try:
                return {">": l > r, "<": l < r, ">=": l >= r, "<=": l <= r}[c]
            except TypeError:
                return False
    return None


def eval_condition(node, item: dict) -> bool:
    return bool(_val(node, item))


# ------------------------------------------------------------------------------------------------ statements

def parse_statement(src: str):
    p = _Parser(src)
    try:
        fn = p.take("id")
        if fn not in EDITORS:
            raise OttlError(f'undefined function "{fn}"')
        p.take("op", "(")
        args = []
        while p.peek() != ("op", ")"):
            if p.peek()[0] is None:
                raise OttlError("unterminated function call")
            args.append(p.value())
            if p.peek() == ("op", ","):
                p.i += 1
        p.take("op", ")")
        if len(args) != EDITORS[fn]:
            raise OttlError(f"invalid arguments: {fn} takes {EDITORS[fn]} argument(s), got {len(args)}")
        for a in args:
            if isinstance(a, (Call, tuple)):
                _check_call(a)
        where = None
        if p.peek() == ("id", "where"):
            p.i += 1
            where = p.expr()
            _check_call(where)
        if not p.at_end():
            raise OttlError(f"unexpected {p.peek()[1]!r}")
    except OttlError as exc:
        raise OttlError(f'unable to parse OTTL statement "{src}": {exc}') from None
    if fn in ("set", "delete_key", "delete_matching_keys", "keep_keys", "replace_pattern", "truncate_all"):
        tgt = args[0]
        if not isinstance(tgt, Path) or tgt.field not in ("attributes", "name", "body", "status.code", "status.message"):
            raise OttlError(f'unable to parse OTTL statement "{src}": first argument of {fn} must be a path you can write to')
    return (fn, args, where)


def apply_statement(stmt, item: dict) -> None:
    fn, args, where = stmt
    if where is not None and not eval_condition(where, item):
        return
    tgt = args[0]
    bucket = item.setdefault("res" if tgt.scope == "resource" else "attrs", {})
    if fn == "set":
        v = _val(args[1], item)
        if tgt.field == "attributes" and tgt.key is not None:
            if v is None:
                bucket.pop(tgt.key, None)
            else:
                bucket[tgt.key] = v
        elif tgt.field in ("name", "body"):
            item[tgt.field] = v
        elif tgt.field == "status.code":
            item["status_code"] = v
        elif tgt.field == "status.message":
            item["status_msg"] = v
    elif fn == "delete_key":
        bucket.pop(_val(args[1], item), None)
    elif fn == "delete_matching_keys":
        pat = re.compile(_val(args[1], item))
        for k in [k for k in bucket if pat.search(k)]:
            bucket.pop(k)
    elif fn == "keep_keys":
        keep = set(_val(args[1], item) or [])
        for k in [k for k in bucket if k not in keep]:
            bucket.pop(k)
    elif fn == "replace_pattern":
        pat, repl = _val(args[1], item), _val(args[2], item)
        if tgt.field == "attributes" and tgt.key is not None and isinstance(bucket.get(tgt.key), str):
            bucket[tgt.key] = re.sub(pat, repl, bucket[tgt.key])
        elif tgt.field in ("name", "body") and isinstance(item.get(tgt.field), str):
            item[tgt.field] = re.sub(pat, repl, item[tgt.field])
    elif fn == "truncate_all":
        n = _val(args[1], item)
        for k, v in list(bucket.items()):
            if isinstance(v, str) and isinstance(n, int):
                bucket[k] = v[:n]
