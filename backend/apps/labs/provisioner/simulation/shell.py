"""In-memory simulated terminal streams for boot/GPU/Ansible/bare-metal labs."""

from __future__ import annotations

import os
import queue
import re
import shlex
import logging
import threading
import time

import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Callable

from apps.labs.editor_core import apply_frame, osc

from .terminal_input import TerminalLineEditor

logger = logging.getLogger(__name__)

# What moves or colours but prints nothing, for telling whether the cursor is at the start of a line.
_UNSEEN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\r")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
# A pasted chunk split into keys: whole escape sequences, CR LF as one Enter, otherwise single characters.
_KEYS = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O[@-~]|[^\x1b])?|\r\n|.", re.S)


def _to_crlf(text: str) -> str:
    """Normalize line endings to CRLF for a raw (no line-discipline) terminal.

    Command handlers and editor renders build their output with bare "\\n".
    xterm.js, talking to a raw socket, needs "\\r\\n" or every new line keeps the
    previous line's column (the staircase effect). Collapse any pre-existing
    "\\r\\n" first so we never emit "\\r\\r\\n".
    """
    if not text:
        return text
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


@dataclass
class StreamedCommandResult:
    """Line-by-line paced output for ping/traceroute-style commands.

    ``run()`` / unit tests still stringify this to a single blob; the WebSocket
    stream holder emits each line with ``delay_s`` between them.
    """

    lines: list[str] = field(default_factory=list)
    delay_s: float = 0.35

    def __str__(self) -> str:
        return "\n".join(self.lines)

    def __contains__(self, item: object) -> bool:
        return item in str(self)


_HEREDOC_OP = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _join_continuation(text: str) -> str | None:
    """Return the command ready to run, or None while bash would still be waiting for more input.

    Covers here-documents, unclosed quotes, a trailing backslash, a trailing | or && and an unfinished
    for / while / until / if / case / { } block.
    """
    lines = text.split("\n")
    quote = ""
    cmd = ""
    pending: list[str] = []     # here-document delimiters still open
    bodies: list[tuple[int, int]] = []     # where their text sits in cmd: it is data, not shell code
    for idx, line in enumerate(lines):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            else:
                bodies.append((len(cmd), len(cmd) + 1 + len(line)))
            cmd += "\n" + line
            continue
        if idx:
            if quote:
                cmd += "\n"
            elif (len(cmd) - len(cmd.rstrip("\\"))) % 2:
                cmd = cmd[:-1]
            else:
                cmd += " " if cmd.rstrip().endswith(("|", "&&")) else "\n"
        i = 0
        while i < len(line):
            ch = line[i]
            if quote:
                if ch == "\\" and quote == '"':
                    cmd += line[i:i + 2]
                    i += 2
                    continue
                if ch == quote:
                    quote = ""
            elif ch == "\\":
                cmd += line[i:i + 2]
                i += 2
                continue
            elif ch in "'\"":
                quote = ch
            elif ch == "#" and (i == 0 or line[i - 1] in " \t;"):
                cmd += line[i:]
                break
            elif line.startswith("<<<", i):
                cmd += "<<<"
                i += 3
                continue
            elif ch == "<":
                m = _HEREDOC_OP.match(line, i)
                if m and "((" not in line[:i]:     # not the shift operator in $(( ))
                    pending.append(m.group(2))
                    cmd += m.group(0)
                    i = m.end()
                    continue
            cmd += ch
            i += 1
    if pending or quote:
        return None
    tail = cmd.rstrip()
    code, done = "", 0
    for start, end in bodies:
        code += cmd[done:start]
        done = end
    if (len(cmd) - len(cmd.rstrip("\\"))) % 2 or tail.endswith(("|", "&&")) or _open_block(code + cmd[done:]):
        return None
    return cmd


def _open_block(cmd: str) -> bool:
    """True when bash would still wait for `do`, `done`, `fi`, `esac` or `}`."""
    from . import shell_lang

    try:
        if not shell_lang.is_compound(cmd):
            return False
        shell_lang.parse(shell_lang.tokens(cmd))
    except Exception as exc:  # noqa: BLE001 - anything else is reported when the line runs
        return "unexpected end of file" in str(exc) or str(exc).endswith("token `newline'")
    return False


def _history_line(command: str) -> str:
    """A block typed over several lines, as one history entry, the way bash keeps it."""
    if "<<" in command:
        return command
    out = ""
    for part in (p.strip() for p in command.split("\n")):
        if not part:
            continue
        if out:
            bare = out.endswith((";", "|", "&&", "{", "(")) or re.search(r"(^|[;\s])(do|then|else|in)$", out)
            out += " " if bare else "; "
        out += part
    return out


_FOLLOW_LOGS = re.compile(r"^\s*(?:sudo\s+)?kubectl\s(?=.*\blogs\b)(?=.*\s(?:-f|--follow(?:=true)?)(?:\s|$))")


class SimulationStreamHolder:
    """Mimics ExecStreamHolder for WebSocket terminal consumer."""

    def __init__(
        self,
        handler: Callable[[str], str],
        *,
        prompt: str = "root@lab:~# ",
        dynamic_prompt: Callable[[], str] | None = None,
        get_editor_state: Callable[[], object | None] | None = None,
        clear_editor: Callable[[], None] | None = None,
        banner: str = "Lab Server — RHEL 9",
        shell: object | None = None,
        secret_line: Callable[[], bool] | None = None,
        completer: object | None = None,
    ):
        self._handler = handler
        self._prompt = prompt
        self._dynamic_prompt = dynamic_prompt
        self._get_editor = get_editor_state
        self._clear_editor = clear_editor
        self._editor = TerminalLineEditor()
        self._secret_line = secret_line  # True while the next line is a password (boot login)
        self._ask: dict | None = None    # hidden prompts in progress (su, passwd)
        self._secret_buf = ""
        self._shell = shell            # RHELShell: tab completion, history expansion and job control (optional)
        # Tab completion and history for a prompt that is not a RHELShell (the GPU node): `state` and `complete_line`.
        self._lines = shell if shell is not None else completer
        # Set by the terminal consumer: a message refuses the line. `submitted` holds the lines as the shell read them.
        self.command_guard: Callable[[str], str | None] | None = None
        self.submitted: deque[str] = deque(maxlen=500)
        self._detached = False
        self._typed = False
        self._fg = None                # shell_term.FgWait while a foreground command holds the terminal
        self._fg_timer = None
        self._prog = None              # programs.Program that has the screen (top, tail -f, ping, less ...)
        self._prog_timer = None
        self._typeahead = ""           # keys typed while a command ran; the next prompt receives them
        self._repl = None              # programs.PythonRepl while `python3` has the prompt
        self._shell_history = None     # the line history of the shell prompt, kept aside meanwhile
        self._cols = 0                       # terminal width, once the client has said; 0 = unknown
        self._rows = 24
        self._shown = 0                      # where in the input line the terminal cursor sits
        self._tab = None               # tabs.TabSession for a second terminal on the same host
        self._banner = banner
        self._continuation: list[str] = []   # lines typed so far of an unfinished command (PS2 "> ")
        self._out_q: queue.Queue[bytes] = queue.Queue()
        self._closed = False
        self._at_line_start = True
        self._timeout = 60.0
        self._lock = threading.RLock()
        self.exec_id = f"sim-exec-{uuid.uuid4().hex[:12]}"
        self._load_rc()
        # Learner-facing banner — never expose the word "Simulation".
        self._emit(f"\r\n\x1b[1;36m[{banner}]\x1b[0m\r\n")
        self._emit_prompt()

    def open_tab(self) -> None:
        """Make this stream its own login session: same host, its own directory, user and variables."""
        if self._shell is None:
            return
        from .tabs import TabSession
        self._tab = TabSession(self._shell)
        while not self._out_q.empty():  # the greeting was written for the first session
            self._out_q.get_nowait()
        self._at_line_start = True
        with self._turn():
            self._load_rc()
            self._emit(f"\r\n\x1b[1;36m[{self._banner}]\x1b[0m\r\n")
            self._emit_prompt()

    @contextmanager
    def _turn(self):
        """Hold this stream (and, with other tabs open, the shell) while it reads or writes session state."""
        with self._lock:
            if self._shell is None:
                yield
                return
            from .tabs import shell_lock
            with shell_lock(self._shell):
                if self._tab is None:
                    yield
                else:
                    with self._tab:
                        yield

    def _load_rc(self) -> None:
        """A new session reads ~/.bashrc (variables, aliases, PS1)."""
        load = getattr(self._shell, "load_rc", None)
        if load is None:
            return
        try:
            load()
        except Exception:  # noqa: BLE001 - a broken startup file must not stop the terminal opening
            logger.warning("could not read .bashrc", exc_info=True)

    def _posix_prompt(self) -> bool:
        """True at a Linux shell prompt, including one the learner changed with PS1."""
        if self.prompt.rstrip().endswith(("$", "#")):
            return True
        state = getattr(self._shell, "state", None)
        return bool(state is not None and self._repl is None and getattr(state, "env", {}).get("PS1")
                    and getattr(self._shell, "_prompt_override", None) is None and not self._db_repl())

    # ---- a dropped connection: the session waits to be picked up again
    def detach(self) -> None:
        """The browser went away. Keep everything; wake the old reader, which holds the old queue."""
        with self._turn():
            if self._closed:
                return
            self._secret_buf = ""
            self._save_history()
            old, self._out_q = self._out_q, queue.Queue()
            self._detached = True
            old.put_nowait(b"")

    def attach(self) -> None:
        """The browser is back: show where the session stands."""
        with self._turn():
            self._detached = False
            session = self._editor_session()
            if session is not None:
                self._announce_editor(session)
            elif self._prog is None and self._fg is None and self._ask is None:
                buffer = self._editor.buffer
                self._emit(("" if self._at_line_start else "\r\n") + self._ps() + buffer)
                trailing = len(buffer) - self._editor.cursor
                if trailing > 0:
                    self._emit(f"\x1b[{trailing}D")
                self._shown = self._editor.cursor
            elif self._ask is not None:
                self._emit("\r\n" + self._ask["prompts"][len(self._ask["answers"])])

    def _save_history(self) -> None:
        if not self._typed or self._shell is None:
            return
        try:
            from . import shell_term
            shell_term.save_history(self._shell)
        except Exception:  # noqa: BLE001 - a full or read-only filesystem must not break closing
            logger.warning("could not write .bash_history", exc_info=True)

    @property
    def prompt(self) -> str:
        if self._repl is not None:
            return self._repl.prompt
        if self._dynamic_prompt:
            return self._dynamic_prompt()
        return self._prompt

    def set_prompt(self, prompt: str) -> None:
        self._prompt = prompt

    def _emit(self, text: str) -> None:
        if not self._closed:
            if self._detached and self._out_q.qsize() > 500:     # `tail -f` with nobody watching
                self._out_q.get_nowait()
            self._out_q.put(text.encode("utf-8", errors="replace"))
            clear = text.rfind("\x1b[2J\x1b[H")
            plain = _UNSEEN.sub("", text if clear < 0 else text[clear:])
            if plain:
                self._at_line_start = plain.endswith("\n")
            elif clear >= 0:
                self._at_line_start = True

    def _emit_prompt(self) -> None:
        if self._shell is not None:
            try:
                from . import shell_term
                notes = shell_term.pop_notices(self._shell)
                if notes:
                    self._emit(("" if self._at_line_start else "\r\n") + _to_crlf(notes))
            except Exception:  # noqa: BLE001 - job notices must never break the prompt
                pass
        # A new line only when the cursor is not already at the start of one, so no blank line precedes the prompt.
        self._emit(("" if self._at_line_start else "\r\n") + self.prompt)
        self._shown = 0

    # ---- foreground commands that hold the terminal (sleep, tail -f, watch ...)
    def _begin_fg(self, fg) -> None:
        self._fg = fg
        if fg.duration is not None:
            t = threading.Timer(max(0.05, fg.duration), self._fg_finished, args=(fg,))
            t.daemon = True
            self._fg_timer = t
            t.start()

    def _fg_finished(self, fg) -> None:
        with self._turn():
            if self._fg is not fg or self._closed:
                return
            self._fg = None
            self._fg_timer = None
            try:
                from . import shell_term
                if fg.job_id and self._shell is not None:
                    j = next((x for x in shell_term.jobs(self._shell) if x["id"] == fg.job_id), None)
                    if j is not None:
                        shell_term._kill_proc(self._shell, j["pid"])  # noqa: SLF001
                        self._shell.state.__dict__["jobs"] = [x for x in shell_term.jobs(self._shell) if x is not j]
            except Exception:  # noqa: BLE001
                pass
            self._emit_prompt()
            self._replay_typeahead()

    def _replay_typeahead(self) -> None:
        keys, self._typeahead = self._typeahead, ""
        if keys:
            self.send(keys.encode("utf-8"))

    def _fg_key(self, chunk: str) -> None:
        from . import shell_term
        fg = self._fg
        for ch in chunk:
            if ch == "\x03":
                if self._fg_timer:
                    self._fg_timer.cancel()
                self._fg = None
                shell_term.interrupt_foreground(self._shell, fg)
                self._typeahead = ""
                self._shell.state.last_exit_code = 130
                self._emit("^C\r\n")
                self._emit_prompt()
                return
            if ch == "\x1a":
                if self._fg_timer:
                    self._fg_timer.cancel()
                self._fg = None
                line = shell_term.stop_foreground(self._shell, fg)
                self._emit("^Z\r\n" + line + "\r\n")
                self._emit_prompt()
                return
            self._typeahead += ch

    # ---- foreground programs (programs.py): output comes from a timer, so keys are handled as they arrive
    def _begin_program(self, program) -> None:
        self._prog = program
        self._emit(program.start())
        self._advance_program()

    def _advance_program(self) -> None:
        """After any step: finish the program, or make sure its next tick is booked."""
        program = self._prog
        if program is None or self._closed:
            return
        if program.done:
            self._end_program()
        elif program.interval and self._prog_timer is None:
            self._prog_timer = threading.Timer(program.interval, self._tick_program, args=(program,))
            self._prog_timer.daemon = True
            self._prog_timer.start()

    def _tick_program(self, program) -> None:
        with self._turn():
            if self._prog is not program or self._closed:
                return
            self._prog_timer = None
            try:
                self._emit(program.tick())
            except Exception:  # noqa: BLE001 - a broken program gives the prompt back instead of holding the terminal
                logger.warning("foreground program failed", exc_info=True)
                program.done = True
            self._advance_program()

    def _end_program(self) -> None:
        if self._prog_timer is not None:
            self._prog_timer.cancel()
        self._prog = self._prog_timer = None
        self._emit_prompt()
        self._replay_typeahead()

    def _program_keys(self, chunk: str) -> None:
        keys = re.findall(r"\x1b\[[0-9;]*[A-Za-z~]|\x1bO[A-Za-z]|.", chunk, re.S)
        for i, key in enumerate(keys):
            program = self._prog
            if program is None:
                self.send("".join(keys[i:]).encode("utf-8"))
                return
            if key == "\x03":
                self._typeahead = ""
                if self._shell is not None and program.keeps_typeahead:
                    self._shell.state.last_exit_code = 130
                self._emit(program.interrupt())
            elif key == "\x1a" and program.keeps_typeahead and self._shell is not None:
                from . import shell_term
                program.done = True
                stopped = shell_term.FgWait(self._running_line, None)
                self._emit("^Z\r\n" + shell_term.stop_foreground(self._shell, stopped) + "\r\n")
            else:
                used = program.key(key)
                if used is None:
                    if program.keeps_typeahead:
                        self._typeahead += key
                    continue
                self._emit(used)
            self._advance_program()

    def _after_command(self, line: str, out) -> bool:
        """Start whatever keeps the terminal after this line; False when the prompt comes straight back."""
        from . import programs
        try:
            program = self._log_follower(line) or programs.program_for(self._shell, line, out, lambda: (self._cols or 80, self._rows))
        except Exception:  # noqa: BLE001 - fall back to printing the output
            logger.warning("could not start a foreground program", exc_info=True)
            program = None
        if program is not None:
            self._running_line = line.strip()
            self._begin_program(program)
            return True
        if self._secret_line and self._secret_line():
            self._emit(_to_crlf(str(out)).rstrip("\r\n") + " ")  # the password is typed after the prompt
            return True
        if out:
            # Command handlers build output with bare "\n" line endings. A raw terminal (no line discipline) needs
            # CRLF, otherwise each line starts where the previous one ended (the "staircase" effect).
            body = _to_crlf(self._colored(line, str(out)))
            self._emit(body if body.endswith("\r\n") else body + "\r\n")
        if self._shell is None:
            return False
        try:
            from . import shell_term
            fg = shell_term.take_pending_fg(self._shell) or shell_term.foreground_spec(self._shell, line)
        except Exception:  # noqa: BLE001
            return False
        if fg is None:
            return False
        self._begin_fg(fg)
        return True

    def _colored(self, line: str, out: str) -> str:
        if self._shell is None:
            return out
        try:
            from . import lw_misc
            return lw_misc.colorize(self._shell, line, out)
        except Exception:  # noqa: BLE001 - colour is decoration
            logger.warning("could not colour output", exc_info=True)
            return out

    def _log_follower(self, line: str):
        """`kubectl logs -f` holds the terminal and prints new lines until Ctrl-C."""
        if self._shell is None or not _FOLLOW_LOGS.match(line) or self._shell.state.last_exit_code not in (0, None):
            return None
        if self._shell._split_operators(line) is not None or ">" in line:  # noqa: SLF001
            return None
        first, *rest = self._shell._split_pipes(line)  # noqa: SLF001
        command = re.sub(r"\s(?:-f|--follow(?:=true)?)(?=\s|$)", "", first).strip()
        from .programs import FollowCommand
        return FollowCommand(self._shell, command, 10 ** 6, " | ".join(s.strip() for s in rest))

    # ---- hidden input: nothing typed here is echoed, kept in history or recorded
    def _hidden(self) -> bool:
        return self._ask is not None or bool(self._secret_line and self._secret_line())

    @property
    def hidden_input(self) -> bool:
        """True while what is typed is a password: the consumer must not store or record it."""
        return self._hidden()

    def _hidden_keys(self, chunk: str) -> None:
        keys = re.findall(r"\x1b\[[0-9;]*[A-Za-z~]|\x1bO[A-Za-z]|\r\n|.", chunk, re.S)
        for i, key in enumerate(keys):
            if not self._hidden():
                self._send("".join(keys[i:]).encode("utf-8"))
                return
            if key in ("\r", "\n", "\r\n"):
                secret, self._secret_buf = self._secret_buf, ""
                self._emit("\r\n")
                self._hidden_line(secret)
            elif key == "\x03":
                self._secret_buf, self._ask = "", None
                self._editor.reset()
                if self._shell is not None:
                    self._shell.state.last_exit_code = 130
                self._emit("^C\r\n")
                self._emit_prompt()
            elif key in ("\x7f", "\b"):
                self._secret_buf = self._secret_buf[:-1]
            elif key == "\x15":
                self._secret_buf = ""
            elif len(key) == 1 and key.isprintable():
                self._secret_buf += key

    def _hidden_line(self, secret: str) -> None:
        ask = self._ask
        if ask is None:  # the boot console's password prompt
            out = self._handler(secret) or ""
            if not self._after_command("", out):
                self._emit_prompt()
            return
        ask["answers"].append(secret)
        if len(ask["answers"]) < len(ask["prompts"]):
            self._emit(ask["prompts"][len(ask["answers"])])
            return
        self._ask = None
        ask["done"](ask["answers"])

    def _ask_hidden(self, prompts: list[str], done) -> None:
        self._ask = {"prompts": prompts, "answers": [], "done": done}
        self._emit(prompts[0])

    def _asks_password(self, line: str) -> bool:
        """`passwd` and `su` prompt for passwords as on a real host. True when this line is now waiting for them."""
        if self._shell is None or self._db_repl() or not self._posix_prompt():
            return False
        if any(ch in line for ch in "|;&<>"):
            return False
        words = line.split()
        sudo = words[:1] == ["sudo"]
        words = words[1:] if sudo else words
        state = self._shell.state
        root = sudo or state.current_user == "root"
        if words[:1] == ["passwd"] and len(words) <= 2 and not any(w.startswith("-") for w in words):
            user = words[1] if len(words) == 2 else ("root" if sudo else state.current_user)
            if user not in state.users or (not root and user != state.current_user):
                return False  # the command itself reports why
            prompts = ["New password: ", "Retype new password: "]
            if not root:
                prompts.insert(0, "Current password: ")

            def change(answers):
                if answers[-1] != answers[-2] or not answers[-1]:
                    state.last_exit_code = 1
                    self._emit("Sorry, passwords do not match.\r\npasswd: Authentication token manipulation error\r\n")
                else:
                    # The password travels as standard input, never as part of a command line.
                    out = str(self._shell.run_with_stdin(f"passwd --stdin {shlex.quote(user)}", answers[-1]) or "")
                    out = "\n".join(ln for ln in out.split("\n")
                                    if not ln.startswith(("New password:", "Retype new password:", "Changing password")))
                    if out:
                        self._emit(_to_crlf(out) + "\r\n")
                self._emit_prompt()

            self._emit(f"Changing password for user {user}.\r\n")
            self._ask_hidden(prompts, change)
            return True
        names = [w for w in words[1:] if not w.startswith("-")]
        if (words[:1] == ["su"] and not root and "-c" not in words and len(names) <= 1
                and (names[0] if names else "root") in state.users):
            def switch(_answers):
                if not self._after_command(line, self._handler(line) or ""):
                    self._emit_prompt()

            self._ask_hidden(["Password: "], switch)
            return True
        return False

    # ---- the Python prompt
    def _wants_repl(self, line: str) -> bool:
        words = line.split()
        while words[:1] == ["sudo"]:
            words = words[1:]
        return (self._shell is not None and not self._db_repl() and self._posix_prompt()
                and len(words) == 1 and words[0].rsplit("/", 1)[-1] in ("python", "python3"))

    def _enter_repl(self) -> None:
        from .programs import PythonRepl
        self._repl = PythonRepl(self._shell)
        self._shell_history, self._editor.history = self._editor.history, []
        self._emit(_to_crlf(self._repl.banner) + "\r\n")
        self._emit_prompt()

    def _leave_repl(self) -> None:
        self._repl = None
        self._editor.history = self._shell_history
        self._editor.reset()

    def _repl_line(self, line: str) -> None:
        out = self._repl.feed(line)
        if out:
            self._emit(_to_crlf(out.rstrip("\n")) + "\r\n")
        if self._repl.done:
            self._leave_repl()
        self._emit_prompt()

    def _ps(self) -> str:
        return "> " if self._continuation else self.prompt

    def _prompt_width(self) -> int:
        return len(_ANSI.sub("", self._ps()).rsplit("\n", 1)[-1])

    def _redraw_line(self, buffer: str) -> None:
        """Repaint the prompt and the input line and put the cursor where the line editor's cursor is."""
        cursor = getattr(self._editor, "cursor", len(buffer))
        width, lead = self._cols, self._prompt_width()
        rows_up = (lead + self._shown) // width if width else 0
        if not width or (rows_up == 0 and lead + len(buffer) < width):
            self._emit("\r")
            self._emit(self._ps() + buffer)
            self._emit("\x1b[K")
            trailing = len(buffer) - cursor
            if trailing > 0:
                self._emit(f"\x1b[{trailing}D")
        else:
            # A wrapped line: go back up to the prompt's row, repaint everything, then walk to the cursor.
            if rows_up:
                self._emit(f"\x1b[{rows_up}A")
            self._emit("\r" + self._ps() + buffer)
            end = lead + len(buffer)
            if end % width == 0:
                self._emit("\r\n")
            self._emit("\x1b[J")
            at = lead + cursor
            up = end // width - at // width
            self._emit((f"\x1b[{up}A" if up else "") + "\r" + (f"\x1b[{at % width}C" if at % width else ""))
        self._shown = cursor

    def _move_to(self, cursor: int) -> None:
        """Move the terminal cursor along the input line, across wrapped rows."""
        if cursor == self._shown:
            return
        width, lead = self._cols, self._prompt_width()
        old, new = lead + self._shown, lead + cursor
        if not width or old // width == new // width:
            step = cursor - self._shown
            count = abs(step) if abs(step) > 1 else ""
            self._emit(f"\x1b[{count}{'C' if step > 0 else 'D'}")
        else:
            rows = new // width - old // width
            self._emit(f"\x1b[{abs(rows)}{'B' if rows > 0 else 'A'}\r" + (f"\x1b[{new % width}C" if new % width else ""))
        self._shown = cursor

    def _echo(self, text: str) -> None:
        self._emit(text)
        self._shown = self._editor.cursor
        if self._cols and (self._prompt_width() + self._shown) % self._cols == 0:
            self._emit("\r\n")   # the terminal waits at the right margin; step to the next row as bash does

    # ---- vi, nano and friends ------------------------------------------------
    def _editor_session(self):
        return self._get_editor() if self._get_editor else None

    def _announce_editor(self, session) -> None:
        self._emit(osc("open", session.describe()))

    def editor_action(self, frame: dict) -> None:
        """A write or a quit sent by the editor the page has open."""
        with self._turn():       # a second tab saves and leaves in its own session
            session = self._editor_session()
            holder = SimpleNamespace(editor=session)
            result = apply_frame(holder, frame)
            if holder.editor is None and self._clear_editor:
                self._clear_editor()
            self._emit(osc("result", {"request": frame.get("request"), **result}))
            if "done" in result:
                if result["done"]:
                    self._emit(_to_crlf(str(result["done"]).rstrip("\n")))
                self._emit_prompt()

    def send(self, data: bytes) -> None:
        with self._turn():
            self._send(data)

    def _send(self, data: bytes) -> None:
        if self._closed:
            return
        try:
            chunk = data.decode("utf-8", errors="replace")
        except Exception:
            return

        session = self._editor_session()
        if session is not None:
            # Keys only reach the shell while its editor is open if the page lost the editor (a reconnect): show it again.
            self._announce_editor(session)
            return

        if self._prog is not None:
            self._program_keys(chunk)
            return

        if self._fg is not None and self._shell is not None:
            self._fg_key(chunk)
            return

        # One key (or escape sequence) at a time, so each line of a pasted block runs before the next one is read.
        # A line may start a program, a wait or a password prompt, which then takes the rest of the block.
        tokens = _KEYS.findall(chunk)
        for index, token in enumerate(tokens):
            if self._prog is not None:
                self._program_keys("".join(tokens[index:]))
                return
            if self._fg is not None and self._shell is not None:
                self._fg_key("".join(tokens[index:]))
                return
            if self._hidden():
                self._hidden_keys("".join(tokens[index:]))
                return
            if not self._feed("\r" if token == "\r\n" else token):
                return

    def _feed(self, token: str) -> bool:
        """Handle one key; False once an editor has taken over the terminal."""
        if self._lines is not None and self._repl is None:
            from . import shell_term
            # Up arrow and Ctrl-R read the same list `history` shows, so it survives reconnects and `history -c`.
            self._editor.history[:] = shell_term.hist(self._lines)[-500:]
        for action, payload in self._editor.process(token):
            if self._repl is not None and action in ("tab", "eof", "interrupt", "suspend", "submit"):
                if action == "tab":
                    for event, text in self._editor.process("    "):
                        self._redraw_line(text) if event == "redraw_line" else self._emit(text)
                elif action == "submit":
                    self._emit("\r\n")
                    code = self._editor.submit()
                    if code.strip():
                        self.submitted.append(code.strip())
                    self._repl_line(code)
                elif action == "interrupt":
                    self._editor.reset()
                    self._emit(_to_crlf(self._repl.interrupt()) + "\r\n")
                    self._emit_prompt()
                elif action == "eof":
                    self._emit("\r\n")
                    self._leave_repl()
                    self._emit_prompt()
                continue
            if action == "tab" and self._continuation:
                self._editor.buffer += "\t"       # a tab inside a here-document is text, not completion
                self._editor.cursor = len(self._editor.buffer)
                self._emit("\t")
            elif action == "tab" and not self._db_repl():
                self._on_tab(payload)
            elif action == "tab":
                self._emit("\x07")
            elif action == "search":
                self._emit("\r" + payload + "\x1b[K")
            elif action == "suspend":
                self._emit("^Z\r\n")
                self._emit_prompt()
                self._emit(self._editor.buffer)
            elif action == "eof":
                self._on_eof()
            elif action == "emit":
                self._echo(payload)
            elif action in ("cursor_left", "cursor_right"):
                self._move_to(self._editor.cursor)
            elif action == "redraw_line":
                self._redraw_line(payload)
            elif action == "clear_screen":
                self._emit("\x1b[2J\x1b[H")
                self._redraw_line(self._editor.buffer)
            elif action == "interrupt":
                self._continuation = []
                self._editor.reset()
                if self._db_repl():
                    self._db_repl()["buf"] = ""
                elif self._shell is not None:
                    self._shell.state.last_exit_code = 130
                self._emit("^C\r\n")
                self._emit_prompt()
            elif action == "submit":
                self._move_to(len(self._editor.buffer))   # output must start below a wrapped line, not inside it
                line = self._editor.submit()
                self._emit("\r\n")
                if self._takes_continuation():
                    command = _join_continuation("\n".join([*self._continuation, line]))
                    if command is None:
                        self._continuation.append(line)
                        self._emit("> ")
                        self._shown = 0
                        continue
                    continued, self._continuation = bool(self._continuation), []
                    if continued:
                        line = command
                        if "\n" in line and self._lines is not None:
                            from . import shell_term
                            shell_term.record_history(self._lines, _history_line(line))
                if line.strip() and self._lines is not None and "\n" not in line and not self._db_repl():
                    try:
                        from . import shell_term
                        new_line, changed, err = shell_term.expand_history(self._lines, line)
                        if err:
                            self._emit(err + "\r\n")
                            self._emit_prompt()
                            continue
                        if changed:
                            self._emit(new_line + "\r\n")
                            if self._editor.history:
                                self._editor.history[-1] = new_line
                            line = new_line
                        shell_term.record_history(self._lines, line)
                    except Exception:  # noqa: BLE001
                        pass
                if line.strip():
                    refused = self.command_guard(line.strip()) if self.command_guard else None
                    if refused:
                        self._emit(refused)
                        self._emit_prompt()
                        continue
                    self.submitted.append(line.strip())
                    self._typed = True
                if self._asks_password(line):
                    continue
                if self._wants_repl(line):
                    self._enter_repl()
                    continue
                # At the GRUB menu and login prompts an empty Enter is input ("Press Enter to boot"), not a blank line.
                if line.strip() or self.prompt.startswith("grub") or self.prompt.endswith("login: "):
                    try:
                        out = self._handler(line) or ""
                    except Exception as exc:
                        out = f"\x1b[1;31mLab shell error: {exc}\x1b[0m"
                    if out == "__REBOOT__":
                        self._editor.reset()
                        self._emit_prompt()
                        continue
                    session = self._editor_session()
                    if session is not None:
                        said = str(out).replace("__EDITOR__", "").strip("\n")
                        if said:
                            self._emit(_to_crlf(said) + "\r\n")
                        self._editor.reset()
                        self._announce_editor(session)
                        return False
                    if self._after_command(line, out):
                        continue
                    text_for_prompt = str(out) if out else ""
                    if text_for_prompt and "login:" in text_for_prompt.lower():
                        self.set_prompt("")
                    elif text_for_prompt and "grub rescue" in text_for_prompt.lower():
                        self.set_prompt("grub rescue> ")
                    elif text_for_prompt and "grub>" in text_for_prompt.lower() and "GNU GRUB" in text_for_prompt:
                        self.set_prompt("grub> ")
                self._emit_prompt()
        return True

    def _db_repl(self) -> dict | None:
        """The mysql / psql / sqlite3 client session open in this shell, if any."""
        state = getattr(self._shell, "state", None)
        return state.__dict__.get("lx", {}).get("db", {}).get("repl") if state is not None else None

    def _on_eof(self) -> None:
        """Ctrl-D on an empty line: leave the database client, the `su` session or the ssh session."""
        state = getattr(self._shell, "state", None)
        nested = state is not None and (state.__dict__.get("su_stack") or state.__dict__.get("_peer_of"))
        if self._db_repl() or nested:
            out = self._handler("exit")
            if out:
                self._emit("\r\n" + _to_crlf(str(out)) + "\r\n")
        else:
            self._emit("logout\r\n")
        self._emit_prompt()

    def _takes_continuation(self) -> bool:
        """Only a POSIX shell prompt waits for more input; network and Windows consoles run each line as typed."""
        if self._shell is None:
            return False
        return self._posix_prompt()

    def _on_tab(self, payload: str) -> None:
        if self._lines is None:
            return
        from . import shell_term
        own = getattr(self._lines, "complete_line", None) is not None    # PowerShell, the GPU node
        if not own and not self._posix_prompt():
            self._emit("\x07")  # GRUB, login, a network console: do not offer Linux names
            return
        second, whole = payload[:1] == "1", payload[1:]
        cursor = min(self._editor.cursor, len(whole))
        buffer, rest = whole[:cursor], whole[cursor:]  # complete the word at the cursor, keep what follows it
        res = shell_term.tab_complete(self._lines, buffer, second, self._cols or 80)
        if res["bell"]:
            self._emit("\x07")
        if res["list"]:
            self._emit("\r\n" + _to_crlf(res["list"]) + "\r\n")
            self._editor.buffer = res["buffer"] + rest
            self._editor.cursor = len(res["buffer"])
            self._shown = 0                  # the list ended on a fresh row
            self._redraw_line(self._editor.buffer)
            return
        if res["buffer"] != buffer:
            self._editor.buffer = res["buffer"] + rest
            self._editor.cursor = len(res["buffer"])
            self._redraw_line(self._editor.buffer)

    def recv(self, size: int = 4096) -> bytes:
        if self._closed:
            return b""
        try:
            return self._out_q.get(timeout=self._timeout)
        except queue.Empty:
            raise TimeoutError()

    def set_timeout(self, seconds: float) -> None:
        self._timeout = max(0.1, float(seconds))

    def close(self) -> None:
        if not self._closed and not self._detached:
            self._save_history()
        self._closed = True
        for timer in (self._prog_timer, self._fg_timer):
            if timer is not None:
                timer.cancel()
        try:
            # Wake a reader blocked in recv(); without this each closed terminal held a worker thread until timeout.
            self._out_q.put_nowait(b"")
        except queue.Full:
            pass

    def setblocking(self, flag: bool) -> None:
        pass

    def resize_pty(self, width: int = 120, height: int = 40) -> None:
        """The window size: wrapped input lines are repainted to it, and top, watch and the pagers fill it."""
        try:
            width, height = int(width), int(height or 24)
        except (TypeError, ValueError):
            return
        self._cols = width if 20 <= width <= 1000 else 0
        self._rows = max(5, min(height, 500))


_SIM_SESSIONS: dict[str, dict] = {}
_SIM_LOCK = threading.Lock()

# Idle eviction bound for _SIM_SESSIONS.
#
# This dict holds live UnifiedSimulationEngine objects (full VFS, users, services,
# processes, LVM, git state) and live stream handles. It had NO ttl, NO maxsize and
# NO eviction, and there are FIVE independent copies of it: one per uvicorn worker
# (4) plus celery_provisioning.
#
# The leak is structural, not a missing cleanup call. Provisioning runs on the
# Celery worker and populates THAT process's dict. The terminal then connects to an
# arbitrary uvicorn worker whose dict is empty, so ensure_sim_session() rebuilds a
# second engine there. Teardown calls drop_sim_session() in ONE process. Celery
# children recycle at CELERY_WORKER_MAX_TASKS_PER_CHILD and self-heal; uvicorn
# workers never recycle, so their copies accumulate monotonically until the 5 GB
# cgroup OOM-kills all four and every in-flight lab dies.
#
# Eviction is keyed on IDLE TIME, not on count pressure, and deliberately so:
# evicting an ACTIVE session would force a rebuild from LabSession
# .simulation_snapshot, which (since snapshots are debounced to 15s) could lose up
# to 15 seconds of a learner's work. An entry idle for longer than a lab can
# possibly live is certainly dead, and rebuilding it is free because
# ensure_sim_session() already restores from the snapshot.
#
# The real fix is still to move engine state out of process memory — the pattern
# the 22 apps/vmware_sim/*_engine.py modules already use with SESSION_TTL=7200.
# That is a larger change because this dict also holds live stream objects, which
# genuinely must stay process-local. This bounds the damage in the meantime.
_SIM_IDLE_TTL_SECONDS = 2 * 60 * 60  # 2x LAB_MAX_DURATION_MINUTES default (60m)

# Hard ceiling on entries per process, on top of the idle TTL.
#
# The TTL alone bounds nothing inside its own window: sessions can accumulate for
# two hours before anything is reclaimed, and with an engine copy living in each of
# the ~5 processes (4 uvicorn + celery) a busy hour can exhaust memory long before
# the first eviction fires. The cap makes worst-case footprint a function of this
# number rather than of traffic.
#
# Evicting a LIVE session is safe here, which is what makes an LRU cap usable at
# all: `ensure_sim_session()` rehydrates from `LabSession.simulation_snapshot`, and
# the trailing-edge flush keeps that snapshot current to ~1.5s. So the cost of
# eviction is one rebuild on next access, not lost learner work.
#
# Default 32 = ~2.5x MAX_CONCURRENT_LABS (12), leaving room for a session to be
# resident in more than one process at once without the cap biting in normal use.
_SIM_MAX_SESSIONS = int(os.environ.get("SIM_MAX_SESSIONS_PER_PROCESS", "32") or 32)

# Soft-evict streamless hot copies (audit Z5-1 best decision, session 92).
#
# Design: Redis/cache is the *authority* for engine snapshots (put / hydrate /
# write-through / mutated_at authority). Process-local `_SIM_SESSIONS` is a hot
# cache PLUS WebSocket stream handles — streams *must* stay process-local.
#
# When an entry has no live streams and has been idle beyond this soft TTL,
# drop the local engine object after flushing to Redis. Next access rehydrates
# from cache (same path as a cross-worker miss). This collapses multi-worker
# hot copies for idle labs without inventing a fake “streams in Redis” design.
#
# Set SIM_ENGINE_SOFT_IDLE_SECONDS=0 to disable soft-evict (hard 2h TTL remains).
_SIM_SOFT_IDLE_SECONDS = int(os.environ.get("SIM_ENGINE_SOFT_IDLE_SECONDS", "300") or 0)


def _touch(entry: dict) -> dict:
    entry["last_access"] = time.time()
    return entry


def _soft_evict_streamless_locked() -> int:
    """Drop idle, streamless hot engines; Redis remains authority. Holds _SIM_LOCK."""
    if _SIM_SOFT_IDLE_SECONDS <= 0:
        return 0
    cutoff = time.time() - _SIM_SOFT_IDLE_SECONDS
    victims = [
        sid for sid, e in _SIM_SESSIONS.items()
        if e.get("last_access", 0) < cutoff and not (e.get("streams") or {})
    ]
    for sid in victims:
        entry = _SIM_SESSIONS.pop(sid, None)
        if not entry:
            continue
        _cache_put_before_drop(sid, entry)
    if victims:
        logger.info(
            "Soft-evicted %d streamless sim engine(s) to Redis; %d remain local",
            len(victims), len(_SIM_SESSIONS),
        )
    return len(victims)


def _evict_idle_locked() -> int:
    """Drop soft-idle streamless engines, then hard-TTL entries. Holds _SIM_LOCK."""
    dropped = _soft_evict_streamless_locked()
    cutoff = time.time() - _SIM_IDLE_TTL_SECONDS
    stale = [
        sid for sid, e in _SIM_SESSIONS.items()
        if e.get("last_access", 0) < cutoff
    ]
    for sid in stale:
        entry = _SIM_SESSIONS.pop(sid, None)
        if not entry:
            continue
        _cache_put_before_drop(sid, entry)
        for stream in (entry.get("streams") or {}).values():
            try:
                stream.close()
            except Exception:
                pass
        dropped += 1
    if stale:
        logger.info(
            "Evicted %d idle simulation session(s) from this worker; %d remain",
            len(stale), len(_SIM_SESSIONS),
        )
    return dropped


def evict_idle_sim_sessions() -> int:
    """Housekeeping: drop idle engines that have no open terminal. Without it they stay until another lab starts."""
    with _SIM_LOCK:
        return _soft_evict_streamless_locked()


def _cache_put_before_drop(sid: str, entry: dict) -> None:
    """Flush engine to shared cache before dropping the process-local copy (Z5-1)."""
    try:
        engine = (entry.get("state") or {}).get("engine")
        if engine is None:
            return
        from .sim_persistence import cache_put_engine_snapshot
        cache_put_engine_snapshot(str(sid), engine=engine)
    except Exception:
        logger.debug("cache put before drop failed for %s", sid, exc_info=True)


def _enforce_max_locked() -> int:
    """Drop least-recently-used entries until at most _SIM_MAX_SESSIONS remain.

    Caller must hold _SIM_LOCK. Streams are closed on the way out — dropping the
    dict entry alone would leak the reader thread and its socket, which is the
    failure this whole registry exists to bound.
    """
    if _SIM_MAX_SESSIONS <= 0 or len(_SIM_SESSIONS) <= _SIM_MAX_SESSIONS:
        return 0
    ordered = sorted(_SIM_SESSIONS.items(), key=lambda kv: kv[1].get("last_access", 0))
    overflow = len(_SIM_SESSIONS) - _SIM_MAX_SESSIONS
    dropped = 0
    for sid, _entry in ordered[:overflow]:
        entry = _SIM_SESSIONS.pop(sid, None)
        if not entry:
            continue
        _cache_put_before_drop(sid, entry)
        for stream in (entry.get("streams") or {}).values():
            try:
                stream.close()
            except Exception:
                pass
        dropped += 1
    if dropped:
        # WARNING, not INFO: hitting the cap means real sessions are being rebuilt
        # from snapshots. Harmless once, but a steady stream of these means the cap
        # is too low for actual concurrency, and that is worth seeing.
        logger.warning(
            "Simulation registry at capacity (%d): evicted %d least-recently-used "
            "session(s); they will rehydrate from their snapshot on next access.",
            _SIM_MAX_SESSIONS, dropped,
        )
    return dropped


def sim_session_count() -> int:
    """Live entries in THIS process's registry.

    Exported for monitoring: without it an OOM caused by this leak is
    indistinguishable from a random worker restart (audit Z5-17).
    """
    with _SIM_LOCK:
        return len(_SIM_SESSIONS)


def register_sim_session(session_id: str, resource_id: str, sim_type: str, state: dict) -> None:
    with _SIM_LOCK:
        _evict_idle_locked()
        _SIM_SESSIONS[str(session_id)] = _touch({
            "resource_id": resource_id,
            "sim_type": sim_type,
            "state": state,
            "streams": {},
            "engine_mutated_at": time.time(),
        })
        # After inserting, so the session just registered is the most recently used
        # and can never be the one evicted by its own registration.
        _enforce_max_locked()
    # Stamp the lab session id onto the OS state so the cross-technology VMware
    # bridge (keyed by session id in the shared cache) can be consulted from the
    # terminal engine — even though the two simulators run in different workers.
    engine = state.get("engine") if isinstance(state, dict) else None
    os_state = getattr(getattr(engine, "shell", None), "state", None)
    if os_state is not None:
        os_state.session_id = str(session_id)
    # Shared-cache mirror for cross-worker rehydrate (audit Z5-1 partial).
    if engine is not None:
        try:
            from .sim_persistence import cache_put_engine_snapshot

            cache_put_engine_snapshot(str(session_id), engine=engine)
        except Exception:
            pass
        # The mirror is stamped after the entry was: without this the next lookup takes our own
        # write for a newer one, swaps in a copy and leaves an open terminal on the old engine.
        mark_sim_engine_mutated(str(session_id))


def get_sim_session(session_id: str) -> dict | None:
    """Return the process-local session entry, or hydrate from shared cache.

    Cross-worker miss path (audit Z5-1): when this uvicorn worker never saw the
    session, try the Redis/cache engine blob before forcing a full
    ``ensure_sim_session`` rebuild from Postgres. Live streams are still empty
    here — the websocket reattaches on the worker that owns them.

    Cache-authority path (``SIM_ENGINE_CACHE_AUTHORITY``, default on): if this
    worker already has a hot copy but Redis holds a *newer* ``mutated_at``
    snapshot (another worker wrote through), replace the local engine so the
    two workers do not diverge indefinitely. Streams stay process-local.
    """
    sid = str(session_id)
    with _SIM_LOCK:
        entry = _SIM_SESSIONS.get(sid)
        if entry is not None:
            entry = _touch(entry)
            # Fall through outside the lock for optional cache refresh.
        else:
            entry = None

    if entry is not None:
        if os.environ.get("SIM_ENGINE_CACHE_AUTHORITY", "1") != "0":
            try:
                from .sim_persistence import cache_get_snapshot, restore_engine

                snap = cache_get_snapshot(sid)
                local_ts = float(entry.get("engine_mutated_at") or 0)
                remote_ts = float((snap or {}).get("mutated_at") or 0)
                if snap is not None and remote_ts > local_ts + 0.001:
                    engine = restore_engine(snap)
                    with _SIM_LOCK:
                        cur = _SIM_SESSIONS.get(sid)
                        if cur is not None:
                            cur["state"] = {**(cur.get("state") or {}), "engine": engine}
                            cur["engine_mutated_at"] = remote_ts
                            return _touch(cur)
            except Exception:
                logger.debug("cache authority refresh failed for %s", sid, exc_info=True)
        return entry

    if os.environ.get("SIM_ENGINE_CACHE_HYDRATE", "1") == "0":
        return None

    try:
        from .sim_persistence import cache_get_engine, cache_get_snapshot

        engine = cache_get_engine(sid)
        snap = cache_get_snapshot(sid) if engine is not None else None
    except Exception:
        return None
    if engine is None:
        return None

    sim_type = getattr(engine, "simulation_type", None) or "generic"
    register_sim_session(
        sid,
        resource_id=f"cache-hydrate:{sid}",
        sim_type=str(sim_type),
        state={"engine": engine},
    )
    with _SIM_LOCK:
        entry = _SIM_SESSIONS.get(sid)
        if entry is not None and snap is not None:
            entry["engine_mutated_at"] = float(snap.get("mutated_at") or time.time())
        return _touch(entry) if entry is not None else None


def get_local_sim_engine(session_id: str):
    """Return the process-local engine only — never hydrate/replace from cache.

    Used by persist paths that must snapshot the live in-memory repair without
    letting cache-authority refresh clobber it first.
    """
    sid = str(session_id)
    with _SIM_LOCK:
        entry = _SIM_SESSIONS.get(sid)
        if entry is None:
            return None
        return (entry.get("state") or {}).get("engine")


def mark_sim_engine_mutated(session_id: str) -> None:
    """Bump local ``engine_mutated_at`` after a write-through (keeps authority honest)."""
    sid = str(session_id)
    now = time.time()
    with _SIM_LOCK:
        entry = _SIM_SESSIONS.get(sid)
        if entry is not None:
            entry["engine_mutated_at"] = now
            _touch(entry)


def get_sim_session_by_resource(resource_id: str) -> dict | None:
    with _SIM_LOCK:
        for entry in _SIM_SESSIONS.values():
            if entry.get("resource_id") == resource_id:
                return _touch(entry)
        return None


def drop_sim_session(session_id: str) -> None:
    with _SIM_LOCK:
        entry = _SIM_SESSIONS.pop(str(session_id), None)
        if entry:
            for stream in entry.get("streams", {}).values():
                try:
                    stream.close()
                except Exception:
                    pass
    try:
        from .sim_persistence import cache_drop_engine

        cache_drop_engine(str(session_id))
    except Exception:
        pass
