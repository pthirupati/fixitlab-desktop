"""A small, real PromQL parser and evaluator for the graded monitoring labs.

It parses the language (selectors with =, !=, =~, !~, range vectors, offset, binary operators with the real precedence and
`on / ignoring / group_left / group_right / bool`, set operators, aggregations with `by` / `without` in either position,
function calls) and evaluates it against a *series store* supplied by the caller. A parse error is a real parse error.

What it models, and what it does not (the labs repeat this in their limitations):
  * A store entry is {"labels": {... "__name__": m}, "kind": "counter" | "gauge", "value": float, "rate": float,
    "interval": float}. A counter has a constant per-second `rate`; a gauge a constant `value`. There is no history.
  * `rate/increase/irate` need at least two samples in the window: with a scrape interval I the window must be >= 2*I,
    otherwise the series is dropped from the result (Prometheus returns nothing for a window holding < 2 samples).
    Extrapolation at the window edges is not modelled, so a rate is exactly the series' slope.
  * No staleness handling, subqueries, `@` modifier, native histograms or `count_values`/`topk` ties.
"""

from __future__ import annotations

import math
import re
from typing import Callable

NAN = float("nan")
INF = float("inf")


class PromQLError(Exception):
    pass


# ── lexer ───────────────────────────────────────────────────────────────────

_DUR = re.compile(r"(\d+)(ms|s|m|h|d|w|y)")
_UNIT = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}
_TOK = re.compile(r"""
    (?P<ws>\s+|\#[^\n]*)
  | (?P<range>\[[^\]]*\])
  | (?P<dur>\d+(?:ms|s|m|h|d|w|y)(?:\d+(?:ms|s|m|h|d|w|y))*(?![\w.]))
  | (?P<num>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`[^`]*`)
  | (?P<id>[a-zA-Z_:][a-zA-Z0-9_:]*)
  | (?P<op>==|!=|>=|<=|=~|!~|[-+*/%^<>=(){},@])
""", re.X)


def parse_duration(text: str) -> float:
    text = text.strip()
    if not text:
        raise PromQLError("parse error: missing duration")
    total, pos = 0.0, 0
    for m in _DUR.finditer(text):
        if m.start() != pos:
            raise PromQLError(f"parse error: bad duration {text!r}")
        total += int(m.group(1)) * _UNIT[m.group(2)]
        pos = m.end()
    if pos != len(text):
        raise PromQLError(f"parse error: bad duration {text!r}")
    return total


def _lex(src: str) -> list[tuple[str, object]]:
    out, pos = [], 0
    while pos < len(src):
        m = _TOK.match(src, pos)
        if not m:
            raise PromQLError(f"parse error: unexpected character {src[pos]!r} at position {pos + 1}")
        pos = m.end()
        kind = m.lastgroup
        if kind == "ws":
            continue
        text = m.group()
        if kind == "range":
            head, colon, tail = text[1:-1].partition(":")
            if colon:
                out.append(("subq", (parse_duration(head), parse_duration(tail) if tail.strip() else None)))
            else:
                out.append(("range", parse_duration(head)))
        elif kind == "dur":
            out.append(("dur", parse_duration(text)))
        elif kind == "num":
            out.append(("num", float(int(text, 16)) if text[:2] in ("0x", "0X") else float(text)))
        elif kind == "str":
            body = text[1:-1]
            out.append(("str", body if text[0] == "`" else bytes(body, "utf-8").decode("unicode_escape")))
        else:
            out.append((kind, text))
    out.append(("eof", ""))
    return out


# ── parser (precedence climbing) ────────────────────────────────────────────

AGGS = {"sum", "avg", "min", "max", "count", "stddev", "stdvar", "group", "topk", "bottomk", "quantile", "count_values", "limitk"}
FUNCS = {"rate", "irate", "increase", "delta", "avg_over_time", "sum_over_time", "max_over_time", "min_over_time",
         "count_over_time", "histogram_quantile", "abs", "ceil", "floor", "round", "sqrt", "clamp_min", "clamp_max",
         "absent", "scalar", "vector", "time", "label_replace", "label_join", "sort", "sort_desc", "changes", "resets",
         "predict_linear", "deriv", "idelta", "ln", "exp", "log2", "log10", "sgn", "timestamp", "hour", "minute",
         "day_of_week", "day_of_month", "month", "year", "days_in_month", "absent_over_time", "last_over_time",
         "present_over_time", "stddev_over_time", "stdvar_over_time", "quantile_over_time", "clamp", "sort_by_label",
         "sort_by_label_desc", "holt_winters", "double_exponential_smoothing", "pi", "deg", "rad", "sin", "cos", "tan", "asin", "acos",
         "atan", "sinh", "cosh", "tanh", "asinh", "acosh", "atanh"}
_BIN_PREC = [("or",), ("and", "unless"), ("==", "!=", ">", "<", ">=", "<="), ("+", "-"), ("*", "/", "%"), ("^",)]
_CMP = {"==", "!=", ">", "<", ">=", "<="}


class _P:
    def __init__(self, src: str) -> None:
        self.t, self.i = _lex(src), 0

    def peek(self, k=0):
        return self.t[min(self.i + k, len(self.t) - 1)]

    def next(self):
        tok = self.t[self.i]
        self.i += 1
        return tok

    def is_op(self, text, k=0):
        tok = self.peek(k)
        return tok[0] in ("op", "id") and tok[1] == text

    def expect(self, text):
        tok = self.next()
        if tok[1] != text or tok[0] not in ("op", "id"):
            raise PromQLError(f"parse error: unexpected {tok[1]!r}, expected {text!r}")

    def parse(self):
        node = self.expr(0)
        if self.peek()[0] != "eof":
            raise PromQLError(f"parse error: unexpected {self.peek()[1]!r}")
        return node

    def expr(self, level):
        if level == len(_BIN_PREC):
            return self.unary()
        ops = _BIN_PREC[level]
        left = self.expr(level + 1) if level != 5 else self.unary()
        while self.peek()[0] in ("op", "id") and self.peek()[1] in ops:
            op = self.next()[1]
            bool_mod, on, ignoring, card, ex = False, None, None, None, []
            if op in _CMP and self.is_op("bool"):
                self.next()
                bool_mod = True
            if self.is_op("on") or self.is_op("ignoring"):
                kw = self.next()[1]
                names = self.names()
                on, ignoring = (names, None) if kw == "on" else (None, names)
                if self.is_op("group_left") or self.is_op("group_right"):
                    card = self.next()[1]
                    ex = self.names() if self.is_op("(") else []
            right = self.expr(level) if level == 5 else self.expr(level + 1)
            left = ("bin", op, left, right, bool_mod, on, ignoring, card, ex)
        return left

    def names(self):
        self.expect("(")
        out = []
        while not self.is_op(")"):
            tok = self.next()
            if tok[0] != "id":
                raise PromQLError(f"parse error: unexpected {tok[1]!r} in label list")
            out.append(tok[1])
            if self.is_op(","):
                self.next()
        self.expect(")")
        return out

    def unary(self):
        if self.peek()[0] == "op" and self.peek()[1] in "+-":
            op = self.next()[1]
            inner = self.unary()
            return ("neg", inner) if op == "-" else inner
        return self.postfix()

    def postfix(self):
        node = self.primary()
        while True:
            if self.peek()[0] == "range" and node[0] == "sel" and node[3] is None:
                node = ("sel", node[1], node[2], self.next()[1], node[4])
            elif self.peek()[0] == "subq":
                rng, step = self.next()[1]
                node = ("subq", node, rng, step)
            elif self.is_op("offset"):
                self.next()  # the model has no history, so an offset selects the same samples
                if self.is_op("-"):
                    self.next()
                if self.peek()[0] not in ("dur", "num"):
                    raise PromQLError("parse error: bad offset duration")
                self.next()
                if self.peek()[0] == "id" and self.peek()[1] in _UNIT:
                    self.next()
            elif self.is_op("@"):
                self.next()  # `@` pins evaluation time; there is no history so it selects the same samples
                if self.is_op("-"):
                    self.next()
                tok = self.next()
                if tok[0] in ("id",) and tok[1] in ("start", "end"):
                    self.expect("(")
                    self.expect(")")
                elif tok[0] != "num":
                    raise PromQLError("parse error: bad @ modifier timestamp")
            else:
                return node

    def primary(self):
        kind, val = self.peek()
        if kind in ("num", "dur"):
            self.next()
            return ("num", val)
        if kind == "str":
            self.next()
            return ("str", val)
        if kind == "op" and val == "(":
            self.next()
            node = self.expr(0)
            self.expect(")")
            return ("paren", node)
        if kind == "op" and val == "{":
            return self.selector(None)
        if kind == "id":
            low = val
            if low in AGGS and (self.is_op("(", 1) or self.is_op("by", 1) or self.is_op("without", 1)):
                return self.aggregation()
            if self.is_op("(", 1) and (low in FUNCS):
                return self.call()
            if self.is_op("(", 1):
                raise PromQLError(f"parse error: unknown function with name {val!r}")
            self.next()
            if low in ("inf", "Inf"):
                return ("num", INF)
            if low in ("nan", "NaN"):
                return ("num", NAN)
            return self.selector(val)
        raise PromQLError(f"parse error: unexpected {val!r}" if val else "parse error: unexpected end of input")

    def selector(self, name):
        matchers = []
        if self.is_op("{"):
            self.next()
            while not self.is_op("}"):
                lt = self.next()
                if lt[0] != "id":
                    raise PromQLError(f"parse error: unexpected {lt[1]!r} in label matchers")
                op = self.next()
                if op[1] not in ("=", "!=", "=~", "!~"):
                    raise PromQLError(f"parse error: unexpected {op[1]!r} in label matching, expected one of =, !=, =~, !~")
                st = self.next()
                if st[0] != "str":
                    raise PromQLError(f"parse error: unexpected {st[1]!r}, expected a quoted label value")
                if op[1] in ("=~", "!~"):
                    try:
                        re.compile(st[1])
                    except re.error as exc:
                        raise PromQLError(f"parse error: error parsing regexp: {exc}")
                matchers.append((lt[1], op[1], st[1]))
                if self.is_op(","):
                    self.next()
                elif not self.is_op("}"):
                    raise PromQLError(f"parse error: unexpected {self.peek()[1]!r} in label matchers, expected ',' or '}}'")
            self.expect("}")
        if name is None and not any(not _matches_empty(m) for m in matchers):
            raise PromQLError("parse error: vector selector must contain at least one non-empty matcher")
        return ("sel", name, matchers, None, 0)

    def call(self):
        fn = self.next()[1]
        self.expect("(")
        args = []
        while not self.is_op(")"):
            args.append(self.expr(0))
            if self.is_op(","):
                self.next()
            elif not self.is_op(")"):
                raise PromQLError(f"parse error: unexpected {self.peek()[1]!r} in function call")
        self.expect(")")
        return ("call", fn, args)

    def aggregation(self):
        op = self.next()[1]
        by = without = None
        if self.is_op("by") or self.is_op("without"):
            kw = self.next()[1]
            names = self.names()
            by, without = (names, None) if kw == "by" else (None, names)
        self.expect("(")
        args = [self.expr(0)]
        while self.is_op(","):
            self.next()
            args.append(self.expr(0))
        self.expect(")")
        if by is None and without is None and (self.is_op("by") or self.is_op("without")):
            kw = self.next()[1]
            names = self.names()
            by, without = (names, None) if kw == "by" else (None, names)
        need = 2 if op in ("topk", "bottomk", "quantile", "count_values", "limitk") else 1
        if len(args) != need:
            raise PromQLError(f"parse error: wrong number of arguments for aggregate expression {op!r}")
        return ("agg", op, args, by, without)


def _matches_empty(m) -> bool:
    return _match_one(m, "")


def parse(src: str):
    if not (src or "").strip():
        raise PromQLError("parse error: no expression found in input")
    return _P(src).parse()


# ── evaluator ───────────────────────────────────────────────────────────────

def _match_one(m, value: str) -> bool:
    label, op, want = m
    if op == "=":
        return value == want
    if op == "!=":
        return value != want
    hit = re.fullmatch(want, value) is not None
    return hit if op == "=~" else not hit


class Context:
    """`fetch(name, matchers)` returns store entries; `now` is the evaluation time in epoch seconds."""

    def __init__(self, fetch: Callable[[str | None, list], list[dict]], now: float = 0.0) -> None:
        self.fetch, self.now = fetch, now


def _vec(items):
    return ("vector", items)


def _key(labels: dict, on, ignoring):
    if on is not None:
        return tuple(sorted((k, labels.get(k, "")) for k in on))
    drop = set(ignoring or []) | {"__name__"}
    return tuple(sorted((k, v) for k, v in labels.items() if k not in drop))


def _arith(op, a, b):
    try:
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            return a / b if b else (NAN if a == 0 or a != a else math.copysign(INF, a))
        if op == "%":
            return math.fmod(a, b) if b else NAN
        if op == "^":
            return a ** b
    except (OverflowError, ValueError, ZeroDivisionError):
        return NAN
    raise PromQLError(f"unsupported operator {op}")


def _cmp(op, a, b):
    return {"==": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


def evaluate(node, ctx: Context):
    """Returns ("scalar", float) | ("vector", [{"labels", "value"}]) | ("range", [store entries + window])."""
    kind = node[0]
    if kind == "num":
        return ("scalar", node[1])
    if kind == "str":
        return ("string", node[1])
    if kind == "paren":
        return evaluate(node[1], ctx)
    if kind == "neg":
        v = evaluate(node[1], ctx)
        if v[0] == "scalar":
            return ("scalar", -v[1])
        return _vec([{"labels": {k: x for k, x in s["labels"].items() if k != "__name__"}, "value": -s["value"]} for s in v[1]])
    if kind == "sel":
        _, name, matchers, rng, _off = node
        entries = ctx.fetch(name, matchers)
        if rng is not None:
            return ("range", [{**e, "window": rng} for e in entries])
        return _vec([{"labels": dict(e["labels"]), "value": e["value"]} for e in entries])
    if kind == "subq":
        inner = evaluate(node[1], ctx)
        if inner[0] != "vector":
            raise PromQLError("parse error: subquery is only allowed on instant vector, got " + inner[0])
        # No history: the inner expression is constant over the window, so every sample in the subquery equals it.
        return ("range", [{"labels": dict(s["labels"]), "kind": "gauge", "value": s["value"], "slope": 0.0,
                           "window": node[2], "interval": float(node[3] or 60)} for s in inner[1]])
    if kind == "call":
        return _call(node[1], node[2], ctx)
    if kind == "agg":
        return _agg(node, ctx)
    if kind == "bin":
        return _bin(node, ctx)
    raise PromQLError(f"unsupported expression node {kind}")


def _need_vector(v, what):
    if v[0] != "vector":
        raise PromQLError(f"{what}: expected instant vector, got {v[0]}")
    return v[1]


_TRIG = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan, "sinh": math.sinh,
         "cosh": math.cosh, "tanh": math.tanh, "asinh": math.asinh, "acosh": math.acosh, "atanh": math.atanh, "deg": math.degrees, "rad": math.radians}
_OVER = {"avg_over_time", "sum_over_time", "max_over_time", "min_over_time", "count_over_time", "last_over_time",
         "present_over_time", "stddev_over_time", "stdvar_over_time", "quantile_over_time"}
_NEEDS2 = {"rate", "irate", "increase", "delta", "idelta", "changes", "resets", "deriv", "predict_linear", "holt_winters", "double_exponential_smoothing"}


def _slope(e):
    """Per-second slope of a series: a counter's rate, a gauge's optional `slope` (bytes/s for a filling disk)."""
    return float(e.get("rate", 0.0)) if e.get("kind") == "counter" else float(e.get("slope", 0.0))


def _call(fn, args, ctx):
    ev = [evaluate(a, ctx) for a in args]
    if fn in _OVER | _NEEDS2 | {"absent_over_time"}:
        pre = []
        if fn == "quantile_over_time":
            if len(ev) != 2 or ev[0][0] != "scalar":
                raise PromQLError("parse error: quantile_over_time expects (scalar, range vector)")
            pre, ev = [ev[0][1]], ev[1:]
        if fn in ("holt_winters", "double_exponential_smoothing"):
            if len(ev) != 3 or ev[0][0] != "range" or ev[1][0] != "scalar" or ev[2][0] != "scalar":
                raise PromQLError(f"parse error: {fn} expects (range vector, smoothing factor, trend factor)")
            ev = ev[:1]
        if fn == "predict_linear":
            if len(ev) != 2 or ev[1][0] != "scalar":
                raise PromQLError("parse error: predict_linear expects (range vector, scalar seconds)")
            pre, ev = [ev[1][1]], ev[:1]
        if len(ev) != 1 or ev[0][0] != "range":
            raise PromQLError(f"parse error: expected type range vector in call to function {fn!r}, got "
                              f"{'instant vector' if ev and ev[0][0] == 'vector' else (ev[0][0] if ev else 'nothing')}")
        out = []
        for e in ev[0][1]:
            w, interval = e["window"], float(e.get("interval") or 15)
            samples = int(w // interval)
            if fn in _NEEDS2 and samples < 2:
                continue
            if samples < 1:
                continue
            slope = _slope(e)
            if fn in ("rate", "irate"):
                val = e.get("rate", 0.0) if e["kind"] == "counter" else 0.0
            elif fn == "increase":
                val = (e.get("rate", 0.0) * w) if e["kind"] == "counter" else 0.0
            elif fn == "delta":
                val = slope * w if e["kind"] != "counter" else 0.0
            elif fn == "idelta":
                val = slope * interval if e["kind"] != "counter" else 0.0
            elif fn == "deriv":
                val = slope
            elif fn == "predict_linear":
                val = e["value"] + slope * pre[0]
            elif fn in ("holt_winters", "double_exponential_smoothing"):
                val = e["value"]
            elif fn in ("changes", "resets"):
                val = 0.0
            elif fn == "sum_over_time":
                val = e["value"] * samples
            elif fn == "count_over_time":
                val = float(samples)
            elif fn == "present_over_time":
                val = 1.0
            elif fn in ("stddev_over_time", "stdvar_over_time"):
                val = 0.0
            else:  # avg/min/max/last/quantile of a series with no history
                val = e["value"]
            if fn == "absent_over_time":
                continue
            keep_name = fn in ("avg_over_time", "max_over_time", "min_over_time", "last_over_time", "quantile_over_time")
            out.append({"labels": dict(e["labels"]) if keep_name else {k: v for k, v in e["labels"].items() if k != "__name__"}, "value": val})
        if fn == "absent_over_time":
            if ev[0][1]:
                return _vec([])
            node = args[0]
            labels = {k: v for k, op, v in node[2] if op == "="} if node[0] == "sel" else {}
            return _vec([{"labels": labels, "value": 1.0}])
        return _vec(out)
    if fn == "pi":
        return ("scalar", math.pi)
    if fn in _TRIG:
        def trig(x):
            try:
                return _TRIG[fn](x)
            except (ValueError, OverflowError):
                return NAN
        if ev and ev[0][0] == "scalar":
            return ("scalar", trig(ev[0][1]))
        return _vec([{"labels": {k: v for k, v in r["labels"].items() if k != "__name__"}, "value": trig(r["value"])} for r in _need_vector(ev[0], fn)])
    if fn in ("ln", "exp", "log2", "log10", "sgn"):
        f = {"ln": lambda x: math.log(x) if x > 0 else (-INF if x == 0 else NAN), "exp": lambda x: math.exp(min(x, 700)),
             "log2": lambda x: math.log2(x) if x > 0 else (-INF if x == 0 else NAN),
             "log10": lambda x: math.log10(x) if x > 0 else (-INF if x == 0 else NAN),
             "sgn": lambda x: (x > 0) - (x < 0)}[fn]
        rows = _need_vector(ev[0], fn)
        return _vec([{"labels": {k: v for k, v in s["labels"].items() if k != "__name__"}, "value": float(f(s["value"]))} for s in rows])
    if fn == "timestamp":
        rows = _need_vector(ev[0], fn)
        return _vec([{"labels": {k: v for k, v in s["labels"].items() if k != "__name__"}, "value": float(ctx.now)} for s in rows])
    if fn in ("hour", "minute", "day_of_week", "day_of_month", "month", "year", "days_in_month"):
        import calendar as _cal
        import time as _t
        rows = _need_vector(ev[0], fn) if ev else [{"labels": {}, "value": float(ctx.now)}]
        out = []
        for s in rows:
            tm = _t.gmtime(s["value"])
            val = {"hour": tm.tm_hour, "minute": tm.tm_min, "day_of_week": (tm.tm_wday + 1) % 7, "day_of_month": tm.tm_mday,
                   "month": tm.tm_mon, "year": tm.tm_year, "days_in_month": _cal.monthrange(tm.tm_year, tm.tm_mon)[1]}[fn]
            out.append({"labels": {k: v for k, v in s["labels"].items() if k != "__name__"}, "value": float(val)})
        return _vec(out)
    if fn == "clamp":
        rows = _need_vector(ev[0], fn)
        lo, hi = ev[1][1], ev[2][1]
        return _vec([{"labels": {k: v for k, v in s["labels"].items() if k != "__name__"}, "value": NAN if lo > hi else min(max(s["value"], lo), hi)} for s in rows])
    if fn in ("sort_by_label", "sort_by_label_desc"):
        rows = _need_vector(ev[0], fn)
        names = [e[1] for e in ev[1:]]
        return _vec(sorted(rows, key=lambda s: [s["labels"].get(n, "") for n in names], reverse=fn.endswith("desc")))
    if fn == "histogram_quantile":
        if len(ev) != 2 or ev[0][0] != "scalar":
            raise PromQLError("parse error: histogram_quantile expects (scalar, instant vector)")
        return _hist_quantile(ev[0][1], _need_vector(ev[1], fn))
    if fn in ("abs", "ceil", "floor", "round", "sqrt"):
        nearest = ev[1][1] if fn == "round" and len(ev) > 1 and ev[1][0] == "scalar" and ev[1][1] else 0
        f = {"abs": abs, "ceil": math.ceil, "floor": math.floor,
             "round": (lambda x: math.floor(x / nearest + 0.5) * nearest) if nearest else (lambda x: math.floor(x + 0.5)), "sqrt": math.sqrt}[fn]
        rows = _need_vector(ev[0], fn)
        return _vec([{"labels": {k: v for k, v in s["labels"].items() if k != "__name__"},
                      "value": float(f(s["value"])) if s["value"] == s["value"] and abs(s["value"]) != INF else s["value"]} for s in rows])
    if fn in ("clamp_min", "clamp_max"):
        rows = _need_vector(ev[0], fn)
        lim = ev[1][1]
        pick = max if fn == "clamp_min" else min
        return _vec([{"labels": {k: v for k, v in s["labels"].items() if k != "__name__"}, "value": pick(s["value"], lim)} for s in rows])
    if fn == "absent":
        rows = _need_vector(ev[0], fn)
        if rows:
            return _vec([])
        labels = {}
        node = args[0]
        if node[0] == "sel":
            labels = {k: v for k, op, v in node[2] if op == "="}
        return _vec([{"labels": labels, "value": 1.0}])
    if fn == "scalar":
        rows = _need_vector(ev[0], fn)
        return ("scalar", rows[0]["value"] if len(rows) == 1 else NAN)
    if fn == "vector":
        return _vec([{"labels": {}, "value": ev[0][1]}])
    if fn == "time":
        return ("scalar", float(ctx.now))
    if fn == "label_replace":
        rows = _need_vector(ev[0], fn)
        dst, repl, src, rx = (ev[1][1], ev[2][1], ev[3][1], ev[4][1])
        out = []
        for s in rows:
            labels = dict(s["labels"])
            m = re.fullmatch(rx, labels.get(src, ""))
            if m:
                val = m.expand(re.sub(r"\$(\d+|\{\w+\})", lambda g: "\\g<" + g.group(1).strip("{}") + ">", repl))
                if val:
                    labels[dst] = val
                else:
                    labels.pop(dst, None)
            out.append({"labels": labels, "value": s["value"]})
        return _vec(out)
    if fn == "label_join":
        rows = _need_vector(ev[0], fn)
        dst, sep, srcs = ev[1][1], ev[2][1], [e[1] for e in ev[3:]]
        return _vec([{"labels": {**s["labels"], dst: sep.join(s["labels"].get(x, "") for x in srcs)}, "value": s["value"]} for s in rows])
    if fn in ("sort", "sort_desc"):
        rows = _need_vector(ev[0], fn)
        return _vec(sorted(rows, key=lambda s: s["value"], reverse=(fn == "sort_desc")))
    raise PromQLError(f"unsupported function {fn}")


def _hist_quantile(phi, rows):
    groups: dict[tuple, dict] = {}
    for s in rows:
        le = s["labels"].get("le")
        if le is None:
            continue
        labels = {k: v for k, v in s["labels"].items() if k not in ("le", "__name__")}
        g = groups.setdefault(tuple(sorted(labels.items())), {"labels": labels, "b": []})
        g["b"].append((INF if le in ("+Inf", "Inf") else float(le), s["value"]))
    out = []
    for g in groups.values():
        b = sorted(g["b"])
        if phi < 0:
            val = -INF
        elif phi > 1:
            val = INF
        elif len(b) < 2 or b[-1][0] != INF:
            val = NAN
        else:
            total = b[-1][1]
            if total == 0:
                val = NAN
            else:
                rank, prev_le, prev_c, val = phi * total, 0.0, 0.0, NAN
                for i, (le, c) in enumerate(b):
                    if c >= rank:
                        if le == INF:
                            val = b[-2][0]
                        elif c == prev_c:
                            val = le
                        else:
                            lower = prev_le if i > 0 else (0.0 if le > 0 else le)
                            val = lower + (le - lower) * ((rank - prev_c) / (c - prev_c))
                        break
                    prev_le, prev_c = le, c
        out.append({"labels": g["labels"], "value": val})
    return _vec(out)


def _agg(node, ctx):
    _, op, args, by, without = node
    param = None
    if op == "count_values":
        pv = evaluate(args[0], ctx)
        if pv[0] != "string":
            raise PromQLError("parse error: count_values expects a string label name as first argument")
        param = pv[1]
    elif op in ("topk", "bottomk", "quantile", "limitk"):
        pv = evaluate(args[0], ctx)
        if pv[0] != "scalar":
            raise PromQLError(f"parse error: {op} expects a scalar first argument")
        param = pv[1]
    rows = _need_vector(evaluate(args[-1], ctx), op)
    groups: dict[tuple, list] = {}
    glabels: dict[tuple, dict] = {}
    for s in rows:
        if by is not None:
            labels = {k: s["labels"][k] for k in by if k in s["labels"]}
        elif without is not None:
            labels = {k: v for k, v in s["labels"].items() if k not in without and k != "__name__"}
        else:
            labels = {}
        key = tuple(sorted(labels.items()))
        groups.setdefault(key, []).append(s)
        glabels[key] = labels
    out = []
    for key, items in groups.items():
        vals = [s["value"] for s in items]
        if op == "count_values":
            counts: dict[str, int] = {}
            for x in vals:
                counts[_fmt(x)] = counts.get(_fmt(x), 0) + 1
            for text, n in counts.items():
                out.append({"labels": {**glabels[key], param: text}, "value": float(n)})
            continue
        if op == "limitk":
            out.extend(items[:max(int(param or 0), 0)])
            continue
        if op in ("topk", "bottomk"):
            k = int(param or 0)
            ranked = sorted(items, key=lambda s: s["value"], reverse=(op == "topk"))[:max(k, 0)]
            out.extend(ranked)
            continue
        if op == "sum":
            v = sum(vals)
        elif op == "avg":
            v = sum(vals) / len(vals)
        elif op == "min":
            v = min(vals)
        elif op == "max":
            v = max(vals)
        elif op == "count":
            v = float(len(vals))
        elif op == "group":
            v = 1.0
        elif op in ("stddev", "stdvar"):
            mean = sum(vals) / len(vals)
            var = sum((x - mean) ** 2 for x in vals) / len(vals)
            v = var if op == "stdvar" else math.sqrt(var)
        else:  # quantile
            sv = sorted(vals)
            pos = min(max(param, 0.0), 1.0) * (len(sv) - 1)
            lo = int(math.floor(pos))
            hi = min(lo + 1, len(sv) - 1)
            v = sv[lo] + (sv[hi] - sv[lo]) * (pos - lo)
        out.append({"labels": glabels[key], "value": v})
    return _vec(out)


def _bin(node, ctx):
    _, op, ln, rn, bool_mod, on, ignoring, card, extra = node
    left, right = evaluate(ln, ctx), evaluate(rn, ctx)
    if "range" in (left[0], right[0]):
        raise PromQLError("parse error: binary expression must contain only scalar and instant vector types")
    if left[0] == "scalar" and right[0] == "scalar":
        if op in _CMP:
            if not bool_mod:
                raise PromQLError("parse error: comparisons between scalars must use BOOL modifier")
            return ("scalar", 1.0 if _cmp(op, left[1], right[1]) else 0.0)
        return ("scalar", _arith(op, left[1], right[1]))
    if op in ("and", "or", "unless"):
        lv, rv = _need_vector(left, op), _need_vector(right, op)
        rkeys = {_key(s["labels"], on, ignoring) for s in rv}
        if op == "and":
            return _vec([s for s in lv if _key(s["labels"], on, ignoring) in rkeys])
        if op == "unless":
            return _vec([s for s in lv if _key(s["labels"], on, ignoring) not in rkeys])
        lkeys = {_key(s["labels"], on, ignoring) for s in lv}
        return _vec(lv + [s for s in rv if _key(s["labels"], on, ignoring) not in lkeys])

    def finish(labels, a, b, keep_name_from):
        if op in _CMP:
            if bool_mod:
                return {"labels": {k: v for k, v in labels.items() if k != "__name__"}, "value": 1.0 if _cmp(op, a, b) else 0.0}
            return {"labels": labels, "value": a} if _cmp(op, a, b) else None
        return {"labels": {k: v for k, v in labels.items() if k != "__name__"}, "value": _arith(op, a, b)}

    if left[0] == "vector" and right[0] == "scalar":
        return _vec([r for s in left[1] if (r := finish(s["labels"], s["value"], right[1], s)) is not None])
    if left[0] == "scalar" and right[0] == "vector":
        out = []
        for s in right[1]:
            r = finish(s["labels"], left[1], s["value"], s)
            if r is not None:
                if op in _CMP and not bool_mod:
                    r["value"] = s["value"]
                out.append(r)
        return _vec(out)
    lv, rv = _need_vector(left, op), _need_vector(right, op)
    one, many, swap = (rv, lv, False) if card != "group_right" else (lv, rv, True)
    index: dict[tuple, list] = {}
    for s in one:
        index.setdefault(_key(s["labels"], on, ignoring), []).append(s)
    out = []
    seen_one: dict[tuple, int] = {}
    for m in many:
        k = _key(m["labels"], on, ignoring)
        cands = index.get(k, [])
        if not cands:
            continue
        if len(cands) > 1:
            raise PromQLError("multiple matches for labels: many-to-one matching must be explicit (group_left/group_right)")
        o = cands[0]
        if card is None:
            seen_one[k] = seen_one.get(k, 0) + 1
            if seen_one[k] > 1:
                raise PromQLError("multiple matches for labels: many-to-one matching must be explicit (group_left/group_right)")
        a, b = (o, m) if swap else (m, o)
        labels = dict(a["labels"]) if card is None else dict(m["labels"])
        if card is None and on is not None:
            labels = {k2: v for k2, v in a["labels"].items() if k2 in on}
        if card and extra:
            for lab in extra:
                if lab in o["labels"]:
                    labels[lab] = o["labels"][lab]
        r = finish(labels, a["value"], b["value"], a)
        if r is not None:
            out.append(r)
    return _vec(out)


def run(query: str, ctx: Context) -> dict:
    """Prometheus-style API result. Raises PromQLError on a parse/evaluation error."""
    res = evaluate(parse(query), ctx)
    if res[0] == "scalar":
        return {"resultType": "scalar", "result": [ctx.now, _fmt(res[1])]}
    if res[0] == "string":
        return {"resultType": "string", "result": [ctx.now, res[1]]}
    if res[0] == "range":
        return {"resultType": "matrix", "result": [{"metric": dict(e["labels"]), "values": [[ctx.now, _fmt(e["value"])]]} for e in res[1]]}
    return {"resultType": "vector", "result": [{"metric": dict(s["labels"]), "value": [ctx.now, _fmt(s["value"])]} for s in res[1]]}


def _fmt(v: float) -> str:
    if v != v:
        return "NaN"
    if v in (INF, -INF):
        return "+Inf" if v > 0 else "-Inf"
    return repr(round(v, 6)) if v != int(v) or abs(v) > 1e15 else str(int(v))
