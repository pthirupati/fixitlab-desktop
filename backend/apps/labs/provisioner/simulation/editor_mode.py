"""vi, vim, view, nano, vimdiff and the commands that open an editor, on a lab machine's file system."""
from __future__ import annotations

import logging
import re
import shlex

from apps.labs.editor_core import EditorSession, apply_frame, parse_argv

from . import lw_fs
from .lw_core import lx

logger = logging.getLogger(__name__)
MARK = "__EDITOR__"

__all__ = ["MARK", "EditorSession", "apply_frame", "open_editor", "open_temp"]


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] or "/"


# Scratch directories every machine has, even where the lab's file table does not list them.
_SCRATCH = ("/tmp", "/var/tmp", "/dev/shm")


def _dir(state, path: str) -> bool:
    return state.is_dir(path) or (path in _SCRATCH and path not in state.vfs)


def _can_create(state, user: str, directory: str) -> bool:
    if directory in _SCRATCH and directory not in state.vfs:
        return True
    return _may(state, user, directory, "w") and _may(state, user, directory, "x")


def _may(state, user: str, path: str, want: str) -> bool:
    return user == "root" or lw_fs.can(state, user, path, want)


def _swap_path(path: str) -> str:
    return f"{_parent(path).rstrip('/')}/.{path.rsplit('/', 1)[1]}.swp"


def _after_save(shell) -> None:
    """A saved file takes effect the way one written by a command does."""
    from . import svc_runtime

    try:
        shell._run_line_hooks()
        svc_runtime.sync(shell.state)
        shell._follow_product_lab(shell.state)
    except Exception:  # noqa: BLE001 - derived state must never lose the learner's write
        logger.warning("state refresh after an editor write failed", exc_info=True)


def _change_refusal(state, path: str, content: str, node: dict | None) -> str:
    """Change control: saving a changed configuration file in a scored lab needs an approved change."""
    sid = getattr(state, "session_id", None)
    if not sid or (node and node.get("content") == content):
        return ""
    from apps.itsm import change, config_changes, product_labs

    wanted = ["config"] if config_changes.is_config(path) else product_labs.save_classes(state, path)
    return (change.require(sid, wanted) or "").replace("\n", " ") if wanted else ""


def write_as(shell, user: str, path: str, content: str, force: bool) -> str:
    """Write `content` for `user`; "" or the message vim shows."""
    state = shell.state
    p = state.resolve_path(path)
    node = state.vfs.get(p)
    exists = isinstance(node, dict) and node.get("type") == "file"
    if state.is_dir(p):
        return f'E502: "{path}" is a directory'
    if exists:
        owner = node.get("owner", "root")
        if not (_may(state, user, p, "w") or (force and user == owner)):
            return "E45: 'readonly' option is set (add ! to override)" if not force else f"E212: Can't open file for writing: {path}"
    elif not _dir(state, _parent(p)):
        return f"E212: Can't open file for writing: {path}"
    elif not _can_create(state, user, _parent(p)):
        return f"E212: Can't open file for writing: {path}"
    refusal = _change_refusal(state, p, content, node if exists else None)
    if refusal:
        return refusal
    keep = {k: node[k] for k in ("mode", "owner", "group") if k in node} if exists else {}
    previous = state.current_user
    state.current_user = user
    try:
        state.write_file(p, content)
        if keep:
            state.vfs[p].update(keep)
        elif lx(state).get("active"):
            lw_fs.after_write(state, p, None)
        elif user != "root":
            state.vfs[p].update({"owner": user, "group": user})
        _after_save(shell)
    except Exception:  # noqa: BLE001 - size limits and the like are an editor message, not a crash
        logger.warning("editor write failed", exc_info=True)
        return f"E514: write error (file system full?): {path}"
    finally:
        state.current_user = previous
    return ""


def _fail(state, text: str, code: int = 1) -> str:
    state.last_exit_code = code
    return text


def _read(state, user: str, path: str) -> tuple[str, str, bool, bool]:
    """(content, message, readonly, new) of the file as `user` may see it."""
    p = state.resolve_path(path)
    content = state.read_file(p)
    if content is None:
        return "", "" if _dir(state, _parent(p)) else f'"{path}" [New DIRECTORY]', False, True
    if not _may(state, user, p, "r"):
        return "", f'"{path}" [Permission Denied]', True, False
    mode = str((state.vfs.get(p) or {}).get("mode", "644"))[-3:]
    no_write_bit = len(mode) == 3 and mode[0] in "0145"
    return content, "", no_write_bit or not _may(state, user, p, "w"), False


def open_editor(shell, argv: list[str]) -> str:
    """``vi``/``vim``/``view``/``nano``/``vimdiff`` typed at a prompt."""
    state = shell.state
    state.last_exit_code = 0
    args = parse_argv(argv)
    name = argv[0].rsplit("/", 1)[-1]
    files = args["files"]
    if not files and name != "nano" and args["tool"] != "vimdiff":
        files = ["[No Name]"]
    if not files:
        return _fail(state, f"{name}: missing filename")
    if args["tool"] == "vimdiff" and len(files) < 2:
        return _fail(state, "vimdiff: two files are needed")
    user = state.current_user
    scratch = files[0] == "[No Name]"
    path = files[0] if scratch else state.resolve_path(files[0])
    if not scratch and state.is_dir(path):
        return _fail(state, f'"{files[0]}" is a directory')
    content, message, readonly, new = ("", '"[No Name]"', False, True) if scratch else _read(state, user, path)
    readonly = readonly or args["readonly"]
    other = None
    if args["tool"] == "vimdiff":
        text, _msg, _ro, _new = _read(state, user, files[1])
        other = {"path": state.resolve_path(files[1]), "content": text}

    swap, own_swap = None, ""
    if args["tool"] != "nano" and not scratch:
        sp = _swap_path(path)
        if state.read_file(sp) is not None:
            swap = {"name": sp, "user": (state.vfs.get(sp) or {}).get("owner", "root")}
            own_swap = sp
        elif not readonly and _dir(state, _parent(path)) and _can_create(state, user, _parent(path)):
            state.write_file(sp, "b0VIM 8.2\n")
            state.vfs[sp].update({"mode": "600", "owner": user, "group": user})
            own_swap = sp

    def writer(text: str, force: bool, to: str) -> str:
        target = to or path
        if target == "[No Name]":
            return "E32: No file name"
        return write_as(shell, user, target, text, force)

    def close(_session) -> None:
        if own_swap and state.read_file(own_swap) is not None:
            state.vfs.pop(own_swap, None)

    class Session(EditorSession):
        def finish(self, choice=None):
            if choice == "delete-swap" and own_swap:
                state.vfs.pop(own_swap, None)
            if choice == "abort":   # leaving at the swap prompt: the other session's swap file stays
                return {"done": ""}
            return super().finish(choice)

    state.editor = Session(path, content, writer=writer, on_close=close, tool=args["tool"], readonly=readonly, new=new,
                           line=args["line"], other=other, swap=swap, message=message)
    return MARK


def open_temp(shell, title: str, content: str, on_quit, *, tool: str = "vim", line: int = 0) -> str:
    """An editor on a temporary copy; `on_quit(written_text_or_None, choice)` installs it when the editor is left."""
    shell.state.last_exit_code = 0
    user, cwd = shell.state.current_user, shell.state.cwd

    def finisher(session, choice):
        state = shell.state
        previous, here = state.current_user, state.cwd
        state.current_user, state.cwd = user, cwd
        try:
            result = on_quit(session.saved, choice)
            if "done" in result:
                _after_save(shell)
            return result
        finally:
            state.current_user, state.cwd = previous, here

    shell.state.editor = EditorSession(title, content, writer=lambda text, force, to: "", finisher=finisher,
                                       tool=tool, line=line)
    return MARK


# ── commands that open an editor on a temporary file ─────────────────────────
RETRY = [{"key": "y"}, {"key": "n"}]


def crontab(shell, user: str) -> str:
    """``crontab -e``: the table is installed when the editor is left, if it was written and parses."""
    from .lw_sec import CRON_USER_SPOOL, parse_cron_line

    state = shell.state
    spool = f"{CRON_USER_SPOOL}/{user}"
    old = state.read_file(spool)

    def on_quit(text, choice):
        if choice == "y":
            return {"reopen": True, "message": ""}
        if choice == "n":
            return {"done": "crontab: errors in crontab file, edits discarded"}
        if text is None or text == (old or ""):
            return {"done": "crontab: no changes made to crontab"}
        errors = []
        for number, raw in enumerate(text.split("\n"), 1):
            parsed = parse_cron_line(raw, False)
            if parsed and parsed.get("error"):
                errors.append(f'"/tmp/crontab":{number}: {parsed["error"]}')
        if errors:
            return {"ask": {"text": "\n".join(errors) + "\ncrontab: errors in crontab file, can't install.\n"
                                    "Do you want to retry the same edit? (y/n)", "choices": RETRY}}
        state.write_file(spool, text if text.endswith("\n") or not text else text + "\n")
        state.vfs[spool].update({"mode": "600", "owner": user, "group": user})
        return {"done": "crontab: installing new crontab"}

    return open_temp(shell, "/tmp/crontab", old or "", on_quit)


def visudo(shell, path: str) -> str:
    """``visudo``: a syntax error asks "What now?" and the file is not installed."""
    from .lw_sec import cmd_visudo

    state = shell.state
    target = state.resolve_path(path)
    old = state.read_file(target) or ""
    pending = {"text": None}

    def install(text):
        previous = (state.vfs.get(target) or {})
        state.write_file(target, text)
        state.vfs[target].update({"mode": previous.get("mode", "440"), "owner": "root", "group": "root"})

    def on_quit(text, choice):
        if choice == "e":
            return {"reopen": True, "message": ""}
        if choice == "x":
            return {"done": ""}
        if choice == "Q":
            install(pending["text"])
            return {"done": ""}
        if text is None or text == old:
            return {"done": "visudo: /etc/sudoers.tmp unchanged"}
        draft = "/etc/sudoers.tmp"
        state.write_file(draft, text)
        try:
            checked = cmd_visudo(shell, ["-c", "-f", draft])
        finally:
            state.vfs.pop(draft, None)
        if checked.code:
            pending["text"] = text
            return {"ask": {"text": f"{str(checked).replace(draft, path)}\nWhat now? (e)dit, e(x)it without saving, (Q)uit and save",
                            "choices": [{"key": "e"}, {"key": "x"}, {"key": "Q"}]}}
        install(text)
        return {"done": ""}

    return open_temp(shell, "/etc/sudoers.tmp", old, on_quit)


def systemctl_edit(shell, argv: list[str]) -> str:
    """``systemctl edit [--full] unit``: a drop-in (or the whole unit), followed by daemon-reload."""
    state = shell.state
    words = [a for a in argv if not a.startswith("-") and a not in ("systemctl", "edit")]
    if not words:
        return _fail(state, "Too few arguments.")
    unit = words[0] if "." in words[0] else f"{words[0]}.service"
    if state.current_user != "root":
        return _fail(state, f"Failed to edit {unit}: Permission denied")
    existing = next((p for p in (f"/etc/systemd/system/{unit}", f"/usr/lib/systemd/system/{unit}") if state.read_file(p) is not None), "")
    full = "--full" in argv
    if not existing and unit.removesuffix(".service") not in state.services and "--force" not in argv:
        return _fail(state, f"No files found for {unit}.\nRun 'systemctl edit --force --full {unit}' to create a new unit.")
    target = f"/etc/systemd/system/{unit}" if full else f"/etc/systemd/system/{unit}.d/override.conf"
    old = state.read_file(target)
    start = old if old is not None else (state.read_file(existing) or "") if full else ""

    def on_quit(text, _choice):
        if text is None or not text.strip():
            return {"done": f"Editing \"{target}\" canceled: temporary file is empty." if old is None else ""}
        directory = _parent(target)
        if directory not in state.vfs:
            state._mkdir(directory)
        state.write_file(target, text if text.endswith("\n") else text + "\n")
        shell.run("systemctl daemon-reload")
        return {"done": ""}

    return open_temp(shell, f"{_parent(target)}/.#{target.rsplit('/', 1)[1]}", start, on_quit)


def run_and_reopen(shell, command: str, path: str, text: str) -> str:
    """Put `text` in `path`, run `command` on it and give back what it printed."""
    shell.state.write_file(path, text)
    try:
        return str(shell.run(command))
    finally:
        shell.state.vfs.pop(shell.state.resolve_path(path), None)


def virsh_edit(shell, domain: str) -> str:
    state = shell.state
    old = str(shell.run(f"virsh dumpxml {shlex.quote(domain)}"))
    if state.last_exit_code:
        return old

    def on_quit(text, _choice):
        if text is None or text.strip() == old.strip():
            return {"done": f"Domain '{domain}' XML configuration not changed."}
        out = run_and_reopen(shell, "virsh define /tmp/virsh-edit.xml", "/tmp/virsh-edit.xml", text)
        if state.last_exit_code:
            return {"done": out}
        return {"done": f"Domain '{domain}' XML configuration edited."}

    return open_temp(shell, f"/tmp/virsh-{domain}.xml", old + "\n", on_quit)


def kubectl_edit(shell, argv: list[str]) -> str:
    """``kubectl edit`` in the machine's shell: the object's YAML, applied when the editor is left."""
    state = shell.state
    rest = argv[argv.index("edit") + 1:]
    get = shlex.join(["kubectl", "get", *rest, "-o", "yaml"])
    old = str(shell.run(get))
    if state.last_exit_code or not old.strip():
        return old
    shown = " ".join(a for a in rest if not a.startswith("-"))

    def on_quit(text, _choice):
        if text is None or text.strip() == old.strip():
            return {"done": "Edit cancelled, no changes made."}
        out = run_and_reopen(shell, "kubectl apply -f /tmp/kubectl-edit.yaml", "/tmp/kubectl-edit.yaml", text)
        return {"done": out if state.last_exit_code else re.sub(r" (configured|created|unchanged)$", " edited", out, flags=re.M) or f"{shown} edited"}

    return open_temp(shell, "/tmp/kubectl-edit.yaml", old + "\n", on_quit)


def git_commit(state, shell, repo, flags: list[str], start: str) -> str:
    """``git commit`` without -m: the message file, committed when the editor is left."""
    staged = "".join(f"#\t{'deleted:  ' if content is None else 'modified: '} {rel}\n" for rel, content in sorted(repo.staged.items()))
    template = (f"{start}\n# Please enter the commit message for your changes. Lines starting\n"
                f"# with '#' will be ignored, and an empty message aborts the commit.\n#\n# On branch {repo.head}\n"
                f"# Changes to be committed:\n{staged}#\n")

    def on_quit(text, _choice):
        body = "\n".join(line for line in (text if text is not None else template).split("\n") if not line.startswith("#")).strip()
        if text is None and not start:
            body = ""
        if not body:
            state.last_exit_code = 1
            return {"done": "Aborting commit due to empty commit message."}
        argv = ["git", "commit", "-m", body, *flags]
        from .git_commands import run_git
        return {"done": run_git(state, argv, shlex.join(argv))}

    return open_temp(shell, f"{repo.root}/.git/COMMIT_EDITMSG", template, on_quit)
