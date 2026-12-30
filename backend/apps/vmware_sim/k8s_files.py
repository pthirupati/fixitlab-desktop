"""Project files of a simulated Kubernetes environment: one `{absolute path: text}` table under /home/lab that the
editor, the terminal, `kubectl apply` and `docker build` all read. Nothing here touches the real filesystem.
"""
from __future__ import annotations

import posixpath
import re
import shlex

from apps.labs.editor_core import console_request, descriptor

ROOT = "/home/lab"
MAX_FILES = 200
MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
MAX_PATH = 200
MAX_DEPTH = 8
_SEGMENT = re.compile(r"[A-Za-z0-9_.@+=-]+")


class FileError(ValueError):
    pass


def resolve(path: str) -> str:
    """The absolute path under /home/lab for a name the learner gave. Refuses anything that leaves it."""
    raw = str(path or "").strip()
    if not raw:
        raise FileError("a file name is required")
    if ".." in raw.split("/"):
        raise FileError(f"{raw}: '..' is not allowed in a path")
    full = posixpath.normpath(raw if raw.startswith("/") else f"{ROOT}/{raw}")
    if not full.startswith(ROOT + "/"):
        raise FileError(f"{raw}: files must stay under {ROOT}")
    parts = full[len(ROOT) + 1:].split("/")
    if len(full) > MAX_PATH or len(parts) > MAX_DEPTH or not all(_SEGMENT.fullmatch(p) for p in parts):
        raise FileError(f"{raw}: use letters, digits, '.', '-', '_' and '/' in file names")
    return full


def relative(full: str) -> str:
    return full[len(ROOT) + 1:]


def listing(files: dict) -> list[str]:
    """Every project file, relative to /home/lab."""
    return sorted(relative(p) for p in files if p.startswith(ROOT + "/"))


def under(files: dict, directory: str) -> list[str]:
    prefix = directory.rstrip("/") + "/"
    return sorted(p for p in files if p.startswith(prefix))


def _check_room(files: dict, full: str, text: str) -> None:
    size = len(text.encode("utf-8", "replace"))
    if size > MAX_FILE_BYTES:
        raise FileError(f"{relative(full)}: files are limited to {MAX_FILE_BYTES // 1024} KB")
    if full not in files and len(files) >= MAX_FILES:
        raise FileError(f"the project is limited to {MAX_FILES} files")
    total = sum(len(v.encode("utf-8", "replace")) for k, v in files.items() if k != full)
    if total + size > MAX_TOTAL_BYTES:
        raise FileError(f"the project is limited to {MAX_TOTAL_BYTES // (1024 * 1024)} MB")


def write(files: dict, path: str, text: str) -> str:
    full = resolve(path)
    if under(files, full):
        raise FileError(f"{relative(full)}: is a directory")
    parent = posixpath.dirname(full)
    while parent != ROOT:
        if parent in files:
            raise FileError(f"{relative(parent)}: is a file, not a directory")
        parent = posixpath.dirname(parent)
    _check_room(files, full, text)
    files[full] = text
    return relative(full)


def delete(files: dict, path: str) -> list[str]:
    """Remove a file, or a directory and everything in it. Returns what went."""
    full = resolve(path)
    gone = [full] if full in files else under(files, full)
    if not gone:
        raise FileError(f"{relative(full)}: no such file")
    for p in gone:
        del files[p]
    return [relative(p) for p in gone]


def rename(files: dict, source: str, target: str) -> str:
    src, dst = resolve(source), resolve(target)
    if src not in files:
        raise FileError(f"{relative(src)}: no such file")
    if dst in files:
        raise FileError(f"{relative(dst)}: already exists")
    text = files.pop(src)
    try:
        return write(files, dst, text)
    except FileError:
        files[src] = text
        raise


def list_dir(files: dict, path: str = ROOT) -> list[str] | None:
    """`ls` of a directory: names, directories with a trailing slash. None when there is no such directory."""
    prefix = path.rstrip("/") + "/"
    names = set()
    for p in files:
        if p.startswith(prefix):
            head, sep, _ = p[len(prefix):].partition("/")
            names.add(head + ("/" if sep else ""))
    if not names and path.rstrip("/") != ROOT:
        return None
    return sorted(names)


def editor_request(files: dict, line: str, run) -> dict | None:
    """``vi file`` or ``kubectl edit object`` typed in the lab terminal: the answer that opens the editor, else None.

    `run(line)` runs a command and returns {"output", "exit_code"}.
    """
    reply = {"ok": True, "message": "", "output": "", "exit_code": 0}
    request = console_request(line)
    if request:
        if not request["path"]:
            return {**reply, "output": f"{request['name']}: missing filename", "exit_code": 1}
        typed = request["path"]
        try:
            path = resolve(typed.replace("~/", "", 1) if typed.startswith("~/") else typed)
        except FileError as exc:
            return {**reply, "output": f'"{typed}": {exc}', "exit_code": 1}
        if under(files, path):
            return {**reply, "output": f'"{typed}" is a directory', "exit_code": 1}
        text = files.get(path)
        return {**reply, "editor": descriptor(path, text or "", tool=request["tool"], new=text is None,
                                              readonly=request["readonly"], line=request["line"])}
    try:
        argv = shlex.split(line or "")
    except ValueError:
        return None
    if len(argv) < 3 or argv[0] not in ("kubectl", "k") or argv[1] != "edit" or any(a in ("|", ";", "&&", ">") for a in argv):
        return None
    got = run(shlex.join(["kubectl", "get", *argv[2:], "-o", "yaml"]))
    if got["exit_code"]:
        return {**reply, "output": got["output"], "exit_code": got["exit_code"]}
    return {**reply, "editor": {**descriptor("/tmp/kubectl-edit.yaml", got["output"].rstrip("\n") + "\n"), "apply": "manifest"}}
