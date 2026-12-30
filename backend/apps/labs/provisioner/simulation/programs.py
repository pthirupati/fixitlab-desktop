"""Foreground programs of the lab terminal: things that keep the screen until they finish, `q` or Ctrl-C.

The stream holder (shell.py) builds one after a typed command, feeds it keys and calls ``tick()`` every ``interval``
seconds from a timer, so a keystroke is never queued behind paced output.  Programs only read lab state through the
shell; nothing runs on the host (the Python prompt runs in the same confined runner as `python3 script.py`).
"""
from __future__ import annotations

import codeop
import re
import shlex
import time
from collections import Counter

ALT_ON, ALT_OFF = "\x1b[?1049h", "\x1b[?1049l"
CLEAR = "\x1b[H\x1b[2J"


def _crlf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def _block(text: str) -> str:
    return _crlf(text.rstrip("\n")) + "\r\n" if text else ""


class Program:
    interval: float | None = None   # seconds between tick() calls; None = only keys move it
    keeps_typeahead = True          # keys typed meanwhile are kept for the next prompt, as a real tty does
    done = False

    def start(self) -> str:
        return ""

    def tick(self) -> str:
        return ""

    def key(self, key: str) -> str | None:
        """Output for a key the program uses, or None when it does not take it."""
        return None

    def interrupt(self) -> str:
        self.done = True
        return "^C\r\n"


class Paced(Program):
    """Line-by-line output (ping, traceroute, ...). A ping without -c repeats until Ctrl-C and then sums up."""

    def __init__(self, lines: list[str], delay: float, host: str | None = None, endless: bool = False):
        self.lines, self.interval, self.host = list(lines), delay or None, host
        self.replies = [ln for ln in self.lines if "icmp_seq=" in ln]
        self.endless = bool(endless and self.replies)
        self.sent: list[str] = []
        self.pos = 0

    def start(self) -> str:
        if self.interval is None:
            self.done = True
            return "".join(_block(ln) or "\r\n" for ln in self.lines)
        return self.tick()

    def _next(self) -> str:
        if self.endless and self.pos >= 1:
            template = self.replies[(self.pos - 1) % len(self.replies)]
            line = re.sub(r"icmp_seq=\d+", f"icmp_seq={self.pos}", template)
        else:
            line = self.lines[self.pos]
        self.pos += 1
        if "icmp_seq=" in line:
            self.sent.append(line)
        return line

    def tick(self) -> str:
        line = self._next()
        if not self.endless and self.pos >= len(self.lines):
            self.done = True
        return _crlf(line.rstrip("\n")) + "\r\n"

    def interrupt(self) -> str:
        self.done = True
        if self.host is None:
            return "^C\r\n"
        total = len(self.sent)
        got = [ln for ln in self.sent if "bytes from" in ln]
        times = [float(m.group(1)) for ln in got if (m := re.search(r"time=([\d.]+)", ln))]
        loss = round(100 * (total - len(got)) / total) if total else 0
        out = (f"^C\r\n--- {self.host} ping statistics ---\r\n"
               f"{total} packets transmitted, {len(got)} received, {loss}% packet loss, "
               f"time {int(max(0, total - 1) * (self.interval or 1) * 1000)}ms\r\n")
        if times:
            mean = sum(times) / len(times)
            mdev = (sum((t - mean) ** 2 for t in times) / len(times)) ** 0.5
            out += f"rtt min/avg/max/mdev = {min(times):.3f}/{mean:.3f}/{max(times):.3f}/{mdev:.3f} ms\r\n"
        return out


def _peek(shell, line: str) -> str:
    """Run a read-only command on the program's behalf without moving `$?`."""
    status = shell.state.last_exit_code
    try:
        return str(shell.run(line) or "")
    finally:
        shell.state.last_exit_code = status


class FollowFile(Program):
    """`tail -f FILE [| filter]`: what is appended to the file appears."""
    interval = 0.4

    def __init__(self, shell, command: str, path: str, filters: str = ""):
        self.shell, self.command, self.filters = shell, command, filters
        self.name, self.path = path, shell.state.resolve_path(path)
        self.seen = shell.state.read_file(self.path) or ""
        self.partial = ""

    def _through(self, text: str) -> str:
        if not self.filters or not text:
            return text
        status = self.shell.state.last_exit_code
        try:
            return str(self.shell.run_with_stdin(self.filters, text) or "")
        finally:
            self.shell.state.last_exit_code = status

    def start(self) -> str:
        return _block(self._through(_peek(self.shell, self.command)))

    def tick(self) -> str:
        content = self.shell.state.read_file(self.path)
        if content is None or content == self.seen:
            return ""
        head = ""
        if content.startswith(self.seen):
            new = content[len(self.seen):]
        else:
            head, new, self.partial = f"tail: {self.name}: file truncated\r\n", content, ""
        self.seen = content
        whole, newline, self.partial = (self.partial + new).rpartition("\n")
        return head + _block(self._through(whole + newline))


class FollowCommand(Program):
    """`journalctl -f` / `dmesg -w`: re-read the log and print the entries that were not there before."""
    interval = 0.7

    def __init__(self, shell, command: str, count: int = 10, filters: str = ""):
        self.shell, self.command, self.count, self.filters = shell, command, count, filters
        self.seen: Counter = Counter()

    def _new(self, lines: list[str]) -> list[str]:
        have, fresh = Counter(), []
        for line in lines:
            have[line] += 1
            if have[line] > self.seen[line]:
                fresh.append(line)
        self.seen |= have
        return fresh

    def _show(self, lines: list[str]) -> str:
        text = "\n".join(lines)
        if self.filters and text:
            status = self.shell.state.last_exit_code
            try:
                text = str(self.shell.run_with_stdin(self.filters, text) or "")
            finally:
                self.shell.state.last_exit_code = status
        return _block(text)

    def start(self) -> str:
        lines = self._new(_peek(self.shell, self.command).splitlines())
        return self._show(lines[-self.count:] if self.count else [])

    def tick(self) -> str:
        return self._show(self._new(_peek(self.shell, self.command).splitlines()))


class Screen(Program):
    """A full screen redrawn on a timer: `top` and `watch`."""
    keeps_typeahead = False

    def __init__(self, shell, command: str, interval: float, size, header: str = "", frames: int = 0):
        self.shell, self.command, self.interval, self.size = shell, command, interval, size
        self.header, self.frames, self.drawn = header, frames, 0

    def _frame(self) -> str:
        cols, rows = self.size()
        lines = _peek(self.shell, self.command).split("\n")
        if self.header:
            right = f"{self.shell.state.hostname}: {time.strftime('%a %b %e %H:%M:%S %Y')}"
            lines = [self.header + " " * max(2, cols - len(self.header) - len(right)) + right, "", *lines]
        self.drawn += 1
        if self.frames and self.drawn >= self.frames:
            self.done = True
        return CLEAR + "\r\n".join(ln[:cols] for ln in lines[:max(1, rows - 1)]) + "\r\n"

    def start(self) -> str:
        return self._frame()

    def tick(self) -> str:
        return self._frame()

    def key(self, key: str) -> str | None:
        if key == "q":
            self.done = True
            return ""
        return self._frame() if key == " " else None

    def interrupt(self) -> str:
        self.done = True
        return ""


class Sample(Program):
    """`vmstat 1` / `iostat 2 5`: one report every interval until the count runs out or Ctrl-C."""

    def __init__(self, shell, command: str, interval: float, count: int, rows_only: bool):
        self.shell, self.command, self.interval, self.count, self.rows_only = shell, command, interval, count, rows_only
        self.taken = 0

    def _report(self, first: bool) -> str:
        text = _peek(self.shell, self.command)
        if self.rows_only and not first:
            text = text.rstrip("\n").split("\n")[-1]
        self.taken += 1
        if self.count and self.taken >= self.count:
            self.done = True
        return _block(text)

    def start(self) -> str:
        return self._report(True)

    def tick(self) -> str:
        return self._report(False)


class Pager(Program):
    """`less` (alternate screen, search, q) and `more` (page by page)."""
    keeps_typeahead = False

    def __init__(self, text: str, size, more: bool = False):
        self.size, self.more = size, more
        cols = max(10, size()[0])
        self.lines = []
        for line in text.rstrip("\n").split("\n"):
            line = line.expandtabs()
            self.lines.extend(line[i:i + cols] for i in range(0, len(line) or 1, cols))
        self.top = 0
        self.typed: str | None = None   # the search pattern being typed after `/`
        self.pattern = ""
        self.message = ""

    def _page(self) -> int:
        return max(1, self.size()[1] - 1)

    def _last(self) -> int:
        return max(0, len(self.lines) - self._page())

    def _draw(self) -> str:
        page = self._page()
        shown = self.lines[self.top:self.top + page]
        shown += ["~"] * (page - len(shown))
        if self.typed is not None:
            status = "/" + self.typed
        elif self.message:
            status = f"\x1b[7m{self.message}\x1b[0m"
        else:
            status = "\x1b[7m(END)\x1b[0m" if self.top >= self._last() else ":"
        return CLEAR + "\r\n".join(shown) + "\r\n" + status

    def _more_page(self, start: int, end: int) -> str:
        out = "".join(ln + "\r\n" for ln in self.lines[start:end])
        self.top = end
        if end >= len(self.lines):
            self.done = True
            return out
        return out + f"\x1b[7m--More--({100 * end // len(self.lines)}%)\x1b[0m"

    def start(self) -> str:
        if self.more:
            return self._more_page(0, self._page())
        return ALT_ON + self._draw()

    def _quit(self) -> str:
        self.done = True
        return "\r\x1b[K" if self.more else ALT_OFF

    def interrupt(self) -> str:
        return self._quit()

    def _find(self, start: int, step: int) -> None:
        i = start
        while 0 <= i < len(self.lines):
            if self.pattern in self.lines[i]:
                self.top, self.message = i, ""
                return
            i += step
        self.message = "Pattern not found"

    def key(self, key: str) -> str | None:
        if self.more:
            if key in ("q", "Q"):
                return self._quit()
            step = 1 if key in ("\r", "\n") else self._page() if key == " " else 0
            return "\r\x1b[K" + self._more_page(self.top, self.top + step) if step else ""
        if self.typed is not None:
            if key in ("\r", "\n"):
                self.pattern, self.typed = self.typed or self.pattern, None
                if self.pattern:
                    self._find(self.top + 1, 1)
            elif key in ("\x7f", "\b"):
                self.typed = self.typed[:-1] if self.typed else None
            elif key.isprintable():
                self.typed += key
            return self._draw()
        self.message = ""
        page = self._page()
        if key in ("q", "Q"):
            return self._quit()
        if key == "/":
            self.typed = ""
        elif key in (" ", "f", "\x06", "\x1b[6~"):
            self.top = min(self._last(), self.top + page)
        elif key in ("b", "\x02", "\x1b[5~"):
            self.top = max(0, self.top - page)
        elif key in ("j", "\r", "\n", "e", "\x1b[B", "\x1bOB"):
            self.top = min(self._last(), self.top + 1)
        elif key in ("k", "y", "\x1b[A", "\x1bOA"):
            self.top = max(0, self.top - 1)
        elif key in ("g", "<", "\x1b[H", "\x1b[1~"):
            self.top = 0
        elif key in ("G", ">", "\x1b[F", "\x1b[4~"):
            self.top = self._last()
        elif key == "n" and self.pattern:
            self._find(self.top + 1, 1)
        elif key == "N" and self.pattern:
            self._find(self.top - 1, -1)
        return self._draw()


# --------------------------------------------------------------------------- choosing the program for a typed line
def _words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def _name(words: list[str]) -> str:
    while words and words[0] == "sudo":
        words = words[1:]
    return words[0].rsplit("/", 1)[-1] if words else ""


def _unfollowed(words: list[str]) -> tuple[list[str], int]:
    """The command without its follow flag and line count, and how many lines it shows first."""
    out, count, skip = [], 10, False
    for i, word in enumerate(words):
        if skip:
            skip = False
            continue
        if word in ("--follow", "--follow=name", "--follow=descriptor"):
            continue
        m = re.fullmatch(r"(?:-n|--lines=)(\d+)", word)
        if word in ("-n", "--lines") and i + 1 < len(words) and words[i + 1].isdigit():
            count, skip = int(words[i + 1]), True
            continue
        if m:
            count = int(m.group(1))
            continue
        if re.match(r"-[A-Za-z]*[fF]", word):
            word = re.sub(r"[fF]", "", word, count=1)
            if word == "-":
                continue
        out.append(word)
    return out, count


def program_for(shell, line: str, out, size) -> Program | None:
    """The program that shows the result of `line`, or None when the output is simply printed."""
    from .shell import StreamedCommandResult
    line = line.strip()
    stages = [s.strip() for s in shell._split_pipes(line)] if shell is not None else [line]  # noqa: SLF001
    single = shell is None or (shell._split_operators(line) is None and not re.search(r"&\s*$", line))  # noqa: SLF001
    first, last = _words(stages[0]), _words(stages[-1])
    name = _name(first)

    if shell is not None and single and not re.search(r"(?<![<>])>", re.sub(r"'[^']*'|\"[^\"]*\"", "", line)):
        pager = _name(last)
        if pager in ("less", "more", "man") and shell.state.last_exit_code in (0, None) and str(out or "").strip():
            program = Pager(str(out), size, more=pager == "more")
            if pager == "more" and len(program.lines) < size()[1]:
                return None
            return program

        rest = " | ".join(stages[1:])
        follows = any(re.match(r"-[A-Za-z]*[fF]|--follow", w) for w in first[1:])
        if name == "tail" and follows:
            words, _count = _unfollowed(first)
            count = _unfollowed(first)[1]
            files = [w for w in words[words.index(next(w for w in words if w.endswith("tail"))) + 1:] if not w.startswith("-")]
            if files and shell.state.read_file(files[-1]) is not None:
                command = shlex.join([*words[:-len(files)], "-n", str(count), files[-1]])
                return FollowFile(shell, command, files[-1], rest)
        if (name == "journalctl" and follows) or (name == "dmesg" and any(w in ("-w", "-W", "--follow") for w in first)):
            words, count = _unfollowed([w for w in first if w not in ("-w", "-W")])
            return FollowCommand(shell, shlex.join(words), count, rest)

    if shell is not None and single and len(stages) == 1:
        words = first[1:] if first[:1] == ["sudo"] else first
        failed = shell.state.last_exit_code not in (0, None)
        if name in ("top", "htop") and not any(re.match(r"-[A-Za-z]*b", w) for w in words):
            delay = re.search(r"\s-d\s*([\d.]+)", line)
            frames = re.search(r"\s-n\s*(\d+)", line)
            command = line
            if name == "top":
                # Strict labs refuse a bare `top` but run its batch form, so the screen is drawn from that.
                rest = re.sub(r"\s-[dn]\s*[\d.]+", "", " " + shlex.join(words[1:])).split()
                command = " ".join(["top", "-b", "-n", "1", *rest])
                shell.run(command)
                failed = shell.state.last_exit_code not in (0, None)
            if not failed:
                return Screen(shell, command, max(0.5, float(delay.group(1))) if delay else 3.0, size,
                              frames=int(frames.group(1)) if frames else 0)
        if name == "watch":
            args, every = words[1:], 2.0
            while args and args[0].startswith("-"):
                flag = args.pop(0)
                if flag in ("-n", "--interval") and args:
                    flag = "-n" + args.pop(0)
                if m := re.fullmatch(r"-n([\d.]+)", flag):
                    every = max(0.2, float(m.group(1)))
            if args:
                command = " ".join(args)
                return Screen(shell, command, every, size, header=f"Every {every:.1f}s: {command}")
        if name in ("vmstat", "iostat") and not failed:
            numbers = [w for w in words[1:] if w.isdigit()]
            if numbers and int(numbers[0]) > 0:
                base = shlex.join([w for w in words if not w.isdigit()])
                return Sample(shell, base, int(numbers[0]), int(numbers[1]) if len(numbers) > 1 else 0, name == "vmstat")

    if isinstance(out, StreamedCommandResult):
        host = None
        if name in ("ping", "ping6"):
            header = out.lines[0].split() if out.lines else []
            host = header[1] if len(header) > 1 and header[0] == "PING" else None
        endless = host is not None and not any(re.match(r"-[A-Za-z]*[cw]", w) for w in first[1:])
        return Paced(out.lines, out.delay_s, host, endless)
    return None


# --------------------------------------------------------------------------- the Python prompt
_REPL_DRIVER = """import contextlib, io, traceback
_ns = {{'__name__': '__main__'}}
for _src in {history!r}:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            exec(compile(_src, '<stdin>', 'single'), _ns)
        except BaseException:
            pass
try:
    exec(compile({source!r}, '<stdin>', 'single'), _ns)
except SystemExit:
    raise
except BaseException as _exc:
    traceback.print_exception(type(_exc), _exc, _exc.__traceback__.tb_next)
"""


class PythonRepl:
    """`python3` with no arguments. Each entry runs in the confined runner after silently replaying the earlier ones."""

    banner = ("Python 3.11.6 (main, Oct  2 2023, 00:00:00) [GCC 11.4.1] on linux\n"
              'Type "help", "copyright", "credits" or "license" for more information.')

    def __init__(self, shell):
        self.shell = shell
        self.history: list[str] = []
        self.pending: list[str] = []
        self.done = False

    @property
    def prompt(self) -> str:
        return "... " if self.pending else ">>> "

    def interrupt(self) -> str:
        self.pending = []
        return "\nKeyboardInterrupt"

    def feed(self, line: str) -> str:
        if not self.pending and line.strip() in ("exit()", "quit()"):
            self.done = True
            return ""
        if not self.pending and line.strip() in ("exit", "quit"):
            return f"Use {line.strip()}() or Ctrl-D (i.e. EOF) to exit"
        if not self.pending and not line.strip():
            return ""
        self.pending.append(line)
        source = "\n".join(self.pending)
        try:
            # A compound statement ends with an empty line, as at the real prompt.
            complete = codeop.compile_command(source + ("\n" if not line.strip() else ""), "<stdin>", "single")
        except (SyntaxError, ValueError, OverflowError):
            complete = True
        if complete is None:
            return ""
        self.pending = []
        status = self.shell.state.last_exit_code
        out = self.shell._run_python_source(_REPL_DRIVER.format(history=self.history, source=source + "\n"),  # noqa: SLF001
                                            "<stdin>", [""])
        if self.shell.state.last_exit_code != 124:  # an entry stopped by the time limit must not be replayed
            self.history.append(source + "\n")
        self.shell.state.last_exit_code = status
        return out
