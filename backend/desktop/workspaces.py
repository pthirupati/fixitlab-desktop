"""Local workspaces: ordinary folders on this computer for a learner's own projects.

A workspace holds notes and copies of the files from labs. Everything in it can be
opened, edited and copied with any other program.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from django.conf import settings
from django.utils import timezone

META = "workspace.json"
MAX_NAME = 80
MAX_NOTES = 20_000
MAX_LISTED = 200
MAX_EXPORT_FILES = 500
MAX_EXPORT_BYTES = 20 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
# Folders of the simulated machine that hold what a learner works on.
EXPORT_ROOTS = ("/home", "/root", "/opt", "/srv", "/etc", "/var/www", "/tmp/lab")
_ID = re.compile(r"^[a-z0-9-]{1,80}$")
_BAD_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)


class WorkspaceError(ValueError):
    pass


class NotFound(WorkspaceError):
    pass


def root() -> Path:
    path = Path(settings.DATA_DIR) / "workspaces"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _folder(ws_id: str) -> Path:
    path = root() / ws_id if _ID.match(ws_id or "") else None
    if path is None or path.is_symlink() or not (path / META).is_file():
        raise NotFound("That workspace does not exist")
    return path


def _read_meta(folder: Path) -> dict:
    try:
        data = json.loads((folder / META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _write_meta(folder: Path, meta: dict) -> None:
    tmp = folder / (META + ".tmp")
    tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    os.replace(tmp, folder / META)


def _clean_name(value) -> str:
    name = " ".join(str(value or "").split())
    if not name or len(name) > MAX_NAME:
        raise WorkspaceError(f"Give the workspace a name of up to {MAX_NAME} characters")
    return name


def _clean_notes(value) -> str:
    if not isinstance(value, str) or len(value) > MAX_NOTES:
        raise WorkspaceError(f"Notes can be up to {MAX_NOTES} characters")
    return value


def _files(folder: Path) -> list[dict]:
    found = []
    for base, dirs, names in os.walk(folder, followlinks=False):
        dirs.sort()
        for name in sorted(names):
            path = Path(base) / name
            if name == META or path.is_symlink():
                continue
            found.append({"path": path.relative_to(folder).as_posix(), "size": path.stat().st_size})
            if len(found) >= MAX_LISTED:
                return found
    return found


def describe(folder: Path) -> dict:
    meta = _read_meta(folder)
    return {"id": folder.name, "name": str(meta.get("name") or folder.name), "notes": str(meta.get("notes") or ""),
            "created_at": meta.get("created_at"), "path": str(folder), "files": _files(folder)}


def listing() -> list[dict]:
    folders = [p for p in root().iterdir() if not p.is_symlink() and (p / META).is_file()]
    return sorted((describe(p) for p in folders), key=lambda w: w["created_at"] or "", reverse=True)


def create(name, notes="") -> dict:
    name, notes = _clean_name(name), _clean_notes(notes)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "workspace"
    folder = root() / f"{slug}-{uuid.uuid4().hex[:6]}"
    folder.mkdir()
    _write_meta(folder, {"name": name, "notes": notes, "created_at": timezone.now().isoformat()})
    return describe(folder)


def update(ws_id: str, changes: dict) -> dict:
    folder = _folder(ws_id)
    meta = _read_meta(folder)
    if "name" in changes:
        meta["name"] = _clean_name(changes["name"])
    if "notes" in changes:
        meta["notes"] = _clean_notes(changes["notes"])
    _write_meta(folder, meta)
    return describe(folder)


def delete(ws_id: str) -> None:
    shutil.rmtree(_folder(ws_id))  # rmtree never follows links out of the folder


def open_folder(ws_id: str) -> str:
    folder = _folder(ws_id)
    if os.environ.get("FIXITLAB_NO_OPEN") == "1":  # tests
        return str(folder)
    if sys.platform == "win32":
        os.startfile(str(folder))  # type: ignore[attr-defined]  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])  # noqa: S603 S607
    return str(folder)


def _safe_parts(path: str) -> list[str]:
    """A name from inside a lab, made safe to create on this computer."""
    parts = []
    for part in posixpath.normpath("/" + path.replace("\\", "/")).split("/"):
        part = _BAD_CHARS.sub("_", part).rstrip(". ")[:120]
        if not part:
            continue
        parts.append(f"_{part}" if _RESERVED.match(part) else part)
    return parts


def _lab_files(snapshot: dict):
    """(relative parts, text) for the learner's code and the simulated machine's files."""
    draft = snapshot.get("ide_draft")
    if isinstance(draft, dict) and isinstance(draft.get("files"), dict):
        for path, content in draft["files"].items():
            if isinstance(content, str):
                yield ["code", *_safe_parts(str(path))], content
    vfs = snapshot.get("vfs")
    if isinstance(vfs, dict):
        for path, node in sorted(vfs.items()):
            content = node.get("content") if isinstance(node, dict) and node.get("type") == "file" else node
            if isinstance(content, str) and any(path.startswith(r + "/") for r in EXPORT_ROOTS):
                yield ["machine", *_safe_parts(path)], content


def export_lab(ws_id: str, session) -> dict:
    """Copy a lab session's files and a summary into a new folder of the workspace."""
    folder = _folder(ws_id)
    scenario = session.scenario
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    dest = folder / f"{_safe_parts(scenario.slug)[0][:60]}-{stamp}-{uuid.uuid4().hex[:4]}"
    dest.mkdir()
    snapshot = session.simulation_snapshot if isinstance(session.simulation_snapshot, dict) else {}
    written = total = skipped = 0
    for parts, content in _lab_files(snapshot):
        data = content.encode("utf-8", "replace")
        if len(parts) < 2:
            continue
        if written >= MAX_EXPORT_FILES or len(data) > MAX_FILE_BYTES or total + len(data) > MAX_EXPORT_BYTES:
            skipped += 1
            continue
        target = dest.joinpath(*parts)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError:  # a file and a folder of the same name, or a name this system refuses
            skipped += 1
            continue
        written, total = written + 1, total + len(data)

    from apps.account_data.models import UserNote

    notes = UserNote.objects.filter(user=session.user, scenario_slug=scenario.slug, deleted_at__isnull=True)
    lines = [f"# {scenario.title}", "", f"- Technology: {scenario.technology.name}",
             f"- Difficulty: {scenario.difficulty}", f"- Status: {session.status.title()}",
             f"- Solved: {'yes' if session.validation_passed else 'no'}", "", "## Task", "", scenario.description or ""]
    for note in notes:
        lines += ["", f"## Note: {note.title or 'untitled'}", "", note.body]
    (dest / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"folder": dest.name, "files": written + 1, "skipped": skipped}
