"""Interactive shell for simulated RHEL — dispatches common Linux commands."""

from __future__ import annotations

import fnmatch
import json
import logging
import posixpath
import re
import traceback
import sys
import shlex
import time
from typing import Callable

from . import company_env, event_bus, guest_platform, hw_faults, hw_shell, kmod, pkgcmds, pkgshell, pkgsys
from .lw_core import CmdOut
from .rhel_os import RHELOSState
from .scenario_presets import apply_scenario_preset
from . import svc_runtime
from .shell_arith import value_of
from .shell_limits import MAX_EXPANSION, MAX_FIELD_WIDTH, MAX_ITEMS, ShellLimit, bounded

logger = logging.getLogger(__name__)


def redis_bind_ok(state) -> bool:
    """True when every ``bind`` address in redis.conf exists on this host (no config file means the default)."""
    for line in (state.read_file("/etc/redis/redis.conf") or "").splitlines():
        words = line.split()
        if words[:1] == ["bind"] and not {"127.0.0.1", "0.0.0.0", "*"} & set(words[1:]):
            return False
    return True


OUT_OF_BAND = ("ipmitool ", "aws ", "az ", "gcloud ", "openstack ", "govc ")


# Real tools a learner may reach for: saying "command not found" would read as "not installed on this server".
NOT_MODELLED = frozenset((
    "tmux", "screen", "stty", "tput", "sftp", "telnet", "ssh-copy-id", "ssh-agent", "ssh-add", "mktemp", "pushd", "popd",
    "dirs", "strace", "ltrace", "make", "gcc", "g++", "irb", "sar", "mpstat", "iostat", "locate", "updatedb",
))


def _trimmed(value: str, op: str, glob_: str) -> str:
    """${var#glob} ${var##glob} (from the front) and ${var%glob} ${var%%glob} (from the end)."""
    from fnmatch import fnmatchcase

    cuts = range(len(value) + 1)
    if op in ("##", "%"):
        cuts = reversed(cuts)
    for cut in cuts:
        if fnmatchcase(value[:cut] if op[0] == "#" else value[cut:], glob_):
            return value[cut:] if op[0] == "#" else value[:cut]
    return value


class RHELShell:
    """Full RHEL-like shell backed by RHELOSState."""

    def __init__(self, state: RHELOSState | None = None, scenario_slug: str = "", hostname: str = "rhel-sim"):
        self.state = state or RHELOSState(hostname=hostname, scenario_slug=scenario_slug)
        slug = scenario_slug or getattr(self.state, "scenario_slug", "") or ""
        if slug and not getattr(self.state, "_scenario_preset_applied", False):
            apply_scenario_preset(slug, self.state)
            self.state._scenario_preset_applied = True
            self.state.scenario_slug = slug
        self._extra_handlers: list[Callable[[list[str], str], str | None]] = []
        # Called before and after each typed line, for state this shell shares with another surface (a lab editor).
        self._line_hooks: list[Callable[[], None]] = []
        from . import lw_misc
        lw_misc.install_always(self)

    def register_handler(self, handler: Callable[[list[str], str], str | None]) -> None:
        self._extra_handlers.append(handler)

    def register_line_hook(self, hook: Callable[[], None]) -> None:
        self._line_hooks.append(hook)

    def _run_line_hooks(self) -> None:
        for hook in getattr(self, "_line_hooks", ()):
            try:
                hook()
            except Exception:  # sharing state must never break the terminal
                logger.warning("terminal line hook failed", exc_info=True)

    @staticmethod
    def _publish_resize_applied(session_id: str, resize: dict) -> None:
        """Close the trace_id loop for a cross-tech resize: console click ->
        bridge queued -> terminal applied, all sharing one trace_id so
        `server_identity.events_for_trace()` can reconstruct the whole story."""
        trace_id = resize.get("trace_id")
        if not trace_id:
            return
        try:
            from .server_identity import get_primary, publish_event
            primary = get_primary(session_id)
            server_id = primary["id"] if primary else None
            publish_event(
                session_id, "server.hardware_resized",
                {"server_id": server_id, "vcpus": resize.get("vcpus"), "ram_gb": resize.get("ram_gb"), "source": "terminal"},
                trace_id=trace_id,
            )
        except Exception:
            pass

    def _sync_host_power_from_bridges(self, session_id: str) -> None:
        """Mirror Azure/GCP/AWS/OpenStack/identity/VMware power into a sticky off flag.

        When the linked host is Stopped / poweredOff / BMC off, further shell
        commands must fail closed — same as a real SSH session to a dead box.

        Precedence: any OFF signal wins. ON only clears when no OFF signal is
        present in this pass (never let a stale primary "on" wipe a fresh Stop).
        """
        off_actions = {"stop", "off", "poweroff", "deallocate"}
        on_actions = {"start", "on", "restart", "reset", "reboot"}
        saw_off = False
        saw_on = False
        consumers = []
        try:
            from .azure_bridge import consume_power as _az
            consumers.append(_az)
        except Exception:
            pass
        try:
            from .gcp_bridge import consume_power as _gcp
            consumers.append(_gcp)
        except Exception:
            pass
        try:
            from .aws_bridge import consume_power as _aws
            consumers.append(_aws)
        except Exception:
            pass
        try:
            from .openstack_bridge import consume_power as _os
            consumers.append(_os)
        except Exception:
            pass
        try:
            from .datacenter_bridge import consume_power as _dc
            consumers.append(_dc)
        except Exception:
            pass
        for consume in consumers:
            try:
                action = consume(session_id)
            except Exception:
                action = None
            if not action:
                continue
            low = str(action).lower()
            if low in off_actions:
                saw_off = True
            elif low in on_actions:
                saw_on = True
        try:
            from .vmware_bridge import get_terminal_link_state
            if get_terminal_link_state(session_id) == "disconnected":
                saw_off = True
        except Exception:
            pass
        try:
            from .server_identity import list_servers, get_primary
            servers = list_servers(session_id) or []
            primary = get_primary(session_id)
            host = (getattr(self.state, "hostname", "") or "").lower()
            relevant = []
            for s in servers:
                shost = (s.get("hostname") or "").lower()
                if primary and s.get("id") == primary.get("id"):
                    relevant.append(s)
                elif host and shost == host:
                    relevant.append(s)
            eng = getattr(self, "_engine", None)
            sel = getattr(eng, "_dc_power_gate_id", None) if eng else None
            if sel:
                relevant.extend([s for s in servers if s.get("id") == sel])
            if not relevant and primary:
                relevant = [primary]
            if any((s.get("power") or "on").lower() == "off" for s in relevant):
                saw_off = True
            elif relevant and all(
                (s.get("power") or "on").lower() in ("on", "reboot_pending")
                for s in relevant
            ):
                saw_on = True
        except Exception:
            pass
        engine = getattr(self, "_engine", None)
        if engine is not None:
            ps = getattr(engine, "_power_state", None)
            if ps == "off":
                saw_off = True
            elif ps == "on":
                saw_on = True

        if self.state.__dict__.get("_machine_removed"):
            saw_off = True  # deleted or terminated on its platform: nothing is left to say "on"
        if saw_off:
            self.state._host_powered_off = True
        elif saw_on:
            self.state._host_powered_off = False

    @property
    def prompt(self) -> str:
        if self.state.__dict__.get("lx", {}).get("db", {}).get("repl"):
            from . import db_cli
            return db_cli.prompt(self.state)
        override = getattr(self, "_prompt_override", None)
        if override is not None:
            return override()
        u = self.state.current_user
        h = self.state.hostname
        cwd = self.state.cwd
        user = self.state.users.get(u)
        ps1 = self.state.env.get("PS1")
        if ps1:
            return self._render_ps1(ps1)
        # bash's \W, as in RHEL's default PS1: "~" at home, otherwise only the last directory name.
        if cwd == (user.home if user else f"/home/{u}"):
            disp = "~"
        else:
            disp = cwd.rstrip("/").rsplit("/", 1)[-1] or "/"
        sym = "#" if u == "root" else "$"
        return f"[{u}@{h} {disp}]{sym} "

    _PS1_ESCAPE = re.compile(r"\\([uhHwW$nterdts!#\\\[\]]|0[0-7]{2})")

    def _render_ps1(self, ps1: str) -> str:
        state = self.state
        user = state.users.get(state.current_user)
        home = user.home if user else f"/home/{state.current_user}"
        cwd = state.cwd
        short = "~" + cwd[len(home):] if cwd == home or cwd.startswith(home + "/") else cwd
        last = "~" if cwd == home else (cwd.rstrip("/").rsplit("/", 1)[-1] or "/")
        values = {"u": state.current_user, "h": state.hostname.split(".")[0], "H": state.hostname, "w": short, "W": last,
                  "$": "#" if state.current_user == "root" else "$", "n": "\r\n", "e": "\x1b", "r": "\r", "\\": "\\",
                  "[": "", "]": "", "t": time.strftime("%H:%M:%S"), "d": time.strftime("%a %b %d"), "s": "bash",
                  "!": str(len(state.__dict__.get("history", [])) + 1), "#": str(len(state.__dict__.get("history", [])) + 1)}
        return self._PS1_ESCAPE.sub(lambda m: chr(int(m.group(1), 8)) if m.group(1)[0] == "0" and len(m.group(1)) == 3
                                    else values[m.group(1)], ps1)

    def load_rc(self) -> None:
        """What a new login takes from ~/.bashrc: assignments, `export`, `alias`, `unalias` and `umask`.

        Other commands in the file are not run: opening a terminal must not change the lab."""
        user = self.state.users.get(self.state.current_user)
        text = self.state.read_file((user.home if user else "/root").rstrip("/") + "/.bashrc")
        status = self.state.last_exit_code
        for line in (text or "").splitlines()[:200]:
            line = line.strip()
            if "$(" in line or "`" in line or self._split_operators(line) is not None:
                continue
            if re.match(r"(export\s+[A-Za-z_]\w*=|[A-Za-z_]\w*=|alias\s|unalias\s|umask\s)", line):
                self.run(line)
        self.state.last_exit_code = status

    def _cmd_source(self, p: list[str]) -> str:
        """`source FILE` / `. FILE`: the file's lines run in this shell, so variables and aliases stay."""
        if len(p) < 2:
            self.state.last_exit_code = 2
            return "bash: source: filename argument required"
        content = self.state.read_file(p[1])
        if content is None:
            self.state.last_exit_code = 1
            return f"bash: {p[1]}: No such file or directory"
        from . import shell_lang
        self.state.last_exit_code = 0
        if shell_lang.is_compound(content):
            return shell_lang.run_compound(self, content, script=True)
        out = []
        for line in content.splitlines()[:500]:
            said = self.run(line) if line.strip() else ""
            if said:
                out.append(str(said))
        return "\n".join(out)

    def run(self, line: str) -> str:
        """Run one typed line. Whatever it asks for, the terminal answers with a message, never a Python error."""
        self._depth = getattr(self, "_depth", 0) + 1
        on, before = self.state, {}
        said, guard = None, None
        try:
            if self._depth == 1:
                self.state.sync_hypervisor()
                dropped = guest_platform.follow(self)
                if dropped:
                    self.state.last_exit_code = 255
                    return dropped
                guest_platform.refresh_uptime(self.state)
                self._run_line_hooks()
                svc_runtime.baseline(self.state)
                svc_runtime.sync(self.state)
                on = self.state
                before = event_bus.terminal_services(on)
                guard = self._live_guard(on)
            said = self._run_line(line)
            return self._held(said, guard)
        except (ShellLimit, RecursionError, ValueError, IndexError, OverflowError) as exc:
            if self._depth > 1 and isinstance(exc, (ShellLimit, RecursionError)):
                raise  # abandon the whole line, not only the nested command
            self.state.last_exit_code = 1 if isinstance(exc, ShellLimit) else 2
            if said is None:
                self._held("", guard)  # what the line had already written before it failed
            if isinstance(exc, ShellLimit):
                return str(exc)
            if isinstance(exc, RecursionError):
                return "bash: maximum nesting level exceeded"
            logger.warning("terminal command failed: %s", type(exc).__name__, exc_info=True)
            words = line.split()
            return f"{words[0][:60] if words else 'bash'}: invalid argument"
        finally:
            if self._depth == 1:
                self._run_line_hooks()
                svc_runtime.sync(self.state)
                self._report_services(on, before)
                self._follow_product_lab(self.state)
            self._depth -= 1

    @staticmethod
    def _live_guard(state):
        if not getattr(state, "session_id", None):
            return None
        from apps.itsm import product_labs

        return product_labs.live_guard(state)

    def _held(self, said, guard):
        """``said``, followed by the refusal when the line changed a live file without its change."""
        refusal = guard() if guard else ""
        if not refusal:
            return said
        self.state.last_exit_code = 1
        return f"{said}\n{refusal}" if said else refusal

    @staticmethod
    def _report_services(state, before: dict) -> None:
        """Services of a company machine this line stopped or started, onto the event bus."""
        try:
            event_bus.observe_services(state, before)
        except Exception:  # the company view must never break the terminal
            logger.warning("could not report service changes", exc_info=True)

    @staticmethod
    def _follow_product_lab(state) -> None:
        """The alert and incident of a product lab follow what its commands changed."""
        if getattr(state, "session_id", None):
            from apps.itsm import product_labs

            product_labs.observe(state)

    @staticmethod
    def _report_power(state, on: bool) -> None:
        try:
            event_bus.terminal_power(state, on)
            if on and getattr(state, "session_id", None):  # a reboot resets what waits for one after a repair
                hw_faults.reset_done(state.session_id, getattr(state, "hostname", ""))
        except Exception:
            logger.warning("could not report a power change", exc_info=True)

    def _hardware(self, line: str) -> str | None:
        """A hardware command on a machine with an open fault prints what the BMC, the cluster node and the data
        center console print for it. None when this terminal's machine has no fault record."""
        sid = getattr(self.state, "session_id", None)
        words = line.split()
        name = (words[1:2] if words[:1] == ["sudo"] else words[:1]) or [""]
        if (not sid or name[0] == "reboot" or name[0] not in (*hw_shell.COMMANDS, "journalctl")
                or any(c in line for c in ";&<>`$")):
            return None
        try:
            host = getattr(self.state, "hostname", "")
            esx = name[0] == "esxcli" and hw_shell.is_esxi(hw_faults.host_of(host))
            faulty = bool(hw_faults.active(sid, host))
            if not faulty and not (esx and " ".join(words[words.index("esxcli") + 1:]).startswith(hw_shell.ESXCLI)):
                return None
            answer = hw_shell.run(sid, self.state.hostname, shlex.split(line))
        except Exception:  # noqa: BLE001 - the ordinary command still answers
            logger.warning("no hardware answer for %s", name[0], exc_info=True)
            return None
        if answer is None:
            return None
        self.state.last_exit_code = answer[1]
        return answer[0]

    def _run_line(self, line: str) -> str:
        hardware = self._hardware(line)
        if hardware is not None:
            return hardware
        # Heredoc support: `cat > file <<EOF\n...body...\nEOF` (and `<<-`,
        # quoted delimiters). The terminal submits the whole block as one line
        # with embedded newlines, so handle it before the usual strip/parse.
        if "<<" in line and "\n" in line:
            hd = self._handle_heredoc(line)
            if hd is not None:
                return hd
        line = line.strip()

        # At a mysql>, psql or sqlite> prompt the line is SQL, not a shell command.
        if self.state.__dict__.get("lx", {}).get("db", {}).get("repl"):
            from . import db_cli
            return db_cli.repl_line(self, line)

        # Lab text tells learners to run `check.sh`: give them the verdict the Check Solution button would give.
        words = line.split()
        if words and words[-1] in ("check.sh", "./check.sh") and words[:-1] in ([], ["bash"], ["sh"]):
            if not self.state.vfs.get(self.state.resolve_path("check.sh")):
                from .lab_check import run_check
                self.state.last_exit_code, verdict = run_check(getattr(self.state, "session_id", None))
                return verdict

        # A lab console that is not a POSIX shell (graded Windows labs) takes the raw line before any shell expansion,
        # pipe or operator handling, so `$_`, `|` and `;` mean what they mean in PowerShell.
        raw_handler = getattr(self, "_raw_line_handler", None)
        if raw_handler is not None and line:
            raw_out = raw_handler(line)
            if raw_out is not None:
                return raw_out

        # Interactive confirm continuation: a package manager that printed
        # "Is this ok [y/N]:" (or apt's "[Y/n]") stashed a callback in
        # state.pending_confirm; this input line (y / n / empty) resolves it.
        pending = getattr(self.state, "pending_confirm", None)
        if pending is not None:
            self.state.pending_confirm = None
            answer = line.strip().lower()
            default = pending.get("default", "n")
            if answer == "":
                answer = default
            proceed = answer in ("y", "yes")
            if proceed:
                self.state.last_exit_code = 0
                return pending["on_confirm"]()
            self.state.last_exit_code = pending.get("abort_code", 1)
            return pending.get("abort_message", "Operation aborted.")

        if "\n" not in line:
            line = self._strip_comment(line)
        if not line:
            return ""
        if line.startswith("#"):
            return ""
        if getattr(self.state, "aliases", None) is not None or line.startswith(("ll ", "l. ")) or line in ("ll", "l."):
            from . import lw_misc
            line = lw_misc.expand_alias(self.state, line)

        # Cross-tech: apply any Azure Portal VM resize / GCP machine-type
        # change queued for this session before running the command, so
        # nproc/free/lscpu always reflect the size currently selected in the
        # console (master-prompt canonical example: "Resize VM -> CPU and RAM
        # change inside Linux").
        session_id = getattr(self.state, "session_id", None)
        if session_id:
            try:
                from .azure_bridge import consume_pending_resize as _azure_consume_resize
                resize = _azure_consume_resize(session_id)
                if resize:
                    self.state.set_hardware(cpu=resize.get("vcpus"), mem_mb=int(resize.get("ram_gb", 4)) * 1024)
                    self._publish_resize_applied(session_id, resize)
            except Exception:
                pass
            try:
                from .gcp_bridge import consume_pending_resize as _gcp_consume_resize
                resize = _gcp_consume_resize(session_id)
                if resize:
                    self.state.set_hardware(cpu=resize.get("vcpus"), mem_mb=int(resize.get("ram_gb", 4)) * 1024)
                    self._publish_resize_applied(session_id, resize)
            except Exception:
                pass
            try:
                from .openstack_bridge import consume_pending_resize as _os_consume_resize
                resize = _os_consume_resize(session_id)
                if resize:
                    self.state.set_hardware(cpu=resize.get("vcpus"), mem_mb=int(resize.get("ram_gb", 4)) * 1024)
                    self._publish_resize_applied(session_id, resize)
            except Exception:
                pass
            # Drain power events from cloud / hypervisor consoles so a Stopped
            # VM freezes this Lab Server terminal (SSH would also refuse).
            self._sync_host_power_from_bridges(session_id)

        # Management CLIs run against the BMC or the cloud API, not inside the guest, so they keep working while the
        # guest is off: they are how you inspect it and power it on again.
        if getattr(self.state, "_host_powered_off", False) and not line.startswith(OUT_OF_BAND):
            home = self.state.__dict__.get("_peer_of")
            if home is not None:  # the machine of this ssh session went off: the session ends
                gone, self.state = self.state.hostname, home
                return f"Connection to {gone} closed by remote host.\r\nConnection to {gone} closed."
            self.state.last_exit_code = 255
            return (
                "Connection to Lab Server closed — host is powered off.\r\n"
                "Power the instance/VM/chassis on from the console (or BMC), then reconnect."
            )
        # for / while / if / case blocks: the control flow runs here, each command inside comes back through run().
        from . import shell_lang
        if shell_lang.is_compound(line):
            return shell_lang.run_compound(self, line)
        # Job control: `cmd &` starts a background job; `kill %n` addresses jobs.
        if re.search(r"(?<![&|\\])&\s*$", line) and not line.endswith("&&"):
            from . import shell_term
            return shell_term.start_background(self, line.rstrip().rstrip("&"))
        if line.startswith("kill ") and " %" in line:
            from . import shell_term
            res = shell_term.kill_job(self, line.split())
            if res is not None:
                return res
        # Command-list operators. A real shell splits on `;` (run sequentially,
        # ignoring exit codes), `&&` (run next only on success) and `||` (run
        # next only on failure). We handle them here — before dispatch — so any
        # command can participate, honouring last_exit_code between segments.
        seq = self._split_operators(line)
        if seq is None and line.startswith("(") and not line.startswith("(("):
            out = self._run_subshell(line)
            if out is not None:
                return out
        if seq is not None:
            chunks: list[str] = []
            for op, segment in seq:
                if op == "&&" and self.state.last_exit_code not in (0, None):
                    # Previous command failed — skip this &&-segment but keep the
                    # failing exit code so a later `||` still fires.
                    continue
                if op == "||" and self.state.last_exit_code in (0, None):
                    # Previous command succeeded — skip the ||-fallback.
                    continue
                out = self.run(segment.strip())
                if out:
                    chunks.append(str(out))
            return "\n".join(chunks)

        # A bare `VAR=value` (optionally several) assignment with no command sets
        # a shell/environment variable, like a real shell. `VAR=v cmd ...` runs
        # cmd with the var exported for that invocation.
        assign = self._parse_assignment(line)
        if assign is not None:
            names_values, remainder = assign
            substituted = False
            for k, v in names_values:
                substituted = substituted or "$(" in v.replace("$((", "") or "`" in v
                self.state.env[k] = self._assignment_value(v)
            if not remainder.strip():
                if not substituted:  # `x=$(cmd)` reports the command's status
                    self.state.last_exit_code = 0
                return ""
            line = remainder

        # Expand $VAR / ${VAR}, $(cmd) / `cmd` command substitution, ~ and globs
        # so downstream parsing sees the resolved words, as a real shell does.
        line = self._expand(line)

        # Pipelines: run each stage, feeding the previous stdout as stdin to the
        # next. Only a handful of stages consume stdin (grep, awk, wc, sort,
        # head, tail, sed); the rest ignore it as a real shell would.
        own_pipe = getattr(self, "_own_pipe", None)  # a console query language with `|` stages (tech_cli_console)
        if "|" in line and not self._is_quoted_pipe(line) and not (own_pipe and own_pipe(line)):
            stages = [s.strip() for s in self._split_pipes(line)]
            if len(stages) > 1:
                data = ""
                for idx, stage in enumerate(stages):
                    self._piped_stage = idx < len(stages) - 1  # lets `ls`/`find` know their output feeds a pipe
                    data = self.run_with_stdin(stage, data if idx > 0 else None)
                self._piped_stage = False
                return data

        # Pull trailing redirections (cmd > file, >> file, 2> file, 2>&1) off
        # the line so EVERY command — not just echo — can capture stdout/stderr
        # to the VFS. Returns the cleaned command plus redirect targets.
        line, redirect = self._extract_redirect(line)

        # `cmd < file` and `cmd <<< word` feed the command's standard input.
        if "<" in line:
            line, stdin, problem = self._extract_input(line)
            if problem:
                self.state.last_exit_code = 1
                return problem
            if stdin is not None:
                return self._apply_redirect(self.run_with_stdin(line, stdin), redirect)

        try:
            _hp = shlex.split(line)
        except ValueError:
            _hp = []
        if len(_hp) == 2 and _hp[1] == "--help":
            from .man_pages import usage_for
            _usage = usage_for(_hp)
            if _usage:
                self.state.last_exit_code = 0
                return self._apply_redirect(_usage, redirect)

        said = pkgshell.intercept(self, line)
        if said is not None:
            self.state.last_exit_code = said.code
            return self._apply_redirect(str(said), redirect)

        for handler in self._extra_handlers:
            try:
                parts = shlex.split(line)
            except ValueError:
                parts = line.split()
            result = handler(parts, line)
            if result is not None:
                from .shell import StreamedCommandResult
                if isinstance(result, StreamedCommandResult):
                    self.state.last_exit_code = 0
                    if redirect and (redirect.get("stdout") or redirect.get("stderr")):
                        return self._apply_redirect(str(result), redirect)
                    return result
                _code = getattr(result, "code", None)  # lw_core.CmdOut carries a real exit status
                if _code is not None:
                    self.state.last_exit_code = _code
                else:
                    self.state.last_exit_code = 0 if not str(result).startswith("bash:") else 127
                return self._apply_redirect(result, redirect)

        try:
            parts = shlex.split(line)
        except ValueError as exc:
            return self._apply_redirect(f"bash: {exc}", redirect)

        if not parts:
            return ""

        cmd = parts[0]
        dispatch = {
            "pwd": self._cmd_pwd,
            "source": self._cmd_source,
            ".": self._cmd_source,
            "cd": self._cmd_cd,
            "ls": self._cmd_ls,
            "cat": self._cmd_cat,
            "echo": self._cmd_echo,
            "true": self._cmd_true,
            ":": self._cmd_true,
            "false": self._cmd_false,
            "cut": self._cmd_cut,
            "tr": self._cmd_tr,
            "tee": self._cmd_tee,
            "xargs": self._cmd_xargs,
            "stat": self._cmd_stat,
            "du": self._cmd_du,
            "nproc": self._cmd_nproc,
            "basename": self._cmd_basename,
            "dirname": self._cmd_dirname,
            "readlink": self._cmd_readlink,
            "realpath": self._cmd_readlink,
            "seq": self._cmd_seq,
            "sleep": self._cmd_sleep,
            "sysctl": self._cmd_sysctl,
            "diff": self._cmd_diff,
            "md5sum": self._cmd_md5sum,
            "sha1sum": self._cmd_sha1sum,
            "sha256sum": self._cmd_sha256sum,
            "sha512sum": self._cmd_sha512sum,
            "dig": self._cmd_dig,
            "nslookup": self._cmd_nslookup,
            "host": self._cmd_host,
            "nc": self._cmd_nc,
            "ncat": self._cmd_nc,
            "wget": self._cmd_wget,
            "openssl": self._cmd_openssl,
            "iptables": self._cmd_iptables,
            "ip6tables": self._cmd_iptables,
            "ufw": self._cmd_ufw,
            "watch": self._cmd_watch,
            "mkdir": self._cmd_mkdir,
            "rm": self._cmd_rm,
            "touch": self._cmd_touch,
            "cp": self._cmd_cp,
            "mv": self._cmd_mv,
            "whoami": self._cmd_whoami,
            "id": self._cmd_id,
            "hostname": self._cmd_hostname,
            "uname": self._cmd_uname,
            "useradd": self._cmd_useradd,
            "adduser": self._cmd_useradd,
            "userdel": self._cmd_userdel,
            "usermod": self._cmd_usermod,
            "groups": self._cmd_groups,
            "passwd": self._cmd_passwd,
            "groupadd": self._cmd_groupadd,
            "systemctl": self._cmd_systemctl,
            "service": self._cmd_service,
            "ps": self._cmd_ps,
            "pgrep": self._cmd_pgrep,
            "pidof": self._cmd_pidof,
            "kill": self._cmd_kill,
            "killall": self._cmd_killall,
            "pkill": self._cmd_killall,
            "top": self._cmd_top,
            "htop": self._cmd_top,
            "pstree": self._cmd_pstree,
            "vmstat": self._cmd_vmstat,
            "nice": self._cmd_nice,
            "renice": self._cmd_nice,
            "uniq": self._cmd_uniq,
            "findmnt": self._cmd_findmnt,
            "lscpu": self._cmd_lscpu,
            "lsmod": self._cmd_lsmod,
            "modprobe": self._cmd_kmod, "rmmod": self._cmd_kmod, "modinfo": self._cmd_kmod,
            "file": self._cmd_file,
            "arp": self._cmd_arp,
            "route": self._cmd_route,
            "ifconfig": self._cmd_ifconfig,
            "ethtool": self._cmd_ethtool,
            "traceroute": self._cmd_traceroute,
            "tracepath": self._cmd_traceroute,
            "ping6": self._cmd_ping,
            "who": self._cmd_who,
            "w": self._cmd_w,
            "last": self._cmd_last,
            "hostnamectl": self._cmd_hostnamectl,
            "timedatectl": self._cmd_timedatectl,
            "chage": self._cmd_chage,
            "grep": self._cmd_grep,
            "sed": self._cmd_sed,
            "printf": self._cmd_printf,
            "head": self._cmd_head,
            "tail": self._cmd_tail,
            "wc": self._cmd_wc,
            "chmod": self._cmd_chmod,
            "chown": self._cmd_chown,
            "chattr": self._cmd_chattr,
            "lsattr": self._cmd_lsattr,
            "df": self._cmd_df,
            "fallocate": self._cmd_fallocate,
            "dd": self._cmd_dd,
            "free": self._cmd_free,
            "uptime": self._cmd_uptime,
            "dmidecode": self._cmd_dmidecode,
            "date": self._cmd_date,
            "which": self._cmd_which,
            "type": self._cmd_which,
            "command": self._cmd_which,
            "env": self._cmd_env,
            "export": self._cmd_export,
            "su": self._cmd_su,
            "sudo": self._cmd_sudo,
            "journalctl": self._cmd_journalctl,
            "dmesg": self._cmd_dmesg,
            "ip": self._cmd_ip,
            "ss": self._cmd_ss,
            "curl": self._cmd_curl,
            "nginx": self._cmd_nginx,
            "pwck": self._cmd_pwck,
            "getent": self._cmd_getent,
            "clear": self._cmd_clear,
            "history": self._cmd_history,
            "jobs": self._cmd_jobs,
            "fg": self._cmd_fg,
            "bg": self._cmd_bg,
            "wait": self._cmd_wait,
            "disown": self._cmd_disown,
            "man": self._cmd_man,
            "whatis": self._cmd_man,
            "apropos": self._cmd_man,
            "help": self._cmd_help,
            "ssh": self._cmd_ssh,
            "scp": self._cmd_scp,
            "ping": self._cmd_ping,
            "subscription-manager": self._cmd_subscription_manager,
            "shutdown": self._cmd_shutdown,
            "exit": self._cmd_exit,
            "logout": self._cmd_exit,
            "dnf": self._cmd_dnf,
            "yum": self._cmd_dnf,
            "microdnf": self._cmd_dnf,
            "apt": self._cmd_apt,
            "apt-get": self._cmd_apt,
            "rpm": self._cmd_rpm,
            "dpkg": self._cmd_dpkg,
            "dpkg-query": self._cmd_dpkg,
            "apt-cache": self._cmd_apt_cache,
            "docker": self._cmd_docker,
            "kubectl": self._cmd_kubectl,
            "aws": self._cmd_aws,
            "argocd": self._cmd_argocd,
            "flux": self._cmd_flux,
            "az": self._cmd_az,
            "gcloud": self._cmd_gcloud,
            "bq": self._cmd_gcloud,
            "gsutil": self._cmd_gsutil,
            **{name: self._cmd_database for name in ("mysql", "mariadb", "mysqladmin", "mysqldump", "psql", "pg_isready", "pg_dump",
                                                    "createdb", "dropdb", "sqlite3")},
            "python3": self._cmd_python3,
            "python": self._cmd_python3,
            "pip3": self._cmd_pip3,
            "find": self._cmd_find,
            "awk": self._cmd_awk,
            "sort": self._cmd_sort,
            "tar": self._cmd_tar,
            "ln": self._cmd_ln,
            "crontab": self._cmd_crontab,
            "firewall-cmd": self._cmd_firewall,
            "nmcli": self._cmd_nmcli,
            "dracut": self._cmd_dracut,
            "grub2-mkconfig": self._cmd_grub2_mkconfig,
            "grub2-install": self._cmd_grub2_install,
            "grub-install": self._cmd_grub2_install,
            "bash": self._cmd_bash,
            "sh": self._cmd_bash,
            "vi": self._cmd_editor,
            "vim": self._cmd_editor,
            "view": self._cmd_editor,
            "rvim": self._cmd_editor,
            "nano": self._cmd_editor,
            "vimdiff": self._cmd_editor,
            "sudoedit": self._cmd_sudoedit,
            "visudo": self._cmd_visudo,
            "pvs": self._cmd_pvs,
            "vgs": self._cmd_vgs,
            "lvs": self._cmd_lvs,
            "pvcreate": self._cmd_pvcreate,
            "vgcreate": self._cmd_vgcreate,
            "vgextend": self._cmd_vgextend,
            "lvextend": self._cmd_lvextend,
            "lvdisplay": self._cmd_lvdisplay,
            "pvdisplay": self._cmd_pvdisplay,
            "vgdisplay": self._cmd_vgdisplay,
            "lvresize": self._cmd_lvextend,
            "less": self._cmd_cat,
            "more": self._cmd_cat,
            "netstat": self._cmd_netstat,
            "lsof": self._cmd_lsof,
            "mount": self._cmd_mount,
            "umount": self._cmd_umount,
            "fdisk": self._cmd_fdisk,
            "parted": self._cmd_parted,
            "lvcreate": self._cmd_lvcreate,
            "mkfs": self._cmd_mkfs,
            "mkfs.xfs": self._cmd_mkfs,
            "mkfs.ext4": self._cmd_mkfs,
            "mkfs.ext3": self._cmd_mkfs,
            "blkid": self._cmd_blkid,
            "lsblk": self._cmd_lsblk,
            "mkswap": self._cmd_mkswap,
            "swapon": self._cmd_swapon,
            "swapoff": self._cmd_swapoff,
            "fsck": self._cmd_fsck,
            "fsck.xfs": self._cmd_fsck,
            "fsck.ext4": self._cmd_fsck,
            "xfs_repair": self._cmd_xfs_repair,
            "resize2fs": self._cmd_resize2fs,
            "xfs_growfs": self._cmd_xfs_growfs,
            "rescan-scsi-bus.sh": self._cmd_rescan_scsi,
            "partprobe": self._cmd_partprobe,
            "redis-cli": self._cmd_redis_cli,
            "getenforce": self._cmd_getenforce,
            "setenforce": self._cmd_setenforce,
            "sestatus": self._cmd_sestatus,
            "semanage": self._cmd_semanage,
            "restorecon": self._cmd_restorecon,
            "chcon": self._cmd_chcon,
            "git": self._cmd_git,
            "virsh": self._cmd_virsh,
            "esxcli": self._cmd_esxcli,
            "vmware-toolbox-cmd": self._cmd_vmware,
            "reboot": self._cmd_reboot,
            "poweroff": self._cmd_poweroff,
            "halt": self._cmd_poweroff,
        }

        from .base_filters import COMMANDS as _filters
        if cmd in _filters:
            out = _filters[cmd](self, parts[1:])
            self.state.last_exit_code = out.code
            return self._apply_redirect(out, redirect)

        fn = dispatch.get(cmd)
        if fn:
            # Default to success; commands that fail set their own non-zero code.
            # Resetting here stops a previous failure from leaking into `&&`/`||`.
            self.state.last_exit_code = 0
            out = fn(parts)
            from .shell import StreamedCommandResult
            if isinstance(out, StreamedCommandResult):
                if redirect and (redirect.get("stdout") or redirect.get("stderr")):
                    return self._apply_redirect("\n".join(out.lines), redirect)
                return out
            if self._looks_like_stderr(out) and self.state.last_exit_code == 0:
                self.state.last_exit_code = 1
            return self._apply_redirect(out, redirect)

        if "/" in cmd:
            return self._apply_redirect(self._exec_path(cmd, parts), redirect)
        installed = pkgshell.installed_tool(self, parts)
        if installed is not None:
            self.state.last_exit_code = installed.code
            return self._apply_redirect(str(installed), redirect)
        self.state.last_exit_code = 127
        if cmd in NOT_MODELLED:
            return self._apply_redirect(f"bash: {cmd}: this tool is not available in this lab terminal", redirect)
        return self._apply_redirect(f"bash: {cmd}: command not found", redirect)

    def _exec_path(self, cmd: str, parts: list[str]) -> str:
        """`./script.sh` / `/opt/x/run`: execute a file by path the way bash does (permission, shebang)."""
        ap_ = self.state.resolve_path(cmd)
        node = self.state.vfs.get(ap_)
        if not isinstance(node, dict) and not self.state.is_dir(ap_):
            self.state.last_exit_code = 127
            return f"bash: {cmd}: No such file or directory"
        if self.state.is_dir(ap_):
            self.state.last_exit_code = 126
            return f"bash: {cmd}: Is a directory"
        mode = str(node.get("mode", "644"))[-3:]
        if not int(mode, 8) & 0o111:
            self.state.last_exit_code = 126
            return f"bash: {cmd}: Permission denied"
        try:
            from .lw_fs import fs_table, mount_of
            if "noexec" in str(fs_table(self.state).get(mount_of(self.state, ap_), {}).get("opts", "")).split(","):
                self.state.last_exit_code = 126
                return f"bash: {cmd}: Permission denied"
        except Exception:  # noqa: BLE001
            pass
        if node.get("pkg_bin") and node.get("content") == pkgsys.ELF:  # a program a package shipped
            return self.run(shlex.join([node["pkg_bin"], *parts[1:]]))
        body = node.get("content", "") or ""
        if not body.startswith("#!"):
            if body.strip():
                return self._cmd_bash(["bash", ap_] + parts[1:])
            return ""
        interp = body.split("\n", 1)[0][2:].strip().split()
        if interp and interp[0].rsplit("/", 1)[-1] in ("bash", "sh", "env"):
            return self._cmd_bash(["bash", ap_] + parts[1:])
        self.state.last_exit_code = 126
        return f"bash: {cmd}: cannot execute: required file not found"

    @staticmethod
    def _strip_comment(line: str) -> str:
        """Drop an unquoted `#` that starts a word, and everything after it."""
        quote, i = "", 0
        while i < len(line):
            ch = line[i]
            if ch == "\\" and quote != "'":
                i += 2
                continue
            if quote:
                quote = "" if ch == quote else quote
            elif ch in "'\"":
                quote = ch
            elif ch == "#" and (i == 0 or line[i - 1] in " \t;&|"):
                return line[:i].rstrip()
            i += 1
        return line

    def _run_subshell(self, line: str) -> str | None:
        """`( list )`, optionally piped or redirected: directory and variable changes do not outlive it."""
        quote, depth, i = "", 0, 0
        while i < len(line):
            ch = line[i]
            if ch == "\\" and quote != "'":
                i += 2
                continue
            if quote:
                quote = "" if ch == quote else quote
            elif ch in "'\"":
                quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if not depth:
                    break
            i += 1
        if depth or i >= len(line):
            return None
        inner, tail = line[1:i], line[i + 1:].strip()
        if tail and not (tail[0] in "|>" or re.match(r"\d>", tail)):
            return None
        state = self.state
        cwd, env, user = state.cwd, dict(state.env), state.current_user
        try:
            out = self.run(inner)
        finally:
            state.cwd, state.env, state.current_user = cwd, env, user
        if not tail:
            return out
        if tail.startswith("|"):
            return self.run_with_stdin(tail[1:].strip(), str(out))
        _, redirect = self._extract_redirect(f"true {tail}")
        return self._apply_redirect(out, redirect)

    @staticmethod
    def _split_pipes(line: str) -> list[str]:
        """Split on `|` that is not inside quotes."""
        parts: list[str] = []
        buf = ""
        quote = ""
        depth = 0
        i = 0
        while i < len(line):
            ch = line[i]
            if quote:
                buf += ch
                if ch == quote:
                    quote = ""
            elif ch == "(" and (depth or not buf.strip()):
                depth += 1
                buf += ch
            elif depth:
                depth -= ch == ")"
                if ch in "'\"":
                    quote = ch
                buf += ch
            elif ch == "\\" and i + 1 < len(line):
                buf += line[i:i + 2]  # an escaped character (\' \" \|) never opens a quote or splits
                i += 2
                continue
            elif ch in ("'", '"'):
                quote = ch
                buf += ch
            elif ch == "|":
                # `||` is logical-or, not a pipe — bail out.
                if i + 1 < len(line) and line[i + 1] == "|":
                    return [line]
                parts.append(buf)
                buf = ""
            else:
                buf += ch
            i += 1
        parts.append(buf)
        return parts

    @staticmethod
    def _is_quoted_pipe(line: str) -> bool:
        """True when every `|` in the line sits inside quotes (nothing to split)."""
        return len(RHELShell._split_pipes(line)) == 1

    @staticmethod
    def _split_operators(line: str) -> list[tuple[str, str]] | None:
        """Split a command list on top-level ``;``, ``&&`` and ``||``.

        Returns a list of ``(operator, segment)`` pairs where operator is the
        connector that *precedes* the segment (``""`` for the first). Returns
        ``None`` when there is no top-level operator so the caller can take the
        single-command fast path. Operators inside quotes are ignored, and a
        bare ``|`` (pipe) is left untouched — pipelines are handled elsewhere.
        """
        segments: list[tuple[str, str]] = []
        buf = ""
        op = ""
        quote = ""
        i = 0
        n = len(line)
        found = False
        depth = 0
        test = False
        while i < n:
            ch = line[i]
            if quote:
                buf += ch
                if ch == quote:
                    quote = ""
                i += 1
                continue
            if ch == "\\" and i + 1 < n:
                buf += line[i:i + 2]
                i += 2
                continue
            if ch in ("'", '"'):
                quote = ch
                buf += ch
                i += 1
                continue
            if line.startswith("$(", i):
                depth += 1
                buf += "$("
                i += 2
                continue
            if depth and ch in "()":
                depth += 1 if ch == "(" else -1
            elif ch == "(" and not buf.strip():
                depth = 1
            if depth:
                buf += ch
                i += 1
                continue
            if line.startswith("[[", i) and not buf.strip():
                test = True
            elif test and line.startswith("]]", i):
                test = False
            if test:
                buf += ch
                i += 1
                continue
            two = line[i:i + 2]
            if two == "&&" or two == "||":
                segments.append((op, buf))
                op = two
                buf = ""
                found = True
                i += 2
                continue
            if ch == ";" and not buf.endswith("\\"):
                segments.append((op, buf))
                op = ";"
                buf = ""
                found = True
                i += 1
                continue
            buf += ch
            i += 1
        segments.append((op, buf))
        if not found:
            return None
        # Drop empty segments produced by a trailing/leading separator.
        return [(o, s) for (o, s) in segments if s.strip()]

    # ── Expansion & assignment ───────────────────────────────────────

    _ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")

    @staticmethod
    def _word_end(text: str, i: int, group: bool = False) -> int:
        """Index just past the shell word starting at ``i``: quotes, backticks and ``$( )`` keep their spaces.

        With ``group`` the scan stops where the construct opened at ``i`` closes, even if the word goes on.
        """
        closers: list[str] = []
        while i < len(text):
            ch, top = text[i], closers[-1] if closers else ""
            if ch == "\\" and top != "'":
                i += 2
                continue
            if ch == top:
                closers.pop()
                if group and not closers:
                    return i + 1
            elif top == "'":
                pass
            elif text.startswith("$(", i):
                closers.append(")")
                i += 1
            elif ch == '"' or (top != '"' and ch in "'`("):
                closers.append(")" if ch == "(" else ch)
            elif not closers and ch.isspace():
                break
            i += 1
        return min(i, len(text))

    def _parse_assignment(self, line: str):
        """Peel leading ``VAR=value`` words off a command line.

        Returns ``(name_value_pairs, remainder)`` when the line begins with at least one assignment, else ``None``.
        Values stay as typed (quotes and substitutions intact) and so does the remainder, so both expand as in bash.
        """
        pairs: list[tuple[str, str]] = []
        i = 0
        while i < len(line):
            end = self._word_end(line, i)
            word = line[i:end]
            if not self._ASSIGN_RE.match(word):
                break
            pairs.append(tuple(word.split("=", 1)))
            i = end
            while i < len(line) and line[i].isspace():
                i += 1
        return (pairs, line[i:]) if pairs else None

    def _assignment_value(self, raw: str) -> str:
        """Quote removal and expansion for the right-hand side of ``VAR=value`` (no globbing or word splitting)."""
        def expand(text: str, quoted: bool = False) -> str:
            return self._expand_vars(self._expand_command_subst(self._expand_arith(text), quoted))

        out, plain, i = [], 0, 0
        while i < len(raw):
            ch = raw[i]
            if raw.startswith("$(", i) or ch == "`":
                i = self._word_end(raw, i if ch == "`" else i + 1, group=True)
                continue
            if ch in "'\"":
                end = self._word_end(raw, i)
                close = i + 1
                while close < end and raw[close] != ch:
                    close = self._word_end(raw, close + 1, group=True) if raw.startswith("$(", close) else close + 1
                out.append(expand(self._expand_tilde(raw[plain:i])))
                out.append(raw[i + 1:close] if ch == "'" else expand(raw[i + 1:close], True))
                i = plain = close + 1
                continue
            i += 1
        out.append(expand(self._expand_tilde(raw[plain:])))
        return bounded("".join(out))

    def _expand(self, line: str) -> str:
        """Perform the common word expansions on a command line.

        Order mirrors bash: command substitution (`$(...)` / backticks) first,
        then parameter expansion (`$VAR`, `${VAR}`), then tilde, then globbing.
        Expansions inside single quotes are left literal.
        """
        line = self._expand_braces(line)
        line = self._expand_arith(line)
        line = self._expand_command_subst(line, protect=True)
        line = self._expand_vars(line, protect=True)
        line = self._expand_tilde(line)
        line = self._expand_globs(line)
        return line

    @staticmethod
    def _brace_words(word: str) -> list[str]:
        """bash brace expansion of ONE word: a{b,c}d, {1..5}, {a..e}, {01..10}, nested braces."""
        i = word.find("{")
        while i != -1:
            depth, j, commas = 0, i, []
            while j < len(word):
                if word[j] == "{":
                    depth += 1
                elif word[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                elif word[j] == "," and depth == 1:
                    commas.append(j)
                j += 1
            if depth != 0:
                return [word]
            body = word[i + 1:j]
            pre, post = word[:i], word[j + 1:]
            seq = re.fullmatch(r"(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.(-?\d+))?", body)
            if commas:
                cuts = [i] + commas + [j]
                parts = [word[cuts[k] + 1:cuts[k + 1]] for k in range(len(cuts) - 1)]
            elif seq:
                a, b, st_ = seq.group(1), seq.group(2), int(seq.group(3) or 1) or 1
                if a.lstrip("-").isdigit() and b.lstrip("-").isdigit():
                    lo, hi = int(a), int(b)
                    width = max(len(a), len(b)) if (a.startswith("0") and len(a) > 1) or (b.startswith("0") and len(b) > 1) else 0
                    rng = range(lo, hi + 1, abs(st_)) if lo <= hi else range(lo, hi - 1, -abs(st_))
                    if len(rng) > MAX_ITEMS or width > MAX_FIELD_WIDTH:
                        raise ShellLimit("bash: brace expansion: range is too large")
                    parts = [str(x).zfill(width) for x in rng]
                elif len(a) == 1 and len(b) == 1 and a.isalpha() and b.isalpha():
                    lo, hi = ord(a), ord(b)
                    rng = range(lo, hi + 1, st_) if lo <= hi else range(lo, hi - 1, -st_)
                    parts = [chr(x) for x in rng]
                else:
                    return [word]
            else:
                i = word.find("{", i + 1)
                continue
            out: list[str] = []
            size = 0
            for part in parts:
                more = RHELShell._brace_words(pre + part + post)
                size += sum(len(w) + 1 for w in more)
                if size > MAX_EXPANSION * 4:
                    raise ShellLimit("bash: brace expansion: range is too large")
                out.extend(more)
            return out
        return [word]

    def _expand_braces(self, line: str) -> str:
        if "{" not in line or "}" not in line:
            return line
        if "${" in line and not re.search(r"(?<!\$)\{[^{}$]*(,|\.\.)[^{}]*\}", line):
            return line
        out, buf, quote = [], "", ""
        words: list[str] = []
        i = 0
        # split on unquoted whitespace while keeping the original spacing of words that need no expansion
        tokens = re.findall(r"""(?:[^\s'"]|'[^']*'|"[^"]*")+|\s+""", line)
        for t in tokens:
            if t.isspace() or "{" not in t or "'" in t or '"' in t or t.startswith("${") or "${" in t or "$(" in t or ("," not in t and ".." not in t):
                words.append(t)
            else:
                words.append(" ".join(self._brace_words(t)))
        _ = (out, buf, quote, i)
        return "".join(words)

    _ARITH_RE = re.compile(r"\$\(\(([^()]*(?:\([^()]*\)[^()]*)*)\)\)")

    def _expand_arith(self, line: str) -> str:
        if "$((" not in line:
            return line

        # nothing inside single quotes is expanded; a ' inside double quotes is an ordinary character
        literal = [q.span() for q in re.finditer(r"""\\.|"(?:\\.|[^"\\])*"|('[^']*')""", line) if q.group(1)]

        def ev(m):
            if any(start < m.start() < end for start, end in literal):
                return m.group(0)
            expr = m.group(1)
            try:
                return str(value_of(self.state.env, expr))
            except ZeroDivisionError:
                self.state.last_exit_code = 1
                return "bash: division by 0 (error token is \"0\")"
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                return "0"
        return self._ARITH_RE.sub(ev, line)

    @staticmethod
    def _shield(value: str, double: bool) -> str:
        """Expanded text is data: escape what the later passes (pipes, redirections, quote removal) would read as syntax."""
        if double:
            return value.replace("\\", "\\\\").replace('"', '\\"')
        return re.sub(r"""([\\|&;<>()'"`$#~])""", r"\\\1", value)

    def _expand_command_subst(self, line: str, inside_double: bool = False, protect: bool = False) -> str:
        """Resolve ``$(cmd)`` and ``` `cmd` ``` by running the inner command."""
        if "$(" not in line and "`" not in line:
            return line

        def run_inner(inner: str) -> str:
            out = str(self.run(inner.strip()))
            if not double:  # unquoted: word splitting collapses whitespace and newlines
                out = " ".join(out.split())
                return bounded(self._shield(out, False) if protect else out)
            out = out.rstrip("\n")
            if not inside_double:  # the quotes are still on the line, so the text must not be able to close them
                out = out.replace("\\", "\\\\").replace('"', '\\"')
            return bounded(out)

        # One quote-aware scan: nothing inside single quotes runs; a ' inside double quotes is an ordinary character.
        out = ""
        i = 0
        n = len(line)
        double = inside_double
        while i < n:
            if line[i] == "\\" and i + 1 < n:
                out += line[i:i + 2]
                i += 2
                continue
            if line[i] == '"':
                double = not double
            if line[i] == "'" and not double:
                j = line.find("'", i + 1)
                if j == -1:
                    out += line[i:]
                    break
                out += line[i:j + 1]
                i = j + 1
                continue
            if line[i:i + 2] == "$(":
                depth = 1
                j = i + 2
                while j < n and depth:
                    if line[j] == "(":
                        depth += 1
                    elif line[j] == ")":
                        depth -= 1
                    if depth == 0:
                        break
                    j += 1
                inner = line[i + 2:j]
                out = bounded(out + run_inner(inner))
                i = j + 1
                continue
            if line[i] == "`":  # backtick form (no nesting)
                j = line.find("`", i + 1)
                if j != -1:
                    out = bounded(out + run_inner(line[i + 1:j]))
                    i = j + 1
                    continue
            out += line[i]
            i += 1
        return out

    def _expand_vars(self, line: str, protect: bool = False) -> str:
        """Substitute ``$VAR`` / ``${VAR}`` from the environment.

        Single-quoted spans are preserved literally; everything else (including
        double-quoted spans, as in a real shell) is expanded. Unset variables
        expand to the empty string.
        """
        if "$" not in line:
            return line
        env = self.state.env
        # Provide a couple of dynamic specials the sim can answer.
        specials = {
            "HOME": self.state.users.get(self.state.current_user).home
            if self.state.current_user in self.state.users else "/root",
            "USER": self.state.current_user,
            "UID": str(self.state.users[self.state.current_user].uid)
            if self.state.current_user in self.state.users else "0",
            "PWD": self.state.cwd,
            "HOSTNAME": self.state.hostname,
            "?": str(self.state.last_exit_code or 0),
        }

        def lookup(name: str) -> str:
            if name in env:
                return env[name]
            return specials.get(name, "")

        out = ""
        i = 0
        n = len(line)
        double = False

        def put(value: str) -> str:
            return self._shield(value, double) if protect else value

        while i < n:
            ch = line[i]
            if ch == "\\" and i + 1 < n:
                out += line[i:i + 2]  # \$ \' \" stay escaped for the later shlex pass
                i += 2
                continue
            if ch == '"':
                double = not double
            if ch == "'" and not double:
                j = line.find("'", i + 1)
                if j == -1:
                    out += line[i:]
                    break
                out += line[i:j + 1]
                i = j + 1
                continue
            if ch == "$" and i + 1 < n:
                nxt = line[i + 1]
                if nxt == "{":
                    j = line.find("}", i + 2)
                    if j != -1:
                        body = line[i + 2:j]
                        pm = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)(:?)([-+=])(.*)", body)
                        trim = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)(##|#|%%|%)(.*)", body)
                        if trim:
                            name, op, glob_ = trim.groups()
                            out = bounded(out + put(_trimmed(lookup(name), op, glob_)))
                        elif body.startswith("#") and len(body) > 1:
                            out = bounded(out + str(len(lookup(body[1:]))))
                        elif pm:
                            name, colon, op, word = pm.groups()
                            val = lookup(name)
                            unset = (val == "") if colon else (name not in env and name not in specials)
                            # The word is command text (its quotes are syntax); only the variable's value is data.
                            if op in ("-", "="):
                                if unset and op == "=":
                                    env[name] = word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "'\"" else word
                                val = word if unset else put(val)
                            else:  # ${VAR:+word}: word only when VAR is set (and non-empty with the colon form)
                                val = "" if unset else word
                            out = bounded(out + val)
                        else:
                            out = bounded(out + put(lookup(body)))
                        i = j + 1
                        continue
                if nxt == "?":
                    out += lookup("?")
                    i += 2
                    continue
                if (nxt.isdigit() or nxt in "#@*") and nxt in env:  # set inside scripts and functions
                    out = bounded(out + put(env[nxt]))
                    i += 2
                    continue
                # in a script an argument that was not given is empty (and $# is 0), as in bash
                if (nxt in "123456789#@*") and getattr(self, "_script_depth", 0):
                    out = bounded(out + ("0" if nxt == "#" else ""))
                    i += 2
                    continue
                m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", line[i + 1:])
                if m:
                    out = bounded(out + put(lookup(m.group(0))))
                    i += 1 + m.end()
                    continue
            out += ch
            i += 1
        return out

    def _expand_tilde(self, line: str) -> str:
        """Expand a leading ``~`` in each unquoted word to the user's home."""
        home = (self.state.users.get(self.state.current_user).home
                if self.state.current_user in self.state.users else "/root")
        if "~" not in line:
            return line

        def expand(m):
            if m.group("quoted"):
                return m.group(0)
            return m.group("before") + shlex.quote(home)

        return re.sub(r"""(?P<quoted>'[^']*'|"(?:\\.|[^"\\])*"|\\.)|(?P<before>(?:^|(?<=[\s=<>])))~(?=/|\s|$|[<>;|&])""",
                      expand, line)

    def _expand_globs(self, line: str) -> str:
        """Expand ``*`` / ``?`` / ``[...]`` patterns against the VFS.

        A word with no matches is left unchanged (bash's default nullglob-off behaviour). Quoted words are never
        expanded, and everything that is not a glob word (pipes, redirections, `&&`, quoted arguments) is passed through
        untouched: re-quoting the whole line used to turn an unquoted `|` into the literal word '|' whenever any
        argument contained a `[`, `*` or `?`, breaking `grep 'a[0-9]' f | wc -l`.
        """
        if not any(c in line for c in "*?["):
            return line
        out: list[str] = []
        i, n = 0, len(line)
        while i < n:
            if line[i].isspace():
                out.append(line[i])
                i += 1
                continue
            j, quote, has_quote = i, "", False
            while j < n:
                ch = line[j]
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in ("'", '"'):
                    quote, has_quote = ch, True
                elif ch.isspace():
                    break
                j += 1
            word = line[i:j]
            if not has_quote and any(c in word for c in "*?[") and not any(c in word for c in "|;&<>()$`"):
                matches = self._glob_vfs(word)
                if matches:
                    word = " ".join(shlex.quote(m) for m in matches)
            out.append(word)
            i = j
        return "".join(out)

    @staticmethod
    def _quoted_token_flags(line: str, tokens: list[str]) -> list[bool]:
        """Best-effort: mark tokens that appeared inside quotes in the raw line."""
        flags = [False] * len(tokens)
        # Find quoted spans and, for each, flag any token whose text sat inside.
        spans: list[tuple[int, int]] = []
        i = 0
        n = len(line)
        while i < n:
            if line[i] in ("'", '"'):
                q = line[i]
                j = line.find(q, i + 1)
                if j == -1:
                    break
                spans.append((i, j))
                i = j + 1
            else:
                i += 1
        for k, tok in enumerate(tokens):
            for s, e in spans:
                if line[s + 1:e] and tok in line[s + 1:e]:
                    flags[k] = True
                    break
        return flags

    def _glob_vfs(self, pattern: str) -> list[str]:
        """Return VFS paths matching a shell glob, preserving relative form."""
        import fnmatch

        base = self.state.resolve_path(pattern)
        # Split the pattern into a fixed directory prefix and a wildcard tail so
        # `/etc/*.conf` lists only /etc's direct children.
        ap_pattern = base
        parent = ap_pattern.rsplit("/", 1)[0] or "/"
        candidates: set[str] = set()
        # Direct children of the parent dir (files and dirs).
        entries = self.state.list_dir(parent) or []
        for name in entries:
            full = (parent.rstrip("/") + "/" + name) if parent != "/" else "/" + name
            if fnmatch.fnmatch(full, ap_pattern):
                candidates.add(full)
        # Also match any VFS path directly (covers implicit dirs).
        for path in self.state.vfs:
            if fnmatch.fnmatch(path, ap_pattern):
                candidates.add(path)
        if not candidates:
            return []
        results = sorted(candidates)
        # If the original pattern was relative, present matches relative to cwd.
        if not pattern.startswith("/") and not pattern.startswith("~"):
            cwd = self.state.cwd.rstrip("/") + "/"
            rel = [r[len(cwd):] if r.startswith(cwd) else r for r in results]
            return rel
        return results

    def _handle_heredoc(self, block: str) -> str | None:
        """Resolve a single-shot heredoc block submitted with embedded newlines.

        Supports ``cmd ... << DELIM`` / ``<<- DELIM`` / ``<< 'DELIM'``. The body
        is the lines between the opening line and the terminating delimiter. For
        ``cat > file`` / ``cat >> file`` / ``tee file`` the body is written to the
        VFS; otherwise the body is fed to the command as stdin.
        """
        lines = block.split("\n")
        header = lines[0]
        m = re.search(r"<<-?\s*[\"']?([A-Za-z_][A-Za-z0-9_]*)[\"']?", header)
        if not m:
            return None
        delim = m.group(1)
        body_lines: list[str] = []
        terminated = False
        for ln in lines[1:]:
            if ln.strip() == delim:
                terminated = True
                break
            body_lines.append(ln)
        if not terminated:
            return None
        body = "\n".join(body_lines)
        if body and not body.endswith("\n"):
            body += "\n"
        # Command portion is the header with the `<< DELIM` operator removed.
        cmd_part = header[: m.start()].strip()
        cmd, redirect = self._extract_redirect(cmd_part)
        try:
            tokens = shlex.split(cmd)
        except ValueError:
            tokens = cmd.split()
        base = tokens[0] if tokens else ""
        # `cat`/`tee` with a redirect (or `tee file`) writes the body to a file.
        target = redirect.get("stdout") if redirect else None
        append = bool(redirect and redirect.get("append"))
        if base == "tee" and len(tokens) > 1:
            target = tokens[1]
            append = "-a" in tokens
        if base in ("cat", "tee") and target:
            self.state.write_file(target, body, append=append)
            self.state.last_exit_code = 0
            return ""
        if base in ("cat", "tee", ""):
            # No file target: echo the body back (cat <<EOF without redirect).
            self.state.last_exit_code = 0
            return body.rstrip("\n")
        # Otherwise run the command with the heredoc body as stdin.
        return self.run_with_stdin(cmd_part, body)

    def run_with_stdin(self, line: str, stdin: str | None) -> str:
        """Run a single command stage with optional piped stdin."""
        prev = getattr(self, "_stdin", None)
        self._stdin = stdin
        try:
            return self.run(line)
        finally:
            self._stdin = prev

    def _stdin_lines(self) -> list[str] | None:
        data = getattr(self, "_stdin", None)
        if data is None:
            return None
        return data.splitlines()

    def _extract_input(self, line: str) -> tuple[str, str | None, str]:
        """Split an unquoted `< file` or `<<< word` off a command: (command, stdin or None, error)."""
        quote, i = "", 0
        while i < len(line):
            ch = line[i]
            if ch == "\\" and quote != "'":
                i += 2
                continue
            if quote:
                quote = "" if ch == quote else quote
            elif ch in "'\"":
                quote = ch
            elif ch == "<":
                here = line.startswith("<<<", i)
                if not here and line[i:i + 2] in ("<<", "<("):
                    return line, None, ""
                m = re.match(r"""\s*("[^"]*"|'[^']*'|[^\s<>|]+)""", line[i + (3 if here else 1):])
                if not m:
                    return line, None, "bash: syntax error near unexpected token `newline'"
                word = m.group(1)
                rest = (line[:i] + line[i + (3 if here else 1) + m.end():]).strip()
                word = word[1:-1] if word[:1] in "'\"" else word
                if here:
                    return rest, word + "\n", ""
                content = self.state.read_file(word)
                if content is None:
                    return line, None, f"bash: {word}: No such file or directory"
                return rest, content, ""
            i += 1
        return line, None, ""

    def _extract_redirect(self, line: str) -> tuple[str, dict | None]:
        """Split trailing redirection operators off a command line.

        Recognizes ``> f``, ``>> f``, ``2> f``, ``2>> f`` and ``2>&1``. Returns
        the command text with redirects removed and a dict describing where
        stdout/stderr should go (or None when there is no redirection).
        """
        if ">" not in line:
            return line, None
        redirect: dict = {"stdout": None, "stderr": None, "append": False,
                          "stderr_append": False, "merge": False, "raw": line}
        kept, quote, i, n, found, word_start = [], "", 0, len(line), False, 0
        while i < n:
            ch = line[i]
            if ch == "\\" and quote != "'":
                kept.append(line[i:i + 2])
                i += 2
                continue
            if quote:
                quote = "" if ch == quote else quote
            elif ch in "'\"`":
                quote = ch
            elif ch.isspace():
                word_start = len(kept) + 1
            elif ch == ">" or (ch == "&" and line[i + 1:i + 2] == ">"):
                both = ch == "&"
                i += 1 if both else 0
                append = line[i + 1:i + 2] == ">"
                i += 2 if append else 1
                fd = "".join(kept[word_start:])
                if fd in ("1", "2"):
                    del kept[word_start:]                      # `2>` and `1>`: the digit belongs to the operator
                if line[i:i + 1] == "&":                       # `2>&1`, `>&2`
                    target = line[i + 1:i + 2]
                    i += 2
                    found = True                               # `>&2`: still printed on the terminal
                    if fd == "2" and target == "1":
                        redirect["merge"] = True
                    continue
                m = re.compile(r"""\|?\s*((?:"(?:\\.|[^"\\])*"|'[^']*'|\\.|[^\s<>|&;'"\\])+)""").match(line, i)
                if not m:
                    return line, None
                i = m.end()
                try:
                    target = "".join(shlex.split(m.group(1)))
                except ValueError:
                    return line, None
                if fd == "2" and not both:
                    redirect["stderr"], redirect["stderr_append"] = target, append
                else:
                    redirect["stdout"], redirect["append"] = target, append
                    redirect["merge"] = redirect["merge"] or both
                found = True
                word_start = len(kept)
                continue
            kept.append(ch)
            i += 1
        if not found:
            return line, None
        return "".join(kept).strip(), redirect

    @staticmethod
    def _looks_like_stderr(out: str) -> bool:
        """Heuristic: does this output represent an error (stderr)?

        Used so `2> file` captures error text while `> file` captures normal
        output. We can't truly split streams in the sim, so we match the common
        ``cmd: ... No such file`` / permission / invalid-argument shapes plus the
        bash-level prefixes.
        """
        if not out:
            return False
        if getattr(out, "code", 0) not in (0, None):
            return True  # lw_core.CmdOut: the command reported failure, its text is stderr
        first = out.splitlines()[0]
        if first.startswith("bash:") or first.startswith("-bash:"):
            return True
        markers = (
            "No such file or directory", "Permission denied", "command not found",
            "cannot stat", "cannot access", "cannot open", "cannot remove",
            "Invalid regular expression", "No such device", "not found",
            "is a directory", "missing operand", "Operation not permitted",
        )
        # A leading "<cmd>: <message>" line that carries one of these markers.
        if re.match(r"^[\w./-]+:\s", first) and any(m in out for m in markers):
            return True
        return False

    def _apply_redirect(self, out: str, redirect: dict | None) -> str:
        """Route command output to the VFS per the parsed redirection."""
        if not redirect:
            return out
        out = out or ""
        if out.startswith("tar: Removing leading") and not redirect.get("merge"):
            # A warning on stderr beside a command that succeeded: each stream goes its own way.
            warning, _, rest = out.partition("\n")
            if redirect.get("stderr") is not None:
                if redirect["stderr"] != "/dev/null":
                    self._redirect_write(redirect["stderr"], warning + "\n", redirect.get("stderr_append", False))
                warning = ""
            if redirect.get("stdout") is not None:
                rest = self._apply_redirect(rest, {**redirect, "stderr": None})
            return "\n".join(part for part in (warning, rest) if part)
        is_err = self._looks_like_stderr(out)
        payload = out if out.endswith("\n") or out == "" else out + "\n"

        # Writing to a SCSI host scan node triggers a bus rescan, revealing any
        # disk that was provisioned but not yet visible to the kernel.
        target = redirect.get("stdout") or redirect.get("stderr") or ""
        if "/sys/class/scsi_host/" in target and target.endswith("/scan"):
            self.state.reveal_hidden_disks()
            self.state.reveal_bridge_nic()
            return ""
        # Writing to a device's own rescan node picks up a disk grown in the hypervisor.
        if target.startswith("/sys/") and target.endswith("/device/rescan"):
            self.state.reveal_hidden_disks()
            return ""
        # A PCI rescan likewise surfaces a hot-added NIC for cross-tech scenarios.
        if "/sys/bus/pci/rescan" in target:
            self.state.reveal_bridge_nic()
            self.state.reveal_hidden_disks()
            return ""

        # /dev/null swallows what is sent to it (never stored as a file with content).
        if redirect.get("stdout") == "/dev/null":
            return "" if (redirect.get("merge") or not is_err) else out
        if redirect.get("stderr") == "/dev/null" and is_err:
            return ""

        # 2>&1 with a stdout target sends everything to the stdout file.
        if redirect.get("merge") and redirect.get("stdout"):
            return self._redirect_write(redirect["stdout"], payload, redirect.get("append", False))

        if redirect.get("stderr") is not None and is_err:
            return self._redirect_write(redirect["stderr"], payload, redirect.get("stderr_append", False))

        if redirect.get("stdout") is not None:
            if is_err and not redirect.get("merge"):
                # stderr is not captured by `>`; surface it on the terminal.
                return out
            return self._redirect_write(redirect["stdout"], payload, redirect.get("append", False))

        if redirect.get("stderr") is not None:
            # `2> file` on a successful command: nothing to write, swallow stdout? No —
            # stdout still goes to the terminal.
            return out

        return out

    def _redirect_write(self, target: str, payload: str, append: bool) -> str:
        """Write redirected output; Linux-lab sessions enforce write permission and keep owner/ACL inheritance."""
        gate = getattr(self, "_write_gate", None)
        snap = None
        if gate is not None:
            err, snap = gate(target)
            if err:
                self.state.last_exit_code = 1
                return err
        if payload and not target.startswith(("/dev/", "/proc/", "/sys/")) and svc_runtime.applies(self.state)                 and svc_runtime.free_kb(self.state, target) <= 0:
            self.state.last_exit_code = 1
            return "bash: echo: write error: No space left on device"
        self.state.write_file(target, payload, append=append)
        if target.startswith("/proc/sys/"):
            key = self.state.resolve_path(target)[len("/proc/sys/"):].replace("/", ".")
            self._sysctl_store()[key] = payload.strip()
        after = getattr(self, "_after_write", None)
        if after is not None:
            after(target, snap)
        return ""

    def create_stream_handler(self):
        shell = self

        def handler(line: str):
            out = shell.run(line)
            if not out:
                return out
            from .shell import StreamedCommandResult
            if isinstance(out, StreamedCommandResult):
                return out
            cmd = (line or "").strip().split()[:1]
            name = (cmd[0] if cmd else "").rsplit("/", 1)[-1]
            if name in ("ping", "ping6"):
                # Real ping defaults to 1s between ICMP replies.
                return StreamedCommandResult(lines=str(out).split("\n"), delay_s=1.0)
            if name in ("traceroute", "tracepath"):
                return StreamedCommandResult(lines=str(out).split("\n"), delay_s=0.45)
            # Follow-mode tools: stream line-by-line instead of dumping the blob.
            follow = any(
                tok in ("-f", "--follow", "-w", "--follow=name", "--follow=descriptor")
                for tok in (line or "").split()
            )
            if follow and name in ("tail", "journalctl", "dmesg", "kubectl"):
                return StreamedCommandResult(lines=str(out).split("\n"), delay_s=0.35)
            if name == "top" or (name == "watch" and len((line or "").split()) > 1):
                return StreamedCommandResult(lines=str(out).split("\n"), delay_s=0.5)
            return out

        return handler

    # ── Commands ─────────────────────────────────────────────────────

    def _cmd_pwd(self, p: list[str]) -> str:
        return self.state.cwd

    def _cmd_cd(self, p: list[str]) -> str:
        st = self.state
        home = st.users[st.current_user].home if st.current_user in st.users else "/root"
        args = [a for a in p[1:] if a not in ("-L", "-P", "--")]
        if len(args) > 1:
            self.state.last_exit_code = 1
            return "bash: cd: too many arguments"
        target = args[0] if args else home
        shown = ""
        if target == "-":
            target = st.env.get("OLDPWD") or ""
            if not target:
                self.state.last_exit_code = 1
                return "bash: cd: OLDPWD not set"
            shown = target
        if target == "~":
            target = home
        elif target.startswith("~/"):
            target = home + target[1:]
        ap = st.resolve_path(target)
        if ap == "/root" and st.current_user != "root":
            self.state.last_exit_code = 1
            return f"bash: cd: {target}: Permission denied"
        node_ = st.vfs.get(ap)
        if isinstance(node_, dict) and node_.get("type") == "file":
            self.state.last_exit_code = 1
            return f"bash: cd: {target}: Not a directory"
        if ap not in ("/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/media", "/mnt", "/opt", "/proc", "/root", "/run", "/sbin",
                      "/srv", "/sys", "/tmp", "/usr", "/var") and not st.is_dir(ap):
            self.state.last_exit_code = 1
            return f"bash: cd: {target}: No such file or directory"
        st.env["OLDPWD"] = st.cwd
        st.cwd = ap
        st.env["PWD"] = ap
        return shown

    @staticmethod
    def _mode_symbolic(octal: str) -> str:
        """Render an octal mode string ("644", "0755") as rwx (e.g. rw-r--r--)."""
        digits = octal.lstrip("0") or "0"
        digits = digits[-3:].rjust(3, "0")
        bits = {"0": "---", "1": "--x", "2": "-w-", "3": "-wx",
                "4": "r--", "5": "r-x", "6": "rw-", "7": "rwx"}
        return "".join(bits.get(d, "---") for d in digits)

    def _cmd_ls(self, p: list[str]) -> str:
        p = self._short_form(p, {"all": "-a", "almost-all": "-A", "directory": "-d", "numeric-uid-gid": "-n", "human-readable": "-h"})
        opt = "".join(a[1:] for a in p[1:] if a.startswith("-") and len(a) > 1)
        numeric = "n" in opt and not any(a.startswith("--") for a in p[1:])    # -n: long listing with id numbers
        long_fmt = "l" in opt or numeric
        show_all = "a" in opt
        one_per_line = "1" in opt
        paths = [a for a in p[1:] if not a.startswith("-")]
        if "d" in opt:  # the names themselves, never what is in them
            shown = []
            for one in paths or ["."]:
                at = self.state.resolve_path(one)
                if at not in self.state.vfs and not self.state.is_dir(at):
                    self.state.last_exit_code = 2
                    shown.append(f"ls: cannot access '{one}': No such file or directory")
                else:
                    shown.append(self._ls_long_line(at, one, numeric) if long_fmt else one)
            return ("\n" if long_fmt or one_per_line else "  ").join(shown)
        if len(paths) > 1:
            blocks = []
            failed = 0
            for one in paths:
                out = self._cmd_ls([a for a in p if a.startswith("-") or a == p[0]] + [one])
                if self.state.list_dir(one) is not None:
                    out = f"{one}:\n{out}"
                elif self.state.read_file(one) is None:
                    failed = 2
                blocks.append(out)
            self.state.last_exit_code = failed
            return "\n\n".join(blocks)
        path = paths[0] if paths else self.state.cwd
        entries = self.state.list_dir(path)
        named = self.state.vfs.get(self.state.resolve_path(path))
        if long_fmt and isinstance(named, dict) and named.get("type") == "symlink" and not path.endswith("/"):
            return self._ls_long_line(self.state.resolve_path(path), path, numeric)
        if entries is None:
            content = self.state.read_file(self.state.resolve_path(path))
            if content is not None:
                # `ls -l FILE` shows the file's own long-format line, not its path.
                if long_fmt:
                    return self._ls_long_line(self.state.resolve_path(path),
                                              path.rstrip("/").split("/")[-1] or path, numeric)
                return path
            self.state.last_exit_code = 2
            return f"ls: cannot access '{path}': No such file or directory"
        if not show_all and "A" not in opt:
            entries = [e for e in entries if not e.startswith(".")]
        if "t" in opt:  # newest first
            entries.sort(key=lambda e: -self.state.file_mtime(self.state.resolve_path(path.rstrip("/") + "/" + e)))
        if "r" in opt:
            entries.reverse()
        # -a/-A prepends the . and .. dot entries as real ls does.
        if show_all:
            entries = [".", ".."] + entries
        if not long_fmt:
            if one_per_line:
                return "\n".join(entries) if entries else ""
            return "  ".join(entries) if entries else ""
        lines = ["total " + str(max(0, len(entries) * 4))]
        for name in entries:
            if name in (".", ".."):
                who = "0    0   " if numeric else "root root"
                here = self.state.resolve_path(path.rstrip("/") + "/" + name)
                lines.append(f"drwxr-xr-x 2 {who} 4096 {self._ls_date(here)} {name}")
                continue
            fp = self.state.resolve_path(path.rstrip("/") + "/" + name)
            lines.append(self._ls_long_line(fp, name, numeric))
        return "\n".join(lines)

    def _ls_date(self, path: str) -> str:
        """GNU ls: month, day and time for the last six months, month, day and year before that."""
        when, now = self.state.file_mtime(path), time.time()
        t = time.gmtime(when)
        recent = now - 182 * 86400 < when <= now + 3600
        return time.strftime("%b ", t) + f"{t.tm_mday:>2} " + (time.strftime("%H:%M", t) if recent else f" {t.tm_year}")

    def _id_number(self, table: str, name: str) -> str:
        for line in (self.state.read_file(table) or "").splitlines():
            fields = line.split(":")
            if len(fields) > 2 and fields[0] == name:
                return fields[2]
        return "0" if name == "root" else name

    def _ls_long_line(self, fp: str, name: str, numeric: bool = False) -> str:
        node = self.state.vfs.get(fp, {})
        is_dir = self.state.is_dir(fp)
        mode = node.get("mode", "755" if is_dir else "644") if isinstance(node, dict) else ("755" if is_dir else "644")
        owner = node.get("owner", "root") if isinstance(node, dict) else "root"
        group = node.get("group", owner) if isinstance(node, dict) else "root"
        if numeric:
            owner, group = self._id_number("/etc/passwd", owner), self._id_number("/etc/group", group)
        content = node.get("content", "") if isinstance(node, dict) else ""
        size = 4096 if is_dir else len(content)
        ftype = "d" if is_dir else "-"
        links = 1
        if isinstance(node, dict) and node.get("type") == "symlink":
            return (f"lrwxrwxrwx 1 {owner} {group} {len(node['target']):>6} {self._ls_date(fp)} "
                    f"{name} -> {node['target']}")
        if is_dir:  # itself, its entry in the parent, and one ".." per subdirectory
            below = self.state.list_dir(fp) or []
            links = 2 + sum(self.state.is_dir(fp.rstrip("/") + "/" + entry) for entry in below)
        return f"{ftype}{self._mode_symbolic(mode)} {links} {owner} {group} {size:>6} {self._ls_date(fp)} {name}"

    def _cmd_cat(self, p: list[str]) -> str:
        files = [f for f in p[1:] if f != "-" and not f.startswith("-")]
        if not files and getattr(self, "_stdin", None) is not None:  # `cmd | more`, `cmd | less`
            return self._stdin.rstrip("\n")
        if len(p) < 2:
            return "cat: missing file operand"
        out = []
        for f in p[1:]:
            if f.startswith("-"):
                continue
            content = self.state.read_file(f)
            if content is None:
                return f"cat: {f}: No such file or directory"
            out.append(content.rstrip("\n"))
        return "\n".join(out)

    def _cmd_echo(self, p: list[str]) -> str:
        # Redirection is handled centrally in run(); any ">" left here was quoted and is text.
        text = " ".join(p[1:])
        return text.strip('"').strip("'")

    def _cmd_mkdir(self, p: list[str]) -> str:
        names = [d for d in p[1:] if not d.startswith("-")]
        if not names:
            self.state.last_exit_code = 1
            return "mkdir: missing operand"
        parents = any(a == "--parents" or (a.startswith("-") and not a.startswith("--") and "p" in a) for a in p[1:])
        errors = []
        for d in names:
            path = self.state.resolve_path(d)
            if self.state.is_dir(path) or self.state.read_file(path) is not None:
                if not (parents and self.state.is_dir(path)):
                    errors.append(f"mkdir: cannot create directory '{d}': File exists")
                continue
            self.state._mkdir(path)
        if errors:
            self.state.last_exit_code = 1
        return "\n".join(errors)

    def _cmd_rm(self, p: list[str]) -> str:
        p = self._short_form(p, {"recursive": "-r", "force": "-f"})
        if len(p) < 2:
            return "rm: missing operand"
        recursive = any(a in ("-r", "-R", "-rf", "-fr", "-ra") or ("r" in a[1:] and a.startswith("-")) for a in p[1:] if a.startswith("-"))
        targets = [f for f in p[1:] if not f.startswith("-")]
        if not targets:
            return "rm: missing operand"
        force = any(a == "--force" or (a.startswith("-") and not a.startswith("--") and "f" in a) for a in p[1:])
        errors = []
        for f in targets:
            ap = self.state.resolve_path(f)
            if (self.state.vfs.get(ap) or {}).get("type") == "symlink" and not f.endswith("/"):
                del self.state.vfs[ap]
                continue
            if self.state.is_dir(ap) and not recursive:
                errors.append(f"rm: cannot remove '{f}': Is a directory")
                continue
            if not force and ap not in self.state.vfs and not self.state.is_dir(ap) and self.state.read_file(ap) is None:
                errors.append(f"rm: cannot remove '{f}': No such file or directory")
                continue
            self._remove_path(ap)
        if errors:
            self.state.last_exit_code = 1
        return "\n".join(errors)

    def _cmd_touch(self, p: list[str]) -> str:
        if len(p) < 2:
            return "touch: missing file operand"
        for f in p[1:]:
            if f.startswith("-"):
                continue
            if self.state.read_file(f) is None and not self.state.is_dir(self.state.resolve_path(f)):
                self.state.write_file(f, "")
            node = self.state.vfs.get(self.state.resolve_path(f))
            if isinstance(node, dict):
                node["mtime"] = time.time()
        return ""

    def _cmd_cp(self, p: list[str]) -> str:
        p = self._short_form(p, {"recursive": "-r", "archive": "-a"})
        recursive = any(a.startswith("-") and set(a[1:]) & set("rRa") for a in p[1:])
        args = [a for a in p[1:] if not a.startswith("-")]
        if len(args) < 2:
            return "cp: missing file operand"
        src, dst = args[0], args[-1]
        ok, err = self._copy_path(src, dst, recursive)
        return "" if ok else err

    def _copy_path(self, src: str, dst: str, recursive: bool) -> tuple[bool, str]:
        """Copy a file or (with recursive) a directory tree within the VFS."""
        src_ap = self.state.resolve_path(src)
        dst_ap = self.state.resolve_path(dst)
        if self.state.is_dir(src_ap):
            if not recursive:
                return False, f"cp: -r not specified; omitting directory '{src}'"
            # If dst is an existing directory, copy into it under the basename.
            if self.state.is_dir(dst_ap):
                dst_ap = dst_ap.rstrip("/") + "/" + src_ap.rstrip("/").split("/")[-1]
            self.state._mkdir(dst_ap)
            prefix = src_ap.rstrip("/") + "/"
            for path in sorted(self.state.vfs):
                if not path.startswith(prefix):
                    continue
                rel = path[len(prefix):]
                new_path = dst_ap.rstrip("/") + "/" + rel
                node = self.state.vfs.get(path)
                if isinstance(node, dict) and node.get("type") == "dir":
                    self.state._mkdir(new_path)
                else:
                    self.state.write_file(new_path, self.state.read_file(path) or "")
            return True, ""
        content = self.state.read_file(src_ap)
        if content is None:
            return False, f"cp: cannot stat '{src}': No such file or directory"
        # Copying a file onto a directory drops it inside the directory.
        if self.state.is_dir(dst_ap):
            dst_ap = dst_ap.rstrip("/") + "/" + src_ap.split("/")[-1]
        self.state.write_file(dst_ap, content)
        return True, ""

    def _cmd_mv(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if len(args) < 2:
            return "mv: missing file operand"
        src, dst = args[0], args[-1]
        # Atomic: only remove the source once the copy succeeds. A failed copy
        # must leave the source intact and surface the error (no concatenation).
        ok, err = self._copy_path(src, dst, recursive=True)
        if not ok:
            return err
        self._remove_path(self.state.resolve_path(src))
        return ""

    def _remove_path(self, ap: str) -> None:
        """Delete a VFS node and any descendants (for dirs)."""
        if ap in self.state.vfs:
            del self.state.vfs[ap]
        prefix = ap.rstrip("/") + "/"
        for path in [k for k in self.state.vfs if k.startswith(prefix)]:
            del self.state.vfs[path]

    def _cmd_whoami(self, p: list[str]) -> str:
        return self.state.current_user

    def _cmd_id(self, p: list[str]) -> str:
        # `id [OPTION]... [USER]` — operate on the named user if given, else the
        # current user. Look the user up in the real user table so a non-existent
        # name errors instead of silently falling back to the current user.
        args = [a for a in p[1:] if not a.startswith("-")]
        target = args[0] if args else self.state.current_user
        u = self.state.users.get(target)
        if not u:
            account = company_env.directory_user(getattr(self.state, "session_id", None), target)
            if account:
                return company_env.id_output(account, p[1:])
            self.state.last_exit_code = 1
            return f"id: '{target}': no such user"
        # Supplementary groups: any group whose member list includes this uid.
        supp = []
        for gname, gids in self.state.groups.items():
            if gname == u.username:
                continue
            if u.uid in gids[1:]:
                supp.append(gname)
        groups_str = f"{u.gid}({u.username})"
        for gname in supp:
            gid = self.state.groups.get(gname, [u.uid])[0]
            groups_str += f",{gid}({gname})"
        opts = [a for a in p[1:] if a.startswith("-")]
        if "-u" in opts:
            return str(u.uid)
        if "-g" in opts:
            return str(u.gid)
        if "-un" in opts or ("-u" in opts and "-n" in opts):
            return u.username
        if "-gn" in opts:
            return u.username
        return f"uid={u.uid}({u.username}) gid={u.gid}({u.username}) groups={groups_str}"

    def _cmd_groups(self, p: list[str]) -> str:
        target = p[1] if len(p) > 1 else self.state.current_user
        u = self.state.users.get(target)
        if not u:
            self.state.last_exit_code = 1
            return f"groups: '{target}': no such user"
        names = [u.username]
        for gname, gids in self.state.groups.items():
            if gname != u.username and u.uid in gids[1:]:
                names.append(gname)
        return f"{u.username} : {' '.join(names)}"

    def _cmd_hostname(self, p: list[str]) -> str:
        if len(p) > 1 and p[1] in ("-f", "--fqdn", "-A", "--all-fqdns"):
            return self.state.hostname + ".fixitlab.local"
        if len(p) > 1 and p[1] in ("-I", "--all-ip-addresses", "-i", "--ip-address"):
            # All non-loopback IPv4 addresses, space-separated, as real hostname -I.
            ips = []
            for name, data in self.state.network_ifs.items():
                if name == "lo":
                    continue
                for a in data.get("addrs", []):
                    ips.append(a.split("/")[0])
            return " ".join(ips)
        if len(p) > 1 and p[1] in ("-s", "--short"):
            return self.state.hostname.split(".")[0]
        if len(p) > 1 and p[1] in ("-d", "--domain"):
            return "fixitlab.local"
        if len(p) > 1 and not p[1].startswith("-"):
            self.state.hostname = p[1]
            self.state.env["HOSTNAME"] = p[1]
            return ""
        return self.state.hostname

    def _cmd_uname(self, p: list[str]) -> str:
        p = self._short_form(p, {"all": "-a", "kernel-name": "-s", "nodename": "-n", "kernel-release": "-r", "kernel-version": "-v", "machine": "-m", "processor": "-p", "hardware-platform": "-i", "operating-system": "-o"})
        flags = "".join(a.lstrip("-") for a in p[1:])
        unknown = next((c for c in flags if c not in "asnrvmpio"), None)
        if unknown:
            self.state.last_exit_code = 1
            return f"uname: invalid option -- '{unknown}'\nTry 'uname --help' for more information."
        parts = {"s": "Linux", "n": self.state.hostname, "r": self.state.kernel, "v": "#1 SMP PREEMPT_DYNAMIC Tue Nov 14 10:21:09 EST 2023",
                 "m": "x86_64", "p": "x86_64", "i": "x86_64", "o": "GNU/Linux"}
        if "a" in flags:
            return f"Linux {self.state.hostname} {self.state.kernel} {parts['v']} x86_64 x86_64 x86_64 GNU/Linux"
        picked = [parts[c] for c in "snrvmpio" if c in flags]
        return " ".join(picked) if picked else "Linux"

    def _cmd_useradd(self, p: list[str]) -> str:
        if len(p) < 2:
            self.state.last_exit_code = 2
            return ("Usage: useradd [options] LOGIN\n       useradd -D\n       useradd -D [options]\n\n"
                    "Options:\n  -d, --home-dir HOME_DIR       home directory of the new account\n"
                    "  -G, --groups GROUPS           list of supplementary groups of the new account\n"
                    "  -m, --create-home             create the user's home directory\n"
                    "  -s, --shell SHELL             login shell of the new account")
        home = None
        shell = "/bin/bash"
        name = p[-1]
        if name.startswith("-"):
            return "useradd: invalid user name"
        extra: list[str] = []
        i = 1
        while i < len(p) - 1:
            if p[i] in ("-G", "--groups", "-aG"):
                extra = [g for g in p[i + 1].split(",") if g]
                i += 1
            elif p[i] == "-m":
                home = f"/home/{name}"
            elif p[i] == "-s" and i + 1 < len(p):
                shell = p[i + 1]
                i += 1
            elif p[i] == "-d" and i + 1 < len(p):
                home = p[i + 1]
                i += 1
            i += 1
        if home is None and "-M" not in p and "-r" not in p:
            home = f"/home/{name}"
        for group in extra:
            if group not in self.state.groups:
                self.state.last_exit_code = 6
                return f"useradd: group '{group}' does not exist"
        ok, err = self.state.add_user(name, home=home, shell=shell)
        if not ok:
            self.state.last_exit_code = 1
            return err
        user = self.state.users[name]
        for group in extra:
            self.state.groups[group].append(user.uid)
        if extra:
            self.state.sync_passwd_files()
        if home and "-M" not in p and not self.state.is_dir(user.home):
            self.state._mkdir(user.home)
            self.state.vfs[user.home].update({"owner": name, "group": name, "mode": "700"})
        svc_runtime.note(self.state, "useradd", "useradd", f"new user: name={name}, UID={user.uid}, home={user.home}")
        return ""

    def _cmd_userdel(self, p: list[str]) -> str:
        if len(p) < 2:
            return "userdel: user '' does not exist"
        name = p[-1]
        if name not in self.state.users or name == "root":
            return f"userdel: user '{name}' does not exist"
        home = self.state.users[name].home
        del self.state.users[name]
        self.state.sync_passwd_files()
        if "-r" in p and home.startswith("/home/"):
            self._remove_path(home)
        svc_runtime.note(self.state, "userdel", "userdel", f"delete user '{name}'")
        return ""

    def _cmd_usermod(self, p: list[str]) -> str:
        if len(p) < 2:
            return "usermod: missing user"
        name = p[-1]
        if name not in self.state.users:
            self.state.last_exit_code = 1
            return f"usermod: user '{name}' does not exist"
        u = self.state.users[name]
        if "-s" in p:
            idx = p.index("-s")
            if idx + 1 < len(p):
                u.shell = p[idx + 1]
        if "-d" in p:
            idx = p.index("-d")
            if idx + 1 < len(p):
                u.home = p[idx + 1]
        if "-L" in p:
            u.locked = True
        if "-U" in p:
            u.locked = False
        # -aG group[,group] — append the user to supplementary groups so `id`
        # and `groups` reflect the membership.
        for flag in ("-aG", "-G"):
            if flag in p:
                idx = p.index(flag)
                if idx + 1 < len(p):
                    for gname in p[idx + 1].split(","):
                        gname = gname.strip()
                        if not gname:
                            continue
                        gids = self.state.groups.get(gname)
                        if gids is None:
                            self.state.last_exit_code = 6
                            return f"usermod: group '{gname}' does not exist"
                        if u.uid not in gids[1:]:
                            gids.append(u.uid)
        self.state.sync_passwd_files()
        return ""

    def _cmd_passwd(self, p: list[str]) -> str:
        flags = {a for a in p[1:] if a.startswith("-")}
        names = [a for a in p[1:] if not a.startswith("-")]
        user = names[0] if names else self.state.current_user

        def answer(text: str, code: int) -> str:
            self.state.last_exit_code = code
            return text

        if user not in self.state.users:
            return answer(f"passwd: Unknown user name '{user}'.", 252)
        if self.state.current_user != "root" and (flags or user != self.state.current_user):
            return answer("passwd: Only root can do that.", 1)
        account = self.state.users[user]
        if flags & {"-S", "--status"}:
            code, why = ("LK", "Password locked.") if account.locked else ("PS", "Password set, SHA512 crypt.")
            return answer(f"{user} {code} {time.strftime('%Y-%m-%d')} 0 99999 7 -1 ({why})", 0)
        if flags & {"-l", "--lock"}:
            account.locked = True
            self.state.sync_passwd_files()
            return answer(f"Locking password for user {user}.\npasswd: Success", 0)
        if flags & {"-u", "--unlock"}:
            account.locked = False
            self.state.sync_passwd_files()
            return answer(f"Unlocking password for user {user}.\npasswd: Success", 0)
        account.locked = False
        return answer(f"Changing password for user {user}.\nNew password: \nRetype new password: \n"
                      "passwd: all authentication tokens updated successfully.", 0)

    def _next_gid(self) -> int:
        taken = {g[0] for g in self.state.groups.values() if g} | {u.gid for u in self.state.users.values()}
        return max([999, *(g for g in taken if 1000 <= g < 60000)]) + 1

    def _cmd_groupadd(self, p: list[str]) -> str:
        gid = next((p[i + 1] for i, a in enumerate(p[:-1]) if a in ("-g", "--gid")), "")
        name = p[-1] if len(p) > 1 and not p[-1].startswith("-") else ""
        if not name:
            self.state.last_exit_code = 2
            return "Usage: groupadd [options] GROUP"
        if name in self.state.groups:
            self.state.last_exit_code = 9
            return f"groupadd: group '{name}' already exists"
        if gid.isdigit() and any(g and g[0] == int(gid) for g in self.state.groups.values()):
            self.state.last_exit_code = 4
            return f"groupadd: GID '{gid}' already exists"
        self.state.groups[name] = [int(gid) if gid.isdigit() else self._next_gid()]
        self.state.sync_passwd_files()
        return ""

    def _publish_workload(self, unit: str) -> None:
        """Cross-tech: publish a service's up/down state to the monitoring sim so a
        running workload shows as a Prometheus target (no-op for non-monitorable
        units / when the seam is unavailable)."""
        try:
            self.state.publish_workload_to_monitoring(unit)
        except Exception:
            pass

    def _cmd_systemctl(self, p: list[str]) -> str:
        # Separate options (--failed, --type=service, --no-pager, -a, …) from the
        # verb and unit so `systemctl --failed`, `systemctl list-units --failed`
        # and `systemctl status sshd.service` all parse the way systemd does.
        opts = [a for a in p[1:] if a.startswith("-")]
        words = [a for a in p[1:] if not a.startswith("-")]
        want_failed = "--failed" in opts
        # `-p/--property NAME` takes a value, so that NAME is an option argument
        # and not the unit — otherwise `systemctl show -p ActiveState nginx`
        # parses "ActiveState" as the unit and reports it as not found.
        show_props: list[str] = []
        for i, a in enumerate(p[1:]):
            if a in ("-p", "--property") and i + 2 <= len(p) - 1:
                value = p[i + 2]
                show_props.extend(x for x in value.split(",") if x)
                if value in words:
                    words.remove(value)
            elif a.startswith("--property="):
                show_props.extend(x for x in a.split("=", 1)[1].split(",") if x)
        action = words[0] if words else ""
        unit = words[1] if len(words) > 1 else ""
        if action == "edit":
            from .editor_mode import systemctl_edit
            return systemctl_edit(self, p)
        unit = unit.replace(".service", "").replace(".socket", "").replace(".target", "")

        # Cross-tech: a service an Ansible/AWX playbook just configured for this
        # session surfaces here (installed + registered), so `systemctl status/
        # is-active <svc>` reflects the playbook run — mirrors reveal_bridge_nic.
        try:
            self.state.reveal_ansible_services()
        except Exception:
            pass

        if action in ("emergency", "rescue"):
            self.state.emergency_mode = True
            engine = getattr(self, "_engine", None)
            if engine and engine.boot:
                engine.boot.phase = "emergency"
                engine.boot.logged_in = True
                engine.boot.username = "root"
            return (
                "You are in emergency mode. After logging in, type \"journalctl -xb\" to view\n"
                "system logs, \"systemctl reboot\" to reboot, or \"exit\" to continue bootup.\n"
                "Give root password for maintenance (or type Control-D to continue): "
            )

        # Actions that operate on the whole system (no unit) or that we resolve
        # before requiring a known unit.
        if action in ("", "list-units") or (not action and want_failed):
            want_all = any(o in ("-a", "--all") for o in opts)
            return self._systemctl_list_units(failed_only=want_failed, include_inactive=want_all)
        if action == "list-unit-files":
            return self._systemctl_list_unit_files()
        if action == "daemon-reload":
            return ""
        if action == "reboot":
            return self._cmd_reboot(p)
        if action == "status" and not unit:
            # Bare `systemctl status` shows a system overview, not an error.
            return self._systemctl_overview()

        svc = self.state.services.get(unit)
        if not svc:
            # Query verbs on an unknown unit behave like real systemd: they print
            # a status word and exit non-zero (so `|| echo` chains still fire),
            # rather than the hard "could not be found" error mutating verbs use.
            if action == "is-active":
                self.state.last_exit_code = 3
                return "" if {"--quiet", "-q"} & set(opts) else "inactive"
            if action == "is-enabled":
                self.state.last_exit_code = 1
                return f"Failed to get unit file state for {unit}.service: No such file or directory"
            if action == "is-failed":
                self.state.last_exit_code = 1
                return "inactive"
            if action == "status":
                self.state.last_exit_code = 4
                return f"Unit {unit}.service could not be found."
            if action == "cat":
                # A unit file can exist for a unit systemd has no service record
                # for (e.g. one the learner just wrote); read it if so.
                found = self._find_unit_file(unit)
                if found is not None:
                    path, src = found
                    return f"# {path}\n{src.rstrip(chr(10))}"
                self.state.last_exit_code = 1
                return f"No files found for {unit}.service."
            # A masked unit still reports as not-found by name here; everything
            # else that references a real unit needs it to exist.
            # systemd's own daemons are always present, whether or not the lab models them.
            if action in ("start", "restart", "reload", "try-restart") and unit in (
                    "systemd-journald", "systemd-logind", "systemd-udevd", "systemd-timesyncd", "systemd-resolved"):
                return ""
            self.state.last_exit_code = 5
            return f"Unit {unit}.service could not be found."

        if action in ("start", "restart", "reload-or-restart", "try-restart", "enable") and svc.loaded == "masked":
            self.state.last_exit_code = 1
            if action == "enable":
                return f"Failed to enable unit: Unit file /etc/systemd/system/{unit}.service is masked."
            return f"Failed to start {unit}.service: Unit {unit}.service is masked."

        if action in ("start", "restart", "reload-or-restart") and (failure := self._sshd_config_failure(unit)):
            svc.active = svc.sub_state = "failed"
            self.state.last_exit_code = 1
            return failure

        svc_runtime.sync(self.state)

        if action == "status":
            dot = "●" if svc.active in ("active", "inactive") else "×"
            if svc.active == "active":
                active = "active (running)"
            elif svc.active == "failed":
                active = "failed (Result: exit-code)"
            else:
                active = "inactive (dead)"
            pid, since = svc_runtime.unit_info(self.state, unit)
            stamped = f"{svc_runtime.stamp(since, '%a %Y-%m-%d %H:%M:%S')} UTC; {svc_runtime.ago(since)}"
            main = f"   Main PID: {pid} ({unit})\n" if pid else ""
            # Real systemctl status shows a CGroup process tree under the unit.
            tree = ""
            if svc.active == "active" and pid:
                tree = (
                    f"     CGroup: /system.slice/{unit}.service\n"
                    f"           └─{pid} /usr/sbin/{unit}\n"
                )
            self.state.last_exit_code = 0 if svc.active == "active" else 3
            return (
                f"{dot} {unit}.service - {svc.description}\n"
                f"     Loaded: {svc.loaded} (/usr/lib/systemd/system/{unit}.service; {svc.enabled}; preset: enabled)\n"
                f"     Active: {active} since {stamped}\n"
                f"{main}"
                f"{tree}"
            )
        if action == "start":
            failure = self._nginx_config_failure(unit)
            if failure is not None:
                svc.active = "failed"
                svc.sub_state = "failed"
                self.state.last_exit_code = 1
                self._publish_workload(unit)
                return failure
            svc.active = "active"
            svc.sub_state = "running"
            self._publish_workload(unit)  # cross-tech: surface in monitoring as up
            return ""
        if action == "stop":
            svc.active = "inactive"
            svc.sub_state = "dead"
            self._publish_workload(unit)  # cross-tech: monitoring target goes down
            return ""
        if action in ("restart", "reload-or-restart", "try-restart", "reload"):
            # reload/reload-or-restart on a running unit just re-reads config; on a
            # stopped one, reload fails while restart starts it.
            if action == "reload" and svc.active != "active":
                self.state.last_exit_code = 5
                return (f"Failed to reload {unit}.service: Job type reload is not "
                        f"applicable for unit {unit}.service.")
            # `start` used to be the ONLY causal path, so `systemctl restart nginx`
            # brought the service up against a config that `nginx -t` rejects — and
            # restart is what a learner actually types after editing a file. Any
            # grader asserting `systemctl is-active nginx` then passed a config lab
            # in which nothing was fixed.
            failure = self._nginx_config_failure(unit)
            if failure is not None:
                if action == "reload":
                    # Real nginx tests the config before applying it, so a failed
                    # reload leaves the master process serving the OLD config: the
                    # command fails, the unit keeps running.
                    self.state.last_exit_code = 1
                    return (
                        f"Job for {unit}.service failed.\n"
                        f"See \"systemctl status {unit}.service\" and \"journalctl "
                        f"-xeu {unit}.service\" for details.\n"
                        f"{self._nginx_test_output()}"
                    )
                # restart = stop then start; the start half fails, so the unit ends
                # up failed rather than running.
                svc.active = "failed"
                svc.sub_state = "failed"
                self.state.last_exit_code = 1
                self._publish_workload(unit)
                return failure
            svc.active = "active"
            svc.sub_state = "running"
            if action != "reload":
                svc_runtime.restarted(self.state, unit)
            self._publish_workload(unit)
            return ""
        if action == "enable":
            svc.enabled = "enabled"
            msg = f"Created symlink /etc/systemd/system/multi-user.target.wants/{unit}.service → /usr/lib/systemd/system/{unit}.service."
            if "--now" in opts:
                # `enable --now` is enable + start, so it must honour the same config
                # gate — otherwise it is a third way to bring up a broken nginx.
                failure = self._nginx_config_failure(unit)
                if failure is not None:
                    svc.active = "failed"
                    svc.sub_state = "failed"
                    self.state.last_exit_code = 1
                    self._publish_workload(unit)
                    return f"{msg}\n{failure}"
                svc.active = "active"
                svc.sub_state = "running"
            return msg
        if action == "disable":
            svc.enabled = "disabled"
            if "--now" in opts:
                svc.active = "inactive"
                svc.sub_state = "dead"
            return f"Removed \"/etc/systemd/system/multi-user.target.wants/{unit}.service\"."
        if action == "mask":
            svc.enabled = "masked"
            svc.loaded = "masked"
            return f"Created symlink /etc/systemd/system/{unit}.service → /dev/null."
        if action == "unmask":
            svc.enabled = "disabled"
            svc.loaded = "loaded"
            return f"Removed \"/etc/systemd/system/{unit}.service\"."
        if action == "is-active":
            self.state.last_exit_code = 0 if svc.active == "active" else 3
            return "" if {"--quiet", "-q"} & set(opts) else svc.active
        if action == "is-enabled":
            self.state.last_exit_code = 0 if svc.enabled == "enabled" else 1
            return svc.enabled
        if action == "is-failed":
            failed = svc.active == "failed"
            self.state.last_exit_code = 0 if failed else 1
            return "failed" if failed else "active"
        if action == "kill":
            svc.active = "inactive"
            svc.sub_state = "dead"
            return ""
        if action == "cat":
            found = self._find_unit_file(unit)
            if found is not None:
                path, src = found
                return f"# {path}\n{src.rstrip(chr(10))}"
            # No unit file on disk: describe the unit from service state instead
            # of fabricating an ExecStart. The synthesised version used to claim
            # ExecStart=/usr/sbin/<unit> even when a real file said otherwise,
            # so an edited unit was invisible here while `cat <path>` showed it.
            return (f"# /usr/lib/systemd/system/{unit}.service\n"
                    f"[Unit]\nDescription={svc.description}\n\n"
                    f"[Service]\nType=notify\n\n"
                    f"[Install]\nWantedBy=multi-user.target")
        if action == "show":
            props: dict[str, str] = {
                "Id": f"{unit}.service",
                "Names": f"{unit}.service",
                "Description": svc.description,
                "LoadState": svc.loaded,
                "ActiveState": svc.active,
                "SubState": svc.sub_state,
                "UnitFileState": svc.enabled,
                "MainPID": str(svc_runtime.unit_info(self.state, unit)[0]),
            }
            found = self._find_unit_file(unit)
            if found is not None:
                path, src = found
                props["FragmentPath"] = path
                sections, err = self._parse_unit_file(src)
                if err is None:
                    # Surface the file's own directives so an edit is observable.
                    for section, keys in sections.items():
                        for k, v in keys.items():
                            if section == "Unit" and k == "Description":
                                props["Description"] = v
                            else:
                                props[k] = v
            if show_props:
                return "\n".join(f"{k}={props.get(k, '')}" for k in show_props)
            return "\n".join(f"{k}={v}" for k, v in props.items())
        if action == "list-dependencies":
            return f"{unit}.service\n● ├─system.slice\n● └─sysinit.target"
        return f"Unknown operation '{action}'."

    def _sshd_config_failure(self, unit: str) -> str | None:
        if unit != "sshd" or self.state.read_file("/etc/ssh/sshd_config") is not None:
            return None
        svc_runtime.note(self.state, unit, "sshd[%d]" % self.state.pid_counter,
                         "/etc/ssh/sshd_config: No such file or directory")
        return ("Job for sshd.service failed because the control process exited with error code.\n"
                "See \"systemctl status sshd.service\" and \"journalctl -xeu sshd.service\" for details.")

    # systemd searches these in order; the first hit wins (/etc overrides /usr).
    UNIT_DIRS = ("/etc/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system")

    def _find_unit_file(self, unit: str) -> tuple[str, str] | None:
        """(path, content) of `unit`'s file on the VFS, or None when it has none."""
        for directory in self.UNIT_DIRS:
            path = f"{directory}/{unit}.service"
            src = self.state.read_file(path)
            if src is not None:
                return path, src
        return None

    @staticmethod
    def _parse_unit_file(src: str) -> tuple[dict[str, dict[str, str]], str | None]:
        """Parse an INI-ish unit file into ({section: {key: value}}, error)."""
        sections: dict[str, dict[str, str]] = {}
        current: str | None = None
        for i, raw in enumerate(src.split("\n"), start=1):
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if line.startswith("["):
                if not line.endswith("]") or len(line) < 3:
                    return sections, f"Invalid section header '{line}' at line {i}"
                current = line[1:-1]
                sections.setdefault(current, {})
                continue
            if "=" not in line:
                return sections, f"Missing '=' in assignment '{line}' at line {i}"
            if current is None:
                return sections, f"Assignment '{line}' outside of section at line {i}"
            key, _, value = line.partition("=")
            sections[current][key.strip()] = value.strip()
        return sections, None

    def _nginx_test_output(self) -> str:
        """Raw `nginx -t` output, or '' when nginx isn't installed."""
        if self.state.resolve_binary("nginx") is None:
            return ""
        return self._cmd_nginx(["nginx", "-t"]) or ""

    def _nginx_config_failure(self, unit: str) -> str | None:
        """The systemd failure message when bringing `unit` up would fail, else None.

        Config and service state used to be decoupled: the simulator started nginx
        whatever `nginx -t` said, so a config lab could be "solved" without fixing
        anything. This is the single gate every activating verb routes through
        (start / restart / reload-or-restart / try-restart / reload / enable --now)
        so it cannot be bypassed by reaching for a different verb (audit §F1).

        Preserves the caller's exit code on success — running `nginx -t` internally
        must not clobber the `$?` a learner is about to inspect.
        """
        if unit != "nginx" or self.state.resolve_binary("nginx") is None:
            return None
        prev_rc = getattr(self.state, "last_exit_code", 0)
        out = self._cmd_nginx(["nginx", "-t"]) or ""
        if "test is successful" in out:
            self.state.last_exit_code = prev_rc if prev_rc is not None else 0
            return None
        return (
            "Job for nginx.service failed because the control process exited "
            "with error code.\n"
            "See \"systemctl status nginx.service\" and \"journalctl -xeu "
            "nginx.service\" for details.\n"
            f"{out}"
        )

    def _systemctl_list_units(self, failed_only: bool = False, include_inactive: bool = False) -> str:
        header = ("  UNIT                       LOAD   ACTIVE   SUB     DESCRIPTION")
        rows = []
        count = 0
        for n, s in self.state.services.items():
            if failed_only and s.active != "failed":
                continue
            # Default list-units hides inactive (like real systemd). Pass -a/--all
            # after a package install so newly registered units are discoverable.
            if not failed_only and not include_inactive and s.active not in ("active", "failed"):
                continue
            bullet = "●" if s.active == "failed" else " "
            rows.append(f"{bullet} {n + '.service':<25} {s.loaded:<6} {s.active:<8} {s.sub_state:<7} {s.description}")
            count += 1
        if failed_only and count == 0:
            return "0 loaded units listed."
        footer = ("\n\nLEGEND omitted.\n"
                  f"{count} loaded units listed.")
        return header + "\n" + "\n".join(rows) + footer

    def _systemctl_list_unit_files(self) -> str:
        header = "UNIT FILE                  STATE     PRESET"
        rows = []
        for n, s in self.state.services.items():
            rows.append(f"{n + '.service':<26} {s.enabled:<9} enabled")
        return header + "\n" + "\n".join(rows) + f"\n\n{len(rows)} unit files listed."

    def _systemctl_overview(self) -> str:
        active = sum(1 for s in self.state.services.values() if s.active == "active")
        failed = sum(1 for s in self.state.services.values() if s.active == "failed")
        return (
            f"● {self.state.hostname}\n"
            f"    State: {'degraded' if failed else 'running'}\n"
            f"    Units: {len(self.state.services)} loaded "
            f"({active} active, {failed} failed)\n"
            f"     Jobs: 0 queued\n"
            f"   Failed: {failed} units\n"
        )

    def _cmd_service(self, p: list[str]) -> str:
        if len(p) >= 3:
            return self._cmd_systemctl(["systemctl", p[1], p[2]])
        return "Usage: service name action"

    def _memory_kb(self, proc) -> tuple[int, int]:
        """(VSZ, RSS) in KiB, agreeing with the %MEM column."""
        rss = max(1024, int(proc.mem * max(256, int(getattr(self.state, "mem_mb", 16384))) * 1024 / 100))
        return rss * 3 + 20480, rss

    def _cmd_ps(self, p: list[str]) -> str:
        svc_runtime.sync(self.state)
        processes = self.state.processes
        if "-p" in p[1:-1]:
            wanted = {int(x) for x in p[p.index("-p") + 1].split(",") if x.isdigit()}
            processes = [pr for pr in processes if pr.pid in wanted]
            if not processes:
                self.state.last_exit_code = 1
        if any(a.startswith("-") and not a.startswith("--") and "f" in a for a in p[1:]):  # -ef / -f: the System V columns
            rows = ["UID          PID    PPID  C STIME TTY          TIME CMD"]
            rows += [f"{pr.user:<8} {pr.pid:>7} {0 if pr.pid == 1 else 1:>7}  {int(pr.cpu)} "
                     f"{svc_runtime.start_time(self.state, pr.pid):<5} ?        00:00:00 {pr.command}" for pr in processes]
            return "\n".join(rows)
        header = "USER       PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND"
        lines = [header]
        for proc in processes:
            vsz, rss = self._memory_kb(proc)
            lines.append(
                f"{proc.user:<10}{proc.pid:>5} {proc.cpu:4.1f} {proc.mem:4.1f} {vsz:>6} {rss:>5} ?        Ss   {svc_runtime.start_time(self.state, proc.pid)}   0:00 {proc.command}"
            )
        return "\n".join(lines)

    def _cmd_pgrep(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            self.state.last_exit_code = 1
            return ""
        name = args[-1]
        want_list = "-l" in p  # -l prints "pid name"
        hits = []
        for pr in self.state.processes:
            proc_name = pr.command.split()[0].split("/")[-1]
            if name in pr.command if "-f" in p else name in proc_name:
                hits.append(f"{pr.pid} {proc_name}" if want_list else str(pr.pid))
        if not hits:
            self.state.last_exit_code = 1
        return "\n".join(hits)

    def _cmd_pidof(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            self.state.last_exit_code = 1
            return ""
        name = args[0]
        pids = [str(pr.pid) for pr in self.state.processes
                if pr.command.split()[0].split("/")[-1] == name or name in pr.command]
        if not pids:
            self.state.last_exit_code = 1
            return ""
        return " ".join(pids)

    def _cmd_kill(self, p: list[str]) -> str:
        if len(p) < 2:
            return "kill: usage: kill [-s sigspec] pid"
        try:
            pid = int(p[-1])
        except ValueError:
            return f"kill: {p[-1]}: arguments must be process or job IDs"
        if not any(pr.pid == pid for pr in self.state.processes):
            self.state.last_exit_code = 1
            return f"bash: kill: ({pid}) - No such process"
        self.state.processes = [pr for pr in self.state.processes if pr.pid != pid]
        signal = next((a.lstrip("-").upper() for a in p[1:-1] if a.startswith("-") and a != "-s"), None)
        if signal is None:
            signal = p[p.index("-s") + 1].upper() if "-s" in p[1:-1] else "TERM"
        svc_runtime.killed(self.state, [pid], signal)
        return ""

    def _cmd_killall(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            self.state.last_exit_code = 1
            return f"{p[0]}: missing process name"
        name = args[0]
        matched = [pr for pr in self.state.processes
                   if pr.command.split()[0].split("/")[-1] == name or name in pr.command]
        if not matched:
            self.state.last_exit_code = 1
            return f"{name}: no process found"
        self.state.processes = [pr for pr in self.state.processes if pr not in matched]
        svc_runtime.killed(self.state, [pr.pid for pr in matched], "9" if "-9" in p else "TERM")
        return ""

    def _cmd_top(self, p: list[str]) -> str:
        # Only batch mode (-b -n1) produces a finite dump usable in the sim; an
        # interactive top would block. We render a realistic single frame.
        procs = sorted(self.state.processes, key=lambda x: (-x.cpu, x.pid))
        total = len(procs)
        running = sum(1 for pr in procs if pr.cpu > 0)
        minutes = int(max(0, time.time() - self.state.boot_time) // 60)
        load = sum(pr.cpu for pr in procs) / 100
        header = [
            f"top - {time.strftime('%H:%M:%S', time.gmtime())} up {minutes // 60:>2}:{minutes % 60:02d},  1 user,  "
            f"load average: {load:.2f}, {load * 0.8:.2f}, {load * 0.6:.2f}",
            f"Tasks: {total:>3} total, {running:>3} running, {total - running:>3} sleeping,   0 stopped,   0 zombie",
            "%Cpu(s):  1.3 us,  0.7 sy,  0.0 ni, 97.8 id,  0.2 wa,  0.0 hi,  0.0 si,  0.0 st",
            "MiB Mem :  16000.0 total,  11264.0 free,   2000.0 used,   2736.0 buff/cache",
            "MiB Swap:   8192.0 total,   8192.0 free,      0.0 used.  13312.0 avail Mem",
            "",
            "    PID USER      PR  NI    VIRT    RES    SHR S  %CPU  %MEM     TIME+ COMMAND",
        ]
        rows = []
        for pr in procs:
            cmd = pr.command.split()[0].split("/")[-1]
            rows.append(
                f"{pr.pid:>7} {pr.user:<9} 20   0 {self._memory_kb(pr)[0]:>7} {self._memory_kb(pr)[1]:>6}   4096 S {pr.cpu:>5.1f} {pr.mem:>5.1f}   0:00.10 {cmd}"
            )
        return "\n".join(header + rows)

    def _cmd_pstree(self, p: list[str]) -> str:
        lines = ["systemd─┬─sshd───sshd"]
        for pr in self.state.processes:
            cmd = pr.command.split()[0].split("/")[-1]
            if cmd in ("systemd", "sshd"):
                continue
            lines.append(f"        ├─{cmd}")
        lines.append("        └─(sd-pam)")
        return "\n".join(lines)

    def _cmd_vmstat(self, p: list[str]) -> str:
        return (
            "procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----\n"
            " r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st\n"
            " 1  0      0 11534336 131072 2965504    0    0    12    18  102  201  1  1 98  0  0"
        )

    def _cmd_nice(self, p: list[str]) -> str:
        # nice [-n N] CMD ...  /  renice N -p PID. For nice we just run the wrapped
        # command; renice acknowledges the priority change.
        if p[0] == "renice":
            return f"{p[-1]}: old priority 0, new priority {p[1] if len(p) > 1 else '0'}"
        args = p[1:]
        i = 0
        while i < len(args) and (args[i].startswith("-n") or args[i] == "-n" or args[i].lstrip("-").lstrip("+").isdigit()):
            if args[i] == "-n":
                i += 2
            else:
                i += 1
        rest = args[i:]
        if not rest:
            return "0"  # bare `nice` prints current niceness
        return self.run(" ".join(rest))

    def _cmd_uniq(self, p: list[str]) -> str:
        p = self._short_form(p, {"count": "-c", "repeated": "-d", "unique": "-u"})
        count = "-c" in p
        only_dupes = "-d" in p
        only_uniq = "-u" in p
        files = [a for a in p[1:] if not a.startswith("-")]
        lines, err = self._input_lines(files, "uniq")
        if lines is None:
            self.state.last_exit_code = 1
            return err
        out = []
        i = 0
        while i < len(lines):
            j = i
            while j + 1 < len(lines) and lines[j + 1] == lines[i]:
                j += 1
            n = j - i + 1
            if (only_dupes and n < 2) or (only_uniq and n > 1):
                i = j + 1
                continue
            out.append(f"{n:>7} {lines[i]}" if count else lines[i])
            i = j + 1
        return "\n".join(out)

    def _cmd_findmnt(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        rows = []
        rows.append(("/", "/dev/mapper/rhel-root", "xfs", "rw,relatime"))
        rows.append(("/boot", "/dev/sda2", "xfs", "rw,relatime"))
        for mp, info in self.state.mounts.items():
            if mp in ("/", "/boot", "[SWAP]"):
                continue
            rows.append((mp, info["device"], info["fstype"], "rw,relatime"))
        if args:
            target = args[0]
            rows = [r for r in rows if r[0] == target or r[1] == target]
            if not rows:
                self.state.last_exit_code = 1
                return ""
        lines = ["TARGET SOURCE                 FSTYPE OPTIONS"]
        for mp, dev, fs, opts in rows:
            lines.append(f"{mp:<6} {dev:<22} {fs:<6} {opts}")
        return "\n".join(lines)

    def _cmd_lscpu(self, p: list[str]) -> str:
        n = max(1, int(getattr(self.state, "cpu_count", 4)))
        online = "0" if n == 1 else f"0-{n - 1}"
        return (
            "Architecture:            x86_64\n"
            "  CPU op-mode(s):        32-bit, 64-bit\n"
            "  Byte Order:            Little Endian\n"
            f"CPU(s):                  {n}\n"
            f"  On-line CPU(s) list:   {online}\n"
            "Vendor ID:               GenuineIntel\n"
            "  Model name:            Intel(R) Xeon(R) Platinum 8259CL CPU @ 2.50GHz\n"
            "    CPU family:          6\n"
            "    Model:               85\n"
            "    Thread(s) per core:  1\n"
            f"    Core(s) per socket:  {n}\n"
            "    Socket(s):           1\n"
            "    Stepping:            7\n"
            "    BogoMIPS:            5000.00\n"
            "Virtualization features:\n"
            "  Hypervisor vendor:     VMware\n"
            "  Virtualization type:   full\n"
            "Caches (sum of all):\n"
            "  L1d:                   128 KiB\n"
            "  L2:                    4 MiB\n"
            "  L3:                    35 MiB\n"
            "NUMA:\n"
            "  NUMA node(s):          1\n"
            f"  NUMA node0 CPU(s):     {online}"
        )

    def _cmd_lsmod(self, p: list[str]) -> str:
        return kmod.lsmod(self.state)

    def _cmd_kmod(self, p: list[str]) -> str:
        out = kmod.run(self.state, p)
        self.state.last_exit_code = out.code
        return out

    def _cmd_file(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return "Usage: file [OPTION...] [FILE...]"
        out = []
        for f in args:
            ap = self.state.resolve_path(f)
            if self.state.is_dir(ap):
                out.append(f"{f}: directory")
                continue
            content = self.state.read_file(ap)
            if content is None:
                out.append(f"{f}: cannot open `{f}' (No such file or directory)")
                self.state.last_exit_code = 1
                continue
            if content.startswith("\x7fELF"):
                out.append(f"{f}: ELF 64-bit LSB pie executable, x86-64, version 1 (SYSV), dynamically linked, stripped")
            elif content.startswith("#!"):
                interp = content.splitlines()[0][2:].strip()
                out.append(f"{f}: a {interp} script, ASCII text executable")
            elif content == "":
                out.append(f"{f}: empty")
            elif all(ord(c) < 128 for c in content[:512]):
                out.append(f"{f}: ASCII text")
            else:
                out.append(f"{f}: data")
        return "\n".join(out)

    def _cmd_arp(self, p: list[str]) -> str:
        return (
            "Address                  HWtype  HWaddress           Flags Mask            Iface\n"
            "10.0.0.1                 ether   00:50:56:a1:b2:c3   C                     eth0"
        )

    def _cmd_route(self, p: list[str]) -> str:
        return (
            "Kernel IP routing table\n"
            "Destination     Gateway         Genmask         Flags Metric Ref    Use Iface\n"
            "default         10.0.0.1        0.0.0.0         UG    100    0        0 eth0\n"
            "10.0.0.0        0.0.0.0         255.255.255.0   U     100    0        0 eth0"
        )

    def _cmd_ifconfig(self, p: list[str]) -> str:
        want = p[1] if len(p) > 1 and not p[1].startswith("-") else None
        blocks = []
        for name, data in self.state.network_ifs.items():
            if want and name != want:
                continue
            up = data.get("up", True)
            flags = "UP,LOOPBACK,RUNNING" if name == "lo" else ("UP,BROADCAST,RUNNING,MULTICAST" if up else "BROADCAST,MULTICAST")
            mtu = 65536 if name == "lo" else 1500
            lines = [f"{name}: flags=<{flags}>  mtu {mtu}"]
            for addr in data.get("addrs", []):
                ip, _, prefix = addr.partition("/")
                mask = "255.0.0.0" if name == "lo" else "255.255.255.0"
                bcast = "" if name == "lo" else f"  broadcast {ip.rsplit('.', 1)[0]}.255"
                lines.append(f"        inet {ip}  netmask {mask}{bcast}")
            if name != "lo":
                lines.append(f"        ether {self._nic_mac(name)}  txqueuelen 1000  (Ethernet)")
            else:
                lines.append("        loop  txqueuelen 1000  (Local Loopback)")
            lines.append("        RX packets 1024  bytes 98304 (96.0 KiB)")
            lines.append("        TX packets 512  bytes 49152 (48.0 KiB)")
            blocks.append("\n".join(lines))
        if want and not blocks:
            self.state.last_exit_code = 1
            return f"{want}: error fetching interface information: Device not found"
        return "\n\n".join(blocks)

    def _cmd_ethtool(self, p: list[str]) -> str:
        dev = p[-1] if len(p) > 1 else "eth0"
        if dev not in self.state.network_ifs:
            self.state.last_exit_code = 1
            return f"netlink error: No device matches {dev}."
        up = self.state.network_ifs[dev].get("up", True)
        return (
            f"Settings for {dev}:\n"
            "	Supported ports: [ TP ]\n"
            "	Supported link modes:   1000baseT/Full\n"
            "	                        10000baseT/Full\n"
            "	Speed: 10000Mb/s\n"
            "	Duplex: Full\n"
            "	Auto-negotiation: on\n"
            "	Port: Twisted Pair\n"
            f"	Link detected: {'yes' if up else 'no'}"
        )

    def _cmd_traceroute(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        host = args[0] if args else "8.8.8.8"
        target = self._resolve_hostname(host) if not re.match(r"^\d", host) else host
        return (
            f"traceroute to {host} ({target}), 30 hops max, 60 byte packets\n"
            f" 1  _gateway (10.0.0.1)  0.412 ms  0.388 ms  0.365 ms\n"
            f" 2  10.0.1.1 (10.0.1.1)  1.201 ms  1.180 ms  1.150 ms\n"
            f" 3  {target} ({target})  2.401 ms  2.380 ms  2.350 ms"
        )

    def _cmd_who(self, p: list[str]) -> str:
        bt = getattr(self.state, "boot_time", time.time())
        if "-b" in p or "--boot" in p:
            return f"         system boot  {time.strftime('%Y-%m-%d %H:%M', time.gmtime(bt))}"
        login = max(bt + 60, time.time() - 300)
        if "-r" in p:
            return f"         run-level 3  {time.strftime('%Y-%m-%d %H:%M', time.gmtime(bt))}"
        return f"{self.state.current_user}  pts/0        {time.strftime('%Y-%m-%d %H:%M', time.gmtime(login))} (10.0.0.5)"

    def _cmd_w(self, p: list[str]) -> str:
        clock = time.strftime("%H:%M:%S", time.gmtime())
        login = time.strftime("%H:%M", time.gmtime(max(getattr(self.state, "boot_time", time.time()) + 60, time.time() - 300)))
        return (
            f" {clock} up  1:00,  1 user,  load average: 0.08, 0.04, 0.01\n"
            "USER     TTY      FROM             LOGIN@   IDLE   JCPU   PCPU WHAT\n"
            f"{self.state.current_user:<8} pts/0    10.0.0.5         {login}    0.00s  0.05s  0.00s w"
        )

    def _cmd_last(self, p: list[str]) -> str:
        bt = getattr(self.state, "boot_time", time.time())
        args = [a for a in p[1:] if not a.startswith("-")]
        from . import lw_boot
        if args and args[0] in ("reboot", "shutdown"):
            if args[0] == "shutdown":
                return "\nwtmp begins " + time.strftime("%a %b %e %H:%M:%S %Y", time.gmtime(bt))
            return lw_boot.last_reboot(self.state)
        login = time.strftime("%a %b %e %H:%M", time.gmtime(max(bt + 60, time.time() - 300)))
        hist = lw_boot.last_reboot(self.state).splitlines()
        return "\n".join([f"{self.state.current_user:<8} pts/0        10.0.0.5         {login}   still logged in"] + hist)

    def _cmd_hostnamectl(self, p: list[str]) -> str:
        if len(p) > 2 and p[1] == "set-hostname":
            self.state.hostname = p[2]
            self.state.env["HOSTNAME"] = p[2]
            self.state.write_file("/etc/hostname", p[2] + "\n")
            return ""
        return (
            f"   Static hostname: {self.state.hostname}\n"
            f"         Icon name: computer-vm\n"
            f"           Chassis: vm\n"
            f"        Machine ID: 5d5f2c1e9b8a4f6c9d0e1a2b3c4d5e6f\n"
            f"           Boot ID: a1b2c3d4e5f60718293a4b5c6d7e8f90\n"
            f"    Virtualization: vmware\n"
            f"  Operating System: {self.state.os_release}\n"
            f"       CPE OS Name: cpe:/o:redhat:enterprise_linux:9::baseos\n"
            f"            Kernel: Linux {self.state.kernel}\n"
            f"      Architecture: x86-64"
        )

    def _cmd_timedatectl(self, p: list[str]) -> str:
        from . import lw_misc
        out = lw_misc.cmd_timedatectl(self, p[1:])
        self.state.last_exit_code = getattr(out, "code", 0)
        return out

    def _cmd_chage(self, p: list[str]) -> str:
        if "-l" in p:
            user = p[-1]
            if user not in self.state.users:
                self.state.last_exit_code = 1
                return f"chage: user '{user}' does not exist in /etc/passwd"
            return (
                "Last password change                                    : Jun 14, 2026\n"
                "Password expires                                        : never\n"
                "Password inactive                                       : never\n"
                "Account expires                                         : never\n"
                "Minimum number of days between password change          : 0\n"
                "Maximum number of days between password change          : 99999\n"
                "Number of days of warning before password expires       : 7"
            )
        return ""

    def _cmd_grep(self, p: list[str]) -> str:
        # Parse flags: -i (ignore case), -v (invert), -c (count), -r/-R
        # (recursive), -q (quiet), -n (line numbers), -E (ERE — no-op here).
        flags = set()
        args: list[str] = []
        explicit: list[str] = []          # patterns given by -e / -f
        have_explicit = False
        words = iter(p[1:])
        for tok in words:
            if tok.startswith("--file=") or tok.startswith("--regexp="):
                kind, value = ("f" if tok[2] == "f" else "e"), tok.split("=", 1)[1]
            elif tok.startswith("-") and len(tok) > 1 and not tok[1].isdigit() and not tok.startswith("--"):
                kind = value = None
                for pos, ch in enumerate(tok[1:], 1):
                    if ch in "ef":
                        kind, value = ch, tok[pos + 1:] or next(words, None)
                        break
                    flags.add(ch)
                if kind is None:
                    continue
                if value is None:
                    self.state.last_exit_code = 2
                    return f"grep: option requires an argument -- '{kind}'"
            elif tok.startswith("--"):
                continue
            else:
                args.append(tok)
                continue
            have_explicit = True
            if kind == "e":
                explicit.append(value)
                continue
            listed = self.state.read_file(value)
            if listed is None:
                self.state.last_exit_code = 2
                return f"grep: {value}: No such file or directory"
            explicit.extend(listed.splitlines())
        if not args and not have_explicit:
            return "Usage: grep [OPTION]... PATTERN [FILE]..."
        patterns = explicit if have_explicit else [args.pop(0)]
        if "F" in flags:
            patterns = [re.escape(x) for x in patterns]
        if "x" in flags:
            patterns = [rf"^(?:{x})$" for x in patterns]
        elif "w" in flags:
            patterns = [rf"(?<!\w)(?:{x})(?!\w)" for x in patterns]
        pattern = patterns[0] if len(patterns) == 1 else "|".join(f"(?:{x})" for x in patterns) or "(?!)"
        stdin_lines = self._stdin_lines()
        targets = args
        if not targets and stdin_lines is None:
            targets = [self.state.cwd]
        recursive = "r" in flags or "R" in flags
        ignore_case = "i" in flags
        invert = "v" in flags
        count_only = "c" in flags
        quiet = "q" in flags
        show_num = "n" in flags

        # Build the list of files to search, expanding directories under -r.
        files: list[str] = []
        for t in targets:
            ap = self.state.resolve_path(t)
            if self.state.is_dir(ap):
                if recursive:
                    prefix = ap.rstrip("/") + "/"
                    for fp in sorted(self.state.vfs):
                        node = self.state.vfs.get(fp)
                        if fp.startswith(prefix) and isinstance(node, dict) and node.get("type") == "file":
                            files.append(t.rstrip("/") + "/" + fp[len(prefix):])  # named as the operand was
                # Non-recursive grep of a directory is an error in real grep, but
                # we silently skip to stay lenient for validators.
            else:
                files.append(t)

        try:
            rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
        except re.error:
            # Match real grep's behaviour instead of bubbling up a Python error.
            self.state.last_exit_code = 2
            return f"grep: {pattern}: Invalid regular expression"

        multi = len(files) > 1 or recursive
        matches: list[str] = []
        per_file_count: dict[str, int] = {}
        # Pipe input: grep with no file operand filters stdin line-by-line.
        if not files and stdin_lines is not None:
            count = 0
            for line in stdin_lines:
                hit = bool(rx.search(line))
                if invert:
                    hit = not hit
                if hit:
                    count += 1
                    matches.append(line)
            self.state.last_exit_code = 0 if matches else 1
            if count_only:
                return str(count)
            if quiet:
                return ""
            return "\n".join(matches)
        missing: list[str] = []
        for f in files:
            content = self.state.read_file(f)
            if content is None:
                if not self.state.is_dir(self.state.resolve_path(f)):
                    missing.append(f)
                continue
            per_file_count.setdefault(f, 0)
            for i, line in enumerate(content.splitlines(), 1):
                hit = bool(rx.search(line))
                if invert:
                    hit = not hit
                if hit:
                    per_file_count[f] += 1
                    prefix = ""
                    if multi:
                        prefix += f"{f}:"
                    if show_num:
                        prefix += f"{i}:"
                    matches.append(f"{prefix}{line}")
        # 0: a line was selected; 1: none; 2: a file could not be read (grep -q still reports 0 on a match).
        self.state.last_exit_code = 2 if missing and not (quiet and matches) else 0 if matches else 1
        if quiet:
            return ""
        errors = [] if "s" in flags else [f"grep: {f}: No such file or directory" for f in missing]
        if count_only:
            counts = [f"{f}:{c}" for f, c in per_file_count.items()] if multi else [str(c) for c in per_file_count.values()]
            return "\n".join(errors + counts)
        return "\n".join(errors + matches)

    def _cmd_sed(self, p: list[str]) -> str:
        """Full sed (regex, flags, addresses, -i): a literal-only substitute silently ignored ``s/^bind .*/.../``."""
        from .lw_text import cmd_sed
        result = cmd_sed(self, p[1:])
        self.state.last_exit_code = getattr(result, "code", 0)
        return str(result)

    def _cmd_printf(self, p: list[str]) -> str:
        from .lw_text import cmd_printf
        result = cmd_printf(self, p[1:])
        self.state.last_exit_code = getattr(result, "code", 0)
        return str(result)

    @staticmethod
    def _head_tail_count(p: list[str], default: int = 10) -> int:
        """Resolve the line count for head/tail, accepting `-n N`, `-nN`, and the
        classic `-N` / `-5` shorthand (e.g. `head -2`, `tail -1`)."""
        i = 1
        while i < len(p):
            tok = p[i]
            if tok == "-n" and i + 1 < len(p):
                return int(p[i + 1].lstrip("+"))
            if tok.startswith("-n") and tok[2:].lstrip("+").isdigit():
                return int(tok[2:].lstrip("+"))
            # `-2` / `-c` style: a dash followed by digits is a line count.
            if re.fullmatch(r"-\+?\d+", tok):
                return int(tok.lstrip("-+"))
            i += 1
        return default

    def _cmd_head(self, p: list[str]) -> str:
        p = self._short_form(p, {"lines": "-n"})
        n = self._head_tail_count(p)
        files = [a for a in p[1:] if not a.startswith("-")]
        if not files and self._stdin_lines() is not None:
            return "\n".join(self._stdin_lines()[:n])
        if not files:
            self.state.last_exit_code = 1
            return "head: missing operand"
        f = files[-1]
        content = self.state.read_file(f)
        if content is None:
            self.state.last_exit_code = 1
            return f"head: cannot open '{f}' for reading: No such file or directory"
        return "\n".join(content.splitlines()[:n])

    def _cmd_tail(self, p: list[str]) -> str:
        p = self._short_form(p, {"lines": "-n"})
        n = self._head_tail_count(p)
        # `-n +N` starts at line N; `-n 2` takes the last two. Neither number is a file.
        from_line = next((int(m[1]) for a in p[1:] if (m := re.fullmatch(r"(?:-n)?\+(\d+)", a))), 0)
        files = [a for i, a in enumerate(p[1:], 1) if not a.startswith(("-", "+")) and p[i - 1] != "-n"]

        def take(lines: list[str]) -> list[str]:
            return lines[max(from_line - 1, 0):] if from_line else lines[-n:] if n else []

        if not files and self._stdin_lines() is not None:
            return "\n".join(take(self._stdin_lines()))
        if not files:
            self.state.last_exit_code = 1
            return "tail: missing operand"
        f = files[-1]
        content = self.state.read_file(f)
        if content is None:
            self.state.last_exit_code = 1
            return f"tail: cannot open '{f}' for reading: No such file or directory"
        return "\n".join(take(content.splitlines()))

    def _cmd_wc(self, p: list[str]) -> str:
        """Counts in GNU's order and widths: a single count is not padded."""
        letters = "".join(a[1:] for a in p[1:] if a.startswith("-") and not a.startswith("--") and len(a) > 1)
        wanted = [c for c in "lwmc" if c in letters] or ["l", "w", "c"]
        names = [a for a in p[1:] if not a.startswith("-") or a == "-"]

        def counts(text: str) -> list[int]:
            have = {"l": text.count("\n"), "w": len(text.split()), "m": len(text), "c": len(text.encode())}
            return [have[c] for c in wanted]

        if not names and self._stdin_lines() is not None:
            text = getattr(self, "_stdin", "") or ""
            if text and not text.endswith("\n"):
                text += "\n"  # piped command output is kept without its last newline
            values = counts(text)
            return str(values[0]) if len(values) == 1 else " ".join(f"{v:>7}" for v in values)
        rows, errors = [], []
        for name in names:
            text = self.state.read_file(name)
            if text is None:
                self.state.last_exit_code = 1
                errors.append(f"wc: {name}: No such file or directory")
                continue
            rows.append((counts(text), name, len(text.encode())))
        if not names:
            self.state.last_exit_code = 1
            return "wc: missing operand"
        if len(rows) > 1:
            rows.append(([sum(column) for column in zip(*(r[0] for r in rows))], "total", sum(r[2] for r in rows)))
        width = len(str(max((r[2] for r in rows), default=0))) if len(wanted) > 1 or len(rows) > 1 else 1
        return "\n".join(errors + [" ".join(f"{v:>{width}}" for v in values) + f" {name}" for values, name, _ in rows])

    def _cmd_chmod(self, p: list[str]) -> str:
        from .lw_fs import parse_mode
        args = p[1:]
        recursive = any(a in ("-R", "--recursive") for a in args)
        operands = [a for a in args if a not in ("-R", "-c", "-f", "-v", "--recursive", "--verbose")]
        if len(operands) < 2:
            self.state.last_exit_code = 1
            return "chmod: missing operand"
        spec, errors = operands[0], []
        if parse_mode(spec, "644", False) is None:
            self.state.last_exit_code = 1
            return f"chmod: invalid mode: '{spec}'"
        for path in operands[1:]:
            ap = self.state.resolve_path(path)
            below = [k for k in self.state.vfs if k.startswith(ap.rstrip("/") + "/")] if recursive else []
            if not isinstance(self.state.vfs.get(ap), dict) and not below:
                if not self.state.is_dir(ap):
                    errors.append(f"chmod: cannot access '{path}': No such file or directory")
                continue
            for target in [ap, *below]:
                node = self.state.vfs.get(target)
                if isinstance(node, dict):
                    is_dir = node.get("type") == "dir"
                    node["mode"] = parse_mode(spec, str(node.get("mode") or ("755" if is_dir else "644")), is_dir)
        self.state.last_exit_code = 1 if errors else 0
        return "\n".join(errors)

    def _cmd_chown(self, p: list[str]) -> str:
        recursive = any(a == "--recursive" or (a.startswith("-") and not a.startswith("--") and "R" in a) for a in p[1:])
        words = [a for a in p[1:] if not a.startswith("-")]
        if len(words) < 2:
            self.state.last_exit_code = 1
            return "chown: missing operand"
        owner, _, group = words[0].replace(".", ":", 1).partition(":") if ":" in words[0] else (words[0], "", "")
        errors = []
        for path in words[1:]:
            ap = self.state.resolve_path(path)
            if not recursive:
                ap = self.state.follow(ap)
            if ap not in self.state.vfs:
                if not self.state.is_dir(ap):
                    self.state.last_exit_code = 1
                    errors.append(f"chown: cannot access '{path}': No such file or directory")
                    continue
                self.state._mkdir(ap)  # noqa: SLF001 - a directory known only by what is in it
            prefix = ap.rstrip("/") + "/"
            below = [k for k in self.state.vfs if k.startswith(prefix)] if recursive else []
            for one in [ap, *below]:
                node = self.state.vfs.get(one)
                if isinstance(node, dict):
                    if owner:
                        node["owner"] = owner
                    if group:
                        node["group"] = group
        return "\n".join(errors)

    def _cmd_chattr(self, p: list[str]) -> str:
        return ""

    def _cmd_lsattr(self, p: list[str]) -> str:
        f = p[-1] if len(p) > 1 else "."
        return f"--------------e------- {f}"

    def _cmd_df(self, p: list[str]) -> str:
        base = self.state.lvm.format_df()
        # Append any extra filesystems mounted at runtime (mkfs + mount workflow).
        extra = []
        for mp, info in self.state.mounts.items():
            if mp in ("/", "/boot", "[SWAP]"):
                continue
            size_k = info.get("size_kb") or 0
            used = int(size_k * 0.03)
            avail = size_k - used
            extra.append(f"{info['device']:<32} {size_k:>10} {used:>8} {avail:>10}   3% {mp}")
        rows = (base.split("\n") + extra)
        for i, row in enumerate(rows[1:], 1):
            cols = row.split()
            if len(cols) != 6 or cols[0] == "tmpfs":
                continue
            delta = svc_runtime.usage_delta_kb(self.state, cols[5])
            if not delta:
                continue
            size = int(cols[1])
            used = max(0, min(size, int(cols[2]) + delta))
            percent = -(-used * 100 // size) if size else 0
            rows[i] = f"{cols[0]:<32} {size:>10} {used:>8} {size - used:>10}  {percent}% {cols[5]}"
        short = "".join(a[1:] for a in p[1:] if a.startswith("-") and not a.startswith("--"))
        if "i" in short or "--inodes" in p:  # inode counts: a separate table, not the block figures
            table = [f"{'Filesystem':<32} {'Inodes':>10} {'IUsed':>8} {'IFree':>10} IUse% Mounted on"]
            for row in rows[1:]:
                cols = row.split()
                if len(cols) != 6:
                    continue
                total = max(1, int(cols[1]) // 2)
                used = min(total, max(1, int(cols[2]) // 512))
                table.append(f"{cols[0]:<32} {total:>10} {used:>8} {total - used:>10} {-(-used * 100 // total):>4}% {cols[5]}")
            rows = table
        elif "h" in short or "--human-readable" in p:
            rows = [rows[0].replace("1K-blocks", "     Size").replace("Available", "Avail")] + [
                self._human_df(row) for row in rows[1:]]
        wanted = [a for a in p[1:] if not a.startswith("-")]
        if wanted:
            path = self.state.resolve_path(wanted[0])
            if path != "/" and self.state.vfs.get(path) is None and not any(r.split()[-1:] == [path] for r in rows[1:]):
                self.state.last_exit_code = 1
                return f"df: {wanted[0]}: No such file or directory"
            mount = svc_runtime._mount_of(self.state, path)
            rows = rows[:1] + [r for r in rows[1:] if r.split()[-1:] == [mount]]
        if "T" in short or "--print-type" in p:
            def kind(row: str) -> str:
                cols = row.split()
                if cols[0] in ("tmpfs", "devtmpfs"):
                    return cols[0]
                found = self.state.mounts.get(cols[-1], {}).get("fstype")
                return found or "xfs"

            rows = [rows[0].replace("Filesystem", "Filesystem     Type    ", 1)] + [
                f"{r.split()[0]:<32} {kind(r):<8} {r.split(None, 1)[1]}" for r in rows[1:]]
        return "\n".join(rows)

    @staticmethod
    def _human_df(row: str) -> str:
        cols = row.split()
        if len(cols) != 6:
            return row

        def human(kb: str) -> str:
            value, unit = float(kb), "K"
            for unit_next in "MGT":
                if value < 1024:
                    break
                value, unit = value / 1024, unit_next
            return "0" if not value else f"{value:.1f}{unit}" if value < 10 else f"{round(value)}{unit}"

        return f"{cols[0]:<32} {human(cols[1]):>10} {human(cols[2]):>8} {human(cols[3]):>10} {cols[4]:>4} {cols[5]}"

    def _cmd_fallocate(self, p: list[str]) -> str:
        sizes = [p[i + 1] for i, a in enumerate(p[:-1]) if a in ("-l", "--length")]
        names = [a for a in p[1:] if not a.startswith("-") and a not in sizes]
        size = self._byte_size(sizes[0]) if sizes else None
        if size is None or not names:
            self.state.last_exit_code = 1
            return "fallocate: no length argument specified or invalid length"
        if size // 1024 > svc_runtime.free_kb(self.state, names[0]):
            self.state.last_exit_code = 1
            return "fallocate: fallocate failed: No space left on device"
        self.state._write_large_file(self.state.resolve_path(names[0]), size)
        return ""

    def _cmd_dd(self, p: list[str]) -> str:
        args = dict(a.split("=", 1) for a in p[1:] if "=" in a)
        block, count = self._byte_size(args.get("bs", "512")), args.get("count", "")
        if "of" not in args or block is None or not count.isdigit():
            self.state.last_exit_code = 1
            return "dd: this terminal needs of=FILE bs=SIZE count=N"
        target, size = self.state.resolve_path(args["of"]), block * int(count)
        room = svc_runtime.free_kb(self.state, target) * 1024
        written = min(size, room)
        if not target.startswith("/dev/"):
            self.state._write_large_file(target, written)
        records = written // block
        lines = [f"{records}+0 records in", f"{records}+0 records out", f"{written} bytes copied"]
        if written < size:
            self.state.last_exit_code = 1
            lines.insert(0, f"dd: error writing '{args['of']}': No space left on device")
        return "\n".join(lines)

    @staticmethod
    def _byte_size(text: str) -> int | None:
        match = re.fullmatch(r"(\d{1,12})([kKmMgGtT]?)(i?B)?", text)
        if not match:
            return None
        return int(match[1]) * 1024 ** " KMGT".index(match[2].upper() or " ")

    def _cmd_free(self, p: list[str]) -> str:
        # Base figures in KiB, derived from the seeded RAM (default 16 GiB) so
        # `free` agrees with the VMware VM / /proc/meminfo — scaled by the unit flag.
        mt = max(256, int(getattr(self.state, "mem_mb", 16384))) * 1024
        mem = {"total": mt, "used": int(mt * 0.125), "free": int(mt * 0.6875),
               "shared": 64 * 1024, "buffcache": int(mt * 0.1875),
               "available": int(mt * 0.8125)}
        swap_kb = self.state.swaps.get("/dev/mapper/rhel-swap", {}).get("size", 8 * 1024 * 1024)
        swap = {"total": swap_kb, "used": 0, "free": swap_kb}
        human = "-h" in p or "--human" in p
        if "-m" in p:
            div, unit = 1024, ""
        elif "-g" in p:
            div, unit = 1024 * 1024, ""
        elif "-b" in p:
            div, unit = 1 / 1024, ""
        else:
            div, unit = 1, ""  # default KiB (also used as base for -h)

        def cell(kb: int) -> str:
            if human:
                if kb >= 1024 * 1024:
                    return f"{kb / 1024 / 1024:.1f}Gi"
                if kb >= 1024:
                    return f"{kb / 1024:.0f}Mi"
                return f"{kb}Ki" if kb else "0B"
            return str(int(kb / div))

        header = "               total        used        free      shared  buff/cache   available"
        mline = (f"Mem:    {cell(mem['total']):>12}{cell(mem['used']):>12}{cell(mem['free']):>12}"
                 f"{cell(mem['shared']):>12}{cell(mem['buffcache']):>12}{cell(mem['available']):>12}")
        sline = (f"Swap:   {cell(swap['total']):>12}{cell(swap['used']):>12}{cell(swap['free']):>12}")
        return f"{header}\n{mline}\n{sline}"

    def _cmd_uptime(self, p: list[str]) -> str:
        now = time.time()
        up = max(0, int(now - self.state.boot_time))
        # Keep /proc/uptime honest with wall-clock so `cat /proc/uptime` matches.
        try:
            idle = max(0.0, float(up) * 0.98)
            self.state._write_file("/proc/uptime", f"{float(up):.2f} {idle:.2f}\n")
        except Exception:
            pass
        days, rem = divmod(up, 86400)
        h, rem = divmod(rem, 3600)
        m, _ = divmod(rem, 60)
        if days > 0:
            up_str = f"{days} day{'s' if days != 1 else ''}, {h:02d}:{m:02d}"
        elif h > 0:
            up_str = f"{h}:{m:02d}"
        else:
            up_str = f"{m} min"
        clock = time.strftime("%H:%M:%S", time.gmtime(now))
        if "-p" in p:
            parts = []
            if days:
                parts.append(f"{days} day{'s' if days != 1 else ''}")
            if h:
                parts.append(f"{h} hour{'s' if h != 1 else ''}")
            parts.append(f"{m} minute{'s' if m != 1 else ''}")
            return "up " + ", ".join(parts)
        if "-s" in p:
            return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(self.state.boot_time))
        return f" {clock} up {up_str},  1 user,  load average: 0.08, 0.04, 0.01"

    def _cmd_dmidecode(self, p: list[str]) -> str:
        """SMBIOS / DMI decode — always available on Lab Server shells."""
        mfr = getattr(self.state, "dmi_manufacturer", None) or "Dell Inc."
        prod = getattr(self.state, "dmi_product", None) or "PowerEdge R750"
        serial = getattr(self.state, "dmi_serial", None) or "CN7293672A"
        uuid = getattr(self.state, "dmi_uuid", None) or "4C4C4544-0058-3010-8058-B4C04F583232"
        # Parse `-t TYPE` / `--type TYPE` (dmidecode -t system, -t 1, …).
        type_tok = None
        for i, tok in enumerate(p[1:], start=1):
            if tok in ("-t", "--type") and i + 1 < len(p):
                type_tok = p[i + 1].lower()
                break
            if tok.startswith("--type="):
                type_tok = tok.split("=", 1)[1].lower()
                break
            if tok.startswith("-t") and len(tok) > 2:
                type_tok = tok[2:].lower()
                break
        bios = (
            "BIOS Information\n"
            "\tVendor: American Megatrends Inc.\n"
            "\tVersion: 2.14.0\n"
            "\tRelease Date: 03/15/2024\n"
        )
        system = (
            "System Information\n"
            f"\tManufacturer: {mfr}\n"
            f"\tProduct Name: {prod}\n"
            f"\tVersion: Not Specified\n"
            f"\tSerial Number: {serial}\n"
            f"\tUUID: {uuid}\n"
            "\tWake-up Type: Power Switch\n"
            "\tSKU Number: SKU=NotSpecified\n"
            "\tFamily: PowerEdge\n"
        )
        baseboard = (
            "Base Board Information\n"
            f"\tManufacturer: {mfr}\n"
            f"\tProduct Name: {prod}\n"
            f"\tSerial Number: {serial}\n"
        )
        if type_tok in (None, "", "0", "bios"):
            if type_tok in ("0", "bios"):
                return bios
        if type_tok in (None, "", "1", "system"):
            if type_tok in ("1", "system"):
                return system
        if type_tok in ("2", "baseboard", "board"):
            return baseboard
        if type_tok:
            # Unknown type — still return something recognizable rather than empty.
            return system
        return f"{bios}\n{system}\n{baseboard}"

    def _cmd_date(self, p: list[str]) -> str:
        from . import lw_misc
        utc = "-u" in p[1:] or "--utc" in p[1:]
        now = lw_misc.local_now(self.state)
        if utc:
            import datetime as _dtm
            now = now.astimezone(_dtm.timezone.utc)
        fmt = next((a[1:] for a in p[1:] if a.startswith("+")), None)
        if fmt is not None:
            return now.strftime(fmt)
        if "-I" in p[1:] or "--iso-8601" in p[1:]:
            return now.strftime("%Y-%m-%d")
        if "-R" in p[1:]:
            return now.strftime("%a, %d %b %Y %H:%M:%S %z")
        if "-s" in p[1:] or "--set" in p[1:]:
            return "date: cannot set date: Operation not permitted" if self.state.current_user != "root" else ""
        return now.strftime("%a %b %e %H:%M:%S %Z %Y")

    def _cmd_which(self, p: list[str]) -> str:
        # Serves `which`, `command -v`, and `type`. Resolves ONLY commands that
        # are genuinely present — base coreutils/base-system binaries plus any a
        # package install (dnf/apt/rpm) recorded — so an un-installed tool is
        # honestly reported as not found. `command -v` prints the bare path and
        # `type` prints "name is /path"; plain `which` prints the path.
        prog = p[0]
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return ""
        # `command -v name` — args after stripping options start with "-v".
        if prog == "command":
            args = [a for a in p[2:] if not a.startswith("-")] or args
        results = []
        missing = False
        for name in args:
            path = self.state.resolve_binary(name)
            if path is None:
                missing = True
                if prog == "which":
                    results.append(f"which: no {name} in ({self.state.env['PATH']})")
                # command -v / type print nothing for a miss.
                continue
            if prog == "type":
                results.append(f"{name} is {path}")
            else:
                results.append(path)
        if missing:
            self.state.last_exit_code = 1
        return "\n".join(results)

    def _cmd_env(self, p: list[str]) -> str:
        return "\n".join(f"{k}={v}" for k, v in self.state.env.items())

    def _cmd_export(self, p: list[str]) -> str:
        if len(p) > 1 and "=" in p[1]:
            k, v = p[1].split("=", 1)
            self.state.env[k] = v.strip('"')
        return ""

    def _cmd_su(self, p: list[str]) -> str:
        if "-c" in p[1:-1]:
            at = p.index("-c")
            names = [a for a in p[1:at] if not a.startswith("-")]
            target, previous = (names[0] if names else "root"), self.state.current_user
            if target not in self.state.users:
                self.state.last_exit_code = 1
                return f"su: user {target} does not exist"
            self.state.current_user = target
            try:
                return self.run(p[at + 1])
            finally:
                self.state.current_user = previous
        names = [a for a in p[1:] if not a.startswith("-")]
        user = names[0] if names else "root"
        from .shell_term import switch_user
        if not switch_user(self.state, user, any(a in ("-", "-l", "--login") for a in p[1:])):
            self.state.last_exit_code = 1
            return f"su: user {user} does not exist"
        return ""

    def _cmd_sudo(self, p: list[str]) -> str:
        args, target, shell_flag = list(p[1:]), "root", None
        while args and args[0].startswith("-"):
            flag = args.pop(0)
            if flag in ("-e", "--edit"):
                return self._cmd_sudoedit(["sudoedit", *args])
            if flag == "-u" and args:
                target = args.pop(0)
            elif flag in ("-i", "-s"):
                shell_flag = flag
            elif flag == "--":
                break
        if target not in self.state.users:
            self.state.last_exit_code = 1
            return f"sudo: unknown user {target}"
        from .shell_term import run_as, switch_user
        if not args:
            if shell_flag:
                switch_user(self.state, target, shell_flag == "-i")
                return ""
            self.state.last_exit_code = 1
            return "usage: sudo command"
        return run_as(self, target, shlex.join(args))

    def _cmd_journalctl(self, p: list[str]) -> str:
        unit = ""
        if "-u" in p:
            unit = p[p.index("-u") + 1].replace(".service", "")
        elif "--unit" in p:
            unit = p[p.index("--unit") + 1].replace(".service", "")
        host = self.state.hostname
        svc_runtime.sync(self.state)
        booted = svc_runtime.stamp(self.state.boot_time)
        recorded = [(u, f"{svc_runtime.stamp(ts)} {host} {ident}: {msg}")
                    for ts, u, ident, msg in svc_runtime.rt(self.state)["journal"]]
        kernel_only = "-k" in p or "--dmesg" in p

        if kernel_only:
            return "\n".join(
                f"{booted} {host} kernel: {msg}"
                for msg in [
                    f"Linux version {self.state.kernel}",
                    "Command line: BOOT_IMAGE=/vmlinuz root=/dev/mapper/rhel-root ro",
                    "systemd[1]: Reached target Multi-User System.",
                ]
            )

        if unit:
            svc = self.state.services.get(unit)
            if svc is None:
                # journalctl on an unknown unit prints a hint, not an error.
                return f"-- No entries --"
            lines = [
                f"{booted} {host} systemd[1]: Starting {svc.description}...",
            ]
            if svc.active == "failed":
                lines += [
                    f"{booted} {host} {unit}[891]: {unit}: main process exited, code=exited, status=1/FAILURE",
                    f"{booted} {host} systemd[1]: {unit}.service: Failed with result 'exit-code'.",
                    f"{booted} {host} systemd[1]: Failed to start {svc.description}.",
                ]
            elif svc.active == "active":
                lines += [
                    f"{booted} {host} {unit}[891]: Server startup complete.",
                    f"{booted} {host} systemd[1]: Started {svc.description}.",
                ]
            else:
                lines.append(f"{booted} {host} systemd[1]: {unit}.service: Deactivated successfully.")
            mine = [line for u, line in recorded if u == unit]
            if mine:
                lines = ([] if any("Starting" in line for line in mine) else lines) + mine
            out = self._journal_tail(lines, p)
            return out

        # No -u: a system-wide view (journalctl / -b / -xe / --no-pager).
        lines = [
            f"{booted} {host} kernel: Linux version {self.state.kernel}",
            f"{booted} {host} systemd[1]: Reached target Basic System.",
            f"{booted} {host} systemd[1]: Started OpenSSH server daemon.",
            f"{booted} {host} systemd[1]: Reached target Multi-User System.",
            f"{booted} {host} systemd[1]: Startup finished in 2.431s (kernel) + 4.102s (userspace).",
        ]
        for name, svc in self.state.services.items():
            if svc.active == "failed":
                lines.append(f"{booted} {host} systemd[1]: Failed to start {svc.description}.")
        lines += [line for _u, line in recorded]
        out = self._journal_tail(lines, p)
        return out

    @staticmethod
    def _journal_tail(lines: list[str], p: list[str]) -> str:
        """Apply -n / --lines to trim to the last N entries, like journalctl."""
        n = None
        for i, tok in enumerate(p):
            if tok in ("-n", "--lines") and i + 1 < len(p) and p[i + 1].isdigit():
                n = int(p[i + 1])
            elif tok.startswith("-n") and tok[2:].isdigit():
                n = int(tok[2:])
        if n is not None:
            lines = lines[-n:]
        return "\n".join(lines)

    def _cmd_dmesg(self, p: list[str]) -> str:
        extra = getattr(self.state, "dmesg_extra", [])
        base = [
            f"[    0.000000] Linux version {self.state.kernel}",
            "[    1.234567] systemd[1]: Reached target Multi-User System.",
        ]
        from .datacenter_bridge import kernel_lines

        return "\n".join(base + extra + kernel_lines(self.state.session_id, self.state.hostname))

    def _cmd_ip(self, p: list[str]) -> str:
        # Parse `ip [OPTIONS] OBJECT [COMMAND]` the way real iproute2 does: strip
        # global options and expand the ubiquitous abbreviations everyone types
        # (ip a / ip a s / ip a s eth0 / ip -br a / ip l / ip link / ip r).
        brief = False
        args: list[str] = []
        for a in p[1:]:
            if a in ("-br", "-brief", "-o", "-oneline"):
                brief = True
            elif a.startswith("-"):
                continue  # -4/-6/-c/-color/-s/-d/-human/-json etc: accepted, ignored
            else:
                args.append(a)
        obj = args[0].lower() if args else "addr"
        rest = args[1:]

        # ── addr / address (a, ad, addr, address) ──
        if obj in ("a", "ad", "addr", "address"):
            if rest and rest[0] in ("add",) and len(rest) >= 2:
                addr = rest[1]
                dev = rest[rest.index("dev") + 1] if "dev" in rest else "eth0"
                # Cross-tech: a NIC hot-added in VMware only appears after the guest
                # discovers it — reveal it on demand so the operator can configure it.
                if dev not in self.state.network_ifs:
                    self.state.reveal_bridge_nic()
                if dev not in self.state.network_ifs:
                    self.state.network_ifs[dev] = {"up": True, "addrs": []}
                if addr not in self.state.network_ifs[dev]["addrs"]:
                    self.state.network_ifs[dev]["addrs"].append(addr)
                    svc_runtime.rt(self.state).setdefault("added_addrs", {}).setdefault(dev, []).append(addr)
                return ""
            if rest and rest[0] in ("del", "delete") and len(rest) >= 2:
                addr = rest[1]
                dev = rest[rest.index("dev") + 1] if "dev" in rest else "eth0"
                ifc = self.state.network_ifs.get(dev)
                if ifc and addr in ifc.get("addrs", []):
                    ifc["addrs"].remove(addr)
                return ""
            # listing (ip a / ip a s / ip addr show [dev] NAME): reveal a NIC the
            # operator just added in VMware so `ip a` actually shows what they added.
            self.state.reveal_bridge_nic()
            dev_filter = None
            tail = [x for x in rest if x not in ("s", "sh", "show", "list", "ls", "dev")]
            if tail:
                dev_filter = tail[0]
            return self._render_ip_addr(brief=brief, dev=dev_filter)

        # ── link (l, li, link) ──
        if obj in ("l", "li", "link"):
            if rest and rest[0] == "set":
                devtoks = [x for x in rest[1:] if x not in ("up", "down", "dev")]
                dev = devtoks[0] if devtoks else "eth0"
                if dev not in self.state.network_ifs:
                    self.state.reveal_bridge_nic()
                if dev not in self.state.network_ifs:
                    self.state.network_ifs[dev] = {"up": True, "addrs": []}
                if "up" in rest:
                    self.state.network_ifs[dev]["up"] = True
                if "down" in rest:
                    self.state.network_ifs[dev]["up"] = False
                return ""
            self.state.reveal_bridge_nic()
            return self._render_ip_link(brief=brief)

        # ── route (r, ro, route) ──
        if obj in ("r", "ro", "route"):
            routes = []
            primary = self.state.network_ifs.get("eth0") or {}
            if primary.get("up", True) and primary.get("addrs", True):
                routes = ["default via 10.0.0.1 dev eth0 proto static",
                          "10.0.0.0/24 dev eth0 proto kernel scope link src 10.0.0.10"]
            return "\n".join(routes)

        # ── neigh / arp table (n, ne, neigh) ──
        if obj in ("n", "ne", "neigh", "neighbor", "neighbour"):
            return "10.0.0.1 dev eth0 lladdr 00:50:56:a1:b2:c3 REACHABLE"

        return ("Usage: ip [ -br ] OBJECT { COMMAND }\n"
                "where OBJECT := { addr | link | route | neigh }")

    def _nic_mac(self, name: str) -> str:
        if name == "lo":
            return "00:00:00:00:00:00"
        try:
            n = int("".join(ch for ch in name if ch.isdigit()) or "0")
        except ValueError:
            n = 0
        return f"00:50:56:a1:b2:{n:02x}"

    def _render_ip_addr(self, brief: bool = False, dev: str | None = None) -> str:
        items = list(self.state.network_ifs.items())
        if dev:
            items = [(n, d) for n, d in items if n == dev]
            if not items:
                return f'Device "{dev}" does not exist.'
        if brief:
            lines = []
            for name, data in items:
                state = "UP" if data.get("up", True) else "DOWN"
                if name == "lo":
                    state = "UNKNOWN"
                addrs = " ".join(data.get("addrs", []))
                lines.append(f"{name:<12} {state:<8} {addrs}")
            return "\n".join(lines)
        lines = []
        for idx, (name, data) in enumerate(self.state.network_ifs.items(), 1):
            if dev and name != dev:
                continue
            up = data.get("up", True)
            if name == "lo":
                flags = "LOOPBACK,UP,LOWER_UP"
            elif up:
                flags = "BROADCAST,MULTICAST,UP,LOWER_UP"
            else:
                flags = "NO-CARRIER,BROADCAST,MULTICAST,UP" if data.get("addrs") else "BROADCAST,MULTICAST"
            mtu = 65536 if name == "lo" else 1500
            st = "UP" if up else "DOWN"
            lines.append(f"{idx}: {name}: <{flags}> mtu {mtu} qdisc {'noqueue' if name=='lo' else 'fq_codel'} state {'UNKNOWN' if name=='lo' else st} group default")
            lines.append(f"    link/{'loopback' if name=='lo' else 'ether'} {self._nic_mac(name)} brd ff:ff:ff:ff:ff:ff")
            for addr in data.get("addrs", []):
                ip, _, prefix = addr.partition("/")
                if name == "lo":
                    lines.append(f"    inet {ip}/{prefix or '8'} scope host {name}")
                    lines.append("       valid_lft forever preferred_lft forever")
                else:
                    lines.append(f"    inet {ip}/{prefix or '24'} brd {ip.rsplit('.', 1)[0]}.255 scope global {name}")
                    lines.append("       valid_lft forever preferred_lft forever")
        return "\n".join(lines)

    def _render_ip_link(self, brief: bool = False) -> str:
        lines = []
        for idx, (name, data) in enumerate(self.state.network_ifs.items(), 1):
            up = data.get("up", True)
            if brief:
                lines.append(f"{name:<12} {'UP' if up else 'DOWN'}")
                continue
            if name == "lo":
                flags = "LOOPBACK,UP,LOWER_UP"
            elif up:
                flags = "BROADCAST,MULTICAST,UP,LOWER_UP"
            else:
                flags = "NO-CARRIER,BROADCAST,MULTICAST,UP"
            mtu = 65536 if name == "lo" else 1500
            st = "UP" if up else "DOWN"
            lines.append(f"{idx}: {name}: <{flags}> mtu {mtu} qdisc {'noqueue' if name=='lo' else 'fq_codel'} state {'UNKNOWN' if name=='lo' else st} mode DEFAULT group default")
            lines.append(f"    link/{'loopback' if name=='lo' else 'ether'} {self._nic_mac(name)} brd ff:ff:ff:ff:ff:ff")
        return "\n".join(lines)

    # Well-known service -> (proto, port) it listens on when active. Used by
    # ss/netstat/lsof so the socket table reflects which services are actually
    # running on the box, exactly as a real system does.
    _SERVICE_PORTS: dict[str, list[tuple[str, int]]] = {
        "sshd": [("tcp", 22)],
        "ssh": [("tcp", 22)],
        "apache2": [("tcp", 80)],
        "redis-server": [("tcp", 6379)],
        "postfix": [("tcp", 25)],
        "squid": [("tcp", 3128)],
        "smb": [("tcp", 445), ("tcp", 139)],
        "dnsmasq": [("tcp", 53), ("udp", 53)],
        "php-fpm": [],
        "nginx": [("tcp", 80)],
        "httpd": [("tcp", 80)],
        "haproxy": [("tcp", 80)],
        "mariadb": [("tcp", 3306)],
        "mysqld": [("tcp", 3306)],
        "postgresql": [("tcp", 5432)],
        "redis": [("tcp", 6379)],
        "memcached": [("tcp", 11211)],
        "named": [("tcp", 53), ("udp", 53)],
        "chronyd": [("udp", 123)],
        "vsftpd": [("tcp", 21)],
        "docker": [("tcp", 2375)],
        "nfs-server": [("tcp", 2049)],
    }

    def _something_listens(self, st, port: int) -> bool:
        """Whether an active service or an nginx `listen` line accepts TCP on this port."""
        for name, svc in st.services.items():
            if svc.active == "active" and ("tcp", port) in self._SERVICE_PORTS.get(name, []):
                return True
        nginx = st.services.get("nginx")
        if nginx and nginx.active == "active":
            conf = st.nginx_site_text() + "\n" + (st.read_file("/etc/nginx/nginx.conf") or "")
            listens = re.findall(r"(?m)^\s*listen\s+(?:\[::\]:|[\d.]+:)?(\d+)", conf)
            return str(port) in listens or port in (80, 443)
        return False

    def _listening_sockets(self) -> list[tuple[str, int, str]]:
        """Derive (proto, port, process) listeners from services that are active,
        so ss/netstat honestly reflect the running system. sshd is always up."""
        socks: list[tuple[str, int, str]] = []
        seen: set[tuple[str, int]] = set()
        for name, svc in self.state.services.items():
            if svc.active != "active":
                continue
            for proto, port in self._SERVICE_PORTS.get(name, []):
                if (proto, port) not in seen:
                    seen.add((proto, port))
                    socks.append((proto, port, "dockerd" if name == "docker" else name))
        socks.sort(key=lambda s: (s[0], s[1]))
        return socks

    def _cmd_ss(self, p: list[str]) -> str:
        flags = "".join(a[1:] for a in p[1:] if a.startswith("-") and not a.startswith("--"))
        want_tcp = "t" in flags
        want_udp = "u" in flags
        # Neither -t nor -u: ss shows every family (incl. unix); default listing
        # here focuses on the internet sockets learners care about, plus unix.
        if not want_tcp and not want_udp:
            want_tcp = want_udp = True
        listen_only = "l" in flags
        show_proc = "p" in flags
        numeric = "n" in flags  # accepted; ports are already numeric here
        socks = self._listening_sockets()
        netid = want_tcp and want_udp  # with one socket type ss leaves the column out
        header = "Netid  State   Recv-Q  Send-Q      Local Address:Port      Peer Address:Port  Process"
        lines = [header if netid else header[7:]]
        for proto, port, proc in socks:
            if proto == "tcp" and not want_tcp:
                continue
            if proto == "udp" and not want_udp:
                continue
            state = "LISTEN" if proto == "tcp" else "UNCONN"
            local = f"0.0.0.0:{port}"
            peer = "0.0.0.0:*"
            pid = svc_runtime.unit_info(self.state, proc)[0] or next(
                (pr.pid for pr in self.state.processes if proc in pr.command), 891)
            proc_col = f'users:(("{proc}",pid={pid},fd=3))' if show_proc else ""
            lines.append(
                (f"{proto:<6} " if netid else "") + f"{state:<7} {'0':<7} {'0':<11} {local:>19}      {peer:<15}  {proc_col}".rstrip()
            )
        # A listening UDP socket for chrony's client side is UNCONN, handled above.
        _ = (listen_only, numeric)
        return "\n".join(lines)

    def _server_state(self):
        """Canonical primary/server state for remote checks from client terminals."""
        engine = getattr(self, "_engine", None)
        if engine:
            return engine.shell.state
        return self.state

    # curl flags that consume the following token, so it is never the URL.
    _CURL_VALUE_FLAGS = (
        "--unix-socket", "--abstract-unix-socket", "-H", "--header", "-X", "--request",
        "-d", "--data", "--data-raw", "-o", "--output", "-u", "--user", "-A",
        "--user-agent", "-e", "--referer", "--connect-timeout", "-m", "--max-time",
    )

    @staticmethod
    def _curl_flag_value(p: list[str], *names: str) -> str:
        for i, tok in enumerate(p):
            for n in names:
                if tok == n and i + 1 < len(p):
                    return p[i + 1]
                if tok.startswith(n + "="):
                    return tok.split("=", 1)[1]
        return ""

    @classmethod
    def _curl_url_arg(cls, p: list[str]) -> str:
        """Last positional argument — the URL, even behind `-s --unix-socket X`."""
        url = ""
        skip = False
        for tok in p[1:]:
            if skip:
                skip = False
                continue
            if tok.startswith("-"):
                skip = tok in cls._CURL_VALUE_FLAGS
                continue
            url = tok
        return url

    @staticmethod
    def _docker_api_path(url: str) -> str:
        """Request path out of a curl URL.

        Handles `http://localhost/v1.43/containers/json?all=1`, docker's own
        docs form `http:/v1.43/containers/json`, and a bare `/info`.
        """
        rest = url.split("://", 1)[-1]
        slash = rest.find("/")
        return rest[slash:] if slash != -1 else "/"

    def _cmd_curl_docker_socket(self, p: list[str]) -> str:
        """`curl --unix-socket /var/run/docker.sock http://localhost/...`.

        Routes to the same DockerState the `docker` CLI drives, so the Engine
        API and the CLI can never disagree inside one lab session.
        """
        url = self._curl_url_arg(p)
        if not url:
            return "curl: try 'curl --help' or 'curl --manual' for more information"

        engine = getattr(self, "_engine", None)
        docker = getattr(engine, "docker", None)
        # No docker persona on this box: nothing is bound to the socket at all.
        if docker is None:
            return "curl: (7) Couldn't connect to server"

        # Same reflection the `docker` handler does — `systemctl stop docker`
        # must take the REST API down too, not just the CLI.
        svc = self.state.services.get("docker")
        if svc is not None:
            docker.daemon_running = svc.active == "active"

        status, body = docker.engine_api(self._docker_api_path(url))
        if status == 503:
            # curl never gets an HTTP response here — connect() to the socket
            # fails, so it prints a transport error, not the daemon's JSON.
            return "curl: (7) Couldn't connect to server"
        if isinstance(body, str):
            # /_ping answers text/plain "OK", not JSON.
            return body
        # Real curl prints the daemon's compact JSON, unindented and unspaced.
        return json.dumps(body, separators=(",", ":"))

    def _cmd_curl_prometheus(self, p: list[str]) -> str:
        """`curl http://localhost:9090/api/v1/query?query=up` → monitoring_engine."""
        url = self._curl_url_arg(p)
        if not url:
            return "curl: try 'curl --help' or 'curl --manual' for more information"
        sid = getattr(self.state, "session_id", "") or ""
        broken: dict = {}
        try:
            from apps.vmware_sim import monitoring_engine as me
            if sid:
                entry = me._load_session(str(sid))
                if entry and isinstance(entry.get("state"), dict):
                    broken = entry["state"].get("broken") or {}
            status, body = me.prometheus_http_api(url, broken)
        except Exception:
            return "curl: (7) Failed to connect to localhost port 9090: Connection refused"
        if status == 404:
            # Real curl still prints the JSON error body for HTTP APIs.
            return json.dumps(body, separators=(",", ":"))
        if isinstance(body, str):
            return body
        return json.dumps(body, separators=(",", ":"))

    def _cmd_curl_kubernetes(self, p: list[str]) -> str:
        """`curl https://127.0.0.1:6443/api/v1/pods` → k8s_engine.kubernetes_http_api."""
        url = self._curl_url_arg(p)
        if not url:
            return "curl: try 'curl --help' or 'curl --manual' for more information"
        sid = getattr(self.state, "session_id", "") or ""
        cluster: dict = {}
        try:
            from apps.vmware_sim import k8s_engine as ke
            if sid:
                entry = ke._load_session(str(sid))
                if entry and isinstance(entry.get("state"), dict):
                    cluster = entry["state"]
                else:
                    ke.get_state(str(sid))  # the company's cluster, created on first use
                    cluster = ke._load_session(str(sid))["state"]
            status, body = ke.kubernetes_http_api(url, cluster)
        except Exception:
            return "curl: (7) Failed to connect to localhost port 6443: Connection refused"
        if isinstance(body, str):
            return body
        return json.dumps(body, separators=(",", ":"))

    def _cmd_curl_rest_sql(self, p: list[str]) -> str:
        """`curl http://localhost:8088/api/products` → playground REST-over-SQL."""
        url = self._curl_url_arg(p)
        if not url:
            return "curl: try 'curl --help' or 'curl --manual' for more information"
        method = "GET"
        for i, tok in enumerate(p):
            if tok in ("-X", "--request") and i + 1 < len(p):
                method = p[i + 1].upper()
                break
        sid = getattr(self.state, "session_id", "") or "rhel-rest"
        try:
            from apps.labs.playground_engine import rest_http_api
            status, body = rest_http_api(sid, method, url, None)
        except Exception:
            return "curl: (7) Failed to connect to localhost port 8088: Connection refused"
        if status == 204:
            return ""
        if isinstance(body, str):
            return body
        return json.dumps(body, separators=(",", ":"))

    def _cmd_curl_jira(self, p: list[str]) -> str:
        """`curl http://jira:8089/rest/api/3/issue/KAN-1` → jira_rest_api."""
        url = self._curl_url_arg(p)
        if not url:
            return "curl: try 'curl --help' or 'curl --manual' for more information"
        method = "GET"
        for i, tok in enumerate(p):
            if tok in ("-X", "--request") and i + 1 < len(p):
                method = p[i + 1].upper()
                break
        try:
            from apps.jira_integration.jira_rest import jira_rest_api
            status, body = jira_rest_api(url, method=method)
        except Exception:
            return "curl: (7) Failed to connect to jira port 8089: Connection refused"
        if status == 204:
            return ""
        if isinstance(body, str):
            return body
        return json.dumps(body, separators=(",", ":"))

    def _cmd_curl(self, parts: list[str]) -> str:
        out = self._curl_output(parts)
        failed = re.match(r"curl: \((\d+)\)", str(out))
        if failed:
            self.state.last_exit_code = int(failed.group(1))
        return out

    def _curl_output(self, p: list[str]) -> str:
        sock = self._curl_flag_value(p, "--unix-socket", "--abstract-unix-socket")
        if sock.endswith("docker.sock"):
            return self._cmd_curl_docker_socket(p)

        url = self._curl_url_arg(p) or (p[-1] if p else "")
        # Prometheus HTTP API before the generic localhost→nginx handler.
        if ":9090" in url or "/api/v1/query" in url:
            return self._cmd_curl_prometheus(p)
        # Kubernetes apiserver (Y3) — :6443 or classic API paths.
        if (
            ":6443" in url
            or "/apis/apps/v1/" in url
            or re.search(r"/api/v1/(namespaces/[^/]+/)?pods", url)
            or re.search(r"/api/v1/(namespaces/[^/]+/)?services", url)
        ):
            return self._cmd_curl_kubernetes(p)
        # REST-over-SQL teaching API (Y3) — playground sqlite products/orders.
        if "/api/products" in url or "/api/orders" in url or ":8088" in url:
            return self._cmd_curl_rest_sql(p)
        # Jira Cloud REST v3 teaching surface.
        if "/rest/api/3/" in url or ":8089" in url:
            return self._cmd_curl_jira(p)

        st = self.state
        if any(x in url for x in ("10.0.0.10", "primary")):
            st = self._server_state()
        elif "localhost" in url or "127.0.0.1" in url:
            st = self.state
        else:
            host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
            return f"curl: (6) Could not resolve host: {host}"

        port = re.match(r"(?:[a-z]+://)?[^/:]+:(\d+)", url)
        if port and not self._something_listens(st, int(port.group(1))):
            return f"curl: (7) Failed to connect to localhost port {port.group(1)}: Connection refused"

        if "localhost" in url or "127.0.0.1" in url or "10.0.0.10" in url or "://" in url:
            nginx = st.services.get("nginx")
            if nginx and nginx.active == "active":
                if not st.firewall.is_port_open(80):
                    return "curl: (7) Failed to connect to host port 80: Connection refused"
                sites = st.nginx_site_text()
                if "listn" in sites:
                    return "curl: (52) Empty reply from server"
                if "--head" in p or any(a[:1] == "-" and a[:2] != "--" and "I" in a for a in p[1:]):
                    return "HTTP/1.1 200 OK\nServer: nginx\nContent-Type: text/html\nConnection: keep-alive"
                if "root /var/www/wrong" in sites:
                    html = st.read_file("/var/www/wrong/index.html") or ""
                    if "Wrong Site" in html:
                        return "<html><body><h1>Wrong Site</h1></body></html>"
                if "root /var/www/html" in sites:
                    html = st.read_file("/var/www/html/index.html") or ""
                    if html.strip():
                        return html.strip() if html.startswith("<") else f"<html><body>{html}</body></html>"
                return "<html><body><h1>Welcome to nginx!</h1></body></html>"
            return "curl: (7) Failed to connect to localhost port 80: Connection refused"
        return f"curl: (6) Could not resolve host: {url}"

    def _cmd_nginx(self, p: list[str]) -> str:
        # nginx is only a real command once its package (or an nginx scenario
        # preset) has put the binary on the box.
        if self.state.resolve_binary("nginx") is None:
            self.state.last_exit_code = 127
            return "bash: nginx: command not found"
        if len(p) > 1 and p[1] == "-t":
            cfg = self.state.read_file("/etc/nginx/nginx.conf")
            if cfg is None:
                # Installed but no config yet — nginx bails opening the main conf.
                self.state.last_exit_code = 1
                return ("nginx: [emerg] open() \"/etc/nginx/nginx.conf\" failed "
                        "(2: No such file or directory)")
            bad = [(f, t) for f, t in [*self.state.nginx_site_files(), ("/etc/nginx/nginx.conf", cfg)] if "listn" in t]
            if bad:
                self.state.last_exit_code = 1
                bad_file, text = bad[0]
                line = next(n for n, row in enumerate(text.splitlines(), 1) if "listn" in row)
                return ("nginx: [emerg] unknown directive \"listn\" in "
                        f"{bad_file}:{line}\n"
                        "nginx: configuration file /etc/nginx/nginx.conf test failed")
            return ("nginx: the configuration file /etc/nginx/nginx.conf syntax is ok\n"
                    "nginx: configuration file /etc/nginx/nginx.conf test is successful")
        return "nginx: invalid option"

    def _cmd_pwck(self, p: list[str]) -> str:
        passwd = self.state.read_file("/etc/passwd") or ""
        for line in passwd.splitlines():
            if line and line.count(":") < 6:
                return f"pwck: line {line}: malformed entry"
        return "pwck: no errors"

    def _cmd_getent(self, p: list[str]) -> str:
        # getent <database> [key ...] — `database` is the FIRST argument. With no
        # key, dump the whole map; with keys, return only matching lines (and
        # exit 2 if none of the requested keys resolve, like real getent).
        if len(p) < 2:
            self.state.last_exit_code = 1
            return "Usage: getent [option]... database [key ...]"
        database = p[1]
        keys = p[2:]
        if database == "passwd":
            content = self.state.read_file("/etc/passwd") or ""
        elif database == "group":
            content = self.state.read_file("/etc/group") or ""
        elif database in ("hosts", "ahosts"):
            content = self.state.read_file("/etc/hosts") or ""
        else:
            self.state.last_exit_code = 1
            return f"Unknown database: {database}"
        lines = [ln for ln in content.splitlines() if ln.strip()]
        if not keys:
            return "\n".join(lines)
        matched = []
        for key in keys:
            for ln in lines:
                name = ln.split(":", 1)[0]
                # passwd/group: match by name or numeric uid/gid in field 3.
                fields = ln.split(":")
                uid = fields[2] if len(fields) > 2 else ""
                if name == key or uid == key:
                    matched.append(ln)
        if database == "passwd":
            sid = getattr(self.state, "session_id", None)
            matched += [company_env.passwd_line(a) for a in
                        (company_env.directory_user(sid, k) for k in keys
                         if not any(ln.split(":", 1)[0] == k for ln in matched)) if a]
        if not matched:
            self.state.last_exit_code = 2
            return ""
        self.state.last_exit_code = 0
        return "\n".join(matched)

    def _cmd_clear(self, p: list[str]) -> str:
        return "\x1b[2J\x1b[H"

    def _cmd_history(self, p: list[str]) -> str:
        from . import shell_term
        return shell_term.cmd_history(self, p)

    def _cmd_jobs(self, p: list[str]) -> str:
        from . import shell_term
        return shell_term.cmd_jobs(self, p)

    def _cmd_fg(self, p: list[str]) -> str:
        from . import shell_term
        return shell_term.cmd_fg(self, p)

    def _cmd_bg(self, p: list[str]) -> str:
        from . import shell_term
        return shell_term.cmd_bg(self, p)

    def _cmd_wait(self, p: list[str]) -> str:
        from . import shell_term
        return shell_term.cmd_wait(self, p)

    def _cmd_disown(self, p: list[str]) -> str:
        from . import shell_term
        return shell_term.cmd_disown(self, p)

    def _cmd_man(self, p: list[str]) -> str:
        from . import man_pages
        out, code = man_pages.man(self, p)
        self.state.last_exit_code = code
        return out

    def _cmd_help(self, p: list[str]) -> str:
        return (
            "FixitLab RHEL 9 Lab Server — full Linux command set:\n"
            "  files: ls cd cat cp mv rm mkdir touch sed grep find tar chmod chown\n"
            "  users: useradd passwd pwck getent su sudo\n"
            "  services: systemctl service journalctl nginx curl\n"
            "  packages: dnf yum rpm dracut (patching)\n"
            "  boot: grub2-mkconfig grub2-install reboot\n"
            "  docker kubectl mysql psql python3 firewall-cmd nmcli virsh\n"
            "  Arrow keys, Home/End, and command history supported in terminal."
        )

    @staticmethod
    def _assume_yes(p: list[str]) -> bool:
        """dnf/yum honour -y / --assumeyes / -q -y etc."""
        return any(a in ("-y", "--assumeyes") for a in p)

    def _cmd_dnf(self, p: list[str]) -> str:
        words = [a for a in p[1:] if not a.startswith("-")]
        sub = words[0] if words else ""
        names = words[1:]
        state = self.state
        if "--version" in p:
            return (f"{pkgsys.split(state, 'dnf')[0]}\n  Installed: {pkgsys.nevra(state, 'dnf')}\n"
                    f"  Installed: {pkgsys.nevra(state, 'rpm')}")
        if sub in ("update", "upgrade", "update-minimal"):
            return self._dnf_upgrade(p, names)
        if sub == "check-update":
            if getattr(state, "patching_done", False):
                return ""
            from .boot_sequence import NEW_KERNEL
            pending = [("kernel.x86_64", NEW_KERNEL.rsplit(".", 1)[0]), ("glibc.x86_64", "2.34-125.el9"),
                       ("systemd.x86_64", "252-46.el9")]
            state.last_exit_code = 100
            return "\n".join(f"{n:<39} {v:<32} rhel-9-baseos" for n, v in pending)
        if sub == "list":
            return self._dnf_list(p, names)
        if sub in ("install", "localinstall", "groupinstall"):
            if state.current_user != "root":
                state.last_exit_code = 1
                return "Error: This command has to be run with superuser privileges (under the root user on most systems)."
            if not names:
                state.last_exit_code = 1
                return "Error: Need to pass a list of pkgs to install"
            from .catalogs import unknown_packages
            missing = unknown_packages(self, names)
            if missing:
                state.last_exit_code = 1
                return ("Updating Subscription Management repositories.\n" +
                        "\n".join(f"No match for argument: {n}" for n in missing) +
                        "\nError: Unable to find a match: " + " ".join(missing))
            return self._dnf_install(names, assume_yes=self._assume_yes(p))
        if sub in ("remove", "erase", "autoremove"):
            if sub != "autoremove" and not names:
                state.last_exit_code = 1
                return "Error: Need to pass a list of pkgs to remove"
            return pkgcmds.dnf_remove(self, p, names, auto_only=sub == "autoremove")
        if sub in ("reinstall", "downgrade"):
            return self._dnf_reinstall(p, sub, names)
        if sub == "repolist":
            return ("repo id                         status\n"
                    "rhel-9-for-x86_64-baseos-rpms   enabled\n"
                    "rhel-9-for-x86_64-appstream-rpms enabled")
        if sub == "info":
            return self._dnf_info(names)
        if sub == "search":
            return self._dnf_search(names)
        if sub in ("provides", "whatprovides"):
            return self._dnf_provides(names)
        if sub == "repoquery":
            key = names and pkgsys.canon(state, names[0])
            if "-l" in p and key:
                return "\n".join(path for path, _k in pkgsys.files_of(state, key))
            state.last_exit_code = 1
            return "dnf repoquery: this lab terminal models `repoquery -l NAME` for installed packages"
        if sub == "clean":
            return "0 files removed"
        if sub == "makecache":
            return "Metadata cache created."
        if sub == "module":
            return self._dnf_module(words[1:])
        if sub == "history":
            return pkgcmds.dnf_history(state, names)
        state.last_exit_code = 1
        return f"No such command: {sub}. Please use /usr/bin/dnf --help"

    def _dnf_list(self, p: list[str], names: list[str]) -> str:
        from .rhel_os import PACKAGE_CATALOG
        mode = next((m for m in ("installed", "available", "updates", "all") if m in names or f"--{m}" in p), "")
        patterns = [n for n in names if n != mode]
        state = self.state
        if mode == "installed" or (not mode and patterns and any(pkgsys.canon(state, n) for n in patterns)):
            return pkgcmds.dnf_list_installed(state, patterns)
        if mode == "updates":
            return ""
        avail = [n for n in sorted(PACKAGE_CATALOG) if n not in state.installed_packages
                 and (not patterns or any(fnmatch.fnmatchcase(n, x) for x in patterns))]
        if not avail:
            state.last_exit_code = 1
            return "Error: No matching Packages to list"
        return "\n".join(["Available Packages"] + [
            f"{n + '.' + PACKAGE_CATALOG[n].arch:<39} {self._pkg_ver(n):<32} rhel-9-appstream" for n in avail])

    def _dnf_upgrade(self, p: list[str], names: list[str]) -> str:
        state = self.state
        if state.current_user != "root":
            state.last_exit_code = 1
            return "Error: This command has to be run with superuser privileges (under the root user on most systems)."
        patched = ("kernel", "glibc", "systemd")
        if getattr(state, "patching_done", False) or (names and not any(n.startswith(patched) for n in names)):
            return "Dependencies resolved.\nNothing to do.\nComplete!"
        state.patching_done = True
        engine = getattr(self, "_engine", None)
        if engine and engine.boot:
            engine.boot.patching_done = True
        from .boot_sequence import PATCHING_OUTPUT, NEW_KERNEL, OLD_KERNEL
        kept = svc_runtime.rt(state)
        old = state.installed_packages.get("kernel", f"kernel-{OLD_KERNEL}")[len("kernel-"):]
        kept.setdefault("old_kernels", []).append(old)
        kept["kernel_pending"] = NEW_KERNEL
        state.installed_packages.update({"kernel": f"kernel-{NEW_KERNEL}", "glibc": "glibc-2.34-125.el9.x86_64",
                                         "systemd": "systemd-252-46.el9.x86_64"})
        pkgsys.record(state, " ".join(p[1:]), [("Installed", "kernel", state.installed_packages["kernel"]),
                                               ("Upgraded", "glibc", state.installed_packages["glibc"]),
                                               ("Upgraded", "systemd", state.installed_packages["systemd"])])
        return PATCHING_OUTPUT.format(old_kernel=OLD_KERNEL, new_kernel=NEW_KERNEL)

    def _dnf_reinstall(self, p: list[str], sub: str, names: list[str]) -> str:
        state = self.state
        keys = [pkgsys.canon(state, n) for n in names]
        if not names or None in keys:
            state.last_exit_code = 1
            return ("Error: Need to pass a list of pkgs" if not names else
                    f"No match for argument: {names[keys.index(None)]}\nError: No packages marked for {sub}.")
        if sub == "downgrade":
            state.last_exit_code = 1
            return f"Error: No older version of {names[0]} is in the repositories of this lab."
        for key in keys:
            state.register_package_service(key)
            pkgsys.materialize(state, key)
        pkgsys.record(state, " ".join(p[1:]), [("Reinstall", k, pkgsys.nevra(state, k)) for k in keys])
        return "Dependencies resolved.\nReinstalled:\n" + "\n".join(f"  {pkgsys.nevra(state, k)}" for k in keys) + "\nComplete!"

    def _dnf_module(self, args: list[str]) -> str:
        """`dnf module`: AppStream streams, with the enabled one remembered for this lab."""
        streams = {"nodejs": ("18", "20"), "postgresql": ("13", "15", "16"), "nginx": ("1.22", "1.24"), "python39": ("3.9",)}
        from .lw_core import lx

        enabled = lx(self.state).setdefault("dnf_modules", {})
        verb, specs = (args[0] if args else "list"), args[1:]
        if verb == "list":
            rows = ["Red Hat Enterprise Linux 9 for x86_64 - AppStream (RPMs)", "Name          Stream      Summary"]
            rows += [f"{name:<13} {v + (' [e]' if enabled.get(name) == v else ''):<11} {name} module"
                     for name, versions in streams.items() if not specs or name in specs for v in versions]
            return "\n".join(rows + ["", "Hint: [d]efault, [e]nabled, [x]disabled, [i]nstalled"])
        if verb not in ("enable", "reset", "disable", "info"):
            self.state.last_exit_code = 1
            return f"No such command: module {verb}. Please use /usr/bin/dnf --help"
        if not specs:
            self.state.last_exit_code = 1
            return "Error: Need to pass a list of modules"
        out = []
        for spec in specs:
            name, _, stream = spec.partition(":")
            if name not in streams or (stream and stream not in streams[name]):
                self.state.last_exit_code = 1
                return f"Error: Problems in request:\nmissing groups or modules: {spec}"
            if verb == "enable":
                if enabled.get(name, stream) != stream and stream:
                    self.state.last_exit_code = 1
                    return f"Error: It is not possible to switch enabled streams of module '{name}'. Reset the module first."
                enabled[name] = stream or streams[name][-1]
                out.append(f"Enabling module streams:\n {name}  {enabled[name]}")
            elif verb == "info":
                out.append(f"Name        : {name}\nStreams     : {', '.join(streams[name])}")
            else:
                enabled.pop(name, None)
                out.append(f"{'Resetting' if verb == 'reset' else 'Disabling'} modules:\n {name}")
        return "\n".join(out + ["Complete!"])

    def _dnf_info(self, names: list[str]) -> str:
        from .rhel_os import PACKAGE_CATALOG, resolve_package_name
        if not names:
            self.state.last_exit_code = 1
            return "Error: Need to pass a package name to info"
        out = []
        for n in names:
            canon = resolve_package_name(n)
            spec = PACKAGE_CATALOG.get(canon)
            installed = canon in self.state.installed_packages or n in self.state.installed_packages
            if spec is None and not installed:
                out.append(f"Error: No matching Packages to list")
                self.state.last_exit_code = 1
                continue
            ver = spec.version if spec else self._pkg_ver(n)
            rel = spec.release if spec else "1.el9"
            arch = spec.arch if spec else "x86_64"
            summary = (spec.summary if spec and spec.summary else f"{n} package")
            size = (spec.size_kb if spec else 512)
            out.append(
                f"{'Installed' if installed else 'Available'} Packages\n"
                f"Name         : {canon}\n"
                f"Version      : {ver}\n"
                f"Release      : {rel}\n"
                f"Architecture : {arch}\n"
                f"Size         : {self._fmt_size(size)}\n"
                f"Source       : {canon}-{ver}-{rel}.src.rpm\n"
                f"Repository   : {'@System' if installed else 'rhel-9-appstream'}\n"
                f"Summary      : {summary}\n"
                f"URL          : https://www.redhat.com\n"
                f"License      : GPLv2+\n"
                f"Description  : {summary}"
            )
        return "\n\n".join(out)

    def _dnf_search(self, terms: list[str]) -> str:
        from .rhel_os import PACKAGE_CATALOG
        if not terms:
            return "Error: no search terms"
        term = terms[0].lower()
        hits = [(n, s) for n, s in PACKAGE_CATALOG.items()
                if term in n.lower() or term in (s.summary or "").lower()]
        if not hits:
            return f"No matches found for: {term}"
        lines = [f"================ Name & Summary Matched: {term} ================"]
        for n, s in sorted(hits):
            lines.append(f"{n}.{s.arch} : {s.summary}")
        return "\n".join(lines)

    def _dnf_provides(self, args: list[str]) -> str:
        from .rhel_os import PACKAGE_CATALOG
        if not args:
            return "Error: no arguments"
        query = args[0]
        bname = query.rstrip("/").split("/")[-1]
        out = []
        for n, spec in PACKAGE_CATALOG.items():
            for binname, binpath in spec.binaries:
                if binpath == query or binname == bname or query in binpath:
                    nvra = self.state.catalog_nvra(n)
                    repo = "@System" if n in self.state.installed_packages else "rhel-9-appstream"
                    out.append(f"{nvra} : {spec.summary}\nRepo        : {repo}\nMatched from:\nFilename    : {binpath}")
        if not out:
            return f"Error: No Matches found"
        return "\n".join(out)

    def _dnf_install(self, names: list[str], assume_yes: bool) -> str:
        """Render a realistic dnf transaction and (on confirm) really install."""
        from .rhel_os import PACKAGE_CATALOG, resolve_package_name
        state = self.state
        # Build the full install plan (deps first) across every requested pkg,
        # de-duplicated, skipping anything already installed.
        plan: list[str] = []
        seen: set[str] = set()
        for name in names:
            for step in state.resolve_install_plan(name):
                if step not in seen:
                    seen.add(step)
                    plan.append(step)
        header = "Updating Subscription Management repositories.\n" \
                 "Last metadata expiration check: 0:00:01 ago on Fri 14 Jun 2026 10:00:00 AM UTC."
        if not plan:
            already = [resolve_package_name(n) for n in names]
            msg = "\n".join(
                f"Package {state.installed_packages.get(n, self._pkg_nvra(n))} is already installed."
                for n in already)
            return f"{header}\n{msg}\nDependencies resolved.\nNothing to do.\nComplete!"

        def _size_kb(n: str) -> int:
            spec = PACKAGE_CATALOG.get(n)
            return spec.size_kb if spec else 512

        def _arch(n: str) -> str:
            spec = PACKAGE_CATALOG.get(n)
            return spec.arch if spec else "x86_64"

        # Dependency-resolution table.
        rows = [
            "================================================================================",
            f" {'Package':<26} {'Arch':<6} {'Version':<17} {'Repository':<19} Size",
            "================================================================================",
            "Installing:",
        ]
        repo = "rhel-9-appstream"
        for n in plan:
            rows.append(
                f" {n:<26} {_arch(n):<6} {self._pkg_ver(n):<17} {repo:<19} "
                f"{self._fmt_size(_size_kb(n))}"
            )
        total_kb = sum(_size_kb(n) for n in plan)
        installed_kb = int(total_kb * 3.4)  # unpacked footprint is larger
        rows += [
            "",
            "Transaction Summary",
            "================================================================================",
            f"Install  {len(plan)} Package{'s' if len(plan) != 1 else ''}",
            "",
            f"Total download size: {self._fmt_size(total_kb)}",
            f"Installed size: {self._fmt_size(installed_kb)}",
        ]
        table = "\n".join(header.split("\n")) + "\nDependencies resolved.\n" + "\n".join(rows)

        def _commit() -> str:
            newly = state.install_package(names[0])
            for extra in names[1:]:
                newly += [x for x in state.install_package(extra) if x not in newly]
            pkgsys.record(state, "install " + " ".join(["-y", *names] if assume_yes else names),
                          [("Installed", n, pkgsys.nevra(state, n)) for n in newly])
            # newly may differ from plan if two names shared a dep; render `plan`.
            return self._render_transaction(plan)

        if not assume_yes:
            # The shell supports a follow-up input turn (see RHELShell.run's
            # pending_confirm handling), so pause for a genuine [y/N] answer.
            state.pending_confirm = {
                "on_confirm": _commit,
                "default": "n",
                "abort_code": 1,
                "abort_message": "Operation aborted.",
            }
            return table + "\n\nIs this ok [y/N]: "
        return table + "\n\n" + _commit()

    def _render_transaction(self, plan: list[str]) -> str:
        """Render the download/transaction-check/install/verify tail after the
        user confirmed (or passed -y). Assumes install_package already ran."""
        lines = ["Downloading Packages:"]
        n_total = len(plan)
        for idx, name in enumerate(plan, 1):
            nvra = self.state.installed_packages.get(name, self._pkg_nvra(name))
            lines.append(f"({idx}/{n_total}): {nvra}.rpm{'':<20} 100% |{'█' * 10}| ")
        lines += [
            "--------------------------------------------------------------------------------",
            "Running transaction check",
            "Transaction check succeeded.",
            "Running transaction test",
            "Transaction test succeeded.",
            "Running transaction",
        ]
        step = 1
        steps_total = n_total * 2
        for name in plan:
            nvra = self.state.installed_packages.get(name, self._pkg_nvra(name))
            body = nvra.rsplit(".", 1)[0] if "." in nvra else nvra  # strip .arch
            lines.append(f"  Installing : {body:<50} {step}/{steps_total}")
            step += 1
        for name in plan:
            nvra = self.state.installed_packages.get(name, self._pkg_nvra(name))
            body = nvra.rsplit(".", 1)[0] if "." in nvra else nvra
            lines.append(f"  Verifying  : {body:<50} {step}/{steps_total}")
            step += 1
        lines.append("")
        lines.append("Installed:")
        for name in plan:
            lines.append(f"  {self.state.installed_packages.get(name, self._pkg_nvra(name))}")
        lines.append("")
        lines.append("Complete!")
        return "\n".join(lines)

    @staticmethod
    def _fmt_size(kb: int) -> str:
        """Render a size the way dnf does: k for < 1 MB, M otherwise."""
        if kb < 1024:
            return f"{kb} k"
        return f"{kb / 1024:.1f} M"

    def _pkg_nvra(self, name: str) -> str:
        """Full NVRA for a package (catalog version if known, else a 1.0.0 stub)."""
        return self.state.catalog_nvra(name)

    def _pkg_ver(self, name: str) -> str:
        """version-release for a package (from the DB if installed, else catalog)."""
        nvra = self.state.installed_packages.get(name) or self._pkg_nvra(name)
        # strip leading "name-" and trailing ".arch"
        body = nvra[len(name) + 1:] if nvra.startswith(name + "-") else nvra
        return body.rsplit(".", 1)[0] if "." in body else body

    def _rpm_nvra(self, name: str) -> str:
        # Retained for compatibility; delegates to the catalog-aware version.
        return self._pkg_nvra(name)

    def _cmd_rpm(self, p: list[str]) -> str:
        return self._answer(pkgcmds.rpm(self, p))

    def _cmd_dpkg(self, p: list[str]) -> str:
        return self._answer(pkgcmds.dpkg(self, p))

    def _cmd_apt_cache(self, p: list[str]) -> str:
        return self._answer(pkgcmds.apt_cache(self, p))

    def _answer(self, out) -> str:
        self.state.last_exit_code = getattr(out, "code", 0)
        return str(out)

    # ── Debian/Ubuntu apt parity (shares the same package catalog) ──
    @staticmethod
    def _apt_assume_yes(p: list[str]) -> bool:
        return any(a in ("-y", "--yes", "--assume-yes") for a in p)

    def _cmd_apt(self, p: list[str]) -> str:
        # Subcommand is the first non-option arg after the program name.
        args = p[1:]
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub in ("update",):
            return ("Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease\n"
                    "Reading package lists... Done")
        if sub in ("upgrade", "dist-upgrade", "full-upgrade"):
            return ("Reading package lists... Done\n"
                    "Building dependency tree... Done\n"
                    "Reading state information... Done\n"
                    "Calculating upgrade... Done\n"
                    "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")
        if sub == "list":
            return self._answer(pkgcmds.apt_list(self.state, args))
        if sub == "show":
            return self._answer(pkgcmds.apt_show(self, [a for a in args[args.index("show") + 1:] if not a.startswith("-")]))
        if sub in ("search", "policy"):
            return self._answer(pkgcmds.apt_cache(self, ["apt-cache", *args]))
        if sub == "install":
            idx = args.index("install")
            names = [a for a in args[idx + 1:] if not a.startswith("-")]
            if not names:
                return "E: You must give at least one package to install"
            return self._apt_install(names, assume_yes=self._apt_assume_yes(p))
        if sub in ("remove", "purge", "autoremove"):
            idx = args.index(sub)
            names = [a for a in args[idx + 1:] if not a.startswith("-")]
            return self._answer(pkgcmds.apt_remove(self, names, sub, self._apt_assume_yes(p)))
        self.state.last_exit_code = 100
        return f"E: Invalid operation {sub}"

    def _apt_install(self, names: list[str], assume_yes: bool) -> str:
        from .catalogs import unknown_packages
        missing = unknown_packages(self, names)
        if missing:
            self.state.last_exit_code = 100
            return ("Reading package lists... Done\nBuilding dependency tree... Done\n" +
                    "\n".join(f"E: Unable to locate package {n}" for n in missing))
        from .rhel_os import PACKAGE_CATALOG, resolve_package_name
        state = self.state
        if state.current_user != "root":
            state.last_exit_code = 100
            return ("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)\n"
                    "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?")
        plan: list[str] = []
        requested_canon = [resolve_package_name(n) for n in names]
        seen: set[str] = set()
        for name in names:
            for step in state.resolve_install_plan(name):
                if step not in seen:
                    seen.add(step)
                    plan.append(step)
        head = ("Reading package lists... Done\n"
                "Building dependency tree... Done\n"
                "Reading state information... Done")
        if not plan:
            return f"{head}\n{names[-1]} is already the newest version.\n" \
                   "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."
        # apt calls the deps (packages not explicitly requested) "additional".
        additional = [n for n in plan if n not in requested_canon]
        newpkgs = plan
        lines = [head]
        if additional:
            lines.append("The following additional packages will be installed:")
            lines.append("  " + " ".join(pkgsys.display_name(state, n) for n in additional))
        lines.append("The following NEW packages will be installed:")
        lines.append("  " + " ".join(pkgsys.display_name(state, n) for n in newpkgs))

        def _size_kb(n: str) -> int:
            spec = PACKAGE_CATALOG.get(n)
            return spec.size_kb if spec else 512

        total_kb = sum(_size_kb(n) for n in plan)
        disk_kb = int(total_kb * 3.4)
        lines.append(
            f"0 upgraded, {len(newpkgs)} newly installed, 0 to remove and 0 not upgraded."
        )
        lines.append(f"Need to get {self._apt_size(total_kb)} of archives.")
        lines.append(
            f"After this operation, {self._apt_size(disk_kb)} of additional disk space will be used."
        )
        body = "\n".join(lines)

        def _commit() -> str:
            newly: list[str] = []
            for name in names:
                newly += state.install_package(name)
            pkgsys.record(state, "install " + " ".join(["-y", *names] if assume_yes else names),
                          [("Installed", n, pkgsys.nevra(state, n)) for n in newly])
            return self._render_apt_transaction(plan)

        if not assume_yes:
            state.pending_confirm = {
                "on_confirm": _commit,
                "default": "y",           # apt defaults to Yes ([Y/n])
                "abort_code": 1,
                "abort_message": "Abort.",
            }
            return body + "\nDo you want to continue? [Y/n] "
        return body + "\n" + _commit()

    def _render_apt_transaction(self, plan: list[str]) -> str:
        from .rhel_os import PACKAGE_CATALOG
        lines = []
        n_total = len(plan)
        for idx, key in enumerate(plan, 1):
            spec = PACKAGE_CATALOG.get(key)
            name, ver = pkgsys.display_name(self.state, key), pkgsys.deb_version(self.state, key)
            lines.append(
                f"Get:{idx} http://archive.ubuntu.com/ubuntu jammy/main amd64 "
                f"{name} amd64 {ver} [{self._apt_size((spec.size_kb if spec else 512))}]"
            )
        lines.append("Fetched archives in 1s")
        shown = [(pkgsys.display_name(self.state, k), pkgsys.deb_version(self.state, k)) for k in plan]
        for name, ver in shown:
            lines.append(f"Selecting previously unselected package {name}.")
            lines.append(f"Unpacking {name} ({ver}) ...")
        for name, ver in shown:
            lines.append(f"Setting up {name} ({ver}) ...")
        lines.append("Processing triggers for man-db (2.10.2-1) ...")
        lines.append("Processing triggers for libc-bin (2.35-0ubuntu3) ...")
        return "\n".join(lines)

    @staticmethod
    def _apt_size(kb: int) -> str:
        """apt reports sizes in kB / MB (decimal-ish, matching apt's wording)."""
        if kb < 1000:
            return f"{kb} kB"
        return f"{kb / 1024:.1f} MB"

    def _cmd_docker(self, p: list[str]) -> str:
        """`docker` on a lab whose modules do not already register an engine: the same daemon model, per shell."""
        from types import SimpleNamespace

        from .docker_state import DockerState
        from .simulation_modules import _handle_docker

        engine = getattr(self, "_docker_engine", None)
        if engine is None:
            engine = self._docker_engine = SimpleNamespace(docker=DockerState(getattr(self.state, "scenario_slug", "") or ""),
                                                           _container_running=False)
        out = _handle_docker(engine, p, " ".join(p), self)
        self.state.last_exit_code = getattr(out, "code", 1 if str(out).startswith(("Error", "docker:", "Cannot connect")) else 0)
        return out

    def k8s_cluster(self):
        """The cluster kubectl, istioctl and linkerd all see."""
        from .k8s_cluster import K8sCluster

        engine = getattr(self, "_engine", None)
        if getattr(engine, "lab_session_id", None):
            from apps.vmware_sim import k8s_terminal

            view = k8s_terminal.cluster_view(engine)
            if view is not None:
                return view
        if getattr(engine, "cluster", None) is not None:
            return engine.cluster
        if not hasattr(self, "_k8s_cluster"):
            slug = getattr(self.state, "scenario_slug", "") or ""
            sid = getattr(self.state, "session_id", "") or ""
            self._k8s_cluster = K8sCluster(slug, session_id=sid)
        cluster = self._k8s_cluster
        if sid := getattr(self.state, "session_id", "") or "":
            cluster.session_id = sid
            cluster.sync_from_vmware_bridge()
        return cluster

    def _company_kubectl(self, session_id: str, p: list[str]) -> str:
        """kubectl in a hardware session: the cluster the Kubernetes console and the data center view read."""
        from apps.vmware_sim import k8s_engine

        files = {}
        for flag, value in zip(p, p[1:]):
            if flag in ("-f", "--filename"):
                text = self.state.read_file(value)
                if text is not None:
                    files[value] = text
        res = k8s_engine.run_command(session_id, shlex.join(p), getattr(self.state, "scenario_slug", "") or "", files)
        self.state.last_exit_code = res["exit_code"]
        return res["output"]

    def _cmd_kubectl(self, p: list[str]) -> str:
        from .simulation_modules import _handle_kubectl

        engine = getattr(self, "_engine", None)
        sid = getattr(engine, "lab_session_id", "") or getattr(self.state, "session_id", "") or ""
        if sid and getattr(engine, "simulation_type", "") in ("baremetal", "datacenter", "vmware"):
            return self._company_kubectl(str(sid), p)
        # `kubectl -n ns get pods`: global flags may come before the subcommand.
        lead, rest = [], list(p[1:])
        while rest and rest[0].startswith("-"):
            flag = rest.pop(0)
            lead.append(flag)
            if flag in ("-n", "--namespace", "--context", "--kubeconfig") and rest:
                lead.append(rest.pop(0))
        if rest:
            p = [p[0], *rest, *lead]
        if getattr(engine, "lab_session_id", None):
            from apps.vmware_sim import k8s_terminal

            if k8s_terminal.follows_lab(engine):
                from .simulation_modules import _general_kubectl

                out = _general_kubectl(engine, self, p, shlex.join(p))
                self.state.last_exit_code = out.code
                return out
        cluster = self.k8s_cluster()
        if callable(getattr(cluster, "sync_hardware", None)):
            cluster.sync_hardware()
        line = " ".join(p)
        out = _handle_kubectl(cluster, p, line, self)
        if out is None:
            self.state.last_exit_code = 1
            return f'error: unknown command "{p[1] if len(p) > 1 else ""}" for "kubectl"'
        if out.startswith(("error:", "Error from server")):
            self.state.last_exit_code = 1
        return out

    def _cmd_aws(self, p: list[str]) -> str:
        from .aws_cli import run

        out = run(self, p)
        self.state.last_exit_code = out.code
        return out

    def _cmd_argocd(self, p: list[str]) -> str:
        """GitOps Argo CD CLI — reads /opt/gitops application state."""
        args = [a for a in p[1:] if not a.startswith("-")]
        app = self.state.read_file("/opt/gitops/application.yaml") or ""
        if not args or args[0] in ("version", "--help", "help"):
            return "argocd: v2.10.0+lab\n"
        if args[:2] == ["cluster", "list"]:
            return ("SERVER                          NAME        VERSION  STATUS      MESSAGE  PROJECT\n"
                    "https://kubernetes.default.svc  in-cluster  1.29     Successful")
        if args[:2] == ["proj", "list"]:
            return "NAME     DESCRIPTION  DESTINATIONS  SOURCES\ndefault               *,*           *"
        if args[0] == "app" and len(args) >= 2:
            sub = args[1]
            name = args[2] if len(args) > 2 else "webapp"
            if sub == "list":
                status = "OutOfSync" if "OutOfSync" in app else "Synced"
                health = "Degraded" if "Degraded" in app else "Healthy"
                return f"NAME     CLUSTER  STATUS     HEALTH\n{name:<8} in-cluster  {status:<10} {health}"
            if sub in ("get", "diff", "sync") and not app:
                self.state.last_exit_code = 1
                return (f'FATA[0000] rpc error: code = NotFound desc = error getting application: '
                        f'applications.argoproj.io "{name}" not found')
            if sub in ("get", "diff"):
                if "OutOfSync" in app:
                    return f"===== {name} =====\nSTATUS: OutOfSync\nHEALTH: Degraded\n*** live ≠ desired (edit /opt/gitops/application.yaml or sync)"
                return f"===== {name} =====\nSTATUS: Synced\nHEALTH: Healthy"
            if sub == "sync":
                if app and "OutOfSync" in app:
                    fixed = app.replace("OutOfSync", "Synced").replace("Degraded", "Healthy")
                    self.state.write_file("/opt/gitops/application.yaml", fixed)
                return f"Application '{name}' synced"
        self.state.last_exit_code = 2
        return f'Error: unknown command "{" ".join(args)}" for "argocd"'

    def _cmd_flux(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        ks = self.state.read_file("/opt/gitops/flux-kustomization.yaml") or ""
        if not args or args[0] in ("version", "--help", "help"):
            return "flux: v2.2.0+lab\n"
        if args[0] == "get" and len(args) >= 2:
            kind = args[1]
            ready = "False" if 'status: "False"' in ks or "reconciliation failed" in ks else "True"
            return f"NAME  READY  MESSAGE\napps  {ready}   {'reconciliation failed' if ready == 'False' else 'Applied revision'}"
        if args[0] in ("get", "reconcile") and not ks:
            self.state.last_exit_code = 1
            return '✗ no Flux objects found on this cluster (Flux is not bootstrapped here)'
        if args[0] == "reconcile":
            if ks and "reconciliation failed" in ks:
                fixed = ks.replace('status: "False"', 'status: "True"').replace(
                    "reconciliation failed", "Applied revision main@sha1"
                )
                self.state.write_file("/opt/gitops/flux-kustomization.yaml", fixed)
            return "◎ annotating GitRepository\n✔ reconciliation triggered"
        self.state.last_exit_code = 2
        return f'✗ unknown command "{" ".join(args)}" for "flux"'

    def _cmd_az(self, p: list[str]) -> str:
        from .cloud_cli import azure

        return azure(self, p)

    def _cmd_gcloud(self, p: list[str]) -> str:
        from .cloud_cli import gcloud

        return gcloud(self, p)

    def _cmd_gsutil(self, p: list[str]) -> str:
        from .cloud_cli import gcloud

        return gcloud(self, p)

    def _cmd_database(self, p: list[str]) -> str:
        from . import db_cli

        out = db_cli.run(self, p)
        self.state.last_exit_code = out.code
        return out

    def _cmd_python3(self, p: list[str]) -> str:
        args = p[1:]
        if not args:
            return "Python 3.9.18 (main, Jan 24 2024, 00:00:00) [GCC 11.4.1] on linux"
        if args[0] in ("-V", "--version"):
            return "Python 3.9.18"
        if args[0] == "-c":
            if len(args) < 2:
                self.state.last_exit_code = 2
                return "Argument expected for the -c option"
            return self._run_python_source(args[1], "<string>", ["-c", *args[2:]])
        if args[0] == "-m" and len(args) > 1 and args[1] in ("unittest", "json.tool"):
            driver = f"import runpy, sys\nsys.argv = {['python3 -m ' + args[1], *args[2:]]!r}\nrunpy.run_module({args[1]!r}, run_name='__main__', alter_sys=False)\n"
            return self._run_python_source(driver, "<module>", ["-m", *args[1:]])
        if not args[0].startswith("-"):
            source = self.state.read_file(args[0])
            if source is None:
                self.state.last_exit_code = 2
                path = self.state.resolve_path(args[0])
                return f"python3: can't open file '{path}': [Errno 2] No such file or directory"
            return self._run_python_source(source, args[0], args)
        self.state.last_exit_code = 2
        return f"python3: option {args[0]} is not supported in this lab terminal"

    def _run_python_source(self, source: str, name: str, argv: list[str]) -> str:
        """Run the learner's Python for real, but only where the OS sandbox can confine it (see learner_sandbox)."""
        from .py_labs import can_run_python, run_python

        if not can_run_python():
            self.state.last_exit_code = 1
            return "python3: running Python is not available in this lab terminal on this computer; use a coding lab"

        driver = (f"sys.argv = {argv!r}\n"
                  f"code = compile({source!r}, {name!r}, 'exec')\n"
                  "try:\n    exec(code, {'__name__': '__main__'})\n"
                  "except SystemExit:\n    raise\n"
                  "except BaseException as exc:\n"
                  "    tb = exc.__traceback__.tb_next\n"
                  "    traceback.print_exception(type(exc), exc, tb)\n    sys.exit(1)\n")
        try:
            compile(source, name, "exec")
        except SyntaxError as exc:
            self.state.last_exit_code = 1
            return "".join(traceback.format_exception_only(SyntaxError, exc)).rstrip()
        # The script sees the files under the current directory, and what it writes or removes there stays that way.
        files = self._project_files()
        changes: dict = {}
        code, out, err, timed_out = run_python(files, driver, changes=changes)
        root = self.state.cwd.rstrip("/")
        for rel, content in (changes.get("changed") or {}).items():
            parent = root
            for part in rel.split("/")[:-1]:
                parent += "/" + part
                if not self.state.is_dir(parent):
                    self.state._mkdir(parent)
            self.state.write_file(f"{root}/{rel}", content)
        for rel in changes.get("deleted") or []:
            self.state.vfs.pop(f"{root}/{rel}", None)
        self.state.last_exit_code = 124 if timed_out else code
        text = (out or "") + (err or "")
        return (text + "\n^C (stopped after the time limit)" if timed_out else text).rstrip("\n")

    def _project_files(self) -> dict[str, str]:
        """{relative path: text} of the files under the current directory, for a program run there (bounded)."""
        root = self.state.cwd.rstrip("/")
        files: dict[str, str] = {}
        total = 0
        if not root:
            return files  # running from / must not copy the whole machine
        for path in sorted(self.state.vfs):
            if not path.startswith(root + "/") or len(files) >= 200:
                continue
            node = self.state.vfs[path]
            if isinstance(node, dict) and node.get("type") != "file":
                continue
            content = self.state.read_file(path)
            if content is None or total + len(content) > 1024 * 1024:
                continue
            total += len(content)
            files[path[len(root) + 1:]] = content
        return files

    def _cmd_pip3(self, p: list[str]) -> str:
        from .catalogs import pip_command

        out = pip_command(self, p)
        self.state.last_exit_code = getattr(out, "code", 0)
        return out

    def _cmd_find(self, p: list[str]) -> str:
        # find [PATH...] [EXPR]. Parse the leading path(s), then the -name /
        # -iname / -type / -maxdepth predicates that learners actually use.
        import fnmatch
        args = p[1:]
        paths: list[str] = []
        name_pat = None
        iname_pat = None
        type_filter = None
        maxdepth = None
        i = 0
        # Leading operands until the first predicate (a token starting with -).
        while i < len(args) and not args[i].startswith("-"):
            paths.append(args[i])
            i += 1
        while i < len(args):
            tok = args[i]
            if tok in ("-name",) and i + 1 < len(args):
                name_pat = args[i + 1]; i += 2; continue
            if tok in ("-iname",) and i + 1 < len(args):
                iname_pat = args[i + 1]; i += 2; continue
            if tok == "-type" and i + 1 < len(args):
                type_filter = args[i + 1]; i += 2; continue
            if tok == "-maxdepth" and i + 1 < len(args):
                maxdepth = int(args[i + 1]) if args[i + 1].isdigit() else None; i += 2; continue
            # -print / other predicates: ignored (default action is print).
            i += 1
        if not paths:
            paths = ["."]

        results: list[str] = []
        errors: list[str] = []
        for path in paths:
            base = self.state.resolve_path(path)
            base_norm = base.rstrip("/") or "/"
            if not (base_norm == "/" or self.state.file_exists(base_norm) or self.state.is_dir(base_norm)
                    or any(fp.startswith(base_norm + "/") for fp in self.state.vfs)):
                errors.append(f"find: '{path}': No such file or directory")
                continue
            # Collect every dir and file under (and including) base.
            candidates: set[str] = set()
            if self.state.file_exists(base_norm) or self.state.is_dir(base_norm):
                candidates.add(base_norm)
            prefix = base_norm + "/" if base_norm != "/" else "/"
            for fp in self.state.vfs:
                if fp == base_norm or fp.startswith(prefix) or base_norm == "/":
                    candidates.add(fp)
                    # Add implicit parent directories too.
                    parts = fp.split("/")
                    for k in range(1, len(parts)):
                        candidates.add("/".join(parts[:k]) or "/")
            for cand in candidates:
                if base_norm != "/" and cand != base_norm and not cand.startswith(prefix):
                    continue
                if maxdepth is not None:
                    depth = cand[len(base_norm):].count("/") if base_norm != "/" else cand.count("/")
                    if depth > maxdepth:
                        continue
                is_dir = self.state.is_dir(cand)
                if type_filter == "f" and is_dir:
                    continue
                if type_filter == "d" and not is_dir:
                    continue
                bname = cand.split("/")[-1] or "/"
                if name_pat is not None and not fnmatch.fnmatch(bname, name_pat):
                    continue
                if iname_pat is not None and not fnmatch.fnmatch(bname.lower(), iname_pat.lower()):
                    continue
                results.append(cand if base_norm != "." else cand)
        results = sorted(set(results))
        # Real find prints nothing (exit 0) when there are no matches, and exits 1 after an error.
        if errors:
            self.state.last_exit_code = 1
        return "\n".join(errors + results)

    def _cmd_awk(self, p: list[str]) -> str:
        """Support the common awk forms: `{print $N}`, `-F sep`, and `/pat/`.

        Reads from a file argument or piped stdin. Falls back to printing input
        lines untouched for unsupported programs rather than erroring.
        """
        field_sep = None
        args = p[1:]
        program = None
        file_arg = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "-F" and i + 1 < len(args):
                field_sep = args[i + 1]
                i += 2
                continue
            if tok.startswith("-F"):
                field_sep = tok[2:]
                i += 1
                continue
            if program is None:
                program = tok
            elif file_arg is None and not tok.startswith("-"):
                file_arg = tok
            i += 1

        if program is None:
            return ""
        program = program.strip()

        # Source lines: file arg wins, else piped stdin, else nothing.
        if file_arg is not None:
            content = self.state.read_file(file_arg)
            if content is None:
                return f"awk: can't open file {file_arg}"
            lines = content.splitlines()
        else:
            lines = self._stdin_lines() or []

        # Optional /pattern/ guard, optionally followed by an action block.
        pat = None
        m = re.match(r"^/(.*?)/\s*(\{.*\})?\s*$", program)
        if m:
            try:
                pat = re.compile(m.group(1))
            except re.error:
                pat = None
            action = m.group(2) or "{print $0}"
        else:
            action = program

        def split_fields(ln: str) -> list[str]:
            if field_sep:
                return ln.split(field_sep)
            return ln.split()

        out_lines: list[str] = []
        print_m = re.match(r"^\{\s*print\s*(.*?)\s*\}$", action)
        for ln in lines:
            if pat is not None and not pat.search(ln):
                continue
            if print_m is None:
                # Unsupported action — emulate the default {print $0}.
                out_lines.append(ln)
                continue
            spec = print_m.group(1).strip()
            fields = split_fields(ln)
            if spec in ("", "$0"):
                out_lines.append(ln)
                continue
            # Build the printed record from $N tokens and literal separators.
            rendered_parts: list[str] = []
            for piece in spec.split(","):
                piece = piece.strip()
                fm = re.match(r"^\$(\d+)$", piece)
                if fm:
                    n = int(fm.group(1))
                    if n == 0:
                        rendered_parts.append(ln)
                    elif 1 <= n <= len(fields):
                        rendered_parts.append(fields[n - 1])
                    else:
                        rendered_parts.append("")
                elif piece == "NF":
                    rendered_parts.append(str(len(fields)))
                else:
                    rendered_parts.append(piece.strip('"'))
            out_lines.append(" ".join(rendered_parts))
        return "\n".join(out_lines)

    def _cmd_sort(self, p: list[str]) -> str:
        p = self._short_form(p, {"reverse": "-r", "numeric-sort": "-n", "unique": "-u", "ignore-case": "-f", "key": "-k", "field-separator": "-t"})
        letters, files, key_field, separator = "", [], 0, None
        words = iter(p[1:])
        for word in words:
            if word.startswith("-k"):
                spec = word[2:] or next(words, "")
                found = re.match(r"(\d+)", spec)
                key_field = int(found[1]) if found else 0
                letters += "".join(c for c in spec if c in "nr")
            elif word.startswith("-t"):
                separator = word[2:] or next(words, "") or None
            elif word.startswith("-") and len(word) > 1:
                letters += word[1:]
            else:
                files.append(word)
        if files:
            lines = (self.state.read_file(files[-1]) or "").splitlines()
        elif self._stdin_lines() is not None:
            lines = self._stdin_lines()
        else:
            return ""

        def key(line: str):
            text = line
            if key_field:
                parts = line.split(separator)
                text = (separator or " ").join(parts[key_field - 1:])
            if "f" in letters:
                text = text.upper()
            if "n" in letters:
                number = re.match(r"\s*-?\d+(\.\d+)?", text)
                return (float(number[0]) if number else 0.0, line)  # equal numbers: the whole line decides, as GNU does
            return (text, line)

        ordered = sorted(lines, key=key, reverse="r" in letters)
        if "u" in letters:
            seen, unique = set(), []
            for line in ordered:
                mark = key(line)[0]
                if mark not in seen:
                    seen.add(mark)
                    unique.append(line)
            ordered = unique
        return "\n".join(ordered)

    # long option -> the short letter it stands for ("" : accepted, changes nothing here)
    _TAR_LONG = {"create": "c", "extract": "x", "get": "x", "list": "t", "gzip": "z", "gunzip": "z", "ungzip": "z",
                 "bzip2": "j", "xz": "J", "zstd": "", "auto-compress": "a", "verbose": "v", "file": "f", "directory": "C",
                 "exclude": "E", "exclude-from": "X", "preserve-permissions": "p", "same-permissions": "p",
                 "absolute-names": "P", "same-owner": "", "no-same-owner": "", "numeric-owner": "", "acls": "", "xattrs": "",
                 "selinux": "", "one-file-system": "", "overwrite": "", "wildcards": "", "totals": ""}

    def _cmd_tar(self, p: list[str]) -> str:
        """Create/extract tar archives inside the VFS.

        The archive payload is stored as a JSON manifest (path -> content) so
        extraction can faithfully rebuild the captured files/dirs. Supports
        -c/-x/-t with -z, -v, -f <archive>, -C <dir> and --exclude, in short, long or old style.
        """
        import json
        flags = ""
        archive = None
        change_dir = None
        members: list[str] = []
        patterns: list[str] = []
        words = list(p[1:])
        if words and re.fullmatch(r"[cxtrzjJvfpPCXa]+", words[0]):  # `tar czf`: the first word is the options
            cluster = words.pop(0)
            # each letter that takes a value takes the next unused word, in the order the letters are written
            lead, takes = [], [ch for ch in cluster if ch in "fCX"]
            for ch in takes:
                if words:
                    lead += ["-" + ch, words.pop(0)]
            rest = "".join(ch for ch in cluster if ch not in "fCX")
            words = (["-" + rest] if rest else []) + lead + words

        def usage(text: str) -> str:
            self.state.last_exit_code = 64
            return f"tar: {text}\nTry 'tar --help' or 'tar --usage' for more information."

        queue = iter(words)
        for tok in queue:
            if tok.startswith("--"):
                name, eq, value = tok[2:].partition("=")
                if name not in self._TAR_LONG:
                    return usage(f"unrecognized option '{tok}'")
                letters, glued = self._TAR_LONG[name], value if eq else None
            elif tok.startswith("-") and tok != "-":
                letters, glued = tok[1:], None
            else:
                members.append(tok)
                continue
            for at, ch in enumerate(letters):
                if ch not in "fCXE":
                    flags += ch
                    continue
                value = glued if glued is not None else (letters[at + 1:] or next(queue, None))
                if value is None:
                    return usage(f"option requires an argument -- '{ch}'")
                if ch == "f":
                    archive = value
                elif ch == "C":
                    change_dir = value
                elif ch == "E":
                    patterns.append(value)
                else:
                    listed = self.state.read_file(value)
                    if listed is None:
                        self.state.last_exit_code = 2
                        return f"tar: {value}: Cannot open: No such file or directory"
                    patterns += [line for line in listed.splitlines() if line]
                break
        verbose = "v" in flags

        def excluded(path: str) -> bool:  # GNU matches an unanchored pattern against any part of the name
            parts = [x for x in path.split("/") if x]
            return any(fnmatch.fnmatchcase(text, pattern.rstrip("/")) for pattern in patterns
                       for i in range(len(parts)) for j in range(i + 1, len(parts) + 1)
                       for text in ["/".join(parts[i:j]), "/" + "/".join(parts[:j])])

        create = "c" in flags
        extract = "x" in flags
        listing = "t" in flags
        if not archive:
            return "tar: refusing to read archive contents from terminal"

        if create:
            manifest: dict[str, str] = {}
            mtimes: dict[str, float] = {}
            for member in members:
                ap = self.state.resolve_path(member if not change_dir or member.startswith("/")
                                             else change_dir.rstrip("/") + "/" + member)
                if excluded(member):
                    continue
                name = posixpath.normpath(member).lstrip("/") or "."
                if self.state.is_dir(ap):
                    prefix = ap.rstrip("/") + "/"
                    manifest[name] = "\0DIR\0"
                    mtimes[name] = self.state.file_mtime(ap)
                    for path in sorted(self.state.vfs):
                        if path.startswith(prefix) and not excluded(member.rstrip("/") + "/" + path[len(prefix):]):
                            node = self.state.vfs.get(path)
                            kept = name + "/" + path[len(prefix):]
                            mtimes[kept] = self.state.file_mtime(path)
                            if isinstance(node, dict) and node.get("type") == "dir":
                                manifest[kept] = "\0DIR\0"
                            else:
                                manifest[kept] = self.state.read_file(path) or ""
                else:
                    content = self.state.read_file(ap)
                    if content is None:
                        self.state.last_exit_code = 2
                        return (f"tar: {member}: Cannot stat: No such file or directory\n"
                                "tar: Exiting with failure status due to previous errors")
                    manifest[name] = content
                    mtimes[name] = self.state.file_mtime(ap)
            self.state.write_file(archive, "TARSIM1\n" + json.dumps({**manifest, "\0mtimes": mtimes}))
            stripped = ["tar: Removing leading `/' from member names"] if any(m.startswith("/") for m in members) else []
            return "\n".join(stripped + (members if verbose else []))

        if extract or listing:
            raw = self.state.read_file(archive)
            if raw is None:
                self.state.last_exit_code = 2
                return f"tar: {archive}: Cannot open: No such file or directory\ntar: Error is not recoverable: exiting now"
            if not raw.startswith("TARSIM1\n"):
                return f"tar: {archive}: not a recognized archive (lab)"
            try:
                manifest = json.loads(raw[len("TARSIM1\n"):])
            except json.JSONDecodeError:
                return f"tar: {archive}: corrupt archive"
            mtimes = manifest.pop("\0mtimes", {})
            base = self.state.resolve_path(change_dir) if change_dir else self.state.cwd
            names = []
            for path, content in manifest.items():
                if excluded(path):
                    continue
                target = self.state.resolve_path(base.rstrip("/") + "/" + path.lstrip("/"))
                if listing:
                    folder = content == "\0DIR\0"
                    shown = path.lstrip("/") + ("/" if folder else "")
                    if verbose:
                        when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(mtimes.get(path) or self.state.file_mtime(path)))
                        shown = (f"{'drwxr-xr-x' if folder else '-rw-r--r--'} root/root "
                                 f"{0 if folder else len(content):>9} {when} {shown}")
                    names.append(shown)
                    continue
                names.append(path.lstrip("/") + ("/" if content == "\0DIR\0" else ""))
                if content == "\0DIR\0":
                    self.state._mkdir(target)
                else:
                    self.state.write_file(target, content)
            return "\n".join(names) if (verbose or listing) else ""

        return "tar: you must specify one of the -c, -x, or -t options"

    def _cmd_ln(self, p: list[str]) -> str:
        p = self._short_form(p, {"symbolic": "-s", "force": "-f", "no-dereference": "-n"})
        flags = "".join(a[1:] for a in p[1:] if a.startswith("-") and len(a) > 1)
        words = [a for a in p[1:] if not a.startswith("-")]
        if not words:
            self.state.last_exit_code = 1
            return "ln: missing file operand\nTry 'ln --help' for more information."
        target, name = words[0], words[-1] if len(words) > 1 else words[0].rstrip("/").split("/")[-1]
        kind = "symbolic link" if "s" in flags else "hard link"
        at = self.state.resolve_path(name)
        here = self.state.vfs.get(at)
        link_itself = "n" in flags and (here or {}).get("type") == "symlink"
        if self.state.is_dir(at) and not link_itself:
            name = name.rstrip("/") + "/" + target.rstrip("/").split("/")[-1]
            at = self.state.resolve_path(name)
        parent, _, leaf = at.rpartition("/")
        at = self.state.follow(parent or "/").rstrip("/") + "/" + leaf
        source = self.state.vfs.get(self.state.resolve_path(target))
        failed = f"ln: failed to create {kind} '{name}': "
        if "s" not in flags:
            if self.state.is_dir(target):
                self.state.last_exit_code = 1
                return f"ln: {target}: hard link not allowed for directory"
            if source is None:
                self.state.last_exit_code = 1
                return f"ln: failed to access '{target}': No such file or directory"
        if at in self.state.vfs:
            if "f" not in flags:
                self.state.last_exit_code = 1
                return failed + "File exists"
            del self.state.vfs[at]
        if not self.state.is_dir(at.rpartition("/")[0] or "/"):
            self.state.last_exit_code = 1
            return failed + "No such file or directory"
        if "s" in flags:
            self.state.vfs[at] = {"type": "symlink", "symlink": True, "target": target, "mode": "777",
                                  "owner": self.state.current_user, "group": self.state.current_user}
            self.state._stamp(at)  # noqa: SLF001
        else:
            self.state.vfs[at] = source  # two names for one file
        return ""

    def _cmd_crontab(self, p: list[str]) -> str:
        user = self.state.current_user
        if "-u" in p[1:-1]:
            user = p[p.index("-u") + 1]
        path = f"/var/spool/cron/{user}"
        current = self.state.read_file(path)
        if "-l" in p:
            if current is None:
                self.state.last_exit_code = 1
                return f"no crontab for {user}"
            return current.rstrip("\n")
        if "-r" in p:
            if current is None:
                self.state.last_exit_code = 1
                return f"no crontab for {user}"
            self._remove_path(path)
            return ""
        if "-e" in p:
            from .editor_mode import crontab
            return crontab(self, user)
        source = next((a for a in p[1:] if not a.startswith("-") and a != user), None)
        table = self.state.read_file(source) if source else getattr(self, "_stdin", None)
        if table is None:
            self.state.last_exit_code = 1
            return f"crontab: {source}: No such file or directory" if source else "crontab: usage error: file name or - expected"
        self.state.write_file(path, table.rstrip("\n") + "\n")
        svc_runtime.note(self.state, "crond", "crontab", f"({user}) REPLACE ({user})")
        return ""

    def _cmd_firewall(self, p: list[str]) -> str:
        line = " ".join(p)
        fw = self.state.firewall
        permanent = "--permanent" in line
        daemon = self.state.services.get("firewalld")
        running = daemon is None or daemon.active == "active"
        if "--state" in line:
            self.state.last_exit_code = 0 if running else 252
            return "running" if running else "not running"
        if not running:
            self.state.last_exit_code = 252
            return "FirewallD is not running"
        if "--list-all" in line:
            return fw.list_all(permanent=permanent)
        if "--reload" in line:
            return fw.reload()
        if "--add-port" in line:
            port_tok = None
            for tok in p:
                if tok.startswith("--add-port="):
                    port_tok = tok.split("=", 1)[1]
                elif "/" in tok and tok[0].isdigit():
                    port_tok = tok
            if port_tok:
                fw.add_port(port_tok, permanent=permanent)
                if not permanent:
                    return "success"
                return "success"
        if "--add-service" in line:
            svc_tok = None
            for tok in p:
                if tok.startswith("--add-service="):
                    svc_tok = tok.split("=", 1)[1]
                elif tok not in ("firewall-cmd", "--add-service", "--permanent", "--zone=public") and not tok.startswith("-"):
                    svc_tok = tok
            if svc_tok:
                fw.add_service(svc_tok, permanent=permanent)
                return "success"
        if "--list-ports" in line:
            listed = [ln for ln in fw.list_all(permanent=permanent).splitlines() if ln.strip().startswith("ports:")]
            return listed[0].split(":", 1)[1].strip() if listed else ""
        if "--get-active-zones" in line:
            return f"public\n  interfaces: eth0"
        return "success"

    def _nmcli_modify(self, words: list[str]):
        """`nmcli connection modify NAME prop value ...`: stored on the profile and applied by `connection up`."""
        if len(words) < 3 or len(words) % 2 == 0:
            return CmdOut("Error: <setting>.<property> argument or its value is missing.", 2)
        name, pairs = words[0], words[1:]
        if name not in self.state.network_ifs or name == "lo":
            return CmdOut(f"Error: unknown connection '{name}'.", 10)
        props = dict(self.state.network_ifs[name].get("nm", {}))
        for key, value in zip(pairs[::2], pairs[1::2]):
            prop = key.lstrip("+-")
            if prop not in ("ipv4.method", "ipv4.addresses", "ipv4.gateway", "ipv4.dns", "connection.autoconnect"):
                return CmdOut(f"Error: invalid or not allowed setting: property '{key}' is not modelled by the lab terminal.", 2)
            if prop == "ipv4.method" and value not in ("auto", "manual", "disabled", "link-local", "shared"):
                return CmdOut(f"Error: failed to modify ipv4.method: invalid method '{value}'.", 2)
            old = [v for v in props.get(prop, "").split(",") if v]
            if key.startswith("+"):
                props[prop] = ",".join(old + [value])
            elif key.startswith("-"):
                props[prop] = ",".join(v for v in old if v != value)
            else:
                props[prop] = value
        self.state.network_ifs[name]["nm"] = props
        return ""

    def _cmd_nmcli(self, p: list[str]) -> str:
        # Real nmcli accepts abbreviated objects (dev/device, con/connection,
        # gen/general, net/networking) and terse `-t -f FIELD` output.
        args = [a for a in p[1:] if not a.startswith("-")]
        terse = "-t" in p
        obj = args[0] if args else ""
        sub = args[1] if len(args) > 1 else ""

        def ifaces():
            return [(n, d) for n, d in self.state.network_ifs.items() if n != "lo"]

        # nmcli device / dev [status]
        if obj in ("d", "dev", "device"):
            if sub in ("", "status"):
                lines = [] if terse else ["DEVICE  TYPE      STATE                   CONNECTION"]
                lines.append("lo      loopback  connected (externally)  lo" if not terse
                             else "lo:loopback:connected (externally):lo")
                for name, data in ifaces():
                    state = "connected" if data.get("up", True) else "disconnected"
                    conn = name if data.get("up", True) else "--"
                    if terse:
                        lines.append(f"{name}:ethernet:{state}:{conn}")
                    else:
                        lines.append(f"{name:<7} ethernet  {state:<23} {conn}")
                return "\n".join(lines)
            if sub == "show":
                dev = args[2] if len(args) > 2 else (ifaces()[0][0] if ifaces() else "eth0")
                data = self.state.network_ifs.get(dev, {})
                addr = (data.get("addrs") or ["10.0.0.10/24"])[0]
                return (f"GENERAL.DEVICE:                         {dev}\n"
                        f"GENERAL.TYPE:                           ethernet\n"
                        f"GENERAL.STATE:                          100 (connected)\n"
                        f"IP4.ADDRESS[1]:                         {addr}\n"
                        f"IP4.GATEWAY:                            10.0.0.1")

        # nmcli connection / con [show|modify|up|down]
        if obj in ("c", "con", "conn", "connection"):
            if sub in ("mod", "modify"):
                return self._nmcli_modify(p[p.index(sub) + 1:])
            if sub == "show" and len(args) > 2:
                if args[2] not in dict(ifaces()):
                    return CmdOut(f"Error: {args[2]} - no such connection profile.", 10)
                data = self.state.network_ifs[args[2]]
                props = {"connection.id": args[2], "ipv4.method": "auto", "ipv4.addresses": "", "ipv4.gateway": "",
                         "ipv4.dns": "", "connection.autoconnect": "yes", **data.get("nm", {})}
                return "\n".join(f"{k + ':':<40}{v or '--'}" for k, v in props.items())
            if sub in ("", "show"):
                if terse:
                    fields = []
                    if "-f" in p:
                        fields = p[p.index("-f") + 1].split(",")
                    rows = []
                    for name, _ in ifaces():
                        vals = {"NAME": name, "UUID": f"abc-{name}", "TYPE": "ethernet", "DEVICE": name}
                        rows.append(":".join(vals.get(f, "") for f in fields) if fields
                                    else f"{name}:abc-{name}:ethernet:{name}")
                    return "\n".join(rows)
                lines = ["NAME    UUID                                  TYPE      DEVICE"]
                for name, _ in ifaces():
                    lines.append(f"{name:<7} abc-{name}-0000-0000-0000-000000000000  ethernet  {name}")
                return "\n".join(lines)
            if sub in ("up", "down") and len(args) > 2:
                dev = args[2]
                if dev in self.state.network_ifs:
                    data = self.state.network_ifs[dev]
                    data["up"] = (sub == "up")
                    if sub == "up" and data.get("nm", {}).get("ipv4.addresses"):
                        data["addrs"] = data["nm"]["ipv4.addresses"].split(",")
                verb = "activated" if sub == "up" else "deactivated"
                return f"Connection successfully {verb} (D-Bus active path: /org/freedesktop/NetworkManager/ActiveConnection/1)"

        # nmcli general status / gen
        if obj in ("g", "gen", "general"):
            if terse:
                return "connected:full:enabled:enabled:enabled:enabled"
            return ("STATE      CONNECTIVITY  WIFI-HW  WIFI     WWAN-HW  WWAN\n"
                    "connected  full          enabled  enabled  enabled  enabled")

        # nmcli networking / net
        if obj in ("n", "net", "networking"):
            return "enabled"

        # bare `nmcli` prints the same overview as `nmcli general status` region + devices
        if not obj:
            return self._cmd_nmcli(["nmcli", "device", "status"])
        return f"Error: object '{obj}' is unknown, try 'nmcli help'."

    def _cmd_dracut(self, p: list[str]) -> str:
        self.state.initramfs_fixed = True
        return "dracut: Generating initramfs for kernel 5.14.0-362.el9.x86_64...\ndracut: initramfs generation complete"

    def _cmd_grub2_mkconfig(self, p: list[str]) -> str:
        self.state.grub_fixed = True
        return "Generating grub configuration file ... done"

    def _cmd_grub2_install(self, p: list[str]) -> str:
        self.state.mbr_fixed = True
        self.state.grub_fixed = True
        return "Installation finished. No error reported."

    def _cmd_bash(self, p: list[str]) -> str:
        _lx = self.state.__dict__.get("lx")
        if _lx and _lx.get("real_bash"):
            from .lw_script import cmd_bash as _real_bash
            res = _real_bash(self, p[1:])
            self.state.last_exit_code = getattr(res, "code", 0)
            return res
        if len(p) <= 1 or p[1].startswith("-"):
            return ""
        path = self.state.resolve_path(p[1])
        if "precheck" in path:
            slug = (self.state.scenario_slug or "").lower()
            if "patch" in slug:
                from .ops_state import ops_ready_for_patching
                if not ops_ready_for_patching(self.state):
                    return (
                        "PRECHECK FAILED: change window not ready.\n"
                        "In Jira, comment:\n"
                        "  @backup team @database team @application team — stop DB/app and take backup.\n"
                        "Wait ~30 seconds for team confirmations, then re-run precheck."
                    )
            self.state.precheck_ran = True
            baseline = self.state.read_file("/opt/fixitlab/PRECHECK_BASELINE") or ""
            return (
                "=== FixitLab pre-patch baseline ===\n"
                f"{baseline.strip()}\n"
                "Precheck recorded. Apply dnf update -y then reboot."
            )
        if "postcheck" in path:
            self.state.postcheck_ran = True
            if not self.state.precheck_ran:
                return "POSTCHECK FAILED: run /opt/fixitlab/precheck.sh first"
            if not self.state.patching_done:
                return "POSTCHECK FAILED: apply dnf update -y first"
            if not self.state.rebooted_after_patch:
                return "POSTCHECK FAILED: reboot required after patching"
            from .boot_sequence import NEW_KERNEL
            if self.state.kernel != NEW_KERNEL:
                return f"POSTCHECK FAILED: expected kernel {NEW_KERNEL}, got {self.state.kernel}"
            slug = (self.state.scenario_slug or "").lower()
            if "patch" in slug and not self.state.ops_services_restarted:
                return (
                    "POSTCHECK FAILED: services not restored.\n"
                    "In Jira, ask @database team and @application team to start services after patching."
                )
            # Passing postcheck IS the documented completion of the patching
            # remediation; clear any preset-planted sentinel so the fail-closed
            # sweep in validation.py recognises the repaired engine state.
            from .ops_state import clear_broken_config_sentinel
            clear_broken_config_sentinel(self.state, slug)
            return "POSTCHECK PASSED: kernel and package state match baseline"
        script = self.state.read_file(p[1])
        if script:
            from .shell_lang import run_compound, set_arguments
            self.state.last_exit_code = 0
            functions = self.__dict__.pop("_functions", {})  # a script is its own shell
            previous = set_arguments(self.state.env, p[2:])
            try:
                return run_compound(self, script, script=True)
            finally:
                set_arguments(self.state.env, previous)
                self._functions = functions
        return f"bash: {p[1]}: No such file or directory"

    def _cmd_editor(self, p: list[str]) -> str:
        from .editor_mode import open_editor
        return open_editor(self, p)

    def _cmd_sudoedit(self, p: list[str]) -> str:
        if len(p) < 2:
            return "usage: sudoedit file ..."
        previous = self.state.current_user
        self.state.current_user = "root"
        try:
            return self._cmd_editor(["vi", *p[1:]])
        finally:
            self.state.current_user = previous

    def _cmd_visudo(self, p: list[str]) -> str:
        from .editor_mode import visudo
        from .lw_sec import cmd_visudo
        args = p[1:]
        checking = any(a == "--check" or (a.startswith("-") and not a.startswith("--") and "c" in a) for a in args)
        if checking or self.state.current_user != "root":
            out = cmd_visudo(self, args)
            self.state.last_exit_code = out.code
            return str(out)
        target = args[args.index("-f") + 1] if "-f" in args[:-1] else "/etc/sudoers"
        return visudo(self, target)

    def _cmd_pvs(self, p: list[str]) -> str:
        shown = {dev for dev, pv in self.state.lvm.pvs.items() if pv.vg or self.state.find_block_device(dev) is not None}
        return self.state.lvm.format_pvs(shown)

    def _cmd_vgs(self, p: list[str]) -> str:
        return self.state.lvm.format_vgs()

    def _cmd_lvs(self, p: list[str]) -> str:
        return self.state.lvm.format_lvs()

    def _cmd_pvcreate(self, p: list[str]) -> str:
        dev = p[-1] if len(p) > 1 else ""
        if dev not in self.state.lvm.pvs:
            pending = getattr(self.state, "pending_storage_device", "/dev/sdb")
            # Jira-gated LVM scenarios: the pending device stays unusable until the
            # storage team provisions it, even though it may exist as a block device.
            if not self.state.storage_disk_provisioned and dev == pending:
                return (
                    f"  Device {dev} not found.\n"
                    f"  Comment on Jira: @storage team please add a disk for LVM extension.\n"
                    f"  Wait ~30s, then run fdisk -l or echo 1 > /sys/class/scsi_host/host0/scan"
                )
            # Otherwise, if the kernel can see the block device (e.g. it was just
            # revealed by a SCSI rescan or reboot — including a disk hot-added in
            # VMware via the cross-tech bridge), pvcreate succeeds and registers it.
            if self.state.find_block_device(dev) is not None:
                from .lvm_state import SimPV
                self.state.lvm.pvs[dev] = SimPV(dev, "", "50.00g", "50.00g")
                return f'  Physical volume "{dev}" successfully created.'
            return f"  Device {dev} not found"
        ok, msg = self.state.lvm.pvcreate(dev)
        return msg if ok else f"  {msg}"

    def _cmd_vgcreate(self, p: list[str]) -> str:
        if len(p) < 3:
            return "vgcreate: missing argument"
        from .lvm_state import SimVG
        vg, pv = p[1], p[2]
        self.state.lvm.vgs[vg] = SimVG(vg, "50.00g", "50.00g", [pv])
        if pv in self.state.lvm.pvs:
            self.state.lvm.pvs[pv].vg = vg
        return f'  Volume group "{vg}" successfully created'

    def _cmd_vgextend(self, p: list[str]) -> str:
        if len(p) < 3:
            return "vgextend: missing argument"
        ok, msg = self.state.lvm.vgextend(p[1], p[2])
        return msg

    def _cmd_lvextend(self, p: list[str]) -> str:
        if len(p) < 2:
            return "lvextend: missing argument"
        # Parse flags: -L/-l carry the new/added size, -r resizes the fs, and the
        # LV path is the first non-flag, non-size token (e.g. /dev/vgdata/lvdata).
        lv = ""
        size = ""
        i = 1
        while i < len(p):
            tok = p[i]
            if tok in ("-L", "--size", "-l", "--extents") and i + 1 < len(p):
                size = p[i + 1]
                i += 2
                continue
            if tok in ("-r", "--resizefs", "-n", "-y", "--yes"):
                i += 1
                continue
            if tok.startswith("/dev/") or "/" in tok:
                lv = tok
            elif not size and (tok.startswith("+") or tok.endswith("G") or "%" in tok):
                size = tok
            i += 1
        if not lv:
            lv = p[-1]
        # Normalise "+100%FREE"/"100%FREE" to "+100%FREE" so the LV genuinely grows
        # by the VG's free space (the freshly-added PV) rather than no-opping.
        if size and "%" in size and not size.startswith("+"):
            size = "+" + size
        ok, msg = self.state.lvm.lvextend(lv, size)
        return msg

    def _cmd_lvdisplay(self, p: list[str]) -> str:
        lines = []
        for lv in self.state.lvm.lvs.values():
            lines.append(f"  --- Logical volume ---\n  LV Path                {lv.lv_path}\n  LV Size                {lv.size}")
        return "\n".join(lines)

    def _cmd_pvdisplay(self, p: list[str]) -> str:
        lines = []
        for pv in self.state.lvm.pvs.values():
            lines.append(f"  --- Physical volume ---\n  PV Name               {pv.device}\n  VG Name               {pv.vg or ''}\n  PV Size               {pv.size}")
        return "\n".join(lines)

    def _cmd_vgdisplay(self, p: list[str]) -> str:
        lines = []
        for vg in self.state.lvm.vgs.values():
            lines.append(f"  --- Volume group ---\n  VG Name               {vg.name}\n  VG Size               {vg.size}\n  Free  PE / Size       {vg.free}")
        return "\n".join(lines)

    def _cmd_netstat(self, p: list[str]) -> str:
        flags = "".join(a[1:] for a in p[1:] if a.startswith("-") and not a.startswith("--"))
        want_tcp = "t" in flags
        want_udp = "u" in flags
        if not want_tcp and not want_udp:
            want_tcp = want_udp = True
        show_proc = "p" in flags
        socks = self._listening_sockets()
        lines = [
            "Active Internet connections (only servers)",
            "Proto Recv-Q Send-Q Local Address           Foreign Address         State"
            + ("       PID/Program name" if show_proc else ""),
        ]
        for proto, port, proc in socks:
            if proto == "tcp" and not want_tcp:
                continue
            if proto == "udp" and not want_udp:
                continue
            state = "LISTEN" if proto == "tcp" else ""
            local = f"0.0.0.0:{port}"
            pid = next((pr.pid for pr in self.state.processes if proc in pr.command), 891)
            prog = f"       {pid}/{proc}" if show_proc else ""
            lines.append(
                f"{proto:<6}{'0':>6}{'0':>7} {local:<23} {'0.0.0.0:*':<23} {state:<11}{prog}".rstrip()
            )
        return "\n".join(lines)

    def _cmd_lsof(self, p: list[str]) -> str:
        # lsof -i / lsof -i :PORT — list the internet sockets held by running
        # services. A bare port filter (-i :80) narrows to that port.
        args = " ".join(p[1:])
        port_filter = None
        m = re.search(r":(\d+)", args)
        if m:
            port_filter = int(m.group(1))
        lines = ["COMMAND   PID USER   FD   TYPE DEVICE SIZE/OFF NODE NAME"]
        for proto, port, proc in self._listening_sockets():
            if port_filter is not None and port != port_filter:
                continue
            if proto != "tcp":
                continue
            pid = next((pr.pid for pr in self.state.processes if proc in pr.command), 891)
            lines.append(
                f"{proc:<9} {pid:<4} root   3u  IPv4  {12000 + port:<5}      0t0  TCP *:{port} (LISTEN)"
            )
        if len(lines) == 1 and port_filter is not None:
            # Nothing bound there — lsof -i prints nothing and exits 1.
            self.state.last_exit_code = 1
            return ""
        return "\n".join(lines)

    def _cmd_mount(self, p: list[str]) -> str:
        if "-a" in p:
            if self.state.mount_issue_after_reboot and not self.state.mount_filesystems_fixed:
                self.state.mount_filesystems_fixed = True
                self.state.fstab_valid = True
                return "mount: mounting all filesystems in /etc/fstab"
            # Mount every fstab entry that maps to a known formatted device.
            self._mount_from_fstab()
            return ""
        # `mount` with no args lists current mounts.
        args = [a for a in p[1:] if not a.startswith("-")]
        # Drop a `-t <type>` pair from the positional args.
        if "-t" in p:
            ti = p.index("-t")
            if ti + 1 < len(p) and p[ti + 1] in args:
                args.remove(p[ti + 1])
        if len(args) < 2:
            table = self._format_mount_table()
            if "-t" in p[:-1]:
                kinds = p[p.index("-t") + 1].split(",")
                table = "\n".join(r for r in table.split("\n") if any(f" type {k} " in r for k in kinds))
            return table
        device, mountpoint = args[0], args[1]
        dev = self.state.find_block_device(device)
        if dev is None:
            self.state.last_exit_code = 32
            return f"mount: {device}: can't find in /etc/fstab or block devices"
        if not dev.fstype:
            return (f"mount: {mountpoint}: wrong fs type, bad option, bad superblock on {dev.name},\n"
                    f"       missing codepage or helper program, or other error.")
        if not self.state.is_dir(self.state.resolve_path(mountpoint)) and mountpoint not in ("[SWAP]",):
            self.state._mkdir(self.state.resolve_path(mountpoint))
        dev.mountpoint = mountpoint
        self.state.mounts[mountpoint] = {
            "device": dev.name, "fstype": dev.fstype,
            "size_kb": self.state.lvm._size_to_kb(dev.size),
        }
        if svc_runtime.applies(self.state):
            svc_runtime.show(self.state, self.state.resolve_path(mountpoint), dev.name)
            svc_runtime.rt(self.state).setdefault("manual_mounts", []).append(mountpoint)
        return ""

    def _mount_from_fstab(self) -> None:
        fstab = self.state.read_file("/etc/fstab") or ""
        for raw in fstab.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            cols = line.split()
            if len(cols) < 2:
                continue
            dev = self.state.find_block_device(cols[0])
            if dev and dev.fstype and dev.fstype != "swap":
                dev.mountpoint = cols[1]
                self.state.mounts[cols[1]] = {
                    "device": dev.name, "fstype": dev.fstype,
                    "size_kb": self.state.lvm._size_to_kb(dev.size),
                }

    def _format_mount_table(self) -> str:
        lines = [self.state.lvm.format_mount()]
        for mp, info in self.state.mounts.items():
            if mp in ("/", "/boot", "[SWAP]"):
                continue
            lines.append(f"{info['device']} on {mp} type {info['fstype']} (rw,relatime)")
        return "\n".join(lines)

    def _cmd_umount(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return "umount: bad usage"
        target = args[0]
        for mp, info in list(self.state.mounts.items()):
            if mp == target or info["device"] == target:
                dev = self.state.find_block_device(info["device"])
                if dev:
                    dev.mountpoint = ""
                del self.state.mounts[mp]
                if svc_runtime.applies(self.state):
                    svc_runtime.hide(self.state, mp, info["device"])
                return ""
        dev = self.state.find_block_device(target)
        if dev and dev.mountpoint:
            dev.mountpoint = ""
            return ""
        self.state.last_exit_code = 32
        return f"umount: {target}: not mounted."

    def _cmd_fdisk(self, p: list[str]) -> str:
        if len(p) > 1 and p[1] == "-l":
            return self._format_fdisk_list()
        dev = p[-1] if len(p) > 1 else "/dev/sda"
        if not dev.startswith("/dev/"):
            return f"fdisk: cannot open {dev}: No such file or directory"
        bdev = self.state.find_block_device(dev)
        if bdev is None:
            return f"fdisk: cannot open {dev}: No such file or directory"
        # Non-interactive create: add the next partition on this disk.
        part = self._create_partition(dev)
        if part:
            return (f"Welcome to fdisk.\nCreated a new partition {part.name.replace(dev, '').lstrip('p') or '1'} "
                    f"of type 'Linux'.\nThe partition table has been altered.\nSyncing disks.")
        return self._format_fdisk_list()

    def _format_fdisk_list(self) -> str:
        lines = []
        disks = [d for d in self.state.block_devices.values() if d.dev_type == "disk" and d.present]
        for disk in disks:
            lines.append(f"Disk {disk.name}: {disk.size}")
            for part in self.state.block_devices.values():
                if part.parent == disk.name and part.dev_type == "part":
                    lines.append(f"{part.name:<12} 2048 104857566 104855519 {part.size:>5} 83 Linux")
        from .block_view import plain_disks
        for disk, parts in plain_disks(self.state):
            lines.append(f"Disk {disk['name']}: {disk['size']}")
            lines.extend(f"{p['name']:<12} 2048 104857566 104855519 {p['size']:>5} 83 Linux" for p in parts)
        return "\n".join(lines) if lines else self.state.lvm.format_fdisk()

    def _create_partition(self, disk: str):
        """Add the next sequential partition to a whole disk."""
        from .rhel_os import SimBlockDevice
        existing = [d for d in self.state.block_devices
                    if d.startswith(disk) and d != disk and d[len(disk):].lstrip("p").isdigit()]
        idx = len(existing) + 1
        # /dev/sdb -> /dev/sdb1 ; /dev/nvme0n1 -> /dev/nvme0n1p1
        sep = "p" if disk[-1].isdigit() else ""
        part_name = f"{disk}{sep}{idx}"
        if part_name in self.state.block_devices:
            return self.state.block_devices[part_name]
        part = SimBlockDevice(part_name, "50G", "part", parent=disk)
        self.state.block_devices[part_name] = part
        return part

    def _cmd_parted(self, p: list[str]) -> str:
        # parted /dev/sdb --script mkpart primary xfs 0% 100%  (or mklabel gpt)
        args = p[1:]
        device = next((a for a in args if a.startswith("/dev/")), None)
        line = " ".join(args)
        if not device:
            return "parted: no device specified"
        if self.state.find_block_device(device) is None:
            return f"Error: Could not stat device {device} - No such file or directory."
        if "mklabel" in line or "mktable" in line:
            return ""
        if "mkpart" in line:
            part = self._create_partition(device)
            return "" if part else "parted: failed to create partition"
        if "print" in line:
            return self._format_fdisk_list()
        return ""

    def _cmd_partprobe(self, p: list[str]) -> str:
        return ""

    def _cmd_rescan_scsi(self, p: list[str]) -> str:
        revealed = self.state.reveal_hidden_disks()
        # A bus rescan also surfaces a NIC hot-added in VMware for this session.
        self.state.reveal_bridge_nic()
        if revealed:
            return "\n".join(f"OLD: Host: scsi0 Channel: 00  ... new device {d}" for d in revealed) + \
                   f"\n{len(revealed)} new or changed device(s) found."
        return "0 new or changed device(s) found."

    def _cmd_lvcreate(self, p: list[str]) -> str:
        # lvcreate -L 10G -n data rhel   OR   lvcreate -l 100%FREE -n data rhel
        name = None
        size = "1G"
        vg = None
        i = 1
        while i < len(p):
            tok = p[i]
            if tok in ("-n", "--name") and i + 1 < len(p):
                name = p[i + 1]; i += 2; continue
            if tok in ("-L", "--size") and i + 1 < len(p):
                size = p[i + 1]; i += 2; continue
            if tok in ("-l", "--extents") and i + 1 < len(p):
                size = "10G"; i += 2; continue  # treat %FREE as a nominal size
            if not tok.startswith("-"):
                vg = tok
            i += 1
        if not name or not vg:
            return "  Please specify a logical volume name and volume group."
        ok, msg = self.state.lvm.lvcreate(name, vg, size)
        if ok:
            # Expose the new LV as a block device so mkfs/mount can target it.
            from .rhel_os import SimBlockDevice
            lv = self.state.lvm.lvs.get(f"{vg}/{name}")
            path = lv.lv_path if lv else f"/dev/mapper/{vg}-{name}"
            self.state.block_devices[path] = SimBlockDevice(
                path, lv.size if lv else size, "lvm", parent=vg)
            # Also expose the canonical /dev/<vg>/<name> alias.
            alias = f"/dev/{vg}/{name}"
            self.state.block_devices[alias] = self.state.block_devices[path]
        return msg

    def _cmd_mkfs(self, p: list[str]) -> str:
        # mkfs -t xfs /dev/sdb1   OR   mkfs.xfs /dev/sdb1   OR   mkfs.ext4 ...
        fstype = "ext4"
        if "." in p[0]:
            fstype = p[0].split(".", 1)[1]
        device = None
        i = 1
        while i < len(p):
            tok = p[i]
            if tok in ("-t", "--type") and i + 1 < len(p):
                fstype = p[i + 1]; i += 2; continue
            if tok.startswith("-"):
                i += 1; continue
            device = tok
            i += 1
        if not device:
            return f"mkfs.{fstype}: no device specified"
        dev = self.state.find_block_device(device)
        if dev is None:
            return f"mkfs.{fstype}: cannot open {device}: No such file or directory"
        if dev.mountpoint:
            return f"mkfs.{fstype}: {device} is mounted; will not make a filesystem here!"
        dev.fstype = fstype
        dev.uuid = self.state.gen_uuid()
        return (f"meta-data=/dev/{device.split('/')[-1]}  isize=512\n"
                f"Creating filesystem with type {fstype} on {device}\n"
                f"Filesystem UUID: {dev.uuid}\ndone")

    def _cmd_blkid(self, p: list[str]) -> str:
        # Optionally query a single device.
        targets = [a for a in p[1:] if a.startswith("/dev/")]
        lines = []
        devs = (self.state.find_block_device(t) for t in targets) if targets else \
               (d for d in self.state.block_devices.values() if d.present)
        seen = set()
        for dev in devs:
            if dev is None or dev.name in seen or not dev.fstype:
                continue
            seen.add(dev.name)
            tags = {"UUID": dev.uuid, "TYPE": dev.fstype}
            only = p[p.index("-s") + 1] if "-s" in p[:-1] else ""
            if only:
                tags = {k: v for k, v in tags.items() if k == only}
            if "-o" in p[:-1] and p[p.index("-o") + 1] == "value":
                lines.extend(tags.values())          # `$(blkid -s UUID -o value DEV)` is how fstab lines are written
            else:
                lines.append(f"{dev.name}: " + " ".join(f'{k}="{v}"' for k, v in tags.items()))
        return "\n".join(lines)

    def _cmd_lsblk(self, p: list[str]) -> str:
        from .block_view import lsblk
        usage = {}
        for row in str(self._cmd_df(["df"])).split("\n")[1:]:  # the same figures df prints
            cols = row.split()
            if len(cols) == 6 and cols[3].isdigit():
                usage[cols[5]] = (int(cols[3]), cols[4])
        return lsblk(self.state, p[1:], usage)

    def _cmd_mkswap(self, p: list[str]) -> str:
        device = next((a for a in p[1:] if not a.startswith("-")), None)
        if not device:
            return "mkswap: no device specified"
        dev = self.state.find_block_device(device)
        if dev is None:
            return f"mkswap: cannot open {device}: No such file or directory"
        dev.fstype = "swap"
        dev.uuid = self.state.gen_uuid()
        self.state.swaps[dev.name] = {"size": self.state.lvm._size_to_kb(dev.size), "used": 0}
        return f"Setting up swapspace version 1, size = {dev.size}\nno label, UUID={dev.uuid}"

    def _cmd_swapon(self, p: list[str]) -> str:
        if "-a" in p or "--all" in p:
            for dev in self.state.block_devices.values():
                if dev.fstype == "swap":
                    self.state.swaps.setdefault(
                        dev.name, {"size": self.state.lvm._size_to_kb(dev.size), "used": 0})
                    dev.mountpoint = "[SWAP]"
            return ""
        if "-s" in p or "--show" in p:
            lines = ["Filename                Type        Size    Used    Priority"]
            for name, info in self.state.swaps.items():
                lines.append(f"{name:<24}partition   {info['size']}    {info['used']}    -2")
            return "\n".join(lines)
        device = next((a for a in p[1:] if not a.startswith("-")), None)
        if not device:
            return "swapon: need a device"
        dev = self.state.find_block_device(device)
        if dev is None:
            return f"swapon: cannot open {device}: No such file or directory"
        if dev.fstype != "swap":
            return f"swapon: {device}: read swap header failed (run mkswap first)"
        self.state.swaps[dev.name] = {"size": self.state.lvm._size_to_kb(dev.size), "used": 0}
        dev.mountpoint = "[SWAP]"
        return ""

    def _cmd_swapoff(self, p: list[str]) -> str:
        if "-a" in p:
            for dev in self.state.block_devices.values():
                if dev.fstype == "swap":
                    dev.mountpoint = ""
            self.state.swaps.clear()
            return ""
        device = next((a for a in p[1:] if not a.startswith("-")), None)
        if device:
            dev = self.state.find_block_device(device)
            if dev:
                dev.mountpoint = ""
            self.state.swaps.pop(dev.name if dev else device, None)
        return ""

    def _cmd_fsck(self, p: list[str]) -> str:
        device = next((a for a in p[1:] if a.startswith("/dev/")), None)
        if not device:
            return "fsck: no device specified"
        dev = self.state.find_block_device(device)
        if dev is None:
            return f"fsck: cannot open {device}: No such file or directory"
        if dev.mountpoint:
            return f"fsck: {device} is mounted.\ne2fsck: Cannot continue, aborting."
        return f"fsck from util-linux\n{device}: clean, files/blocks"

    def _cmd_xfs_repair(self, p: list[str]) -> str:
        device = next((a for a in p[1:] if a.startswith("/dev/")), None)
        if not device:
            return "xfs_repair: no device specified"
        dev = self.state.find_block_device(device)
        if dev is None:
            return f"xfs_repair: {device}: No such file or directory"
        if dev.mountpoint:
            return (f"xfs_repair: {device} contains a mounted filesystem\n"
                    f"xfs_repair: cannot repair a mounted filesystem")
        return ("Phase 1 - find and verify superblock...\n"
                "Phase 7 - verify and correct link counts...\ndone")

    def _cmd_resize2fs(self, p: list[str]) -> str:
        device = next((a for a in p[1:] if a.startswith("/dev/")), None)
        if not device:
            return "resize2fs: no device specified"
        dev = self.state.find_block_device(device)
        if dev is None:
            return f"resize2fs: cannot open {device}: No such file or directory"
        # Grow recorded size to track the underlying LV after lvextend.
        lv = next((l for l in self.state.lvm.lvs.values() if l.lv_path == device), None)
        if lv:
            dev.size = lv.size.replace(".00g", "G").replace("g", "G")
            mp = dev.mountpoint
            if mp in self.state.mounts:
                self.state.mounts[mp]["size_kb"] = self.state.lvm._size_to_kb(lv.size)
        return f"resize2fs: The filesystem on {device} is now resized."

    def _cmd_xfs_growfs(self, p: list[str]) -> str:
        target = next((a for a in p[1:] if not a.startswith("-")), None)
        if not target:
            return "xfs_growfs: no mountpoint specified"
        # xfs_growfs takes a mountpoint; map back to its LV to grow the size.
        lv = next((l for l in self.state.lvm.lvs.values() if l.mount == target), None)
        if lv:
            dev = self.state.find_block_device(lv.lv_path)
            if dev:
                dev.size = lv.size.replace(".00g", "G").replace("g", "G")
            if target in self.state.mounts:
                self.state.mounts[target]["size_kb"] = self.state.lvm._size_to_kb(lv.size)
        return "data blocks changed"

    # ── SELinux ──────────────────────────────────────────────────────

    def _cmd_redis_cli(self, args: list[str]) -> str:
        """``redis-cli ping`` against the lab's Redis: it answers only when the unit runs on a usable bind address."""
        service = self.state.services.get("redis") or self.state.services.get("redis-server")
        if service is None:
            self.state.last_exit_code = 127
            return "bash: redis-cli: command not found"
        if service.active != "active" or not redis_bind_ok(self.state):
            self.state.last_exit_code = 1
            return "Could not connect to Redis at 127.0.0.1:6379: Connection refused"
        words = [a for a in args if not a.startswith("-")]
        if words and words[0].lower() == "ping":
            return "PONG"
        self.state.last_exit_code = 1
        return "ERR this lab's Redis only answers PING"

    def _cmd_getenforce(self, p: list[str]) -> str:
        return self.state.selinux_mode

    def _cmd_setenforce(self, p: list[str]) -> str:
        if len(p) < 2:
            return "usage: setenforce [ Enforcing | Permissive | 1 | 0 ]"
        arg = p[1]
        if arg in ("1", "Enforcing", "enforcing"):
            if self.state.selinux_mode == "Disabled":
                return "setenforce: SELinux is disabled"
            self.state.selinux_mode = "Enforcing"
        elif arg in ("0", "Permissive", "permissive"):
            if self.state.selinux_mode == "Disabled":
                return "setenforce: SELinux is disabled"
            self.state.selinux_mode = "Permissive"
        else:
            return f"setenforce: invalid argument '{arg}'"
        return ""

    def _cmd_sestatus(self, p: list[str]) -> str:
        mode = self.state.selinux_mode
        enabled = "enabled" if mode != "Disabled" else "disabled"
        current = mode if mode != "Disabled" else "disabled"
        return (
            f"SELinux status:                 {enabled}\n"
            f"SELinuxfs mount:                /sys/fs/selinux\n"
            f"SELinux root directory:         /etc/selinux\n"
            f"Loaded policy name:             targeted\n"
            f"Current mode:                   {current.lower()}\n"
            f"Mode from config file:          {('enforcing' if mode != 'Disabled' else 'disabled')}\n"
            f"Policy MLS status:              enabled\n"
            f"Policy deny_unknown status:     allowed\n"
            f"Max kernel policy version:      33"
        )

    def _cmd_semanage(self, p: list[str]) -> str:
        if len(p) < 2:
            return "semanage: missing subcommand"
        sub = p[1]
        if sub == "port":
            if "-a" in p or "--add" in p:
                # semanage port -a -t http_port_t -p tcp 8080
                sel_type = self._opt_value(p, "-t") or self._opt_value(p, "--type")
                port = next((a for a in p[2:] if a.isdigit()), None)
                if sel_type and port:
                    self.state.selinux_ports.setdefault(sel_type, [])
                    if int(port) not in self.state.selinux_ports[sel_type]:
                        self.state.selinux_ports[sel_type].append(int(port))
                return ""
            if "-l" in p or "--list" in p:
                lines = ["SELinux Port Type              Proto    Port Number"]
                for t, ports in self.state.selinux_ports.items():
                    lines.append(f"{t:<30} tcp      {', '.join(str(x) for x in ports)}")
                return "\n".join(lines)
            return ""
        if sub == "fcontext":
            if "-a" in p or "--add" in p:
                sel_type = self._opt_value(p, "-t") or self._opt_value(p, "--type")
                path = p[-1]
                if sel_type and path:
                    self.state.selinux_fcontexts.append({"path": path, "type": sel_type})
                return ""
            if "-l" in p or "--list" in p:
                return "\n".join(f"{e['path']}    {e['type']}" for e in self.state.selinux_fcontexts)
            return ""
        return f"semanage: unsupported object '{sub}' (lab)"

    @staticmethod
    def _short_form(p: list[str], names: dict[str, str]) -> list[str]:
        """Long options rewritten as the short ones the command reads (``--lines=5`` -> ``-n5``), so that the letters
        of a long name are never taken for a bundle of short flags.  A long option not in ``names`` is left out."""
        out = [p[0]]
        for i, word in enumerate(p[1:], 1):
            if word == "--":
                return out + p[i + 1:]
            if not word.startswith("--"):
                out.append(word)
                continue
            name, _eq, value = word[2:].partition("=")
            if name in names:
                out.append(names[name] + value)
        return out

    @staticmethod
    def _opt_value(p: list[str], flag: str) -> str | None:
        if flag in p:
            idx = p.index(flag)
            if idx + 1 < len(p):
                return p[idx + 1]
        return None

    def _cmd_restorecon(self, p: list[str]) -> str:
        p = self._short_form(p, {"recursive": "-R", "verbose": "-v"})
        # restorecon -Rv /path : apply the matching fcontext rule to the file.
        paths = [a for a in p[1:] if not a.startswith("-")]
        verbose = any("v" in a for a in p[1:] if a.startswith("-"))
        out = []
        for path in paths:
            ap = self.state.resolve_path(path)
            ctx = None
            for rule in self.state.selinux_fcontexts:
                if rule["path"].rstrip("(/.*)").rstrip("/") in ap or ap.startswith(rule["path"].split("(")[0].rstrip("/")):
                    ctx = rule["type"]
            if ctx is None:
                ctx = "default_t"
            self.state.file_contexts[ap] = f"system_u:object_r:{ctx}:s0"
            if verbose:
                out.append(f"Relabeled {ap} to {self.state.file_contexts[ap]}")
        return "\n".join(out)

    def _cmd_chcon(self, p: list[str]) -> str:
        # chcon -t httpd_sys_content_t /var/www/html/index.html
        sel_type = self._opt_value(p, "-t") or self._opt_value(p, "--type")
        full_ctx = self._opt_value(p, "--reference")
        paths = [a for a in p[1:] if not a.startswith("-") and a != sel_type]
        # A bare context string form: chcon system_u:object_r:httpd_sys_content_t:s0 file
        if not sel_type and not full_ctx and len(paths) >= 2 and ":" in paths[0]:
            ctx = paths[0]
            paths = paths[1:]
            for path in paths:
                self.state.file_contexts[self.state.resolve_path(path)] = ctx
            return ""
        for path in paths:
            ap = self.state.resolve_path(path)
            if self.state.find_block_device(ap) is None and self.state.read_file(ap) is None and not self.state.is_dir(ap):
                return f"chcon: cannot access '{path}': No such file or directory"
            if sel_type:
                self.state.file_contexts[ap] = f"unconfined_u:object_r:{sel_type}:s0"
        return ""

    def _cmd_git(self, p: list[str]) -> str:
        from .git_commands import run_git
        # Re-split from the raw line so quoted args (commit -m "msg") survive.
        out = run_git(self.state, p, " ".join(p))
        request = self.state.__dict__.pop("git_editor", None)
        if request:
            from .editor_mode import git_commit
            return git_commit(self.state, self, *request)
        return out

    def _cmd_virsh(self, p: list[str]) -> str:
        if len(p) > 1 and p[1] == "list":
            return " Id   Name       State\n-------------------------\n 1    rhel-guest running\n 2    win-guest  shut off"
        if "console" in p:
            return "Connected to domain rhel-guest\nEscape character is ^]\nrhel-guest login:"
        self.state.last_exit_code = 1
        return f"error: unknown command: '{p[1] if len(p) > 1 else ''}'"

    def _cmd_esxcli(self, p: list[str]) -> str:
        return "Host CPU: Intel Xeon Gold 6248R\n  32 logical CPUs\nMemory: 256 GB"

    def _cmd_vmware(self, p: list[str]) -> str:
        return "VMware Tools version: 12.3.5"

    def _cmd_ssh(self, p: list[str]) -> str:
        if len(p) < 2:
            return "usage: ssh [-l user] user@host [command]"
        target = p[-1] if len(p) > 2 and not p[1].startswith("-") else p[1]
        user = self.state.current_user
        host = target
        if "@" in target:
            user, host = target.rsplit("@", 1)

        refused = "" if user in self.state.users else company_env.login_refusal(
            getattr(self.state, "session_id", None), user)
        if refused:
            self.state.last_exit_code = 255
            return f"{user}@{host}: Permission denied (publickey,gssapi-keyex,gssapi-with-mic,password).\n({refused})"

        # Platform isolation + power / Deployed gates from ServerIdentity.
        sid = getattr(self.state, "session_id", None)
        local_plat = (getattr(self.state, "host_platform", None) or "").lower()
        if local_plat in ("linux", "rhel", "ubuntu", ""):
            local_plat = ""
        slug = (
            getattr(self, "_scenario_slug", None)
            or getattr(self, "scenario_slug", "")
            or getattr(self.state, "scenario_slug", "")
            or ""
        ).lower()
        if not local_plat:
            if "aws" in slug:
                local_plat = "aws"
            elif "azure" in slug:
                local_plat = "azure"
            elif "gcp" in slug:
                local_plat = "gcp"
            elif any(k in slug for k in ("maas", "ai-infra", "baremetal", "vyos", "lxd", "datacenter")):
                local_plat = "maas"
        try:
            from .reachability import ssh_peer_allowed
            _row, ssh_err = ssh_peer_allowed(host=host, session_id=sid, local_platform=local_plat)
            if ssh_err:
                return ssh_err
        except Exception:
            pass

        host_key = getattr(self, "_host_ips", {}).get(host)
        if not host_key and host in getattr(self, "_host_names", {}):
            host_key = host
        # Fall back: resolve via /etc/hosts then ServerIdentity (cloud VMs created
        # mid-lab may be registered after the shell maps were first wired).
        if not host_key:
            resolved_ip = self._resolve_dns(host)
            if resolved_ip:
                host_key = getattr(self, "_host_ips", {}).get(resolved_ip)
                if not host_key and resolved_ip == host:
                    host_key = None
            if not host_key:
                if sid:
                    try:
                        from .server_identity import list_servers, register_terminal_ssh_host
                        from .reachability import _platform_of, _same_l3_family
                        for s in list_servers(sid):
                            if host in (
                                s.get("hostname"),
                                s.get("primary_ip"),
                                s.get("fqdn"),
                            ) or host in (s.get("ips") or []) or (resolved_ip and resolved_ip == s.get("primary_ip")):
                                if s.get("power") == "off":
                                    return f"ssh: connect to host {host} port 22: Connection refused"
                                # §X3 — AMI without baked SSH keys / cloud-init: instance is
                                # "running" but SSH is refused; console log tells the story.
                                man = s.get("image_manifest")
                                if isinstance(man, dict) and (
                                    not man.get("cloud_init_enabled", True)
                                    or not man.get("ssh_keys_baked", True)
                                ):
                                    return (
                                        f"ssh: connect to host {host} port 22: Connection refused\r\n"
                                        "Permission denied (publickey).\r\n"
                                        "Hint: check cloud-init / authorized_keys on the AMI "
                                        "(get-console-output)."
                                    )
                                inst = (s.get("install_state") or "").lower()
                                plat = _platform_of(s)
                                if plat in ("maas", "baremetal", "ai-infra") and inst != "deployed":
                                    return f"ssh: connect to host {host} port 22: Connection refused"
                                if local_plat and not _same_l3_family(local_plat, plat):
                                    return f"ssh: connect to host {host} port 22: No route to host"
                                hn = s.get("hostname") or host
                                ip = s.get("primary_ip") or resolved_ip or ""
                                if hn and ip:
                                    register_terminal_ssh_host(
                                        sid, hostname=hn, ip=ip,
                                        ssh_user=(man or {}).get("default_user") if isinstance(man, dict) else "ec2-user",
                                        source="identity-fallback",
                                    )
                                # Seed peer guest from AMI manifest before the clone.
                                if isinstance(man, dict) and man:
                                    self._pending_peer_manifest = man
                                host_key = hn
                                break
                    except Exception:
                        pass
        if not host_key and sid:  # a machine of the company that only another console holds
            from .company_machines import ssh_target
            host_key, ip, refused = ssh_target(sid, host)
            if refused:
                return refused
            if host_key:
                self._host_names = {**getattr(self, "_host_names", {}), host_key: {"ip": ip}}
        if not host_key:
            return f"ssh: connect to host {host} port 22: Connection refused"
        # Re-check power for peers already in host maps (AWS stop mid-lab).
        peer_manifest = getattr(self, "_pending_peer_manifest", None)
        self._pending_peer_manifest = None
        if sid:
            try:
                from .server_identity import list_servers
                for s in list_servers(sid):
                    if host_key in (s.get("hostname"), s.get("fqdn")) or host in (
                        s.get("hostname"), s.get("primary_ip"),
                    ):
                        if s.get("power") == "off":
                            return f"ssh: connect to host {host} port 22: Connection refused"
                        man = s.get("image_manifest")
                        if isinstance(man, dict):
                            peer_manifest = man
                            if (
                                not man.get("cloud_init_enabled", True)
                                or not man.get("ssh_keys_baked", True)
                            ):
                                return (
                                    f"ssh: connect to host {host} port 22: Connection refused\r\n"
                                    "Permission denied (publickey).\r\n"
                                    "Hint: check cloud-init / authorized_keys on the AMI "
                                    "(get-console-output)."
                                )
                        break
            except Exception:
                pass
        engine = getattr(self, "_engine", None)
        remote = engine.state.clone_for_host(host_key) if engine else self.state.clone_for_host(host_key)
        home = self.state.__dict__.get("_peer_of") or self.state
        remote._peer_of = home
        remote.boot_time = home.__dict__.get("_first_boot_time", home.boot_time)  # its own boots, not this server's
        if isinstance(peer_manifest, dict) and peer_manifest:
            try:
                remote.apply_image_manifest(peer_manifest)
            except Exception:
                pass
        meta = getattr(self, "_host_names", {}).get(host) or getattr(self, "_host_names", {}).get(host_key) or {}
        if isinstance(meta, dict) and meta.get("ip"):
            remote.set_host_ip(meta["ip"])
        sshd = remote.services.get("sshd")
        if sshd and sshd.active != "active":
            return f"ssh: connect to host {host} port 22: Connection refused"
        remote.set_prompt_user(user if user in remote.users else "root")
        self.state = remote
        self.state.hostname = host_key
        guest_platform.follow(self)  # what its platform did to it: reboots, size
        guest_platform.refresh_uptime(self.state)
        return (
            f"Warning: Permanently added '{host}' (ED25519) to the list of known hosts.\r\n"
            f"Last login: {time.strftime('%a %b %d %H:%M:%S %Y')} from 10.0.0.5"
        )

    def _cmd_scp(self, p: list[str]) -> str:
        if len(p) < 3:
            return "usage: scp source dest"
        return f"{p[-1]}: modelled copy complete"

    def _cmd_ping(self, p: list[str]) -> str:
        # Parse flags the way iputils does, accepting both `-c 3` and glued `-c3`,
        # plus -W/-w/-i/-s/-t with values. The first non-flag token is the host.
        count = 4
        interval = 1.0
        ttl = 64
        host = None
        i = 1
        while i < len(p):
            tok = p[i]
            if tok.startswith("-") and len(tok) > 1:
                opt = tok[1]
                val = tok[2:]
                if opt in "cWwistM":
                    if not val and i + 1 < len(p):
                        val = p[i + 1]
                        i += 1
                    if opt == "c" and val.isdigit():
                        count = max(1, min(20, int(val)))
                    elif opt == "i":
                        try:
                            interval = max(0.2, min(5.0, float(val)))
                        except ValueError:
                            pass
                    elif opt == "t" and val.isdigit():
                        ttl = max(1, min(255, int(val)))
                i += 1
                continue
            if host is None:
                host = tok
            i += 1
        if host is None:
            self.state.last_exit_code = 2
            return ("Usage: ping [-aAbBdCDfhLnOqrRUvV64] [-c count] [-i interval] ...\n"
                    "            [-w deadline] [-W timeout] destination")

        iface_addrs = []
        for data in self.state.network_ifs.values():
            for a in data.get("addrs", []):
                iface_addrs.append(a)

        links = [d for name, d in self.state.network_ifs.items() if name != "lo"]
        own = {a.split("/")[0] for a in iface_addrs}
        if links and not any(d.get("up", True) for d in links) and host not in ("localhost", "::1") \
                and not host.startswith("127.") and host not in own:
            self.state.last_exit_code = 2
            return "ping: connect: Network is unreachable"

        from .reachability import resolve_icmp_target, _platform_of
        local_plat = (getattr(self.state, "host_platform", None) or "").lower()
        if local_plat in ("linux", "rhel", "ubuntu", ""):
            local_plat = ""
        sid = getattr(self.state, "session_id", None)
        try:
            from .server_identity import list_servers
            hn = getattr(self.state, "hostname", "") or ""
            for s in list_servers(sid) or []:
                if hn and hn in (s.get("hostname"), s.get("fqdn")):
                    local_plat = _platform_of(s) or local_plat
                    break
        except Exception:
            pass
        if not local_plat:
            slug = (
                getattr(self, "_scenario_slug", None)
                or getattr(self, "scenario_slug", "")
                or getattr(self.state, "scenario_slug", "")
                or ""
            ).lower()
            if "aws" in slug:
                local_plat = "aws"
            elif "azure" in slug:
                local_plat = "azure"
            elif "gcp" in slug:
                local_plat = "gcp"
            elif any(k in slug for k in ("maas", "ai-infra", "baremetal", "vyos", "lxd", "datacenter")):
                local_plat = "maas"

        target_ip, err = resolve_icmp_target(
            host=host,
            host_ips=getattr(self, "_host_ips", {}) or {},
            host_names=getattr(self, "_host_names", {}) or {},
            iface_addrs=iface_addrs,
            session_id=sid,
            local_platform=local_plat,
        )
        if err:
            self.state.last_exit_code = 1
            # Format like real ping for unreachable / unknown host
            if "Name or service not known" in err or err.startswith("Usage:"):
                self.state.last_exit_code = 2
                return err
            if "Network is unreachable" in err:
                return err
            # Host unreachable — still print PING header then failure lines
            tip = target_ip or host
            lines = [f"PING {host} ({tip}) 56(84) bytes of data."]
            for seq in range(1, count + 1):
                lines.append(f"From {tip} icmp_seq={seq} Destination Host Unreachable")
            lines.append(f"\n--- {host} ping statistics ---")
            lines.append(
                f"{count} packets transmitted, 0 received, 100% packet loss, "
                f"time {int(count * interval * 1000)}ms"
            )
            from .shell import StreamedCommandResult
            return StreamedCommandResult(lines=lines, delay_s=interval)

        lines = [f"PING {host} ({target_ip}) 56(84) bytes of data."]
        rtts = []
        for seq in range(1, count + 1):
            rtt = round(0.2 + seq * 0.05 + (hash(f"{target_ip}{seq}") % 7) * 0.03, 3)
            rtts.append(rtt)
            lines.append(f"64 bytes from {target_ip}: icmp_seq={seq} ttl={ttl} time={rtt} ms")
        lines.append(f"\n--- {host} ping statistics ---")
        lines.append(
            f"{count} packets transmitted, {count} received, 0% packet loss, "
            f"time {int(count * interval * 1000) - 1}ms"
        )
        lines.append(
            f"rtt min/avg/max/mdev = {min(rtts):.3f}/{sum(rtts) / len(rtts):.3f}/{max(rtts):.3f}/0.020 ms"
        )
        from .shell import StreamedCommandResult
        return StreamedCommandResult(lines=lines, delay_s=interval)

    def _cmd_subscription_manager(self, p: list[str]) -> str:
        """Red Hat Subscription Manager — status/register/list/repos/attach/…"""
        st = self.state
        sub = (p[1] if len(p) > 1 else "status").lstrip("-")
        # Normalize common aliases
        if sub in ("--help", "help", "h"):
            return (
                "Usage: subscription-manager MODULE [OPTIONS]\n\n"
                "Modules:\n"
                "  status       Show subscription status\n"
                "  register     Register this system to RHSM\n"
                "  unregister   Unregister this system\n"
                "  identity     Show system identity\n"
                "  list         List entitlements / available pools\n"
                "  attach       Attach a subscription pool\n"
                "  refresh      Refresh local entitlement certificates\n"
                "  repos        List or enable/disable repositories\n"
                "  clean        Remove all local data\n"
            )

        def _status_block() -> str:
            if not getattr(st, "rhsm_registered", False):
                self.state.last_exit_code = 1
                return (
                    "+-------------------------------------------+\n"
                    "   System Status Details\n"
                    "+-------------------------------------------+\n"
                    "Overall Status:       Not registered\n"
                    "System Purpose Status: Unknown\n"
                )
            overall = "Current" if getattr(st, "rhsm_entitlement_valid", True) else "Invalid"
            if overall != "Current":
                self.state.last_exit_code = 1
            return (
                "+-------------------------------------------+\n"
                "   System Status Details\n"
                "+-------------------------------------------+\n"
                f"Overall Status:       {overall}\n"
                "System Purpose Status: Matched\n"
                f"Last check-in:        {time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n"
            )

        if sub == "status":
            return _status_block()

        if sub == "identity":
            if not getattr(st, "rhsm_registered", False):
                self.state.last_exit_code = 1
                return "subscription-manager is not registered. Use 'register' to register this system."
            return (
                f"system identity: f4a9c2e1-8b3d-4a7e-9c1f-2d5e6a7b8c9d\n"
                f"name: {st.hostname}\n"
                f"org name: FixitLab Practice Org\n"
                f"org ID: {getattr(st, 'rhsm_org_id', '15678901')}\n"
                f"environment: Library\n"
            )

        if sub == "register":
            # Parse --username/--password/--org/--activationkey loosely
            username = getattr(st, "rhsm_username", "")
            password = getattr(st, "rhsm_password", "")
            org = getattr(st, "rhsm_org_id", "")
            actkey = getattr(st, "rhsm_activation_key", "")
            i = 2
            while i < len(p):
                tok = p[i]
                if tok in ("--username", "-u") and i + 1 < len(p):
                    username = p[i + 1]; i += 2; continue
                if tok.startswith("--username="):
                    username = tok.split("=", 1)[1]; i += 1; continue
                if tok in ("--password", "-p") and i + 1 < len(p):
                    password = p[i + 1]; i += 2; continue
                if tok.startswith("--password="):
                    password = tok.split("=", 1)[1]; i += 1; continue
                if tok in ("--org", "--organization") and i + 1 < len(p):
                    org = p[i + 1]; i += 2; continue
                if tok in ("--activationkey", "--activation-key") and i + 1 < len(p):
                    actkey = p[i + 1]; i += 2; continue
                i += 1
            ok_user = username == getattr(st, "rhsm_username", username)
            ok_pass = password == getattr(st, "rhsm_password", password)
            ok_key = (not actkey) or actkey == getattr(st, "rhsm_activation_key", actkey)
            if not (ok_user and ok_pass and ok_key):
                self.state.last_exit_code = 1
                return "HTTP error (401 - Unauthorized): Invalid username or password"
            st.rhsm_registered = True
            st.rhsm_entitlement_valid = True
            st.rhsm_org_id = org or st.rhsm_org_id
            st.rhsm_repos_enabled = {
                "rhel-9-for-x86_64-baseos-rpms",
                "rhel-9-for-x86_64-appstream-rpms",
            }
            self._write_healthy_redhat_repo()
            return (
                "Registering to: subscription.rhsm.redhat.com:443/subscription\n"
                f"Organization: {st.rhsm_org_id}\n"
                "The system has been registered with ID: f4a9c2e1-8b3d-4a7e-9c1f-2d5e6a7b8c9d\n"
                "The registered system name is: " + st.hostname
            )

        if sub == "unregister":
            st.rhsm_registered = False
            st.rhsm_entitlement_valid = False
            st.rhsm_repos_enabled = set()
            return "Unregistering from: subscription.rhsm.redhat.com:443/subscription\nSystem has been unregistered."

        if sub == "list":
            avail = "--available" in p or "--all" in p
            if not getattr(st, "rhsm_registered", False):
                self.state.last_exit_code = 1
                return "This system is not yet registered. Try 'subscription-manager register'."
            if avail:
                return (
                    "+-------------------------------------------+\n"
                    "    Available Subscriptions\n"
                    "+-------------------------------------------+\n"
                    f"Subscription Name:   Red Hat Enterprise Linux Server\n"
                    f"Provides:            Red Hat Enterprise Linux\n"
                    f"SKU:                 RH00001\n"
                    f"Pool ID:             {getattr(st, 'rhsm_pool_id', 'pool')}\n"
                    f"Available:           10\n"
                    f"Suggested:           1\n"
                    f"Service Type:        L1-L3\n"
                    f"Roles:               Red Hat Enterprise Linux Server\n"
                )
            if getattr(st, "rhsm_entitlement_valid", True):
                return (
                    "+-------------------------------------------+\n"
                    "    Installed Product Status\n"
                    "+-------------------------------------------+\n"
                    "Product Name:   Red Hat Enterprise Linux for x86_64\n"
                    "Product ID:     479\n"
                    "Version:        9.3\n"
                    "Arch:           x86_64\n"
                    "Status:         Subscribed\n"
                    "Status Details: \n"
                    "Starts:         01/01/2024\n"
                    "Ends:           01/01/2030\n"
                )
            self.state.last_exit_code = 1
            return (
                "+-------------------------------------------+\n"
                "    Installed Product Status\n"
                "+-------------------------------------------+\n"
                "Product Name:   Red Hat Enterprise Linux for x86_64\n"
                "Product ID:     479\n"
                "Version:        9.3\n"
                "Arch:           x86_64\n"
                "Status:         Not Subscribed\n"
                "Status Details: Not supported by a valid subscription.\n"
            )

        if sub == "attach":
            if not getattr(st, "rhsm_registered", False):
                self.state.last_exit_code = 1
                return "This system is not yet registered."
            pool = getattr(st, "rhsm_pool_id", "")
            if "--pool" in p:
                idx = p.index("--pool")
                if idx + 1 < len(p):
                    pool = p[idx + 1]
            if pool and pool != getattr(st, "rhsm_pool_id", pool):
                self.state.last_exit_code = 1
                return f"Pool '{pool}' could not be found."
            st.rhsm_entitlement_valid = True
            st.rhsm_repos_enabled = {
                "rhel-9-for-x86_64-baseos-rpms",
                "rhel-9-for-x86_64-appstream-rpms",
            }
            self._write_healthy_redhat_repo()
            return (
                f"Successfully attached a subscription for: Red Hat Enterprise Linux Server\n"
                f"Pool ID: {getattr(st, 'rhsm_pool_id', pool)}"
            )

        if sub == "refresh":
            if not getattr(st, "rhsm_registered", False):
                self.state.last_exit_code = 1
                return "This system is not yet registered."
            # Refresh restores entitlement when the lab ticket credentials are valid.
            st.rhsm_entitlement_valid = True
            if not st.rhsm_repos_enabled:
                st.rhsm_repos_enabled = {
                    "rhel-9-for-x86_64-baseos-rpms",
                    "rhel-9-for-x86_64-appstream-rpms",
                }
            self._write_healthy_redhat_repo()
            return "All local data refreshed"

        if sub == "clean":
            st.rhsm_registered = False
            st.rhsm_entitlement_valid = False
            st.rhsm_repos_enabled = set()
            return "All local data removed"

        if sub == "repos":
            if "--list" in p or len(p) == 2:
                repos = [
                    ("rhel-9-for-x86_64-baseos-rpms", "Red Hat Enterprise Linux 9 for x86_64 - BaseOS (RPMs)"),
                    ("rhel-9-for-x86_64-appstream-rpms", "Red Hat Enterprise Linux 9 for x86_64 - AppStream (RPMs)"),
                    ("rhel-9-for-x86_64-supplementary-rpms", "Red Hat Enterprise Linux 9 for x86_64 - Supplementary (RPMs)"),
                ]
                enabled = getattr(st, "rhsm_repos_enabled", set()) or set()
                blocks = []
                for rid, name in repos:
                    blocks.append(
                        "+----------------------------------------------------------+\n"
                        f"Repo ID:   {rid}\n"
                        f"Repo Name: {name}\n"
                        f"Repo URL:  https://cdn.redhat.com/content/dist/rhel9/$releasever/$basearch/os\n"
                        f"Enabled:   {1 if rid in enabled else 0}\n"
                    )
                return "\n".join(blocks)
            # --enable / --disable
            i = 2
            while i < len(p):
                tok = p[i]
                if tok in ("--enable", "-e") and i + 1 < len(p):
                    rid = p[i + 1]
                    st.rhsm_repos_enabled = set(getattr(st, "rhsm_repos_enabled", set()) or set())
                    st.rhsm_repos_enabled.add(rid)
                    i += 2
                    continue
                if tok.startswith("--enable="):
                    st.rhsm_repos_enabled = set(getattr(st, "rhsm_repos_enabled", set()) or set())
                    st.rhsm_repos_enabled.add(tok.split("=", 1)[1])
                    i += 1
                    continue
                if tok in ("--disable", "-d") and i + 1 < len(p):
                    rid = p[i + 1]
                    st.rhsm_repos_enabled = set(getattr(st, "rhsm_repos_enabled", set()) or set())
                    st.rhsm_repos_enabled.discard(rid)
                    i += 2
                    continue
                i += 1
            if getattr(st, "rhsm_repos_enabled", None):
                self._write_healthy_redhat_repo()
            return "Repositories updated."

        self.state.last_exit_code = 1
        return f"Error: invalid option or command '{sub}'. Use 'subscription-manager --help'."

    def _write_healthy_redhat_repo(self) -> None:
        """Rewrite /etc/yum.repos.d/redhat.repo from enabled RHSM repos."""
        enabled = getattr(self.state, "rhsm_repos_enabled", set()) or set()
        lines = ["# Generated by subscription-manager — do not edit by hand\n"]
        for rid in sorted(enabled):
            lines.append(
                f"[{rid}]\n"
                f"name={rid}\n"
                f"baseurl=https://cdn.redhat.com/content/dist/rhel9/$releasever/$basearch/os\n"
                f"enabled=1\n"
                f"gpgcheck=1\n\n"
            )
        if not enabled:
            lines.append("# no repositories enabled\n")
        self.state._mkdir("/etc/yum.repos.d")
        self.state._write_file("/etc/yum.repos.d/redhat.repo", "".join(lines))

    def _resolve_hostname(self, host: str) -> str:
        """Best-effort DNS in the lab: known aliases -> deterministic IPs."""
        aliases = {
            "localhost": "127.0.0.1",
            "google.com": "142.250.72.14",
            "www.google.com": "142.250.72.14",
            "redhat.com": "23.185.0.2",
            "github.com": "140.82.112.3",
        }
        if host in aliases:
            return aliases[host]
        # Deterministic public-looking A record for anything else.
        h = sum(ord(c) for c in host)
        return f"93.184.{h % 256}.{(h * 7) % 254 + 1}"

    # ── Core coreutils / text tools ──────────────────────────────────

    def _cmd_true(self, p: list[str]) -> str:
        self.state.last_exit_code = 0
        return ""

    def _cmd_false(self, p: list[str]) -> str:
        self.state.last_exit_code = 1
        return ""

    def _input_lines(self, files: list[str], err_prefix: str) -> tuple[list[str] | None, str]:
        """Read lines from file args, else piped stdin. Returns (lines, error)."""
        if files:
            content = self.state.read_file(files[-1])
            if content is None:
                return None, f"{err_prefix}: {files[-1]}: No such file or directory"
            return content.splitlines(), ""
        stdin = self._stdin_lines()
        return (stdin if stdin is not None else []), ""

    def _cmd_cut(self, p: list[str]) -> str:
        # cut -d: -f1  |  cut -f2  |  cut -c1-3  (field or char selection)
        delim = "\t"
        fields = None
        chars = None
        files: list[str] = []
        i = 1
        while i < len(p):
            tok = p[i]
            if tok == "-d" and i + 1 < len(p):
                delim = p[i + 1]; i += 2; continue
            if tok.startswith("-d"):
                delim = tok[2:] or "\t"; i += 1; continue
            if tok == "-f" and i + 1 < len(p):
                fields = p[i + 1]; i += 2; continue
            if tok.startswith("-f"):
                fields = tok[2:]; i += 1; continue
            if tok == "-c" and i + 1 < len(p):
                chars = p[i + 1]; i += 2; continue
            if tok.startswith("-c"):
                chars = tok[2:]; i += 1; continue
            if not tok.startswith("-"):
                files.append(tok)
            i += 1
        lines, err = self._input_lines(files, "cut")
        if lines is None:
            return err

        def indices(spec: str, upper: int) -> list[int]:
            out: list[int] = []
            for part in spec.split(","):
                if "-" in part:
                    a, b = part.split("-", 1)
                    lo = int(a) if a else 1
                    hi = int(b) if b else upper
                    out.extend(range(lo, hi + 1))
                elif part:
                    out.append(int(part))
            return out

        result = []
        for ln in lines:
            if chars is not None:
                idx = indices(chars, len(ln))
                result.append("".join(ln[j - 1] for j in idx if 1 <= j <= len(ln)))
            elif fields is not None:
                cols = ln.split(delim)
                # cut prints lines without the delimiter unchanged.
                if delim not in ln:
                    result.append(ln)
                    continue
                idx = indices(fields, len(cols))
                picked = [cols[j - 1] for j in idx if 1 <= j <= len(cols)]
                result.append(delim.join(picked))
            else:
                result.append(ln)
        return "\n".join(result)

    def _cmd_tr(self, p: list[str]) -> str:
        # tr SET1 SET2  |  tr -d SET  |  tr -s SET  (operates on stdin)
        delete = "-d" in p
        squeeze = "-s" in p
        args = [a for a in p[1:] if not a.startswith("-")]
        data = getattr(self, "_stdin", None) or ""

        def expand(s: str) -> str:
            # '\n', '\t', '\0' and the like name one character, as in tr(1).
            s = re.sub(r"\\([0-7]{1,3}|[abfnrtv\\])",
                       lambda m: chr(int(m[1], 8)) if m[1][0].isdigit() else
                       {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\"}[m[1]], s)
            out = ""
            i = 0
            while i < len(s):
                if i + 2 < len(s) and s[i + 1] == "-":
                    for c in range(ord(s[i]), ord(s[i + 2]) + 1):
                        out += chr(c)
                    i += 3
                else:
                    out += s[i]
                    i += 1
            # Common POSIX class shortcuts.
            return out

        set1 = expand(args[0]) if args else ""
        set1 = set1.replace("[:lower:]", "abcdefghijklmnopqrstuvwxyz").replace(
            "[:upper:]", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        if delete:
            return "".join(c for c in data if c not in set1)
        if squeeze and len(args) == 1:
            out = ""
            prev = None
            for c in data:
                if c in set1 and c == prev:
                    continue
                out += c
                prev = c
            return out
        set2 = expand(args[1]) if len(args) > 1 else ""
        set2 = set2.replace("[:lower:]", "abcdefghijklmnopqrstuvwxyz").replace(
            "[:upper:]", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        if not set2:
            return data
        table = {}
        for k, c in enumerate(set1):
            table[c] = set2[k] if k < len(set2) else set2[-1]
        return "".join(table.get(c, c) for c in data)

    def _cmd_tee(self, p: list[str]) -> str:
        # tee [-a] FILE... — write stdin to files AND pass it through.
        append = "-a" in p
        files = [a for a in p[1:] if not a.startswith("-")]
        data = getattr(self, "_stdin", None) or ""
        payload = data if data.endswith("\n") or data == "" else data + "\n"
        for f in files:
            self.state.write_file(f, payload, append=append)
        # tee echoes stdin on to its own stdout.
        return data.rstrip("\n")

    def _cmd_xargs(self, p: list[str]) -> str:
        # xargs [-I{}] CMD ... — build a command from the leading command args
        # and the whitespace-split stdin words, then run it once.
        data = getattr(self, "_stdin", None) or ""
        words = data.split()
        args = p[1:]
        replace = None
        per = None
        while args and re.fullmatch(r"-(?:[nLP]\d*|r|0|t|-no-run-if-empty|-null)", args[0]):
            flag = args[0]
            if re.fullmatch(r"-[nLP]", flag) and len(args) > 1:
                per = int(args[1]) if flag in ("-n", "-L") and args[1].isdigit() else per
                args = args[2:]
                continue
            if re.fullmatch(r"-[nL]\d+", flag):
                per = int(flag[2:])
            args = args[1:]
        if args and args[0] == "-I" and len(args) > 1:
            replace = args[1]
            args = args[2:]
        elif args and args[0].startswith("-I"):
            replace = args[0][2:]
            args = args[1:]
        if not args:
            # Default command is echo.
            return " ".join(words)
        if replace:
            outputs = []
            for w in (words or [""]):
                cmd = " ".join(a.replace(replace, w) for a in args)
                out = self.run(cmd)
                if out:
                    outputs.append(out)
            return "\n".join(outputs)
        if per:
            outputs = []
            for i in range(0, max(len(words), 1), per):
                out = self.run(" ".join(args) + (" " + " ".join(shlex.quote(w) for w in words[i:i + per]) if words else ""))
                if out:
                    outputs.append(out)
            return "\n".join(outputs)
        cmd = " ".join(args) + (" " + " ".join(words) if words else "")
        return self.run(cmd)

    def _cmd_stat(self, p: list[str]) -> str:
        fmt = None
        files: list[str] = []
        i = 1
        while i < len(p):
            tok = p[i]
            if tok in ("-c", "--format") and i + 1 < len(p):
                fmt = p[i + 1]; i += 2; continue
            if tok.startswith("-c"):
                fmt = tok[2:]; i += 1; continue
            if not tok.startswith("-"):
                files.append(tok)
            i += 1
        if not files:
            return "stat: missing operand"
        out = []
        for f in files:
            ap = self.state.resolve_path(f)
            node = self.state.vfs.get(ap)
            is_dir = self.state.is_dir(ap)
            if node is None and not is_dir:
                out.append(f"stat: cannot statx '{f}': No such file or directory")
                self.state.last_exit_code = 1
                continue
            mode = node.get("mode", "755" if is_dir else "644") if isinstance(node, dict) else "644"
            owner = node.get("owner", "root") if isinstance(node, dict) else "root"
            group = node.get("group", owner) if isinstance(node, dict) else "root"
            content = node.get("content", "") if isinstance(node, dict) else ""
            size = 4096 if is_dir else len(content)
            ftype = "directory" if is_dir else "regular file"
            shown = f
            if isinstance(node, dict) and node.get("type") == "symlink":
                is_dir, ftype, size, shown = False, "symbolic link", len(node["target"]), f"{f} -> {node['target']}"
            if fmt:
                mapping = {
                    "%n": f, "%s": str(size), "%a": mode, "%U": owner, "%G": group,
                    "%F": ftype, "%i": "131074", "%h": "1", "%Y": str(int(self.state.file_mtime(ap))),
                    "%y": time.strftime("%Y-%m-%d %H:%M:%S.000000000 +0000", time.gmtime(self.state.file_mtime(ap))),
                }
                rendered = fmt
                for k, v in mapping.items():
                    rendered = rendered.replace(k, v)
                out.append(rendered)
            else:
                sym = self._mode_symbolic(mode)
                when = time.strftime("%Y-%m-%d %H:%M:%S.000000000 +0000", time.gmtime(self.state.file_mtime(ap)))
                out.append(
                    f"  File: {shown}\n"
                    f"  Size: {size:<15} Blocks: 8          IO Block: 4096   {ftype}\n"
                    f"Access: (0{mode.lstrip('0').rjust(3, '0')}/{'d' if is_dir else 'l' if ftype == 'symbolic link' else '-'}{sym})  Uid: (    0/{owner:>6})   Gid: (    0/{group:>6})\n"
                    f"Access: {when}\n"
                    f"Modify: {when}\n"
                    f"Change: {when}"
                )
        return "\n".join(out)

    def _cmd_du(self, p: list[str]) -> str:
        p = self._short_form(p, {"summarize": "-s", "human-readable": "-h"})
        summarize = "-s" in "".join(a for a in p[1:] if a.startswith("-"))
        human = "h" in "".join(a for a in p[1:] if a.startswith("-"))
        targets = [a for a in p[1:] if not a.startswith("-")] or [self.state.cwd]

        def size_of(ap: str) -> int:
            total = 0
            if self.state.is_dir(ap):
                prefix = ap.rstrip("/") + "/"
                for path, node in self.state.vfs.items():
                    if (path == ap or path.startswith(prefix)) and isinstance(node, dict) \
                            and node.get("type") == "file":
                        total += int(node.get("reported_bytes") or len(node.get("content", "")))
                return total or 4096
            node = self.state.vfs.get(ap)
            if isinstance(node, dict) and node.get("type") == "file":
                if node.get("reported_bytes"):
                    return int(node["reported_bytes"])
                return len(node.get("content", ""))
            content = self.state.read_file(ap)
            return len(content) if content is not None else 0

        def human_kb(nbytes: int) -> str:
            kb = max(1, (nbytes + 1023) // 1024)
            if not human:
                return str(kb)
            if kb < 1024:
                return f"{kb}K"
            return f"{kb / 1024:.1f}M"

        out = []
        for t in targets:
            ap = self.state.resolve_path(t)
            if self.state.read_file(ap) is None and not self.state.is_dir(ap):
                out.append(f"du: cannot access '{t}': No such file or directory")
                self.state.last_exit_code = 1
                continue
            out.append(f"{human_kb(size_of(ap))}\t{t}")
        return "\n".join(out)

    def _cmd_nproc(self, p: list[str]) -> str:
        return str(getattr(self.state, "cpu_count", 4))

    def _cmd_basename(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return "basename: missing operand"
        name = args[0].rstrip("/").split("/")[-1] or "/"
        if len(args) > 1 and name.endswith(args[1]):
            name = name[: -len(args[1])] or name
        return name

    def _cmd_dirname(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return "dirname: missing operand"
        path = args[0].rstrip("/")
        if "/" not in path:
            return "."
        head = path.rsplit("/", 1)[0]
        return head or "/"

    def _cmd_readlink(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return ""
        if p[0].endswith("realpath") or any(a in ("-f", "-e", "-m", "--canonicalize") for a in p[1:]):
            return self.state.follow(args[0])
        node = self.state.vfs.get(self.state.resolve_path(args[0]))
        if isinstance(node, dict) and node.get("type") == "symlink":
            return node["target"]
        self.state.last_exit_code = 1
        return ""

    def _cmd_seq(self, p: list[str]) -> str:
        nums = [a for a in p[1:] if not a.startswith("-") or a.lstrip("-").isdigit()]
        try:
            vals = [int(x) for x in nums]
        except ValueError:
            return "seq: invalid floating point argument"
        if len(vals) == 1:
            start, step, end = 1, 1, vals[0]
        elif len(vals) == 2:
            start, step, end = vals[0], 1, vals[1]
        elif len(vals) >= 3:
            start, step, end = vals[0], vals[1], vals[2]
        else:
            return "seq: missing operand"
        if step and (end - start) // step > MAX_ITEMS:
            raise ShellLimit("seq: the range is too large for this terminal")
        if step == 0:
            return ""
        out = []
        v = start
        if step > 0:
            while v <= end:
                out.append(str(v)); v += step
        else:
            while v >= end:
                out.append(str(v)); v += step
        return "\n".join(out)

    def _cmd_sleep(self, p: list[str]) -> str:
        # Do NOT actually block the terminal in the sim — just succeed.
        self.state.last_exit_code = 0
        return ""

    def _sysctl_store(self) -> dict:
        store = getattr(self.state, "sysctl", None)
        if store is None:
            store = {
                "vm.swappiness": "30",
                "net.ipv4.ip_forward": "0",
                "kernel.hostname": self.state.hostname,
                "fs.file-max": "9223372036854775807",
                "net.ipv4.tcp_syncookies": "1",
                "vm.max_map_count": "65530",
            }
            conf = self.state.read_file("/etc/sysctl.conf") or ""
            for line in conf.splitlines():
                key, sep, value = line.partition("=")
                if sep and not key.lstrip().startswith("#"):
                    store[key.strip()] = value.strip()
            self.state.sysctl = store
        for key, value in store.items():
            self.state.write_file("/proc/sys/" + key.replace(".", "/"), value + "\n")
        return store

    def _cmd_sysctl(self, p: list[str]) -> str:
        store = self._sysctl_store()
        args = [a for a in p[1:] if not a.startswith("-")]
        if "-a" in p or "--all" in p:
            return "\n".join(f"{k} = {v}" for k, v in store.items())
        if "-w" in p or (args and "=" in args[0]):
            for a in args:
                if "=" in a:
                    k, v = a.split("=", 1)
                    # what the key was before it was changed by hand: a boot goes back to it
                    self.state.__dict__.setdefault("_sysctl_undo", {}).setdefault(k.strip(), store.get(k.strip()))
                    store[k.strip()] = v.strip()
                    self._sysctl_store()
                    return f"{k.strip()} = {v.strip()}"
            return ""
        if not args:
            return "\n".join(f"{k} = {v}" for k, v in store.items())
        out = []
        for key in args:
            if key in store:
                out.append(f"{key} = {store[key]}")
            else:
                out.append(f"sysctl: cannot stat /proc/sys/{key.replace('.', '/')}: No such file or directory")
                self.state.last_exit_code = 255
        return "\n".join(out)

    def _cmd_diff(self, p: list[str]) -> str:
        files = [a for a in p[1:] if not a.startswith("-")]
        if len(files) < 2:
            return "diff: missing operand"
        a = self.state.read_file(files[0])
        b = self.state.read_file(files[1])
        if a is None:
            self.state.last_exit_code = 2
            return f"diff: {files[0]}: No such file or directory"
        if b is None:
            self.state.last_exit_code = 2
            return f"diff: {files[1]}: No such file or directory"
        if a == b:
            self.state.last_exit_code = 0
            return ""
        import difflib
        self.state.last_exit_code = 1
        if "-u" in p or "--unified" in p:
            ud = difflib.unified_diff(
                a.splitlines(), b.splitlines(),
                fromfile=files[0], tofile=files[1], lineterm="")
            return "\n".join(ud)
        # Default (normal) diff: emit a compact ed-style summary.
        alines, blines = a.splitlines(), b.splitlines()

        def span(first: int, last: int) -> str:
            return str(last) if last - first <= 1 else f"{first + 1},{last}"

        out = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, alines, blines, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            left = str(i1) if tag == "insert" else span(i1, i2)
            right = str(j1) if tag == "delete" else span(j1, j2)
            out.append(left + {"replace": "c", "delete": "d", "insert": "a"}[tag] + right)
            out += [f"< {x}" for x in alines[i1:i2]]
            if tag == "replace":
                out.append("---")
            out += [f"> {y}" for y in blines[j1:j2]]
        return "\n".join(out)

    def _hash_targets(self, p: list[str], algo, label: str) -> str:
        import hashlib
        files = [a for a in p[1:] if not a.startswith("-") or a == "-"]
        flags = [a for a in p[1:] if a.startswith("-") and a != "-"]
        if any(a == "--check" or (not a.startswith("--") and "c" in a) for a in flags):
            return self._check_sums(files, flags, algo, label)
        if not files and self._stdin_lines() is not None:
            data = (getattr(self, "_stdin", "") or "").encode()
            return f"{algo(data).hexdigest()}  -"
        out = []
        for f in files:
            content = self.state.read_file(f)
            if content is None:
                out.append(f"{label}: {f}: No such file or directory")
                self.state.last_exit_code = 1
                continue
            out.append(f"{algo(content.encode()).hexdigest()}  {f}")
        return "\n".join(out)

    def _check_sums(self, lists: list[str], flags: list[str], algo, label: str) -> str:
        """`<sum> -c LIST`: every listed file is hashed again; any mismatch or unreadable file exits 1."""
        status, quiet = "--status" in flags, "--quiet" in flags
        width = algo().digest_size * 2
        line_re = re.compile(rf"^([0-9a-fA-F]{{{width}}}) [ *](.+)$")
        out: list[str] = []
        failed = False
        for name in lists or ["-"]:
            text = (getattr(self, "_stdin", "") or "") if name == "-" else self.state.read_file(name)
            if text is None:
                out.append(f"{label}: {name}: No such file or directory")
                failed = True
                continue
            matched = [m for m in (line_re.match(row.rstrip("\r")) for row in text.splitlines()) if m]
            if not matched:
                out.append(f"{label}: {'standard input' if name == '-' else name}: no properly formatted checksum lines found")
                failed = True
                continue
            bad = unreadable = 0
            for m in matched:
                digest, target = m.group(1).lower(), m.group(2)
                content = self.state.read_file(target)
                if content is None:
                    unreadable += 1
                    if not status:
                        out += [f"{label}: {target}: No such file or directory", f"{target}: FAILED open or read"]
                elif algo(content.encode()).hexdigest() != digest:
                    bad += 1
                    if not status:
                        out.append(f"{target}: FAILED")
                elif not (status or quiet):
                    out.append(f"{target}: OK")
            if unreadable and not status:
                out.append(f"{label}: WARNING: {unreadable} listed file{'s' if unreadable > 1 else ''} could not be read")
            if bad and not status:
                out.append(f"{label}: WARNING: {bad} computed checksum{'s' if bad > 1 else ''} did NOT match")
            failed = failed or bool(bad or unreadable)
        self.state.last_exit_code = 1 if failed else 0
        return "\n".join(out)

    def _cmd_md5sum(self, p: list[str]) -> str:
        import hashlib
        return self._hash_targets(p, hashlib.md5, "md5sum")

    def _cmd_sha1sum(self, p: list[str]) -> str:
        import hashlib
        return self._hash_targets(p, hashlib.sha1, "sha1sum")

    def _cmd_sha512sum(self, p: list[str]) -> str:
        import hashlib
        return self._hash_targets(p, hashlib.sha512, "sha512sum")

    def _cmd_sha256sum(self, p: list[str]) -> str:
        import hashlib
        return self._hash_targets(p, hashlib.sha256, "sha256sum")

    # ── Networking / TLS tools ───────────────────────────────────────

    def _resolve_dns(self, name: str) -> str | None:
        """Resolve a hostname the way the sim's /etc/hosts + known IPs would."""
        if name in ("localhost", "127.0.0.1", "::1"):
            return "127.0.0.1"
        hosts = self.state.read_file("/etc/hosts") or ""
        for raw in hosts.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            cols = line.split()
            if name in cols[1:]:
                return cols[0]
        host_ips = getattr(self, "_host_ips", {})
        if name in host_ips:
            return host_ips[name]
        if re.match(r"^\d+\.\d+\.\d+\.\d+$", name):
            return name
        resolv = self.state.read_file("/etc/resolv.conf")
        servers = [ln.split()[1] for ln in (resolv or "").splitlines() if ln.startswith("nameserver") and len(ln.split()) > 1]
        if resolv is not None and not [s for s in servers if s != "0.0.0.0"]:
            return None
        # A handful of well-known public names resolve deterministically so DNS
        # lookups in labs succeed offline.
        known = {
            "example.com": "93.184.216.34",
            "google.com": "142.250.72.14",
            "github.com": "140.82.121.4",
        }
        return known.get(name) or company_env.dns_lookup(getattr(self.state, "session_id", None), name)

    def _cmd_dig(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-") and not a.startswith("@")]
        short = "+short" in p
        args = [a for a in args if not a.startswith("+")]
        rtype = "A"
        name = ""
        for a in args:
            if a.upper() in ("A", "AAAA", "MX", "TXT", "NS", "CNAME", "PTR", "SOA"):
                rtype = a.upper()
            else:
                name = a
        if not name:
            return "; <<>> DiG 9.16 <<>> \n;; global options: +cmd"
        ip = self._resolve_dns(name)
        if short:
            return ip or ""
        if ip is None:
            return (f"; <<>> DiG 9.16.23 <<>> {name}\n;; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN\n"
                    f";; QUESTION SECTION:\n;{name}.\t\tIN\t{rtype}")
        return (f"; <<>> DiG 9.16.23 <<>> {name}\n"
                f";; ->>HEADER<<- opcode: QUERY, status: NOERROR\n\n"
                f";; QUESTION SECTION:\n;{name}.\t\tIN\t{rtype}\n\n"
                f";; ANSWER SECTION:\n{name}.\t300\tIN\t{rtype}\t{ip}\n\n"
                f";; Query time: 1 msec\n;; SERVER: 127.0.0.53#53(127.0.0.53)")

    def _cmd_nslookup(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return "> "
        name = args[0]
        ip = self._resolve_dns(name)
        if ip is None:
            return (f"Server:\t\t127.0.0.53\nAddress:\t127.0.0.53#53\n\n"
                    f"** server can't find {name}: NXDOMAIN")
        return (f"Server:\t\t127.0.0.53\nAddress:\t127.0.0.53#53\n\n"
                f"Non-authoritative answer:\nName:\t{name}\nAddress: {ip}")

    def _cmd_host(self, p: list[str]) -> str:
        args = [a for a in p[1:] if not a.startswith("-")]
        if not args:
            return "Usage: host [options] name"
        name = args[0]
        ip = self._resolve_dns(name)
        if ip is None:
            return f"Host {name} not found: 3(NXDOMAIN)"
        return f"{name} has address {ip}"

    def _cmd_nc(self, p: list[str]) -> str:
        # nc -zv HOST PORT — connectivity probe. Succeeds when the port maps to a
        # running service and (for the local host) the firewall allows it.
        args = [a for a in p[1:] if not a.startswith("-")]
        if len(args) < 2:
            return "nc: missing host/port"
        hostarg, portarg = args[0], args[1]
        try:
            port = int(portarg)
        except ValueError:
            return f"nc: port number invalid: {portarg}"
        ip = self._resolve_dns(hostarg)
        if ip is None:
            return f"nc: getaddrinfo for host \"{hostarg}\" port {port}: Name or service not known"
        local = ip in ("127.0.0.1",) or hostarg in ("localhost", self.state.hostname)
        st = self.state if local else self._server_state()
        port_to_svc = {22: "sshd", 80: "nginx", 443: "nginx", 3306: "mysqld",
                       5432: "postgresql", 6379: "redis", 8080: "nginx"}
        svc_name = port_to_svc.get(port)
        svc = st.services.get(svc_name) if svc_name else None
        listening = bool(svc and svc.active == "active") or port == 22
        if local and listening and not st.firewall.is_port_open(port) and port != 22:
            listening = False
        if listening:
            return (f"Ncat: Version 7.92\n"
                    f"Connection to {ip} {port} port [tcp/*] succeeded!")
        self.state.last_exit_code = 1
        return f"Ncat: Connection refused."

    def _cmd_wget(self, p: list[str]) -> str:
        url = next((a for a in p[1:] if a.startswith("http") or "://" in a
                    or "." in a), "")
        if not url:
            return "wget: missing URL"
        # Reuse the curl body plumbing for the actual fetch semantics.
        body = self._cmd_curl(["curl", url])
        if body.startswith("curl:"):
            reason = body.split(")", 1)[-1].strip() or "failed"
            self.state.last_exit_code = 4
            return (f"--2026-06-14 10:00:00--  {url}\n"
                    f"Resolving host... failed: {reason}.")
        host = url.split("://", 1)[-1].split("/", 1)[0]
        return (f"--2026-06-14 10:00:00--  {url}\n"
                f"Resolving {host}... 127.0.0.1\nConnecting to {host}|127.0.0.1|:80... connected.\n"
                f"HTTP request sent, awaiting response... 200 OK\n"
                f"Length: {len(body)} [text/html]\nSaving to: 'index.html'\n\n"
                f"'index.html' saved [{len(body)}/{len(body)}]")

    def _cmd_openssl(self, p: list[str]) -> str:
        if len(p) < 2:
            return "usage: openssl command [ options ]"
        sub = p[1]
        if sub == "version":
            return "OpenSSL 3.0.7 1 Nov 2022 (Library: OpenSSL 3.0.7 1 Nov 2022)"
        if sub == "rand":
            n = 16
            for tok in p[2:]:
                if tok.isdigit():
                    n = int(tok)
            import hashlib
            digest = hashlib.sha256(f"{self.state.hostname}:{n}".encode()).hexdigest()
            if "-hex" in p:
                return digest[: n * 2]
            return digest[: n * 2]
        if sub == "x509":
            return ("subject=CN = sim.fixitlab.local\n"
                    "issuer=CN = FixitLab Root CA\n"
                    "notBefore=Jun 14 10:00:00 2026 GMT\n"
                    "notAfter=Jun 14 10:00:00 2027 GMT")
        if sub in ("genrsa", "genpkey"):
            out = next((p[i + 1] for i, a in enumerate(p[:-1]) if a == "-out"), "")
            # SIMULATED-CREDENTIAL: placeholder text, not key material.
            pem = "-----BEGIN PRIVATE KEY-----\nThisIsALabKeyAndContainsNoRealKeyMaterial\n-----END PRIVATE KEY-----"
            if out:
                self.state.write_file(self.state.resolve_path(out), pem + "\n")
                return ""
            return pem
        if sub == "s_client":
            return ("CONNECTED(00000003)\n"
                    "depth=0 CN = sim.fixitlab.local\n"
                    "Verify return code: 0 (ok)")
        if sub in ("dgst", "sha256"):
            files = [a for a in p[2:] if not a.startswith("-")]
            if files:
                import hashlib
                content = self.state.read_file(files[0]) or ""
                return f"SHA256({files[0]})= {hashlib.sha256(content.encode()).hexdigest()}"
        self.state.last_exit_code = 1
        return f"Invalid command '{sub}'; type \"help\" for a list."

    def _cmd_iptables(self, p: list[str]) -> str:
        # A thin veneer over the firewalld state so port-open checks stay
        # consistent. Supports -L/-S listing and -A ... --dport N -j ACCEPT.
        fw = self.state.firewall
        line = " ".join(p)
        if "-L" in p or "--list" in p:
            open_ports = []
            z = fw.runtime.get(fw.default_zone, {})
            for ptok in z.get("ports", []):
                open_ports.append(ptok.split("/")[0])
            if "http" in z.get("services", []):
                open_ports.append("80")
            rules = "\n".join(
                f"ACCEPT     tcp  --  anywhere    anywhere    tcp dpt:{pt}"
                for pt in sorted(set(open_ports), key=lambda x: int(x) if x.isdigit() else 0))
            drops = "\n".join(
                f"DROP       all  --  {ip}       anywhere"
                for ip in sorted(getattr(self.state, "blocked_ips", set()) or [])
            )
            body = "\n".join(x for x in (rules, drops) if x)
            return ("Chain INPUT (policy ACCEPT)\n"
                    "target     prot opt source      destination\n"
                    f"{body}" if body else
                    "Chain INPUT (policy ACCEPT)\ntarget     prot opt source      destination")
        if "-S" in p:
            return "-P INPUT ACCEPT\n-P FORWARD ACCEPT\n-P OUTPUT ACCEPT"
        if "-A" in p or "-I" in p:
            m = re.search(r"--dport\s+(\d+)", line)
            if m and "ACCEPT" in line:
                fw.add_port(f"{m.group(1)}/tcp", permanent=True)
                fw.add_port(f"{m.group(1)}/tcp", permanent=False)
            return ""
        if "-D" in p or "-F" in p:
            return ""
        return ""

    def _cmd_ufw(self, p: list[str]) -> str:
        fw = self.state.firewall
        if len(p) < 2:
            return "ERROR: not enough args"
        sub = p[1]
        if sub == "status":
            z = fw.runtime.get(fw.default_zone, {})
            rows = []
            for ptok in z.get("ports", []):
                port = ptok.split("/")[0]
                rows.append(f"{port + '/tcp':<26}ALLOW       Anywhere")
            body = "\n".join(rows) if rows else ""
            return ("Status: active\n\n"
                    "To                         Action      From\n"
                    "--                         ------      ----\n" + body)
        if sub == "allow":
            target = p[2] if len(p) > 2 else ""
            port = re.sub(r"[^0-9]", "", target.split("/")[0])
            if port:
                fw.add_port(f"{port}/tcp", permanent=True)
                fw.add_port(f"{port}/tcp", permanent=False)
                return f"Rule added"
            return "Rule added"
        if sub in ("enable", "disable", "reload", "deny", "delete"):
            return f"Firewall {sub}d"
        return "ufw: ok"

    def _cmd_watch(self, p: list[str]) -> str:
        # Non-interactive: run the wrapped command once and show a header, as a
        # single-shot `watch -n1 CMD` snapshot would.
        args = list(p[1:])
        while args and args[0].startswith("-"):
            if args[0] in ("-n", "--interval") and len(args) > 1:
                args = args[2:]
            else:
                args = args[1:]
        if not args:
            return "Usage: watch [options] command"
        cmd = " ".join(args)
        header = f"Every 2.0s: {cmd}"
        body = self.run(cmd)
        return f"{header}\n\n{body}" if body else header

    def _notify_guest_power(self, action: str) -> None:
        """Unified-server model: tell the VMware side that the guest OS changed
        power state from inside the terminal, so the VM tile / console reflects a
        reboot or power-off. Best-effort + session-gated (no-op for plain Linux
        labs, which have no VMware session)."""
        sid = getattr(self.state, "session_id", "") or ""
        if not sid:
            return
        if self.state.__dict__.get("_peer_of") is not None:
            # An ssh session to another machine: that machine's platform, never the lab's own server.
            if not self._tell_platform(action != "poweroff"):
                self._report_power(self.state, action != "poweroff")
            return
        try:
            from .vmware_bridge import record_guest_power
            record_guest_power(sid, action)
        except Exception:
            pass
        self._report_power(self.state, action != "poweroff")
        if action != "poweroff":
            self._tell_cloud()
            return
        try:
            from apps.labs import crosstech  # its terminal host is not the console's instance
            if not crosstech.has_lab(getattr(self.state, "scenario_slug", "")):
                from .server_identity import stop_cloud_instance
                stop_cloud_instance(sid, getattr(self.state, "hostname", ""))
        except Exception:
            logger.warning("could not stop the cloud instance for %s", sid, exc_info=True)

    def _tell_platform(self, reboot: bool) -> bool:
        """A peer machine's reboot or shutdown, made on its platform. True when a platform holds that machine."""
        from . import platform_power

        self.state.__dict__["_platform_told"] = True
        held = platform_power.apply(getattr(self.state, "session_id", None), self.state.hostname, reboot)
        if reboot:
            if held:
                self.state.boot_time = time.time()
            hw_faults.reset_done(self.state.session_id, self.state.hostname)
        return held

    def _tell_cloud(self) -> None:
        """This machine rebooted itself: the cloud console that holds it records it."""
        from . import guest_platform, platform_power

        self.state.__dict__["_platform_told"] = True
        names, addresses = guest_platform._identity(self)  # noqa: SLF001 - the names its platforms know it by
        if platform_power.cloud_reboot(getattr(self.state, "session_id", None), names, addresses):
            self.state.boot_time = time.time()  # this boot, not a second one when the console's event is read

    def _change_block(self, action: str) -> str | None:
        """Refusal text when this lab is under change control and ``action`` has no approved change."""
        from apps.itsm.change import blocked
        return blocked(getattr(self.state, "session_id", None), action)

    def _cmd_reboot(self, p: list[str]) -> str:
        if refusal := self._change_block("reboot"):
            return refusal
        self.state.__dict__.pop("su_stack", None)
        # Restart the uptime clock. The unified engine resets boot_time again in
        # _reboot_from_shell after running the boot sequence; doing it here too
        # keeps the bare-shell (no-engine) path correct and is idempotent.
        self.state.boot_time = time.time()
        if svc_runtime.applies(self.state):
            svc_runtime.boot(self.state)
        self._notify_guest_power("reboot")
        return "__REBOOT__"

    def _cmd_shutdown(self, p: list[str]) -> str:
        # `shutdown -r` reboots; anything else (incl. bare `shutdown`, `-h`, `-P`)
        # powers the guest off. Both propagate to the VMware VM power state.
        if refusal := self._change_block("reboot" if "-r" in p else "poweroff"):
            return refusal
        if "-r" in p:
            self.state.boot_time = time.time()
            self.state._host_powered_off = False
            if svc_runtime.applies(self.state):
                svc_runtime.boot(self.state)
            self._notify_guest_power("reboot")
            return "__REBOOT__"
        self.state._host_powered_off = True
        self._notify_guest_power("poweroff")
        try:
            sid = getattr(self.state, "session_id", None)
            if sid and self.state.__dict__.get("_peer_of") is None:
                from .server_identity import get_primary, set_power
                primary = get_primary(sid)
                if primary:
                    set_power(sid, primary["id"], "off", source="terminal")
        except Exception:
            pass
        return "System shutdown modelled. The system is going down NOW!"

    def _cmd_poweroff(self, p: list[str]) -> str:
        if refusal := self._change_block("poweroff"):
            return refusal
        self.state._host_powered_off = True
        self._notify_guest_power("poweroff")
        try:
            sid = getattr(self.state, "session_id", None)
            if sid and self.state.__dict__.get("_peer_of") is None:
                from .server_identity import get_primary, set_power
                primary = get_primary(sid)
                if primary:
                    set_power(sid, primary["id"], "off", source="terminal")
        except Exception:
            pass
        return "Powering off."

    def _cmd_exit(self, p: list[str]) -> str:
        from .shell_term import pop_session
        left_session = pop_session(self.state)
        if left_session:
            return left_session
        home = self.state.__dict__.get("_peer_of")
        if home is None:
            return "logout"
        left, self.state = self.state.hostname, home
        return f"logout\nConnection to {left} closed."
