"""The live machine beside a lesson: the same simulated shell the labs use, one per learner and lesson.

The database keeps only the list of commands the learner typed.  A machine is cached in memory and rebuilt by replaying
that list whenever it is missing or stale (restart, another worker process, cache eviction), so every check runs
against state derived from what the server itself executed, never from anything the browser claims.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import OrderedDict
from functools import lru_cache
from types import SimpleNamespace

from apps.labs.editor_core import EditorSession, apply_frame, console_request

from .lesson_consoles import CONSOLES
from .lesson_consoles_depth import CONSOLES as DEPTH_CONSOLES
from .lesson_consoles_more import CONSOLES as MORE_CONSOLES
from .lesson_consoles_projects import CONSOLES as PROJECT_CONSOLES
from .lesson_consoles_tracks import CONSOLES as TRACK_CONSOLES
from .lesson_worlds_delivery import CONSOLES as DELIVERY_CONSOLES
from .lesson_worlds_dev import CONSOLES as DEV_CONSOLES
from .lesson_worlds_infra import CONSOLES as INFRA_CONSOLES
from .lesson_worlds_storage import CONSOLES as STORAGE_CONSOLES
from .lessons.base import RUN, TASK, Lesson, Step

MAX_COMMAND_LEN = 1000
MAX_HISTORY = 300
MAX_OUTPUT = 20_000
MAX_CACHED = 64
logger = logging.getLogger(__name__)

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# A save or a quit made in the editor is kept in the command list like a command, so a replay writes the same file.
EDITOR_PREFIX = "\x01editor "
MAX_EDIT = 20_000
_POWER = {"reboot", "poweroff", "halt", "shutdown", "init"}
_NO_POWER = "Rebooting or powering off is not part of this lesson; use Reset lesson to start the machine again."


class LessonEnv:
    def __init__(self, lesson: Lesson):
        from apps.labs.provisioner.simulation import linux_world, lw_boot
        from apps.labs.provisioner.simulation.linux_labs import begin
        from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

        self.lesson = lesson
        self.history: list[dict] = []     # {"cmd", "code"} of every command run on this machine
        self.transcript: list[dict] = []  # {"cmd", "output", "prompt"} for redrawing the terminal
        self.consoles: dict = {}
        self.node: dict | None = None     # GPU lessons run on the modelled GPU node instead of the Linux shell
        self.node_editor = SimpleNamespace(editor=None)
        self.editor_result: dict = {}
        if lesson.sim_type == "gpu":
            from apps.vmware_sim import gpu_world

            self.engine = self.shell = None
            self.node = gpu_world.base_world(f"lesson-{lesson.slug}", hostname=lesson.hostname)
            lesson.setup(self)
            gpu_world.clean_trace(self.node)
            return
        self.engine = UnifiedSimulationEngine("", lesson.sim_type)
        self.shell = self.engine.shell
        begin(self.state, f"lesson-{lesson.slug}", lesson.hostname)
        lesson.setup(self)
        lw_boot.snapshot_persistent(self.state)
        linux_world.install(self.shell)
        for name, lab in lesson.consoles:
            self.consoles[name] = {**CONSOLES, **MORE_CONSOLES, **TRACK_CONSOLES, **PROJECT_CONSOLES, **DEPTH_CONSOLES,
                                   **DELIVERY_CONSOLES, **DEV_CONSOLES, **INFRA_CONSOLES, **STORAGE_CONSOLES}[name](self, lab)
        self.state.cwd = lesson.cwd
        self.state.last_exit_code = 0

    @property
    def state(self):
        return self.node if self.node is not None else self.shell.state

    @property
    def prompt(self) -> str:
        if "control-node" in self.consoles or "control-node-world" in self.consoles:
            return "runner@awx-control:~/project$ "
        if self.node is not None:
            return f"root@{self.lesson.hostname}:~# "
        return _ANSI.sub("", str(self.shell.prompt))

    def _dispatch(self, command: str, words: list[str]) -> tuple[str, int]:
        console = next((c for c in self.consoles.values() if c.owns(words)), None)
        if console is not None:
            output, code = console.run(command if getattr(console, "keeps_sudo", False) else command.removeprefix("sudo "))
            self.state.last_exit_code = code
            return output, code
        for other in self.consoles.values():
            other.before_shell()
        output = str(self.shell.run(command))
        code = self.state.last_exit_code or 0
        for other in self.consoles.values():
            other.after_shell()
        return output, code

    @property
    def editor_owner(self):
        return self.shell.state if self.node is None else self.node_editor

    def editor_descriptor(self) -> dict | None:
        session = self.editor_owner.editor
        return session.describe() if session is not None else None

    def _node_editor(self, request: dict) -> tuple[str, int]:
        from apps.vmware_sim import gpu_shell

        if not request["path"]:
            return f"{request['name']}: missing filename", 1
        path = gpu_shell.norm(self.node, request["path"])
        content = gpu_shell.read_file(self.node, path)

        def write(text, _force, to):
            return f"E212: Can't open file for writing: {to or path}" if gpu_shell.write_file(self.node, to or path, text) else ""

        self.node_editor.editor = EditorSession(path, content or "", writer=write, tool=request["tool"], new=content is None,
                                                readonly=request["readonly"], line=request["line"])
        return "", 0

    def edit(self, frame: dict) -> None:
        """One write or quit of the editor; what it printed joins the terminal transcript."""
        self.editor_result = apply_frame(self.editor_owner, frame)
        said = _ANSI.sub("", str(self.editor_result.get("done") or "")).strip("\n")
        if said and self.transcript:
            self.transcript[-1]["output"] = "\n".join(x for x in (self.transcript[-1]["output"], said) if x)[:MAX_OUTPUT]

    def alive(self) -> bool:
        """False once an engine session behind this machine has expired; the machine is then rebuilt."""
        return all(console.alive() for console in self.consoles.values())

    def run(self, command: str) -> tuple[str, int]:
        if (command or "").startswith(EDITOR_PREFIX):
            self.edit(json.loads(command[len(EDITOR_PREFIX):]))
            return str(self.editor_result.get("done") or ""), 0
        command = (command or "").strip()
        if not command or command.startswith("#"):
            return "", 0
        prompt = self.prompt
        words = command.split()
        if words[0] == "sudo" and len(words) > 1:
            words = words[1:]
        self.editor_owner.editor = None   # a new command: an editor left open by a closed page is gone
        if words[0] in _POWER:
            output, code = _NO_POWER, 1
        elif self.node is not None and console_request(command):
            output, code = self._node_editor(console_request(command))
        elif self.node is not None:
            from apps.vmware_sim import gpu_shell

            try:
                result = gpu_shell.run_line(self.node, command)
                output, code = str(result["out"]), result["exit"]
            except Exception:  # noqa: BLE001 - the terminal answers with a message, never a server error
                logger.warning("lesson command failed", exc_info=True)
                output, code = "bash: the lesson terminal could not run that command", 1
        else:
            try:
                output, code = self._dispatch(command, words)
            except Exception:  # noqa: BLE001 - the terminal answers with a message, never a server error
                logger.warning("lesson command failed", exc_info=True)
                output, code = "bash: the lesson terminal could not run that command", 1
            if self.state.editor is not None:
                output = output.replace("__EDITOR__", "")
            if output == "__REBOOT__":
                output, code = _NO_POWER, 1
        output = _ANSI.sub("", output.replace("\r\n", "\n"))[:MAX_OUTPUT]
        self.history.append({"cmd": command, "code": code})
        self.transcript.append({"cmd": command, "output": output, "prompt": prompt})
        del self.transcript[:-100]
        return output, code


# --------------------------------------------------------------------------- per-learner machines
class _Slot:
    def __init__(self):
        self.lock = threading.RLock()
        self.env: LessonEnv | None = None
        self.applied: list[str] = []


_slots: OrderedDict[tuple, _Slot] = OrderedDict()
_slots_lock = threading.Lock()


def slot_for(key: tuple) -> _Slot:
    with _slots_lock:
        slot = _slots.get(key)
        if slot is None:
            slot = _slots[key] = _Slot()
            while len(_slots) > MAX_CACHED:
                _slots.popitem(last=False)
        _slots.move_to_end(key)
        return slot


def sync(slot: _Slot, lesson: Lesson, commands: list[str]) -> LessonEnv:
    """The slot's machine brought to exactly `commands`; call while holding slot.lock."""
    if slot.env is None or slot.env.lesson is not lesson or not slot.env.alive() or commands[: len(slot.applied)] != slot.applied:
        slot.env, slot.applied = LessonEnv(lesson), []
    for command in commands[len(slot.applied):]:
        slot.env.run(command)
        slot.applied.append(command)
    return slot.env


def forget(key: tuple) -> None:
    with _slots_lock:
        _slots.pop(key, None)


# --------------------------------------------------------------------------- grading
def _attempts(env: LessonEnv, pattern: str) -> list[int]:
    """Exit statuses of the typed lines that ran the wanted command, oldest first."""
    rx = re.compile(r"(?:^|&&|\|\||;|\|)\s*(?:sudo\s+)?(?:" + pattern + ")")
    return [entry["code"] for entry in env.history if rx.search(entry["cmd"])]


def check_step(env: LessonEnv, step: Step) -> tuple[bool, str]:
    if step.kind == RUN:
        missing = []
        for command, pattern in zip(step.commands, step.expect):
            codes = _attempts(env, pattern)
            if not any(code in step.ok_codes for code in codes):
                missing.append((command, codes))
        if not missing:
            return True, "You ran the commands."
        command, codes = missing[0]
        more = f" Then {len(missing) - 1} more." if len(missing) > 1 else ""
        if codes:
            return False, (f"Ran, but failed (exit status {codes[-1]}): {command}\n"
                           f"Next: read what it printed in the terminal, put that right and run it again.{more}")
        return False, f"Not run yet: {command}\nNext: press Put in terminal, press Enter, then check again.{more}"
    if step.kind == TASK:
        done, detail = step.check(env)
        if done:
            return True, "Verified on your machine."
        hint = " Show a hint if you are stuck." if step.hints else ""
        return False, f"{detail}\nNext: change that on the machine, then check again.{hint}"
    return False, "This step is not checked on the machine."


@lru_cache(maxsize=None)
def reference_outputs(lesson_slug: str) -> dict[str, list[dict]]:
    """What each step's commands print on a machine where the earlier steps were done as documented."""
    from .lessons import get_lesson

    env = LessonEnv(get_lesson(lesson_slug))
    shown: dict[str, list[dict]] = {}
    for step in env.lesson.steps:
        if step.kind in (RUN, TASK):
            shown[step.id] = [{"cmd": command, "output": env.run(command)[0]} for command in step.commands]
    return shown
