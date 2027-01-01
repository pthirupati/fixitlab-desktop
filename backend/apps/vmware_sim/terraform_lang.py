"""HCL2 lexer, parser and expression evaluator for the Terraform lab engine.

This is a deliberately honest subset of the Terraform language. It parses real HCL (blocks, attributes, templates,
heredocs, conditionals, for-expressions, splats, function calls) into an AST and evaluates it with Terraform's own
three-way value model: a known value, null, or *unknown* ("known after apply"). Anything outside the subset is a
diagnostic, never silently accepted: a template directive (`%{ }`), an unknown function and an unsupported operator all
raise `TFError` with the file and line, so a learner can never pass a lab with HCL the simulator did not understand.

Values are plain Python: None (null), bool, int, float, str, list (tuple/list), dict (object/map), `TFSet` (set) and the
`UNKNOWN` sentinel. Sensitivity is tracked per evaluation through `EvalCtx.touched_sensitive`.
"""

from __future__ import annotations

import contextvars
import hashlib
import io
import ipaddress
import itertools
import json
import math
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any, Callable


# ── diagnostics ──────────────────────────────────────────────────────────────

class TFError(Exception):
    """A Terraform diagnostic: summary + detail, optionally anchored to a file/line."""

    def __init__(self, summary: str, detail: str = "", file: str = "", line: int = 0, col: int = 0, context: str = "", ref: str = ""):
        super().__init__(summary)
        self.summary, self.detail, self.file, self.line, self.col, self.context = summary, detail, file, line, col, context
        self.ref = ref

    def anchored(self, file: str, line: int, col: int = 0, context: str = "") -> "TFError":
        if not self.file:
            self.file, self.line, self.col, self.context = file, line, col, context or self.context
        return self


def render_diag(err: TFError, files: dict | None = None, kind: str = "Error") -> str:
    out = [f"{kind}: {err.summary}", ""]
    if err.file and err.line:
        ctx = f", in {err.context}" if err.context else ""
        out.append(f"  on {err.file} line {err.line}{ctx}:")
        src = ((files or {}).get(err.file) or "").split("\n")
        if 0 < err.line <= len(src):
            out.append(f"  {err.line:>2}: {src[err.line - 1].rstrip()}")
        if err.ref:
            out.append("    ├────────────────")
            out.append(f"    │ {err.ref}")
        out.append("")
    if err.detail:
        out.append(err.detail)
        out.append("")
    return "\n".join(out)


class _Unknown:
    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __repr__(self) -> str:
        return "UNKNOWN"

    def __bool__(self) -> bool:  # an unknown must never be silently truthy
        raise TFError("Invalid condition", "The value is not known until apply, so it cannot decide a condition at plan time.")


UNKNOWN = _Unknown()


class TFSet(list):
    """A Terraform set: unique, ordered here for stable output."""


class ResObj(dict):
    """An attribute object (resource instance, module output set) that remembers which attributes are sensitive."""

    sens: frozenset = frozenset()


def is_unknown(v: Any) -> bool:
    return v is UNKNOWN


def has_unknown(v: Any) -> bool:
    if v is UNKNOWN:
        return True
    if isinstance(v, (list, tuple)):
        return any(has_unknown(x) for x in v)
    if isinstance(v, dict):
        return any(has_unknown(x) for x in v.values())
    return False


# ── lexer ────────────────────────────────────────────────────────────────────

@dataclass
class Tok:
    kind: str      # ident number string nl punct eof
    val: Any
    line: int
    col: int


_PUNCT3 = ("...",)
_PUNCT2 = ("==", "!=", "<=", ">=", "&&", "||", "=>")
_PUNCT1 = set("{}[]()=,.:?<>!+-*/%")


def _scan_template(src: str, start: int, line: int, file: str, closing: str = '"') -> tuple[list, int, int]:
    """Scan a quoted/heredoc body from src[start]; return (parts, end_index, end_line).

    parts is a list of str literals and ("expr", source, line) tuples. `closing` is the terminating quote for a quoted
    string, or "" for heredoc bodies (the caller passes the already-cut body)."""
    parts: list[Any] = []
    buf: list[str] = []
    i, n = start, len(src)
    while i < n:
        c = src[i]
        if closing and c == closing:
            if buf:
                parts.append("".join(buf))
            return parts, i + 1, line
        if closing and c == "\n":
            raise TFError("Invalid multi-line string", "Quoted strings may not span lines; use a heredoc or \\n.", file, line)
        if c == "\\" and i + 1 < n:
            nxt = src[i + 1]
            mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
            if nxt in mapping:
                buf.append(mapping[nxt])
                i += 2
                continue
            if nxt in "uU":
                width = 4 if nxt == "u" else 8
                hexs = src[i + 2:i + 2 + width]
                try:
                    buf.append(chr(int(hexs, 16)))
                except ValueError:
                    raise TFError("Invalid escape sequence", f"The escape sequence \\{nxt}{hexs} is not valid.", file, line)
                i += 2 + width
                continue
            raise TFError("Invalid escape sequence", f"The symbol {nxt!r} is not a valid escape sequence selector.", file, line)
        if c == "$" and src.startswith("${", i):
            if buf:
                parts.append("".join(buf))
                buf = []
            depth, j, in_str = 1, i + 2, False
            while j < n and depth:
                ch = src[j]
                if in_str:
                    if ch == "\\":
                        j += 1
                    elif ch == '"':
                        in_str = False
                elif ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                j += 1
            if depth:
                raise TFError("Unterminated template interpolation", "A ${ sequence was not closed with }.", file, line)
            parts.append(("expr", src[i + 2:j - 1], line))
            i = j
            continue
        if c == "$" and src.startswith("$${", i):
            buf.append("${")
            i += 3
            continue
        if c == "%" and src.startswith("%{", i):
            raise TFError("Unsupported template directive",
                          "%{ ... } template directives (if/for) are not supported by this simulator.", file, line)
        if c == "%" and src.startswith("%%{", i):
            buf.append("%{")
            i += 3
            continue
        if c == "\n":
            line += 1
        buf.append(c)
        i += 1
    if closing:
        raise TFError("Unterminated template string", "The string was never closed.", file, line)
    if buf:
        parts.append("".join(buf))
    return parts, n, line


def tokenize(src: str, file: str = "") -> list[Tok]:
    toks: list[Tok] = []
    i, line, col0, n = 0, 1, 0, len(src)
    while i < n:
        c = src[i]
        col = i - col0 + 1
        if c == "\n":
            toks.append(Tok("nl", "\n", line, col))
            line += 1
            col0 = i + 1
            i += 1
            continue
        if c in " \t\r":
            i += 1
            continue
        if c == "#" or src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        if src.startswith("/*", i):
            end = src.find("*/", i + 2)
            if end == -1:
                raise TFError("Unterminated comment", "A /* comment was never closed.", file, line)
            line += src.count("\n", i, end)
            i = end + 2
            continue
        if src.startswith("<<", i):
            m = re.match(r"<<(-?)([A-Za-z_][A-Za-z0-9_]*)[ \t]*\n", src[i:])
            if not m:
                raise TFError("Invalid heredoc", "A heredoc must be introduced as <<TAG or <<-TAG followed by a newline.", file, line)
            indent, tag = m.group(1) == "-", m.group(2)
            body_start = i + m.end()
            lines: list[str] = []
            k = body_start
            closed = False
            while k <= n:
                eol = src.find("\n", k)
                if eol == -1:
                    eol = n
                raw = src[k:eol]
                if raw.strip() == tag:
                    closed = True
                    end = eol
                    break
                lines.append(raw)
                k = eol + 1
                if eol >= n:
                    break
            if not closed:
                raise TFError("Unterminated heredoc", f"The heredoc {tag} was never closed.", file, line)
            if indent:
                widths = [len(s) - len(s.lstrip()) for s in lines if s.strip()]
                cut = min(widths) if widths else 0
                lines = [s[cut:] for s in lines]
            body = "\n".join(lines) + ("\n" if lines else "")
            parts, _, _ = _scan_template(body, 0, line + 1, file, closing="")
            toks.append(Tok("string", parts, line, col))
            line += src.count("\n", i, end)
            col0 = end + 1
            i = end
            continue
        if c == '"':
            parts, j, line2 = _scan_template(src, i + 1, line, file)
            toks.append(Tok("string", parts, line, col))
            i, line = j, line2
            continue
        if c.isdigit():
            m = re.match(r"\d+(\.\d+)?([eE][+-]?\d+)?", src[i:])
            raw = m.group(0)
            toks.append(Tok("number", float(raw) if ("." in raw or "e" in raw.lower()) else int(raw), line, col))
            i += len(raw)
            continue
        if c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_-"):
                j += 1
            toks.append(Tok("ident", src[i:j], line, col))
            i = j
            continue
        if src[i:i + 3] in _PUNCT3:
            toks.append(Tok("punct", src[i:i + 3], line, col))
            i += 3
            continue
        if src[i:i + 2] in _PUNCT2:
            toks.append(Tok("punct", src[i:i + 2], line, col))
            i += 2
            continue
        if c in _PUNCT1:
            toks.append(Tok("punct", c, line, col))
            i += 1
            continue
        raise TFError("Invalid character", f"This character is not used within the language: {c!r}.", file, line, col)
    toks.append(Tok("eof", None, line, 1))
    return toks


# ── AST ──────────────────────────────────────────────────────────────────────
# Expressions are tuples: ("lit", v) ("tmpl", [parts]) ("trav", root, [steps]) ("call", name, [args], expand)
# ("cond", c, a, b) ("bin", op, l, r) ("un", op, e) ("tuple", [e]) ("obj", [(k, v)]) ("for", ...) ("splat", e, [steps])
# steps: ("attr", name) ("idx", expr) ("legacy", n)

@dataclass
class Attr:
    name: str
    expr: Any
    line: int
    col: int
    file: str = ""


@dataclass
class Block:
    type: str
    labels: list
    body: "Body"
    line: int
    col: int = 0
    file: str = ""


@dataclass
class Body:
    attrs: dict = field(default_factory=dict)
    blocks: list = field(default_factory=list)


_BINOP_PREC = [("||",), ("&&",), ("==", "!="), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%")]


class Parser:
    def __init__(self, toks: list[Tok], file: str = ""):
        self.toks, self.pos, self.file, self.ign = toks, 0, file, 0

    # token helpers -----------------------------------------------------------
    def peek(self, off: int = 0) -> Tok:
        i = self.pos
        if self.ign:
            while self.toks[i].kind == "nl":
                i += 1
        for _ in range(off):
            i += 1
            if self.ign:
                while self.toks[i].kind == "nl":
                    i += 1
        return self.toks[min(i, len(self.toks) - 1)]

    def next(self) -> Tok:
        if self.ign:
            while self.toks[self.pos].kind == "nl":
                self.pos += 1
        t = self.toks[self.pos]
        if t.kind != "eof":
            self.pos += 1
        return t

    def is_p(self, v: str, off: int = 0) -> bool:
        t = self.peek(off)
        return t.kind == "punct" and t.val == v

    def expect_p(self, v: str) -> Tok:
        t = self.next()
        if not (t.kind == "punct" and t.val == v):
            raise TFError("Invalid expression" if v != "}" else "Unclosed configuration block",
                          f"Expected {v!r} but found {self._desc(t)}.", self.file, t.line, t.col)
        return t

    @staticmethod
    def _desc(t: Tok) -> str:
        return {"eof": "end of file", "nl": "a line break"}.get(t.kind) or repr(t.val if t.kind != "string" else "a string")

    def skip_nl(self) -> None:
        while self.toks[self.pos].kind == "nl":
            self.pos += 1

    def cur(self) -> Tok:
        """Current token; in newline-ignoring mode (inside brackets) the skip is committed."""
        if self.ign:
            self.skip_nl()
        return self.toks[self.pos]

    # body --------------------------------------------------------------------
    def parse_body(self, top: bool) -> Body:
        body = Body()
        while True:
            self.skip_nl()
            t = self.toks[self.pos]
            if t.kind == "eof":
                if top:
                    return body
                raise TFError("Unclosed configuration block", "There is no closing brace for this block before the end of the file.",
                              self.file, t.line)
            if t.kind == "punct" and t.val == "}":
                if top:
                    raise TFError("Unbalanced closing brace", "Terraform language uses braces to delimit blocks; this } has no opening {.",
                                  self.file, t.line, t.col)
                self.pos += 1
                return body
            if t.kind not in ("ident", "string"):
                raise TFError("Argument or block definition required",
                              "An argument or block definition is required here.", self.file, t.line, t.col)
            name = t.val if t.kind == "ident" else "".join(p for p in t.val if isinstance(p, str))
            self.pos += 1
            nt = self.toks[self.pos]
            if nt.kind == "punct" and nt.val == "=":
                self.pos += 1
                if name in body.attrs:
                    raise TFError("Attribute redefined", f'The argument "{name}" was already set at {self.file}:{body.attrs[name].line}.',
                                  self.file, t.line, t.col)
                expr = self.parse_expr()
                body.attrs[name] = Attr(name, expr, t.line, t.col, self.file)
                self._end_of_item()
                continue
            labels: list[str] = []
            while self.toks[self.pos].kind in ("string", "ident"):
                lt = self.toks[self.pos]
                labels.append("".join(p for p in lt.val if isinstance(p, str)) if lt.kind == "string" else lt.val)
                self.pos += 1
            nt = self.toks[self.pos]
            if nt.kind == "punct" and nt.val == "{":
                self.pos += 1
                inner = self.parse_body(False)
                body.blocks.append(Block(name, labels, inner, t.line, t.col, self.file))
                continue
            raise TFError("Invalid block definition" if labels else "Argument or block definition required",
                          'A block definition must have block content delimited by "{" and "}", starting on the same line as the block header.'
                          if labels else f'Expected an equals sign ("=") to mark the beginning of the attribute value, or a block opening brace.',
                          self.file, nt.line, nt.col)

    def _end_of_item(self) -> None:
        t = self.toks[self.pos]
        if t.kind == "nl":
            return
        if t.kind == "punct" and t.val == "}":
            return
        if t.kind == "eof":
            return
        raise TFError("Missing newline after argument",
                      "An argument definition must end with a newline.", self.file, t.line, t.col)

    # expressions -------------------------------------------------------------
    def parse_expr(self) -> Any:
        cond = self._binary(0)
        if self.is_p("?"):
            self.next()
            a = self.parse_expr()
            self.expect_p(":")
            b = self.parse_expr()
            return ("cond", cond, a, b)
        return cond

    def _binary(self, level: int) -> Any:
        if level >= len(_BINOP_PREC):
            return self._unary()
        left = self._binary(level + 1)
        while True:
            t = self.peek()
            if t.kind == "punct" and t.val in _BINOP_PREC[level]:
                self.next()
                right = self._binary(level + 1)
                left = ("bin", t.val, left, right, t.line)
            else:
                return left

    def _unary(self) -> Any:
        t = self.peek()
        if t.kind == "punct" and t.val in ("!", "-"):
            self.next()
            return ("un", t.val, self._unary())
        return self._postfix(self._primary())

    def _postfix(self, e: Any) -> Any:
        steps: list[Any] = []
        while True:
            t = self.cur()
            if t.kind == "punct" and t.val == ".":
                # splat or attribute / legacy index
                nt = self.toks[self.pos + 1]
                if nt.kind == "punct" and nt.val == "*":
                    self.pos += 2
                    return ("splat", self._wrap(e, steps), self._postfix_steps())
                if nt.kind == "ident":
                    self.pos += 2
                    steps.append(("attr", nt.val, nt.line))
                    continue
                if nt.kind == "number" and isinstance(nt.val, int):
                    self.pos += 2
                    steps.append(("idx", ("lit", nt.val), nt.line))
                    continue
                break
            if t.kind == "punct" and t.val == "[":
                nt = self.toks[self.pos + 1]
                if nt.kind == "punct" and nt.val == "*":
                    self.pos += 2
                    self.expect_p("]")
                    return ("splat", self._wrap(e, steps), self._postfix_steps())
                self.pos += 1
                self.ign += 1
                idx = self.parse_expr()
                self.expect_p("]")
                self.ign -= 1
                steps.append(("idx", idx, t.line))
                continue
            break
        return self._wrap(e, steps)

    def _postfix_steps(self) -> list[Any]:
        steps: list[Any] = []
        while True:
            t = self.cur()
            if t.kind == "punct" and t.val == "." and self.toks[self.pos + 1].kind == "ident":
                steps.append(("attr", self.toks[self.pos + 1].val, t.line))
                self.pos += 2
            elif t.kind == "punct" and t.val == "[" and not (self.toks[self.pos + 1].kind == "punct" and self.toks[self.pos + 1].val == "*"):
                self.pos += 1
                self.ign += 1
                idx = self.parse_expr()
                self.expect_p("]")
                self.ign -= 1
                steps.append(("idx", idx, t.line))
            else:
                return steps

    @staticmethod
    def _wrap(e: Any, steps: list[Any]) -> Any:
        if not steps:
            return e
        if e[0] == "trav":
            return ("trav", e[1], e[2] + steps, e[3])
        return ("access", e, steps)

    def _primary(self) -> Any:
        t = self.next()
        if t.kind == "number":
            return ("lit", t.val)
        if t.kind == "string":
            return self._template(t)
        if t.kind == "ident":
            if t.val == "true":
                return ("lit", True)
            if t.val == "false":
                return ("lit", False)
            if t.val == "null":
                return ("lit", None)
            if self.toks[self.pos].kind == "punct" and self.toks[self.pos].val == "(":
                self.pos += 1
                self.ign += 1
                args: list[Any] = []
                expand = False
                while not self.is_p(")"):
                    args.append(self.parse_expr())
                    if self.is_p("..."):
                        self.next()
                        expand = True
                    if self.is_p(","):
                        self.next()
                        continue
                    break
                self.expect_p(")")
                self.ign -= 1
                return ("call", t.val, args, expand, t.line)
            return ("trav", t.val, [], t.line)
        if t.kind == "punct" and t.val == "(":
            self.ign += 1
            e = self.parse_expr()
            self.expect_p(")")
            self.ign -= 1
            return ("paren", e)
        if t.kind == "punct" and t.val == "[":
            self.ign += 1
            if self.peek().kind == "ident" and self.peek().val == "for":
                e = self._for(is_obj=False, line=t.line)
                self.expect_p("]")
                self.ign -= 1
                return e
            items: list[Any] = []
            while not self.is_p("]"):
                items.append(self.parse_expr())
                if self.is_p(","):
                    self.next()
                    continue
                break
            self.expect_p("]")
            self.ign -= 1
            return ("tuple", items)
        if t.kind == "punct" and t.val == "{":
            self.ign += 1
            if self.peek().kind == "ident" and self.peek().val == "for":
                e = self._for(is_obj=True, line=t.line)
                self.expect_p("}")
                self.ign -= 1
                return e
            pairs: list[Any] = []
            while not self.is_p("}"):
                kt = self.peek()
                if kt.kind == "ident" and self.peek(1).kind == "punct" and self.peek(1).val in ("=", ":"):
                    self.next()
                    key: Any = ("lit", kt.val)
                elif kt.kind == "punct" and kt.val == "(":
                    key = self._primary()
                    key = key[1] if key[0] == "paren" else key
                else:
                    key = self.parse_expr()
                sep = self.next()
                if not (sep.kind == "punct" and sep.val in ("=", ":")):
                    raise TFError("Missing key/value separator", "Expected an equals sign (\"=\") or colon (\":\") to mark the beginning of the value.",
                                  self.file, sep.line, sep.col)
                pairs.append((key, self.parse_expr()))
                if self.is_p(","):
                    self.next()
            self.expect_p("}")
            self.ign -= 1
            return ("obj", pairs)
        raise TFError("Invalid expression", f"Expected the start of an expression, but found {self._desc(t)}.", self.file, t.line, t.col)

    def _for(self, is_obj: bool, line: int) -> Any:
        self.next()  # for
        k = self.next()
        key_var, val_var = None, k.val
        if self.is_p(","):
            self.next()
            key_var, val_var = k.val, self.next().val
        kw = self.next()
        if not (kw.kind == "ident" and kw.val == "in"):
            raise TFError("Invalid 'for' expression", "Expected the 'in' keyword.", self.file, kw.line, kw.col)
        coll = self.parse_expr()
        self.expect_p(":")
        first = self.parse_expr()
        second = None
        if is_obj:
            self.expect_p("=>")
            second = self.parse_expr()
        group = False
        if self.is_p("..."):
            self.next()
            group = True
        cond = None
        if self.peek().kind == "ident" and self.peek().val == "if":
            self.next()
            cond = self.parse_expr()
        return ("for", is_obj, key_var, val_var, coll, first, second, cond, group)

    def _template(self, t: Tok) -> Any:
        parts = t.val
        if all(isinstance(p, str) for p in parts):
            return ("lit", "".join(parts))
        out: list[Any] = []
        for p in parts:
            if isinstance(p, str):
                out.append(("lit", p))
            else:
                _, src, ln = p
                toks = tokenize(src, self.file)
                for tk in toks:
                    tk.line += ln - 1
                sub = Parser(toks, self.file)
                sub.ign = 1
                e = sub.parse_expr()
                if sub.peek().kind != "eof":
                    raise TFError("Invalid template interpolation", "Extra characters after the interpolated expression.", self.file, ln)
                out.append(e)
        if len(out) == 1 and not isinstance(parts[0], str):
            return out[0]  # "${expr}" keeps the expression's own type
        return ("tmpl", out)


def parse_body(src: str, file: str = "") -> Body:
    return Parser(tokenize(src, file), file).parse_body(top=True)


def parse_expr_src(src: str, file: str = "") -> Any:
    p = Parser(tokenize(src, file), file)
    p.ign = 1
    return p.parse_expr()


# ── reference extraction (static) ────────────────────────────────────────────

def walk_exprs(e: Any, fn: Callable[[Any], None]) -> None:
    if not isinstance(e, tuple):
        return
    fn(e)
    kind = e[0]
    if kind == "tmpl":
        for p in e[1]:
            walk_exprs(p, fn)
    elif kind == "trav":
        for s in e[2]:
            if s[0] == "idx":
                walk_exprs(s[1], fn)
    elif kind == "access":
        walk_exprs(e[1], fn)
        for s in e[2]:
            if s[0] == "idx":
                walk_exprs(s[1], fn)
    elif kind == "call":
        for a in e[2]:
            walk_exprs(a, fn)
    elif kind == "cond":
        for a in e[1:]:
            walk_exprs(a, fn)
    elif kind == "bin":
        walk_exprs(e[2], fn)
        walk_exprs(e[3], fn)
    elif kind == "un":
        walk_exprs(e[2], fn)
    elif kind == "paren":
        walk_exprs(e[1], fn)
    elif kind == "tuple":
        for a in e[1]:
            walk_exprs(a, fn)
    elif kind == "obj":
        for k, v in e[1]:
            walk_exprs(k, fn)
            walk_exprs(v, fn)
    elif kind == "for":
        for a in (e[4], e[5], e[6], e[7]):
            if a is not None:
                walk_exprs(a, fn)
    elif kind == "splat":
        walk_exprs(e[1], fn)
        for s in e[2]:
            if s[0] == "idx":
                walk_exprs(s[1], fn)


def traversals(e: Any, local_names: set[str] | None = None) -> list[tuple[str, list[Any], int]]:
    """Every (root, steps, line) traversal in an expression, skipping for-expression iterator names."""
    found: list[tuple[str, list[Any], int]] = []
    iters: set[str] = set(local_names or ())

    def visit(x: Any) -> None:
        if x[0] == "for":
            for nm in (x[2], x[3]):
                if nm:
                    iters.add(nm)
        if x[0] == "trav" and x[1] not in iters:
            found.append((x[1], x[2], x[3]))

    walk_exprs(e, visit)
    return found


# ── types ────────────────────────────────────────────────────────────────────

def parse_type(e: Any) -> Any:
    """Variable `type = ...` expression -> normalised type: str | ("list", t) | ("object", {k: t}) ..."""
    if e is None:
        return "any"
    if e[0] == "trav" and not e[2]:
        if e[1] in ("string", "number", "bool", "any"):
            return e[1]
        raise TFError("Invalid type specification", f'The keyword "{e[1]}" is not a valid type specification.')
    if e[0] == "call":
        name, args = e[1], e[2]
        if name in ("list", "set", "map") and len(args) == 1:
            return (name, parse_type(args[0]))
        if name == "tuple" and len(args) == 1 and args[0][0] == "tuple":
            return ("tuple", [parse_type(a) for a in args[0][1]])
        if name == "object" and len(args) == 1 and args[0][0] == "obj":
            return ("object", {_key_name(k): parse_type(v) for k, v in args[0][1]})
        if name == "optional":
            return ("optional", parse_type(args[0]), None)
    raise TFError("Invalid type specification", "Expected a valid type constructor such as string, number, bool, list(...), map(...) or object({...}).")


def _key_name(k: Any) -> str:
    if k[0] == "lit":
        return str(k[1])
    if k[0] == "trav" and not k[2]:
        return k[1]
    raise TFError("Invalid object key", "Object type keys must be simple names.")


def type_name(t: Any) -> str:
    if isinstance(t, str):
        return t
    if t[0] in ("list", "set", "map"):
        inner = type_name(t[1])
        return f"{t[0]} of {inner}" if inner != "any" else t[0]
    if t[0] == "object":
        return "object"
    if t[0] == "tuple":
        return "tuple"
    return "any"


def value_type_name(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, TFSet):
        return "set"
    if isinstance(v, (list, tuple)):
        return "tuple"
    if isinstance(v, dict):
        return "object"
    return "unknown"


def convert(v: Any, t: Any) -> Any:
    """Convert v to type t the way Terraform does, or raise ValueError(reason)."""
    if v is UNKNOWN or t == "any":
        return v
    if v is None:
        return None
    if isinstance(t, tuple) and t[0] == "optional":
        return convert(v, t[1])
    if t == "string":
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return _num_str(v)
        if isinstance(v, str):
            return v
        raise ValueError("string required")
    if t == "number":
        if isinstance(v, bool):
            raise ValueError("number required")
        if isinstance(v, (int, float)):
            return v
        if isinstance(v, str):
            try:
                f = float(v)
            except ValueError:
                raise ValueError("a number is required")
            return int(f) if f == int(f) else f
        raise ValueError("number required")
    if t == "bool":
        if isinstance(v, bool):
            return v
        if isinstance(v, str) and v in ("true", "false"):
            return v == "true"
        raise ValueError("bool required")
    kind = t[0]
    if kind in ("list", "set"):
        if not isinstance(v, (list, tuple)):
            raise ValueError(f"{'list' if kind == 'list' else 'set'} of {type_name(t[1])} required" if t[1] != "any" else f"{kind} required")
        out = [convert(x, t[1]) for x in v]
        if kind == "set":
            seen, uniq = set(), []
            for x in out:
                k = json.dumps(x, sort_keys=True, default=str)
                if k not in seen:
                    seen.add(k)
                    uniq.append(x)
            return TFSet(uniq)
        return out
    if kind == "map":
        if not isinstance(v, dict):
            raise ValueError(f"map of {type_name(t[1])} required" if t[1] != "any" else "map required")
        return {k: convert(x, t[1]) for k, x in v.items()}
    if kind == "object":
        if not isinstance(v, dict):
            raise ValueError("object required")
        out = {}
        for k, sub in t[1].items():
            optional = isinstance(sub, tuple) and sub[0] == "optional"
            if k not in v:
                if optional:
                    out[k] = sub[2]
                    continue
                raise ValueError(f'attribute "{k}" is required')
            out[k] = convert(v[k], sub)
        extra = set(v) - set(t[1])
        if extra:
            raise ValueError(f'unsupported attribute "{sorted(extra)[0]}"')
        return out
    if kind == "tuple":
        if not isinstance(v, (list, tuple)) or len(v) != len(t[1]):
            raise ValueError("tuple required")
        return [convert(x, s) for x, s in zip(v, t[1])]
    return v


def _num_str(v: Any) -> str:
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


# ── evaluator ────────────────────────────────────────────────────────────────

class EvalCtx:
    """What an expression can see. `resolve_root(name)` supplies var/local/resource/module roots."""

    def __init__(self, resolve_root: Callable[["EvalCtx", str, int], Any], file: str = "", context: str = ""):
        self.resolve_root = resolve_root
        self.file, self.context = file, context
        self.scope: dict[str, Any] = {}       # each / count / for-iterators
        self.touched_sensitive = False
        self.read_roots: list[str] = []


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v in ("true", "false"):
        return v == "true"
    raise TFError("Incorrect condition type", f"The condition expression must be of type bool, not {value_type_name(v)}.")


def evaluate(e: Any, ctx: EvalCtx) -> Any:
    kind = e[0]
    if kind == "lit":
        return e[1]
    if kind == "paren":
        return evaluate(e[1], ctx)
    if kind == "tmpl":
        out: list[str] = []
        for p in e[1]:
            v = evaluate(p, ctx)
            if v is UNKNOWN:
                return UNKNOWN
            if v is None:
                raise TFError("Invalid template interpolation", "The expression result is null. Cannot include a null value in a string template.")
            if isinstance(v, (list, dict)):
                raise TFError("Invalid template interpolation", f"Cannot include the given value in a string template: string required, not {value_type_name(v)}.")
            out.append(convert(v, "string"))
        return "".join(out)
    if kind == "trav":
        return _traverse(_root(e[1], ctx, e[3]), e[2], ctx, e[1])
    if kind == "access":
        return _traverse(evaluate(e[1], ctx), e[2], ctx, "value")
    if kind == "splat":
        base = evaluate(e[1], ctx)
        if base is UNKNOWN:
            return UNKNOWN
        items = [] if base is None else (list(base) if isinstance(base, (list, tuple)) else [base])
        return [_traverse(x, e[2], ctx, "value") for x in items]
    if kind == "tuple":
        return [evaluate(x, ctx) for x in e[1]]
    if kind == "obj":
        out_d: dict = {}
        for k, v in e[1]:
            kv = evaluate(k, ctx)
            if kv is UNKNOWN:
                return UNKNOWN
            out_d[convert(kv, "string")] = evaluate(v, ctx)
        return out_d
    if kind == "un":
        v = evaluate(e[2], ctx)
        if v is UNKNOWN:
            return UNKNOWN
        if e[1] == "!":
            return not _truthy(v)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise TFError("Invalid operand", "Unsuitable value for unary minus: a number is required.")
        return -v
    if kind == "bin":
        return _binop(e, ctx)
    if kind == "cond":
        c = evaluate(e[1], ctx)
        if c is UNKNOWN:
            return UNKNOWN
        return evaluate(e[2] if _truthy(c) else e[3], ctx)
    if kind == "call":
        return _call(e, ctx)
    if kind == "for":
        return _for(e, ctx)
    raise TFError("Unsupported expression", f"The simulator cannot evaluate a {kind} expression.")


def _root(name: str, ctx: EvalCtx, line: int) -> Any:
    if name in ctx.scope:
        return ctx.scope[name]
    ctx.read_roots.append(name)
    return ctx.resolve_root(ctx, name, line)


def _traverse(v: Any, steps: list[Any], ctx: EvalCtx, label: str) -> Any:
    for st in steps:
        if v is UNKNOWN:
            return UNKNOWN
        if st[0] == "attr":
            name = st[1]
            if isinstance(v, dict):
                if name not in v:
                    raise TFError("Unsupported attribute", f'This object does not have an attribute named "{name}".', ctx.file, st[2], 0, ctx.context)
                if name in getattr(v, "sens", ()):
                    ctx.touched_sensitive = True
                v = v[name]
            elif isinstance(v, (list, tuple)) and name.isdigit():
                v = _index(v, int(name), ctx, st[2])
            elif v is None:
                raise TFError("Attempt to get attribute from null value", "This value is null, so it does not have any attributes.", ctx.file, st[2], 0, ctx.context)
            else:
                raise TFError("Unsupported attribute", f"Can't access attributes on a primitive-typed value ({value_type_name(v)}).", ctx.file, st[2], 0, ctx.context)
        else:
            idx = evaluate(st[1], ctx)
            if idx is UNKNOWN:
                return UNKNOWN
            if isinstance(v, dict):
                key = convert(idx, "string")
                if key not in v:
                    raise TFError("Invalid index", "The given key does not identify an element in this collection value.", ctx.file, st[2], 0, ctx.context)
                v = v[key]
            elif isinstance(v, (list, tuple)):
                v = _index(v, convert(idx, "number"), ctx, st[2])
            else:
                raise TFError("Invalid index", f"This value does not have any indices ({value_type_name(v)}).", ctx.file, st[2], 0, ctx.context)
    return v


def _index(seq: Any, i: Any, ctx: EvalCtx, line: int) -> Any:
    if not isinstance(i, int) or i < 0 or i >= len(seq):
        raise TFError("Invalid index", f"The given key does not identify an element in this collection value: the given index {i} is out of range.",
                      ctx.file, line, 0, ctx.context)
    return seq[i]


def _num(v: Any, op: str) -> float | int:
    try:
        v = convert(v, "number") if isinstance(v, str) else v
    except ValueError:
        raise TFError("Invalid operand", f'Unsuitable value for the "{op}" operator: a number is required.')
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise TFError("Invalid operand", f'Unsuitable value for the "{op}" operator: a number is required.')
    return v


def _binop(e: Any, ctx: EvalCtx) -> Any:
    op = e[1]
    if op in ("&&", "||"):
        left = evaluate(e[2], ctx)
        if left is UNKNOWN:
            evaluate(e[3], ctx)
            return UNKNOWN
        lv = _truthy(left)
        if op == "&&" and not lv:
            return False
        if op == "||" and lv:
            return True
        right = evaluate(e[3], ctx)
        return UNKNOWN if right is UNKNOWN else _truthy(right)
    left, right = evaluate(e[2], ctx), evaluate(e[3], ctx)
    if left is UNKNOWN or right is UNKNOWN:
        return UNKNOWN
    if op in ("==", "!="):
        eq = _loose_eq(left, right)
        return eq if op == "==" else not eq
    if op in ("<", ">", "<=", ">="):
        a, b = _num(left, op), _num(right, op)
        return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
    a, b = _num(left, op), _num(right, op)
    if op == "+":
        r = a + b
    elif op == "-":
        r = a - b
    elif op == "*":
        r = a * b
    elif op == "/":
        if b == 0:
            raise TFError("Division by zero", "This expression divides by zero.")
        r = a / b
    else:
        if b == 0:
            raise TFError("Division by zero", "This expression divides by zero.")
        r = math.fmod(a, b)
    return int(r) if isinstance(r, float) and r == int(r) else r


def _loose_eq(a: Any, b: Any) -> bool:
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_loose_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_loose_eq(a[k], b[k]) for k in a)
    return a == b


def _for(e: Any, ctx: EvalCtx) -> Any:
    _, is_obj, kvar, vvar, coll_e, first, second, cond, group = e
    coll = evaluate(coll_e, ctx)
    if coll is UNKNOWN:
        return UNKNOWN
    if isinstance(coll, dict):
        pairs = list(coll.items())
    elif isinstance(coll, (list, tuple)):
        pairs = list(enumerate(coll))
    else:
        raise TFError("Iteration over non-iterable value", f"A value of type {value_type_name(coll)} cannot be used as the collection in a 'for' expression.")
    if isinstance(coll, TFSet):
        pairs = [(v, v) for v in coll]
    saved = dict(ctx.scope)
    out_list: list[Any] = []
    out_obj: dict = {}
    try:
        for k, v in pairs:
            if kvar:
                ctx.scope[kvar] = k
            ctx.scope[vvar] = v
            if cond is not None:
                c = evaluate(cond, ctx)
                if c is UNKNOWN:
                    return UNKNOWN
                if not _truthy(c):
                    continue
            if is_obj:
                key = evaluate(first, ctx)
                val = evaluate(second, ctx)
                if key is UNKNOWN:
                    return UNKNOWN
                key = convert(key, "string")
                if group:
                    out_obj.setdefault(key, []).append(val)
                else:
                    if key in out_obj:
                        raise TFError("Duplicate object key", f'Two different items produced the key "{key}" in this \'for\' expression. If duplicates are expected, use the ellipsis (...) after the value expression to enable grouping by key.')
                    out_obj[key] = val
            else:
                out_list.append(evaluate(first, ctx))
    finally:
        ctx.scope.clear()
        ctx.scope.update(saved)
    return out_obj if is_obj else out_list


# ── functions ────────────────────────────────────────────────────────────────

def _fn_format(fmt: str, *args: Any) -> str:
    idx = 0

    def sub(m: re.Match) -> str:
        nonlocal idx
        spec = m.group(0)
        if spec == "%%":
            return "%"
        if idx >= len(args):
            raise TFError("Error in function call", "Call to function \"format\" failed: not enough arguments for format verbs.")
        a = args[idx]
        idx += 1
        verb = spec[-1]
        try:
            if verb == "d":
                return (spec % int(_num(a, "format")))
            if verb in "fgeE":
                return spec % float(_num(a, "format"))
            if verb == "s":
                return spec % convert(a, "string") if not isinstance(a, (list, dict)) else spec % json.dumps(a)
            if verb == "v":
                return spec[:-1].replace("%", "") and (spec[:-1] + "s") % convert(a, "string") or convert(a, "string")
            if verb == "q":
                return json.dumps(convert(a, "string"))
            if verb in "xXob":
                return spec % int(_num(a, "format"))
        except (TypeError, ValueError):
            raise TFError("Error in function call", f'Call to function "format" failed: unsuitable value for verb {spec}.')
        raise TFError("Error in function call", f'Call to function "format" failed: unsupported format verb {spec}.')

    return re.sub(r"%[-+ 0#]*\d*(?:\.\d+)?[a-zA-Z%]", sub, fmt)


def _cidrsubnet(prefix: str, newbits: int, num: int) -> str:
    try:
        net = ipaddress.ip_network(prefix, strict=False)
        subs = list(net.subnets(prefixlen_diff=int(newbits)))
        return str(subs[int(num)])
    except (ValueError, IndexError):
        raise TFError("Error in function call", f'Call to function "cidrsubnet" failed: prefix extension of {newbits} bits with netnum {num} is not valid for {prefix}.')


def _flatten(v: Any) -> list:
    out: list = []
    for x in v:
        if isinstance(x, (list, tuple)):
            out.extend(_flatten(x))
        else:
            out.append(x)
    return out


def _contains(coll: Any, item: Any) -> bool:
    if not isinstance(coll, (list, tuple)):
        raise TFError("Error in function call", 'Call to function "contains" failed: argument must be a list, tuple, or set.')
    return any(_loose_eq(x, item) for x in coll)


def _lookup(m: Any, key: Any, *default: Any) -> Any:
    if isinstance(m, dict) and key in m:
        return m[key]
    if default:
        return default[0]
    raise TFError("Error in function call", f'Call to function "lookup" failed: the given key does not identify an element in this collection value.')


def _tostr(v: Any) -> Any:
    return convert(v, "string")


def _merge(*maps: Any) -> dict:
    out: dict = {}
    for m in maps:
        if m is None:
            continue
        if not isinstance(m, dict):
            raise TFError("Error in function call", 'Call to function "merge" failed: arguments must be maps or objects.')
        out.update(m)
    return out


def _tolist(v: Any) -> list:
    if isinstance(v, (list, tuple)):
        return list(v)
    raise TFError("Error in function call", 'Call to function "tolist" failed: cannot convert to list.')


def _toset(v: Any) -> TFSet:
    if not isinstance(v, (list, tuple)):
        raise TFError("Error in function call", 'Call to function "toset" failed: cannot convert to set.')
    seen, out = set(), TFSet()
    for x in v:
        k = json.dumps(x, sort_keys=True, default=str)
        if k not in seen:
            seen.add(k)
            out.append(x)
    if out and all(isinstance(x, str) for x in out):
        out = TFSet(sorted(out))
    elif out and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in out):
        out = TFSet(sorted(out))
    return out


def _element(v: Any, i: Any) -> Any:
    if not isinstance(v, (list, tuple)) or not v:
        raise TFError("Error in function call", 'Call to function "element" failed: cannot use element function with an empty list.')
    return v[int(i) % len(v)]


def _regex_replace(s: str, pat: str, rep: str) -> str:
    if len(pat) > 1 and pat.startswith("/") and pat.endswith("/"):
        return re.sub(pat[1:-1], rep, s)
    return s.replace(pat, rep)


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "length": lambda v: len(v) if isinstance(v, (list, tuple, dict, str)) else (_ for _ in ()).throw(
        TFError("Error in function call", 'Call to function "length" failed: argument must be a string, a collection type, or a structural type.')),
    "lower": lambda s: _tostr(s).lower(), "upper": lambda s: _tostr(s).upper(),
    "title": lambda s: _tostr(s).title(), "trimspace": lambda s: _tostr(s).strip(),
    "format": _fn_format, "join": lambda sep, lst: sep.join(_tostr(x) for x in lst),
    "split": lambda sep, s: s.split(sep), "concat": lambda *ls: [x for l in ls for x in l],
    "merge": _merge, "keys": lambda m: sorted(m), "values": lambda m: [m[k] for k in sorted(m)],
    "lookup": _lookup, "contains": _contains, "toset": _toset, "tolist": _tolist,
    "tomap": lambda m: dict(m), "tostring": _tostr, "tonumber": lambda v: convert(v, "number"),
    "tobool": lambda v: convert(v, "bool"), "element": _element, "flatten": lambda l: _flatten(l),
    "distinct": lambda l: list(_toset(l)), "sort": lambda l: sorted(l), "reverse": lambda l: list(reversed(l)),
    "max": lambda *a: max(_flatten(a)), "min": lambda *a: min(_flatten(a)), "abs": abs,
    "ceil": lambda v: math.ceil(v), "floor": lambda v: math.floor(v),
    "replace": lambda s, a, b: _regex_replace(s, a, b), "substr": lambda s, o, n: s[o:] if n < 0 else s[o:o + n],
    "startswith": lambda s, p: s.startswith(p), "endswith": lambda s, p: s.endswith(p),
    "compact": lambda l: [x for x in l if x not in ("", None)], "range": lambda *a: list(range(*[int(x) for x in a])),
    "zipmap": lambda k, v: dict(zip(k, v)), "cidrsubnet": _cidrsubnet,
    "jsonencode": lambda v: json.dumps(v, separators=(",", ":"), sort_keys=False, default=str),
    "jsondecode": lambda s: json.loads(s), "base64encode": lambda s: __import__("base64").b64encode(s.encode()).decode(),
    "anytrue": lambda l: any(l), "alltrue": lambda l: all(l),
    "one": lambda l: (l[0] if len(l) == 1 else None) if len(l) <= 1 else (_ for _ in ()).throw(
        TFError("Error in function call", 'Call to function "one" failed: must be a list, set, or tuple value with either zero or one elements.')),
    "index": lambda l, v: next((i for i, x in enumerate(l) if _loose_eq(x, v)), None),
    "coalesce": lambda *a: next((x for x in a if x not in (None, "")), None),
}

# Workspace files visible to file()/templatefile(); set by the CLI for the duration of one command.
WORKSPACE_FILES: contextvars.ContextVar = contextvars.ContextVar("tf_workspace_files", default=None)
SIM_NOW = "2026-10-27T09:00:00Z"   # timestamp() is fixed in the lab so plans are reproducible


def _fn_error(name: str, msg: str) -> TFError:
    return TFError("Error in function call", f'Call to function "{name}" failed: {msg}.')


def _regex_obj(m: "re.Match") -> Any:
    if m.re.groupindex:
        return {k: m.group(k) for k in m.re.groupindex}
    if m.re.groups:
        return list(m.groups())
    return m.group(0)


def _regex(pat: str, s: str) -> Any:
    try:
        m = re.search(pat, s)
    except re.error as exc:
        raise _fn_error("regex", f"invalid regexp: {exc}")
    if m is None:
        raise _fn_error("regex", "pattern did not match any part of the given string")
    return _regex_obj(m)


def _regexall(pat: str, s: str) -> list:
    try:
        return [_regex_obj(m) for m in re.finditer(pat, s)]
    except re.error as exc:
        raise _fn_error("regexall", f"invalid regexp: {exc}")


def _slice(lst: Any, a: int, b: int) -> list:
    if not isinstance(lst, (list, tuple)) or not (0 <= a <= b <= len(lst)):
        raise _fn_error("slice", "start or end index out of range")
    return list(lst[int(a):int(b)])


def _network(cidr: str) -> "ipaddress.IPv4Network":
    """Parse a CIDR prefix the way Terraform's cidr* functions do: the /length is required, host bits are allowed."""
    if not isinstance(cidr, str) or "/" not in cidr:
        raise TFError("Error in function call", f'Call to function "cidr" failed: invalid CIDR expression: no / in {cidr!r}.')
    try:
        return ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        raise TFError("Error in function call", f'Call to function "cidr" failed: invalid CIDR expression: {cidr!r} is not a valid CIDR block.')


def _cidrhost(prefix: str, n: int) -> str:
    net = _network(prefix)
    try:
        return str(net[int(n)])
    except IndexError:
        raise _fn_error("cidrhost", f"prefix of {net.prefixlen} does not accommodate a host numbered {n}")


def _cidrnetmask(prefix: str) -> str:
    return str(_network(prefix).netmask)


def _cidrsubnets(prefix: str, *newbits: int) -> list:
    net = _network(prefix)
    out, cur = [], int(net.network_address)
    for nb in newbits:
        size = 2 ** (32 - net.prefixlen - int(nb))
        if cur % size:
            cur += size - (cur % size)
        out.append(f"{ipaddress.ip_address(cur)}/{net.prefixlen + int(nb)}")
        cur += size
    return out


def _setop(name: str):
    def fn(*sets: Any) -> TFSet:
        keys = [[json.dumps(x, sort_keys=True, default=str) for x in st] for st in sets]
        if name == "union":
            return _toset([x for st in sets for x in st])
        if name == "intersection":
            keep = set.intersection(*[set(k) for k in keys])
            return _toset([x for x in sets[0] if json.dumps(x, sort_keys=True, default=str) in keep])
        drop = set(keys[1])
        return _toset([x for x in sets[0] if json.dumps(x, sort_keys=True, default=str) not in drop])
    return fn


def _chunklist(lst: list, n: int) -> list:
    if int(n) <= 0:
        return [list(lst)] if lst else []
    return [list(lst[i:i + int(n)]) for i in range(0, len(lst), int(n))]


def _parseint(s: str, base: int) -> int:
    try:
        return int(str(s), int(base))
    except ValueError:
        raise _fn_error("parseint", "cannot parse the given string as a number in the given base")


def _urlencode(s: str) -> str:
    import urllib.parse
    return urllib.parse.quote_plus(_tostr(s))


def _formatlist(fmt: str, *args: Any) -> list:
    n = max((len(a) for a in args if isinstance(a, (list, tuple))), default=1)
    return [_fn_format(fmt, *[(a[i] if isinstance(a, (list, tuple)) else a) for a in args]) for i in range(n)]


def _indent(n: int, s: str) -> str:
    pad = " " * int(n)
    first, *rest = s.split("\n")
    return "\n".join([first] + [pad + ln for ln in rest])


def _hash(algo: str):
    return lambda s: hashlib.new(algo, _tostr(s).encode()).hexdigest()


def _sum(lst: Any) -> Any:
    return sum(_num(x, "sum") for x in lst)


def _file(path: str) -> str:
    files = WORKSPACE_FILES.get() or {}
    p = path[2:] if path.startswith("./") else path
    if p not in files:
        raise _fn_error("file", f"no file exists at {path}; this function works only with files that are part of the configuration")
    return files[p]


def _filebase64(path: str) -> str:
    import base64
    return base64.b64encode(_file(path).encode()).decode()


def _glob_regex(pattern: str) -> str:
    """Terraform's fileset pattern: `*` and `?` stay inside one directory, `**` crosses them, `{a,b}` is either."""
    out, i, braces = [], 0, 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern[i:i + 3] == "**/":
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern[i:i + 2] == "**":
            out.append(".*")
            i += 2
            continue
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "{":
            braces += 1
            out.append("(?:")
        elif ch == "}" and braces:
            braces -= 1
            out.append(")")
        elif ch == "," and braces:
            out.append("|")
        elif ch == "[" and "]" in pattern[i + 1:]:
            end = pattern.index("]", i + 1)
            body = pattern[i + 1:end]
            out.append("[" + ("^" + body[1:] if body.startswith(("!", "^")) else body) + "]")
            i = end
        else:
            out.append(re.escape(ch))
        i += 1
    return "".join(out)


def _fileset(path: str, pattern: str) -> list[str]:
    """The files of the configuration below `path` that match `pattern`, relative to `path`."""
    files = WORKSPACE_FILES.get() or {}
    base = posixpath.normpath(_tostr(path) or ".")
    prefix = "" if base == "." else base + "/"
    try:
        matcher = re.compile(_glob_regex(_tostr(pattern)))
    except re.error:
        raise _fn_error("fileset", f"failed to glob pattern ({pattern}): syntax error in pattern")
    return _toset([n[len(prefix):] for n in files if n.startswith(prefix) and matcher.fullmatch(n[len(prefix):])])


def _matchkeys(values: Any, keys: Any, search: Any) -> list:
    if len(values) != len(keys):
        raise _fn_error("matchkeys", "length of keys and values should be equal")
    wanted = list(search)
    return [v for v, k in zip(values, keys) if k in wanted]


def _fileexists(path: str) -> bool:
    name = path[2:] if path.startswith("./") else path
    return name in (WORKSPACE_FILES.get() or {})


def _file_hash(algo: str):
    return lambda p: _hash(algo)(_file(p))


def _base64_digest(algo: str):
    import base64
    return lambda s: base64.b64encode(hashlib.new(algo, _tostr(s).encode()).digest()).decode()


def _base64gzip(s: str) -> str:
    import base64
    import gzip
    return base64.b64encode(gzip.compress(_tostr(s).encode(), mtime=0)).decode()


def _textencodebase64(s: str, encoding: str) -> str:
    import base64
    try:
        return base64.b64encode(_tostr(s).encode(encoding)).decode()
    except (LookupError, UnicodeError):
        raise _fn_error("textencodebase64", f'"{encoding}" is not a supported IANA encoding name or alias, or cannot encode the string')


def _textdecodebase64(s: str, encoding: str) -> str:
    import base64
    try:
        return base64.b64decode(_tostr(s), validate=True).decode(encoding)
    except (LookupError, ValueError):
        raise _fn_error("textdecodebase64", "failed to decode the string with the given encoding")


def _bcrypt(s: str, cost: int = 10) -> str:
    """Salted like the real function, so the value differs on every evaluation."""
    import bcrypt
    cost = int(cost)
    if cost < 4:
        cost = 10
    if cost > 31:
        raise _fn_error("bcrypt", f"crypto/bcrypt: cost {cost} is outside allowed range (4,31)")
    if len(_tostr(s).encode()) > 72:
        raise _fn_error("bcrypt", "bcrypt: password length exceeds 72 bytes")
    if cost > 14:
        raise _fn_error("bcrypt", "a cost above 14 is not run in this lab (it would take minutes)")
    return bcrypt.hashpw(_tostr(s).encode(), bcrypt.gensalt(rounds=cost, prefix=b"2a")).decode()


def _rsadecrypt(*_args: Any) -> str:
    raise _fn_error("rsadecrypt", "RSA decryption is not modelled in this lab")


def _uuidv5(namespace: str, name: str) -> str:
    import uuid
    known = {"dns": uuid.NAMESPACE_DNS, "url": uuid.NAMESPACE_URL, "oid": uuid.NAMESPACE_OID, "x500": uuid.NAMESPACE_X500}
    try:
        space = known.get(_tostr(namespace)) or uuid.UUID(_tostr(namespace))
    except ValueError:
        raise _fn_error("uuidv5", "uuidv5() doesn't support namespace, it must be a UUID or one of dns, url, oid, x500")
    return str(uuid.uuid5(space, _tostr(name)))


def _templatefile(path: str, vars_: Any) -> str:
    return _render_template(_file(path), vars_, "templatefile", path)


def _render_template(body: str, vars_: Any, function: str, path: str = "<template>") -> str:
    def sub(m: "re.Match") -> str:
        key = m.group(1).strip()
        if key not in (vars_ or {}):
            raise TFError("Error in function call", f'Call to function "{function}" failed: {path}:1,1-1: Invalid reference; there is no variable named "{key}".')
        return _tostr(vars_[key])
    return re.sub(r"\$\{\s*([A-Za-z_][\w]*)\s*\}", sub, body)


def _base64decode(s: str) -> str:
    import base64
    try:
        return base64.b64decode(_tostr(s), validate=True).decode()
    except Exception:  # noqa: BLE001
        raise _fn_error("base64decode", "failed to decode base64 data")


def _timeadd(ts: str, dur: str) -> str:
    import datetime as dt
    m = re.fullmatch(r"(-?\d+)(h|m|s)", dur)
    if not m:
        raise _fn_error("timeadd", f'not a valid duration string: "{dur}"')
    d = dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ") + dt.timedelta(**{{"h": "hours", "m": "minutes", "s": "seconds"}[m.group(2)]: int(m.group(1))})
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _formatdate(fmt: str, ts: str) -> str:
    import datetime as dt
    try:
        d = dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise _fn_error("formatdate", "timestamp must be in RFC 3339 format")
    table = [("YYYY", "%Y"), ("YY", "%y"), ("MMMM", "%B"), ("MMM", "%b"), ("MM", "%m"), ("DD", "%d"), ("hh", "%H"), ("mm", "%M"), ("ss", "%S"), ("EEEE", "%A"), ("EEE", "%a")]
    out = fmt
    for k, v in table:
        out = out.replace(k, d.strftime(v))
    return out


def _coalescelist(*lists: Any) -> list:
    for l in lists:
        if l:
            return list(l)
    raise _fn_error("coalescelist", "no non-null, non-empty-string arguments")


def _transpose(m: dict) -> dict:
    out: dict = {}
    for k, vs in m.items():
        for v in vs:
            out.setdefault(v, []).append(k)
    return {k: out[k] for k in sorted(out)}


def _yamlencode(v: Any) -> str:
    """Block-style YAML with every string quoted, the shape Terraform's yamlencode writes."""
    import yaml

    class _Dumper(yaml.SafeDumper):
        def ignore_aliases(self, data):
            return True

    _Dumper.add_representer(str, lambda d, s: d.represent_scalar("tag:yaml.org,2002:str", s, style='"'))
    return yaml.dump(json.loads(json.dumps(v, default=str)), Dumper=_Dumper, default_flow_style=False, sort_keys=True, width=4096)


def _yamldecode(s: str) -> Any:
    import yaml
    try:
        return json.loads(json.dumps(yaml.safe_load(_tostr(s)), default=str))
    except (yaml.YAMLError, TypeError, ValueError) as exc:
        raise _fn_error("yamldecode", f"invalid YAML: {str(exc).splitlines()[0]}")


def _csvdecode(s: str) -> list:
    import csv
    reader = csv.DictReader(io.StringIO(_tostr(s)))
    rows = list(reader)
    if any(None in r or None in r.values() for r in rows):
        raise _fn_error("csvdecode", "wrong number of fields")
    return [dict(r) for r in rows]


def _setproduct(*lists: Any) -> list:
    if len(lists) < 2 or not all(isinstance(v, (list, tuple)) for v in lists):
        raise _fn_error("setproduct", "at least two lists or sets are required")
    return [list(row) for row in itertools.product(*lists)]


def _timecmp(a: str, b: str) -> int:
    import datetime as dt
    try:
        x, y = (dt.datetime.fromisoformat(_tostr(t).replace("Z", "+00:00")) for t in (a, b))
        return (x > y) - (x < y)
    except (TypeError, ValueError):
        raise _fn_error("timecmp", "timestamps must be in RFC 3339 format")


def _base64sha256(s: str) -> str:
    import base64
    return base64.b64encode(hashlib.sha256(_tostr(s).encode()).digest()).decode()


FUNCTIONS.update({
    "yamlencode": _yamlencode, "yamldecode": _yamldecode, "csvdecode": _csvdecode, "setproduct": _setproduct, "timecmp": _timecmp,
    "base64sha256": _base64sha256, "strrev": lambda s: _tostr(s)[::-1], "basename": lambda p: posixpath.basename(p.rstrip("/")),
    "dirname": lambda p: posixpath.dirname(p) or ".",
})


FUNCTIONS.update({
    "regex": _regex, "regexall": _regexall, "slice": _slice, "cidrhost": _cidrhost, "cidrnetmask": _cidrnetmask, "cidrsubnets": _cidrsubnets,
    "setunion": _setop("union"), "setintersection": _setop("intersection"), "setsubtract": _setop("subtract"), "chunklist": _chunklist,
    "parseint": _parseint, "urlencode": _urlencode, "formatlist": _formatlist, "indent": _indent, "md5": _hash("md5"), "sha1": _hash("sha1"),
    "sha256": _hash("sha256"), "sha512": _hash("sha512"), "sum": _sum, "pow": lambda a, b: a ** b, "signum": lambda v: (v > 0) - (v < 0),
    "log": lambda v, b: math.log(v, b), "trimprefix": lambda s, p: s[len(p):] if s.startswith(p) else s,
    "trimsuffix": lambda s, p: s[:-len(p)] if p and s.endswith(p) else s, "trim": lambda s, cs: s.strip(cs),
    "trimleft": lambda s, cs: s.lstrip(cs), "trimright": lambda s, cs: s.rstrip(cs), "strcontains": lambda s, sub: sub in s,
    "base64decode": _base64decode, "file": _file, "templatefile": _templatefile, "timestamp": lambda: SIM_NOW, "timeadd": _timeadd,
    "formatdate": _formatdate, "coalescelist": _coalescelist, "transpose": _transpose,
    "filebase64": _filebase64, "fileset": _fileset, "matchkeys": _matchkeys,
    "uuid": lambda: "b5b1c1a0-3d3a-4a5b-9a52-6c1f4e0d7e11", "tolist": _tolist, "lookup": _lookup,
    "chomp": lambda s: _tostr(s).rstrip("\r\n"), "templatestring": lambda s, v: _render_template(_tostr(s), v, "templatestring"),
    "base64gzip": _base64gzip, "textencodebase64": _textencodebase64, "textdecodebase64": _textdecodebase64,
    "abspath": lambda p: posixpath.normpath(posixpath.join("/workspace", _tostr(p))),
    "pathexpand": lambda p: "/home/learner" + _tostr(p)[1:] if _tostr(p) == "~" or _tostr(p).startswith("~/") else _tostr(p),
    "fileexists": _fileexists, "plantimestamp": lambda: SIM_NOW, "base64sha512": _base64_digest("sha512"), "bcrypt": _bcrypt,
    "filemd5": _file_hash("md5"), "filesha1": _file_hash("sha1"), "filesha256": _file_hash("sha256"), "filesha512": _file_hash("sha512"),
    "filebase64sha256": lambda p: _base64_digest("sha256")(_file(p)), "filebase64sha512": lambda p: _base64_digest("sha512")(_file(p)),
    "rsadecrypt": _rsadecrypt, "uuidv5": _uuidv5,
    "length": FUNCTIONS["length"], "regexall_count": None,
})
FUNCTIONS.pop("regexall_count")


_LAZY = {"can", "try", "sensitive", "nonsensitive"}


def _call(e: Any, ctx: EvalCtx) -> Any:
    _, name, arg_es, expand, line = e
    if name == "sensitive":
        v = evaluate(arg_es[0], ctx)
        ctx.touched_sensitive = True
        return v
    if name == "nonsensitive":
        before = ctx.touched_sensitive
        v = evaluate(arg_es[0], ctx)
        ctx.touched_sensitive = before
        return v
    if name == "can":
        try:
            evaluate(arg_es[0], ctx)
            return True
        except TFError:
            return False
    if name == "try":
        last: TFError | None = None
        for a in arg_es:
            try:
                return evaluate(a, ctx)
            except TFError as exc:
                last = exc
        raise last or TFError("Error in function call", 'Call to function "try" failed.')
    fn = FUNCTIONS.get(name)
    if fn is None:
        raise TFError("Call to unknown function", f'There is no function named "{name}".', ctx.file, line, 0, ctx.context)
    args = [evaluate(a, ctx) for a in arg_es]
    if expand and args and isinstance(args[-1], (list, tuple)):
        args = args[:-1] + list(args[-1])
    if any(a is UNKNOWN for a in args):
        return UNKNOWN
    try:
        return fn(*args)
    except TFError as exc:
        raise exc.anchored(ctx.file, line, 0, ctx.context)
    except (TypeError, ValueError, KeyError, IndexError, AttributeError) as exc:
        raise TFError("Error in function call", f'Call to function "{name}" failed: {exc}.', ctx.file, line, 0, ctx.context)


def simple_value(e: Any) -> Any:
    """Evaluate an expression that must be constant (tfvars, defaults without references)."""
    ctx = EvalCtx(lambda c, n, ln: (_ for _ in ()).throw(TFError("Variables not allowed", "Variables may not be used here.")))
    return evaluate(e, ctx)
