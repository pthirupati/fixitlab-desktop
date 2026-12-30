"""Shell syntax for the simulated terminal: for / while / until / if / case / { } and `while read` pipelines.

Only the control flow lives here.  Every simple command inside a block goes back through ``shell.run``, so it behaves
(and changes lab state) exactly as if it had been typed on its own line.  Nothing is executed on the host.
"""
from __future__ import annotations

import fnmatch
import re
import shlex
import time

from .shell_limits import MAX_OUTPUT_CHARS, ShellLimit, bounded

OPENERS = ("for", "while", "until", "if", "case", "{")
MAX_STEPS = 500          # simple commands one typed block may run before it is interrupted
MAX_OUTPUT = 2000        # lines kept
MAX_DEPTH = 40           # blocks nested inside each other
MAX_SECONDS = 10         # the local engine is shared: one line may not occupy it for longer

_LEAD = re.compile(r"^(do|then|else|elif|if|while|until|\{)(?=\s|$)\s*(.*)$", re.S)
_CLOSE = re.compile(r"^(done|fi|esac|\})(?=$|\s|[<>|&])\s*(.*)$", re.S)
_PIPE_LOOP = re.compile(r"^\s*(while|until|for|if)\b")
_FUNCTION = re.compile(r"^(?:function\s+([A-Za-z_]\w*)\s*(?:\(\s*\))?|([A-Za-z_]\w*)\s*\(\s*\))\s*(.*)$", re.S)
_HEREDOC = re.compile(r"""(?<!<)<<-?\s*(["']?)([A-Za-z_]\w*)\1""")


class _Syntax(Exception):
    pass


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Stop(Exception):
    pass


class _Exit(Exception):
    pass


class _Return(Exception):
    pass


def set_arguments(env: dict, args: list[str]) -> list[str]:
    """Set $1.. $# $@ and return the arguments they held before."""
    previous = [env.pop(str(i)) for i in range(1, int(env.get("#") or 0) + 1) if str(i) in env]
    for name in ("#", "@", "*"):
        env.pop(name, None)
    if args:
        env.update({str(i): a for i, a in enumerate(args, 1)})
        env["#"], env["@"], env["*"] = str(len(args)), " ".join(args), " ".join(args)
    return previous


# ------------------------------------------------------------------ lexing
def split_statements(text: str) -> list[str]:
    """Split on top-level `;`, `;;`, newlines, `&&` and `||` (the last two are kept as statements of their own).

    Quotes, ``$( )``, ``(( ))``, ``[[ ]]``, backticks and here-document bodies are kept whole.
    """
    out: list[str] = []
    buf = ""
    quote = ""
    depth = 0
    test = 0
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and quote != "'" and i + 1 < n:
            if text[i + 1] != "\n":
                buf += text[i:i + 2]
            i += 2
            continue
        if quote:
            buf += ch
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
        elif text.startswith("$(", i) or text.startswith("((", i):
            depth += 2 if text.startswith("((", i) else 1
            buf += text[i:i + 2]
            i += 2
            continue
        elif ch == "(" and depth:
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == "#" and (i == 0 or text[i - 1] in " \t;\n"):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("[[", i) and (i == 0 or text[i - 1] in " \t;\n"):
            test += 1
        elif text.startswith("]]", i) and test:
            test -= 1
        elif text[i:i + 2] in ("&&", "||") and not depth and not test:
            out.append(buf.strip())
            out.append(text[i:i + 2])
            buf = ""
            i += 2
            continue
        elif ch == "\n" and not depth and _HEREDOC.search(buf):
            delimiter = _HEREDOC.search(buf).group(2)
            end = re.compile(rf"^[ \t]*{delimiter}[ \t]*$", re.M).search(text, i + 1)
            stop = end.end() if end else n
            out.append((buf + text[i:stop]).strip())
            buf = ""
            i = stop
            continue
        elif ch in ";\n" and not depth:
            out.append(buf.strip())
            buf = ""
            if text.startswith(";;", i):
                out.append(";;")
                i += 2
                continue
            i += 1
            continue
        buf += ch
        i += 1
    out.append(buf.strip())
    return [s for s in out if s]


def _pipe_positions(s: str) -> list[int]:
    pos, quote, depth, i = [], "", 0, 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "|" and not depth:
            if s[i:i + 2] == "||":
                i += 2
                continue
            pos.append(i)
        i += 1
    return pos


def tokens(text: str) -> list[str]:
    """Statements with the leading keywords peeled off, ready for the parser."""
    out: list[str] = []
    work = split_statements(text)
    in_case = 0
    for stmt in work:
        while stmt:
            if stmt == ";;":
                out.append(";;")
                break
            if in_case:
                m = re.match(r"^\(?\s*([^()'\"$]*(?:\"[^\"]*\"|'[^']*'|[^()'\"$])*?)\)\s*(.*)$", stmt, re.S)
                if m and not stmt.startswith("esac") and (out[-1] == ";;" or out[-1].startswith("case ")):
                    out.append(")" + m.group(1).strip())
                    stmt = m.group(2).strip()
                    continue
            m = re.match(r"^case\s+(.+?)\s+in(?=\s|$)\s*(.*)$", stmt, re.S)
            if m:
                out.append("case " + m.group(1))
                in_case += 1
                stmt = m.group(2).strip()
                continue
            m = _FUNCTION.match(stmt)
            if m:
                out.append("function " + (m.group(1) or m.group(2)))
                stmt = m.group(3).strip()
                continue
            m = _CLOSE.match(stmt)
            if m:
                if m.group(1) == "esac":
                    in_case = max(0, in_case - 1)
                out.append(m.group(1))
                if m.group(2):
                    out.append(">" + m.group(2))          # redirection / pipe after the closing word
                break
            m = _LEAD.match(stmt)
            if m:
                out.append(m.group(1))
                stmt = m.group(2).strip()
                continue
            cut = next((p for p in _pipe_positions(stmt) if _PIPE_LOOP.match(stmt[p + 1:])), None)
            if cut is not None:                            # `cmd | while read x`
                out.append("|" + stmt[:cut].strip())
                stmt = stmt[cut + 1:].strip()
                continue
            out.append(stmt)
            break
    return out


def is_compound(line: str) -> bool:
    text = line.strip()
    if text.startswith("((") and text.endswith("))") or re.match(r"(function\s+\w+|[A-Za-z_]\w*\s*\(\s*\))\s*\{", text):
        return True
    if not re.search(r"(^|[;&|\n])\s*(!\s+)?(\{(?=\s)|(for|while|until|if|case)\b)", text):
        return False
    for stmt in split_statements(text):
        stmt = stmt.removeprefix("! ").lstrip()
        first = stmt.split(None, 1)[0] if stmt else ""
        if first in OPENERS:
            return True
        if any(_PIPE_LOOP.match(stmt[p + 1:]) for p in _pipe_positions(stmt)):
            return True
    return False


# ------------------------------------------------------------------ parsing
def parse(toks: list[str]):
    pos = 0
    depth = 0

    def peek():
        return toks[pos] if pos < len(toks) else None

    def take(expected=None):
        nonlocal pos
        tok = peek()
        if tok is None or (expected and tok != expected):
            raise _Syntax(f"syntax error near unexpected token `{tok or 'newline'}'"
                          if tok else f"syntax error: unexpected end of file (missing `{expected}')")
        pos += 1
        return tok

    def tail():
        if peek() and peek().startswith(">"):
            return take()[1:]
        return ""

    def block(until: tuple) -> list:
        nodes = []
        while peek() is not None and peek() not in until:
            nodes.append(chain())
        if peek() is None and until:
            raise _Syntax(f"syntax error: unexpected end of file (missing `{until[-1]}')")
        return nodes

    def chain():
        """One command, or several joined by && and ||."""
        first = node()
        rest = []
        while peek() in ("&&", "||"):
            op = take()
            rest.append((op, node()))
        return ("andor", first, rest) if rest else first

    def node():
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise _Syntax("syntax error: blocks are nested too deeply")
        try:
            return command()
        finally:
            depth -= 1

    def command():
        tok = take()
        if tok.startswith("|"):
            inner = node()
            return ("piped", tok[1:], inner)
        if tok == "if":
            arms = []
            cond = block(("then",))
            take("then")
            body = block(("elif", "else", "fi"))
            arms.append((cond, body))
            other = []
            while True:
                end = take()
                if end == "elif":
                    cond = block(("then",))
                    take("then")
                    arms.append((cond, block(("elif", "else", "fi"))))
                elif end == "else":
                    other = block(("fi",))
                else:
                    break
            return ("if", arms, other, tail())
        if tok in ("while", "until"):
            cond = block(("do",))
            take("do")
            body = block(("done",))
            take("done")
            return ("while", cond, body, tok == "until", tail())
        if tok == "for" or tok.startswith("for "):
            head = tok[3:].strip()
            if head.startswith("(("):
                parts = head[2:-2].split(";") if head.endswith("))") else []
                if len(parts) != 3:
                    # split_statements keeps (( )) whole, so anything else is malformed
                    raise _Syntax("syntax error: arithmetic for needs ((init; test; step))")
                take("do")
                body = block(("done",))
                take("done")
                return ("cfor", [p.strip() for p in parts], body, tail())
            m = re.match(r"^([A-Za-z_]\w*)(?:\s+in(?:\s+(.*))?)?$", head, re.S)
            if not m:
                raise _Syntax(f"`{head}': not a valid identifier")
            take("do")
            body = block(("done",))
            take("done")
            return ("for", m.group(1), m.group(2) or "", body, tail())
        if tok.startswith("case "):
            arms = []
            while peek() != "esac":
                pats = take()
                if not pats.startswith(")"):
                    raise _Syntax(f"syntax error near unexpected token `{pats}'")
                body = block((";;", "esac"))
                if peek() == ";;":
                    take()
                arms.append((pats[1:], body))
            take("esac")
            return ("case", tok[5:], arms, tail())
        if tok.startswith("function "):
            return ("function", tok[9:], node())
        if tok == "{":
            body = block(("}",))
            take("}")
            return ("group", body, tail())
        if tok in ("then", "do", "done", "fi", "esac", "else", "elif", "}", ";;", "&&", "||") or tok.startswith((">", ")")):
            raise _Syntax(f"syntax error near unexpected token `{tok.lstrip('>)')}'")
        return ("simple", tok)

    result = []
    while peek() is not None:
        result.append(chain())
    return result


# ------------------------------------------------------------------ running
class Interpreter:
    def __init__(self, shell):
        self.shell = shell
        self.state = shell.state
        self.steps = 0
        self.deadline = time.monotonic() + MAX_SECONDS
        self.out: list[str] = []
        self.input: list[str] | None = None        # lines feeding `read`
        self.size = 0
        self.script = False

    def emit(self, text) -> None:
        text = str(text)
        if text:
            self.size += len(text)
            if self.size > MAX_OUTPUT_CHARS:
                raise ShellLimit("bash: output limit reached")
            self.out.extend(text.replace("\r\n", "\n").split("\n"))
            del self.out[MAX_OUTPUT:]

    def tick(self) -> None:
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise _Stop(f"after {MAX_STEPS} commands")
        if time.monotonic() > self.deadline:
            raise _Stop(f"after {MAX_SECONDS} seconds")

    def run_list(self, nodes) -> int:
        for item in nodes:
            self.run_node(item)
        return self.state.last_exit_code or 0

    def condition(self, nodes) -> bool:
        return self.run_list(nodes) == 0

    def run_node(self, item) -> None:
        kind = item[0]
        if kind == "simple":
            return self.simple(item[1])
        if kind == "andor":
            self.run_node(item[1])
            for op, node in item[2]:
                if (op == "&&") == ((self.state.last_exit_code or 0) == 0):
                    self.run_node(node)
            return
        if kind == "function":
            self.shell.__dict__.setdefault("_functions", {})[item[1]] = item[2]
            self.state.last_exit_code = 0
            return
        if kind == "piped":
            data = self.shell.run(item[1])
            previous, self.input = self.input, str(data).splitlines()
            try:
                return self.run_node(item[2])
            finally:
                self.input = previous
        tail = item[-1]
        redirect, source = self.split_tail(tail)
        start = len(self.out)
        previous = self.input
        if source is not None:
            self.input = source
        try:
            status = self.compound(item)
        finally:
            self.input = previous
        if redirect:
            body = "\n".join(self.out[start:])
            del self.out[start:]
            if redirect.startswith("|"):
                self.emit(self.shell.run_with_stdin(redirect[1:].strip(), body + "\n" if body else ""))
                return
            _, spec = self.shell._extract_redirect("x " + redirect)
            if spec:
                self.emit(self.shell._apply_redirect(body, spec))
            else:
                self.emit(body)
        self.state.last_exit_code = status

    def split_tail(self, tail: str):
        """`< file` feeds `read`; `> file`, `>> file` and `| cmd` take the block's output."""
        source = None
        m = re.match(r"^\s*<\s*([^\s<>|]+)\s*(.*)$", tail)
        if m:
            name = self.shell._expand(m.group(1)).strip("\"'")
            content = self.state.read_file(name)
            if content is None:
                raise _Syntax(f"{name}: No such file or directory")
            source, tail = content.splitlines(), m.group(2)
        return tail.strip(), source

    def compound(self, item) -> int:
        kind = item[0]
        status = 0
        if kind == "if":
            for cond, body in item[1]:
                if self.condition(cond):
                    self.state.last_exit_code = 0
                    return self.run_list(body)
            self.state.last_exit_code = 0
            return self.run_list(item[2])
        if kind == "group":
            return self.run_list(item[1])
        if kind == "case":
            word = " ".join(self.words(item[1]))
            self.state.last_exit_code = 0
            for patterns, body in item[2]:
                if any(fnmatch.fnmatchcase(word, p.strip().strip("\"'")) for p in patterns.split("|")):
                    return self.run_list(body)
            return 0
        if kind == "for":
            _, var, words, body, _tail = item
            for value in self.words(words):
                self.tick()
                self.state.env[var] = value
                status, stop = self.iteration(body)
                if stop:
                    break
            return status
        if kind == "cfor":
            (init, test, step), body = item[1], item[2]
            self.arithmetic(init)
            while not test or self.arithmetic(test):
                self.tick()
                status, stop = self.iteration(body)
                if stop:
                    break
                self.arithmetic(step)
            return status
        _, cond, body, until, _tail = item
        while self.condition(cond) != until:
            self.tick()
            status, stop = self.iteration(body)
            if stop:
                break
        return status

    def iteration(self, body) -> tuple[int, bool]:
        try:
            return self.run_list(body), False
        except _Continue:
            return 0, False
        except _Break:
            return 0, True

    def words(self, text: str) -> list[str]:
        expanded = self.shell._expand(text.replace('"$@"', "$@"))
        try:
            return shlex.split(bounded(expanded))
        except ValueError as exc:
            raise _Syntax(str(exc)) from None

    def arithmetic(self, expr: str) -> int:
        from .shell_arith import evaluate
        return evaluate(self.state.env, expr)

    def simple(self, text: str) -> None:
        self.tick()
        state = self.state
        if self.script and (text == "exit" or text.startswith("exit ")):
            code = self.shell._expand(text[4:]).strip()
            state.last_exit_code = int(code) % 256 if code.isdigit() else state.last_exit_code
            raise _Exit
        if text == "return" or text.startswith("return "):
            code = self.shell._expand(text[6:]).strip()
            state.last_exit_code = int(code) % 256 if code.isdigit() else state.last_exit_code
            raise _Return
        if text in ("break", "continue"):
            raise _Break if text == "break" else _Continue
        if text.startswith("! "):
            self.simple(text[2:])
            state.last_exit_code = 0 if state.last_exit_code else 1
            return
        m = re.match(r"^\(\((.*)\)\)$", text, re.S)
        if m:
            state.last_exit_code = 0 if self.arithmetic(m.group(1)) else 1
            return
        words = text.split()
        body = self.shell.__dict__.get("_functions", {}).get(words[0]) if words else None
        if body is not None:
            return self.call(body, self.words(text)[1:])
        if "read" in words[:3] and re.match(r"^(IFS=\S*\s+)?read\b", text):
            return self.read(text)
        if words and words[0] == "sleep" and not re.search(r"[|&;<>]", text):
            state.last_exit_code = 0
            return
        result = self.shell.run(text)
        self.emit(result)

    def call(self, body, args: list[str]) -> None:
        previous = set_arguments(self.state.env, args)
        try:
            self.run_node(body)
        except _Return:
            pass
        finally:
            set_arguments(self.state.env, previous)

    def read(self, text: str) -> None:
        state = self.state
        parts = shlex.split(text)
        ifs = None
        if parts and parts[0].startswith("IFS="):
            ifs = parts.pop(0)[4:]
        names = [p for p in parts[1:] if not p.startswith("-")] or ["REPLY"]
        if not self.input:
            for name in names:
                state.env[name] = ""
            state.last_exit_code = 1
            return
        line = self.input.pop(0)
        if ifs:
            values = re.split("[" + re.escape(ifs) + "]", line, maxsplit=len(names) - 1)
        elif ifs == "":
            values = [line]
        else:
            values = line.split(None, len(names) - 1)
        for i, name in enumerate(names):
            state.env[name] = values[i] if i < len(values) else ""
        state.last_exit_code = 0


def run_compound(shell, line: str, script: bool = False) -> str:
    interp = Interpreter(shell)
    interp.script = script
    if script:
        shell._script_depth = getattr(shell, "_script_depth", 0) + 1
    try:
        tree = parse(tokens(line))
        interp.run_list(tree)
    except _Syntax as exc:
        shell.state.last_exit_code = 2
        interp.emit(f"bash: {exc}")
    except (_Break, _Continue, _Exit, _Return):
        pass
    except _Stop as exc:
        shell.state.last_exit_code = 130
        interp.out.append(f"^C\n(the loop was interrupted {exc})")
    except ShellLimit as exc:
        shell.state.last_exit_code = 1
        interp.out.append(str(exc))
    finally:
        if script:
            shell._script_depth -= 1
    return "\n".join(interp.out)
