"""A small bash for the CI runner (`run:` steps of the graded DevOps labs).

It understands what pipeline scripts really contain: quoting, `$VAR` / `${VAR:-x}` / `${VAR:0:7}` / `${VAR#prefix}` / `$(cmd)` /
`$((1+2))`, `&&` `||` `;` pipes, redirects (`>` `>>` `2>` `2>&1` `&>` `<` `<<<` heredocs), `if` / `for` / `while` / `case`,
`set -e`, and `exit`. Commands themselves live in `cicd_actions.COMMANDS` and `cicd_cmds`; this module only parses and runs the
language around them. A construct it does not understand (functions, arrays, process substitution) fails with a message that
names it, never silently.

Commands return `(exit_code, stdout)` and write diagnostics through `ctx.emit` (that is their stderr).
"""

from __future__ import annotations

import ast
import fnmatch
import operator
import re

from . import cicd_repo as repo

MAX_LOOP = 200
MAX_DEPTH = 4
RESERVED = {"if", "then", "elif", "else", "fi", "for", "in", "do", "done", "while", "until", "case", "esac", "{", "}", "!"}
STOP = {"then", "elif", "else", "fi", "do", "done", "esac", "}", ";;", ")"}
REDIR_RE = re.compile(r"^(\d*)(>>|>&|>|<<<|<<-?|<&|<)(\d*)$")


class ShellError(Exception):
    pass


class Abort(Exception):
    def __init__(self, rc: int):
        self.rc = rc


# ── tokenizer ─────────────────────────────────────────────────────────────────────────────

class Word:
    """A shell word as segments: (text, mode) with mode raw | dq | sq."""

    def __init__(self, segs: list[tuple[str, str]]):
        self.segs = segs

    @property
    def text(self) -> str:
        return "".join(s for s, _ in self.segs)

    @property
    def plain(self) -> bool:
        return all(m != "sq" for _, m in self.segs) and not any(m == "sq" for _, m in self.segs)

    def reserved(self, name: str) -> bool:
        return len(self.segs) == 1 and self.segs[0][1] == "raw" and self.segs[0][0] == name


def _read_dollar(src: str, i: int) -> int:
    """Index just past the `$(...)`, `$((...))` or `${...}` that starts at src[i]."""
    if src[i + 1:i + 2] == "{":
        j = src.find("}", i)
        return len(src) if j < 0 else j + 1
    depth, j = 0, i + 1
    while j < len(src):
        c = src[j]
        if c == "'":
            k = src.find("'", j + 1)
            j = len(src) if k < 0 else k
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise ShellError("unexpected EOF while looking for matching `)'")


def tokenize(src: str) -> list:
    """Tokens: Word, ("op", str), ("redir", fd, op, target-Word|None) and ("heredoc", fd, body, quoted)."""
    toks: list = []
    i, n = 0, len(src)
    segs: list[tuple[str, str]] = []
    buf = ""
    pending_here: list[tuple[str, bool, bool, list]] = []

    def flush_buf(mode: str = "raw") -> None:
        nonlocal buf
        if buf:
            segs.append((buf, mode))
            buf = ""

    def end_word() -> None:
        nonlocal segs
        flush_buf()
        if segs:
            toks.append(Word(segs))
            segs = []

    while i < n:
        ch = src[i]
        if ch == "'":
            j = src.find("'", i + 1)
            if j < 0:
                raise ShellError("unexpected EOF while looking for matching `''")
            flush_buf()
            segs.append((src[i + 1:j], "sq"))
            i = j + 1
            continue
        if ch == '"':
            j, out = i + 1, ""
            while j < n and src[j] != '"':
                if src[j] == "\\" and j + 1 < n and src[j + 1] in '"\\$`':
                    out += "\\" + src[j + 1] if src[j + 1] == "$" else src[j + 1]
                    j += 2
                    continue
                if src[j] == "$" and src[j + 1:j + 2] in ("(", "{"):
                    k = _read_dollar(src, j)
                    out += src[j:k]
                    j = k
                    continue
                out += src[j]
                j += 1
            if j >= n:
                raise ShellError("unexpected EOF while looking for matching `\"'")
            flush_buf()
            segs.append((out, "dq"))
            i = j + 1
            continue
        if ch == "\\" and i + 1 < n:
            if src[i + 1] == "\n":
                i += 2
                continue
            buf += "\\$" if src[i + 1] == "$" else src[i + 1]
            i += 2
            continue
        if ch == "$" and src[i + 1:i + 2] in ("(", "{"):
            k = _read_dollar(src, i)
            buf += src[i:k]
            i = k
            continue
        if ch == "`":
            j = src.find("`", i + 1)
            if j < 0:
                raise ShellError("unexpected EOF while looking for matching ``'")
            buf += "$(" + src[i + 1:j] + ")"
            i = j + 1
            continue
        if ch == "#" and not buf and not segs:
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if ch in " \t":
            end_word()
            i += 1
            continue
        if ch == "\n":
            end_word()
            toks.append(("op", "\n"))
            i += 1
            for delim, strip, quoted, holder in pending_here:
                body, i = _heredoc_body(src, i, delim, strip)
                holder.append(body)
            pending_here = []
            continue
        if ch in "<>&|;()":
            fd = ""
            if ch in "<>" and buf.isdigit() and not segs:
                fd, buf = buf, ""
            end_word()
            two, three = src[i:i + 2], src[i:i + 3]
            if three == "<<<":
                op = "<<<"
            elif two == "<<" and src[i + 2:i + 3] == "-":
                op = "<<-"
            elif two in ("&&", "||", ">>", ">&", "<<", "<&", ";;", "&>"):
                op = two
            else:
                op = ch
            i += len(op)
            if op == "&>":
                toks.append(("redir", "&", ">", None))
                continue
            if op in ("<<", "<<-"):
                while i < n and src[i] in " \t":
                    i += 1
                j = i
                quoted = False
                dl = ""
                while j < n and src[j] not in " \t\n;|&)":
                    if src[j] in "'\"":
                        quoted = True
                    else:
                        dl += src[j]
                    j += 1
                i = j
                holder: list = []
                toks.append(("heredoc", fd or "0", holder, quoted))
                pending_here.append((dl, op == "<<-", quoted, holder))
                continue
            if op in (">&", "<&"):
                m = re.match(r"(\d+|-)", src[i:])
                if m:
                    toks.append(("redir", fd or ("1" if op == ">&" else "0"), op, Word([(m.group(1), "raw")])))
                    i += len(m.group(1))
                else:
                    toks.append(("redir", fd or "1", ">", None))
                continue
            if op in (">", ">>", "<", "<<<"):
                toks.append(("redir", fd or ("0" if op in ("<", "<<<") else "1"), op, None))
                continue
            toks.append(("op", op))
            continue
        buf += ch
        i += 1
    end_word()
    for tok in toks:
        if isinstance(tok, tuple) and tok[0] == "heredoc" and not tok[2]:
            tok[2].append("")
    return toks


def _heredoc_body(src: str, i: int, delim: str, strip: bool) -> tuple[str, int]:
    lines = []
    n = len(src)
    while i < n:
        j = src.find("\n", i)
        line = src[i:] if j < 0 else src[i:j]
        i = n if j < 0 else j + 1
        if (line.lstrip("\t") if strip else line) == delim:
            return "".join(x + "\n" for x in lines), i
        lines.append(line.lstrip("\t") if strip else line)
    return "".join(x + "\n" for x in lines), i


# ── parser ───────────────────────────────────────────────────────────────────────────────

class Parser:
    def __init__(self, toks: list):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def op(self, *names) -> bool:
        p = self.peek()
        return bool(p) and isinstance(p, tuple) and p[0] == "op" and p[1] in names

    def word_is(self, name: str) -> bool:
        p = self.peek()
        return isinstance(p, Word) and p.reserved(name)

    def skip_seps(self, newlines_only: bool = False) -> None:
        while self.op("\n") or (not newlines_only and self.op(";")):
            self.i += 1

    def expect_word(self, name: str) -> None:
        self.skip_seps()
        if not self.word_is(name):
            raise ShellError(f"syntax error: expected `{name}'")
        self.i += 1

    def parse(self):
        node = self.list_()
        if self.peek() is not None:
            p = self.peek()
            raise ShellError(f"syntax error near unexpected token `{p.text if isinstance(p, Word) else p[1] if p[0] == 'op' else p[0]}'")
        return node

    def at_stop(self) -> bool:
        p = self.peek()
        if p is None:
            return True
        if isinstance(p, Word):
            return p.text in STOP and len(p.segs) == 1 and p.segs[0][1] == "raw"
        return p[0] == "op" and p[1] in (")", ";;")

    def list_(self):
        items = []
        self.skip_seps()
        while not self.at_stop():
            items.append(self.and_or())
            if self.op("\n", ";", "&"):
                self.i += 1
            self.skip_seps()
        return ("list", items)

    def and_or(self):
        first = self.pipeline()
        rest = []
        while self.op("&&", "||"):
            o = self.peek()[1]
            self.i += 1
            self.skip_seps(newlines_only=True)
            rest.append((o, self.pipeline()))
        return ("andor", first, rest)

    def pipeline(self):
        neg = False
        while self.word_is("!"):
            neg = not neg
            self.i += 1
        cmds = [self.command()]
        while self.op("|"):
            self.i += 1
            self.skip_seps(newlines_only=True)
            cmds.append(self.command())
        return ("pipe", neg, cmds)

    def redirs_after(self) -> list:
        out = []
        while True:
            p = self.peek()
            if isinstance(p, tuple) and p[0] == "redir":
                self.i += 1
                tgt = p[3]
                if tgt is None:
                    tgt = self.peek()
                    if not isinstance(tgt, Word):
                        raise ShellError("syntax error near unexpected token `newline'")
                    self.i += 1
                out.append(("redir", p[1], p[2], tgt))
            elif isinstance(p, tuple) and p[0] == "heredoc":
                self.i += 1
                out.append(("heredoc", p[1], p[2], p[3]))
            else:
                return out

    def command(self):
        p = self.peek()
        if isinstance(p, Word) and len(p.segs) == 1 and p.segs[0][1] == "raw":
            kw = p.segs[0][0]
            if kw == "if":
                return self.if_()
            if kw in ("for",):
                return self.for_()
            if kw in ("while", "until"):
                return self.while_()
            if kw == "case":
                return self.case_()
            if kw == "{":
                self.i += 1
                body = self.list_()
                self.expect_word("}")
                return ("group", body, self.redirs_after())
            if kw == "function":
                raise ShellError("shell functions are not supported by the lab runner")
        if self.op("("):
            self.i += 1
            body = self.list_()
            if not self.op(")"):
                raise ShellError("syntax error: expected `)'")
            self.i += 1
            return ("group", body, self.redirs_after())
        return self.simple()

    def if_(self):
        self.i += 1
        branches = []
        cond = self.list_()
        self.expect_word("then")
        branches.append((cond, self.list_()))
        els = None
        while True:
            self.skip_seps()
            if self.word_is("elif"):
                self.i += 1
                c = self.list_()
                self.expect_word("then")
                branches.append((c, self.list_()))
            elif self.word_is("else"):
                self.i += 1
                els = self.list_()
            else:
                break
        self.expect_word("fi")
        return ("if", branches, els, self.redirs_after())

    def for_(self):
        self.i += 1
        var = self.peek()
        if not isinstance(var, Word):
            raise ShellError("syntax error: `for' needs a variable name")
        self.i += 1
        words: list = []
        self.skip_seps(newlines_only=True)
        if self.word_is("in"):
            self.i += 1
            while isinstance(self.peek(), Word):
                words.append(self.peek())
                self.i += 1
        else:
            raise ShellError("`for` without `in` (positional parameters) is not supported by the lab runner")
        self.skip_seps()
        self.expect_word("do")
        body = self.list_()
        self.expect_word("done")
        return ("for", var.text, words, body, self.redirs_after())

    def while_(self):
        until = self.peek().text == "until"
        self.i += 1
        cond = self.list_()
        self.expect_word("do")
        body = self.list_()
        self.expect_word("done")
        return ("while", until, cond, body, self.redirs_after())

    def case_(self):
        self.i += 1
        subject = self.peek()
        if not isinstance(subject, Word):
            raise ShellError("syntax error in case")
        self.i += 1
        self.skip_seps(newlines_only=True)
        if not self.word_is("in"):
            raise ShellError("syntax error: expected `in'")
        self.i += 1
        self.skip_seps()
        arms = []
        while not self.word_is("esac"):
            if self.peek() is None:
                raise ShellError("syntax error: unexpected end of file in case")
            if self.op("("):
                self.i += 1
            pats = []
            while isinstance(self.peek(), Word):
                pats.append(self.peek())
                self.i += 1
                if self.op("|"):
                    self.i += 1
                    continue
                break
            if not self.op(")"):
                raise ShellError("syntax error in case pattern")
            self.i += 1
            body = self.list_()
            arms.append((pats, body))
            if self.op(";;"):
                self.i += 1
            self.skip_seps()
        self.i += 1
        return ("case", subject, arms)

    def simple(self):
        assigns, words, redirs = [], [], []
        while True:
            p = self.peek()
            if isinstance(p, Word):
                if not words and re.match(r"^[A-Za-z_]\w*=", p.text) and p.segs[0][1] == "raw" and "=" in p.segs[0][0]:
                    assigns.append(p)
                    self.i += 1
                    continue
                words.append(p)
                self.i += 1
            elif isinstance(p, tuple) and p[0] in ("redir", "heredoc"):
                redirs += self.redirs_after()
            else:
                break
        if assigns and self.op("(") and assigns[-1].text.endswith("="):
            raise ShellError("arrays are not supported by the lab runner")
        if len(words) == 1 and not assigns and self.op("("):
            raise ShellError("shell functions are not supported by the lab runner")
        if not words and not assigns and not redirs:
            p = self.peek()
            raise ShellError(f"syntax error near unexpected token `{p[1] if isinstance(p, tuple) and p[0] == 'op' else 'newline'}'")
        return ("simple", assigns, words, redirs)


# ── expansion ─────────────────────────────────────────────────────────────────────────────

_ARITH_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.FloorDiv: lambda a, b: a // b if b else 0,
              ast.Mod: lambda a, b: a % b if b else 0, ast.Pow: operator.pow, ast.BitAnd: operator.and_, ast.BitOr: operator.or_}


def arith(sh: "Shell", expr: str) -> int:
    expr = re.sub(r"\b([A-Za-z_]\w*)\b", lambda m: str(int(sh.get(m.group(1)) or 0) if re.fullmatch(r"-?\d+", sh.get(m.group(1)) or "0") else 0), expr)
    expr = expr.replace("/", "//")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        raise ShellError(f"arithmetic syntax error in expression (error token is \"{expr.strip()}\")")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _ARITH_OPS:
            return int(_ARITH_OPS[type(node.op)](ev(node.left), ev(node.right)))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -ev(node.operand) if isinstance(node.op, ast.USub) else ev(node.operand)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            l, r = ev(node.left), ev(node.comparators[0])
            o = node.ops[0]
            return int({ast.Lt: l < r, ast.Gt: l > r, ast.LtE: l <= r, ast.GtE: l >= r, ast.Eq: l == r, ast.NotEq: l != r}.get(type(o), False))
        raise ShellError("unsupported arithmetic expression")
    return ev(tree)


def _pat(p: str, greedy: bool, suffix: bool) -> re.Pattern:
    rx = ""
    for ch in p:
        rx += ".*" if ch == "*" else "." if ch == "?" else re.escape(ch)
    return re.compile(rx)


def _strip(val: str, pat: str, *, suffix: bool, longest: bool) -> str:
    rx = _pat(pat, longest, suffix)
    n = len(val)
    rng = range(n + 1) if not suffix else range(n, -1, -1)
    cands = []
    for k in rng:
        piece = val[:k] if not suffix else val[k:]
        if rx.fullmatch(piece):
            cands.append(k)
    if not cands:
        return val
    if not suffix:
        k = max(cands) if longest else min(cands)
        return val[k:]
    k = min(cands) if longest else max(cands)
    return val[:k]


class Shell:
    def __init__(self, ctx, runner, depth: int = 0):
        self.ctx, self.run_command, self.depth = ctx, runner, depth
        self.last_rc = 0
        self.nocheck = 0
        self.steps = 0
        self.loops = 0

    # variables
    def get(self, name: str) -> str | None:
        ctx = self.ctx
        if name == "?":
            return str(self.last_rc)
        if name == "$":
            return "2318"
        if name == "#":
            return str(len(getattr(ctx, "argv", [])))
        if name in ("@", "*"):
            return " ".join(getattr(ctx, "argv", []))
        if name.isdigit():
            idx = int(name)
            argv = getattr(ctx, "argv", [])
            return "bash" if idx == 0 else (argv[idx - 1] if idx - 1 < len(argv) else None)
        if name == "HOME":
            return ctx.env.get("HOME", "/home/runner")
        if name == "PWD":
            return "/home/runner/work/app/app" + ("/" + ctx.cwd if ctx.cwd else "")
        if name == "RANDOM":
            return "4242"
        return ctx.env.get(name)

    def expand_text(self, s: str) -> str:
        """Expand `$...` in a string (no splitting)."""
        out, i, n = "", 0, len(s)
        while i < n:
            ch = s[i]
            if ch == "\\" and s[i + 1:i + 2] == "$":
                out += "$"
                i += 2
                continue
            if ch != "$":
                out += ch
                i += 1
                continue
            nxt = s[i + 1:i + 2]
            if s[i + 1:i + 3] == "((":
                j = _read_dollar(s, i)
                out += str(arith(self, self.expand_text(s[i + 3:j - 2])))
                i = j
            elif nxt == "(":
                j = _read_dollar(s, i)
                out += self.subst(s[i + 2:j - 1])
                i = j
            elif nxt == "{":
                j = _read_dollar(s, i)
                out += self.param(s[i + 2:j - 1])
                i = j
            elif re.match(r"[A-Za-z_]", nxt or " "):
                m = re.match(r"[A-Za-z_]\w*", s[i + 1:])
                out += self.get(m.group(0)) or ""
                i += 1 + len(m.group(0))
            elif nxt and nxt in "?$#@*0123456789":
                out += self.get(nxt) or ""
                i += 2
            else:
                out += "$"
                i += 1
        return out

    def subst(self, cmd: str) -> str:
        if self.depth >= MAX_DEPTH:
            return ""
        sub = Shell(self.ctx, self.run_command, self.depth + 1)
        sub.last_rc = self.last_rc
        try:
            _rc, out = sub.run(cmd, capture=True)
        except Abort:
            out = ""
        return out.rstrip("\n")

    def param(self, inner: str) -> str:
        if inner.startswith("#") and len(inner) > 1 and re.fullmatch(r"#[A-Za-z_]\w*", inner):
            return str(len(self.get(inner[1:]) or ""))
        m = re.match(r"([A-Za-z_]\w*|\d+|[?#@*$])(.*)$", inner, re.S)
        if not m:
            raise ShellError(f"${{{inner}}}: bad substitution")
        name, rest = m.group(1), m.group(2)
        val = self.get(name)
        if not rest:
            return val or ""
        arg = lambda x: self.expand_text(x)  # noqa: E731
        if rest.startswith(":-"):
            return val if val else arg(rest[2:])
        if rest.startswith("-"):
            return val if val is not None else arg(rest[1:])
        if rest.startswith(":="):
            if not val:
                self.ctx.env[name] = arg(rest[2:])
                return self.ctx.env[name]
            return val
        if rest.startswith(":+"):
            return arg(rest[2:]) if val else ""
        if rest.startswith(":?") or rest.startswith("?"):
            if not val:
                self.ctx.emit(f"bash: {name}: {arg(rest.lstrip(':?')) or 'parameter null or not set'}")
                raise Abort(1)
            return val
        if rest.startswith("##"):
            return _strip(val or "", arg(rest[2:]), suffix=False, longest=True)
        if rest.startswith("#"):
            return _strip(val or "", arg(rest[1:]), suffix=False, longest=False)
        if rest.startswith("%%"):
            return _strip(val or "", arg(rest[2:]), suffix=True, longest=True)
        if rest.startswith("%"):
            return _strip(val or "", arg(rest[1:]), suffix=True, longest=False)
        if rest.startswith("^^"):
            return (val or "").upper()
        if rest.startswith(",,"):
            return (val or "").lower()
        if rest.startswith("^"):
            return (val or "")[:1].upper() + (val or "")[1:]
        if rest.startswith("//") or (rest.startswith("/") and not rest.startswith("//")):
            allm = rest.startswith("//")
            old, _, new = rest[2 if allm else 1:].partition("/")
            old, new = arg(old), arg(new)
            return (val or "").replace(old, new) if allm else (val or "").replace(old, new, 1)
        if rest.startswith(":"):
            off, _, ln = rest[1:].partition(":")
            try:
                o = int(arith(self, self.expand_text(off))) if off.strip() else 0
                v = val or ""
                if o < 0:
                    o = max(len(v) + o, 0)
                if ln.strip() == "":
                    return v[o:] if _ else v[o:]
                L = int(arith(self, self.expand_text(ln)))
                return v[o:o + L] if L >= 0 else v[o:len(v) + L]
            except ShellError:
                raise
        raise ShellError(f"${{{inner}}}: bad substitution")

    def expand_word(self, w: Word) -> list[str]:
        """Expand a word to argv items: variables, command substitution, word splitting of unquoted results and globbing."""
        pieces: list[str] = [""]
        quoted_empty = False
        globbable = False
        for text, mode in w.segs:
            if mode == "sq":
                pieces[-1] += text
                quoted_empty = True
                continue
            exp = self.expand_text(text)
            if mode == "dq":
                pieces[-1] += exp
                quoted_empty = True
                continue
            if "$" in text or "`" in text:
                parts = re.split(r"(\s+)", exp)
                for k, part in enumerate(parts):
                    if part.isspace() and part:
                        if pieces[-1] != "" or quoted_empty:
                            pieces.append("")
                            quoted_empty = False
                    else:
                        pieces[-1] += part
            else:
                pieces[-1] += exp
            if any(c in text for c in "*?") and "$" not in text:
                globbable = True
        out = [p for k, p in enumerate(pieces) if p != "" or (k == 0 and quoted_empty and len(pieces) == 1)]
        if globbable and out:
            res: list[str] = []
            for p in out:
                if any(c in p for c in "*?"):
                    hits = self.glob(p)
                    res += hits or [p]
                else:
                    res.append(p)
            return res
        return out

    def glob(self, pattern: str) -> list[str]:
        from . import cicd_cmds as C
        base = self.ctx.cwd
        prefix_dot = pattern.startswith("./")
        full = repo.norm_path(base, pattern)
        names = C.fs_all_paths(self.ctx)
        rx = re.escape(full).replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
        hits = sorted({p for p in names if re.fullmatch(rx, p)} | {d for d in C.fs_all_dirs(self.ctx) if re.fullmatch(rx, d)})
        out = []
        for h in hits:
            rel = h[len(base) + 1:] if base and h.startswith(base + "/") else h
            out.append(("./" + rel) if prefix_dot else rel)
        return out

    # execution ---------------------------------------------------------------------------
    def run(self, text: str, capture: bool = False) -> tuple[int, str]:
        try:
            tree = Parser(tokenize(text)).parse()
        except ShellError as exc:
            self.ctx.emit(f"bash: -c: line 1: {exc}")
            return 2, ""
        out_parts: list[str] = []
        self.capture = capture
        self._out = out_parts
        try:
            self.exec_list(tree)
        except Abort as ab:
            self.last_rc = ab.rc
        except ShellError as exc:
            self.ctx.emit(f"bash: {exc}")
            self.last_rc = 2
        return self.last_rc, "".join(out_parts)

    def tick(self) -> None:
        self.steps += 1
        if self.steps > 4000:
            self.ctx.emit("##[error]the lab runner stopped a script that ran for too many commands")
            raise Abort(124)

    def exec_list(self, node) -> None:
        for item in node[1]:
            self.exec_andor(item)

    def exec_andor(self, node) -> None:
        _, first, rest = node
        guarded = bool(rest)
        if guarded:
            self.nocheck += 1
        try:
            rc = self.exec_pipe(first)
        finally:
            if guarded:
                self.nocheck -= 1
        self.last_rc = rc
        for k, (o, pipe) in enumerate(rest):
            if (o == "&&" and rc != 0) or (o == "||" and rc == 0):
                continue
            last = k == len(rest) - 1
            if not last:
                self.nocheck += 1
            try:
                rc = self.exec_pipe(pipe)
            finally:
                if not last:
                    self.nocheck -= 1
            self.last_rc = rc
        self.maybe_errexit(rc)

    def maybe_errexit(self, rc: int) -> None:
        if rc != 0 and self.ctx.errexit and self.nocheck == 0:
            raise Abort(rc)

    def exec_pipe(self, node) -> int:
        _, neg, cmds = node
        data, rc, rcs = "", 0, []
        if neg:
            self.nocheck += 1
        try:
            for k, cmd in enumerate(cmds):
                last = k == len(cmds) - 1
                rc, out = self.exec_command(cmd, data if k else None, piped_out=not last)
                rcs.append(rc)
                data = out
            if getattr(self.ctx, "pipefail", False) and any(rcs):
                rc = next((r for r in reversed(rcs) if r), 0)
        finally:
            if neg:
                self.nocheck -= 1
        if neg:
            rc = 0 if rc else 1
        self.last_rc = rc
        return rc

    def deliver(self, text: str) -> None:
        """Final stdout of a top-level command: the log, or the capture buffer of a command substitution."""
        if not text:
            return
        if self.capture:
            self._out.append(text)
        else:
            self.ctx.emit(text.rstrip("\n"))

    def exec_command(self, cmd, stdin: str | None, piped_out: bool) -> tuple[int, str]:
        self.tick()
        kind = cmd[0]
        if kind == "simple":
            return self.exec_simple(cmd, stdin, piped_out)
        # compound commands: run in this shell; their stdout goes straight out
        redirs = cmd[-1] if kind in ("if", "for", "while", "group") else []
        saved_capture, saved_out = self.capture, self._out
        buf: list[str] = []
        redirected = bool(redirs) or piped_out
        if redirected:
            self.capture, self._out = True, buf
        try:
            if kind == "if":
                self.exec_if(cmd)
            elif kind == "for":
                self.exec_for(cmd)
            elif kind == "while":
                self.exec_while(cmd)
            elif kind == "case":
                self.exec_case(cmd)
            elif kind == "group":
                self.exec_list(cmd[1])
        finally:
            self.capture, self._out = saved_capture, saved_out
        out = "".join(buf)
        if redirected and not piped_out:
            out = self.route_stdout(out, redirs)
            if out:
                self.deliver(out)
            out = ""
        return self.last_rc, out

    def route_stdout(self, out: str, redirs: list) -> str:
        for r in redirs:
            if r[0] == "redir" and r[1] == "1" and r[2] in (">", ">>"):
                self.write_target(self.expand_word(r[3])[0] if self.expand_word(r[3]) else "", out, r[2])
                return ""
        return out

    def exec_if(self, node) -> None:
        _, branches, els, _r = node
        for cond, body in branches:
            self.nocheck += 1
            try:
                self.exec_list(cond)
            finally:
                self.nocheck -= 1
            if self.last_rc == 0:
                self.last_rc = 0
                self.exec_list(body)
                return
        if els is not None:
            self.exec_list(els)
        else:
            self.last_rc = 0

    def exec_for(self, node) -> None:
        _, var, words, body, _r = node
        items: list[str] = []
        for w in words:
            items += self.expand_word(w)
        self.last_rc = 0
        for it in items[:MAX_LOOP]:
            self.ctx.env[var] = it
            self.exec_list(body)

    def exec_while(self, node) -> None:
        _, until, cond, body, _r = node
        for _ in range(MAX_LOOP):
            self.nocheck += 1
            try:
                self.exec_list(cond)
            finally:
                self.nocheck -= 1
            ok = self.last_rc == 0
            if ok == until:
                break
            self.exec_list(body)
        else:
            self.ctx.emit("##[error]the lab runner stopped a loop after 200 iterations")
            raise Abort(124)
        self.last_rc = 0

    def exec_case(self, node) -> None:
        _, subject, arms = node
        val = " ".join(self.expand_word(subject)) if self.expand_word(subject) else ""
        self.last_rc = 0
        for pats, body in arms:
            for p in pats:
                pt = "".join(self.expand_text(t) if m != "sq" else t for t, m in p.segs)
                if fnmatch.fnmatchcase(val, pt):
                    self.exec_list(body)
                    return

    def write_target(self, target: str, text: str, mode: str) -> None:
        from . import cicd_cmds as C
        C.redirect_write(self.ctx, target, text, mode)

    def exec_simple(self, node, stdin: str | None, piped_out: bool) -> tuple[int, str]:
        _, assigns, wnodes, redirs = node
        ctx = self.ctx
        words: list[str] = []
        for w in wnodes:
            words += self.expand_word(w)
        temp: dict[str, str | None] = {}
        for a in assigns:
            name, _, rest = a.text.partition("=")
            val = "".join(self.expand_text(t) if m != "sq" else t for t, m in a.segs)[len(name) + 1:]
            if words:
                temp[name] = ctx.env.get(name)
            ctx.env[name] = val
        inp = stdin or ""
        out_t, err_t = ("pipe", None), ("log", None)
        for r in redirs:
            if r[0] == "heredoc":
                body = r[2][0] if r[2] else ""
                inp = body if r[3] else self.expand_text(body)
                continue
            _, fd, op, tw = r
            tgt = "".join(self.expand_text(t) if m != "sq" else t for t, m in tw.segs) if tw is not None else ""
            if op == "<<<":
                inp = tgt + "\n"
            elif op == "<":
                from . import cicd_cmds as C
                text = C.fs_read(ctx, tgt)
                if text is None:
                    ctx.emit(f"bash: {tgt}: No such file or directory")
                    self.restore(temp)
                    return 1, ""
                inp = text
            elif op in (">&",):
                if tgt in ("1", "2"):
                    src_fd = fd
                    dest = out_t if tgt == "1" else err_t
                    if src_fd == "2":
                        err_t = dest
                    else:
                        out_t = dest
            elif op in (">", ">>"):
                tvalue = ("null", None) if tgt == "/dev/null" else ("file", (tgt, op))
                if fd == "2":
                    err_t = tvalue
                elif fd == "&":
                    out_t = err_t = tvalue
                else:
                    out_t = tvalue
        if not words:
            return 0, ""
        if ctx.xtrace and self.depth == 0:
            ctx.emit("+ " + " ".join(words))
        before = len(ctx.lines)
        try:
            rc, out = self.run_command(ctx, words, inp, self.depth)
        finally:
            self.restore(temp)
        # stderr routing: lines the command emitted
        new = ctx.lines[before:]
        if new and err_t[0] != "log":
            del ctx.lines[before:]
            if err_t[0] == "pipe":
                out = ("\n".join(new) + "\n" if new else "") + out
            elif err_t[0] == "file":
                self.write_target(err_t[1][0], "\n".join(new) + "\n", err_t[1][1])
        if out_t[0] == "null":
            out = ""
        elif out_t[0] == "file":
            self.write_target(out_t[1][0], out, out_t[1][1])
            out = ""
        elif out_t[0] == "log":
            if out:
                ctx.emit(out.rstrip("\n"))
            out = ""
        if not piped_out and out:
            self.deliver(out)
            out = ""
        return rc, out

    def restore(self, temp: dict) -> None:
        for k, v in temp.items():
            if v is None:
                self.ctx.env.pop(k, None)
            else:
                self.ctx.env[k] = v
