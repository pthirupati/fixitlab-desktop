"""One editor protocol for every lab console.

A console that is asked for ``vi``/``nano`` answers with a descriptor (``describe``); the web app opens the editor on it
and sends the buffer back to be written to the simulated file. Nothing here knows about a particular simulator.
"""
from __future__ import annotations

import base64
import json
import shlex
import uuid

EDITOR_COMMANDS = ("vi", "vim", "view", "rvim", "nano", "vimdiff")
MAX_CONTENT = 1_000_000


def parse_argv(argv: list[str]) -> dict:
    """``vi [-R] [+N] file...`` -> tool, files, readonly and the starting line."""
    name = argv[0].rsplit("/", 1)[-1]
    tool = "nano" if name == "nano" else "vimdiff" if name == "vimdiff" else "vim"
    readonly, line, files, options = name == "view", 0, [], True
    for arg in argv[1:]:
        if options and arg == "--":
            options = False
        elif options and arg.startswith("+") and arg[1:].isdigit():
            line = int(arg[1:])
        elif options and arg == "+":
            line = 10 ** 9
        elif options and arg.startswith("-") and len(arg) > 1:
            if tool != "nano" and "R" in arg:
                readonly = True
            elif tool == "nano" and arg in ("-v", "--view"):
                readonly = True
            elif tool != "nano" and "d" in arg:
                tool = "vimdiff"
        else:
            files.append(arg)
    return {"tool": tool, "files": files, "readonly": readonly, "line": line}


def console_request(line: str) -> dict | None:
    """For consoles whose commands are run by an engine: is this line just an editor on a file?

    Returns None for anything else (pipes and command lists stay with the engine's shell).
    """
    try:
        argv = shlex.split(line or "")
    except ValueError:
        return None
    sudo = False
    while argv and argv[0] == "sudo":
        sudo, argv = True, argv[1:]
        if argv and argv[0] in ("-e", "--edit"):
            argv = ["vi", *argv[1:]]
    if argv and argv[0] == "sudoedit":
        sudo, argv = True, ["vi", *argv[1:]]
    if not argv or argv[0].rsplit("/", 1)[-1] not in EDITOR_COMMANDS:
        return None
    if any(a in ("|", ";", "&&", "||", ">", ">>", "&") for a in argv):
        return None
    name = argv[0].rsplit("/", 1)[-1]
    args = parse_argv(argv)
    return {**args, "sudo": sudo, "name": name, "path": args["files"][0] if args["files"] else ""}


def descriptor(path: str, content: str, *, tool: str = "vim", readonly: bool = False, new: bool = False, title: str = "",
               line: int = 0, other: dict | None = None, swap: dict | None = None, message: str = "",
               session_id: str = "") -> dict:
    """What the web app needs to open the editor."""
    out = {"id": session_id or uuid.uuid4().hex, "tool": tool, "path": path, "content": content,
           "readonly": readonly, "new": new}
    for key, value in (("title", title), ("line", line), ("other", other), ("swap", swap), ("message", message)):
        if value:
            out[key] = value
    return out


class EditorSession:
    """An open editor: where its writes go and what happens when it is left.

    ``writer(content, force, path)`` returns "" or the editor's error message. ``finisher(session, choice)`` returns
    ``{"done": text}``, ``{"ask": {"text", "choices"}}`` or ``{"reopen": True}``.
    """

    def __init__(self, path: str, content: str, *, writer, finisher=None, on_close=None, **shown):
        self.id = uuid.uuid4().hex
        self.path = path
        self.original = content
        self.saved: str | None = None   # what the editor last wrote, None if it never did
        self.shown = shown
        self.announced = False
        self._writer, self._finisher, self._on_close = writer, finisher, on_close

    def describe(self) -> dict:
        return descriptor(self.path, self.original if self.saved is None else self.saved, session_id=self.id, **self.shown)

    def write(self, content: str, force: bool = False, path: str = "") -> dict:
        if len(content) > MAX_CONTENT:
            return {"ok": False, "message": "E342: Out of memory! (the file is too large for this lab)"}
        error = self._writer(content, force, path)
        if error:
            return {"ok": False, "message": error}
        if not path:
            self.saved = content
        return {"ok": True, "message": ""}

    def finish(self, choice: str | None = None) -> dict:
        if choice == "delete-swap":
            return {"ok": True}
        result = self._finisher(self, choice) if self._finisher and choice != "abort" else {"done": ""}
        if "done" in result and self._on_close:
            self._on_close(self)
        return result


def apply_frame(state, frame: dict) -> dict:
    """One request of the editor against ``state.editor``: {"action": "write"|"finish", ...}."""
    session = getattr(state, "editor", None)
    wanted = frame.get("session")
    if session is None or (wanted and wanted != session.id):
        return {"ok": False, "message": "E999: this editor session has ended: copy your text and open the file again",
                **({"done": ""} if frame.get("action") == "finish" else {})}
    if frame.get("action") == "write":
        return session.write(str(frame.get("content", "")), bool(frame.get("force")), str(frame.get("path", "")))
    if frame.get("action") != "finish":
        return {"ok": False, "message": "unknown editor request"}
    result = session.finish(frame.get("choice"))
    if "done" in result:
        state.editor = None
    return result


# ── the terminal socket ──────────────────────────────────────────────────────
OSC = "\x1b]7777;"


def osc(kind: str, payload: dict) -> str:
    """An escape sequence the lab terminal reads and never displays."""
    body = base64.b64encode(json.dumps(payload).encode()).decode()
    return f"{OSC}{kind};{body}\x07"
